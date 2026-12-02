"""
Integrační testy kopie DB: sestavení schématu ze snapshotu, zveřejnění, zámky, nedostatek místa,
čtecí přístup a snapshoty.

Testy potřebují PostgreSQL účet, který smí zakládat databáze a role (lokální testovací server);
jinak se přeskočí. Místo produkce slouží malé zdrojové tabulky v testovací databázi a místo
definic z manifestu malá sada exportních tabulek, takže se nespouští skutečné exportní dotazy.
"""

import json
import time
import uuid

import psycopg2
from core.connectors import RedisConnector
from core.db_copy import config, jobs, pipeline
from core.setting_models import CustomAdminSettings
from django.db import connections
from django.test import TestCase, override_settings
from psycopg2 import sql

TARGET_DB = "amcr_dbcopy_test"
READER_ROLE = "dbcopy_test_read"
ACCOUNT_A = "dbcopy_test_a"
ACCOUNT_B = "dbcopy_test_b"
ACCOUNT_PASSWORD = "dbcopy_test_only"


def _server_kwargs(dbname):
    """Parametry spojení se stejným serverem jako testovací DB, s jinou databází."""
    settings_dict = connections["default"].settings_dict
    return {
        "dbname": dbname,
        "user": settings_dict["USER"],
        "password": settings_dict["PASSWORD"],
        "host": settings_dict["HOST"],
        "port": settings_dict["PORT"],
    }


def _autocommit(dbname):
    connection = psycopg2.connect(**_server_kwargs(dbname))
    connection.autocommit = True
    return connection


def _source():
    return _autocommit(connections["default"].settings_dict["NAME"])


HESLAR = pipeline.ExportTable(
    key="heslar",
    query="SELECT h.ident AS ident_cely, h.heslo FROM dbcopy_src_heslo h",
    primary_key=("ident_cely",),
)
ZAZNAMY = pipeline.ExportTable(
    key="zaznamy",
    query=(
        "SELECT z.ident AS ident_cely, (SELECT h.ident FROM dbcopy_src_heslo h WHERE h.id = z.heslo_id) AS typ, "
        "z.id AS cislo, ST_AsText(z.bod) AS geom FROM dbcopy_src_zaznam z"
    ),
    primary_key=("ident_cely",),
    foreign_keys=(pipeline.ForeignKey(("typ",), "heslar", ("ident_cely",)),),
    view_query=(
        "SELECT t.ident_cely, t.typ, l1.heslo AS typ_pom, t.cislo, t.geom FROM zaznamy t "
        "LEFT JOIN heslar l1 ON l1.ident_cely = t.typ"
    ),
)
TABLES = [HESLAR, ZAZNAMY]


class FakeDiskFull(psycopg2.OperationalError):
    """Chyba PostgreSQL ``53100 disk_full`` pro simulaci nedostatku místa."""

    pgcode = "53100"


class DbCopyFixtureMixin:
    """Cílová databáze, zdrojové tabulky, role a nastavení kopie pro integrační testy."""

    @classmethod
    def setUpClass(cls):
        """Založí cílovou databázi a čtecí role; bez potřebných práv testy přeskočí."""
        super().setUpClass()
        try:
            admin = _autocommit("postgres")
        except psycopg2.Error as error:
            raise cls.failureException(f"cannot reach the test server: {error}") from error
        try:
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(TARGET_DB)))
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TARGET_DB)))
                for role in (ACCOUNT_A, ACCOUNT_B, READER_ROLE):
                    cursor.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
                cursor.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(READER_ROLE)))
                for role in (ACCOUNT_A, ACCOUNT_B):
                    cursor.execute(
                        sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)), (ACCOUNT_PASSWORD,)
                    )
        except psycopg2.errors.InsufficientPrivilege as error:
            admin.close()
            cls._privileges_missing = str(error)
            return
        admin.close()
        cls._privileges_missing = None

    @classmethod
    def tearDownClass(cls):
        """Smaže cílovou databázi a role."""
        if getattr(cls, "_privileges_missing", True) is None:
            admin = _autocommit("postgres")
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TARGET_DB)))
                for role in (ACCOUNT_A, ACCOUNT_B, READER_ROLE):
                    cursor.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
            admin.close()
        super().tearDownClass()

    def setUp(self):
        """Naplní zdrojové tabulky, vyčistí cílovou DB a uloží nastavení kopie."""
        if self._privileges_missing:
            self.skipTest(f"database user cannot create databases and roles: {self._privileges_missing}")
        super().setUp()
        self.source = _source()
        with self.source.cursor() as cursor:
            cursor.execute("DROP TABLE IF EXISTS dbcopy_src_zaznam, dbcopy_src_heslo")
            cursor.execute(
                "CREATE TABLE dbcopy_src_heslo (id serial PRIMARY KEY, ident text UNIQUE NOT NULL, heslo text)"
            )
            cursor.execute(
                "CREATE TABLE dbcopy_src_zaznam (id serial PRIMARY KEY, ident text UNIQUE NOT NULL, "
                "heslo_id int REFERENCES dbcopy_src_heslo(id), bod geometry(Point, 4326))"
            )
            cursor.execute("INSERT INTO dbcopy_src_heslo (ident, heslo) VALUES ('HES-1', 'jedna'), ('HES-2', 'dva')")
            cursor.execute(
                "INSERT INTO dbcopy_src_zaznam (ident, heslo_id, bod) VALUES "
                "('Z-1', 1, ST_SetSRID(ST_MakePoint(14.4, 50.1), 4326)), ('Z-2', 2, NULL), ('Z-3', NULL, NULL)"
            )
        self.addCleanup(self._drop_source)
        self.target = _autocommit(TARGET_DB)
        self.addCleanup(self.target.close)
        self._clean_target()
        with self.target.cursor() as cursor:
            cursor.execute(
                sql.SQL("REVOKE {} FROM {}, {}").format(*map(sql.Identifier, (READER_ROLE, ACCOUNT_A, ACCOUNT_B)))
            )
        self.redis = RedisConnector.get_connection_decode()
        self.addCleanup(self._clean_redis)
        self._clean_redis()
        settings_dict = connections["default"].settings_dict
        self.copy_settings_value = {
            "HOST": settings_dict["HOST"],
            "PORT": int(settings_dict["PORT"]),
            "NAME": TARGET_DB,
            "USER": settings_dict["USER"],
            "READER_ROLE": READER_ROLE,
            "READER_ACCOUNTS": [ACCOUNT_A],
            "PARALLEL_CONNECTIONS": 2,
        }
        CustomAdminSettings.objects.create(
            item_group=config.SETTINGS_GROUP, item_id=config.SETTINGS_ITEM, value=json.dumps(self.copy_settings_value)
        )
        override = override_settings(DB_COPY_PASS=settings_dict["PASSWORD"])
        override.enable()
        self.addCleanup(override.disable)

    def _drop_source(self):
        with self.source.cursor() as cursor:
            cursor.execute("DROP TABLE IF EXISTS dbcopy_src_zaznam, dbcopy_src_heslo")
        self.source.close()

    def _clean_target(self):
        with self.target.cursor() as cursor:
            cursor.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                "AND nspname NOT IN ('information_schema', 'public')"
            )
            for (name,) in cursor.fetchall():
                cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))

    def _clean_redis(self):
        token = self.redis.get(RedisConnector.IMPORT_DATA_LOCK_KEY)
        if token is not None:
            self.redis.delete(RedisConnector.IMPORT_DATA_LOCK_KEY)
        for key in (jobs.STATUS_RUNNING_KEY, jobs.STATUS_FAILURE_KEY, jobs.STATUS_WARNINGS_KEY):
            self.redis.delete(key)

    def builder(self, tables=None, **kwargs):
        """
        Sestavovač nad zdrojovými tabulkami a cílovou DB.

        :param tables: Exportované tabulky; výchozí je malá testovací sada.
        :param kwargs: Další parametry ``SchemaBuilder`` (např. ``hooks``).
        :return: Instance ``SchemaBuilder``.
        """
        return pipeline.SchemaBuilder(
            config.production_connection_kwargs(),
            config.target_connection_kwargs(config.load_settings()),
            tables if tables is not None else TABLES,
            parallel=2,
            **kwargs,
        )

    def query_target(self, statement, params=None):
        """
        Vrátí všechny řádky dotazu do cílové DB.

        :param statement: SQL dotaz.
        :param params: Parametry dotazu.
        :return: Seznam řádků.
        """
        with self.target.cursor() as cursor:
            cursor.execute(statement, params)
            return cursor.fetchall()

    def schemas(self):
        """Názvy uživatelských schémat cílové DB."""
        return {
            row[0]
            for row in self.query_target(
                "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                "AND nspname NOT IN ('information_schema', 'public')"
            )
        }


class SchemaBuilderTest(DbCopyFixtureMixin, TestCase):
    """Sestavení a zveřejnění schématu kopie."""

    def test_rows_after_snapshot_are_not_copied(self):
        """Řádky vložené do produkce po exportu snapshotu se do žádné tabulky nedostanou."""

        def insert_after_snapshot():
            with self.source.cursor() as cursor:
                cursor.execute("INSERT INTO dbcopy_src_heslo (ident, heslo) VALUES ('HES-9', 'pozde')")
                cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-9', 3)")

        self.builder(hooks={"snapshot_exported": insert_after_snapshot}).build(
            pipeline.ROLLING_SCHEMA, True, READER_ROLE
        )
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.heslar")[0][0], 2)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy WHERE ident_cely = 'Z-9'")[0][0], 0)

    def test_tables_types_keys_views_and_metadata(self):
        """Tabulky mají názvy, typy, počty řádků, klíče, indexy, pohledy a metadata podle definice."""
        result = self.builder().build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        self.assertEqual({item.key: item.rows for item in result.tables}, {"heslar": 2, "zaznamy": 3})
        types = dict(
            self.query_target(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'aktualni' AND table_name = 'zaznamy'"
            )
        )
        self.assertEqual(types, {"ident_cely": "text", "typ": "text", "cislo": "integer", "geom": "text"})
        self.assertEqual(
            self.query_target("SELECT geom FROM aktualni.zaznamy WHERE ident_cely = 'Z-1'")[0][0], "POINT(14.4 50.1)"
        )
        constraints = {
            row
            for row in self.query_target(
                "SELECT conrelid::regclass::text, contype FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
                "WHERE n.nspname = 'aktualni'"
            )
        }
        self.assertIn(("aktualni.heslar", "p"), constraints)
        self.assertIn(("aktualni.zaznamy", "p"), constraints)
        self.assertIn(("aktualni.zaznamy", "f"), constraints)
        indexes = [row[0] for row in self.query_target("SELECT indexdef FROM pg_indexes WHERE schemaname = 'aktualni'")]
        self.assertTrue(any("(typ)" in definition for definition in indexes), indexes)
        self.assertEqual(
            self.query_target("SELECT typ, typ_pom FROM aktualni.zaznamy_rozsireny WHERE ident_cely = 'Z-2'"),
            [("HES-2", "dva")],
        )
        meta = self.query_target("SELECT snapshot_at, duration_seconds FROM aktualni._kopie_info")
        self.assertEqual(len(meta), 1)
        self.assertEqual(
            dict(self.query_target("SELECT tabulka, radku FROM aktualni._kopie_tabulky")), {"heslar": 2, "zaznamy": 3}
        )

    def test_foreign_key_violation_fails_and_keeps_previous(self):
        """Porušení cizího klíče sestavení zastaví; předchozí verze zůstane a pracovní schéma zmizí."""
        self.builder().build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        broken = pipeline.ExportTable(
            key="zaznamy",
            query="SELECT 'Z-X'::text AS ident_cely, 'NENI'::text AS typ, 1 AS cislo, NULL::text AS geom",
            primary_key=("ident_cely",),
            foreign_keys=ZAZNAMY.foreign_keys,
        )
        with self.assertRaises(pipeline.CopyJobError) as context:
            self.builder(tables=[HESLAR, broken]).build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        self.assertEqual(context.exception.reason_id, "core.db_copy.failure.constraint")
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)

    def test_reader_sees_previous_version_until_publish(self):
        """Druhé spojení čte během sestavení předchozí verzi a po zveřejnění novou."""
        self.builder().build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-4', 1)")
        reader = _autocommit(TARGET_DB)
        self.addCleanup(reader.close)
        seen = []

        def read_during_load():
            with reader.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM aktualni.zaznamy")
                seen.append(cursor.fetchone()[0])

        self.builder(hooks={"before_publish": read_during_load}).build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy")
            seen.append(cursor.fetchone()[0])
        self.assertEqual(seen, [3, 4])
        self.assertEqual(self.schemas(), {"aktualni"})

    def test_failed_load_removes_staging(self):
        """Neplatný exportní dotaz sestavení zastaví, pracovní schéma zmizí a předchozí verze zůstane."""
        self.builder().build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        broken = pipeline.ExportTable(key="zaznamy", query="SELECT neexistuje FROM dbcopy_src_zaznam")
        with self.assertRaises(psycopg2.Error):
            self.builder(tables=[HESLAR, broken]).build(pipeline.ROLLING_SCHEMA, True, READER_ROLE)
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)


class CopyJobsTest(DbCopyFixtureMixin, TestCase):
    """Úlohy kopie: zámky, nedostatek místa, čtecí přístup a snapshoty."""

    def test_refused_while_import_holds_lock(self):
        """Obnova nezačne, když zámek drží hromadný import."""
        self.redis.set(RedisConnector.IMPORT_DATA_LOCK_KEY, "import-token")
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertFalse(outcome.started)
        self.assertEqual(outcome.reason["id"], "core.db_copy.busy.import")
        self.assertEqual(self.schemas(), set())

    def test_second_copy_job_refused(self):
        """Druhá úloha kopie nezačne, dokud běží první."""
        self.redis.set(RedisConnector.IMPORT_DATA_LOCK_KEY, f"{jobs.LOCK_TOKEN_PREFIX}refresh:x")
        outcome = jobs.run_snapshot("pred_importem", tables=TABLES)
        self.assertFalse(outcome.started)
        self.assertEqual(outcome.reason["id"], "core.db_copy.busy.copy")

    def test_lock_released_after_job(self):
        """Po úloze kopie zámek importu nezůstane držený."""
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertIsNone(self.redis.get(RedisConnector.IMPORT_DATA_LOCK_KEY))

    def test_lost_lock_aborts_and_drops_staging(self):
        """Ztráta zámku úlohu přeruší, pracovní schéma zmizí a průběžná kopie zůstane."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)

        def lose_lock():
            self.redis.delete(RedisConnector.IMPORT_DATA_LOCK_KEY)
            time.sleep(0.6)

        outcome = jobs.run_refresh(tables=TABLES, hooks={"tables_loaded": lose_lock}, heartbeat_seconds=0.2)
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.lock_lost")
        self.assertEqual(self.schemas(), {"aktualni"})

    def test_insufficient_resources_logged_as_error(self):
        """Nedostatek místa se zaloguje jako error, uloží jako důvod selhání a nic nepoškodí."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)

        def disk_full():
            raise FakeDiskFull("could not extend file: No space left on device")

        with self.assertLogs("core.db_copy.jobs", level="ERROR") as logs:
            outcome = jobs.run_refresh(tables=TABLES, hooks={"before_publish": disk_full})
        self.assertIn("core.db_copy.jobs.insufficient_resources", "\n".join(logs.output))
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.insufficient_resources")
        self.assertEqual(jobs.status()["last_failure"]["reason"]["id"], "core.db_copy.failure.insufficient_resources")
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)

    def _connect_as(self, account):
        settings_dict = connections["default"].settings_dict
        connection = psycopg2.connect(
            dbname=TARGET_DB,
            user=account,
            password=ACCOUNT_PASSWORD,
            host=settings_dict["HOST"],
            port=settings_dict["PORT"],
        )
        connection.autocommit = True
        self.addCleanup(connection.close)
        return connection

    def test_reader_access_sync(self):
        """Uvedený účet čte, nesmí zapisovat; neuvedený člen ztratí přístup; chybějící účet je upozornění."""
        with self.target.cursor() as cursor:
            cursor.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(READER_ROLE), sql.Identifier(ACCOUNT_B)))
        value = {**self.copy_settings_value, "READER_ACCOUNTS": [ACCOUNT_A, "dbcopy_test_chybi"]}
        CustomAdminSettings.objects.filter(item_group=config.SETTINGS_GROUP).update(value=json.dumps(value))
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertEqual(
            outcome.warnings,
            [{"id": "core.db_copy.warning.missing_account", "params": {"account": "dbcopy_test_chybi"}}],
        )
        reader = self._connect_as(ACCOUNT_A)
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy_rozsireny")
            self.assertEqual(cursor.fetchone()[0], 3)
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                cursor.execute("INSERT INTO aktualni.heslar VALUES ('HES-X', 'x')")
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                cursor.execute("CREATE TABLE aktualni.cizi (id int)")
        other = self._connect_as(ACCOUNT_B)
        with other.cursor() as cursor, self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy")

    def test_missing_reader_role_fails(self):
        """Bez čtecí role na serveru obnova selže s důvodem."""
        value = {**self.copy_settings_value, "READER_ROLE": "dbcopy_test_role_chybi"}
        CustomAdminSettings.objects.filter(item_group=config.SETTINGS_GROUP).update(value=json.dumps(value))
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.missing_reader_role")

    def test_not_configured(self):
        """Bez nastavení úloha nezačne."""
        CustomAdminSettings.objects.filter(item_group=config.SETTINGS_GROUP).delete()
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertEqual((outcome.started, outcome.reason["id"]), (False, "core.db_copy.not_configured"))

    def test_snapshot_created_beside_rolling_copy(self):
        """Snapshot vznikne jako samostatné schéma se všemi tabulkami a pohledy a průběžná kopie se nezmění."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        rolling_before = self.query_target("SELECT snapshot_at FROM aktualni._kopie_info")
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-5', 2)")
        outcome = jobs.run_snapshot("pred_importem", tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertEqual(self.schemas(), {"aktualni", "pred_importem"})
        self.assertEqual(self.query_target("SELECT count(*) FROM pred_importem.zaznamy")[0][0], 4)
        self.assertEqual(self.query_target("SELECT count(*) FROM pred_importem.zaznamy_rozsireny")[0][0], 4)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)
        self.assertEqual(self.query_target("SELECT snapshot_at FROM aktualni._kopie_info"), rolling_before)
        reader = self._connect_as(ACCOUNT_A)
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pred_importem.zaznamy")
            self.assertEqual(cursor.fetchone()[0], 4)

    def test_snapshot_names_rejected(self):
        """Neplatný, vyhrazený a obsazený název je odmítnut a nic nevznikne."""
        self.assertTrue(jobs.run_snapshot("prvni", tables=TABLES).succeeded)
        cases = {
            "Velka": "core.db_copy.snapshot.invalid_name",
            "1abc": "core.db_copy.snapshot.invalid_name",
            "x" * 41: "core.db_copy.snapshot.invalid_name",
            "aktualni": "core.db_copy.snapshot.reserved_name",
            "pg_neco": "core.db_copy.snapshot.reserved_name",
            "prvni": "core.db_copy.snapshot.name_taken",
        }
        for name, reason in cases.items():
            with self.subTest(name=name):
                outcome = jobs.run_snapshot(name, tables=TABLES)
                self.assertFalse(outcome.started)
                self.assertEqual(outcome.reason["id"], reason)
        self.assertEqual(self.schemas(), {"prvni"})

    def test_refresh_leaves_snapshots_alone(self):
        """Obnova průběžné kopie snapshot nezmění."""
        self.assertTrue(jobs.run_snapshot("stary", tables=TABLES).succeeded)
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-6', 1)")
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(self.query_target("SELECT count(*) FROM stary.zaznamy")[0][0], 3)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 4)

    def test_delete_snapshot(self):
        """Smazání odstraní jen daný snapshot; snapshot čtený jiným spojením je hlášen jako obsazený."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertTrue(jobs.run_snapshot("a_jedna", tables=TABLES).succeeded)
        self.assertTrue(jobs.run_snapshot("a_dva", tables=TABLES).succeeded)
        self.assertTrue(jobs.delete_snapshot("a_jedna").succeeded)
        self.assertEqual(self.schemas(), {"aktualni", "a_dva"})
        holder = _autocommit(TARGET_DB)
        self.addCleanup(holder.close)
        holder.autocommit = False
        with holder.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM a_dva.zaznamy")
        outcome = jobs.delete_snapshot("a_dva")
        holder.rollback()
        self.assertEqual(outcome.reason["id"], "core.db_copy.snapshot.busy")
        self.assertIn("a_dva", self.schemas())
        self.assertEqual(
            jobs.delete_snapshot(f"neni_{uuid.uuid4().hex[:6]}").reason["id"], "core.db_copy.snapshot.not_found"
        )
        self.assertEqual(jobs.delete_snapshot("aktualni").reason["id"], "core.db_copy.snapshot.reserved_name")

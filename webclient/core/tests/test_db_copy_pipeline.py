"""
Integrační testy kopie DB: sestavení schématu ze snapshotu, zveřejnění, zámky, nedostatek místa,
čtecí přístup, značka schémat kopie a snapshoty.

Testy potřebují PostgreSQL účet, který smí zakládat databáze a role (lokální testovací server);
jinak se přeskočí. Každá testovací třída si založí vlastní cílovou databázi, role a zdrojové schéma
s jedinečnou příponou a smaže jen to, co sama založila. Místo produkce slouží malé zdrojové tabulky
ve zdrojovém schématu třídy v testovací databázi (spojení do „produkce“ ho mají v ``search_path``)
a místo definic z manifestu malá sada exportních tabulek, takže se nespouští skutečné exportní
dotazy. Zámek importu a stav úloh drží ``FakeRedis`` každého testu, takže testy nesahají na zámek
importu ve sdíleném Redis.
"""

import json
import logging
import threading
import time
import uuid
from unittest import mock

import psycopg2
from core.connectors import RedisConnector
from core.db_copy import access, config, jobs, pipeline
from core.setting_models import CustomAdminSettings
from core.tests.fake_redis import FakeRedis
from django.db import connections
from django.test import SimpleTestCase, TestCase, override_settings
from psycopg2 import sql
from redis.exceptions import RedisError

ACCOUNT_PASSWORD = "dbcopy_test_only"
#: Nejdelší identifikátor, který PostgreSQL uloží beze zkrácení.
MAX_IDENTIFIER_LENGTH = 63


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
    """
    Cílová databáze, zdrojové tabulky, role a nastavení kopie pro integrační testy.

    Názvy databáze, rolí a zdrojového schématu nesou příponu jedinečnou pro třídu, takže souběžné
    běhy ani dvě třídy v jednom běhu nesdílejí prostředky. Třída si pamatuje, co založila, a smaže jen to.
    """

    @classmethod
    def setUpClass(cls):
        """Založí cílovou databázi a role; bez potřebných práv založené smaže a testy přeskočí."""
        cls.addClassCleanup(cls.drop_fixture)
        cls.provision_fixture()
        super().setUpClass()

    @classmethod
    def name_fixture(cls):
        """Odvodí názvy cílové databáze, rolí a zdrojového schématu z přípony jedinečné pro třídu."""
        suffix = uuid.uuid4().hex[:12]
        cls.target_db = f"amcr_dbcopy_test_{suffix}"
        cls.source_schema = f"dbcopy_src_{suffix}"
        cls.reader_role = f"dbcopy_test_read_{suffix}"
        cls.reader_role_2 = f"dbcopy_test_read2_{suffix}"
        cls.grantor_role = f"dbcopy_test_admin_{suffix}"
        cls.account_a = f"dbcopy_test_a_{suffix}"
        cls.account_b = f"dbcopy_test_b_{suffix}"
        cls._created_database = False
        cls._created_roles = []
        cls._privileges_missing = None

    @classmethod
    def provision_fixture(cls):
        """Založí cílovou databázi a role; při chybějících právech smaže, co stihl založit, a uloží důvod."""
        cls.name_fixture()
        try:
            admin = _autocommit("postgres")
        except psycopg2.Error as error:
            raise cls.failureException(f"cannot reach the test server: {error}") from error
        try:
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.target_db)))
                cls._created_database = True
                cls.create_roles(cursor)
        except psycopg2.errors.InsufficientPrivilege as error:
            cls._privileges_missing = str(error)
        finally:
            admin.close()
        if cls._privileges_missing:
            cls.drop_fixture()

    @classmethod
    def create_roles(cls, cursor):
        """
        Založí čtecí role, roli správce členství a přihlašovací účty a každou založenou zapamatuje.

        :param cursor: Kurzor spojení do databáze ``postgres``.
        """
        for role in (cls.reader_role, cls.reader_role_2, cls.grantor_role):
            cursor.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
            cls._created_roles.append(role)
        for role in (cls.account_a, cls.account_b):
            cursor.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)), (ACCOUNT_PASSWORD,)
            )
            cls._created_roles.append(role)

    @classmethod
    def drop_fixture(cls):
        """Smaže cílovou databázi a role, které třída založila; nic jiného."""
        created_roles = getattr(cls, "_created_roles", [])
        if not getattr(cls, "_created_database", False) and not created_roles:
            return
        admin = _autocommit("postgres")
        try:
            with admin.cursor() as cursor:
                if cls._created_database:
                    cursor.execute(
                        sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(cls.target_db))
                    )
                    cls._created_database = False
                cls.reset_memberships(cursor, [role for role in created_roles if role.startswith("dbcopy_test_read")])
                while created_roles:
                    cursor.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(created_roles.pop())))
        finally:
            admin.close()

    @classmethod
    def reset_memberships(cls, cursor, roles):
        """
        Odebere všechna členství v daných rolích bez ohledu na to, kdo je udělil.

        Odebírá s ``GRANTED BY`` původního udělitele a ``CASCADE``, takže zmizí i členství udělená
        dál; role, která členství udělila, pak jde smazat.

        :param cursor: Kurzor spojení superuživatele do libovolné databáze serveru.
        :param roles: Názvy rolí, jejichž členství se odebírají.
        """
        cursor.execute(
            "SELECT g.rolname, r.rolname, u.rolname FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid "
            "JOIN pg_roles r ON r.oid = m.member JOIN pg_roles u ON u.oid = m.grantor "
            "WHERE g.rolname = ANY(%s) ORDER BY m.admin_option",
            (list(roles),),
        )
        for role, member, grantor in cursor.fetchall():
            cursor.execute(
                sql.SQL("REVOKE {} FROM {} GRANTED BY {} CASCADE").format(*map(sql.Identifier, (role, member, grantor)))
            )

    def setUp(self):
        """Naplní zdrojové tabulky, vyčistí cílovou DB, nahradí Redis a uloží nastavení kopie."""
        if self._privileges_missing:
            self.skipTest(f"database user cannot create databases and roles: {self._privileges_missing}")
        super().setUp()
        self.source = _source()
        schema = sql.Identifier(self.source_schema)
        with self.source.cursor() as cursor:
            cursor.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(schema))
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            cursor.execute(sql.SQL("SET search_path TO {}, public").format(schema))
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
        production_kwargs = config.production_connection_kwargs

        def production_in_source_schema():
            kwargs = production_kwargs()
            return {**kwargs, "options": f"{kwargs['options']} -c search_path={self.source_schema},public"}

        self.enterContext(mock.patch.object(config, "production_connection_kwargs", new=production_in_source_schema))
        self.target = _autocommit(self.target_db)
        self.addCleanup(self.target.close)
        self._clean_target()
        with self.target.cursor() as cursor:
            self.reset_memberships(cursor, (self.reader_role, self.reader_role_2))
        self.redis = FakeRedis(decode_responses=True)
        self.enterContext(mock.patch.object(jobs, "_redis", return_value=self.redis))
        settings_dict = connections["default"].settings_dict
        self.copy_settings_value = {
            "HOST": settings_dict["HOST"],
            "PORT": int(settings_dict["PORT"]),
            "NAME": self.target_db,
            "USER": settings_dict["USER"],
            "READER_ROLE": self.reader_role,
            "READER_ACCOUNTS": [self.account_a],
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
            cursor.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(self.source_schema)))
        self.source.close()

    def _clean_target(self):
        with self.target.cursor() as cursor:
            cursor.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                "AND nspname NOT IN ('information_schema', 'public')"
            )
            for (name,) in cursor.fetchall():
                cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))

    def update_copy_settings(self, **changes):
        """
        Změní uložené nastavení kopie.

        :param changes: Klíče položky ``db_copy_settings`` a jejich nové hodnoty.
        """
        value = {**self.copy_settings_value, **changes}
        CustomAdminSettings.objects.filter(item_group=config.SETTINGS_GROUP).update(value=json.dumps(value))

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

    def create_schema(self, name, marked=False):
        """
        Založí v cílové DB schéma s jednou tabulkou, jako by ho založil někdo jiný nebo přerušený běh.

        :param name: Název schématu.
        :param marked: ``True`` schéma označí značkou úloh kopie.
        """
        with self.target.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
            cursor.execute(sql.SQL("CREATE TABLE {}.vlastni (id int)").format(sql.Identifier(name)))
            cursor.execute(sql.SQL("INSERT INTO {}.vlastni VALUES (7)").format(sql.Identifier(name)))
            if marked:
                cursor.execute(
                    sql.SQL("COMMENT ON SCHEMA {} IS {}").format(
                        sql.Identifier(name), sql.Literal(pipeline.OWNER_MARKER)
                    )
                )

    def schema_comment(self, name):
        """
        Vrátí komentář schématu cílové DB.

        :param name: Název schématu.
        :return: Text komentáře, nebo ``None``.
        """
        rows = self.query_target(
            "SELECT obj_description(oid, 'pg_namespace') FROM pg_namespace WHERE nspname = %s", (name,)
        )
        return rows[0][0] if rows else None

    def connect_as(self, account):
        """
        Otevře spojení do cílové DB pod čtecím účtem; spojení se po testu zavře.

        :param account: Přihlašovací účet.
        :return: Spojení v režimu autocommit.
        """
        settings_dict = connections["default"].settings_dict
        connection = psycopg2.connect(
            dbname=self.target_db,
            user=account,
            password=ACCOUNT_PASSWORD,
            host=settings_dict["HOST"],
            port=settings_dict["PORT"],
        )
        connection.autocommit = True
        self.addCleanup(connection.close)
        return connection

    def count_as(self, account, table):
        """
        Spočítá řádky tabulky pod čtecím účtem.

        :param account: Přihlašovací účet.
        :param table: Kvalifikovaný název tabulky nebo pohledu.
        :return: Počet řádků.
        """
        with self.connect_as(account).cursor() as cursor:
            cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.SQL(table)))
            return cursor.fetchone()[0]

    def memberships(self, role):
        """
        Vrátí členství v roli i s volbami, se kterými byla udělena.

        :param role: Název role.
        :return: Množina n-tic (člen, ``ADMIN``, ``INHERIT``, ``SET``).
        """
        return set(
            self.query_target(
                "SELECT r.rolname, m.admin_option, m.inherit_option, m.set_option FROM pg_auth_members m "
                "JOIN pg_roles r ON r.oid = m.member JOIN pg_roles g ON g.oid = m.roleid WHERE g.rolname = %s",
                (role,),
            )
        )

    def hold_schema(self, name):
        """
        Otevře transakci, která změní práva schématu a nepotvrdí je; přejmenování schématu na ni čeká.

        :param name: Název schématu v cílové DB.
        :return: Spojení s otevřenou transakcí; ``rollback()`` schéma uvolní, po testu se spojení zavře.
        """
        holder = _autocommit(self.target_db)
        self.addCleanup(holder.close)
        holder.autocommit = False
        with holder.cursor() as cursor:
            cursor.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(name), sql.Identifier(self.account_b))
            )
        return holder

    def wait_until_blocked(self, holder, seconds=10):
        """
        Počká, až některé spojení do cílové DB čeká na zámek, který drží ``holder``.

        :param holder: Spojení s otevřenou transakcí.
        :param seconds: Nejdelší čekání.
        :return: ``True``, pokud se čekající spojení objevilo včas.
        """
        monitor = _autocommit(self.target_db)
        try:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                with monitor.cursor() as cursor:
                    cursor.execute(
                        "SELECT 1 FROM pg_stat_activity WHERE datname = %s AND %s = ANY(pg_blocking_pids(pid))",
                        (self.target_db, holder.get_backend_pid()),
                    )
                    if cursor.fetchone():
                        return True
                time.sleep(0.05)
            return False
        finally:
            monitor.close()


class SchemaBuilderTest(DbCopyFixtureMixin, TestCase):
    """Sestavení a zveřejnění schématu kopie."""

    def test_rows_after_snapshot_are_not_copied(self):
        """Řádky vložené do produkce po exportu snapshotu se do žádné tabulky nedostanou."""

        def insert_after_snapshot():
            with self.source.cursor() as cursor:
                cursor.execute("INSERT INTO dbcopy_src_heslo (ident, heslo) VALUES ('HES-9', 'pozde')")
                cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-9', 3)")

        self.builder(hooks={"snapshot_exported": insert_after_snapshot}).build(
            pipeline.ROLLING_SCHEMA, True, self.reader_role
        )
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.heslar")[0][0], 2)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy WHERE ident_cely = 'Z-9'")[0][0], 0)

    def test_tables_types_keys_views_and_metadata(self):
        """Tabulky mají názvy, typy, počty řádků, klíče, indexy, pohledy a metadata podle definice."""
        result = self.builder().build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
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
        self.assertEqual(self.schema_comment("aktualni"), pipeline.OWNER_MARKER)

    def test_foreign_key_violation_fails_and_keeps_previous(self):
        """Porušení cizího klíče sestavení zastaví; předchozí verze zůstane a pracovní schéma zmizí."""
        self.builder().build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
        broken = pipeline.ExportTable(
            key="zaznamy",
            query="SELECT 'Z-X'::text AS ident_cely, 'NENI'::text AS typ, 1 AS cislo, NULL::text AS geom",
            primary_key=("ident_cely",),
            foreign_keys=ZAZNAMY.foreign_keys,
        )
        with self.assertRaises(pipeline.CopyJobError) as context:
            self.builder(tables=[HESLAR, broken]).build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
        self.assertEqual(context.exception.reason_id, "core.db_copy.failure.constraint")
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)

    def test_reader_sees_previous_version_until_publish(self):
        """Druhé spojení čte během sestavení předchozí verzi a po zveřejnění novou."""
        self.builder().build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-4', 1)")
        reader = _autocommit(self.target_db)
        self.addCleanup(reader.close)
        seen = []

        def read_during_load():
            with reader.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM aktualni.zaznamy")
                seen.append(cursor.fetchone()[0])

        self.builder(hooks={"before_publish": read_during_load}).build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy")
            seen.append(cursor.fetchone()[0])
        self.assertEqual(seen, [3, 4])
        self.assertEqual(self.schemas(), {"aktualni"})

    def test_failed_load_removes_staging(self):
        """Neplatný exportní dotaz sestavení zastaví, pracovní schéma zmizí a předchozí verze zůstane."""
        self.builder().build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
        broken = pipeline.ExportTable(key="zaznamy", query="SELECT neexistuje FROM dbcopy_src_zaznam")
        with self.assertRaises(psycopg2.Error):
            self.builder(tables=[HESLAR, broken]).build(pipeline.ROLLING_SCHEMA, True, self.reader_role)
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)


class SchemaBuilderConnectionTest(SimpleTestCase):
    """Spojení sestavení se otevírají v chráněném úseku a zavřou se při každém selhání."""

    def test_failing_source_connection_closes_target(self):
        """Když se nepodaří otevřít spojení do produkce, už otevřené spojení do kopie se zavře."""
        target = mock.MagicMock(closed=False, autocommit=True)
        target.cursor.return_value.__enter__.return_value.fetchone.return_value = None
        with (
            mock.patch.object(
                pipeline.SchemaBuilder,
                "_connect",
                side_effect=[target, psycopg2.OperationalError("source unavailable")],
            ),
            self.assertRaises(psycopg2.OperationalError),
        ):
            pipeline.SchemaBuilder({}, {}, TABLES).build(pipeline.ROLLING_SCHEMA, True)
        target.close.assert_called_once()


class FixtureIsolationTest(SimpleTestCase):
    """Prostředky integračních testů jsou oddělené pro každou třídu a částečné založení se uklidí."""

    def probe(self):
        """
        Vytvoří třídu s fixture integračních testů mimo běh testů a zaregistruje úklid jejích prostředků.

        :return: Nová třída odvozená od ``DbCopyFixtureMixin``.
        """
        probe = type("Probe", (DbCopyFixtureMixin,), {"failureException": AssertionError})
        self.addCleanup(probe.drop_fixture)
        return probe

    def test_two_classes_use_distinct_names(self):
        """Dvě třídy v jednom běhu dostanou různé názvy databáze i rolí, všechny do 63 znaků."""
        first, second = self.probe(), self.probe()
        first.name_fixture()
        second.name_fixture()
        names = (
            "target_db",
            "source_schema",
            "reader_role",
            "reader_role_2",
            "grantor_role",
            "account_a",
            "account_b",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertNotEqual(getattr(first, name), getattr(second, name))
                self.assertLessEqual(len(getattr(first, name)), MAX_IDENTIFIER_LENGTH)

    def test_failure_after_database_creation_drops_database(self):
        """Selže-li založení rolí po založení databáze, fixture databázi smaže a testy třídy přeskočí."""
        probe = self.probe()
        with mock.patch.object(
            probe, "create_roles", side_effect=psycopg2.errors.InsufficientPrivilege("permission denied")
        ) as create_roles:
            probe.provision_fixture()
        if not create_roles.called:
            self.skipTest(f"database user cannot create databases: {probe._privileges_missing}")
        self.assertEqual(probe._privileges_missing, "permission denied")
        self.assertFalse(probe._created_database)
        admin = _autocommit("postgres")
        self.addCleanup(admin.close)
        with admin.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (probe.target_db,))
            self.assertIsNone(cursor.fetchone())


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

    def test_reader_access_sync(self):
        """Uvedený účet čte, nesmí zapisovat; neuvedený člen ztratí přístup; chybějící účet je upozornění."""
        with self.target.cursor() as cursor:
            cursor.execute(
                sql.SQL("GRANT {} TO {}").format(sql.Identifier(self.reader_role), sql.Identifier(self.account_b))
            )
        self.update_copy_settings(READER_ACCOUNTS=[self.account_a, "dbcopy_test_chybi"])
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertEqual(
            outcome.warnings,
            [{"id": "core.db_copy.warning.missing_account", "params": {"account": "dbcopy_test_chybi"}}],
        )
        reader = self.connect_as(self.account_a)
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy_rozsireny")
            self.assertEqual(cursor.fetchone()[0], 3)
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                cursor.execute("INSERT INTO aktualni.heslar VALUES ('HES-X', 'x')")
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                cursor.execute("CREATE TABLE aktualni.cizi (id int)")
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            self.count_as(self.account_b, "aktualni.zaznamy")

    def test_unlisted_member_with_admin_option_loses_access(self):
        """Neuvedený člen s ``ADMIN OPTION``, kterému členství dovoluje roli používat, o členství přijde."""
        with self.target.cursor() as cursor:
            cursor.execute(
                sql.SQL("GRANT {} TO {} WITH ADMIN OPTION").format(
                    sql.Identifier(self.reader_role), sql.Identifier(self.account_b)
                )
            )
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertEqual({row[0] for row in self.memberships(self.reader_role)}, {self.account_a})
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            self.count_as(self.account_b, "aktualni.zaznamy")

    def test_membership_the_writer_cannot_remove_fails_before_reading_production(self):
        """Členství udělené jinou rolí než zapisujícím účtem obnovu zastaví dřív, než čte produkci, s názvem účtu."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        role, grantor = sql.Identifier(self.reader_role), sql.Identifier(self.grantor_role)
        with self.target.cursor() as cursor:
            cursor.execute(sql.SQL("GRANT {} TO {} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE").format(role, grantor))
            cursor.execute(sql.SQL("SET ROLE {}").format(grantor))
            cursor.execute(sql.SQL("GRANT {} TO {}").format(role, sql.Identifier(self.account_b)))
            cursor.execute("RESET ROLE")
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-7', 1)")
        exported = mock.Mock()
        with self.assertLogs("core.db_copy.access", level="ERROR") as logs:
            outcome = jobs.run_refresh(tables=TABLES, hooks={"snapshot_exported": exported})
        self.assertEqual(
            outcome.reason,
            {
                "id": "core.db_copy.failure.reader_not_revoked",
                "params": {"role": self.reader_role, "accounts": self.account_b},
            },
        )
        self.assertIn("core.db_copy.access.not_revoked", "\n".join(logs.output))
        exported.assert_not_called()
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)

    def test_admin_only_member_that_grants_itself_the_role_fails_the_job(self):
        """Neuvedený člen jen s ``ADMIN OPTION``, který si roli udělí s ``INHERIT``, obnovu zastaví se svým názvem."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        role = sql.Identifier(self.reader_role)
        grantor, member = sql.Identifier(self.grantor_role), sql.Identifier(self.account_b)
        with self.target.cursor() as cursor:
            cursor.execute(sql.SQL("GRANT {} TO {} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE").format(role, grantor))
            cursor.execute(sql.SQL("SET ROLE {}").format(grantor))
            cursor.execute(sql.SQL("GRANT {} TO {} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE").format(role, member))
            cursor.execute(sql.SQL("SET ROLE {}").format(member))
            cursor.execute(sql.SQL("GRANT {} TO {} WITH INHERIT TRUE").format(role, member))
            cursor.execute("RESET ROLE")
        self.assertEqual(self.count_as(self.account_b, "aktualni.zaznamy"), 3)
        exported = mock.Mock()
        with self.assertLogs("core.db_copy.access", level="ERROR"):
            outcome = jobs.run_refresh(tables=TABLES, hooks={"snapshot_exported": exported})
        self.assertEqual(
            outcome.reason,
            {
                "id": "core.db_copy.failure.reader_not_revoked",
                "params": {"role": self.reader_role, "accounts": self.account_b},
            },
        )
        exported.assert_not_called()
        self.assertEqual(self.schemas(), {"aktualni"})

    def test_admin_only_membership_is_left_and_cannot_read(self):
        """Členství jen s ``ADMIN OPTION`` (bez ``INHERIT`` a ``SET``) zůstane, obnova uspěje a účet kopii nečte."""
        with self.target.cursor() as cursor:
            cursor.execute(
                sql.SQL("GRANT {} TO {} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE").format(
                    sql.Identifier(self.reader_role), sql.Identifier(self.account_b)
                )
            )
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertIn((self.account_b, True, False, False), self.memberships(self.reader_role))
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            self.count_as(self.account_b, "aktualni.zaznamy")

    def test_reader_grants_use_one_helper(self):
        """Práva čtecí role na zveřejněné schéma i na dříve vytvořený snapshot uděluje tatáž funkce."""
        self.assertTrue(jobs.run_snapshot("stary", tables=TABLES).succeeded)
        with mock.patch.object(pipeline, "grant_reader_access", wraps=pipeline.grant_reader_access) as grant:
            self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(
            {call.args[1:] for call in grant.call_args_list},
            {("stary", self.reader_role), (pipeline.ROLLING_SCHEMA, self.reader_role)},
        )

    def test_load_failure_logs_no_row_value(self):
        """Hodnota z produkce, kterou nejde převést na typ exportu, se při selhání načtení nedostane do logu."""
        sentinel = "TAJNA-HODNOTA-4550"
        with self.source.cursor() as cursor:
            cursor.execute("UPDATE dbcopy_src_heslo SET heslo = '1' WHERE ident = 'HES-1'")
            cursor.execute("UPDATE dbcopy_src_heslo SET heslo = %s WHERE ident = 'HES-2'", (sentinel,))
            with self.assertRaises(psycopg2.errors.InvalidTextRepresentation) as raw:
                cursor.execute("SELECT heslo::int FROM dbcopy_src_heslo")
        self.assertIn(sentinel, str(raw.exception))
        table = pipeline.ExportTable(
            key="heslar",
            query="SELECT h.ident AS ident_cely, h.heslo::int AS heslo FROM dbcopy_src_heslo h",
            primary_key=("ident_cely",),
        )
        with self.assertLogs("core.db_copy", level="DEBUG") as logs:
            outcome = jobs.run_refresh(tables=[table])
        self.assertEqual(
            outcome.reason, {"id": "core.db_copy.failure.unexpected", "params": {"error": "InvalidTextRepresentation"}}
        )
        causes = [record.cause for record in logs.records if record.levelno >= logging.ERROR and record.cause]
        self.assertIn("22P02", [cause.get("pgcode") for cause in causes])
        for record in logs.records:
            with self.subTest(event=record.getMessage()):
                self.assertNotIn(sentinel, logging.Formatter().format(record))
                self.assertNotIn(sentinel, json.dumps(vars(record), default=str))
        self.assertNotIn(sentinel, json.dumps(jobs.status(), default=str))

    def test_jobs_leave_the_shared_import_lock_alone(self):
        """Úlohy v testech nepoužívají sdílený Redis: hodnota pod klíčem zámku importu se během obnovy nezmění."""
        shared = RedisConnector.get_connection_decode()
        token = f"dbcopy-test-{uuid.uuid4().hex}"
        try:
            held = shared.set(RedisConnector.IMPORT_DATA_LOCK_KEY, token, nx=True, ex=300)
        except RedisError as error:
            self.skipTest(f"shared Redis is not reachable: {error}")
        if not held:
            self.skipTest("the shared import lock is held by another process")
        self.addCleanup(RedisConnector.delete_if_value_matches, shared, RedisConnector.IMPORT_DATA_LOCK_KEY, token)
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(shared.get(RedisConnector.IMPORT_DATA_LOCK_KEY), token)

    def test_removed_account_loses_access_when_load_fails(self):
        """Účet odebraný ze seznamu přijde o přístup i tehdy, když následující obnova selže."""
        self.update_copy_settings(READER_ACCOUNTS=[self.account_a, self.account_b])
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(self.count_as(self.account_b, "aktualni.zaznamy"), 3)
        self.update_copy_settings(READER_ACCOUNTS=[self.account_a])
        broken = pipeline.ExportTable(key="zaznamy", query="SELECT neexistuje FROM dbcopy_src_zaznam")
        outcome = jobs.run_refresh(tables=[HESLAR, broken])
        self.assertEqual((outcome.started, outcome.succeeded), (True, False))
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            self.count_as(self.account_b, "aktualni.zaznamy")
        self.assertEqual(self.count_as(self.account_a, "aktualni.zaznamy"), 3)

    def test_failing_access_sync_stops_before_production_is_read(self):
        """Selže-li slaďování přístupu, úloha skončí s důvodem dřív, než čte produkci, a ``aktualni`` se nezmění."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-7', 1)")
        exported = mock.Mock()
        with mock.patch.object(
            access, "sync_reader_access", side_effect=psycopg2.errors.InsufficientPrivilege("permission denied")
        ):
            outcome = jobs.run_refresh(tables=TABLES, hooks={"snapshot_exported": exported})
        self.assertEqual(
            outcome.reason, {"id": "core.db_copy.failure.reader_access", "params": {"role": self.reader_role}}
        )
        exported.assert_not_called()
        self.assertEqual(self.schemas(), {"aktualni"})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)

    def test_new_reader_role_reads_existing_snapshot(self):
        """Po změně čtecí role v nastavení čte nová role i snapshot vytvořený dříve."""
        self.assertTrue(jobs.run_snapshot("stary", tables=TABLES).succeeded)
        self.update_copy_settings(READER_ROLE=self.reader_role_2, READER_ACCOUNTS=[self.account_b])
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(self.count_as(self.account_b, "stary.zaznamy"), 3)
        self.assertEqual(self.count_as(self.account_b, "aktualni.zaznamy_rozsireny"), 3)

    def test_missing_reader_role_fails(self):
        """Bez čtecí role na serveru obnova selže s důvodem."""
        self.update_copy_settings(READER_ROLE="dbcopy_test_role_chybi")
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.missing_reader_role")

    def test_not_configured(self):
        """Bez nastavení úloha nezačne."""
        CustomAdminSettings.objects.filter(item_group=config.SETTINGS_GROUP).delete()
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertEqual((outcome.started, outcome.reason["id"]), (False, "core.db_copy.not_configured"))

    def test_overview_names_a_database_the_server_does_not_have(self):
        """
        Přehled databáze kopie, kterou server nemá, vrátí důvod spojení, který ji jmenuje a nenese heslo.

        Připojuje se přihlašovací účet třídy s vlastním heslem: server ho ověří dřív, než zjistí, že databáze
        chybí, a heslo se nepotká s názvem hostitele ani databáze.
        """
        missing = f"amcr_dbcopy_chybi_{uuid.uuid4().hex[:8]}"
        self.update_copy_settings(NAME=missing, USER=self.account_a)
        with override_settings(DB_COPY_PASS=ACCOUNT_PASSWORD):
            overview = jobs.target_overview(config.load_settings())
        self.assertEqual(overview["error"]["id"], "core.db_copy.failure.connection")
        detail = overview["error"]["params"]["detail"]
        self.assertIn(missing, detail)
        self.assertNotIn("\n", detail)
        self.assertNotIn(ACCOUNT_PASSWORD, detail)

    def test_snapshot_created_beside_rolling_copy(self):
        """Snapshot vznikne jako samostatné schéma se všemi tabulkami a pohledy a průběžná kopie se nezmění."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        rolling_before = self.query_target("SELECT snapshot_at FROM aktualni._kopie_info")
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-5', 2)")
        outcome = jobs.run_snapshot("pred_importem", tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertEqual(self.schemas(), {"aktualni", "pred_importem"})
        self.assertEqual(self.schema_comment("pred_importem"), pipeline.OWNER_MARKER)
        self.assertEqual(self.query_target("SELECT count(*) FROM pred_importem.zaznamy")[0][0], 4)
        self.assertEqual(self.query_target("SELECT count(*) FROM pred_importem.zaznamy_rozsireny")[0][0], 4)
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)
        self.assertEqual(self.query_target("SELECT snapshot_at FROM aktualni._kopie_info"), rolling_before)
        self.assertEqual(self.count_as(self.account_a, "pred_importem.zaznamy"), 4)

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
        holder = _autocommit(self.target_db)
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


class SchemaOwnershipTest(DbCopyFixtureMixin, TestCase):
    """Úlohy kopie mění, vypisují a mažou jen schémata se značkou kopie a uklízejí po přerušených bězích."""

    def test_unmarked_schemas_are_not_listed_deleted_or_dropped(self):
        """Schéma bez značky se nevypíše, nesmaže přes úlohu a přežije obnovu i její úklid."""
        for name in ("cizi", f"{pipeline.STAGING_PREFIX}cizi", f"{pipeline.RETIRED_PREFIX}cizi"):
            self.create_schema(name)
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        overview = jobs.target_overview(config.load_settings())
        self.assertIsNone(overview["error"])
        self.assertEqual(overview["rolling"]["name"], pipeline.ROLLING_SCHEMA)
        self.assertEqual(overview["snapshots"], [])
        self.assertEqual(overview["leftovers"], [])
        outcome = jobs.delete_snapshot("cizi")
        self.assertEqual(outcome.reason, {"id": "core.db_copy.snapshot.not_owned", "params": {"name": "cizi"}})
        self.assertEqual(jobs.run_snapshot("cizi", tables=TABLES).reason["id"], "core.db_copy.snapshot.name_taken")
        self.assertEqual(
            self.schemas(),
            {"aktualni", "cizi", f"{pipeline.STAGING_PREFIX}cizi", f"{pipeline.RETIRED_PREFIX}cizi"},
        )
        self.assertEqual(self.query_target("SELECT id FROM cizi.vlastni"), [(7,)])

    def test_unmarked_rolling_schema_fails_refresh(self):
        """Neoznačené schéma ``aktualni`` obnovu zastaví s důvodem a zůstane beze změny."""
        self.create_schema(pipeline.ROLLING_SCHEMA)
        outcome = jobs.run_refresh(tables=TABLES)
        self.assertEqual(
            outcome.reason, {"id": "core.db_copy.failure.foreign_schema", "params": {"name": pipeline.ROLLING_SCHEMA}}
        )
        self.assertEqual(self.schemas(), {pipeline.ROLLING_SCHEMA})
        self.assertEqual(self.query_target("SELECT id FROM aktualni.vlastni"), [(7,)])
        self.assertIsNone(self.schema_comment(pipeline.ROLLING_SCHEMA))

    def test_leftovers_of_interrupted_jobs_are_dropped(self):
        """Označená pracovní a vyřazená schémata přerušeného běhu zmizí při další obnově; neoznačená zůstanou."""
        leftovers = (f"{pipeline.STAGING_PREFIX}aktualni_preruseny", f"{pipeline.RETIRED_PREFIX}preruseny")
        for name in leftovers:
            self.create_schema(name, marked=True)
        self.create_schema(f"{pipeline.STAGING_PREFIX}x")
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(self.schemas(), {pipeline.ROLLING_SCHEMA, f"{pipeline.STAGING_PREFIX}x"})

    def test_retired_cleanup_failure_keeps_success(self):
        """Nepovede-li se po zveřejnění smazat vyřazené schéma, obnova je úspěšná s upozorněním a další ho smaže."""
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-8', 1)")
        original_drop = pipeline.drop_schema

        def failing_drop(target, name, **kwargs):
            if name.startswith(pipeline.RETIRED_PREFIX):
                raise psycopg2.OperationalError("simulated cleanup failure")
            return original_drop(target, name, **kwargs)

        with (
            mock.patch.object(pipeline, "drop_schema", side_effect=failing_drop),
            self.assertLogs("core.db_copy.pipeline", level="WARNING") as logs,
        ):
            outcome = jobs.run_refresh(tables=TABLES)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertIn({"id": "core.db_copy.warning.retired_cleanup", "params": {}}, outcome.warnings)
        self.assertIn("core.db_copy.pipeline.retired_cleanup_failed", "\n".join(logs.output))
        self.assertIsNone(jobs.status()["last_failure"])
        self.assertIn({"id": "core.db_copy.warning.retired_cleanup", "params": {}}, jobs.status()["warnings"])
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 4)
        retired = {name for name in self.schemas() if name.startswith(pipeline.RETIRED_PREFIX)}
        self.assertEqual(len(retired), 1)
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(self.schemas(), {pipeline.ROLLING_SCHEMA})


class HeldSchemaTest(DbCopyFixtureMixin, TestCase):
    """Zveřejnění a úklid, když schéma kopie drží jiná transakce."""

    def setUp(self):
        """Obnoví průběžnou kopii a přidá do produkce řádek, který další obnova zveřejní."""
        super().setUp()
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        with self.source.cursor() as cursor:
            cursor.execute("INSERT INTO dbcopy_src_zaznam (ident, heslo_id) VALUES ('Z-4', 1)")

    def assert_rolling_unchanged(self):
        """Ověří, že zůstala jen předchozí průběžná kopie se třemi záznamy a pracovní schéma zmizelo."""
        self.assertEqual(self.schemas(), {pipeline.ROLLING_SCHEMA})
        self.assertEqual(self.query_target("SELECT count(*) FROM aktualni.zaznamy")[0][0], 3)

    def test_lock_lost_while_publish_waits_publishes_nothing(self):
        """Ztratí-li úloha zámek importu, zatímco zveřejnění čeká na zámek schématu, nic nezveřejní."""
        blocked, watchers = [], []

        def lose_lock_while_blocked(holder):
            blocked.append(self.wait_until_blocked(holder))
            self.redis.delete(RedisConnector.IMPORT_DATA_LOCK_KEY)
            time.sleep(0.6)
            holder.rollback()

        def hold_and_watch():
            watcher = threading.Thread(target=lose_lock_while_blocked, args=(self.hold_schema("aktualni"),))
            watchers.append(watcher)
            watcher.start()

        outcome = jobs.run_refresh(tables=TABLES, hooks={"before_publish": hold_and_watch}, heartbeat_seconds=0.2)
        for watcher in watchers:
            watcher.join(timeout=15)
        self.assertEqual(blocked, [True])
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.lock_lost")
        self.assert_rolling_unchanged()

    def test_publish_blocked_beyond_timeout_fails_with_reason(self):
        """Čeká-li zveřejnění na zámek schématu déle než časový limit, obnova selže s důvodem a nic nezmění."""
        holders = []
        with mock.patch.object(pipeline, "PUBLISH_LOCK_TIMEOUT", "1s"):
            outcome = jobs.run_refresh(
                tables=TABLES, hooks={"before_publish": lambda: holders.append(self.hold_schema("aktualni"))}
            )
        holders[0].rollback()
        self.assertEqual(
            outcome.reason, {"id": "core.db_copy.failure.publish_busy", "params": {"name": pipeline.ROLLING_SCHEMA}}
        )
        self.assert_rolling_unchanged()

    def test_replaced_version_in_use_is_reported_until_dropped(self):
        """Čtenou nahrazenou verzi obnova nechá s upozorněním s jejím názvem; smaže ji první obnova, která může."""
        reader = _autocommit(self.target_db)
        self.addCleanup(reader.close)
        reader.autocommit = False
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy")
        with mock.patch.object(pipeline, "DROP_LOCK_TIMEOUT", "1s"):
            first = jobs.run_refresh(tables=TABLES)
            retired = {name for name in self.schemas() if name.startswith(pipeline.RETIRED_PREFIX)}
            second = jobs.run_refresh(tables=TABLES)
        self.assertEqual(len(retired), 1)
        warning = {"id": "core.db_copy.warning.schema_busy", "params": {"schema": retired.pop()}}
        for outcome in (first, second):
            with self.subTest(outcome=outcome):
                self.assertTrue(outcome.succeeded, outcome.reason)
                self.assertIn(warning, outcome.warnings)
        self.assertIn(warning, jobs.status()["warnings"])
        reader.rollback()
        third = jobs.run_refresh(tables=TABLES)
        self.assertTrue(third.succeeded, third.reason)
        self.assertEqual(third.warnings, [])
        self.assertEqual(self.schemas(), {pipeline.ROLLING_SCHEMA})

    def leftovers(self):
        """
        Vrátí schémata čekající na smazání tak, jak je vidí stránka kopie.

        :return: Seznam n-tic (název, druh, velikost v bajtech, drží ho jiné spojení).
        """
        overview = jobs.target_overview(config.load_settings())
        self.assertIsNone(overview["error"])
        return [(item["name"], item["kind"], item["size_bytes"], item["held"]) for item in overview["leftovers"]]

    def test_replaced_version_in_use_is_listed_until_dropped(self):
        """Nahrazenou verzi drženou čtenářem stránka vypíše s velikostí jako drženou, dokud ji obnova nesmaže."""
        reader = _autocommit(self.target_db)
        self.addCleanup(reader.close)
        reader.autocommit = False
        with reader.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM aktualni.zaznamy")
        with mock.patch.object(pipeline, "DROP_LOCK_TIMEOUT", "1s"):
            self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        (retired,) = [name for name in self.schemas() if name.startswith(pipeline.RETIRED_PREFIX)]
        ((name, kind, size, held),) = self.leftovers()
        self.assertEqual((name, kind, held), (retired, jobs.LEFTOVER_RETIRED, True))
        self.assertGreater(size, 0)

        with reader.cursor() as cursor:
            cursor.execute(sql.SQL("LOCK TABLE {}.zaznamy IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(retired)))
        with mock.patch.object(jobs, "OVERVIEW_LOCK_TIMEOUT", "100ms"):
            self.assertEqual(self.leftovers(), [(retired, jobs.LEFTOVER_RETIRED, None, True)])

        reader.rollback()
        self.assertEqual([item[3] for item in self.leftovers()], [False])
        self.assertTrue(jobs.run_refresh(tables=TABLES).succeeded)
        self.assertEqual(self.leftovers(), [])


class CleanupLoggingTest(TestCase):
    """Úklid schémat loguje souhrn chyby PostgreSQL bez zprávy, ``DETAIL`` a ``CONTEXT``, které mohou nést hodnoty."""

    SENTINEL = "tajna_hodnota"
    SUMMARY = {
        "type": "InvalidTextRepresentation",
        "pgcode": "22P02",
        "schema_name": f"{pipeline.RETIRED_PREFIX}test",
        "table_name": "zaznamy",
    }

    def database_error(self):
        """
        Vyvolá na serveru chybu, která nese hodnotu v hlavní zprávě, v ``DETAIL`` i v ``CONTEXT``.

        :return: Zachycená chyba psycopg2 s diagnostikou serveru.
        """
        connection = _source()
        self.addCleanup(connection.close)
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE FUNCTION pg_temp.tajna_hodnota() RETURNS void LANGUAGE plpgsql AS $$ BEGIN "
                "RAISE EXCEPTION 'tajna_hodnota v hlavni zprave' USING ERRCODE = '22P02', "
                f"DETAIL = 'tajna_hodnota v detailu', SCHEMA = '{pipeline.RETIRED_PREFIX}test', TABLE = 'zaznamy'; "
                "END $$"
            )
            with self.assertRaises(psycopg2.Error) as raised:
                cursor.execute("SELECT pg_temp.tajna_hodnota()")
        diag = raised.exception.diag
        for part in (diag.message_primary, diag.message_detail, diag.context):
            self.assertIn(self.SENTINEL, part)
        return raised.exception

    def assert_summary_only(self, logs, event, schema):
        """
        Ověří, že událost úklidu nese souhrn chyby a název schématu, ale žádnou hodnotu z chyby.

        :param logs: Výsledek ``assertLogs``.
        :param event: Název zalogované události.
        :param schema: Očekávaný název schématu v záznamu.
        """
        records = [record for record in logs.records if record.getMessage() == event]
        self.assertEqual(len(records), 1, logs.output)
        record = records[0]
        self.assertEqual((record.schema, record.cause), (schema, self.SUMMARY))
        self.assertNotIn(self.SENTINEL, logging.Formatter().format(record))
        self.assertNotIn(self.SENTINEL, json.dumps(vars(record), default=str))

    def test_retired_cleanup_failure_logs_summary(self):
        """Nesmazané vyřazené schéma se zaloguje typem, kódem a schématem chyby a upozorní stránku."""
        error = self.database_error()
        retired = f"{pipeline.RETIRED_PREFIX}x"
        builder = pipeline.SchemaBuilder({}, {}, TABLES)
        with (
            mock.patch.object(pipeline, "owned_schemas", return_value=[retired]),
            mock.patch.object(pipeline, "drop_schema", side_effect=error),
            self.assertLogs("core.db_copy.pipeline", level="WARNING") as logs,
        ):
            builder._drop_retired_after_publish(mock.MagicMock())
        self.assert_summary_only(logs, "core.db_copy.pipeline.retired_cleanup_failed", retired)
        self.assertEqual(builder.warnings, [{"id": "core.db_copy.warning.retired_cleanup", "params": {}}])

    def test_staging_cleanup_failure_logs_summary(self):
        """Nesmazané pracovní schéma se zaloguje typem, kódem a schématem chyby."""
        error = self.database_error()
        staging = f"{pipeline.STAGING_PREFIX}x"
        with (
            mock.patch.object(pipeline, "drop_schema", side_effect=error),
            self.assertLogs("core.db_copy.pipeline", level="WARNING") as logs,
        ):
            pipeline.SchemaBuilder._drop_schema_quietly(mock.MagicMock(closed=False, autocommit=True), staging)
        self.assert_summary_only(logs, "core.db_copy.pipeline.staging_cleanup_failed", staging)

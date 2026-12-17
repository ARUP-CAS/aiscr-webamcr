"""
Sestavení schématu kopie DB z jednoho snapshotu produkce a jeho zveřejnění.

Postup:

1. Smažou se označená pracovní a vyřazená schémata, která zanechaly přerušené běhy; běh drží zámek
   importu, takže je žádný jiný běh nepoužívá. Schéma, které ještě drží čtenář, zůstane do příštího
   běhu a běh ho ohlásí upozorněním s jeho názvem.
2. Vedoucí spojení do produkce otevře transakci ``REPEATABLE READ READ ONLY`` a exportuje snapshot.
3. Pracovní spojení převezmou snapshot (``SET TRANSACTION SNAPSHOT``) a každou tabulku přenesou
   proudově z ``COPY (dotaz) TO STDOUT`` do ``COPY ... FROM STDIN`` v pracovním schématu cílové DB.
4. Do pracovního schématu se doplní primární a cizí klíče, indexy cizích klíčů, pohledy rozšířené
   varianty a metadata běhu.
5. Zveřejnění je jedna transakce přejmenování schémat s časovým limitem zámků; čtenáři do té doby
   vidí předchozí verzi. Těsně před potvrzením se znovu ověří zámek importu: běh, který ho ztratil,
   transakci odvolá a nic nezveřejní. Potvrzením této transakce je běh úspěšný; následné smazání
   vyřazeného schématu je jen úklid, jehož selhání se ohlásí jako upozornění.

Chyby PostgreSQL se logují jen souhrnem z :func:`error_summary`: text chyby může citovat hodnoty
řádků produkce.

Každé schéma, které běh založí, nese komentář :data:`OWNER_MARKER`. Úlohy kopie přejmenovávají,
mažou, vypisují a zpřístupňují jen schémata s touto značkou; schémata, která v databázi kopie založil
někdo jiný, nechávají beze změny.

Při jakékoli chybě před zveřejněním se pracovní schéma odstraní a zveřejněná schémata zůstanou beze
změny.
"""

from __future__ import annotations

import logging
import os
import queue
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg2
from core.db_copy import drift
from psycopg2 import errors as pg_errors
from psycopg2 import extensions, sql

logger = logging.getLogger(__name__)

#: Schéma průběžné kopie.
ROLLING_SCHEMA = "aktualni"
#: Předpona pracovních schémat rozpracovaného běhu.
STAGING_PREFIX = "_staging_"
#: Předpona vyřazených schémat čekajících na smazání.
RETIRED_PREFIX = "_retired_"
#: Tabulka metadat běhu v každém zveřejněném schématu.
META_TABLE = "_kopie_info"
#: Tabulka počtu řádků jednotlivých tabulek běhu.
TABLES_META_TABLE = "_kopie_tabulky"
#: Přípona pohledů rozšířené varianty.
VIEW_SUFFIX = "_rozsireny"
#: Komentář, kterým úlohy kopie označují každé schéma, které samy založily.
OWNER_MARKER = "amcr-db-copy"
#: Stav schématu podle :func:`schema_state`: neexistuje.
SCHEMA_MISSING = "missing"
#: Stav schématu podle :func:`schema_state`: založily ho úlohy kopie.
SCHEMA_OWNED = "owned"
#: Stav schématu podle :func:`schema_state`: existuje, ale úlohy kopie ho nezaložily.
SCHEMA_FOREIGN = "foreign"
#: Časový limit zámku při mazání schématu, které může číst čtenář.
DROP_LOCK_TIMEOUT = "5s"
#: Časový limit zámků transakce zveřejnění; zablokované zveřejnění po něm selže místo čekání bez konce.
PUBLISH_LOCK_TIMEOUT = "60s"
#: Diagnostická pole chyby PostgreSQL s názvy objektů, která se smějí zalogovat (nenesou hodnoty řádků).
_DIAGNOSTIC_NAMES = ("schema_name", "table_name", "column_name", "constraint_name")
_COPY_CHUNK = 1 << 16
_SNAPSHOT_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_LEFTOVER_PREFIXES = (STAGING_PREFIX, RETIRED_PREFIX)
_RESERVED_SCHEMAS = {ROLLING_SCHEMA, "public", "information_schema"}


class CopyJobError(Exception):
    """
    Selhání úlohy kopie DB s důvodem pro administraci.

    :ivar reason_id: Překladové ID důvodu (zobrazuje se v administraci).
    :ivar params: Parametry důvodu.
    """

    def __init__(self, reason_id: str, params: dict | None = None):
        """
        Vytvoří chybu s překladovým ID důvodu.

        :param reason_id: Překladové ID důvodu.
        :param params: Parametry důvodu pro formátování zprávy.
        """
        super().__init__(reason_id, params or {})
        self.reason_id = reason_id
        self.params = params or {}


class CopyAbortedError(CopyJobError):
    """Úloha byla přerušena, protože ztratila zámek importu."""


@dataclass(frozen=True)
class ForeignKey:
    """Cizí klíč tabulky kopie podle manifestu."""

    columns: tuple[str, ...]
    table: str
    references: tuple[str, ...]


@dataclass(frozen=True)
class ExportTable:
    """
    Jedna exportovaná tabulka kopie.

    :ivar key: Název tabulky v kopii (klíč importní třídy nebo referenční tabulky).
    :ivar query: Exportní dotaz bez koncového středníku.
    :ivar primary_key: Sloupce primárního klíče, nebo prázdná n-tice.
    :ivar foreign_keys: Cizí klíče podle manifestu.
    :ivar view_query: Dotaz pohledu rozšířené varianty, nebo ``None``.
    """

    key: str
    query: str
    primary_key: tuple[str, ...] = ()
    foreign_keys: tuple[ForeignKey, ...] = ()
    view_query: str | None = None


@dataclass
class TableResult:
    """Výsledek přenosu jedné tabulky."""

    key: str
    rows: int
    seconds: float


@dataclass
class BuildResult:
    """
    Výsledek sestavení a zveřejnění jednoho schématu.

    :ivar schema: Název zveřejněného schématu.
    :ivar snapshot_at: Okamžik snapshotu produkce.
    :ivar seconds: Celková doba běhu v sekundách.
    :ivar tables: Výsledky jednotlivých tabulek.
    """

    schema: str
    snapshot_at: datetime
    seconds: float
    tables: list[TableResult] = field(default_factory=list)


def load_export_tables(
    manifest_path: Path = drift.DEFAULT_MANIFEST,
    sql_dir: Path = drift.DEFAULT_SQL_DIR,
    views_dir: Path = drift.DEFAULT_VIEWS_DIR,
) -> list[ExportTable]:
    """
    Načte definice tabulek kopie z manifestu, exportních dotazů a pohledů.

    :param manifest_path: Cesta k ``manifest.toml``.
    :param sql_dir: Adresář exportních dotazů.
    :param views_dir: Adresář pohledů rozšířené varianty.
    :return: Tabulky v pořadí manifestu.
    """
    manifest = drift.load_manifest(manifest_path)
    tables = []
    for key, entry in manifest["tables"].items():
        view_path = views_dir / f"{key}.sql"
        tables.append(
            ExportTable(
                key=key,
                query=drift.read_sql(sql_dir / f"{key}.sql"),
                primary_key=tuple(entry.get("primary_key", ())),
                foreign_keys=tuple(
                    ForeignKey(tuple(item["columns"]), item["table"], tuple(item["references"]))
                    for item in entry.get("foreign_keys", [])
                ),
                view_query=drift.read_sql(view_path) if view_path.is_file() else None,
            )
        )
    return tables


def validate_snapshot_name(name: str) -> None:
    """
    Ověří název pojmenovaného snapshotu.

    :param name: Požadovaný název schématu.
    :raises CopyJobError: Pokud název není malými písmeny psaný identifikátor do 40 znaků začínající
        písmenem, nebo je vyhrazený (``aktualni``, ``public``, ``information_schema``, ``pg_*``).
    """
    if not isinstance(name, str) or not _SNAPSHOT_NAME.match(name):
        raise CopyJobError("core.db_copy.snapshot.invalid_name", {"name": str(name)[:60]})
    if name in _RESERVED_SCHEMAS or name.startswith("pg_"):
        raise CopyJobError("core.db_copy.snapshot.reserved_name", {"name": name})


def is_insufficient_resources(error: BaseException | None) -> bool:
    """
    Zjistí, zda chyba (nebo některá z jejích příčin) je PostgreSQL chyba třídy 53 (nedostatek prostředků).

    :param error: Zachycená výjimka.
    :return: ``True`` pro SQLSTATE ``53xxx`` (např. ``53100 disk_full``).
    """
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        code = getattr(error, "pgcode", None) or ""
        if isinstance(code, str) and code.startswith("53"):
            return True
        error = error.__cause__ or error.__context__
    return False


def error_summary(error: BaseException | None) -> dict | None:
    """
    Popíše chybu pro log tak, aby záznam nenesl hodnoty řádků produkce.

    U chyby PostgreSQL vrátí jen typ, SQLSTATE a názvy schématu, tabulky, sloupce a omezení, které
    PostgreSQL uvádí v diagnostických polích; text chyby vynechá, protože ho cituje nejen ``DETAIL``
    a ``CONTEXT``, ale u chyb převodu typu (``invalid input syntax for type integer: "…"``) i hlavní
    zpráva. U jiné chyby vrátí typ a první řádek jejího textu.

    :param error: Zachycená výjimka, nebo ``None``.
    :return: ``{"type": ..., "pgcode": ...}`` doplněný o přítomná diagnostická pole s názvy objektů,
        u chyby mimo databázi ``{"type": ..., "message": ...}``; ``None`` bez chyby.
    """
    if error is None:
        return None
    if not isinstance(error, psycopg2.Error):
        return {"type": type(error).__name__, "message": next(iter(str(error).splitlines()), "")}
    summary = {"type": type(error).__name__, "pgcode": error.pgcode}
    diag = error.diag
    for name in _DIAGNOSTIC_NAMES:
        value = getattr(diag, name, None)
        if value:
            summary[name] = value
    return summary


def grant_reader_access(cursor, schema: str, reader_role: str) -> None:
    """
    Udělí čtecí roli ``USAGE`` na schéma kopie a ``SELECT`` na všechny jeho tabulky a pohledy.

    :param cursor: Kurzor zapisujícího spojení do databáze kopie.
    :param schema: Název schématu kopie.
    :param reader_role: Název čtecí role.
    """
    cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(_identifier(schema), _identifier(reader_role)))
    cursor.execute(
        sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(_identifier(schema), _identifier(reader_role))
    )


def schema_state(cursor, name: str) -> str:
    """
    Zjistí, zda schéma existuje a zda ho založily úlohy kopie.

    :param cursor: Kurzor spojení do databáze kopie.
    :param name: Název schématu.
    :return: :data:`SCHEMA_MISSING`, :data:`SCHEMA_OWNED` (schéma nese :data:`OWNER_MARKER`),
        nebo :data:`SCHEMA_FOREIGN`.
    """
    cursor.execute("SELECT obj_description(oid, 'pg_namespace') FROM pg_namespace WHERE nspname = %s", (name,))
    row = cursor.fetchone()
    if row is None:
        return SCHEMA_MISSING
    return SCHEMA_OWNED if row[0] == OWNER_MARKER else SCHEMA_FOREIGN


def owned_schemas(cursor) -> list[str]:
    """
    Vrátí názvy všech schémat, která nesou značku :data:`OWNER_MARKER`.

    :param cursor: Kurzor spojení do databáze kopie.
    :return: Seřazené názvy včetně pracovních a vyřazených schémat.
    """
    cursor.execute(
        "SELECT nspname FROM pg_namespace WHERE obj_description(oid, 'pg_namespace') = %s ORDER BY nspname",
        (OWNER_MARKER,),
    )
    return [row[0] for row in cursor.fetchall()]


def published_schemas(cursor) -> list[str]:
    """
    Vrátí zveřejněná schémata kopie: průběžnou kopii a snapshoty se značkou :data:`OWNER_MARKER`.

    :param cursor: Kurzor spojení do databáze kopie.
    :return: Seřazené názvy bez pracovních a vyřazených schémat.
    """
    return [name for name in owned_schemas(cursor) if not name.startswith(_LEFTOVER_PREFIXES)]


def leftover_schemas(cursor) -> list[str]:
    """
    Vrátí pracovní a vyřazená schémata se značkou :data:`OWNER_MARKER`, která čekají na smazání.

    Pracovní schéma patří běžící úloze, nebo zůstalo po přerušené úloze; vyřazené schéma je nahrazená
    verze průběžné kopie. Příští obnova nebo snapshot smaže každé, které žádné jiné spojení nedrží.

    :param cursor: Kurzor spojení do databáze kopie.
    :return: Seřazené názvy pracovních a vyřazených schémat.
    """
    return [name for name in owned_schemas(cursor) if name.startswith(_LEFTOVER_PREFIXES)]


def _identifier(name: str) -> sql.Identifier:
    return sql.Identifier(name)


def _columns(names) -> sql.Composed:
    return sql.SQL(", ").join(sql.Identifier(name) for name in names)


class SchemaBuilder:
    """
    Sestaví schéma kopie z jednoho snapshotu produkce a zveřejní ho.

    :param source_kwargs: Parametry ``psycopg2.connect`` čtecího spojení do produkce.
    :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení do databáze kopie.
    :param tables: Exportované tabulky.
    :param parallel: Počet paralelních pracovních spojení.
    :param should_abort: Volání vracející ``True``, pokud má běh skončit (ztráta zámku importu).
    :param hooks: Volitelná volání pro testy, klíče ``snapshot_exported``, ``tables_loaded``,
        ``before_publish``.
    :ivar warnings: Upozornění posledního běhu ``{"id": ..., "params": ...}`` (např. nesmazané vyřazené
        schéma po zveřejnění).
    """

    def __init__(self, source_kwargs, target_kwargs, tables, parallel=4, should_abort=None, hooks=None):
        """Uloží parametry běhu; spojení se otevírají až v :meth:`build`."""
        self.source_kwargs = source_kwargs
        self.target_kwargs = target_kwargs
        self.tables = list(tables)
        self.parallel = max(1, int(parallel))
        self.should_abort = should_abort or (lambda: False)
        self.hooks = hooks or {}
        self.warnings: list[dict] = []

    def build(self, final_schema: str, replace_existing: bool, reader_role: str | None = None) -> BuildResult:
        """
        Sestaví pracovní schéma a zveřejní ho pod názvem ``final_schema``.

        Před čtením produkce smaže označená pracovní a vyřazená schémata přerušených běhů. Po potvrzeném
        zveřejnění už běh neselže: nesmazané vyřazené schéma jen přidá upozornění do :attr:`warnings`.

        :param final_schema: Název zveřejněného schématu (``aktualni`` nebo název snapshotu).
        :param replace_existing: ``True`` nahradí existující schéma (průběžná kopie); ``False`` selže,
            pokud schéma existuje (snapshot).
        :param reader_role: Čtecí role, které se udělí přístup ke zveřejněnému schématu.
        :return: Výsledek běhu.
        :raises CopyJobError: Při selhání; pracovní schéma je odstraněno a zveřejněná schémata nezměněna.
        """
        started = time.monotonic()
        staging = f"{STAGING_PREFIX}{final_schema}_{uuid.uuid4().hex[:8]}"
        self.warnings = []
        target = leader = None
        try:
            target = self._connect(self.target_kwargs)
            target.autocommit = True
            leader = self._connect(self.source_kwargs)
            self._drop_leftovers(target, (STAGING_PREFIX, RETIRED_PREFIX))
            leader.set_session(isolation_level=extensions.ISOLATION_LEVEL_REPEATABLE_READ, readonly=True)
            with leader.cursor() as cursor:
                cursor.execute("SELECT pg_export_snapshot(), now()")
                snapshot_id, snapshot_at = cursor.fetchone()
            self._hook("snapshot_exported")
            self._create_staging(target, staging)
            results = self._load_tables(snapshot_id, staging)
            leader.rollback()
            self._hook("tables_loaded")
            self._check_abort()
            self._add_constraints(target, staging)
            self._create_views(target, staging)
            self._write_metadata(target, staging, snapshot_at, results, time.monotonic() - started)
            self._hook("before_publish")
            self._check_abort()
            self._publish(target, staging, final_schema, replace_existing, reader_role)
            self._drop_retired_after_publish(target)
            logger.info(
                "core.db_copy.pipeline.build.published",
                extra={"schema": final_schema, "seconds": round(time.monotonic() - started, 1)},
            )
            return BuildResult(final_schema, snapshot_at, time.monotonic() - started, results)
        except BaseException:
            if target is not None:
                self._drop_schema_quietly(target, staging)
            raise
        finally:
            for connection in (leader, target):
                if connection is None:
                    continue
                try:
                    connection.close()
                except psycopg2.Error:
                    pass

    @staticmethod
    def _connect(kwargs):
        connection = psycopg2.connect(**kwargs)
        connection.set_client_encoding("UTF8")
        return connection

    def _hook(self, name: str) -> None:
        callback = self.hooks.get(name)
        if callback is not None:
            callback()

    @staticmethod
    def _create_staging(target, staging: str) -> None:
        """Založí pracovní schéma a v téže transakci ho označí značkou :data:`OWNER_MARKER`."""
        target.autocommit = False
        try:
            with target.cursor() as cursor:
                cursor.execute(sql.SQL("CREATE SCHEMA {}").format(_identifier(staging)))
                cursor.execute(
                    sql.SQL("COMMENT ON SCHEMA {} IS {}").format(_identifier(staging), sql.Literal(OWNER_MARKER))
                )
            target.commit()
        except BaseException:
            target.rollback()
            raise
        finally:
            target.autocommit = True

    def _check_abort(self) -> None:
        if self.should_abort():
            raise CopyAbortedError("core.db_copy.failure.lock_lost")

    def _load_tables(self, snapshot_id: str, staging: str) -> list[TableResult]:
        """Přenese všechny tabulky pracovními spojeními sdílejícími snapshot."""
        pending: queue.Queue = queue.Queue()
        for table in self.tables:
            pending.put(table)
        results: list[TableResult] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker():
            source = target = None
            try:
                source = self._connect(self.source_kwargs)
                source.set_session(isolation_level=extensions.ISOLATION_LEVEL_REPEATABLE_READ, readonly=True)
                with source.cursor() as cursor:
                    cursor.execute("SET TRANSACTION SNAPSHOT %s", (snapshot_id,))
                target = self._connect(self.target_kwargs)
                while not errors:
                    if self.should_abort():
                        raise CopyAbortedError("core.db_copy.failure.lock_lost")
                    try:
                        table = pending.get_nowait()
                    except queue.Empty:
                        return
                    result = self._load_table(source, target, staging, table)
                    with lock:
                        results.append(result)
            except BaseException as error:  # noqa: BLE001 - předává se hlavnímu vláknu
                with lock:
                    errors.append(error)
            finally:
                for connection in (source, target):
                    if connection is not None:
                        try:
                            connection.close()
                        except psycopg2.Error:
                            pass

        threads = [threading.Thread(target=worker, name=f"db-copy-{index}") for index in range(self.parallel)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if errors:
            raise errors[0]
        return sorted(results, key=lambda item: item.key)

    def _load_table(self, source, target, staging: str, table: ExportTable) -> TableResult:
        """Popíše výsledek dotazu, založí tabulku v pracovním schématu a proudově přenese data."""
        started = time.monotonic()
        query = sql.SQL(table.query)
        with source.cursor() as cursor:
            cursor.execute(sql.SQL("SELECT * FROM ({}) AS q LIMIT 0").format(query))
            names = [column.name for column in cursor.description]
            type_codes = [column.type_code for column in cursor.description]
            cursor.execute(
                "SELECT t.oid, format_type(t.oid, NULL), n.nspname FROM pg_type t "
                "JOIN pg_namespace n ON n.oid = t.typnamespace WHERE t.oid = ANY(%s)",
                (list(set(type_codes)),),
            )
            types = {oid: (name if namespace == "pg_catalog" else "text") for oid, name, namespace in cursor.fetchall()}
        definition = sql.SQL(", ").join(
            sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(types.get(code, "text")))
            for name, code in zip(names, type_codes)
        )
        destination = sql.SQL("{}.{}").format(_identifier(staging), _identifier(table.key))
        with target.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE TABLE {} ({})").format(destination, definition))
            rows = self._stream(source, cursor, query, destination)
        target.commit()
        return TableResult(table.key, rows, time.monotonic() - started)

    def _stream(self, source, target_cursor, query, destination) -> int:
        """Proudově přenese výsledek dotazu do cílové tabulky přes omezenou rouru."""
        read_fd, write_fd = os.pipe()
        reader = os.fdopen(read_fd, "rb")
        writer = os.fdopen(write_fd, "wb")
        failures: list[BaseException] = []
        copy_out = sql.SQL("COPY ({}) TO STDOUT").format(query).as_string(source)

        def produce():
            try:
                with source.cursor() as cursor:
                    cursor.copy_expert(copy_out, writer, size=_COPY_CHUNK)
            except BaseException as error:  # noqa: BLE001 - předává se konzumentovi
                failures.append(error)
            finally:
                try:
                    writer.close()
                except OSError:
                    pass

        producer = threading.Thread(target=produce, name="db-copy-producer")
        producer.start()
        try:
            target_cursor.copy_expert(
                sql.SQL("COPY {} FROM STDIN").format(destination).as_string(target_cursor), reader, size=_COPY_CHUNK
            )
            rows = target_cursor.rowcount
        finally:
            reader.close()
            producer.join()
        if failures:
            raise failures[0]
        return rows

    def _add_constraints(self, target, staging: str) -> None:
        """Doplní primární klíče, cizí klíče a indexy cizích klíčů."""
        schema = _identifier(staging)
        with target.cursor() as cursor:
            for table in self.tables:
                if table.primary_key:
                    self._execute_constraint(
                        cursor,
                        table.key,
                        "primary_key",
                        sql.SQL("ALTER TABLE {}.{} ADD PRIMARY KEY ({})").format(
                            schema, _identifier(table.key), _columns(table.primary_key)
                        ),
                    )
            for table in self.tables:
                for foreign_key in table.foreign_keys:
                    self._execute_constraint(
                        cursor,
                        table.key,
                        f"{','.join(foreign_key.columns)}->{foreign_key.table}",
                        sql.SQL(
                            "ALTER TABLE {schema}.{table} ADD FOREIGN KEY ({own}) REFERENCES {schema}.{target} ({ref})"
                        ).format(
                            schema=schema,
                            table=_identifier(table.key),
                            own=_columns(foreign_key.columns),
                            target=_identifier(foreign_key.table),
                            ref=_columns(foreign_key.references),
                        ),
                    )
                    cursor.execute(
                        sql.SQL("CREATE INDEX ON {}.{} ({})").format(
                            schema, _identifier(table.key), _columns(foreign_key.columns)
                        )
                    )

    @staticmethod
    def _execute_constraint(cursor, table_key: str, constraint: str, statement) -> None:
        try:
            cursor.execute(statement)
        except psycopg2.Error as error:
            if is_insufficient_resources(error):
                raise
            raise CopyJobError(
                "core.db_copy.failure.constraint", {"table": table_key, "constraint": constraint}
            ) from error

    def _create_views(self, target, staging: str) -> None:
        """Založí pohledy rozšířené varianty nad tabulkami pracovního schématu."""
        with target.cursor() as cursor:
            cursor.execute(sql.SQL("SET search_path TO {}").format(_identifier(staging)))
            try:
                for table in self.tables:
                    if table.view_query:
                        cursor.execute(
                            sql.SQL("CREATE VIEW {}.{} AS {}").format(
                                _identifier(staging), _identifier(table.key + VIEW_SUFFIX), sql.SQL(table.view_query)
                            )
                        )
            finally:
                cursor.execute("RESET search_path")

    @staticmethod
    def _write_metadata(target, staging: str, snapshot_at, results, seconds: float) -> None:
        """Zapíše do schématu okamžik snapshotu, dobu běhu, verzi aplikace a počty řádků."""
        schema = _identifier(staging)
        with target.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    "CREATE TABLE {}.{} (snapshot_at timestamptz NOT NULL, finished_at timestamptz NOT NULL, "
                    "duration_seconds numeric NOT NULL, app_version text)"
                ).format(schema, _identifier(META_TABLE))
            )
            cursor.execute(
                sql.SQL("INSERT INTO {}.{} VALUES (%s, now(), %s, %s)").format(schema, _identifier(META_TABLE)),
                (snapshot_at, round(seconds, 1), os.environ.get("VERSION", "")),
            )
            cursor.execute(
                sql.SQL(
                    "CREATE TABLE {}.{} (tabulka text PRIMARY KEY, radku bigint NOT NULL, sekund numeric NOT NULL)"
                ).format(schema, _identifier(TABLES_META_TABLE))
            )
            for result in results:
                cursor.execute(
                    sql.SQL("INSERT INTO {}.{} VALUES (%s, %s, %s)").format(schema, _identifier(TABLES_META_TABLE)),
                    (result.key, result.rows, round(result.seconds, 2)),
                )

    def _publish(self, target, staging: str, final_schema: str, replace_existing: bool, reader_role) -> None:
        """
        Zveřejní pracovní schéma v jedné transakci přejmenováním a udělí čtecí roli přístup.

        Transakce běží s časovým limitem zámků :data:`PUBLISH_LOCK_TIMEOUT` a těsně před potvrzením znovu
        ověří zámek importu; běh, který ho ztratil, transakci odvolá a nic nezveřejní. Schéma
        ``final_schema`` bez značky :data:`OWNER_MARKER` nepřejmenuje: u snapshotu je název obsazený,
        u průběžné kopie běh selže s důvodem ``core.db_copy.failure.foreign_schema``.

        :raises CopyAbortedError: Pokud běh před potvrzením ztratil zámek importu.
        :raises CopyJobError: ``core.db_copy.failure.publish_busy``, pokud zámek potřebný ke zveřejnění
            nebylo možné získat do časového limitu.
        """
        retired = f"{RETIRED_PREFIX}{uuid.uuid4().hex[:12]}"
        target.autocommit = False
        try:
            with target.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = %s", (PUBLISH_LOCK_TIMEOUT,))
                state = schema_state(cursor, final_schema)
                if state != SCHEMA_MISSING and not replace_existing:
                    raise CopyJobError("core.db_copy.snapshot.name_taken", {"name": final_schema})
                if state == SCHEMA_FOREIGN:
                    raise CopyJobError("core.db_copy.failure.foreign_schema", {"name": final_schema})
                try:
                    if state == SCHEMA_OWNED:
                        cursor.execute(
                            sql.SQL("ALTER SCHEMA {} RENAME TO {}").format(
                                _identifier(final_schema), _identifier(retired)
                            )
                        )
                    cursor.execute(
                        sql.SQL("ALTER SCHEMA {} RENAME TO {}").format(_identifier(staging), _identifier(final_schema))
                    )
                    if reader_role:
                        grant_reader_access(cursor, final_schema, reader_role)
                except pg_errors.LockNotAvailable as error:
                    raise CopyJobError("core.db_copy.failure.publish_busy", {"name": final_schema}) from error
            self._check_abort()
            target.commit()
        except BaseException:
            target.rollback()
            raise
        finally:
            target.autocommit = True

    def _drop_leftovers(self, target, prefixes: tuple[str, ...], tolerate_errors: bool = False) -> None:
        """
        Smaže označená schémata s danými předponami.

        Schéma, které jiné spojení drží déle než :data:`DROP_LOCK_TIMEOUT`, nechá na příští běh a přidá
        upozornění ``core.db_copy.warning.schema_busy`` s jeho názvem.

        :param target: Spojení do databáze kopie v režimu autocommit.
        :param prefixes: Předpony názvů mazaných schémat.
        :param tolerate_errors: ``True`` selhání smazání jednoho schématu jen zaloguje souhrnem chyby
            a upozorněním ``core.db_copy.warning.retired_cleanup`` a pokračuje dalším schématem;
            ``False`` chybu předá dál.
        :raises psycopg2.Error: Při selhání smazání bez ``tolerate_errors`` nebo při selhání výpisu schémat.
        """
        with target.cursor() as cursor:
            names = [name for name in owned_schemas(cursor) if name.startswith(prefixes)]
        for name in names:
            try:
                dropped = drop_schema(target, name, missing_ok=True, busy_ok=True)
            except (psycopg2.Error, CopyJobError) as error:
                if not tolerate_errors:
                    raise
                self._warn_retired_cleanup_failed(name, error)
                continue
            if not dropped:
                self._warn({"id": "core.db_copy.warning.schema_busy", "params": {"schema": name}})

    def _drop_retired_after_publish(self, target) -> None:
        """Po zveřejnění smaže vyřazená schémata; selhání jen zapíše jako upozornění a běh zůstane úspěšný."""
        try:
            self._drop_leftovers(target, (RETIRED_PREFIX,), tolerate_errors=True)
        except psycopg2.Error as error:
            self._warn_retired_cleanup_failed(None, error)

    def _warn_retired_cleanup_failed(self, schema: str | None, error: BaseException) -> None:
        logger.warning(
            "core.db_copy.pipeline.retired_cleanup_failed", extra={"schema": schema, "cause": error_summary(error)}
        )
        self._warn({"id": "core.db_copy.warning.retired_cleanup", "params": {}})

    def _warn(self, warning: dict) -> None:
        if warning not in self.warnings:
            self.warnings.append(warning)

    @staticmethod
    def _drop_schema_quietly(target, name: str) -> None:
        try:
            if target.closed:
                return
            if not target.autocommit:
                target.rollback()
                target.autocommit = True
            drop_schema(target, name, missing_ok=True, busy_ok=True)
        except (psycopg2.Error, CopyJobError) as error:
            logger.warning(
                "core.db_copy.pipeline.staging_cleanup_failed", extra={"schema": name, "cause": error_summary(error)}
            )


def drop_schema(target, name: str, missing_ok: bool = False, busy_ok: bool = False) -> bool:
    """
    Smaže schéma kopie se vším obsahem; schéma bez značky :data:`OWNER_MARKER` nesmaže.

    :param target: Spojení do databáze kopie v režimu autocommit.
    :param name: Název schématu.
    :param missing_ok: Nevadí, pokud schéma neexistuje.
    :param busy_ok: Pokud schéma drží jiné spojení a zámek nelze získat do ``DROP_LOCK_TIMEOUT``,
        vrátí ``False`` místo chyby.
    :return: ``True``, pokud bylo schéma smazáno (nebo neexistovalo a ``missing_ok``).
    :raises CopyJobError: ``core.db_copy.snapshot.not_found`` u chybějícího schématu bez ``missing_ok``,
        ``core.db_copy.snapshot.not_owned`` u schématu, které úlohy kopie nezaložily,
        ``core.db_copy.snapshot.busy`` při obsazeném schématu bez ``busy_ok``.
    """
    statement = sql.SQL("DROP SCHEMA {} {} CASCADE").format(
        sql.SQL("IF EXISTS") if missing_ok else sql.SQL(""), _identifier(name)
    )
    with target.cursor() as cursor:
        state = schema_state(cursor, name)
        if state == SCHEMA_MISSING:
            if missing_ok:
                return True
            raise CopyJobError("core.db_copy.snapshot.not_found", {"name": name})
        if state == SCHEMA_FOREIGN:
            raise CopyJobError("core.db_copy.snapshot.not_owned", {"name": name})
        cursor.execute("SET lock_timeout = %s", (DROP_LOCK_TIMEOUT,))
        try:
            cursor.execute(statement)
            return True
        except pg_errors.LockNotAvailable as error:
            if busy_ok:
                logger.info("core.db_copy.pipeline.drop_schema_busy", extra={"schema": name})
                return False
            raise CopyJobError("core.db_copy.snapshot.busy", {"name": name}) from error
        finally:
            cursor.execute("RESET lock_timeout")

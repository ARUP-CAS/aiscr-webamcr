"""
Úlohy kopie DB: obnova průběžné kopie, pojmenovaný snapshot, smazání snapshotu a plánovaná obnova.

Každá úloha drží globální zámek hromadného importu (``RedisConnector.IMPORT_DATA_LOCK_KEY``) s tokenem
začínajícím ``db_copy:``; tím se úlohy kopie vylučují s importem i navzájem. Zámek se uvolní vždy,
když úloha skončí. Stav úlohy pro stránku kopie v administraci (běžící úloha, poslední selhání,
upozornění) je jen pomocný zápis do Redis: jeho selhání se zaloguje a výsledek úlohy ani uvolnění
zámku neovlivní.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

import psycopg2
from core.connectors import RedisConnector
from core.db_copy import access, config, pipeline
from django.utils import timezone
from psycopg2 import errors as pg_errors
from psycopg2 import sql
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

LOCK_TOKEN_PREFIX = "db_copy:"
LOCK_TTL_SECONDS = 15 * 60
HEARTBEAT_SECONDS = 60
STATUS_RUNNING_KEY = "db_copy_status_running"
STATUS_FAILURE_KEY = "db_copy_status_last_failure"
STATUS_WARNINGS_KEY = "db_copy_status_last_warnings"
STATUS_TTL_SECONDS = 60 * 60 * 24 * 60
#: Předpona klíče, kterým tik plánovače zabírá den plánované obnovy (``<předpona>:<YYYY-MM-DD>``).
SCHEDULE_CLAIM_KEY_PREFIX = "db_copy_schedule_claim"
SCHEDULE_CLAIM_TTL_SECONDS = 60 * 60 * 24 * 2
TARGET_CONNECT_TIMEOUT = 10
#: Časový limit zámků pro zjištění velikosti schématu, které čeká na smazání, na stránce kopie.
OVERVIEW_LOCK_TIMEOUT = "1s"
#: Druh schématu čekajícího na smazání: pracovní schéma běžící nebo přerušené úlohy.
LEFTOVER_STAGING = "staging"
#: Druh schématu čekajícího na smazání: nahrazená verze průběžné kopie.
LEFTOVER_RETIRED = "retired"

_LOCK_HELD_BY_OTHER_SESSION = (
    "l.granted AND l.pid <> pg_backend_pid() "
    "AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)
#: Schémata ze seznamu ``%(names)s``, na nichž nebo na jejichž tabulce či pohledu drží jiné spojení zámek.
_HELD_SCHEMAS = (
    "SELECT n.nspname FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    f"WHERE l.locktype = 'relation' AND {_LOCK_HELD_BY_OTHER_SESSION} AND n.nspname = ANY(%(names)s) "
    "UNION SELECT n.nspname FROM pg_locks l JOIN pg_namespace n ON n.oid = l.objid "
    "WHERE l.locktype = 'object' AND l.classid = 'pg_namespace'::regclass "
    f"AND {_LOCK_HELD_BY_OTHER_SESSION} AND n.nspname = ANY(%(names)s)"
)

JOB_REFRESH = "refresh"
JOB_SNAPSHOT = "snapshot"
JOB_DELETE_SNAPSHOT = "delete_snapshot"


@dataclass
class JobOutcome:
    """
    Výsledek pokusu o úlohu kopie DB.

    :ivar started: ``False``, pokud úloha nezačala (nenastaveno, obsazeno, neplatný název, chyba před získáním zámku).
    :ivar succeeded: ``True`` při úspěchu.
    :ivar reason: Důvod neúspěchu ``{"id": ..., "params": ...}``, nebo ``None``.
    :ivar result: Výsledek sestavení schématu, pokud nějaké proběhlo.
    :ivar warnings: Upozornění (např. chybějící čtecí účet).
    """

    started: bool
    succeeded: bool = False
    reason: dict | None = None
    result: pipeline.BuildResult | None = None
    warnings: list[dict] = field(default_factory=list)


def _reason(reason_id: str, params: dict | None = None) -> dict:
    return {"id": reason_id, "params": params or {}}


def _bookkeep(action: str, operation) -> None:
    """Provede pomocný zápis stavu do Redis; selhání jen zaloguje."""
    try:
        operation()
    except RedisError as error:
        logger.warning("core.db_copy.jobs.status_write_failed", extra={"action": action, "error": str(error)})


def lock_holder(connection) -> str | None:
    """
    Zjistí, kdo drží zámek importu.

    :param connection: Redis spojení s dekódovanými odpověďmi.
    :return: ``"copy"`` pro úlohu kopie DB, ``"import"`` pro hromadný import, ``None`` bez zámku.
    """
    token = connection.get(RedisConnector.IMPORT_DATA_LOCK_KEY)
    if not token:
        return None
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return "copy" if token.startswith(LOCK_TOKEN_PREFIX) else "import"


class _ImportLock:
    """Zámek importu držený úlohou kopie, obnovovaný vláknem na pozadí spolu se stavem běžící úlohy."""

    def __init__(self, connection, job: str, heartbeat_seconds: float):
        self.connection = connection
        self.token = f"{LOCK_TOKEN_PREFIX}{job}:{uuid.uuid4().hex}"
        self.heartbeat_seconds = heartbeat_seconds
        self.lost = False
        self._stop = threading.Event()
        self._thread = None

    def acquire(self) -> bool:
        if not RedisConnector.acquire_import_lock(self.connection, self.token, LOCK_TTL_SECONDS):
            return False
        self._thread = threading.Thread(target=self._beat, name="db-copy-lock-heartbeat", daemon=True)
        self._thread.start()
        return True

    def _beat(self) -> None:
        while not self._stop.wait(self.heartbeat_seconds):
            try:
                refreshed = RedisConnector.refresh_import_lock(self.connection, self.token, LOCK_TTL_SECONDS)
            except Exception as error:  # noqa: BLE001 - výpadek Redis = ztráta jistoty zámku
                logger.warning("core.db_copy.jobs.lock_refresh_failed", extra={"error": str(error)})
                refreshed = False
            if not refreshed:
                self.lost = True
                logger.error("core.db_copy.jobs.lock_lost", extra={"token": self.token})
                return
            _bookkeep("running_renew", lambda: self.connection.expire(STATUS_RUNNING_KEY, LOCK_TTL_SECONDS))

    def release(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        try:
            RedisConnector.release_import_lock(self.connection, self.token)
        except Exception as error:  # noqa: BLE001 - token-checked, TTL zámek dobije
            logger.warning("core.db_copy.jobs.lock_release_failed", extra={"error": str(error)})


def _redis():
    return RedisConnector.get_connection_decode()


def _target_kwargs(copy_settings) -> dict:
    return {**config.target_connection_kwargs(copy_settings), "connect_timeout": TARGET_CONNECT_TIMEOUT}


def _run(job: str, work, name: str | None = None, heartbeat_seconds: float = HEARTBEAT_SECONDS) -> JobOutcome:
    """
    Společný průběh úlohy: nastavení, zámek, stav, zpracování chyb; zámek uvolní vždy.

    Chyba při čtení nastavení, získání zámku importu nebo zjištění jeho držitele se zaloguje jako
    selhání úlohy a vrátí jako nezačatá úloha s důvodem místo výjimky, takže plánovač uvolní zábor dne.
    """
    try:
        copy_settings = config.load_settings()
        if copy_settings is None:
            return JobOutcome(started=False, reason=_reason("core.db_copy.not_configured"))
        redis = _redis()
        lock = _ImportLock(redis, job, heartbeat_seconds)
        if not lock.acquire():
            busy = "core.db_copy.busy.copy" if lock_holder(redis) == "copy" else "core.db_copy.busy.import"
            logger.info("core.db_copy.jobs.busy", extra={"job": job, "reason": busy})
            return JobOutcome(started=False, reason=_reason(busy))
    except Exception as error:  # noqa: BLE001 - úloha, která nezačala, se hlásí výsledkem, ne výjimkou
        return JobOutcome(started=False, reason=_failure_reason(job, error))
    try:
        return _run_locked(job, work, name, copy_settings, redis, lock)
    finally:
        lock.release()


def _run_locked(job: str, work, name, copy_settings, redis, lock: _ImportLock) -> JobOutcome:
    """Průběh úlohy s drženým zámkem; stav běžící úlohy nese token zámku a maže se jen s ním."""
    running = json.dumps({"job": job, "name": name, "started_at": timezone.now().isoformat(), "token": lock.token})
    _bookkeep("running", lambda: redis.set(STATUS_RUNNING_KEY, running, ex=LOCK_TTL_SECONDS))
    try:
        logger.info("core.db_copy.jobs.start", extra={"job": job, "snapshot": name})
        try:
            result, warnings = work(copy_settings, lock)
        except Exception as error:  # noqa: BLE001 - každé selhání se zaznamená pro administraci
            reason = _failure_reason(job, error)
            failure = json.dumps({"job": job, "name": name, "at": timezone.now().isoformat(), "reason": reason})
            _bookkeep("failure", lambda: redis.set(STATUS_FAILURE_KEY, failure, ex=STATUS_TTL_SECONDS))
            return JobOutcome(started=True, reason=reason)
        _bookkeep("success", lambda: _record_success(redis, warnings))
        logger.info("core.db_copy.jobs.success", extra={"job": job, "snapshot": name, "warnings": len(warnings)})
        return JobOutcome(started=True, succeeded=True, result=result, warnings=warnings)
    finally:
        _bookkeep("running_cleanup", lambda: RedisConnector.delete_if_value_matches(redis, STATUS_RUNNING_KEY, running))


def _record_success(redis, warnings: list[dict]) -> None:
    redis.delete(STATUS_FAILURE_KEY)
    redis.set(STATUS_WARNINGS_KEY, json.dumps(warnings), ex=STATUS_TTL_SECONDS)


def _database_error_in_chain(error: BaseException | None) -> bool:
    """Zjistí, zda výjimka nebo některá z jejích příčin či kontextů je chyba PostgreSQL."""
    seen = set()
    while error is not None and id(error) not in seen:
        if isinstance(error, psycopg2.Error):
            return True
        seen.add(id(error))
        error = error.__cause__ or error.__context__
    return False


def _failure_reason(job: str, error: BaseException) -> dict:
    """
    Převede výjimku na důvod pro administraci a zaloguje ji na úrovni error.

    Chyby PostgreSQL se logují jen souhrnem z :func:`core.db_copy.pipeline.error_summary` a bez
    tracebacku: jejich text, a u chyb převodu typu i hlavní zpráva, může nést hodnoty řádků produkce.
    """
    if pipeline.is_insufficient_resources(error):
        logger.error(
            "core.db_copy.jobs.insufficient_resources", extra={"job": job, "cause": pipeline.error_summary(error)}
        )
        return _reason("core.db_copy.failure.insufficient_resources")
    if isinstance(error, pipeline.CopyJobError):
        logger.error(
            "core.db_copy.jobs.failed",
            extra={
                "job": job,
                "reason": error.reason_id,
                "params": error.params,
                "cause": pipeline.error_summary(error.__cause__),
            },
        )
        return _reason(error.reason_id, error.params)
    if isinstance(error, config.CopyConfigurationError):
        logger.error("core.db_copy.jobs.configuration_error", extra={"job": job, "error": str(error)})
        return _reason("core.db_copy.failure.configuration", {"detail": str(error)})
    if _database_error_in_chain(error):
        logger.error("core.db_copy.jobs.unexpected_error", extra={"job": job, "cause": pipeline.error_summary(error)})
    else:
        logger.exception("core.db_copy.jobs.unexpected_error", extra={"job": job})
    return _reason("core.db_copy.failure.unexpected", {"error": type(error).__name__})


def _ordered_tables(copy_settings) -> list[pipeline.ExportTable]:
    """Seřadí tabulky od nejdelšího přenosu podle posledního běhu; bez historie ponechá pořadí manifestu."""
    tables = pipeline.load_export_tables()
    try:
        with psycopg2.connect(**_target_kwargs(copy_settings)) as connection, connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("SELECT tabulka, sekund FROM {}.{}").format(
                    sql.Identifier(pipeline.ROLLING_SCHEMA), sql.Identifier(pipeline.TABLES_META_TABLE)
                )
            )
            durations = dict(cursor.fetchall())
        connection.close()
    except psycopg2.Error:
        return tables
    return sorted(tables, key=lambda table: float(durations.get(table.key, 0)), reverse=True)


def _sync_reader_access(target_kwargs: dict, copy_settings) -> list[dict]:
    """Sladí čtecí přístup před čtením produkce; selhání úlohu ukončí dřív, než cokoli zveřejní."""
    try:
        return access.sync_reader_access(target_kwargs, copy_settings)
    except psycopg2.Error as error:
        if pipeline.is_insufficient_resources(error):
            raise
        raise pipeline.CopyJobError(
            "core.db_copy.failure.reader_access", {"role": copy_settings.reader_role}
        ) from error


def _build(copy_settings, lock, final_schema: str, replace_existing: bool, hooks=None, tables=None):
    target_kwargs = _target_kwargs(copy_settings)
    if not access.reader_role_exists(target_kwargs, copy_settings.reader_role):
        raise pipeline.CopyJobError("core.db_copy.failure.missing_reader_role", {"role": copy_settings.reader_role})
    warnings = _sync_reader_access(target_kwargs, copy_settings)
    builder = pipeline.SchemaBuilder(
        config.production_connection_kwargs(),
        target_kwargs,
        tables if tables is not None else _ordered_tables(copy_settings),
        parallel=copy_settings.parallel_connections,
        should_abort=lambda: lock.lost,
        hooks=hooks,
    )
    result = builder.build(final_schema, replace_existing=replace_existing, reader_role=copy_settings.reader_role)
    return result, warnings + builder.warnings


def run_refresh(
    trigger: str = "manual",
    hooks=None,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
    tables=None,
) -> JobOutcome:
    """
    Obnoví průběžnou kopii (schéma ``aktualni``).

    :param trigger: ``"manual"`` z administrace, ``"schedule"`` z plánovače (jen pro log).
    :param hooks: Volání pro testy předaná :class:`core.db_copy.pipeline.SchemaBuilder`.
    :param heartbeat_seconds: Interval obnovy zámku importu.
    :param tables: Tabulky místo definic z manifestu (pro testy).
    :return: Výsledek úlohy.
    """
    logger.info("core.db_copy.jobs.refresh.requested", extra={"trigger": trigger})
    return _run(
        JOB_REFRESH,
        lambda copy_settings, lock: _build(copy_settings, lock, pipeline.ROLLING_SCHEMA, True, hooks, tables),
        heartbeat_seconds=heartbeat_seconds,
    )


def run_snapshot(name: str, hooks=None, heartbeat_seconds: float = HEARTBEAT_SECONDS, tables=None) -> JobOutcome:
    """
    Vytvoří pojmenovaný snapshot jako samostatné schéma.

    :param name: Název snapshotu (schématu).
    :param hooks: Volání pro testy předaná :class:`core.db_copy.pipeline.SchemaBuilder`.
    :param heartbeat_seconds: Interval obnovy zámku importu.
    :param tables: Tabulky místo definic z manifestu (pro testy).
    :return: Výsledek úlohy; neplatný nebo obsazený název vrátí nezačatou úlohu s důvodem.
    """
    try:
        pipeline.validate_snapshot_name(name)
    except pipeline.CopyJobError as error:
        return JobOutcome(started=False, reason=_reason(error.reason_id, error.params))
    if snapshot_name_taken(name):
        return JobOutcome(started=False, reason=_reason("core.db_copy.snapshot.name_taken", {"name": name}))
    return _run(
        JOB_SNAPSHOT,
        lambda copy_settings, lock: _build(copy_settings, lock, name, False, hooks, tables),
        name=name,
        heartbeat_seconds=heartbeat_seconds,
    )


def delete_snapshot(name: str) -> JobOutcome:
    """
    Smaže pojmenovaný snapshot.

    :param name: Název snapshotu.
    :return: Výsledek úlohy; snapshot čtený jiným spojením vrátí důvod ``core.db_copy.snapshot.busy``
        a schéma, které úlohy kopie nezaložily, důvod ``core.db_copy.snapshot.not_owned``.
    """
    try:
        pipeline.validate_snapshot_name(name)
    except pipeline.CopyJobError as error:
        return JobOutcome(started=False, reason=_reason(error.reason_id, error.params))

    def work(copy_settings, lock):
        connection = psycopg2.connect(**_target_kwargs(copy_settings))
        connection.autocommit = True
        try:
            pipeline.drop_schema(connection, name)
        except pg_errors.InvalidSchemaName as error:
            raise pipeline.CopyJobError("core.db_copy.snapshot.not_found", {"name": name}) from error
        finally:
            connection.close()
        return None, []

    return _run(JOB_DELETE_SNAPSHOT, work, name=name)


def _schema_sizes(cursor, names: list[str]) -> dict[str, int]:
    """Velikost schémat v bajtech: součet ``pg_total_relation_size`` jejich tabulek včetně indexů a TOAST."""
    cursor.execute(
        "SELECT n.nspname, COALESCE(SUM(pg_total_relation_size(c.oid)), 0) FROM pg_namespace n "
        "LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relkind IN ('r', 'm') "
        "WHERE n.nspname = ANY(%s) GROUP BY n.nspname ORDER BY n.nspname",
        (names,),
    )
    return {name: int(size) for name, size in cursor.fetchall()}


def _schema_inventory(cursor) -> list[dict]:
    """Zveřejněná schémata kopie s velikostí a metadaty běhu."""
    names = pipeline.published_schemas(cursor)
    if not names:
        return []
    schemas = []
    for name, size in _schema_sizes(cursor, names).items():
        info = {
            "name": name,
            "size_bytes": size,
            "snapshot_at": None,
            "finished_at": None,
            "duration_seconds": None,
        }
        try:
            cursor.execute(
                sql.SQL("SELECT snapshot_at, finished_at, duration_seconds FROM {}.{}").format(
                    sql.Identifier(name), sql.Identifier(pipeline.META_TABLE)
                )
            )
            row = cursor.fetchone()
            if row:
                info.update(snapshot_at=row[0], finished_at=row[1], duration_seconds=float(row[2]))
        except psycopg2.Error:
            cursor.connection.rollback()
        schemas.append(info)
    return schemas


def _leftover_inventory(cursor) -> list[dict]:
    """
    Pracovní a vyřazená schémata kopie, která čekají na smazání, s velikostí a tím, zda je drží jiné spojení.

    Schéma drží jiné spojení, pokud má zámek na schématu nebo na některé jeho tabulce; takový zámek
    nechá smazání schématu čekat. Velikost se zjišťuje s časovým limitem zámků
    :data:`OVERVIEW_LOCK_TIMEOUT`, protože ji výhradní zámek (klíče běžící úlohy, rozpracované
    smazání) jinak blokuje; schéma, jehož velikost se v limitu nezjistí, má velikost ``None``.
    """
    names = pipeline.leftover_schemas(cursor)
    if not names:
        return []
    cursor.execute(_HELD_SCHEMAS, {"names": names})
    held = {row[0] for row in cursor.fetchall()}
    cursor.execute("SET LOCAL lock_timeout = %s", (OVERVIEW_LOCK_TIMEOUT,))
    leftovers = []
    for name in names:
        cursor.execute("SAVEPOINT db_copy_leftover_size")
        try:
            size = _schema_sizes(cursor, [name]).get(name, 0)
            cursor.execute("RELEASE SAVEPOINT db_copy_leftover_size")
        except pg_errors.LockNotAvailable:
            cursor.execute("ROLLBACK TO SAVEPOINT db_copy_leftover_size")
            size = None
        kind = LEFTOVER_STAGING if name.startswith(pipeline.STAGING_PREFIX) else LEFTOVER_RETIRED
        leftovers.append({"name": name, "kind": kind, "size_bytes": size, "held": name in held})
    return leftovers


def _first_line(error: BaseException) -> str:
    """První řádek textu výjimky; další řádky libpq jen radí (např. „Is the server running…“)."""
    return next(iter(str(error).splitlines()), "")


def _overview_failure(reason: dict) -> dict:
    """
    Sestaví přehled databáze kopie, kterou nelze přečíst: bez průběžné kopie, snapshotů a zbylých schémat.

    :param reason: Důvod pro stránku kopie ``{"id": ..., "params": ...}``.
    :return: Přehled ve tvaru výsledku :func:`target_overview` s důvodem v položce ``error``.
    """
    return {"rolling": None, "snapshots": [], "leftovers": [], "error": reason}


def target_overview(copy_settings) -> dict:
    """
    Načte z databáze kopie stav průběžné kopie, seznam snapshotů a schémata čekající na smazání.

    Vypisuje jen schémata, která založily úlohy kopie; jiná schémata databáze kopie vynechá.

    Když databázi kopie nelze přečíst, vrátí důvod pro stránku kopie. Spojení se otevírá zvlášť od
    dotazů: text chyby při otevírání spojení (hostitel, port, účet, databáze, důvod odmítnutí) se
    ukáže, protože mu nepředchází žádný dotaz a nemůže tedy nést řádek kopie, a heslo libpq do
    zprávy nevkládá. Chyba dotazu se ukáže jen typem a zaloguje souhrnem
    :func:`core.db_copy.pipeline.error_summary` bez textu zprávy.

    :param copy_settings: Ověřené nastavení kopie DB.
    :return: ``{"rolling": {...} | None, "snapshots": [...], "leftovers": [...], "error": None | dict}``;
        položka ``leftovers`` má klíče ``name``, ``kind`` (:data:`LEFTOVER_STAGING` nebo
        :data:`LEFTOVER_RETIRED`), ``size_bytes`` (``None``, pokud ji výhradní zámek nedovolil zjistit)
        a ``held`` (schéma drží jiné spojení). Položka ``error`` je důvod ``{"id": ..., "params": ...}``:
        ``core.db_copy.failure.configuration`` se zprávou o chybějícím heslu v ``detail``,
        ``core.db_copy.failure.connection`` s prvním řádkem chyby spojení v ``detail``, nebo
        ``core.db_copy.failure.unexpected`` s typem chyby dotazu v ``error``.
    """
    try:
        connection = psycopg2.connect(**_target_kwargs(copy_settings))
    except config.CopyConfigurationError as error:
        return _overview_failure(_reason("core.db_copy.failure.configuration", {"detail": str(error)}))
    except psycopg2.Error as error:
        return _overview_failure(_reason("core.db_copy.failure.connection", {"detail": _first_line(error)}))
    try:
        with connection, connection.cursor() as cursor:
            schemas = _schema_inventory(cursor)
            leftovers = _leftover_inventory(cursor)
    except psycopg2.Error as error:
        logger.warning("core.db_copy.jobs.overview_failed", extra={"cause": pipeline.error_summary(error)})
        return _overview_failure(_reason("core.db_copy.failure.unexpected", {"error": type(error).__name__}))
    finally:
        connection.close()
    rolling = next((item for item in schemas if item["name"] == pipeline.ROLLING_SCHEMA), None)
    snapshots = [item for item in schemas if item["name"] != pipeline.ROLLING_SCHEMA]
    return {"rolling": rolling, "snapshots": snapshots, "leftovers": leftovers, "error": None}


def snapshot_name_taken(name: str) -> bool:
    """
    Zjistí, zda v databázi kopie už existuje schéma daného názvu, ať ho založily úlohy kopie, nebo ne.

    :param name: Ověřený název snapshotu.
    :return: ``True``, pokud schéma existuje; ``False`` i tehdy, když kopie není nastavená nebo dostupná
        (obsazený název pak odmítne až zveřejnění).
    """
    copy_settings = config.load_settings()
    if copy_settings is None:
        return False
    try:
        with psycopg2.connect(**_target_kwargs(copy_settings)) as connection, connection.cursor() as cursor:
            taken = pipeline.schema_state(cursor, name) != pipeline.SCHEMA_MISSING
        connection.close()
    except (psycopg2.Error, config.CopyConfigurationError):
        return False
    return taken


def rolling_finished_at(copy_settings) -> datetime | None:
    """
    Načte konec poslední úspěšné obnovy z metadat průběžné kopie.

    :param copy_settings: Ověřené nastavení kopie DB.
    :return: Čas ``finished_at`` z ``_kopie_info`` schématu ``aktualni``, nebo ``None``, pokud průběžná
        kopie neexistuje nebo cílová databáze není dostupná.
    """
    try:
        with psycopg2.connect(**_target_kwargs(copy_settings)) as connection, connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("SELECT finished_at FROM {}.{}").format(
                    sql.Identifier(pipeline.ROLLING_SCHEMA), sql.Identifier(pipeline.META_TABLE)
                )
            )
            row = cursor.fetchone()
        connection.close()
    except (psycopg2.Error, config.CopyConfigurationError):
        return None
    return row[0] if row else None


def status(connection=None) -> dict:
    """
    Vrátí stav úloh kopie pro administraci.

    Úloha kopie běží, dokud zámek importu drží token ``db_copy:``; uložený stav běžící úlohy doplní jen
    druh, název a začátek úlohy.

    :param connection: Redis spojení s dekódovanými odpověďmi; bez něj se použije výchozí.
    :return: ``{"running": dict | None, "last_failure": dict | None, "warnings": list, "lock_holder": str | None}``.
    """
    redis = connection if connection is not None else _redis()

    def load(key):
        raw = redis.get(key)
        return json.loads(raw) if raw else None

    holder = lock_holder(redis)
    running = None
    if holder == "copy":
        running = load(STATUS_RUNNING_KEY) or {"job": None, "name": None, "started_at": None}
    return {
        "running": running,
        "last_failure": load(STATUS_FAILURE_KEY),
        "warnings": load(STATUS_WARNINGS_KEY) or [],
        "lock_holder": holder,
    }


def schedule_due(
    now: datetime,
    refresh_time: tuple[int, int] | None,
    last_success_at: datetime | None,
    attempted_on: date | None = None,
) -> bool:
    """
    Rozhodne, zda je plánovaná obnova na řadě.

    Obnova je na řadě, jakmile dnes uplynul nastavený čas, poslední úspěšná obnova skončila před ním
    a dnes ještě žádný tik plánovanou obnovu nezabral.

    :param now: Aktuální čas (aware).
    :param refresh_time: Nastavený čas ``(hodina, minuta)``, nebo ``None`` bez plánu.
    :param last_success_at: Konec poslední úspěšné obnovy (aware), nebo ``None``.
    :param attempted_on: Den, který tik naposledy zabral pro plánovanou obnovu, nebo ``None``.
    :return: ``True``, pokud se má obnova spustit.
    """
    if refresh_time is None:
        return False
    local_now = timezone.localtime(now)
    scheduled = local_now.replace(hour=refresh_time[0], minute=refresh_time[1], second=0, microsecond=0)
    if local_now < scheduled or attempted_on == local_now.date():
        return False
    return last_success_at is None or last_success_at < scheduled


def schedule_claim_key(day: date) -> str:
    """
    Vrátí klíč Redis, kterým tik plánovače zabírá daný den plánované obnovy.

    :param day: Den plánované obnovy v časové zóně aplikace.
    :return: ``db_copy_schedule_claim:<YYYY-MM-DD>``.
    """
    return f"{SCHEDULE_CLAIM_KEY_PREFIX}:{day.isoformat()}"


def _claimed(redis, day: date) -> bool:
    """Zda je den plánované obnovy už zabraný; nečitelný Redis se bere jako nezabraný."""
    try:
        return redis.get(schedule_claim_key(day)) is not None
    except RedisError:
        return False


def schedule_tick(now: datetime | None = None) -> JobOutcome | None:
    """
    Plánovač: spustí obnovu, pokud je na řadě; jinak nic nedělá.

    Před spuštěním obnovy tik zabere dnešní den zápisem do Redis, který uspěje jen pro první tik dne
    (``SET NX``); ze dvou souběžných tiků tak obnovu spustí nejvýš jeden. Zabraný den zůstane, jakmile
    obnova začne, takže další tiky téhož dne obnovu nespustí, ani když selhala. Obnova, která nezačala
    (zámek drží import, chybí nastavení, čtení nastavení nebo zámku selhalo dřív, než obnova zámek
    držela), zábor uvolní a zkusí se při dalším tiku.

    :param now: Aktuální čas pro testy.
    :return: Výsledek obnovy, nebo ``None``, pokud obnova nebyla na řadě nebo den zabral jiný tik.
    """
    copy_settings = config.load_settings()
    if copy_settings is None or copy_settings.refresh_time is None:
        return None
    now = now or timezone.now()
    day = timezone.localtime(now).date()
    redis = _redis()
    attempted_on = day if _claimed(redis, day) else None
    # Čas a dnešní pokus se ověří dřív, než se tik zeptá databáze kopie na poslední úspěšnou obnovu.
    if not schedule_due(now, copy_settings.refresh_time, None, attempted_on):
        return None
    if not schedule_due(now, copy_settings.refresh_time, rolling_finished_at(copy_settings), attempted_on):
        return None
    claim = uuid.uuid4().hex
    try:
        claimed = redis.set(schedule_claim_key(day), claim, nx=True, ex=SCHEDULE_CLAIM_TTL_SECONDS)
    except RedisError as error:
        logger.warning("core.db_copy.jobs.schedule_claim_failed", extra={"error": str(error)})
        return None
    if not claimed:
        return None
    outcome = run_refresh(trigger="schedule")
    if not outcome.started:
        _bookkeep(
            "schedule_release",
            lambda: RedisConnector.delete_if_value_matches(redis, schedule_claim_key(day), claim),
        )
        logger.info("core.db_copy.jobs.schedule_skipped", extra={"reason": (outcome.reason or {}).get("id")})
    return outcome


__all__ = [
    "JobOutcome",
    "delete_snapshot",
    "lock_holder",
    "rolling_finished_at",
    "run_refresh",
    "run_snapshot",
    "schedule_claim_key",
    "schedule_due",
    "schedule_tick",
    "snapshot_name_taken",
    "status",
    "target_overview",
]

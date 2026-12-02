"""
Úlohy kopie DB: obnova průběžné kopie, pojmenovaný snapshot, smazání snapshotu a plánovaná obnova.

Každá úloha drží globální zámek hromadného importu (``RedisConnector.IMPORT_DATA_LOCK_KEY``) s tokenem
začínajícím ``db_copy:``; tím se úlohy kopie vylučují s importem i navzájem. Výsledky
a selhání se ukládají pro stránku kopie v administraci.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime

import psycopg2
from core.connectors import RedisConnector
from core.db_copy import access, config, pipeline
from django.utils import timezone
from psycopg2 import errors as pg_errors
from psycopg2 import sql

logger = logging.getLogger(__name__)

LOCK_TOKEN_PREFIX = "db_copy:"
LOCK_TTL_SECONDS = 15 * 60
HEARTBEAT_SECONDS = 60
STATUS_RUNNING_KEY = "db_copy_status_running"
STATUS_FAILURE_KEY = "db_copy_status_last_failure"
STATUS_WARNINGS_KEY = "db_copy_status_last_warnings"
STATUS_TTL_SECONDS = 60 * 60 * 24 * 60
TARGET_CONNECT_TIMEOUT = 10

JOB_REFRESH = "refresh"
JOB_SNAPSHOT = "snapshot"
JOB_DELETE_SNAPSHOT = "delete_snapshot"


@dataclass
class JobOutcome:
    """
    Výsledek pokusu o úlohu kopie DB.

    :ivar started: ``False``, pokud úloha vůbec nezačala (nenastaveno, obsazeno, neplatný název).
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
    """Zámek importu držený úlohou kopie, obnovovaný vláknem na pozadí."""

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
    """Společný průběh úlohy: nastavení, zámek, stav, zpracování chyb."""
    copy_settings = config.load_settings()
    if copy_settings is None:
        return JobOutcome(started=False, reason=_reason("core.db_copy.not_configured"))
    redis = _redis()
    lock = _ImportLock(redis, job, heartbeat_seconds)
    if not lock.acquire():
        busy = "core.db_copy.busy.copy" if lock_holder(redis) == "copy" else "core.db_copy.busy.import"
        logger.info("core.db_copy.jobs.busy", extra={"job": job, "reason": busy})
        return JobOutcome(started=False, reason=_reason(busy))
    started_at = timezone.now()
    redis.set(
        STATUS_RUNNING_KEY,
        json.dumps({"job": job, "name": name, "started_at": started_at.isoformat()}),
        ex=LOCK_TTL_SECONDS,
    )
    logger.info("core.db_copy.jobs.start", extra={"job": job, "snapshot": name})
    try:
        result, warnings = work(copy_settings, lock)
        redis.delete(STATUS_FAILURE_KEY)
        redis.set(STATUS_WARNINGS_KEY, json.dumps(warnings), ex=STATUS_TTL_SECONDS)
        logger.info("core.db_copy.jobs.success", extra={"job": job, "snapshot": name, "warnings": len(warnings)})
        return JobOutcome(started=True, succeeded=True, result=result, warnings=warnings)
    except Exception as error:  # noqa: BLE001 - každé selhání se zaznamená pro administraci
        reason = _failure_reason(job, error)
        redis.set(
            STATUS_FAILURE_KEY,
            json.dumps({"job": job, "name": name, "at": timezone.now().isoformat(), "reason": reason}),
            ex=STATUS_TTL_SECONDS,
        )
        return JobOutcome(started=True, reason=reason)
    finally:
        redis.delete(STATUS_RUNNING_KEY)
        lock.release()


def _failure_reason(job: str, error: BaseException) -> dict:
    """Převede výjimku na důvod pro administraci a zaloguje ji na úrovni error."""
    if pipeline.is_insufficient_resources(error):
        logger.error(
            "core.db_copy.jobs.insufficient_resources",
            extra={"job": job, "pgcode": getattr(error, "pgcode", None), "error": str(error)},
        )
        return _reason("core.db_copy.failure.insufficient_resources")
    if isinstance(error, pipeline.CopyJobError):
        logger.error("core.db_copy.jobs.failed", extra={"job": job, "reason": error.reason_id, "params": error.params})
        return _reason(error.reason_id, error.params)
    if isinstance(error, config.CopyConfigurationError):
        logger.error("core.db_copy.jobs.configuration_error", extra={"job": job, "error": str(error)})
        return _reason("core.db_copy.failure.configuration", {"detail": str(error)})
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


def _build(copy_settings, lock, final_schema: str, replace_existing: bool, hooks=None, tables=None):
    target_kwargs = _target_kwargs(copy_settings)
    if not access.reader_role_exists(target_kwargs, copy_settings.reader_role):
        raise pipeline.CopyJobError("core.db_copy.failure.missing_reader_role", {"role": copy_settings.reader_role})
    builder = pipeline.SchemaBuilder(
        config.production_connection_kwargs(),
        target_kwargs,
        tables if tables is not None else _ordered_tables(copy_settings),
        parallel=copy_settings.parallel_connections,
        should_abort=lambda: lock.lost,
        hooks=hooks,
    )
    result = builder.build(final_schema, replace_existing=replace_existing, reader_role=copy_settings.reader_role)
    warnings = access.sync_reader_access(target_kwargs, copy_settings)
    return result, warnings


def run_refresh(
    trigger: str = "manual", hooks=None, heartbeat_seconds: float = HEARTBEAT_SECONDS, tables=None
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
    if name in {item["name"] for item in list_snapshots_or_empty()}:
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
    :return: Výsledek úlohy; snapshot čtený jiným spojením vrátí důvod ``core.db_copy.snapshot.busy``.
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


def _published_schemas(cursor) -> list[dict]:
    cursor.execute(
        "SELECT n.nspname, COALESCE(SUM(pg_total_relation_size(c.oid)), 0) FROM pg_namespace n "
        "LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relkind IN ('r', 'm') "
        "WHERE n.nspname NOT LIKE 'pg\\_%%' AND n.nspname NOT IN ('information_schema', 'public') "
        "AND n.nspname NOT LIKE %s AND n.nspname NOT LIKE %s GROUP BY n.nspname ORDER BY n.nspname",
        (pipeline.STAGING_PREFIX.replace("_", "\\_") + "%", pipeline.RETIRED_PREFIX.replace("_", "\\_") + "%"),
    )
    schemas = []
    for name, size in cursor.fetchall():
        info = {
            "name": name,
            "size_bytes": int(size),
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


def target_overview(copy_settings) -> dict:
    """
    Načte z databáze kopie stav průběžné kopie a seznam snapshotů.

    :param copy_settings: Ověřené nastavení kopie DB.
    :return: ``{"rolling": {...} | None, "snapshots": [...], "error": None | str}``.
    """
    try:
        with psycopg2.connect(**_target_kwargs(copy_settings)) as connection, connection.cursor() as cursor:
            schemas = _published_schemas(cursor)
        connection.close()
    except (psycopg2.Error, config.CopyConfigurationError) as error:
        return {"rolling": None, "snapshots": [], "error": type(error).__name__}
    rolling = next((item for item in schemas if item["name"] == pipeline.ROLLING_SCHEMA), None)
    snapshots = [item for item in schemas if item["name"] != pipeline.ROLLING_SCHEMA]
    return {"rolling": rolling, "snapshots": snapshots, "error": None}


def list_snapshots_or_empty() -> list[dict]:
    """
    Vrátí seznam snapshotů, nebo prázdný seznam, pokud kopie není nastavená nebo dostupná.

    :return: Položky se jménem, velikostí a časem snapshotu.
    """
    copy_settings = config.load_settings()
    if copy_settings is None:
        return []
    return target_overview(copy_settings)["snapshots"]


def status(connection=None) -> dict:
    """
    Vrátí stav úloh kopie pro administraci.

    :param connection: Redis spojení s dekódovanými odpověďmi; bez něj se použije výchozí.
    :return: ``{"running": dict | None, "last_failure": dict | None, "warnings": list, "lock_holder": str | None}``.
    """
    redis = connection if connection is not None else _redis()

    def load(key):
        raw = redis.get(key)
        return json.loads(raw) if raw else None

    return {
        "running": load(STATUS_RUNNING_KEY),
        "last_failure": load(STATUS_FAILURE_KEY),
        "warnings": load(STATUS_WARNINGS_KEY) or [],
        "lock_holder": lock_holder(redis),
    }


def schedule_due(now: datetime, refresh_time: tuple[int, int] | None, last_success_at: datetime | None) -> bool:
    """
    Rozhodne, zda je plánovaná obnova na řadě.

    Obnova je na řadě, jakmile dnes uplynul nastavený čas a poslední úspěšná obnova skončila před ním.

    :param now: Aktuální čas (aware).
    :param refresh_time: Nastavený čas ``(hodina, minuta)``, nebo ``None`` bez plánu.
    :param last_success_at: Konec poslední úspěšné obnovy (aware), nebo ``None``.
    :return: ``True``, pokud se má obnova spustit.
    """
    if refresh_time is None:
        return False
    local_now = timezone.localtime(now)
    scheduled = local_now.replace(hour=refresh_time[0], minute=refresh_time[1], second=0, microsecond=0)
    if local_now < scheduled:
        return False
    return last_success_at is None or last_success_at < scheduled


def schedule_tick(now: datetime | None = None) -> JobOutcome | None:
    """
    Plánovač: spustí obnovu, pokud je na řadě; jinak nic nedělá.

    :param now: Aktuální čas pro testy.
    :return: Výsledek obnovy, nebo ``None``, pokud obnova nebyla na řadě.
    """
    copy_settings = config.load_settings()
    if copy_settings is None or copy_settings.refresh_time is None:
        return None
    rolling = target_overview(copy_settings)["rolling"]
    last_success_at = rolling["finished_at"] if rolling else None
    if not schedule_due(now or timezone.now(), copy_settings.refresh_time, last_success_at):
        return None
    outcome = run_refresh(trigger="schedule")
    if not outcome.started:
        logger.info("core.db_copy.jobs.schedule_skipped", extra={"reason": (outcome.reason or {}).get("id")})
    return outcome


__all__ = [
    "JobOutcome",
    "delete_snapshot",
    "lock_holder",
    "run_refresh",
    "run_snapshot",
    "schedule_due",
    "schedule_tick",
    "status",
    "target_overview",
]

"""
Jednotkové testy průběhu úloh kopie DB (``core.db_copy.jobs``): zámek importu, stav běžící úlohy
a pomocné zápisy do Redis.

Sestavení schématu je nahrazené, takže testy nepotřebují cílový server; Redis nahrazuje ``FakeRedis``.
"""

import json
import logging
import time
from unittest import mock

import psycopg2
from core.connectors import RedisConnector
from core.db_copy import config, jobs, pipeline
from core.tests.fake_redis import FakeRedis
from django.db import OperationalError as DjangoOperationalError
from django.test import SimpleTestCase, override_settings
from redis.exceptions import ConnectionError as RedisConnectionError

SETTINGS = config.CopySettings(host="h", port=5432, name="d", user="u", reader_role="r")
LOCK_KEY = RedisConnector.IMPORT_DATA_LOCK_KEY


class _FailingRedis(FakeRedis):
    """``FakeRedis``, jehož ``set`` a ``eval`` nad vybranými klíči selžou jako výpadek Redis."""

    def __init__(self, fail_set=(), fail_eval=()):
        """
        Připraví úložiště s dekódovanými odpověďmi a klíči, nad kterými zápis selže.

        :param fail_set: Klíče, pro které ``set`` vyhodí ``redis.exceptions.ConnectionError``.
        :param fail_eval: Klíče, pro které Lua skript (``eval``) vyhodí ``redis.exceptions.ConnectionError``.
        """
        self.fail_set = set(fail_set)
        self.fail_eval = set(fail_eval)
        super().__init__(decode_responses=True)

    def set(self, key, value, ex=None, nx=False):
        """
        Uloží hodnotu, nebo selže, je-li klíč mezi vybranými.

        :param key: Klíč v úložišti.
        :param value: Ukládaná hodnota.
        :param ex: TTL v sekundách.
        :param nx: Zapsat jen, pokud klíč neexistuje.
        :return: Výsledek ``FakeRedis.set``.
        """
        if key in self.fail_set:
            raise RedisConnectionError("simulated outage")
        return super().set(key, value, ex=ex, nx=nx)

    def eval(self, script, numkeys, *keys_and_args):
        """
        Provede simulaci Lua skriptu, nebo selže, je-li jeho první klíč mezi vybranými.

        :param script: Zdrojový text Lua skriptu.
        :param numkeys: Počet klíčů na začátku ``keys_and_args``.
        :param keys_and_args: Klíče následované argumenty.
        :return: Výsledek ``FakeRedis.eval``.
        """
        if numkeys and keys_and_args[0] in self.fail_eval:
            raise RedisConnectionError("simulated outage")
        return super().eval(script, numkeys, *keys_and_args)


class _RecordingLock(jobs._ImportLock):
    """Zámek úlohy, který si pamatuje své instance, aby test mohl ověřit vlákno obnovy."""

    instances: list = []

    def __init__(self, *args, **kwargs):
        """
        Vytvoří zámek a zapamatuje si ho.

        :param args: Poziční parametry ``_ImportLock``.
        :param kwargs: Pojmenované parametry ``_ImportLock``.
        """
        super().__init__(*args, **kwargs)
        _RecordingLock.instances.append(self)


class CopyJobLifecycleTest(SimpleTestCase):
    """Zámek se uvolní a vlákno obnovy skončí i při výpadku pomocných zápisů stavu."""

    def setUp(self):
        """Nahradí nastavení kopie a zámek úlohy zapamatovatelnou variantou."""
        _RecordingLock.instances = []
        self.enterContext(mock.patch.object(jobs.config, "load_settings", return_value=SETTINGS))
        self.enterContext(mock.patch.object(jobs, "_ImportLock", _RecordingLock))
        self.redis = FakeRedis(decode_responses=True)

    def run_job(self, work, heartbeat_seconds=60):
        """
        Spustí obnovu s nahrazeným sestavením schématu.

        :param work: Volání ``(copy_settings, lock) -> (result, warnings)`` místo sestavení.
        :param heartbeat_seconds: Interval obnovy zámku.
        :return: Výsledek úlohy.
        """
        with (
            mock.patch.object(jobs, "_redis", return_value=self.redis),
            mock.patch.object(jobs, "_build", side_effect=lambda copy_settings, lock, *args: work(copy_settings, lock)),
        ):
            return jobs.run_refresh(heartbeat_seconds=heartbeat_seconds)

    def assert_lock_released(self):
        """Zámek importu není držený a vlákno obnovy zámku skončilo."""
        self.assertIsNone(self.redis.get(LOCK_KEY))
        self.assertEqual(len(_RecordingLock.instances), 1)
        self.assertFalse(_RecordingLock.instances[0]._thread.is_alive())

    def test_running_status_carries_lock_token_and_is_removed(self):
        """Stav běžící úlohy nese token zámku a po úloze zmizí spolu se zámkem."""
        seen = {}

        def work(copy_settings, lock):
            seen.update(json.loads(self.redis.get(jobs.STATUS_RUNNING_KEY)), lock_token=lock.token)
            return None, []

        self.assertTrue(self.run_job(work).succeeded)
        self.assertEqual(seen["token"], seen["lock_token"])
        self.assertEqual(seen["job"], jobs.JOB_REFRESH)
        self.assertIsNone(self.redis.get(jobs.STATUS_RUNNING_KEY))
        self.assert_lock_released()

    def test_failed_initial_status_write_releases_lock(self):
        """Selže-li zápis stavu běžící úlohy, úloha proběhne, výpadek se zaloguje a zámek se uvolní."""
        self.redis = _FailingRedis(fail_set={jobs.STATUS_RUNNING_KEY})
        work = mock.Mock(return_value=(None, []))
        with self.assertLogs("core.db_copy.jobs", level="WARNING") as logs:
            outcome = self.run_job(work)
        self.assertTrue(outcome.succeeded, outcome.reason)
        work.assert_called_once()
        self.assertIn("core.db_copy.jobs.status_write_failed", "\n".join(logs.output))
        self.assert_lock_released()

    def test_failed_status_removal_releases_lock(self):
        """Selže-li odstranění stavu běžící úlohy, zámek se přesto uvolní a vlákno obnovy skončí."""
        self.redis = _FailingRedis(fail_eval={jobs.STATUS_RUNNING_KEY})
        with self.assertLogs("core.db_copy.jobs", level="WARNING") as logs:
            outcome = self.run_job(lambda copy_settings, lock: (None, []))
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assertIn("core.db_copy.jobs.status_write_failed", "\n".join(logs.output))
        self.assert_lock_released()

    def test_failed_failure_record_keeps_reason_and_releases_lock(self):
        """Selže-li zápis posledního selhání, výsledek úlohy nese důvod a zámek se uvolní."""
        self.redis = _FailingRedis(fail_set={jobs.STATUS_FAILURE_KEY})

        def work(copy_settings, lock):
            raise pipeline.CopyJobError("core.db_copy.failure.constraint", {"table": "heslar"})

        with self.assertLogs("core.db_copy.jobs", level="WARNING"):
            outcome = self.run_job(work)
        self.assertEqual((outcome.started, outcome.succeeded), (True, False))
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.constraint")
        self.assert_lock_released()

    def test_stale_job_keeps_successor_status_and_lock(self):
        """Úloha, jejíž zámek mezitím převzala další úloha, nesmaže její stav ani její zámek."""
        successor_token = f"{jobs.LOCK_TOKEN_PREFIX}snapshot:nastupce"
        successor = json.dumps({"job": "snapshot", "name": "novy", "started_at": "x", "token": successor_token})

        def work(copy_settings, lock):
            self.redis.set(LOCK_KEY, successor_token, ex=jobs.LOCK_TTL_SECONDS)
            self.redis.set(jobs.STATUS_RUNNING_KEY, successor, ex=jobs.LOCK_TTL_SECONDS)
            return None, []

        self.run_job(work)
        self.assertEqual(self.redis.get(jobs.STATUS_RUNNING_KEY), successor)
        self.assertEqual(self.redis.get(LOCK_KEY), successor_token)

    def test_heartbeat_renews_running_status(self):
        """Vlákno obnovy zámku prodlužuje i platnost stavu běžící úlohy."""

        def work(copy_settings, lock):
            self.redis.expire(jobs.STATUS_RUNNING_KEY, 1)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if self.redis.ttl(jobs.STATUS_RUNNING_KEY) == jobs.LOCK_TTL_SECONDS:
                    return None, []
                time.sleep(0.01)
            raise AssertionError("running status TTL was not renewed")

        outcome = self.run_job(work, heartbeat_seconds=0.02)
        self.assertTrue(outcome.succeeded, outcome.reason)
        self.assert_lock_released()

    def test_busy_lock_does_not_start_the_job(self):
        """Drží-li zámek import, úloha nezačne, sestavení neproběhne a zámek importu zůstane."""
        self.redis.set(LOCK_KEY, "import-token")
        work = mock.Mock(return_value=(None, []))
        outcome = self.run_job(work)
        self.assertEqual((outcome.started, outcome.reason["id"]), (False, "core.db_copy.busy.import"))
        work.assert_not_called()
        self.assertEqual(self.redis.get(LOCK_KEY), "import-token")

    def assert_did_not_start(self, error_type):
        """
        Spustí obnovu a ověří, že nezačala: vrátí důvod, zaloguje selhání a sestavení neproběhne.

        :param error_type: Název třídy výjimky, kterou má nést důvod nezačaté úlohy.
        """
        work = mock.Mock(return_value=(None, []))
        with self.assertLogs("core.db_copy.jobs", level="ERROR") as logs:
            outcome = self.run_job(work)
        self.assertEqual(
            (outcome.started, outcome.reason),
            (False, {"id": "core.db_copy.failure.unexpected", "params": {"error": error_type}}),
        )
        self.assertIn("core.db_copy.jobs.unexpected_error", "\n".join(logs.output))
        work.assert_not_called()
        self.assertIsNone(self.redis.get(jobs.STATUS_RUNNING_KEY))

    def test_settings_read_failure_is_a_job_that_did_not_start(self):
        """Selže-li čtení nastavení kopie, úloha nezačne a výjimku nevyhodí."""
        outage = DjangoOperationalError("simulated database outage")
        with mock.patch.object(jobs.config, "load_settings", side_effect=outage):
            self.assert_did_not_start("OperationalError")

    def test_lock_acquisition_failure_is_a_job_that_did_not_start(self):
        """Selže-li zápis zámku importu do Redis, úloha nezačne a výjimku nevyhodí."""
        self.redis = _FailingRedis(fail_set={LOCK_KEY})
        self.assert_did_not_start("ConnectionError")


class CopyStatusTest(SimpleTestCase):
    """Běžící úloha kopie se odvozuje od držitele zámku importu."""

    def test_copy_lock_without_status_is_running(self):
        """Zámek úlohy kopie bez uloženého stavu znamená běžící úlohu bez podrobností."""
        redis = FakeRedis(initial={LOCK_KEY: f"{jobs.LOCK_TOKEN_PREFIX}refresh:x"}, decode_responses=True)
        state = jobs.status(redis)
        self.assertEqual(state["running"], {"job": None, "name": None, "started_at": None})
        self.assertEqual(state["lock_holder"], "copy")

    def test_status_without_copy_lock_is_not_running(self):
        """Uložený stav běžící úlohy bez zámku úlohy kopie se ignoruje."""
        running = json.dumps({"job": "refresh", "name": None, "started_at": "x", "token": "t"})
        for lock in (None, "import-token"):
            with self.subTest(lock=lock):
                initial = {jobs.STATUS_RUNNING_KEY: running, **({LOCK_KEY: lock} if lock else {})}
                self.assertIsNone(jobs.status(FakeRedis(initial=initial, decode_responses=True))["running"])


class FailureLoggingTest(SimpleTestCase):
    """Log selhání úlohy nese příčinu bez hodnot řádků z chyby PostgreSQL."""

    def test_cause_is_logged_without_detail(self):
        """Příčina selhání se zaloguje typem a kódem chyby; zpráva ani řádek ``DETAIL`` s hodnotami se nezalogují."""
        cause = psycopg2.errors.ForeignKeyViolation(
            'insert or update on table "zaznamy" violates foreign key constraint "TAJNA-HODNOTA"\n'
            'DETAIL:  Key (typ)=(TAJNA-HODNOTA) is not present in table "heslar".\n'
        )
        error = pipeline.CopyJobError("core.db_copy.failure.constraint", {"table": "zaznamy"})
        error.__cause__ = cause
        with self.assertLogs("core.db_copy.jobs", level="ERROR") as logs:
            reason = jobs._failure_reason(jobs.JOB_REFRESH, error)
        self.assertEqual(reason["id"], "core.db_copy.failure.constraint")
        logged = logs.records[0].cause
        self.assertEqual(logged["type"], "ForeignKeyViolation")
        self.assertNotIn("message", logged)
        self.assertNotIn("TAJNA-HODNOTA", json.dumps(logged))

    def fail(self, error):
        """
        Zpracuje výjimku jako selhání úlohy uvnitř obsluhy výjimky, jako to dělá průběh úlohy.

        :param error: Vyvolaná výjimka.
        :return: Dvojice (důvod pro administraci, zalogovaný záznam).
        """
        with self.assertLogs("core.db_copy.jobs", level="ERROR") as logs:
            try:
                raise error
            except Exception as caught:  # noqa: BLE001 - test napodobuje obsluhu v průběhu úlohy
                reason = jobs._failure_reason(jobs.JOB_REFRESH, caught)
        return reason, logs.records[0]

    def assert_no_row_values(self, record):
        """
        Ověří, že ani formátovaný záznam logu, ani jeho příčina neobsahují hodnotu řádku.

        :param record: Zalogovaný záznam.
        """
        self.assertNotIn("TAJNA-HODNOTA", logging.Formatter().format(record))
        self.assertNotIn("TAJNA-HODNOTA", json.dumps(getattr(record, "cause", None)))

    def test_unexpected_database_error_is_logged_without_traceback(self):
        """Neočekávaná chyba PostgreSQL se zaloguje souhrnem bez tracebacku, bez zprávy i bez řádku ``CONTEXT``."""
        reason, record = self.fail(
            psycopg2.errors.InvalidTextRepresentation(
                'invalid input syntax for type integer: "TAJNA-HODNOTA"\n'
                'CONTEXT:  COPY zaznamy, line 3, column cislo: "TAJNA-HODNOTA"\n'
            )
        )
        self.assertEqual(
            reason, {"id": "core.db_copy.failure.unexpected", "params": {"error": "InvalidTextRepresentation"}}
        )
        self.assertIsNone(record.exc_info)
        self.assertEqual(record.cause["type"], "InvalidTextRepresentation")
        self.assertNotIn("message", record.cause)
        self.assert_no_row_values(record)

    def test_error_chained_to_database_error_is_logged_without_traceback(self):
        """Chyba vzniklá při obsluze chyby PostgreSQL se také zaloguje bez tracebacku, který by tu chybu vypsal."""
        try:
            raise psycopg2.errors.UniqueViolation("duplicate key\nDETAIL:  Key (ident_cely)=(TAJNA-HODNOTA) exists.\n")
        except psycopg2.Error:
            try:
                raise RuntimeError("cleanup failed")
            except RuntimeError as chained:
                error = chained
        _, record = self.fail(error)
        self.assertIsNone(record.exc_info)
        self.assertEqual(record.cause["type"], "RuntimeError")
        self.assert_no_row_values(record)

    def test_unexpected_other_error_keeps_traceback(self):
        """Neočekávaná chyba mimo databázi se zaloguje i s tracebackem."""
        reason, record = self.fail(ValueError("unexpected"))
        self.assertEqual(reason["params"], {"error": "ValueError"})
        self.assertIsNotNone(record.exc_info)

    def test_insufficient_resources_logged_without_context(self):
        """Nedostatek místa se zaloguje kódem a první větou chyby bez řádku ``CONTEXT``."""

        class DiskFull(psycopg2.OperationalError):
            """Chyba PostgreSQL ``53100 disk_full``."""

            pgcode = "53100"

        reason, record = self.fail(
            DiskFull(
                'could not extend file: No space left on device\nCONTEXT:  COPY zaznamy, line 9: "TAJNA-HODNOTA"\n'
            )
        )
        self.assertEqual(reason["id"], "core.db_copy.failure.insufficient_resources")
        self.assertEqual(record.cause["pgcode"], "53100")
        self.assert_no_row_values(record)

    def test_no_cause_is_logged_as_none(self):
        """Selhání bez příčiny zaloguje ``cause`` jako ``None``."""
        with self.assertLogs("core.db_copy.jobs", level="ERROR") as logs:
            jobs._failure_reason(jobs.JOB_REFRESH, pipeline.CopyJobError("core.db_copy.failure.lock_lost"))
        self.assertIsNone(logs.records[0].cause)


class TargetOverviewErrorTest(SimpleTestCase):
    """Když databázi kopie nelze přečíst, přehled vrátí důvod pro stránku kopie místo názvu třídy výjimky."""

    def assert_empty_overview(self, overview):
        """
        Ověří, že přehled bez přístupu k databázi kopie nemá průběžnou kopii, snapshoty ani zbylá schémata.

        :param overview: Výsledek ``target_overview``.
        """
        self.assertEqual((overview["rolling"], overview["snapshots"], overview["leftovers"]), (None, [], []))

    @override_settings(DB_COPY_PASS="")
    def test_missing_secret_names_the_key(self):
        """Chybějící heslo v secretu vrátí důvod chyby nastavení, který jmenuje klíč secretu, a nic se nepřipojí."""
        with mock.patch.object(jobs.psycopg2, "connect") as connect:
            overview = jobs.target_overview(SETTINGS)
        connect.assert_not_called()
        self.assertEqual(overview["error"]["id"], "core.db_copy.failure.configuration")
        self.assertIn(config.SECRET_KEY_NAME, overview["error"]["params"]["detail"])
        self.assert_empty_overview(overview)

    @override_settings(DB_COPY_PASS="heslo")
    def test_connection_error_shows_its_first_line(self):
        """Chyba při otevírání spojení vrátí důvod spojení s prvním řádkem textu chyby, bez rady libpq."""
        error = psycopg2.OperationalError(
            'connection to server at "h", port 5432 failed: Connection refused\n'
            "\tIs the server running on that host and accepting TCP/IP connections?\n"
        )
        with mock.patch.object(jobs.psycopg2, "connect", side_effect=error):
            overview = jobs.target_overview(SETTINGS)
        self.assertEqual(
            overview["error"],
            {
                "id": "core.db_copy.failure.connection",
                "params": {"detail": 'connection to server at "h", port 5432 failed: Connection refused'},
            },
        )
        self.assert_empty_overview(overview)

    @override_settings(DB_COPY_PASS="heslo")
    def test_query_error_shows_only_its_type(self):
        """Chyba dotazu vrátí jen typ chyby a zaloguje varování souhrnem; text chyby s hodnotou nikam neprojde."""
        connection = mock.MagicMock()
        error = psycopg2.errors.InvalidTextRepresentation('invalid input syntax for type integer: "TAJNA-HODNOTA"\n')
        with (
            mock.patch.object(jobs.psycopg2, "connect", return_value=connection),
            mock.patch.object(jobs, "_schema_inventory", side_effect=error),
            self.assertLogs("core.db_copy.jobs", level="WARNING") as logs,
        ):
            overview = jobs.target_overview(SETTINGS)
        self.assertEqual(
            overview["error"],
            {"id": "core.db_copy.failure.unexpected", "params": {"error": "InvalidTextRepresentation"}},
        )
        self.assert_empty_overview(overview)
        record = logs.records[0]
        self.assertEqual((record.levelno, record.msg), (logging.WARNING, "core.db_copy.jobs.overview_failed"))
        self.assertEqual(record.cause["type"], "InvalidTextRepresentation")
        self.assertNotIn("TAJNA-HODNOTA", json.dumps(overview))
        self.assertNotIn("TAJNA-HODNOTA", logging.Formatter().format(record))
        self.assertNotIn("TAJNA-HODNOTA", json.dumps(record.cause))
        connection.close.assert_called_once_with()


class ReaderAccessFailureTest(SimpleTestCase):
    """Selhání synchronizace čtecího přístupu ukončí úlohu s vlastním důvodem."""

    def test_privilege_error_becomes_reader_access_reason(self):
        """Chyba PostgreSQL při synchronizaci se převede na důvod ``core.db_copy.failure.reader_access``."""
        with (
            mock.patch.object(
                jobs.access, "sync_reader_access", side_effect=psycopg2.errors.InsufficientPrivilege("denied")
            ),
            self.assertRaises(pipeline.CopyJobError) as context,
        ):
            jobs._sync_reader_access({}, SETTINGS)
        self.assertEqual(context.exception.reason_id, "core.db_copy.failure.reader_access")
        self.assertEqual(context.exception.params, {"role": "r"})

    def test_insufficient_resources_passes_through(self):
        """Nedostatek prostředků (třída 53) se nepřevádí, aby se ohlásil jako nedostatek místa."""

        class DiskFull(psycopg2.OperationalError):
            """Chyba PostgreSQL ``53100 disk_full``."""

            pgcode = "53100"

        with (
            mock.patch.object(jobs.access, "sync_reader_access", side_effect=DiskFull("disk full")),
            self.assertRaises(DiskFull),
        ):
            jobs._sync_reader_access({}, SETTINGS)

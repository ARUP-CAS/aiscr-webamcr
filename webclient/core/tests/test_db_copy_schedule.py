"""Testy plánované obnovy kopie DB s pevně daným časem (``core.db_copy.jobs.schedule_due`` a ``schedule_tick``)."""

from datetime import date, datetime
from unittest import mock
from zoneinfo import ZoneInfo

from core.db_copy import config, jobs
from core.tests.fake_redis import FakeRedis
from django.conf import settings
from django.test import SimpleTestCase
from redis.exceptions import ConnectionError as RedisConnectionError

PRAHA = ZoneInfo("Europe/Prague")


def at(day, hour, minute=0):
    """
    Vrátí aware čas v pražské zóně v prosinci 2026.

    :param day: Den v měsíci.
    :param hour: Hodina.
    :param minute: Minuta.
    :return: Čas s časovou zónou Europe/Prague.
    """
    return datetime(2026, 12, day, hour, minute, tzinfo=PRAHA)


SETTINGS = config.CopySettings(host="h", port=5432, name="d", user="u", reader_role="r", refresh_time=(2, 0))
STARTED_FAILURE = jobs.JobOutcome(started=True, reason={"id": "core.db_copy.failure.constraint", "params": {}})
BUSY = jobs.JobOutcome(started=False, reason={"id": "core.db_copy.busy.import", "params": {}})


class ScheduleDueTest(SimpleTestCase):
    """Rozhodnutí, zda je obnova na řadě."""

    def test_time_zone_is_prague(self):
        """Čas obnovy se vyhodnocuje v časové zóně aplikace."""
        self.assertEqual(settings.TIME_ZONE, "Europe/Prague")

    def test_due_after_configured_time_when_last_success_older(self):
        """Po nastaveném čase je obnova na řadě, pokud poslední úspěch skončil před ním."""
        self.assertTrue(jobs.schedule_due(at(2, 2, 5), (2, 0), at(1, 2, 40)))
        self.assertTrue(jobs.schedule_due(at(2, 2, 5), (2, 0), None))

    def test_not_due_before_time(self):
        """Před nastaveným časem obnova na řadě není."""
        self.assertFalse(jobs.schedule_due(at(2, 1, 59), (2, 0), at(1, 2, 40)))

    def test_not_due_again_same_day(self):
        """Po dnešní úspěšné obnově není další obnova téhož dne na řadě."""
        self.assertFalse(jobs.schedule_due(at(2, 23, 0), (2, 0), at(2, 2, 30)))

    def test_not_due_after_todays_started_attempt(self):
        """Začala-li dnes plánovaná obnova, další téhož dne na řadě není; další den ano."""
        self.assertFalse(jobs.schedule_due(at(2, 9, 0), (2, 0), at(1, 2, 40), date(2026, 12, 2)))
        self.assertTrue(jobs.schedule_due(at(3, 2, 0), (2, 0), at(1, 2, 40), date(2026, 12, 2)))

    def test_never_due_without_time(self):
        """Bez nastaveného času není obnova na řadě nikdy."""
        self.assertFalse(jobs.schedule_due(at(2, 23, 0), None, None))


class ScheduleTickTest(SimpleTestCase):
    """Tik plánovače spouští obnovu jen ve správnou chvíli a opakuje ji jen tehdy, když nezačala."""

    def setUp(self):
        """Připraví sdílený ``FakeRedis``, ve kterém tik zabírá den plánované obnovy."""
        self.redis = FakeRedis(decode_responses=True)
        self.enterContext(mock.patch.object(jobs, "_redis", return_value=self.redis))
        self.overview = self.enterContext(mock.patch.object(jobs, "target_overview"))

    def tick(self, now, last_success_at, outcome=None, copy_settings=SETTINGS):
        """
        Spustí tik plánovače s nahrazeným nastavením, poslední úspěšnou obnovou a obnovou.

        :param now: Aktuální čas tiku.
        :param last_success_at: Konec poslední úspěšné obnovy, nebo ``None``.
        :param outcome: Výsledek, který vrátí nahrazená obnova; výchozí je úspěch.
        :param copy_settings: Nastavení kopie, které vrátí ``load_settings``.
        :return: Mock nahrazené ``run_refresh``.
        """
        result = outcome or jobs.JobOutcome(started=True, succeeded=True)
        with (
            mock.patch.object(jobs.config, "load_settings", return_value=copy_settings),
            mock.patch.object(jobs, "rolling_finished_at", return_value=last_success_at),
            mock.patch.object(jobs, "run_refresh", return_value=result) as run,
        ):
            jobs.schedule_tick(now)
        return run

    def claim(self, day):
        """
        Vrátí hodnotu záboru dne plánované obnovy v Redis.

        :param day: Den v prosinci 2026.
        :return: Uložený token záboru, nebo ``None``.
        """
        return self.redis.get(jobs.schedule_claim_key(date(2026, 12, day)))

    def test_due_tick_runs_scheduled_refresh(self):
        """Tik po nastaveném čase spustí obnovu s původem ``schedule`` a zabere dnešní den."""
        run = self.tick(at(2, 2, 10), at(1, 2, 30))
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["trigger"], "schedule")
        self.assertIsNotNone(self.claim(2))
        self.assertIsNone(self.claim(1))

    def test_concurrent_ticks_start_one_refresh(self):
        """Dva tiky ve stejnou chvíli spustí nejvýš jednu obnovu, i když oba prošly kontrolou dne."""
        run = mock.Mock(return_value=jobs.JobOutcome(started=True, succeeded=True))
        second_tick_ran = []

        def finished_at(copy_settings):
            # Druhý tik proběhne celý mezi kontrolou dne a záborem prvního tiku.
            if not second_tick_ran:
                second_tick_ran.append(True)
                jobs.schedule_tick(at(2, 2, 10))
            return at(1, 2, 30)

        with (
            mock.patch.object(jobs.config, "load_settings", return_value=SETTINGS),
            mock.patch.object(jobs, "rolling_finished_at", side_effect=finished_at),
            mock.patch.object(jobs, "run_refresh", run),
        ):
            jobs.schedule_tick(at(2, 2, 10))
        self.assertTrue(second_tick_ran)
        run.assert_called_once()

    def test_tick_after_todays_success_does_nothing(self):
        """Tik po dnešní úspěšné obnově nic nespustí."""
        self.tick(at(2, 9, 0), at(2, 2, 30)).assert_not_called()

    def test_started_failure_is_not_retried_same_day(self):
        """Plánovaná obnova, která začala a selhala, se téhož dne nezopakuje; další den je zase na řadě."""
        self.tick(at(2, 2, 0), at(1, 2, 30), outcome=STARTED_FAILURE).assert_called_once()
        for minute in (15, 30, 45):
            with self.subTest(minute=minute):
                self.tick(at(2, 2, minute), at(1, 2, 30), outcome=STARTED_FAILURE).assert_not_called()
        self.tick(at(2, 23, 45), at(1, 2, 30), outcome=STARTED_FAILURE).assert_not_called()
        self.tick(at(3, 2, 0), at(1, 2, 30), outcome=STARTED_FAILURE).assert_called_once()

    def test_blocked_tick_is_logged_and_later_tick_runs(self):
        """Tik zablokovaný importem se zaloguje, zábor dne uvolní a pozdější tik téhož dne obnovu spustí."""
        with self.assertLogs("core.db_copy.jobs", level="INFO") as logs:
            first = self.tick(at(2, 2, 0), at(1, 2, 30), outcome=BUSY)
        first.assert_called_once()
        self.assertIn("core.db_copy.jobs.schedule_skipped", "\n".join(logs.output))
        self.assertIsNone(self.claim(2))
        self.tick(at(2, 2, 15), at(1, 2, 30)).assert_called_once()
        self.assertIsNotNone(self.claim(2))

    def test_refresh_failing_before_the_lock_releases_the_claim(self):
        """Obnova, která selže při získání zámku importu, nezačala: tik uvolní zábor a pozdější tik ji spustí."""
        with (
            mock.patch.object(jobs.config, "load_settings", return_value=SETTINGS),
            mock.patch.object(jobs, "rolling_finished_at", return_value=at(1, 2, 30)),
            mock.patch.object(jobs.RedisConnector, "acquire_import_lock", side_effect=RedisConnectionError("outage")),
            self.assertLogs("core.db_copy.jobs", level="INFO") as logs,
        ):
            outcome = jobs.schedule_tick(at(2, 2, 0))
        self.assertFalse(outcome.started)
        self.assertEqual(outcome.reason["id"], "core.db_copy.failure.unexpected")
        self.assertIn("core.db_copy.jobs.schedule_skipped", "\n".join(logs.output))
        self.assertIsNone(self.claim(2))
        self.tick(at(2, 2, 15), at(1, 2, 30)).assert_called_once()
        self.assertIsNotNone(self.claim(2))

    def test_not_configured_refresh_is_retried(self):
        """Obnova, která nezačala kvůli chybějícímu nastavení, se zkusí znovu při dalším tiku."""
        not_configured = jobs.JobOutcome(started=False, reason={"id": "core.db_copy.not_configured", "params": {}})
        self.tick(at(2, 2, 0), None, outcome=not_configured).assert_called_once()
        self.tick(at(2, 2, 15), None).assert_called_once()

    def test_tick_does_not_read_inventory(self):
        """Tik nečte velikosti a metadata všech schémat, jen konec poslední obnovy."""
        self.tick(at(2, 2, 10), at(1, 2, 30))
        self.tick(at(2, 9, 0), at(2, 2, 30))
        self.overview.assert_not_called()

    def test_no_time_no_refresh(self):
        """Bez času obnovy v nastavení tik nic nespustí."""
        no_time = config.CopySettings(host="h", port=5432, name="d", user="u", reader_role="r")
        self.tick(at(2, 23, 0), None, copy_settings=no_time).assert_not_called()

    def test_beat_schedule_entry(self):
        """Beat spouští tik plánovače každých 15 minut."""
        entry = settings.CELERY_BEAT_SCHEDULE["db_copy_schedule_tick"]
        self.assertEqual((entry["task"], entry["schedule"]), ("cron.tasks.db_copy_schedule_tick", 900.0))

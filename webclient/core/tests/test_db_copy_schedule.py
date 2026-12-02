"""Testy plánované obnovy kopie DB s pevně daným časem (``core.db_copy.jobs.schedule_due`` a ``schedule_tick``)."""

from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from core.db_copy import config, jobs
from django.conf import settings
from django.test import SimpleTestCase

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

    def test_never_due_without_time(self):
        """Bez nastaveného času není obnova na řadě nikdy."""
        self.assertFalse(jobs.schedule_due(at(2, 23, 0), None, None))


class ScheduleTickTest(SimpleTestCase):
    """Tik plánovače spouští obnovu jen ve správnou chvíli a opakuje ji po zablokování importem."""

    def tick(self, now, last_success_at, outcome=None, copy_settings=SETTINGS):
        """
        Spustí tik plánovače s nahrazeným nastavením, stavem kopie a obnovou.

        :param now: Aktuální čas tiku.
        :param last_success_at: Konec poslední úspěšné obnovy, nebo ``None``.
        :param outcome: Výsledek, který vrátí nahrazená obnova.
        :param copy_settings: Nastavení kopie, které vrátí ``load_settings``.
        :return: Mock nahrazené ``run_refresh``.
        """
        rolling = {"finished_at": last_success_at} if last_success_at else None
        with (
            mock.patch.object(jobs.config, "load_settings", return_value=copy_settings),
            mock.patch.object(
                jobs, "target_overview", return_value={"rolling": rolling, "snapshots": [], "error": None}
            ),
            mock.patch.object(
                jobs, "run_refresh", return_value=outcome or jobs.JobOutcome(started=True, succeeded=True)
            ) as run,
        ):
            jobs.schedule_tick(now)
        return run

    def test_due_tick_runs_scheduled_refresh(self):
        """Tik po nastaveném čase spustí obnovu s původem ``schedule``."""
        run = self.tick(at(2, 2, 10), at(1, 2, 30))
        run.assert_called_once_with(trigger="schedule")

    def test_tick_after_todays_success_does_nothing(self):
        """Tik po dnešní úspěšné obnově nic nespustí."""
        self.tick(at(2, 9, 0), at(2, 2, 30)).assert_not_called()

    def test_blocked_tick_is_logged_and_later_tick_runs(self):
        """Tik zablokovaný importem se zaloguje a pozdější tik téhož dne obnovu spustí."""
        busy = jobs.JobOutcome(started=False, reason={"id": "core.db_copy.busy.import", "params": {}})
        with self.assertLogs("core.db_copy.jobs", level="INFO") as logs:
            first = self.tick(at(2, 2, 0), at(1, 2, 30), outcome=busy)
        first.assert_called_once()
        self.assertIn("core.db_copy.jobs.schedule_skipped", "\n".join(logs.output))
        self.tick(at(2, 2, 15), at(1, 2, 30)).assert_called_once_with(trigger="schedule")

    def test_no_time_no_refresh(self):
        """Bez času obnovy v nastavení tik nic nespustí."""
        no_time = config.CopySettings(host="h", port=5432, name="d", user="u", reader_role="r")
        self.tick(at(2, 23, 0), None, copy_settings=no_time).assert_not_called()

    def test_beat_schedule_entry(self):
        """Beat spouští tik plánovače každých 15 minut."""
        entry = settings.CELERY_BEAT_SCHEDULE["db_copy_schedule_tick"]
        self.assertEqual((entry["task"], entry["schedule"]), ("cron.tasks.db_copy_schedule_tick", 900.0))

"""Testy dekorátoru ``cron.tasks.skip_while_data_import_running``."""

from unittest.mock import MagicMock, patch

from celery.exceptions import Retry
from cron import tasks
from cron.tasks import skip_while_data_import_running
from django.test import SimpleTestCase


class SkipWhileDataImportRunningTest(SimpleTestCase):
    """Periodická úloha se během zapisující fáze importu odloží nebo vynechá, jinak běží normálně."""

    def run_guarded_task(self, import_running, celery_task=None):
        """
        Spustí obalenou úlohu s daným stavem importu.

        :param import_running: Zda právě zapisuje import dat.
        :param celery_task: Náhrada ``celery.current_task``; ``None`` znamená přímé volání mimo Celery.
        :return: Dvojice ``(mock úlohy, výsledek volání)``.
        """
        task = MagicMock(__name__="periodic_task", return_value="done")
        with patch("cron.tasks.RedisConnector.get_connection"), patch(
            "cron.tasks.RedisConnector.is_data_import_running", return_value=import_running
        ), patch("cron.tasks.current_task", celery_task):
            result = skip_while_data_import_running(task)("arg", key="value")
        return task, result

    @staticmethod
    def celery_task(retries):
        """
        Vytvoří náhradu běžící Celery úlohy.

        :param retries: Počet dosavadních odložení úlohy.
        :return: Mock úlohy, jejíž ``retry`` vrací výjimku ``Retry``.
        """
        celery_task = MagicMock()
        celery_task.request.called_directly = False
        celery_task.request.retries = retries
        celery_task.retry.return_value = Retry()
        return celery_task

    def test_task_runs_when_no_import_is_writing(self):
        """Bez běžícího importu úloha proběhne s předanými argumenty."""
        task, result = self.run_guarded_task(import_running=False)

        task.assert_called_once_with("arg", key="value")
        self.assertEqual(result, "done")

    def test_celery_task_is_deferred_while_import_is_writing(self):
        """Celery úloha se během zapisující fáze importu odloží na později."""
        celery_task = self.celery_task(retries=0)

        with self.assertRaises(Retry):
            self.run_guarded_task(import_running=True, celery_task=celery_task)

        celery_task.retry.assert_called_once_with(
            countdown=tasks.DATA_IMPORT_GUARD_RETRY_COUNTDOWN_SECONDS, max_retries=tasks.DATA_IMPORT_GUARD_MAX_RETRIES
        )

    def test_task_is_skipped_after_last_retry(self):
        """Po vyčerpání odložení se běh vynechá, úloha se nespustí."""
        celery_task = self.celery_task(retries=tasks.DATA_IMPORT_GUARD_MAX_RETRIES)

        task, result = self.run_guarded_task(import_running=True, celery_task=celery_task)

        celery_task.retry.assert_not_called()
        task.assert_not_called()
        self.assertIsNone(result)

    def test_direct_call_is_skipped_while_import_is_writing(self):
        """Přímé volání mimo Celery se během importu vynechá."""
        task, result = self.run_guarded_task(import_running=True)

        task.assert_not_called()
        self.assertIsNone(result)

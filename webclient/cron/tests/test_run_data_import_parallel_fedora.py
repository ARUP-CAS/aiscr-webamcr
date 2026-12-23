"""
Testy souběžné Fedora fáze ``cron.tasks.run_data_import`` (``FEDORA_IMPORT_WORKERS`` > 1).

Vlákna by v ``TestCase`` neviděla nepotvrzená testovací data (mají vlastní DB spojení), proto se exekutor
``core.fedora_parallel`` nahradí synchronním: úlohy projdou paralelní větví ``run_parallel`` (dávkové
odesílání, sběr výsledků, zastavení), jen se vykonají v hlavním vlákně. Skutečný souběh ověřují testy
``core.tests.test_fedora_parallel``.
"""

import json
from concurrent.futures import Future
from unittest.mock import patch

from cron.tests import test_run_data_import_samostatny_nalez as samostatny_nalez_tests
from cron.tests._run_data_import_mapper_base import JOB_ID, RunDataImportMapperTestBase
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from xml_generator.generator import DocumentGenerator, sdilena_fk_cache

FILE_KEY = samostatny_nalez_tests.FILE_KEY
COMPLETED = ("cron.tasks.run_data_import.fedora_target_created", "cron.tasks.run_data_import.fedora_target_success")
ERROR = "cron.tasks.run_data_import.fedora_target_error"
UNATTEMPTED = "cron.tasks.run_data_import.fedora_target_unattempted"


class _SynchronousExecutor:
    """Náhrada ``ThreadPoolExecutor``, která odeslanou úlohu hned vykoná v hlavním vlákně."""

    def __init__(self, max_workers):
        """
        Inicializuje exekutor.

        :param max_workers: Ignoruje se, úlohy běží postupně.
        """

    def submit(self, fn, *args):
        """
        Vykoná úlohu a vrátí dokončený ``Future``.

        :param fn: Volaná funkce.
        :param args: Argumenty funkce.
        :return: ``Future`` s výsledkem funkce.
        """
        future = Future()
        future.set_result(fn(*args))
        return future

    def shutdown(self, wait=True):
        """
        Nic nedělá, žádná vlákna neběží.

        :param wait: Ignoruje se.
        """


def synchronous_run_parallel_patches():
    """
    Vrátí patche, se kterými paralelní větev ``run_parallel`` běží synchronně v hlavním vlákně.

    Úlohy tak vidí data nepotvrzené testovací transakce. Do exekutoru se najednou odešle nejvýš jedna
    úloha na vlákno (``_QUEUED_PER_WORKER = 1``), takže po chybě nebo zastavení zbývají nespuštěné úlohy.

    :return: Seznam patchů pro ``extra_patches`` importního běhu.
    """
    return [
        patch("core.fedora_parallel.ThreadPoolExecutor", _SynchronousExecutor),
        patch("core.fedora_parallel.connections"),
        patch("core.fedora_parallel._QUEUED_PER_WORKER", 1),
    ]


@override_settings(FEDORA_IMPORT_WORKERS=2)
class RunDataImportParallelFedoraTest(RunDataImportMapperTestBase):
    """Paralelní Fedora fáze zachová výsledky cílů, a zastavení."""

    _base_payload = samostatny_nalez_tests.RunDataImportSamostatnyNalezTest._base_payload
    _three_fedora_payloads = samostatny_nalez_tests.RunDataImportSamostatnyNalezTest._three_fedora_payloads
    _create_existing_nalez = samostatny_nalez_tests.RunDataImportSamostatnyNalezTest._create_existing_nalez

    def run_parallel_import(self, **kwargs):
        """
        Spustí import tří nálezů (čtyři Fedora cíle) přes paralelní větev ``run_parallel``.

        Do exekutoru se najednou odešlou nejvýš dvě úlohy (``workers=2``, jedna ve frontě na vlákno),
        takže po chybě nebo zastavení zbývají neprovedené cíle.

        :param kwargs: Parametry předané ``run_import_records``.
        :return: Testovací Redis po importu.
        """
        extra_patches = [*synchronous_run_parallel_patches(), *kwargs.pop("extra_patches", [])]
        fake_redis, _ = self.run_import_records(
            FILE_KEY, self._three_fedora_payloads(), extra_patches=extra_patches, **kwargs
        )
        return fake_redis

    @staticmethod
    def target_results(fake_redis):
        """
        Vrátí výsledky Fedora cílů z reportu.

        :param fake_redis: Testovací Redis po importu.
        :return: Seznam výsledků cílů.
        """
        return [target["result"] for target in json.loads(fake_redis.get(f"import_fedora_target_results_tr_{JOB_ID}"))]

    def test_all_targets_are_written(self):
        """Bez chyby se zapíšou všechny cíle a import skončí úspěšně."""
        fake_redis = self.run_parallel_import()

        self.assert_import_success(fake_redis)
        results = self.target_results(fake_redis)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(result in COMPLETED for result in results), results)

    def test_failure_stops_submission(self):
        """Chyba cíle zastaví spouštění dalších; rozběhnuté doběhnou, zbytek zůstane neprovedený."""
        closed_count = 0

        def fail_second_close():
            nonlocal closed_count
            closed_count += 1
            if closed_count == 2:
                raise RuntimeError("Simulované selhání druhé Fedora transakce.")

        fake_redis = self.run_parallel_import(close_fedora_transaction_side_effect=fail_second_close)

        self.assert_import_failed(fake_redis)
        results = self.target_results(fake_redis)
        self.assertEqual(sum(result in COMPLETED for result in results), 1, results)
        self.assertEqual(results.count(ERROR), 1, results)
        self.assertEqual(results.count(UNATTEMPTED), 2, results)

    def test_user_stop_leaves_remaining_targets_unattempted(self):
        """Zastavení uživatelem nechá rozběhnuté cíle doběhnout a ostatní neprovedené."""
        fake_redis = self.run_parallel_import(stop_after_fedora_close_count=1)

        results = self.target_results(fake_redis)
        self.assertEqual(sum(result in COMPLETED for result in results), 2, results)
        self.assertEqual(results.count(UNATTEMPTED), 2, results)

    def test_shared_code_table_cache_keeps_metadata_and_saves_queries(self):
        """Metadata ve sdílené cache jsou shodná a druhý dokument už heslář z DB nečte."""
        first = self._create_existing_nalez("C-202399001-N99998")
        second = self._create_existing_nalez("C-202399001-N99999")
        expected = DocumentGenerator(first).generate_document()

        with sdilena_fk_cache():
            cached = DocumentGenerator(first).generate_document()
            with CaptureQueriesContext(connection) as queries:
                DocumentGenerator(second).generate_document()

        self.assertEqual(cached, expected)
        self.assertFalse([query for query in queries.captured_queries if 'FROM "heslar"' in query["sql"]])

"""Testy ``cron.tasks.run_data_import`` s pokračováním po chybě (``import_stop_when_error`` = ``0``)."""

import json
from unittest.mock import MagicMock, patch

from cron.tests import test_run_data_import_samostatny_nalez as samostatny_nalez_tests
from cron.tests._run_data_import_mapper_base import JOB_ID, RunDataImportMapperTestBase
from django.db import connection
from pas.models import SamostatnyNalez

FILE_KEY = samostatny_nalez_tests.FILE_KEY
CONTINUE_ON_ERROR = {f"import_stop_when_error_{JOB_ID}": "0"}
ERROR = "cron.tasks.run_data_import.fedora_target_error"
UNATTEMPTED = "cron.tasks.run_data_import.fedora_target_unattempted"


class RunDataImportContinueOnErrorTest(RunDataImportMapperTestBase):
    """Chyba jednoho záznamu import neukončí, pokud admin zvolil pokračování po chybě."""

    _base_payload = samostatny_nalez_tests.RunDataImportSamostatnyNalezTest._base_payload
    _three_fedora_payloads = samostatny_nalez_tests.RunDataImportSamostatnyNalezTest._three_fedora_payloads

    def run_import_with_failing_middle_row(self, **kwargs):
        """
        Importuje tři nálezy; uložení prostředního skončí chybou databáze, která přeruší SQL transakci.

        :param kwargs: Parametry předané ``run_import_records``.
        :return: Dvojice (testovací Redis po importu, identifikátory importovaných nálezů).
        """
        payloads = self._three_fedora_payloads()
        failing_ident = payloads[1]["ident_cely"]
        original_save = SamostatnyNalez.save

        def save_failing_for_middle_row(nalez, *args, **save_kwargs):
            if nalez.ident_cely == failing_ident:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1/0")
            return original_save(nalez, *args, **save_kwargs)

        with patch.object(SamostatnyNalez, "save", save_failing_for_middle_row):
            fake_redis, _ = self.run_import_records(FILE_KEY, payloads, **kwargs)
        return fake_redis, [payload["ident_cely"] for payload in payloads]

    @staticmethod
    def status_message(fake_redis):
        """
        Vrátí uloženou stavovou zprávu importu.

        :param fake_redis: Testovací Redis po importu.
        :return: Stavová zpráva jako text.
        """
        return fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8")

    def assert_finished_with_errors(self, fake_redis):
        """
        Ověří, že import po chybách doběhl do konce: průběh je úplný, ale úloha skončila jako chybná.

        :param fake_redis: Testovací Redis po importu.
        """
        self.assertIn("cron.tasks.run_data_import.finished_with_errors", self.status_message(fake_redis))
        self.assert_import_success(fake_redis)
        self.assertEqual(fake_redis.get(f"import_data_phase_{JOB_ID}"), b"failed")

    def test_failed_row_is_rolled_back_alone_and_import_continues(self):
        """Chybný řádek se vrátí na svůj savepoint, ostatní řádky se uloží i zapíšou do Fedory."""
        fake_redis, idents = self.run_import_with_failing_middle_row(pre_redis_keys=CONTINUE_ON_ERROR)

        self.assertEqual(
            set(SamostatnyNalez.objects.filter(ident_cely__in=idents).values_list("ident_cely", flat=True)),
            {idents[0], idents[2]},
        )
        targets = json.loads(fake_redis.get(f"import_fedora_target_results_tr_{JOB_ID}"))
        # Nadřazený projekt sdílí všechny řádky, takže v cílech zůstane i po vrácení prostředního řádku.
        self.assertEqual({target["ident_cely"] for target in targets}, {idents[0], idents[2], self.projekt.ident_cely})
        self.assert_finished_with_errors(fake_redis)

    def test_default_stops_and_rolls_back_whole_data_phase(self):
        """Bez pokračování po chybě se po chybném řádku vrátí celá datová fáze jako dřív."""
        fake_redis, idents = self.run_import_with_failing_middle_row()

        self.assertFalse(SamostatnyNalez.objects.filter(ident_cely__in=idents).exists())
        self.assertIn("cron.tasks.run_data_import.failed_during_data_import", self.status_message(fake_redis))
        self.assert_import_failed(fake_redis)

    def test_fedora_target_error_does_not_stop_other_targets(self):
        """Chyba zápisu jednoho cíle do Fedory nezastaví zápis ostatních cílů."""
        payloads = self._three_fedora_payloads()
        failing_ident = payloads[0]["ident_cely"]

        def save_metadata_failing_for_first(record, *args, **kwargs):
            # Datová fáze volá ``save_metadata`` nad skutečným záznamem a chyba by shodila řádek už tam. Cíle Fedora
            # fáze načítá ``get_record_from_ident``, který testovací základ nahrazuje ``MagicMock``.
            if isinstance(record, MagicMock) and record.ident_cely == failing_ident:
                raise RuntimeError("Simulované selhání Fedory.")

        fake_redis, _ = self.run_import_records(
            FILE_KEY,
            payloads,
            save_metadata_side_effect=save_metadata_failing_for_first,
            pre_redis_keys=CONTINUE_ON_ERROR,
        )

        results = [
            target["result"] for target in json.loads(fake_redis.get(f"import_fedora_target_results_tr_{JOB_ID}"))
        ]
        self.assertEqual(results.count(ERROR), 1, results)
        self.assertNotIn(UNATTEMPTED, results)
        self.assert_finished_with_errors(fake_redis)

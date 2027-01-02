"""Testy paralelní fáze souborů ``cron.tasks.run_data_import`` (soubory jednoho vlastníka v jedné úloze).

Jako v ``test_run_data_import_parallel_fedora`` se ``ThreadPoolExecutor`` v ``core.fedora_parallel`` nahradí
synchronním: úlohy projdou paralelní větví ``run_parallel``, ale běží v hlavním vlákně, kde vidí data
nepotvrzené testovací transakce.
"""

import json
from unittest.mock import patch

from core.connectors import RedisConnector
from core.constants import IMPORT
from core.tests.fake_redis import FakeRedis
from cron.tests import test_run_data_import_soubor as soubor_tests
from cron.tests._run_data_import_mapper_base import JOB_ID, RunDataImportMapperTestBase
from cron.tests.test_run_data_import_parallel_fedora import synchronous_run_parallel_patches
from django.test import override_settings
from historie.models import Historie

CONTINUE_ON_ERROR = {f"import_stop_when_error_{JOB_ID}": "0"}
UPLOADED = "cron.tasks.run_data_import.file_mime_type"


@override_settings(FEDORA_IMPORT_FILE_WORKERS=2)
class RunDataImportParallelFilesTest(RunDataImportMapperTestBase):
    """Soubory se nahrávají po vlastnících; chyby, zastavení i obnova metadat vlastníků fungují jako dřív."""

    _soubor_phase_patches = soubor_tests.RunDataImportSouborTest._soubor_phase_patches
    _run_soubor_import = soubor_tests.RunDataImportSouborTest._run_soubor_import
    _file_import_results = soubor_tests.RunDataImportSouborTest._file_import_results
    _fedora_update_result = soubor_tests.RunDataImportSouborTest._fedora_update_result

    def run_parallel_soubor_import(self, payloads, **kwargs):
        """
        Spustí import souborů přes paralelní větev ``run_parallel``.

        Do exekutoru se najednou odešlou nejvýš dva vlastníci (``workers=2``, jedna úloha ve frontě na
        vlákno), takže po chybě nebo zastavení zbývají nespuštění vlastníci.

        :param payloads: Řádky ``soubory.csv``.
        :param kwargs: Parametry předané ``run_import_records``.
        :return: Testovací Redis po importu.
        """
        extra_patches = [*synchronous_run_parallel_patches(), *kwargs.pop("extra_patches", [])]
        fake_redis, _ = self._run_soubor_import(payloads, extra_patches=extra_patches, **kwargs)
        return fake_redis

    def uploaded_files(self, fake_redis):
        """
        Vrátí názvy souborů, které import nahrál do Fedory.

        :param fake_redis: Testovací Redis po importu.
        :return: Seznam názvů nahraných souborů v pořadí reportu.
        """
        return [
            entry["file_name"]
            for entry in self._file_import_results(fake_redis)
            if UPLOADED in str(entry["additional_info_tr"])
        ]

    def uploading_owners(self):
        """
        Vrátí vlastníky souborů v pořadí, v jakém import otevíral spojení pro nahrání.

        :return: Seznam ``ident_cely`` vlastníků.
        """
        return [connector.init_args[0].ident_cely for connector in self.connector_instances]

    def test_files_of_each_owner_are_uploaded_together(self):
        """
        Soubory vlastníka se nahrají v jedné úloze a v pořadí importu (PERF6).

        Vlastníci dostanou historii a každý řádek výsledek obnovy metadat svého vlastníka.
        """
        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b1.txt"},
                {"vazba": self.dokument.ident_cely, "nazev": "a2.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b2.txt"},
            ]
        )

        self.assert_import_success(fake_redis)
        self.assertEqual(self.uploaded_files(fake_redis), ["a1.txt", "a2.txt", "b1.txt", "b2.txt"])
        dokument, projekt = self.dokument.ident_cely, self.projekt.ident_cely
        self.assertEqual(self.uploading_owners(), [dokument, dokument, projekt, projekt])
        self.assertEqual(int(fake_redis.get(f"import_data_files_progress_{JOB_ID}")), 4)
        for owner in (self.dokument, self.projekt):
            self.assertTrue(Historie.objects.filter(vazba=owner.historie, typ_zmeny=IMPORT).exists(), owner)
        fedora_results = self._fedora_update_result(fake_redis)
        for row, owner in enumerate((dokument, projekt, dokument, projekt)):
            self.assertTrue(any(owner in item for item in fedora_results[str(row)]), row)

    def test_failed_file_with_continue_after_error_uploads_the_rest(self):
        """S volbou „pokračovat po chybě“ se po chybě souboru nahrají ostatní soubory všech vlastníků."""
        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.pdf"},
                {"vazba": self.dokument.ident_cely, "nazev": "a2.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b1.txt"},
            ],
            pre_redis_keys=CONTINUE_ON_ERROR,
        )

        self.assertEqual(self.uploaded_files(fake_redis), ["a2.txt", "b1.txt"])
        status_message = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8")
        self.assertIn("cron.tasks.run_data_import.finished_with_errors", status_message)

    def test_failed_file_with_stop_after_error_stops_owner_and_new_owners(self):
        """
        S volbou „zastavit po chybě“ se po chybě souboru nenahraje žádný další soubor.

        Druhý vlastník se spustí dřív, než hlavní vlákno chybu převezme, a proto ho zastaví až kontrola před
        souborem; třetí vlastník se už nespustí.
        """
        druhy_dokument = self._create_dokument("C-FD-991000002")

        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.pdf"},
                {"vazba": self.dokument.ident_cely, "nazev": "a2.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b1.txt"},
                {"vazba": druhy_dokument.ident_cely, "nazev": "c1.txt"},
            ]
        )

        self.assert_import_failed(fake_redis)
        self.assertEqual(self.uploaded_files(fake_redis), [])
        reported = [entry["file_name"] for entry in self._file_import_results(fake_redis)]
        self.assertNotIn("b1.txt", reported)
        self.assertNotIn("c1.txt", reported)

    def test_user_stop_during_file_phase_stops_before_next_file(self):
        """Zastavení uživatelem během fáze souborů ukončí rozběhnuté vlastníky před dalším souborem a nespustí další.

        Zastavení se nastaví při nahrávání prvního souboru. Druhý vlastník běží ve stejné dávce, a proto ho
        zastaví kontrola před souborem; třetí vlastník se už nespustí.
        """

        def get_mime_types_and_stop(bio):
            RedisConnector.get_connection().set(f"import_data_stop_{JOB_ID}", "1")
            return "text/plain"

        druhy_dokument = self._create_dokument("C-FD-991000003")
        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.txt"},
                {"vazba": self.dokument.ident_cely, "nazev": "a2.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b1.txt"},
                {"vazba": druhy_dokument.ident_cely, "nazev": "c1.txt"},
            ],
            extra_patches=[patch("core.models.Soubor.get_mime_types", side_effect=get_mime_types_and_stop)],
        )

        self.assertEqual(self.uploaded_files(fake_redis), ["a1.txt"])
        self.assertIn("stopped_by_user", fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8"))

    def test_user_stop_before_file_phase_uploads_no_file(self):
        """Zastavení uživatelem nastavené před fází souborů zabrání nahrání jakéhokoli souboru."""
        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b1.txt"},
            ],
            pre_redis_keys={f"import_data_stop_{JOB_ID}": "1"},
        )

        self.assertEqual(self.uploaded_files(fake_redis), [])
        self.assertEqual(self.connector_instances, [])
        self.assertIn("stopped_by_user", fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8"))

    def test_failed_stop_check_keeps_uploaded_files_and_stops_import(self):
        """Chyba čtení zastavovacího klíče po prvním souboru vlastníka zachová nahraný soubor v reportu.

        Po nahrání ``a1.txt`` selže jednou čtení ``import_data_stop`` v úloze vlastníka. Nahraný soubor musí
        zůstat ve výsledcích importu, ``a2.txt`` se už nenahraje a import skončí chybou.
        """
        stop_key = f"import_data_stop_{JOB_ID}"
        break_next_stop_read = []

        def get_mime_types_and_break_stop_read(bio):
            break_next_stop_read.append(True)
            return "text/plain"

        original_get = FakeRedis.get

        def get_or_fail_stop_read(fake_redis, key):
            if key == stop_key and break_next_stop_read:
                break_next_stop_read.clear()
                raise ConnectionError("redis unavailable")
            return original_get(fake_redis, key)

        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.txt"},
                {"vazba": self.dokument.ident_cely, "nazev": "a2.txt"},
            ],
            extra_patches=[
                patch("core.models.Soubor.get_mime_types", side_effect=get_mime_types_and_break_stop_read),
                patch.object(FakeRedis, "get", get_or_fail_stop_read),
            ],
        )

        self.assert_import_failed(fake_redis)
        self.assertEqual(self.uploaded_files(fake_redis), ["a1.txt"])
        self.assertEqual(int(fake_redis.get(f"import_data_files_progress_{JOB_ID}")), 1)
        self.assertNotIn("importing_file", fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8"))

    def test_failed_report_write_keeps_remaining_results_of_the_same_owner(self):
        """
        Selhání zápisu jednoho souboru do reportu nezahodí zbylé výsledky téhož vlastníka.

        Výsledky vlastníka už nikdo jiný nezaznamená (jeho úloha není mezi ``running`` v ``run_parallel``),
        takže druhý soubor musí dostat výsledek historie i řádek v reportu, i když zápis prvního selhal.
        Import přesto skončí chybou zápisu do Redisu.
        """
        files_key = f"import_data_files_{JOB_ID}"
        failed_report_writes = []
        original_rpush = FakeRedis.rpush

        def rpush_or_fail_first_report_write(fake_redis, key, value):
            if key == files_key and not failed_report_writes:
                failed_report_writes.append(True)
                raise ConnectionError("redis unavailable")
            return original_rpush(fake_redis, key, value)

        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.txt"},
                {"vazba": self.dokument.ident_cely, "nazev": "a2.txt"},
            ],
            extra_patches=[patch.object(FakeRedis, "rpush", rpush_or_fail_first_report_write)],
        )

        self.assertEqual(failed_report_writes, [True])
        self.assert_import_failed(fake_redis)
        self.assertEqual(self.uploaded_files(fake_redis), ["a2.txt"])
        history_results = json.loads(fake_redis.get(f"import_data_history_record_result_tr_{JOB_ID}"))
        self.assertEqual(len(history_results), 2, history_results)

    def test_upload_finished_after_consumer_error_stays_in_report(self):
        """
        Nahrání, které doběhlo po chybě hlavního vlákna, zůstane v reportu (``on_abandoned``).

        Synchronní exekutor dokončí oba vlastníky hned při odeslání. Při zpracování výsledku prvního z nich
        selže jednou zápis průběhu do Redisu, takže výsledek druhého vlastníka už iterátor nevrátí; přesto
        musí být jeho nahraný soubor ve výsledcích importu. Chyba zápisu průběhu nepatří žádnému souboru,
        takže se nesmí zapsat k řádku žádného z nich.
        """
        progress_key = f"import_data_files_progress_{JOB_ID}"
        failed_progress_writes = []
        original_set = FakeRedis.set

        def set_or_fail_first_progress_write(fake_redis, key, value, ex=None, nx=False):
            # The phase first resets the progress to 0; fail the first write of a processed owner.
            if key == progress_key and value != 0 and not failed_progress_writes:
                failed_progress_writes.append(True)
                raise ConnectionError("redis unavailable")
            return original_set(fake_redis, key, value, ex=ex, nx=nx)

        fake_redis = self.run_parallel_soubor_import(
            [
                {"vazba": self.dokument.ident_cely, "nazev": "a1.txt"},
                {"vazba": self.projekt.ident_cely, "nazev": "b1.txt"},
            ],
            extra_patches=[patch.object(FakeRedis, "set", set_or_fail_first_progress_write)],
        )

        self.assertEqual(failed_progress_writes, [True])
        self.assert_import_failed(fake_redis)
        self.assertCountEqual(self.uploaded_files(fake_redis), ["a1.txt", "b1.txt"])
        self.assertNotIn("redis unavailable", str(self._fedora_update_result(fake_redis)))

"""Jednotkové testy pro ``cron.tasks.run_data_import_validation``."""

import io
import json
import zipfile
from unittest.mock import patch

from core.constants import ROLE_BADATEL_ID
from core.forms import ImportDataAdminForm
from core.import_data_mappers import ImportModelMapper, SouborImportIntegrityError
from core.models import AntivirusCheckResult
from core.repository_connector import FedoraNoResponseError
from core.tests.fake_redis import FakeRedis
from cron import tasks as cron_tasks
from django.contrib.auth.models import Group
from django.db import OperationalError, connection
from django.test import TestCase, override_settings
from dokument.models import Dokument, DokumentCast
from heslar.hesla import HESLAR_LICENCE, HESLAR_ORGANIZACE_TYP, HESLAR_PRISTUPNOST
from heslar.models import Heslar, HeslarNazev, RuianKatastr, RuianKraj, RuianOkres
from notifikace_projekty.models import Pes
from uzivatel.models import Organizace, Osoba, User

JOB_ID = "test-job-validation"
LOCK_TOKEN = "test-lock-token-validation"
USER_IDENT = "U-VAL-001"
USER_EMAIL = "validation-user@example.cz"
USER_ORGANIZACE_IDENT = "ORG-VAL-001"

UZIVATEL_COLUMNS = [
    "ident_cely",
    "first_name",
    "last_name",
    "email",
    "telefon",
    "orcid",
    "jazyk",
    "is_active",
    "is_staff",
    "is_superuser",
    "date_joined",
    "last_login",
    "osoba",
    "organizace",
]


def _uzivatel_row(ident_cely=USER_IDENT, email=USER_EMAIL, organizace=USER_ORGANIZACE_IDENT):
    """Vrátí slovník jednoho platného řádku ``uzivatele.csv`` pro INSERT."""
    return {
        "ident_cely": ident_cely,
        "first_name": "Jan",
        "last_name": "Importovaný",
        "email": email,
        "telefon": "",
        "orcid": "",
        "jazyk": "cs",
        "is_active": "True",
        "is_staff": "False",
        "is_superuser": "False",
        "date_joined": "2024-01-01 00:00:00",
        "last_login": "",
        "osoba": "",
        "organizace": organizace,
    }


def _build_zip(rows: list[dict], file_name: str = "uzivatele.csv") -> bytes:
    """Postaví ZIP archiv s jedním CSV souborem s danými řádky a vrátí jeho bytes."""
    buf = io.BytesIO()
    import csv as csv_module

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        with zf.open(file_name, "w") as f, io.TextIOWrapper(f, encoding="utf-8", newline="") as text_f:
            writer = csv_module.DictWriter(text_f, fieldnames=UZIVATEL_COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
    return buf.getvalue()


def _stage_zip(fake_redis: FakeRedis, blob: bytes, chunk_size: int = 64 * 1024 * 1024) -> int:
    """Nastageuje ZIP blob do FakeRedis po chunkách (zrcadlí POST chování) a vrátí počet chunků."""
    chunk_count = (len(blob) + chunk_size - 1) // chunk_size or 1
    for i in range(chunk_count):
        fake_redis.set(
            f"import_data_file_{JOB_ID}_{i}",
            blob[i * chunk_size : (i + 1) * chunk_size],
        )
    fake_redis.set(f"import_data_file_chunks_{JOB_ID}", chunk_count)
    return chunk_count


class RunDataImportValidationTest(TestCase):
    """Testy ``run_data_import_validation`` s mocknutým Redis, antivirem a Fedora repozitářem."""

    @classmethod
    def setUpTestData(cls):
        """Připraví minimální fixtures — organizaci a uživatele běžícího import."""
        Group.objects.get_or_create(id=ROLE_BADATEL_ID, defaults={"name": "badatel"})
        with patch(
            "core.repository_connector.FedoraRepositoryConnector.check_container_deleted_or_not_exists",
            return_value=True,
        ), patch("xml_generator.models.ModelWithMetadata.save_metadata", lambda *a, **kw: None):
            typ_org_nazev, _ = HeslarNazev.objects.get_or_create(
                id=HESLAR_ORGANIZACE_TYP, defaults={"nazev": "typ_organizace"}
            )
            typ_org, _ = Heslar.objects.get_or_create(
                nazev_heslare=typ_org_nazev,
                zkratka="T",
                defaults={"ident_cely": "HES-VAL-TYPORG-001", "heslo": "Test", "heslo_en": "Test"},
            )
            pristupnost_nazev, _ = HeslarNazev.objects.get_or_create(
                id=HESLAR_PRISTUPNOST, defaults={"nazev": "pristupnost"}
            )
            pristupnost, _ = Heslar.objects.get_or_create(
                nazev_heslare=pristupnost_nazev,
                zkratka="A",
                defaults={"ident_cely": "HES-VAL-PRST-001", "heslo": "Veřejný", "heslo_en": "Public"},
            )
            licence_nazev, _ = HeslarNazev.objects.get_or_create(id=HESLAR_LICENCE, defaults={"nazev": "licence"})
            licence, _ = Heslar.objects.get_or_create(
                nazev_heslare=licence_nazev,
                zkratka="L",
                defaults={"ident_cely": "HES-VAL-LIC-001", "heslo": "Lic", "heslo_en": "Lic"},
            )
            cls.organizace, _ = Organizace.objects.get_or_create(
                ident_cely=USER_ORGANIZACE_IDENT,
                defaults={
                    "nazev": "Org pro validaci",
                    "nazev_zkraceny": "ORGVAL",
                    "typ_organizace": typ_org,
                    "zverejneni_pristupnost": pristupnost,
                    "licence": licence,
                },
            )
            cls.runner = User.objects.create_user(  # type: ignore[attr-defined]
                email="validation-runner@example.cz",
                password="pass",
                is_active=True,
                organizace=cls.organizace,
                ident_cely="U-VAL-RUNNER-001",
                first_name="Validation",
                last_name="Runner",
            )

    def _build_redis(
        self, blob: bytes | None = None, performed_action: str = ImportDataAdminForm.PERFORMED_ACTION_INSERT
    ) -> FakeRedis:
        """Sestaví FakeRedis s nastageovaným ZIPem a per-job klíči tak, jak je nastavuje POST."""
        fake_redis = FakeRedis()
        fake_redis.set(f"import_performed_action_{JOB_ID}", performed_action)
        fake_redis.set(f"import_data_user_{JOB_ID}", str(self.runner.id))
        fake_redis.set(f"import_data_lock_token_{JOB_ID}", LOCK_TOKEN)
        fake_redis.set(f"import_data_phase_{JOB_ID}", cron_tasks.IMPORT_PHASE_VALIDATING)
        fake_redis.set(f"import_data_current_job_{self.runner.id}", JOB_ID)
        fake_redis.set(cron_tasks.RedisConnector.IMPORT_DATA_LOCK_KEY, LOCK_TOKEN)
        fake_redis.set(cron_tasks.RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, JOB_ID)
        fake_redis.set(f"import_data_validation_total_{JOB_ID}", 0)
        fake_redis.set(f"import_data_validation_progress_{JOB_ID}", 0)
        fake_redis.set(f"import_data_valid_{JOB_ID}", "0")
        if blob is not None:
            _stage_zip(fake_redis, blob)
        return fake_redis

    def _run_validation(
        self,
        fake_redis: FakeRedis,
        antivirus_result: AntivirusCheckResult = AntivirusCheckResult.PASSES,
        refresh_lock_side_effect=None,
        finalize_validation_side_effect=None,
        performed_action: str = ImportDataAdminForm.PERFORMED_ACTION_INSERT,
    ):
        """Spustí ``run_data_import_validation`` s mocknutým Redis, antivirem a Fedora."""
        refresh_lock_kwargs = (
            {"side_effect": refresh_lock_side_effect}
            if refresh_lock_side_effect is not None
            else {"return_value": True}
        )
        real_finalize_validation = cron_tasks.RedisConnector.finalize_validation
        finalize_validation_kwargs = (
            {"side_effect": finalize_validation_side_effect}
            if finalize_validation_side_effect is not None
            else {"side_effect": real_finalize_validation}
        )
        with patch("core.connectors.RedisConnector.get_connection", return_value=fake_redis), patch(
            "core.connectors.RedisConnector.refresh_import_lock", **refresh_lock_kwargs
        ), patch("core.connectors.RedisConnector.finalize_validation", **finalize_validation_kwargs), patch(
            "core.connectors.RedisConnector.release_import_lock", return_value=True
        ) as release_lock_mock, patch(
            "core.models.Soubor.check_antivirus", return_value=antivirus_result
        ), patch(
            "core.repository_connector.FedoraRepositoryConnector.check_container_deleted_or_not_exists",
            return_value=True,
        ), patch(
            "xml_generator.models.ModelWithMetadata.save_metadata", lambda *a, **kw: None
        ), patch(
            "uzivatel.models.User.save_metadata", lambda *a, **kw: None
        ), patch(
            "uzivatel.signals.FedoraTransaction"
        ) as signals_fedora_transaction_mock, patch(
            "cron.tasks.check_import_report_directory",
            return_value=("/tmp/fake-import-dir", "/tmp/fake-import-dir/reports", None),
        ), patch(
            "cron.tasks.save_import_report_to_disk", return_value="/tmp/fake-import-dir/reports/report.xlsx"
        ) as report_save_mock:
            self.validation_report_save_mock = report_save_mock
            signals_fedora_transaction_mock.return_value = None
            cron_tasks.run_data_import_validation(JOB_ID, self.runner.id, LOCK_TOKEN, performed_action)
        return release_lock_mock

    def _assert_phase(self, fake_redis: FakeRedis, expected_phase: str):
        """Ověří, že ``import_data_phase_{job_id}`` je nastavena na očekávanou fázi."""
        phase_raw = fake_redis.get(f"import_data_phase_{JOB_ID}")
        self.assertIsNotNone(phase_raw)
        self.assertEqual(phase_raw.decode("utf-8"), expected_phase)

    def _assert_chunks_deleted(self, fake_redis: FakeRedis, chunk_count: int):
        """Ověří, že všechny chunk klíče i count klíč jsou smazány v ``finally``."""
        self.assertIsNone(fake_redis.get(f"import_data_file_chunks_{JOB_ID}"))
        for i in range(chunk_count):
            self.assertIsNone(fake_redis.get(f"import_data_file_{JOB_ID}_{i}"))

    def test_lock_lost_at_start_sets_failed_lock_lost_and_releases_lock(self):
        """Ztráta locku před začátkem nastaví fázi ``failed`` a ``failed_lock_lost`` status; lock se uvolní."""
        fake_redis = self._build_redis(blob=_build_zip([_uzivatel_row()]))

        release_lock_mock = self._run_validation(fake_redis, refresh_lock_side_effect=[False])

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        status_raw = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}")
        self.assertIsNotNone(status_raw)
        self.assertIn("failed_lock_lost", status_raw.decode("utf-8"))
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)
        self.assertTrue(release_lock_mock.called)

    def test_virus_found_sets_failed_error_and_releases_lock(self):
        """Nalezení viru nastaví fázi ``failed`` s ``error`` reason a crash status zprávu; lock se uvolní."""
        fake_redis = self._build_redis(blob=_build_zip([_uzivatel_row()]))

        release_lock_mock = self._run_validation(fake_redis, antivirus_result=AntivirusCheckResult.VIRUS_FOUND)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)
        status_raw = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}")
        self.assertIsNotNone(status_raw)
        self.assertNotIn("failed_lock_lost", status_raw.decode("utf-8"))
        self.assertTrue(release_lock_mock.called)

    def test_bad_zip_sets_failed_error_and_releases_lock(self):
        """Neplatný ZIP nastaví fázi ``failed`` s ``error`` reason; chunky se smažou v ``finally``."""
        fake_redis = self._build_redis(blob=b"this is not a zip file")
        chunk_count = int(fake_redis.get(f"import_data_file_chunks_{JOB_ID}").decode("utf-8"))

        release_lock_mock = self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)
        self.assertTrue(release_lock_mock.called)
        self._assert_chunks_deleted(fake_redis, chunk_count)

    def test_unsupported_files_sets_failed_error(self):
        """ZIP se souborem, pro který neexistuje mapper, nastaví fázi ``failed`` s ``error`` reason."""
        blob = _build_zip([_uzivatel_row()], file_name="nehospodar.csv")
        fake_redis = self._build_redis(blob=blob)

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)

    def test_empty_zip_sets_failed_error(self):
        """ZIP bez CSV souborů nastaví fázi ``failed`` s ``error`` reason."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED):
            pass
        fake_redis = self._build_redis(blob=buf.getvalue())

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)

    def test_empty_csv_sets_failed_error(self):
        """ZIP s prázdným CSV (pouze hlavička, žádné řádky) nastaví fázi ``failed`` s ``error`` reason."""
        blob = _build_zip(rows=[])
        fake_redis = self._build_redis(blob=blob)

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)

    def _run_validation_of_raw_csv(self, content: bytes) -> dict:
        """
        Spustí validaci ZIPu s jedním souborem ``uzivatele.csv`` s daným obsahem a vrátí uloženou stavovou zprávu.

        :param content: Bajty CSV souboru.
        :return: Rozbalená obálka stavové zprávy (``{id, params}``).
        """
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("uzivatele.csv", content)
        fake_redis = self._build_redis(blob=archive.getvalue())

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        return json.loads(fake_redis.get(f"import_data_status_message_tr_{JOB_ID}"))

    def test_csv_not_in_utf8_reports_file_and_encoding(self):
        """CSV v jiném kódování než UTF-8 se ohlásí s názvem souboru jako chyba kódování."""
        status = self._run_validation_of_raw_csv(",".join(UZIVATEL_COLUMNS).encode() + "\nJiří\n".encode("cp1250"))

        self.assertEqual(status["id"], "core_admin.ImportDataInvalidCsvError.message.encoding")
        self.assertEqual(status["params"]["file"], "uzivatele.csv")

    def test_empty_csv_file_reports_file_and_reason(self):
        """Úplně prázdný CSV soubor se ohlásí s názvem souboru jako neplatný CSV."""
        status = self._run_validation_of_raw_csv(b"")

        self.assertEqual(status["id"], "core_admin.ImportDataInvalidCsvError.message.parse")
        self.assertEqual(status["params"]["file"], "uzivatele.csv")

    @override_settings()
    def test_oversized_zip_sets_failed_error(self):
        """ZIP překračující ``IMPORT_ZIP_MAX_UNCOMPRESSED_SIZE`` nastaví fázi ``failed`` s ``error`` reason."""
        blob = _build_zip([_uzivatel_row()])
        fake_redis = self._build_redis(blob=blob)

        with patch("core.admin_sites.AmcrCustomAdminSite.IMPORT_ZIP_MAX_UNCOMPRESSED_SIZE", 0):
            self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_ERROR)

    def _create_users_for_email_move(self):
        """
        Vytvoří dva existující uživatele pro UPDATE, který přesouvá e-mail z jednoho na druhého.

        :return: Dvojice ``(user_a, user_b)``.
        """
        with patch(
            "core.repository_connector.FedoraRepositoryConnector.check_container_deleted_or_not_exists",
            return_value=True,
        ), patch("xml_generator.models.ModelWithMetadata.save_metadata", lambda *a, **kw: None):
            users = [
                User.objects.create_user(  # type: ignore[attr-defined]
                    email=f"move-{suffix}@example.cz",
                    password="pass",
                    is_active=True,
                    organizace=self.organizace,
                    ident_cely=f"U-VAL-MOVE-{suffix}",
                    first_name="Move",
                    last_name=suffix,
                )
                for suffix in ("A", "B")
            ]
        return users[0], users[1]

    def test_update_moving_email_released_by_earlier_row_passes_validation(self):
        """UPDATE, který e-mail uživatele A změní a pak ho přidělí uživateli B, projde validací."""
        user_a, user_b = self._create_users_for_email_move()
        rows = [
            _uzivatel_row(ident_cely=user_a.ident_cely, email="move-a-new@example.cz"),
            _uzivatel_row(ident_cely=user_b.ident_cely, email=user_a.email),
        ]
        fake_redis = self._build_redis(
            blob=_build_zip(rows), performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE
        )

        self._run_validation(fake_redis, performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE)

        details = [
            json.loads(item)["validation_result"]
            for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        ]
        self.assertEqual(details, ["core.admin.import_data.record_valid"] * 2)
        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_AWAITING_APPROVAL)

    def test_update_taking_email_still_held_in_database_is_rejected(self):
        """UPDATE, který přidělí uživateli B e-mail, jenž uživatel A v dávce nezměnil, validace odmítne."""
        user_a, user_b = self._create_users_for_email_move()
        rows = [_uzivatel_row(ident_cely=user_b.ident_cely, email=user_a.email)]
        fake_redis = self._build_redis(
            blob=_build_zip(rows), performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE
        )

        self._run_validation(fake_redis, performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        self.assertEqual(
            fake_redis.get(f"import_data_failure_reason_{JOB_ID}").decode("utf-8"),
            cron_tasks.IMPORT_FAILURE_REASON_VALIDATION_REJECTED,
        )
        result = json.loads(fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)[0])
        stored = json.loads(result["validation_result"])
        self.assertEqual(stored["id"], "core_admin.ImportDataError.message.invalid_model_values")
        self.assertEqual(stored["params"]["model"], "user")
        self.assertIn("email:", stored["params"]["details"])

    def test_all_valid_sets_awaiting_approval_and_holds_lock(self):
        """Úspěšná validace všech řádků nastaví ``awaiting_approval``, ``valid=1`` a lock se NEuvolní."""
        blob = _build_zip([_uzivatel_row()])
        fake_redis = self._build_redis(blob=blob)

        release_lock_mock = self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_AWAITING_APPROVAL)
        valid_raw = fake_redis.get(f"import_data_valid_{JOB_ID}")
        self.assertIsNotNone(valid_raw)
        self.assertEqual(valid_raw.decode("utf-8"), "1")
        self.assertFalse(release_lock_mock.called, "Na úspěšné cestě se lock nesmí uvolnit.")
        count_raw = fake_redis.get(f"import_data_count_{JOB_ID}")
        self.assertIsNotNone(count_raw)
        self.assertEqual(int(count_raw.decode("utf-8")), 1)
        details = fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        self.assertEqual(len(details), 1)
        result = json.loads(details[0].decode("utf-8"))
        self.assertEqual(result["validation_result"], "core.admin.import_data.record_valid")
        progress_raw = fake_redis.get(f"import_data_validation_progress_{JOB_ID}")
        self.assertIsNotNone(progress_raw)
        self.assertEqual(int(progress_raw.decode("utf-8")), 1)

    def _validate_single_row(self, row: dict, null_values: list[str] | None = None) -> dict:
        """
        Zvaliduje jeden řádek ``uzivatele.csv`` a vrátí jeho záznam připravený pro import.

        :param row: Řádek CSV.
        :param null_values: Hodnoty pro prázdnou buňku zvolené ve formuláři importu; ``None`` = nevyplněné.
        :return: Záznam uložený pro importní fázi.
        """
        fake_redis = self._build_redis(blob=_build_zip([row]))
        if null_values is not None:
            fake_redis.set(f"import_null_values_{JOB_ID}", json.dumps(null_values))

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_AWAITING_APPROVAL)
        return json.loads(fake_redis.get(f"import_data_{JOB_ID}_record_0"))

    def test_text_na_is_kept_without_null_values(self):
        """Bez zvolených hodnot pro prázdnou buňku se text NA uloží jako text, ne jako prázdná hodnota."""
        record = self._validate_single_row({**_uzivatel_row(), "last_name": "NA"})

        self.assertEqual(record["last_name"], "NA")
        self.assertIsNone(record["telefon"])

    def test_each_chosen_null_value_is_read_as_empty_value(self):
        """Buňka rovná kterékoli ze zvolených hodnot pro prázdnou buňku se načte jako prázdná hodnota."""
        record = self._validate_single_row({**_uzivatel_row(), "osoba": "NA", "telefon": "-"}, null_values=["NA", "-"])

        self.assertIsNone(record["osoba"])
        self.assertIsNone(record["telefon"])

    def test_blank_cell_is_read_as_empty_value(self):
        """Buňka jen s mezerami je prázdná i bez zvolených hodnot pro prázdnou buňku."""
        record = self._validate_single_row({**_uzivatel_row(), "telefon": "   "})

        self.assertIsNone(record["telefon"])

    def test_chosen_null_value_matches_without_surrounding_spaces_and_text_is_kept(self):
        """Zvolená hodnota se porovná bez okolních mezer; ostatní texty se načtou beze změny, i ``nan``."""
        record = self._validate_single_row(
            {**_uzivatel_row(), "osoba": " NA ", "first_name": "nan", "last_name": " Novák "}, null_values=["NA"]
        )

        self.assertIsNone(record["osoba"])
        self.assertEqual(record["first_name"], "nan")
        self.assertEqual(record["last_name"], " Novák ")

    def test_null_values_field_has_default_markers(self):
        """Pole pro prázdné hodnoty je předvyplněné výchozími hodnotami; kód importu je jinak nepoužívá."""
        form = ImportDataAdminForm()

        self.assertEqual(form.fields["null_values"].initial, "nan, NaN, none, None, null, NULL")

    def test_null_values_field_splits_comma_separated_text(self):
        """Pole formuláře rozdělí text podle čárek, ořeže mezery a vynechá prázdné položky."""
        form = ImportDataAdminForm(data={"null_values": " NA, null,, -"})
        form.is_valid()

        self.assertEqual(form.cleaned_data["null_values"], ["NA", "null", "-"])

    def test_reset_during_finalization_cannot_publish_awaiting_approval(self):
        """Reset těsně před finalizací zabrání přechodu validace do ``awaiting_approval``."""
        fake_redis = self._build_redis(blob=_build_zip([_uzivatel_row()]))
        real_finalize_validation = cron_tasks.RedisConnector.finalize_validation

        def reset_then_finalize(connection, job_id, approval_ttl_seconds):
            connection.set(f"import_data_stop_{job_id}", "1")
            connection.set(f"import_data_phase_{job_id}", cron_tasks.IMPORT_PHASE_FAILED)
            connection.delete(cron_tasks.RedisConnector.IMPORT_DATA_LOCK_KEY)
            return real_finalize_validation(connection, job_id, approval_ttl_seconds)

        release_lock_mock = self._run_validation(
            fake_redis,
            finalize_validation_side_effect=reset_then_finalize,
        )

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        status = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8")
        self.assertIn("failed_lock_lost", status)
        self.assertTrue(release_lock_mock.called)

    def test_user_stop_during_finalization_reports_stopped_not_lock_lost(self):
        """Stop klik během finalizace (fáze stále ``validating``) se hlásí jako ``stopped``, ne jako lock-lost error."""
        fake_redis = self._build_redis(blob=_build_zip([_uzivatel_row()]))
        real_finalize_validation = cron_tasks.RedisConnector.finalize_validation

        def stop_then_finalize(connection, job_id, approval_ttl_seconds):
            # Only the stop sentinel is set (as core.views.DataImportStop does) — phase stays
            # "validating", unlike an admin reset which also rewrites the phase.
            connection.set(f"import_data_stop_{job_id}", "1")
            return real_finalize_validation(connection, job_id, approval_ttl_seconds)

        self._run_validation(
            fake_redis,
            finalize_validation_side_effect=stop_then_finalize,
        )

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_STOPPED)
        status = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8")
        self.assertIn("stopped_by_user", status)
        self.assertNotIn("failed_lock_lost", status)
        self.assertIsNone(fake_redis.get(f"import_data_failure_reason_{JOB_ID}"))

    def test_lock_replaced_during_finalization_cannot_publish_awaiting_approval(self):
        """Cizí lock získaný před finalizací zůstane zachován a validace skončí jako ``failed``."""
        fake_redis = self._build_redis(blob=_build_zip([_uzivatel_row()]))
        real_finalize_validation = cron_tasks.RedisConnector.finalize_validation
        replacement_token = "replacement-lock-token"
        replacement_job_id = "replacement-job"

        def replace_lock_then_finalize(connection, job_id, approval_ttl_seconds):
            connection.set(cron_tasks.RedisConnector.IMPORT_DATA_LOCK_KEY, replacement_token)
            connection.set(cron_tasks.RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, replacement_job_id)
            connection.set(f"import_data_current_job_{self.runner.id}", replacement_job_id)
            return real_finalize_validation(connection, job_id, approval_ttl_seconds)

        self._run_validation(
            fake_redis,
            finalize_validation_side_effect=replace_lock_then_finalize,
        )

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        self.assertEqual(
            fake_redis.get(cron_tasks.RedisConnector.IMPORT_DATA_LOCK_KEY).decode("utf-8"), replacement_token
        )
        self.assertEqual(
            fake_redis.get(cron_tasks.RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY).decode("utf-8"), replacement_job_id
        )
        self.assertEqual(
            fake_redis.get(f"import_data_current_job_{self.runner.id}").decode("utf-8"), replacement_job_id
        )

    def test_some_invalid_sets_failed_validation_rejected_and_releases_lock(self):
        """Řádek s neexistující organizací nastaví ``failed`` s ``validation_rejected`` reason a uvolní lock."""
        # Neexistující organizace → LookupImportField vyvolá ImportDataMissingReferencedValueError.
        rows = [
            _uzivatel_row(ident_cely="U-VAL-OK", email="ok@example.cz"),
            _uzivatel_row(ident_cely="U-VAL-BAD", email="bad@example.cz", organizace="ORG-DOES-NOT-EXIST"),
        ]
        blob = _build_zip(rows)
        fake_redis = self._build_redis(blob=blob)

        release_lock_mock = self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(
            failure_reason_raw.decode("utf-8"),
            cron_tasks.IMPORT_FAILURE_REASON_VALIDATION_REJECTED,
        )
        valid_raw = fake_redis.get(f"import_data_valid_{JOB_ID}")
        self.assertIsNotNone(valid_raw)
        self.assertEqual(valid_raw.decode("utf-8"), "0")
        status_raw = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}")
        self.assertIsNotNone(status_raw)
        status_decoded = status_raw.decode("utf-8")
        self.assertIn("validation_rejected", status_decoded)
        self.assertNotIn("failed_lock_lost", status_decoded)
        self.assertTrue(release_lock_mock.called, "Při validation_rejected se lock musí uvolnit.")
        details = fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        self.assertEqual(len(details), 2)
        persisted_results = [
            json.loads(item) for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        ]
        self.assertEqual(len(persisted_results), 2)
        self.assertEqual([result["item_order"] for result in persisted_results], [0, 1])
        self.assertGreaterEqual(self.validation_report_save_mock.call_count, 2)

    def _run_validation_with_row_error(self, err: Exception) -> FakeRedis:
        """
        Spustí validaci tří platných řádků, při níž kontrola prostředního z nich skončí výjimkou.

        :param err: Výjimka vyvolaná při kontrole druhého řádku.
        :return: FakeRedis s výsledkem validace.
        """
        rows = [_uzivatel_row(ident_cely=f"U-VAL-{n}", email=f"row{n}@example.cz") for n in range(3)]
        fake_redis = self._build_redis(blob=_build_zip(rows))
        with patch.object(ImportModelMapper, "validate_model_records", side_effect=[None, err, None]):
            self._run_validation(fake_redis)
        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        return fake_redis

    def test_unexpected_row_error_is_reported_on_row_and_validation_continues(self):
        """Neočekávaná výjimka odmítne jen svůj řádek, další řádky se ověří a dávka neprojde (issue #4656)."""
        # ValueError hlídá, že chybu řádku nezachytí vnější ``except ValueError`` určený pro celou dávku.
        for err in (RuntimeError("boom"), ValueError("boom")):
            with self.subTest(err=type(err).__name__):
                with self.assertLogs("cron.tasks", level="ERROR") as logs:
                    fake_redis = self._run_validation_with_row_error(err)

                self.assertEqual(
                    fake_redis.get(f"import_data_failure_reason_{JOB_ID}").decode("utf-8"),
                    cron_tasks.IMPORT_FAILURE_REASON_VALIDATION_REJECTED,
                )
                results = [
                    json.loads(item) for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
                ]
                self.assertEqual(
                    [result["validation_result"] for result in results],
                    [
                        "core.admin.import_data.record_valid",
                        "core.admin.import_data.error.unexpected_row_error",
                        "core.admin.import_data.record_valid",
                    ],
                )
                self.assertEqual(json.loads(fake_redis.get(f"import_data_invalid_records_{JOB_ID}")), [1])
                self.assertIn("boom", "\n".join(logs.output))

    def test_lost_connection_stops_whole_validation(self):
        """Nedostupná databáze nebo Fedora ukončí celou validaci, protože by selhal každý další řádek."""
        for err in (OperationalError("lost"), FedoraNoResponseError("http://fedora.test", "lost", None)):
            with self.subTest(err=type(err).__name__):
                fake_redis = self._run_validation_with_row_error(err)

                self.assertEqual(
                    fake_redis.get(f"import_data_failure_reason_{JOB_ID}").decode("utf-8"),
                    cron_tasks.IMPORT_FAILURE_REASON_ERROR,
                )
                self.assertEqual(len(fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)), 1)

    def test_rejected_row_stores_message_id_for_reader_translation(self):
        """Chyba řádku se uloží jako překladové ID s parametry a přeloží ji až čtenář."""
        rows = [_uzivatel_row(ident_cely="U-VAL-BAD", email="bad@example.cz", organizace="ORG-DOES-NOT-EXIST")]
        fake_redis = self._build_redis(blob=_build_zip(rows))

        self._run_validation(fake_redis)

        result = json.loads(fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)[0])
        stored = json.loads(result["validation_result"])
        self.assertTrue(stored["id"].startswith("core_admin.ImportDataMissingReferencedValueError.message"))
        self.assertEqual(stored["params"]["value"], "ORG-DOES-NOT-EXIST")

    def test_update_with_empty_length_limited_cells_reports_every_row(self):
        """Prázdné buňky v polích s omezenou délkou neukončí validaci výjimkou (issue #4656, případ 1c).

        Prázdná buňka dříve dorazila do kontroly délky jako ``NaN`` a validace skončila na
        ``TypeError: object of type 'float' has no len()`` bez výsledků řádků. Neplatný rok v posledním řádku
        ověřuje, že validace dojde až na konec dávky a odmítne jen tento řádek.
        """
        # bulk_create nevolá signály, takže se nezapisuje do Fedory.
        Osoba.objects.bulk_create(
            Osoba(
                ident_cely=f"OS-VAL-{number}",
                jmeno="Jan",
                prijmeni=f"Testovací {number}",
                vypis=f"Testovací {number}, J.",
                vypis_cely=f"Testovací {number}, Jan",
            )
            for number in (1, 2, 3)
        )
        csv_text = (
            "ident_cely,rodne_prijmeni,rok_narozeni,orcid,wikidata\n"
            "OS-VAL-1,,1950,,\n"
            "OS-VAL-2,Rodná,,0000-0000-0000-0001,\n"
            "OS-VAL-3,,abc,,\n"
        )
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("osoby.csv", csv_text)
        fake_redis = self._build_redis(
            blob=archive.getvalue(), performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE
        )

        self._run_validation(fake_redis, performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        self.assertEqual(
            fake_redis.get(f"import_data_failure_reason_{JOB_ID}").decode("utf-8"),
            cron_tasks.IMPORT_FAILURE_REASON_VALIDATION_REJECTED,
        )
        results = [
            json.loads(item)["validation_result"]
            for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        ]
        self.assertEqual(len(results), 3)
        self.assertEqual(results[:2], ["core.admin.import_data.record_valid"] * 2)
        self.assertIn("abc", results[2])

    def test_partial_update_breaking_composite_unique_key_is_rejected_per_row(self):
        """Změna samotného příjmení se ověří s uloženým jménem proti DB i proti dávce (issue #4656, případ 3a)."""
        osoby = (
            ("OS-VAL-1", "Alexandr", "Debnar"),
            ("OS-VAL-2", "Alexandr", "Novák"),
            ("OS-VAL-3", "Cyril", "Ambros"),
            ("OS-VAL-4", "Cyril", "Merhaut"),
        )
        # bulk_create nevolá signály, takže se nezapisuje do Fedory.
        Osoba.objects.bulk_create(
            Osoba(
                ident_cely=ident_cely,
                jmeno=jmeno,
                prijmeni=prijmeni,
                vypis=f"{prijmeni}, {jmeno[0]}.",
                vypis_cely=f"{prijmeni}, {jmeno}",
            )
            for ident_cely, jmeno, prijmeni in osoby
        )
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "osoby.csv",
                "ident_cely,prijmeni\nOS-VAL-2,Debnar\nOS-VAL-3,Ambros-Merhaut\nOS-VAL-4,Ambros-Merhaut\n",
            )
        fake_redis = self._build_redis(
            blob=archive.getvalue(), performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE
        )

        self._run_validation(fake_redis, performed_action=ImportDataAdminForm.PERFORMED_ACTION_UPDATE)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        results = [
            json.loads(item)["validation_result"]
            for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        ]
        self.assertEqual(len(results), 3)
        self.assertIn("invalid_model_values", results[0])
        self.assertEqual(results[1], "core.admin.import_data.record_valid")
        self.assertIn("duplicate_in_batch", results[2])

    def test_komponenta_may_reference_dokument_cast_from_same_batch(self):
        """Komponenta smí odkazovat na část dokumentu z téže dávky, i když je její soubor v ZIPu první.

        Odkaz na část, která není v databázi ani v dávce, validace dál odmítne.
        """
        heslo = self.organizace.typ_organizace
        # bulk_create nevolá signály, takže se nezapisuje do Fedory ani neplánují úlohy.
        Dokument.objects.bulk_create(
            [
                Dokument(
                    ident_cely="C-TX-000000001",
                    stav=1,
                    rada=heslo,
                    typ_dokumentu=heslo,
                    material_originalu=heslo,
                    organizace=self.organizace,
                    pristupnost=self.organizace.zverejneni_pristupnost,
                )
            ]
        )
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "komponenty.csv",
                "ident_cely,vazba,obdobi,areal,jistota,presna_datace,poznamka\n"
                "C-TX-000000001-K001,C-TX-000000001-D001,,,,,\n"
                "C-TX-000000001-K002,C-TX-000000001-D009,,,,,\n",
            )
            zf.writestr(
                "dokumenty_casti.csv",
                "ident_cely,dokument,archeologicky_zaznam,projekt,poznamka\nC-TX-000000001-D001,C-TX-000000001,,,\n",
            )
        fake_redis = self._build_redis(blob=archive.getvalue())

        self._run_validation(fake_redis)

        results = [json.loads(item) for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)]
        self.assertEqual(
            [result["file_name"] for result in results], ["dokumenty_casti.csv", "komponenty.csv", "komponenty.csv"]
        )
        self.assertEqual(
            [result["validation_result"] for result in results[:2]], ["core.admin.import_data.record_valid"] * 2
        )
        self.assertIn("C-TX-000000001-D009", results[2]["validation_result"])
        self.assertFalse(DokumentCast.objects.exists())

    def test_nonexistent_user_insert_in_uzivatele_opravneni_is_rejected_per_row(self):
        """INSERT s neexistujícím uživatelem v uzivatele_opravneni.csv odmítne konkrétní řádek.

        ``map()`` proběhne před ``import_validation`` a ``create_records``. Metoda
        ``UzivatelOpravneniMapper.get_mapping()`` dohledává uživatele přes ``LookupImportField(User)``;
        chybějící uživatel vyvolá ``ImportDataMissingReferencedValueError`` (potomka ``ImportDataError``).
        Obsluha chyby řádku ji zachytí a ``create_records`` se pro tento řádek nezavolá.
        Úloha skončí s důvodem ``validation_rejected``, nikoli obecnou chybou ``error``.
        """
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("uzivatele_opravneni.csv", "uzivatel,skupina\nU-DOES-NOT-EXIST,archeolog\n")
        fake_redis = self._build_redis(blob=archive.getvalue())

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        failure_reason_raw = fake_redis.get(f"import_data_failure_reason_{JOB_ID}")
        self.assertIsNotNone(failure_reason_raw)
        self.assertEqual(failure_reason_raw.decode("utf-8"), cron_tasks.IMPORT_FAILURE_REASON_VALIDATION_REJECTED)
        status_raw = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}")
        self.assertIsNotNone(status_raw)
        self.assertIn("validation_rejected", status_raw.decode("utf-8"))

    def _create_katastry(self, *kody: int) -> list:
        """Vytvoří katastry RÚIAN s danými kódy (pod jedním krajem a okresem)."""
        point_wkt = "SRID=4326;POINT(14.5 50.0)"
        multipoly_wkt = "SRID=4326;MULTIPOLYGON(((14.4 49.9, 14.6 49.9, 14.6 50.1, 14.4 50.1, 14.4 49.9)))"
        kraj = RuianKraj(
            nazev="Kraj-VAL", kod=99, rada_id="X", nazev_en="Kraj-VAL", definicni_bod=point_wkt, hranice=multipoly_wkt
        )
        kraj.suppress_signal = True
        kraj.save()
        okres = RuianOkres(
            nazev="Okres-VAL",
            kraj=kraj,
            spz="VLX",
            kod=9999,
            nazev_en="Okres-VAL",
            definicni_bod=point_wkt,
            hranice=multipoly_wkt,
        )
        okres.suppress_signal = True
        okres.save()
        katastry = []
        for kod in kody:
            katastr = RuianKatastr(
                nazev=f"Katastr-{kod}", kod=kod, okres=okres, definicni_bod=point_wkt, hranice=multipoly_wkt
            )
            katastr.suppress_signal = True
            katastr.save()
            katastry.append(katastr)
        return katastry

    def test_duplicate_notifikace_projekty_insert_is_rejected_per_row(self):
        """Opakovaná dvojice (uživatel, RÚIAN) v ``uzivatele_notifikace_projekty.csv`` se odmítne (issue #4645).

        Bez kontroly dávky prošly všechny řádky a INSERT druhého skončil na ``unique_pes``. Validace
        dokončí všechny řádky, odmítne jen opakovaný řádek a nic nezapíše.
        """
        with patch(
            "core.repository_connector.FedoraRepositoryConnector.check_container_deleted_or_not_exists",
            return_value=True,
        ), patch("xml_generator.models.ModelWithMetadata.save_metadata", lambda *a, **kw: None):
            katastr_a, katastr_b = self._create_katastry(999016, 999024)
        user = self.runner.ident_cely
        csv_text = (
            "uzivatel,ruian\n"
            f"{user},ruian-{katastr_a.kod}\n"
            f"{user},ruian-{katastr_a.kod}\n"
            f"{user},ruian-{katastr_b.kod}\n"
        )
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("uzivatele_notifikace_projekty.csv", csv_text)
        fake_redis = self._build_redis(blob=archive.getvalue())

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        self.assertEqual(
            fake_redis.get(f"import_data_failure_reason_{JOB_ID}").decode("utf-8"),
            cron_tasks.IMPORT_FAILURE_REASON_VALIDATION_REJECTED,
        )
        results = {
            result["item_order"]: result["validation_result"]
            for result in (
                json.loads(item) for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
            )
        }
        self.assertEqual(sorted(results), [0, 1, 2])
        self.assertEqual(results[0], "core.admin.import_data.record_valid")
        self.assertNotEqual(results[1], "core.admin.import_data.record_valid")
        self.assertEqual(results[2], "core.admin.import_data.record_valid")
        self.assertFalse(Pes.objects.filter(user=self.runner).exists())

    def test_duplicate_soubory_across_zip_paths_is_rejected(self):
        """Duplicitní soubor v různých cestách ZIPu sdílí stav dávky a validace jej odmítne."""

        class SouborMapperStub:
            """Napodobuje mapper souborů a odmítá opakovaný logický klíč v jedné dávce."""

            allow_update = True

            def __init__(self, row):
                self.row = row

            @staticmethod
            def validate_batch_ordering(rows):
                return None

            def map(self, performed_action, **kwargs):
                return {"logical_key": self.row["logical_key"]}

            def check_required_fields(self, performed_action):
                return None

            def import_validation(self, performed_action, user_id, seen_in_batch=None):
                key = self.row["logical_key"]
                if key in seen_in_batch:
                    raise SouborImportIntegrityError("X-TEST", key)
                seen_in_batch.add(key)
                return {"logical_key": key}

            def create_records(self, performed_action):
                return []

            def validate_model_records(self, records, performed_action, batch_state):
                return None

        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("a/soubory.csv", "logical_key\nduplicate.txt\n")
            zf.writestr("b/soubory.csv", "logical_key\nduplicate.txt\n")
        fake_redis = self._build_redis(blob=archive.getvalue())

        with patch.object(
            cron_tasks.ImportModelMapper,
            "get_import_data_mapper_dict",
            return_value={"soubory": SouborMapperStub},
        ), patch.object(
            cron_tasks.ImportModelMapper,
            "get_import_data_mapper",
            return_value=SouborMapperStub,
        ):
            self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_FAILED)
        self.assertEqual(fake_redis.get(f"import_data_valid_{JOB_ID}").decode("utf-8"), "0")
        results = [json.loads(item) for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)]
        self.assertEqual(len(results), 2)
        self.assertEqual([item["file_name"] for item in results], ["soubory.csv", "soubory.csv"])
        self.assertEqual(results[0]["validation_result"], "core.admin.import_data.record_valid")
        self.assertIn("duplicate.txt", results[1]["validation_result"])

    def test_failed_validation_rejected_and_error_never_share_status_string(self):
        """``validation_rejected`` a ``error`` reason nesmí sdílet stejnou status zprávu."""
        # validation_rejected cesta
        rows = [_uzivatel_row(ident_cely="U-VAL-BAD", email="bad@example.cz", organizace="ORG-DOES-NOT-EXIST")]
        fake_redis_rejected = self._build_redis(blob=_build_zip(rows))
        self._run_validation(fake_redis_rejected)
        rejected_status = fake_redis_rejected.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8")

        # error cesta (bad zip)
        fake_redis_error = self._build_redis(blob=b"not a zip")
        self._run_validation(fake_redis_error)
        error_status = fake_redis_error.get(f"import_data_status_message_tr_{JOB_ID}").decode("utf-8")

        self.assertNotEqual(rejected_status, error_status)
        self.assertIn("validation_rejected", rejected_status)

    def test_stop_sentinel_mid_validation_sets_stopped_and_releases_lock(self):
        """Předem nastavený stop sentinel způsobí zastavení po prvním řádku a fázi ``stopped``; lock se uvolní."""
        rows = [
            _uzivatel_row(ident_cely="U-VAL-STOP-1", email="stop-1@example.cz"),
            _uzivatel_row(ident_cely="U-VAL-STOP-2", email="stop-2@example.cz"),
        ]
        blob = _build_zip(rows)
        fake_redis = self._build_redis(blob=blob)
        fake_redis.set(f"import_data_stop_{JOB_ID}", "1")

        release_lock_mock = self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_STOPPED)
        status_raw = fake_redis.get(f"import_data_status_message_tr_{JOB_ID}")
        self.assertIsNotNone(status_raw)
        self.assertIn("stopped_by_user", status_raw.decode("utf-8"))
        self.assertTrue(release_lock_mock.called)

    def test_stop_after_non_checkpoint_rows_flushes_complete_results_before_report(self):
        """Stop po dvou řádcích zapíše oba výsledky do Redis ještě před terminálním reportem."""
        rows = [
            _uzivatel_row(ident_cely="U-VAL-STOP-1", email="stop-1@example.cz"),
            _uzivatel_row(ident_cely="U-VAL-STOP-2", email="stop-2@example.cz"),
            _uzivatel_row(ident_cely="U-VAL-STOP-3", email="stop-3@example.cz"),
        ]
        fake_redis = self._build_redis(blob=_build_zip(rows))
        refresh_count = 0

        def stop_before_third_row(*args, **kwargs):
            nonlocal refresh_count
            refresh_count += 1
            # One initial refresh precedes validation; subsequent calls precede individual rows.
            if refresh_count == 4:
                fake_redis.set(f"import_data_stop_{JOB_ID}", "1")
            return True

        self._run_validation(fake_redis, refresh_lock_side_effect=stop_before_third_row)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_STOPPED)
        persisted_results = [
            json.loads(item) for item in fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1)
        ]
        self.assertEqual(len(persisted_results), 2)
        self.assertEqual([result["item_order"] for result in persisted_results], [0, 1])
        self.assertGreaterEqual(self.validation_report_save_mock.call_count, 2)

    def test_chunked_zip_is_reassembled_byte_for_byte(self):
        """ZIP rozdělený na více chunků se reassemblovat byte-for-byte a správně zvaliduje."""
        blob = _build_zip([_uzivatel_row()])
        # Vynutíme více chunků tím, že nastageujeme s malým chunk_size.
        small_chunk = 64
        fake_redis = self._build_redis(blob=blob)
        # Přepíšeme staging malými chunky.
        for i in range((len(blob) + small_chunk - 1) // small_chunk):
            fake_redis.set(
                f"import_data_file_{JOB_ID}_{i}",
                blob[i * small_chunk : (i + 1) * small_chunk],
            )
        chunk_count = (len(blob) + small_chunk - 1) // small_chunk
        fake_redis.set(f"import_data_file_chunks_{JOB_ID}", chunk_count)
        self.assertGreater(chunk_count, 1)

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_AWAITING_APPROVAL)
        valid_raw = fake_redis.get(f"import_data_valid_{JOB_ID}")
        self.assertIsNotNone(valid_raw)
        self.assertEqual(valid_raw.decode("utf-8"), "1")
        self._assert_chunks_deleted(fake_redis, chunk_count)

    def test_failure_path_expires_data_keys_not_deletes_them(self):
        """Na ``failed`` cestě se datové klíče expirují (ne mažou) — report zůstává stažitelný."""
        blob = _build_zip([_uzivatel_row()])
        fake_redis = self._build_redis(blob=blob)

        self._run_validation(fake_redis, antivirus_result=AntivirusCheckResult.VIRUS_FOUND)

        # Datové klíče musí stále existovat.
        self.assertIsNotNone(fake_redis.get(f"import_data_validation_progress_{JOB_ID}"))
        self.assertIsNotNone(fake_redis.get(f"import_data_status_message_tr_{JOB_ID}"))
        # TTL musí zůstat na 6 h i bez řádků validačního detailu.
        self.assertEqual(
            fake_redis.ttl(f"import_data_validation_progress_{JOB_ID}"),
            cron_tasks.IMPORT_DATA_EXPIRATION_SECONDS,
        )
        # Chunk klíče se naopak mažou (ne expirují).
        chunks_raw = fake_redis.get(f"import_data_file_chunks_{JOB_ID}")
        self.assertIsNone(chunks_raw)

    def test_success_path_expires_per_job_data_keys_after_approval_window(self):
        """Na úspěšné cestě mají per-job datové klíče sedmidenní TTL pro awaiting_approval okno."""
        blob = _build_zip([_uzivatel_row()])
        fake_redis = self._build_redis(blob=blob)

        self._run_validation(fake_redis)

        self._assert_phase(fake_redis, cron_tasks.IMPORT_PHASE_AWAITING_APPROVAL)
        self.assertTrue(fake_redis.lrange(f"import_data_validation_details_{JOB_ID}", 0, -1))
        self.assertIsNotNone(fake_redis.get(f"import_data_count_{JOB_ID}"))
        self.assertIsNotNone(fake_redis.get(f"import_data_valid_{JOB_ID}"))
        self.assertEqual(
            fake_redis.ttl(f"import_data_validation_details_{JOB_ID}"),
            cron_tasks.IMPORT_DATA_AWAITING_APPROVAL_TTL_SECONDS,
        )
        # Per-user pointer zůstává během omezeného okna schválení dostupný.
        self.assertIsNotNone(fake_redis.get(f"import_data_current_job_{self.runner.id}"))
        self.assertEqual(
            fake_redis.ttl(f"import_data_current_job_{self.runner.id}"),
            cron_tasks.IMPORT_DATA_AWAITING_APPROVAL_TTL_SECONDS,
        )

    def test_read_only_contract_no_db_writes_during_validation(self):
        """Během validace se do DB nezapíše — žádný INSERT/UPDATE/DELETE (read-only kontrakt)."""
        from django.test.utils import CaptureQueriesContext

        blob = _build_zip([_uzivatel_row()])
        fake_redis = self._build_redis(blob=blob)

        with CaptureQueriesContext(connection) as ctx:
            self._run_validation(fake_redis)

        write_prefixes = ("insert", "update", "delete")
        writes = [
            q["sql"].lower()
            for q in ctx.captured_queries
            if q["sql"].lower().split()[0:1] and q["sql"].lower().split()[0] in write_prefixes
        ]
        self.assertEqual(writes, [], "Během validace se nesmí provést žádný DB zápis.")
        self.assertFalse(User.objects.filter(ident_cely=USER_IDENT).exists())

    def test_read_only_contract_fedora_save_metadata_not_called(self):
        """Během validace se nezavolá ``save_metadata`` ani jiné Fedora external-write entry pointy."""
        blob = _build_zip([_uzivatel_row()])
        fake_redis = self._build_redis(blob=blob)

        with patch("core.connectors.RedisConnector.get_connection", return_value=fake_redis), patch(
            "core.connectors.RedisConnector.refresh_import_lock", return_value=True
        ), patch("core.connectors.RedisConnector.release_import_lock", return_value=True), patch(
            "core.models.Soubor.check_antivirus", return_value=AntivirusCheckResult.PASSES
        ), patch(
            "xml_generator.models.ModelWithMetadata.save_metadata"
        ) as save_metadata_mock, patch(
            "uzivatel.models.User.save_metadata"
        ) as user_save_metadata_mock, patch(
            "core.repository_connector.FedoraRepositoryConnector.save_binary_file"
        ) as save_binary_file_mock, patch(
            "cron.tasks.check_import_report_directory",
            return_value=("/tmp/fake-import-dir", "/tmp/fake-import-dir/reports", None),
        ), patch(
            "cron.tasks.save_import_report_to_disk", return_value="/tmp/fake-import-dir/reports/report.xlsx"
        ):
            cron_tasks.run_data_import_validation(
                JOB_ID, self.runner.id, LOCK_TOKEN, ImportDataAdminForm.PERFORMED_ACTION_INSERT
            )

        save_metadata_mock.assert_not_called()
        user_save_metadata_mock.assert_not_called()
        save_binary_file_mock.assert_not_called()

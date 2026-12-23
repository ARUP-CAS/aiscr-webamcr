"""Testy odmítnutí fotografií PAS na úrovni webového endpointu (HTTP 413 a 422) a zrušení Fedora transakce."""

import io
import json
import os
import tempfile
from unittest import mock

from core.exceptions import GpsDataRemovalError, PasImageRejectedError, PasImageTooLargeError
from core.management.commands.utils.file_storage import (
    save_single_file_from_storage_impl,
)
from core.models import AntivirusCheckResult, Soubor
from core.repository_connector import (
    FedoraTransactionStatus,
    rollback_fedora_transaction_safely,
)
from core.views import NewFileUploadView
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, SimpleTestCase
from django.utils.translation import gettext as _
from pas.models import SamostatnyNalez


class WebPasUploadRejectionTests(SimpleTestCase):
    """``BasePostUploadView.post`` vrací status výjimky odmítnutí fotografie a ruší aktivní transakci."""

    def _post(self, error):
        """Odešle POST s fotografií; ``handle_upload`` vyvolá zadanou výjimku.

        :param error: Výjimka, kterou má ``handle_upload`` vyvolat.
        :return: Dvojice ``(odpověď, transakce)``.
        """
        request = RequestFactory().post(
            "/soubor/nahrat/odeslat/pas/C-1",
            {"file": SimpleUploadedFile("photo.png", b"data")},
        )
        request.user = mock.Mock(pk=1, is_authenticated=True)
        transaction = mock.Mock(status=FedoraTransactionStatus.ACTIVE)
        with (
            mock.patch("core.views.FedoraTransaction", return_value=transaction),
            mock.patch("core.views.Soubor.check_mime_for_url", return_value=True),
            mock.patch(
                "core.views.Soubor.check_antivirus",
                return_value=AntivirusCheckResult.PASSES,
            ),
            mock.patch.object(NewFileUploadView, "handle_upload", side_effect=error),
        ):
            response = NewFileUploadView().post(request, typ_vazby="pas", ident_cely="C-1")
        return response, transaction

    def test_too_large_photo_returns_413_and_rolls_back(self):
        """Příliš velký rozměr vrátí HTTP 413 s popisem a zruší aktivní transakci."""
        response, transaction = self._post(PasImageTooLargeError("limit"))
        self.assertEqual(response.status_code, 413)
        self.assertEqual(
            json.loads(response.content)["error"],
            _("core.views.post_upload.pas_image_too_large"),
        )
        transaction.rollback_transaction.assert_called_once()

    def test_unparsable_photo_returns_422_and_rolls_back(self):
        """Nezpracovatelná fotografie vrátí HTTP 422 a zruší aktivní transakci."""
        response, transaction = self._post(GpsDataRemovalError("chyba"))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            json.loads(response.content)["error"],
            _("core.views.post_upload.gps_cleanup_failed"),
        )
        transaction.rollback_transaction.assert_called_once()

    def test_rollback_failure_does_not_replace_the_rejection_response(self):
        """Selhání rollbacku nesmí přebít odpověď 413/422 jinou chybou."""
        request = RequestFactory().post(
            "/soubor/nahrat/odeslat/pas/C-1",
            {"file": SimpleUploadedFile("photo.png", b"data")},
        )
        request.user = mock.Mock(pk=1, is_authenticated=True)
        transaction = mock.Mock(status=FedoraTransactionStatus.ACTIVE)
        transaction.rollback_transaction.side_effect = RuntimeError("timeout")
        with (
            mock.patch("core.views.FedoraTransaction", return_value=transaction),
            mock.patch("core.views.Soubor.check_mime_for_url", return_value=True),
            mock.patch(
                "core.views.Soubor.check_antivirus",
                return_value=AntivirusCheckResult.PASSES,
            ),
            mock.patch.object(
                NewFileUploadView,
                "handle_upload",
                side_effect=GpsDataRemovalError("chyba"),
            ),
        ):
            response = NewFileUploadView().post(request, typ_vazby="pas", ident_cely="C-1")
        self.assertEqual(response.status_code, 422)

    def test_early_rejection_does_not_create_a_fedora_transaction(self):
        """Odmítnutí souboru před ``handle_upload`` (HTTP 400) nezaloží Fedora transakci, takže nemá co zůstat viset."""
        request = RequestFactory().post(
            "/soubor/nahrat/odeslat/pas/C-1",
            {"file": SimpleUploadedFile("photo.png", b"data")},
        )
        request.user = mock.Mock(pk=1, is_authenticated=True)
        with (
            mock.patch("core.views.FedoraTransaction") as factory,
            mock.patch("core.views.Soubor.check_mime_for_url", return_value=False),
        ):
            response = NewFileUploadView().post(request, typ_vazby="pas", ident_cely="C-1")
        self.assertEqual(response.status_code, 400)
        factory.assert_not_called()

    def test_rollback_helper_accepts_transactions_without_status(self):
        """Základní a dry-run transakce nemají ``status``; pomocná funkce je zruší, místo aby vyvolala AttributeError."""
        transaction = mock.Mock(spec=["rollback_transaction"])
        rollback_fedora_transaction_safely(transaction)
        transaction.rollback_transaction.assert_called_once()

    def test_rollback_helper_rolls_back_mock_and_foreign_status_but_skips_finished_transactions(
        self,
    ):
        """Atrapa se ``status`` jiného typu než enum se ruší; jen výslovně dokončená transakce se přeskočí."""
        for status in (mock.MagicMock(), "active", None):
            with self.subTest(status=status):
                transaction = mock.MagicMock()
                transaction.status = status
                rollback_fedora_transaction_safely(transaction)
                transaction.rollback_transaction.assert_called_once()
        for status in (
            FedoraTransactionStatus.COMMITTED,
            FedoraTransactionStatus.ABORTED,
        ):
            with self.subTest(status=status):
                transaction = mock.Mock(status=status)
                rollback_fedora_transaction_safely(transaction)
                transaction.rollback_transaction.assert_not_called()


class RestoreFromStoragePasPhotoTests(SimpleTestCase):
    """Obnova ze storage zpracovává fotografie PAS stejně jako nahrání: GPS a limit rozměru."""

    def _restore(self, related_record, process=None):
        """Spustí obnovu jednoho souboru nad atrapami a vrátí použité atrapy.

        :param related_record: Navázaný objekt záznamu ``Soubor``.
        :param process: Náhrada ``Soubor.process_pas_photo``, nebo ``None`` pro výchozí atrapu.
        :return: Čtveřice ``(process_pas_photo, spojení s Fedorou, transakce, zpracovaný obsah)``; výjimka
            ``PasImageRejectedError``, kterou obnova předala volajícímu, zůstane v ``self.raised``.
        """
        self.raised = None
        with tempfile.TemporaryDirectory() as directory:
            with open(os.path.join(directory, "5.jpg"), "wb") as file:
                file.write(b"original-bytes")
            record = mock.MagicMock(spec=Soubor, pk=5, nazev="5.jpg", repository_uuid=None)
            record.vazba.navazany_objekt = related_record
            processed = io.BytesIO(b"processed-bytes")
            with (
                mock.patch("core.repository_connector.FedoraTransaction") as transaction_class,
                mock.patch("core.repository_connector.FedoraRepositoryConnector") as connector_class,
                mock.patch.object(Soubor, "get_mime_types", return_value={"image/jpeg"}),
                mock.patch.object(Soubor, "get_file_extension_by_mime", return_value=["jpg"]),
                mock.patch.object(Soubor, "check_antivirus", return_value=AntivirusCheckResult.PASSES),
                mock.patch.object(
                    Soubor,
                    "process_pas_photo",
                    side_effect=process or (lambda _data: processed),
                ) as pas,
            ):
                try:
                    save_single_file_from_storage_impl(record, directory)
                except PasImageRejectedError as err:
                    self.raised = err
        return (
            pas,
            connector_class.return_value,
            transaction_class.return_value,
            processed,
        )

    def test_pas_photo_is_processed_before_saving(self):
        """Fotografie samostatného nálezu projde ``process_pas_photo`` a do Fedory se uloží zpracovaný obsah."""
        pas, connector, transaction, processed = self._restore(mock.Mock(spec=SamostatnyNalez))
        pas.assert_called_once()
        self.assertIs(connector.save_binary_file.call_args.args[2], processed)
        transaction.mark_transaction_as_closed.assert_called_once()

    def test_rejected_pas_photo_is_not_saved_and_transaction_is_rolled_back(self):
        """Fotografie, kterou nelze zbavit GPS nebo je příliš velká, se neuloží a transakce se zruší."""
        for error in (GpsDataRemovalError("x"), PasImageTooLargeError("x")):
            with self.subTest(error=type(error).__name__):

                def reject(_data, error=error):
                    raise error

                pas, connector, transaction, _processed = self._restore(mock.Mock(spec=SamostatnyNalez), reject)
                self.assertIs(self.raised, error)  # příkaz se o odmítnutí dozví, neoznámí úspěšnou obnovu
                connector.save_binary_file.assert_not_called()
                transaction.mark_transaction_as_closed.assert_not_called()
                transaction.rollback_transaction.assert_called_once()

    def test_other_files_are_not_processed_as_pas_photos(self):
        """Soubor, který není fotografií samostatného nálezu, se zpracování PAS neúčastní."""
        pas, connector, _transaction, _processed = self._restore(mock.Mock())
        pas.assert_not_called()
        connector.save_binary_file.assert_called_once()


class RestoreCommandOutcomeTests(SimpleTestCase):
    """Příkazy obnovy ze storage nehlásí úspěch, pokud se některý soubor neobnovil (například odmítnutá fotografie PAS)."""

    def test_single_file_command_fails_on_rejected_pas_photo(self):
        """``save_single_file_from_storage`` převede odmítnutí fotografie na ``CommandError`` a úspěch nevypíše."""
        out = io.StringIO()
        with mock.patch(
            "core.management.commands.save_single_file_from_storage.save_single_file_from_storage_impl",
            side_effect=GpsDataRemovalError("x"),
        ):
            with self.assertRaises(CommandError):
                call_command("save_single_file_from_storage", "5", "/storage", stdout=out)
        self.assertNotIn(_("core.management.commands.save_single_file_from_storage.finished_success"), out.getvalue())

    def _run_batch(self, failing_pks):
        """Spustí dávkovou obnovu nad atrapami záznamů 1 až 3; obnova vybraných záznamů selže odmítnutím.

        :param failing_pks: Primární klíče, u nichž obnova vyvolá ``PasImageTooLargeError``.
        :return: Trojice ``(výstup příkazu, atrapa obnovy jednoho souboru, CommandError nebo None)``.
        """
        items = [mock.Mock(pk=pk) for pk in (1, 2, 3)]
        queryset = mock.MagicMock()
        queryset.count.return_value = len(items)
        queryset.__iter__.return_value = iter(items)
        manager = mock.Mock()
        manager.filter.return_value.order_by.return_value = queryset

        def restore(item, *_args):
            if item.pk in failing_pks:
                raise PasImageTooLargeError("x")

        out = io.StringIO()
        error = None
        with (
            mock.patch.object(Soubor, "objects", manager),
            mock.patch(
                "core.management.commands.save_files_from_storage.save_single_file_from_storage_impl",
                side_effect=restore,
            ) as impl,
        ):
            try:
                call_command("save_files_from_storage", "/storage", "--pks", "1", "2", "3", stdout=out)
            except CommandError as err:
                error = err
        return out.getvalue(), impl, error

    def test_batch_command_continues_and_fails_with_rejected_pks(self):
        """Dávka zpracuje i soubory za odmítnutým, ale skončí ``CommandError`` se seznamem neobnovených záznamů."""
        output, impl, error = self._run_batch({2})
        self.assertIsNotNone(error)
        self.assertIn("2", str(error))
        self.assertIn("(1/3)", str(error))
        # Záznam 3 za odmítnutým se zpracoval: dávka se po chybě nezastavila.
        self.assertEqual([call.args[0].pk for call in impl.call_args_list], [1, 2, 3])
        self.assertNotIn(_("core.management.commands.save_files_from_storage.finished"), output)

    def test_batch_command_reports_success_when_all_files_are_restored(self):
        """Bez chyby dávka zpracuje všechny soubory a skončí hlášením o úspěchu."""
        output, impl, error = self._run_batch(set())
        self.assertIsNone(error)
        self.assertEqual(impl.call_count, 3)
        self.assertIn(_("core.management.commands.save_files_from_storage.finished"), output)

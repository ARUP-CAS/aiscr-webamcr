"""Testy odmítnutí fotografií PAS na úrovni webového endpointu (HTTP 413 a 422) a zrušení Fedora transakce."""

import json
from unittest import mock

from core.exceptions import GpsDataRemovalError, PasImageTooLargeError
from core.models import AntivirusCheckResult
from core.repository_connector import (
    FedoraTransactionStatus,
    rollback_fedora_transaction_safely,
)
from core.views import NewFileUploadView
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase
from django.utils.translation import gettext as _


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

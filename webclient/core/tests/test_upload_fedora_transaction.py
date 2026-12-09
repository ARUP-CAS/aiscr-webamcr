"""
Testy životního cyklu Fedora transakce v ``BasePostUploadView.post`` (issue #4579).

Ověřují, že validační větve uploadu transakci vůbec nezakládají a že transakci, kterou ``handle_upload()``
nepředá k uzavření nebo při které vyvolá výjimku, ``post()`` odvolá. Testy nepotřebují databázi ani Fedoru.
"""

from unittest import mock

from core.models import AntivirusCheckResult
from core.repository_connector import FedoraTransactionCommitFailedError, FedoraTransactionStatus
from core.views import BasePostUploadView, NewFileUploadView
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import JsonResponse
from django.test import RequestFactory, SimpleTestCase


def _request(with_file=True):
    """Sestaví POST request s nahrávaným souborem (nebo bez něj) a přihlášeným uživatelem."""
    data = {"file": SimpleUploadedFile("a.pdf", b"x")} if with_file else {}
    request = RequestFactory().post("/", data)
    request.user = mock.Mock(pk=1, is_authenticated=True)
    return request


class _FakeUploadView(BasePostUploadView):
    """Potomek, jehož ``handle_upload()`` provede předanou funkci s instancí pohledu."""

    def __init__(self, handler):
        super().__init__()
        self.handler = handler

    def handle_upload(self, request, soubor, soubor_data, *args, **kwargs):
        return self.handler(self)


class ValidaceNezakladaTransakciTest(SimpleTestCase):
    """Odmítnutý upload nezaloží Fedora transakci, takže ji nemá co nechat otevřenou."""

    def test_odmitnuty_mime_typ(self):
        """Nepovolený MIME typ vrátí 400 bez založení transakce."""
        with mock.patch("core.views.FedoraTransaction") as tx_cls, mock.patch(
            "core.views.Soubor.check_mime_for_url", return_value=False
        ):
            resp = NewFileUploadView().post(_request(), typ_vazby="dokument", ident_cely="X-1")
        self.assertEqual(resp.status_code, 400)
        tx_cls.assert_not_called()

    def test_chybejici_soubor(self):
        """Request bez souboru vrátí 500 bez založení transakce."""
        with mock.patch("core.views.FedoraTransaction") as tx_cls:
            resp = NewFileUploadView().post(_request(with_file=False), typ_vazby="dokument", ident_cely="X-1")
        self.assertEqual(resp.status_code, 500)
        tx_cls.assert_not_called()

    def test_nalezeny_virus(self):
        """Nalezený virus vrátí 400 bez založení transakce."""
        with mock.patch("core.views.FedoraTransaction") as tx_cls, mock.patch(
            "core.views.Soubor.check_mime_for_url", return_value=True
        ), mock.patch("core.views.Soubor.check_antivirus", return_value=AntivirusCheckResult.VIRUS_FOUND):
            resp = NewFileUploadView().post(_request(), typ_vazby="dokument", ident_cely="X-1")
        self.assertEqual(resp.status_code, 400)
        tx_cls.assert_not_called()


class HandleUploadTransakceTest(SimpleTestCase):
    """Transakci nepředanou k uzavření ``post()`` po ``handle_upload()`` odvolá."""

    def _post(self, handler, rollback_error=None):
        """Projde validací a zavolá ``handle_upload()`` s namockovanou transakcí."""
        view = _FakeUploadView(handler)
        with mock.patch("core.views.FedoraTransaction") as tx_cls, mock.patch(
            "core.views.Soubor.check_mime_for_url", return_value=True
        ), mock.patch("core.views.Soubor.check_antivirus", return_value=AntivirusCheckResult.PASSES):
            tx = tx_cls.return_value
            tx.status = FedoraTransactionStatus.ACTIVE
            if rollback_error is not None:
                tx.rollback_transaction.side_effect = rollback_error
            try:
                resp = view.post(_request(), typ_vazby="dokument", ident_cely="X-1")
            except RuntimeError:
                resp = None
        return resp, tx

    def test_chybova_odpoved_odvola_transakci(self):
        """Chybová odpověď bez předání transakce k uzavření vede k jejímu rollbacku."""
        resp, tx = self._post(lambda view: JsonResponse({"error": "x"}, status=403))
        self.assertEqual(resp.status_code, 403)
        tx.rollback_transaction.assert_called_once_with()

    def test_predana_transakce_se_neodvola(self):
        """Transakce předaná k uzavření po commitu DB se neodvolá, i když odpověď není 200."""

        def handler(view):
            soubor_instance = mock.Mock()
            view._close_transaction_after_commit(soubor_instance)
            self.assertTrue(soubor_instance.close_active_transaction_when_finished)
            return JsonResponse({"error": "x"}, status=500)

        resp, tx = self._post(handler)
        self.assertEqual(resp.status_code, 500)
        tx.rollback_transaction.assert_not_called()

    def test_jiz_odvolana_transakce_se_neodvola_znovu(self):
        """Transakce, kterou už odvolal sám ``handle_upload()``, se podruhé neodvolává."""

        def handler(view):
            view.fedora_transaction.status = FedoraTransactionStatus.ABORTED
            return JsonResponse({"error": "x"}, status=400)

        resp, tx = self._post(handler)
        self.assertEqual(resp.status_code, 400)
        tx.rollback_transaction.assert_not_called()

    def test_vyjimka_odvola_transakci_a_propaguje_se(self):
        """Výjimka z ``handle_upload()`` vede k rollbacku a dál se propaguje."""

        def handler(view):
            raise RuntimeError("boom")

        resp, tx = self._post(handler)
        self.assertIsNone(resp)
        tx.rollback_transaction.assert_called_once_with()

    def test_selhani_rollbacku_neprekryje_odpoved(self):
        """Chyba při rollbacku se jen zaloguje a uživatel dostane původní odpověď."""
        resp, tx = self._post(
            lambda view: JsonResponse({"error": "x"}, status=400),
            rollback_error=FedoraTransactionCommitFailedError("ROLLBACK: timeout"),
        )
        self.assertEqual(resp.status_code, 400)
        tx.rollback_transaction.assert_called_once_with()

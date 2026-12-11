"""
Testy životního cyklu Fedora transakce v ``BasePostUploadView.post`` (issue #4579).

Ověřují, že validační větve uploadu transakci vůbec nezakládají a že transakci, kterou ``handle_upload()``
nepředá k uzavření nebo při které vyvolá výjimku, ``post()`` odvolá. Testy nepotřebují databázi ani Fedoru.
"""

from types import SimpleNamespace
from unittest import mock

from core.models import AntivirusCheckResult
from core.repository_connector import FedoraTransactionCommitFailedError, FedoraTransactionStatus
from core.signals import soubor_save_update_record_metadata
from core.views import BasePostUploadView, NewFileUploadView, UpdateExistingFileUploadView
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import JsonResponse
from django.test import RequestFactory, SimpleTestCase
from xml_generator.models import ModelWithMetadata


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

    def test_sifrovany_soubor(self):
        """Zašifrovaný archiv vrátí 400 bez založení transakce."""
        with mock.patch("core.views.FedoraTransaction") as tx_cls, mock.patch(
            "core.views.Soubor.check_mime_for_url", return_value="encrypted"
        ):
            resp = NewFileUploadView().post(_request(), typ_vazby="dokument", ident_cely="X-1")
        self.assertEqual(resp.status_code, 400)
        tx_cls.assert_not_called()

    def test_antivirus_odmitne(self):
        """Nalezený virus i selhání antivirové kontroly vrátí 400 bez založení transakce."""
        for result in (AntivirusCheckResult.VIRUS_FOUND, AntivirusCheckResult.CHECK_FAILED):
            with self.subTest(result=result), mock.patch("core.views.FedoraTransaction") as tx_cls, mock.patch(
                "core.views.Soubor.check_mime_for_url", return_value=True
            ), mock.patch("core.views.Soubor.check_antivirus", return_value=result):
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
            soubor_instance = mock.Mock(close_active_transaction_when_finished=False)
            view._close_transaction_after_commit(soubor_instance)
            self.assertIs(soubor_instance.close_active_transaction_when_finished, True)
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


class PotomciOdvolajiTransakciTest(SimpleTestCase):
    """Chybové větve ``handle_upload()`` potomků nechají transakci aktivní a ``post()`` ji odvolá."""

    def _post(self, view, extensions, soubor_instance=None, **kwargs):
        """Projde validací a zavolá ``post()`` s namockovanou transakcí, Fedorou a MIME příponami."""
        patches = [
            mock.patch("core.views.Soubor.check_mime_for_url", return_value=True),
            mock.patch("core.views.Soubor.check_antivirus", return_value=AntivirusCheckResult.PASSES),
            mock.patch("core.views.Soubor.get_mime_types", return_value="application/pdf"),
            mock.patch("core.views.Soubor.get_file_extension_by_mime", return_value=extensions),
            mock.patch("core.views.FedoraRepositoryConnector"),
            mock.patch("core.views.check_soubor_vazba"),
            mock.patch("core.views.get_object_or_404", return_value=soubor_instance),
        ]
        with mock.patch("core.views.FedoraTransaction") as tx_cls:
            tx = tx_cls.return_value
            tx.status = FedoraTransactionStatus.ACTIVE
            for patch in patches:
                patch.start()
            try:
                resp = view.post(_request(), **kwargs)
            finally:
                for patch in patches:
                    patch.stop()
        return resp, tx

    def test_novy_soubor_bez_mime_pripony(self):
        """Nový soubor bez přípony pro zjištěný MIME typ vrátí 400 a transakce se odvolá."""
        view = NewFileUploadView()
        with mock.patch.object(view, "_resolve_object_and_name", return_value=(mock.Mock(), "X-1-F001.pdf")):
            resp, tx = self._post(view, [], typ_vazby="dokument", ident_cely="X-1")
        self.assertEqual(resp.status_code, 400)
        tx.rollback_transaction.assert_called_once_with()

    def test_nahrazeni_bez_opravneni(self):
        """Nahrazení souboru bez oprávnění vrátí 403 a transakce se odvolá."""
        view = UpdateExistingFileUploadView()
        denied = JsonResponse({"error": "x"}, status=403)
        with mock.patch.object(view, "_check_update_permissions", return_value=denied):
            resp, tx = self._post(view, ["pdf"], typ_vazby="dokument", ident_cely="X-1", file_id=1)
        self.assertEqual(resp.status_code, 403)
        tx.rollback_transaction.assert_called_once_with()

    def test_nahrazeni_bez_mime_pripony(self):
        """Nahrazení souborem bez přípony pro zjištěný MIME typ vrátí 400 a transakce se odvolá."""
        view = UpdateExistingFileUploadView()
        soubor_instance = mock.Mock(nazev="X-1-F001.pdf")
        with mock.patch.object(view, "_check_update_permissions", return_value=True):
            resp, tx = self._post(
                view, [], soubor_instance=soubor_instance, typ_vazby="dokument", ident_cely="X-1", file_id=1
            )
        self.assertEqual(resp.status_code, 400)
        tx.rollback_transaction.assert_called_once_with()
        soubor_instance.save.assert_not_called()

    def test_nahrazeni_souboru_bez_binarky_ve_fedore(self):
        """Soubor bez ``repository_uuid`` vrátí 500, nic se neuloží a transakce se odvolá místo commitu."""
        view = UpdateExistingFileUploadView()
        soubor_instance = mock.Mock(nazev="X-1-F001.pdf", repository_uuid=None)
        with mock.patch.object(view, "_check_update_permissions", return_value=True), mock.patch(
            "core.views.get_mime_safe_soubor_name", return_value="X-1-F001.pdf"
        ):
            resp, tx = self._post(
                view, ["pdf"], soubor_instance=soubor_instance, typ_vazby="dokument", ident_cely="X-1", file_id=1
            )
        self.assertEqual(resp.status_code, 500)
        tx.rollback_transaction.assert_called_once_with()
        soubor_instance.save.assert_not_called()
        self.assertFalse(view.fedora_transaction_close_scheduled)


class UspesnyUploadPredaTransakciTest(SimpleTestCase):
    """Úspěšná cesta skutečných handlerů předá transakci k uzavření před posledním uložením ``Soubor``."""

    def _post(self, view, soubor_instance, **kwargs):
        """
        Projde ``post()`` až po úspěšný konec ``handle_upload()`` s namockovanou Fedorou a modelem ``Soubor``.

        Při každém ``save()`` záznamu ``Soubor`` zaznamená dvojici (příznak předání na pohledu, příznak uzavření
        na ukládaném ``Soubor``); příznak na ``Soubor`` je předvyplněn ``False``, aby šel ověřit cíl předání.
        """
        rep_bin_file = mock.Mock(sha_512="abc", size_mb=0.1, url_without_domain="/x", thumb_writes=[])
        predano_pri_ulozeni = []
        soubor_instance.nazev = "X-1-F001.pdf"
        soubor_instance.pk = 1
        soubor_instance.close_active_transaction_when_finished = False
        soubor_instance.save.side_effect = lambda *args, **kw: predano_pri_ulozeni.append(
            (view.fedora_transaction_close_scheduled, soubor_instance.close_active_transaction_when_finished)
        )
        patches = [
            mock.patch("core.views.get_mime_safe_soubor_name", return_value="X-1-F001.pdf"),
            mock.patch("core.views.SessionIdentifier"),
            mock.patch("core.views.check_soubor_vazba"),
            mock.patch("core.views.get_object_or_404", return_value=soubor_instance),
        ]
        with mock.patch("core.views.FedoraTransaction") as tx_cls, mock.patch(
            "core.views.Soubor"
        ) as soubor_cls, mock.patch("core.views.FedoraRepositoryConnector") as conn_cls:
            tx = tx_cls.return_value
            tx.status = FedoraTransactionStatus.ACTIVE
            soubor_cls.check_mime_for_url.return_value = True
            soubor_cls.check_antivirus.return_value = AntivirusCheckResult.PASSES
            soubor_cls.get_mime_types.return_value = "application/pdf"
            soubor_cls.get_file_extension_by_mime.return_value = ["pdf"]
            soubor_cls.return_value = soubor_instance
            soubor_cls.objects.filter.return_value.order_by.return_value.exclude.return_value.exists.return_value = (
                False
            )
            soubor_cls.objects.filter.return_value.exclude.return_value.order_by.return_value.exists.return_value = (
                False
            )
            conn_cls.return_value.save_binary_file.return_value = rep_bin_file
            conn_cls.return_value.update_binary_file.return_value = rep_bin_file
            for patch in patches:
                patch.start()
            try:
                resp = view.post(_request(), **kwargs)
            finally:
                for patch in patches:
                    patch.stop()
        return resp, tx, predano_pri_ulozeni

    def _assert_predano(self, view, resp, tx, soubor_instance, predano_pri_ulozeni):
        """
        Ověří 200, žádný rollback a předání transakce ukládanému ``Soubor`` právě mezi prvním a posledním
        ``save()``: dřívější předání by naplánovalo commit dvakrát, pozdější by ho nenaplánovalo vůbec.
        """
        self.assertEqual(resp.status_code, 200)
        self.assertIs(view.fedora_transaction_close_scheduled, True)
        self.assertIs(soubor_instance.close_active_transaction_when_finished, True)
        self.assertEqual(predano_pri_ulozeni, [(False, False), (True, True)])
        tx.rollback_transaction.assert_not_called()

    def test_novy_soubor(self):
        """``NewFileUploadView`` předá transakci až před posledním uložením a neodvolá ji."""
        view = NewFileUploadView()
        soubor_instance = mock.Mock()
        with mock.patch.object(view, "_resolve_object_and_name", return_value=(mock.Mock(), "X-1-F001.pdf")):
            resp, tx, predano = self._post(view, soubor_instance, typ_vazby="dokument", ident_cely="X-1")
        self._assert_predano(view, resp, tx, soubor_instance, predano)

    def test_nahrazeni_souboru(self):
        """``UpdateExistingFileUploadView`` předá transakci až před posledním uložením a neodvolá ji."""
        view = UpdateExistingFileUploadView()
        soubor_instance = mock.Mock(repository_uuid="uuid")
        with mock.patch.object(view, "_check_update_permissions", return_value=True):
            resp, tx, predano = self._post(view, soubor_instance, typ_vazby="dokument", ident_cely="X-1", file_id=1)
        self._assert_predano(view, resp, tx, soubor_instance, predano)


class PredaniTransakceSignalemTest(SimpleTestCase):
    """Příznak z ``_close_transaction_after_commit()`` vede po uložení souboru k odloženému commitu transakce."""

    def _soubor(self, navazany_objekt):
        """Sestaví náhradu ``Soubor`` předanou k uzavření stejně jako v ``handle_upload()``."""
        view = BasePostUploadView()
        view.fedora_transaction = mock.Mock()
        soubor = SimpleNamespace(
            suppress_signal=False,
            active_transaction=view.fedora_transaction,
            close_active_transaction_when_finished=False,
            vazba=SimpleNamespace(navazany_objekt=navazany_objekt),
        )
        view._close_transaction_after_commit(soubor)
        self.assertTrue(view.fedora_transaction_close_scheduled)
        return soubor

    def test_zaznam_s_metadaty_preda_uzavreni_do_save_metadata(self):
        """U záznamu s metadaty signál po uložení předá ``close_transaction=True`` do ``save_metadata()``."""
        objekt = mock.Mock(spec=ModelWithMetadata)
        soubor = self._soubor(objekt)
        soubor_save_update_record_metadata(sender=None, instance=soubor)
        objekt.save_metadata.assert_called_once_with(soubor.active_transaction, close_transaction=True)

    def test_save_metadata_naplanuje_commit_na_commit_db(self):
        """``save_metadata(close_transaction=True)`` zaregistruje commit Fedora transakce na commit DB."""
        tx = mock.Mock()
        objekt = mock.Mock(
            spec=ModelWithMetadata,
            ident_cely="X-1",
            pk=1,
            skip_container_check=False,
            close_active_transaction_when_finished=False,
        )
        objekt._get_fedora_transaction.return_value = tx
        with mock.patch("core.repository_connector.FedoraRepositoryConnector"), mock.patch(
            "xml_generator.models.transaction.on_commit"
        ) as on_commit:
            ModelWithMetadata.save_metadata(objekt, tx, close_transaction=True)
        on_commit.assert_called_once()
        tx.mark_transaction_as_closed.assert_not_called()
        on_commit.call_args.args[0]()
        tx.mark_transaction_as_closed.assert_called_once_with()

    def test_zaznam_bez_metadat_naplanuje_commit_na_commit_db(self):
        """U záznamu bez metadat signál po uložení zaregistruje commit transakce na commit DB."""
        soubor = self._soubor(object())
        with mock.patch("core.signals.transaction.on_commit") as on_commit:
            soubor_save_update_record_metadata(sender=None, instance=soubor)
        on_commit.assert_called_once_with(soubor.active_transaction.mark_transaction_as_closed)

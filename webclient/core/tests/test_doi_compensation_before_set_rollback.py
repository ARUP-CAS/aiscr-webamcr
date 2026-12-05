"""
Testy pořadí kompenzací DOI/IGSN a ``transaction.set_rollback(True)`` v handlerech ``DoiWriteError`` (issue #4219).

Po ``set_rollback(True)`` v transakci requestu (``ATOMIC_REQUESTS``) Django odmítne každý další dotaz
(``TransactionManagementError``). Kompenzace v DataCite čtou z DB, proto musí proběhnout dřív.
Fedora transakce se při chybě odroluje, takže uživateli hlášku o neúspěchu zobrazí middleware.
DB, Fedora i DataCite jsou mockované, testy nepotřebují běžící databázi ani síť.
"""

import json
from unittest import mock

from core.constants import (
    AZ_STAV_ARCHIVOVANY,
    AZ_STAV_ODESLANY,
    D_STAV_ARCHIVOVANY,
    D_STAV_ODESLANY,
    PROJEKT_STAV_UZAVRENY,
    SN_ARCHIVOVANY,
    SN_POTVRZENY,
)
from core.repository_connector import FedoraError
from django.test import RequestFactory, SimpleTestCase
from pid.exceptions import DoiWriteError


def _request():
    request = RequestFactory().post("/x")
    request.user = mock.Mock(is_authenticated=True, pk=1)
    return request


def _patch_transaction(testcase, module):
    """
    Nahradí ``transaction`` v modulu view mockem a zaznamenává pořadí volání do ``testcase.calls``.

    :param testcase: Test, do kterého se uloží ``calls`` a ``set_rollback``.
    :param module: Název modulu view (např. ``pas.views``).
    """
    patcher = mock.patch(f"{module}.transaction")
    transaction = patcher.start()
    testcase.addCleanup(patcher.stop)
    transaction.atomic.return_value.__exit__.return_value = False
    testcase.calls = mock.Mock()
    testcase.calls.attach_mock(transaction.atomic.return_value.__exit__, "atomic_exit")
    testcase.calls.attach_mock(transaction.set_rollback, "set_rollback")
    testcase.set_rollback = transaction.set_rollback


def _names(testcase):
    return [name for name, _args, _kwargs in testcase.calls.mock_calls]


def _track_ident(testcase, obj, initial):
    """
    Zpřístupní ``obj.ident_cely`` jako vlastnost, jejíž zápisy se zaznamenají do ``testcase.calls``.

    Zápis se v ``testcase.calls`` objeví jako ``ident_set`` s novou hodnotou, takže test může ověřit,
    kdy přesně se identifikátor vrací vůči ostatním voláním (kompenzace, rollback Fedory).

    :param testcase: Test s atributem ``calls`` (viz ``_patch_transaction``).
    :param obj: Mock záznamu; vlastnost se nastaví na jeho (vlastní) třídě.
    :param initial: Počáteční hodnota ``ident_cely``.
    """
    state = {"value": initial}

    def accessor(*args):
        if args:
            state["value"] = args[0]
            testcase.calls.ident_set(args[0])
            return None
        return state["value"]

    type(obj).ident_cely = mock.PropertyMock(side_effect=accessor)


def _fail_after_state_change(obj, error, original_stav):
    """
    Vrátí ``side_effect`` metody ``set_vraceny``: změní ``stav`` v paměti a vyvolá chybu.

    ``refresh_from_db`` obnoví původní ``stav`` jako odrolovaná DB; test tak rozliší, zda se rozhodnutí
    o kompenzaci dělá nad stavem načteným z DB, nebo nad zastaralým stavem v paměti.

    :param obj: Mock záznamu.
    :param error: Výjimka, která se vyvolá po změně stavu.
    :param original_stav: Stav před vrácením (stav uložený v DB po odrolování).
    :return: Funkce použitelná jako ``side_effect``.
    """

    def side_effect(*args, **kwargs):
        obj.stav = original_stav - 1
        raise error

    obj.refresh_from_db.side_effect = lambda: setattr(obj, "stav", original_stav)
    return side_effect


class DokumentArchivovatDoiErrorTests(SimpleTestCase):
    """``dokument.views.archivovat``: odmítnutí DOI nevrací 500 a kompenzace předchází ``set_rollback``."""

    def _run(self, error):
        from dokument.views import archivovat

        _patch_transaction(self, "dokument.views")
        dokument = mock.Mock(stav=D_STAV_ODESLANY)
        _track_ident(self, dokument, "TMP-1")
        dokument.casti.all.return_value = []
        dokument.set_archivovany.side_effect = lambda *a, **k: setattr(dokument, "ident_cely", "PERM-1")
        dokument.doi_publish.side_effect = error
        fedora_transaction = dokument.create_transaction.return_value
        self.calls.attach_mock(dokument.doi_hide, "doi_hide")
        self.calls.attach_mock(fedora_transaction.rollback_transaction, "fedora_rollback")
        with mock.patch("dokument.views.get_object_or_404", return_value=dokument), mock.patch(
            "dokument.views.check_stav_changed", return_value=False
        ), mock.patch("dokument.views.Dokument.set_permanent_identificator", return_value=None), mock.patch(
            "dokument.views.get_detail_json_view", return_value="/detail"
        ):
            response = archivovat(_request(), "TMP-1")
        return response, dokument

    def test_doi_error_compensates_before_set_rollback_and_restores_ident(self):
        """DOI odmítnuto: HTTP 200 s redirectem, kompenzace před ``set_rollback``, ident vrácen na původní."""
        response, dokument = self._run(DoiWriteError(400, "ends_with?", "url"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["redirect"], "/detail")
        # Původní identifikátor se vrací až po kompenzaci (ta míří na DOI pod trvalým identifikátorem)
        # a před rollbackem Fedory (výsledek se do Redis ukládá pod ``ident_cely``).
        self.assertEqual(
            _names(self),
            ["ident_set", "atomic_exit", "doi_hide", "ident_set", "fedora_rollback", "set_rollback"],
        )
        self.assertEqual(
            [c.args[0] for c in self.calls.mock_calls if c[0] == "ident_set"],
            ["PERM-1", "TMP-1"],
        )
        self.set_rollback.assert_called_once_with(True)
        dokument.doi_hide.assert_called_once_with(False)
        self.assertEqual(dokument.ident_cely, "TMP-1")


class ProjektArchivovatDoiErrorTests(SimpleTestCase):
    """``projekt.views.archivovat``: kompenzace DOI/IGSN čtou z DB, proto předchází ``set_rollback``."""

    def test_compensation_runs_before_set_rollback(self):
        """Chyba DOI: obnova DOI dokumentu proběhne po odrolování savepointu a před ``set_rollback``."""
        from projekt.views import archivovat

        _patch_transaction(self, "projekt.views")
        dokument = mock.Mock(doi="10.1/x", stav=D_STAV_ARCHIVOVANY)
        self.calls.attach_mock(dokument.doi_update, "doi_update")
        projekt = mock.Mock(ident_cely="X-P", stav=PROJEKT_STAV_UZAVRENY)
        projekt.casti_dokumentu.all.return_value = [mock.Mock(dokument=dokument)]
        projekt.samostatne_nalezy.all.return_value = []
        projekt.set_archivovany.side_effect = DoiWriteError(400, "x", "url")
        fedora_transaction = projekt.create_transaction.return_value
        self.calls.attach_mock(fedora_transaction.rollback_transaction, "fedora_rollback")
        with mock.patch("projekt.views.get_object_or_404", return_value=projekt), mock.patch(
            "projekt.views.check_stav_changed", return_value=False
        ), mock.patch("projekt.views.reverse", return_value="/detail"):
            response = archivovat(_request(), "X-P")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "fedora_rollback", "doi_update", "set_rollback"])
        dokument.doi_update.assert_called_once_with(False, True)


class DokumentVratitErrorTests(SimpleTestCase):
    """``dokument.views.vratit``: tělo v savepointu, DOI se publikuje znovu jen u archivovaného dokumentu."""

    def _run(self, error, stav=D_STAV_ARCHIVOVANY):
        from dokument.views import vratit

        _patch_transaction(self, "dokument.views")
        dokument = mock.Mock(ident_cely="X-D", stav=stav)
        dokument.set_vraceny.side_effect = _fail_after_state_change(dokument, error, stav)
        self.calls.attach_mock(dokument.refresh_from_db, "refresh_from_db")
        self.calls.attach_mock(dokument.doi_publish, "doi_publish")
        fedora_transaction = dokument.create_transaction.return_value
        form = mock.Mock()
        form.is_valid.return_value = True
        form.cleaned_data = {"reason": "duvod"}
        with mock.patch("dokument.views.get_object_or_404", return_value=dokument), mock.patch(
            "dokument.views.check_stav_changed", return_value=False
        ), mock.patch("dokument.views.VratitForm", return_value=form), mock.patch(
            "dokument.views.get_detail_json_view", return_value="/detail"
        ):
            request = _request()
            request.POST = {"reason": "duvod"}
            response = vratit(request, "X-D")
        return response, dokument, fedora_transaction

    def test_fedora_error_reloads_record_and_republishes_before_set_rollback(self):
        """Chyba Fedory u archivovaného dokumentu: načtení z DB a publikace DOI před ``set_rollback``."""
        response, dokument, fedora_transaction = self._run(FedoraError("url", "error", 500))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "refresh_from_db", "doi_publish", "set_rollback"])
        dokument.doi_publish.assert_called_once_with(False)
        fedora_transaction.rollback_transaction.assert_called_once_with()

    def test_fedora_error_does_not_publish_doi_of_unarchived_document(self):
        """Chyba Fedory u odeslaného dokumentu: DOI se nepublikuje (``doi_publish`` by ji vytvořila)."""
        response, dokument, fedora_transaction = self._run(FedoraError("url", "error", 500), stav=D_STAV_ODESLANY)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "refresh_from_db", "set_rollback"])
        dokument.doi_publish.assert_not_called()
        fedora_transaction.rollback_transaction.assert_called_once_with()

    def test_doi_error_only_rolls_back(self):
        """Odmítnutí DataCite: odrolování DB i Fedory bez kompenzace publikací."""
        response, dokument, fedora_transaction = self._run(DoiWriteError(400, "x", "url"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "set_rollback"])
        dokument.doi_publish.assert_not_called()
        fedora_transaction.rollback_transaction.assert_called_once_with()


class PasVratitFedoraErrorTests(SimpleTestCase):
    """``pas.views.vratit``: tělo běží v savepointu a obnova IGSN načítá záznam z DB před ``set_rollback``."""

    def _run(self, error, stav=SN_ARCHIVOVANY):
        from pas.views import vratit

        _patch_transaction(self, "pas.views")
        sn = mock.Mock(ident_cely="X-N", stav=stav)
        sn.set_vracen.side_effect = _fail_after_state_change(sn, error, stav)
        self.calls.attach_mock(sn.refresh_from_db, "refresh_from_db")
        self.calls.attach_mock(sn.igsn_publish, "igsn_publish")
        fedora_transaction = sn.create_transaction.return_value
        form = mock.Mock()
        form.is_valid.return_value = True
        form.cleaned_data = {"reason": "duvod"}
        with mock.patch("pas.views.get_object_or_404", return_value=sn), mock.patch(
            "pas.views.check_stav_changed", return_value=False
        ), mock.patch("pas.views.VratitForm", return_value=form), mock.patch(
            "pas.views.reverse", return_value="/detail"
        ):
            request = _request()
            request.POST = {"reason": "duvod"}
            response = vratit(request, "X-N")
        return response, sn, fedora_transaction

    def test_fedora_error_reloads_record_and_republishes_before_set_rollback(self):
        """Chyba Fedory: znovunačtení záznamu z DB a publikace IGSN proběhnou před ``set_rollback``."""
        response, sn, fedora_transaction = self._run(FedoraError("url", "error", 500))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "refresh_from_db", "igsn_publish", "set_rollback"])
        sn.igsn_publish.assert_called_once_with(False)
        fedora_transaction.rollback_transaction.assert_called_once_with()

    def test_fedora_error_does_not_publish_igsn_of_unarchived_find(self):
        """Chyba Fedory u potvrzeného nálezu: IGSN se nepublikuje (``igsn_publish`` by ji vytvořila a zveřejnila)."""
        response, sn, fedora_transaction = self._run(FedoraError("url", "error", 500), stav=SN_POTVRZENY)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "refresh_from_db", "set_rollback"])
        sn.igsn_publish.assert_not_called()
        fedora_transaction.rollback_transaction.assert_called_once_with()

    def test_doi_error_only_rolls_back(self):
        """Odmítnutí DataCite: bez kompenzace publikací, ale s odrolováním DB i Fedory."""
        response, sn, fedora_transaction = self._run(DoiWriteError(400, "x", "url"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "set_rollback"])
        sn.igsn_publish.assert_not_called()
        fedora_transaction.rollback_transaction.assert_called_once_with()


class PasArchivovatFedoraErrorTests(SimpleTestCase):
    """``pas.views.archivovat``: ``set_rollback`` až po kompenzaci IGSN."""

    def test_fedora_error_hides_igsn_before_set_rollback(self):
        """Chyba Fedory: skrytí IGSN proběhne před ``set_rollback``."""
        from pas.views import archivovat

        _patch_transaction(self, "pas.views")
        sn = mock.Mock(ident_cely="X-N", stav=SN_POTVRZENY)
        sn.check_pred_odeslanim.return_value = []
        sn.set_archivovany.side_effect = FedoraError("url", "error", 500)
        self.calls.attach_mock(sn.igsn_hide, "igsn_hide")
        with mock.patch("pas.views.get_object_or_404", return_value=sn), mock.patch(
            "pas.views.check_stav_changed", return_value=False
        ), mock.patch("pas.views.reverse", return_value="/detail"):
            response = archivovat(_request(), "X-N")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["igsn_hide", "set_rollback"])
        sn.igsn_hide.assert_called_once_with(False)


class DokumentCastSmazatViewDoiErrorTests(SimpleTestCase):
    """``DokumentCastSmazatView``: obnova IGSN lokality předchází ``set_rollback``."""

    def test_igsn_restored_before_set_rollback(self):
        """Odmítnutí IGSN při smazání části: obnova IGSN (čte z DB) proběhne před ``set_rollback``."""
        from arch_z.models import ArcheologickyZaznam
        from dokument.views import DokumentCastSmazatView

        _patch_transaction(self, "dokument.views")
        lokalita = mock.Mock(igsn="10.1/igsn")

        def igsn_update(*args, **kwargs):
            if not args:
                raise DoiWriteError(400, "x", "url")

        lokalita.igsn_update.side_effect = igsn_update
        self.calls.attach_mock(lokalita.igsn_update, "igsn_update")
        az = mock.Mock(spec=ArcheologickyZaznam)
        az.stav = AZ_STAV_ARCHIVOVANY
        az.typ_zaznamu = ArcheologickyZaznam.TYP_ZAZNAMU_LOKALITA
        az.lokalita = lokalita
        cast = mock.Mock(archeologicky_zaznam=az, komponenty=None)
        cast.dokument.get_absolute_url.return_value = "/dokument"
        self.calls.attach_mock(cast.active_transaction.rollback_transaction, "fedora_rollback")
        view = DokumentCastSmazatView()
        view.success_message = "ok"
        with mock.patch.object(DokumentCastSmazatView, "get_zaznam", return_value=cast):
            response = view.post(_request())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["igsn_update", "atomic_exit", "fedora_rollback", "igsn_update", "set_rollback"])
        self.assertEqual(lokalita.igsn_update.call_args_list[-1], mock.call(False, True))


def _lokalita_az(spec_cls, stav=AZ_STAV_ARCHIVOVANY):
    """Vytvoří mock archivovaného záznamu typu lokalita s IGSN."""
    az = mock.Mock(spec=spec_cls)
    az.stav = stav
    az.typ_zaznamu = spec_cls.TYP_ZAZNAMU_LOKALITA
    az.lokalita = mock.Mock(igsn="10.1/igsn")
    return az


def _fail_on_first_call(error):
    """Vrátí ``side_effect``, který vyvolá chybu jen u volání bez argumentů (publikace), ne u kompenzace."""

    def side_effect(*args, **kwargs):
        if not args and not kwargs:
            raise error

    return side_effect


class ArchZArchivovatDoiErrorTests(SimpleTestCase):
    """``arch_z.views.archivovat``: ``set_rollback`` až po kompenzaci IGSN."""

    def _run(self, document_error=None, hide_error=None, **az_side_effects):
        from arch_z.models import ArcheologickyZaznam
        from arch_z.views import archivovat

        _patch_transaction(self, "arch_z.views")
        az = mock.Mock(spec=ArcheologickyZaznam)
        az.stav = AZ_STAV_ODESLANY
        az.typ_zaznamu = ArcheologickyZaznam.TYP_ZAZNAMU_LOKALITA
        az.lokalita = mock.Mock(igsn="10.1/igsn")
        _track_ident(self, az, "TMP-L")
        az.get_absolute_url.return_value = "/az"
        archive_error = az_side_effects.pop("set_archivovany", None)

        def set_archivovany(*args, **kwargs):
            az.ident_cely = "PERM-L"
            if archive_error is not None:
                raise archive_error

        az.set_archivovany.side_effect = set_archivovany
        for name, error in az_side_effects.items():
            getattr(az, name).side_effect = error
        document = mock.Mock(doi="10.1/doi", stav=D_STAV_ARCHIVOVANY)
        document.doi_update.side_effect = document_error
        az.casti_dokumentu.all.return_value = [mock.Mock(dokument=document)]
        az.igsn_lokalita_hide.side_effect = hide_error
        self.calls.attach_mock(az.igsn_lokalita_hide, "igsn_lokalita_hide")
        self.calls.attach_mock(az.create_transaction.return_value.rollback_transaction, "fedora_rollback")
        with mock.patch("arch_z.views.get_object_or_404", return_value=az), mock.patch(
            "arch_z.views.check_stav_changed", return_value=False
        ), mock.patch("arch_z.views.get_message", return_value="msg"), mock.patch("arch_z.views.Mailer"):
            response = archivovat(_request(), "TMP-L")
        return response, az

    def test_fedora_error_hides_igsn_and_restores_ident_before_rollbacks(self):
        """Chyba Fedory: skrytí IGSN, návrat identifikátoru a rollback Fedory předchází ``set_rollback``."""
        response, az = self._run(set_archivovany=FedoraError("url", "error", 500))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            _names(self),
            ["ident_set", "igsn_lokalita_hide", "ident_set", "fedora_rollback", "set_rollback"],
        )
        az.igsn_lokalita_hide.assert_called_once_with(False)
        self.assertEqual(az.ident_cely, "TMP-L")

    def test_document_doi_error_hides_published_igsn(self):
        """Odmítnutí DOI připojeného dokumentu po publikaci IGSN: IGSN se skryje, ident se vrátí."""
        response, az = self._run(document_error=DoiWriteError(400, "x", "url"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            _names(self),
            ["ident_set", "igsn_lokalita_hide", "ident_set", "fedora_rollback", "set_rollback"],
        )
        az.igsn_lokalita_hide.assert_called_once_with(False)
        self.assertEqual(az.ident_cely, "TMP-L")

    def test_failed_igsn_hide_is_logged_and_does_not_raise(self):
        """Výpadek DataCite při skrytí IGSN: rollbacky proběhnou, chyba se zaloguje a view vrátí redirect, ne 500."""
        from pid.exceptions import DoiConnectionError

        with self.assertLogs("arch_z.views", level="WARNING") as logs:
            response, az = self._run(
                document_error=DoiWriteError(400, "x", "url"),
                hide_error=DoiConnectionError(None, "down", "url"),
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["redirect"], "/az")
        self.assertTrue(any("igsn_hide_failed" in r.getMessage() for r in logs.records))
        self.assertEqual(
            _names(self),
            ["ident_set", "igsn_lokalita_hide", "ident_set", "fedora_rollback", "set_rollback"],
        )
        self.assertEqual(az.ident_cely, "TMP-L")


class ArchZVratitErrorTests(SimpleTestCase):
    """``arch_z.views.vratit``: tělo v savepointu, záznam se před publikací IGSN načte z DB."""

    def _run(self, error):
        from arch_z.models import ArcheologickyZaznam
        from arch_z.views import vratit

        _patch_transaction(self, "arch_z.views")
        az = _lokalita_az(ArcheologickyZaznam)
        az.get_absolute_url.return_value = "/az"
        az.set_vraceny.side_effect = _fail_after_state_change(az, error, AZ_STAV_ARCHIVOVANY)
        # Model ``igsn_lokalita_publish`` publikuje jen archivovaný záznam; mock si zapamatuje stav, který viděl.
        self.stav_seen_by_publish = []
        az.igsn_lokalita_publish.side_effect = lambda **kwargs: self.stav_seen_by_publish.append(az.stav)
        self.calls.attach_mock(az.refresh_from_db, "refresh_from_db")
        self.calls.attach_mock(az.igsn_lokalita_publish, "igsn_lokalita_publish")
        self.calls.attach_mock(az.create_transaction.return_value.rollback_transaction, "fedora_rollback")
        form = mock.Mock()
        form.is_valid.return_value = True
        form.cleaned_data = {"reason": "duvod"}
        with mock.patch("arch_z.views.get_object_or_404", return_value=az), mock.patch(
            "arch_z.views.check_stav_changed", return_value=False
        ), mock.patch("arch_z.views.VratitFormAZ", return_value=form), mock.patch(
            "arch_z.views.formset_factory"
        ), mock.patch(
            "arch_z.views.get_message", return_value="msg"
        ):
            request = _request()
            request.POST = {"reason": "duvod"}
            response = vratit(request, "X-L")
        return response, az

    def test_fedora_error_reloads_record_and_republishes_before_set_rollback(self):
        """Chyba Fedory: znovunačtení z DB a publikace IGSN proběhnou před ``set_rollback``."""
        response, az = self._run(FedoraError("url", "error", 500))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            _names(self), ["atomic_exit", "fedora_rollback", "refresh_from_db", "igsn_lokalita_publish", "set_rollback"]
        )
        az.igsn_lokalita_publish.assert_called_once_with(check_status=False)
        # Po odrolování savepointu se publikuje nad stavem z DB, ne nad vráceným stavem v paměti.
        self.assertEqual(self.stav_seen_by_publish, [AZ_STAV_ARCHIVOVANY])

    def test_doi_error_only_rolls_back(self):
        """Odmítnutí DataCite: odrolování bez kompenzace publikací."""
        response, az = self._run(DoiWriteError(400, "x", "url"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "fedora_rollback", "set_rollback"])
        az.igsn_lokalita_publish.assert_not_called()


class ArchZSmazatFedoraErrorTests(SimpleTestCase):
    """``arch_z.views.smazat``: obnova IGSN lokality předchází ``set_rollback``."""

    def test_igsn_restored_before_set_rollback(self):
        """Chyba Fedory při smazání: obnova IGSN (čte z DB) proběhne před ``set_rollback``."""
        from arch_z.models import ArcheologickyZaznam
        from arch_z.views import smazat

        _patch_transaction(self, "arch_z.views")
        az = _lokalita_az(ArcheologickyZaznam)
        az.get_absolute_url.return_value = "/az"
        az.igsn_lokalita_delete.side_effect = FedoraError("url", "error", 500)
        self.calls.attach_mock(az.igsn_lokalita_update, "igsn_lokalita_update")
        self.calls.attach_mock(az.create_transaction.return_value.rollback_transaction, "fedora_rollback")
        with mock.patch("arch_z.views.get_object_or_404", return_value=az), mock.patch(
            "arch_z.views.check_stav_changed", return_value=False
        ):
            response = smazat(_request(), "X-L")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["atomic_exit", "fedora_rollback", "igsn_lokalita_update", "set_rollback"])
        az.igsn_lokalita_update.assert_called_once_with(False, True)


class ExterniOdkazOdpojitViewsDoiErrorTests(SimpleTestCase):
    """Odpojení externího odkazu: obnova IGSN lokality předchází ``set_rollback``."""

    def _run(self, view_cls, compensation_error=None):
        from arch_z.models import ArcheologickyZaznam, ExterniOdkaz

        _patch_transaction(self, "ez.views")
        az = _lokalita_az(ArcheologickyZaznam)
        eo = mock.Mock(archeologicky_zaznam=az)
        write_error = DoiWriteError(400, "x", "url")

        def igsn_update(*args, **kwargs):
            if not args and not kwargs:
                raise write_error
            if compensation_error is not None:
                raise compensation_error

        az.lokalita.igsn_update.side_effect = igsn_update
        self.calls.attach_mock(az.lokalita.igsn_update, "igsn_update")
        zaznam = mock.Mock()
        zaznam.get_absolute_url.return_value = "/zaznam"
        self.calls.attach_mock(zaznam.create_transaction.return_value.rollback_transaction, "fedora_rollback")
        view = view_cls()
        view.kwargs = {"eo_id": 1}
        with mock.patch.object(view_cls, "get_zaznam", return_value=zaznam), mock.patch.object(
            ExterniOdkaz.objects, "get", return_value=eo
        ), mock.patch("ez.views.get_message", return_value="msg"):
            if compensation_error is not None:
                with self.assertRaises(type(compensation_error)):
                    view.post(_request())
                return None, az
            response = view.post(_request())
        return response, az

    def _assert_order(self, response, az):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_names(self), ["igsn_update", "atomic_exit", "igsn_update", "fedora_rollback", "set_rollback"])
        self.assertEqual(az.lokalita.igsn_update.call_args_list[-1], mock.call(False, True))

    def test_odpojit_view(self):
        """``ExterniOdkazOdpojitView``: obnova IGSN před ``set_rollback``."""
        from ez.views import ExterniOdkazOdpojitView

        self._assert_order(*self._run(ExterniOdkazOdpojitView))

    def test_odpojit_az_view(self):
        """``ExterniOdkazOdpojitAZView``: obnova IGSN před ``set_rollback``."""
        from ez.views import ExterniOdkazOdpojitAZView

        self._assert_order(*self._run(ExterniOdkazOdpojitAZView))

    def test_failed_compensation_still_rolls_back_fedora_and_db(self):
        """Selhání obnovy IGSN (např. výpadek DataCite) nesmí vynechat rollback Fedory ani DB."""
        from ez.views import ExterniOdkazOdpojitAZView, ExterniOdkazOdpojitView
        from pid.exceptions import DoiConnectionError

        for view_cls in (ExterniOdkazOdpojitView, ExterniOdkazOdpojitAZView):
            with self.subTest(view_cls.__name__):
                self._run(view_cls, compensation_error=DoiConnectionError(None, "down", "url"))
                self.assertEqual(
                    _names(self), ["igsn_update", "atomic_exit", "igsn_update", "fedora_rollback", "set_rollback"]
                )


class DokumentCastOdpojitViewDoiErrorTests(SimpleTestCase):
    """``DokumentCastOdpojitView``: kompenzace IGSN i DOI předchází ``set_rollback``."""

    def test_compensation_before_set_rollback(self):
        """Odmítnutí IGSN při odpojení části: obě kompenzace proběhnou před ``set_rollback``."""
        from arch_z.models import ArcheologickyZaznam
        from dokument.views import DokumentCastOdpojitView

        _patch_transaction(self, "dokument.views")
        az = _lokalita_az(ArcheologickyZaznam)
        az.lokalita.igsn_update.side_effect = _fail_on_first_call(DoiWriteError(400, "x", "url"))
        self.calls.attach_mock(az.lokalita.igsn_update, "igsn_update")
        cast = mock.Mock(archeologicky_zaznam=az)
        cast.dokument.stav = D_STAV_ARCHIVOVANY
        cast.dokument.doi = "10.1/doi"
        cast.get_absolute_url.return_value = "/cast"
        self.calls.attach_mock(cast.dokument.doi_update, "doi_update")
        self.calls.attach_mock(cast.create_transaction.return_value.rollback_transaction, "fedora_rollback")
        view = DokumentCastOdpojitView()
        with mock.patch.object(DokumentCastOdpojitView, "get_zaznam", return_value=cast):
            response = view.post(_request())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            _names(self),
            ["igsn_update", "atomic_exit", "fedora_rollback", "igsn_update", "doi_update", "set_rollback"],
        )
        cast.dokument.doi_update.assert_called_once_with(False, True)

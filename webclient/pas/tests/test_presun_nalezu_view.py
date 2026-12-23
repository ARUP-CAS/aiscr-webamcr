"""
Testy pohledu ``pas.views.presunout`` a formuláře ``PresunNalezForm`` (bez přístupu do databáze, s mocky).
"""

import json
from unittest.mock import MagicMock, patch

from core.exceptions import MaximalIdentNumberError
from core.repository_connector import FedoraError
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase
from pas import views
from pas.forms import PresunNalezForm
from pas.models import PresunNalezuNeniMozny

IDENT = "C-202100001-N00001"


def _chyba(error_class):
    """Vytvoří instanci výjimky bez volání jejího konstruktoru (ten vyžaduje povinné argumenty)."""
    return error_class.__new__(error_class)


class PresunoutViewTest(SimpleTestCase):
    """Testy zpracování požadavku v pohledu ``presunout``."""

    def setUp(self):
        """Připraví požadavek POST, mock nálezu a Fedora transakce a patche závislostí pohledu."""
        self.request = RequestFactory().post("/pas/presunout/" + IDENT, {})
        self.request.user = MagicMock(is_authenticated=True)
        self.nalez = MagicMock(ident_cely=IDENT, igsn="IGSN/1")
        self.fedora_transaction = MagicMock()
        self.nalez.create_transaction.return_value = self.fedora_transaction
        self.form = MagicMock()
        self.form.is_valid.return_value = True
        patches = {
            "get_object_or_404": patch.object(views, "get_object_or_404", return_value=self.nalez),
            "permission": patch.object(views, "check_presun_permission", return_value=True),
            "stav": patch.object(views, "check_stav_changed", return_value=False),
            "form": patch.object(views, "PresunNalezForm", return_value=self.form),
            "transaction": patch.object(views, "transaction"),
            "messages": patch.object(views, "messages"),
        }
        self.mocks = {}
        for name, patcher in patches.items():
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)

    def _post(self):
        """Zavolá pohled s připraveným požadavkem."""
        return views.presunout(self.request, IDENT)

    def test_bez_opravneni_vraci_403(self):
        """Uživatel bez oprávnění dostane ``PermissionDenied`` a nic se nepřesune."""
        self.mocks["permission"].return_value = False
        with self.assertRaises(PermissionDenied):
            self._post()
        self.nalez.presun_do_projektu.assert_not_called()

    def test_uspech_vraci_redirect_na_novy_detail(self):
        """Po úspěšném přesunu se otevře detail nálezu s novým identem."""
        self.nalez.presun_do_projektu.side_effect = lambda *a, **k: setattr(self.nalez, "ident_cely", "M-1-N00001")
        response = self._post()
        self.assertEqual(json.loads(response.content)["redirect"], "/pas/detail/M-1-N00001")
        self.fedora_transaction.rollback_transaction.assert_not_called()

    def test_maximalni_ident_zrusi_fedora_transakci(self):
        """Při ``MaximalIdentNumberError`` se otevřená Fedora transakce zruší a IGSN se neobnovuje."""
        self.nalez.presun_do_projektu.side_effect = _chyba(MaximalIdentNumberError)
        response = self._post()
        self.assertEqual(json.loads(response.content)["redirect"], "/pas/detail/" + IDENT)
        self.fedora_transaction.rollback_transaction.assert_called_once_with()
        self.nalez.igsn_update.assert_not_called()
        self.mocks["messages"].error.assert_called_once()

    def test_chyby_zrusi_transakci_a_nesahaji_na_igsn(self):
        """Chyba Fedory nebo DB zruší Fedora transakci; DataCite se nemění (maže se až po commitu)."""
        for error in (FedoraError, IntegrityError):
            with self.subTest(error=error.__name__):
                self.nalez.reset_mock()
                self.fedora_transaction.reset_mock()
                self.nalez.presun_do_projektu.side_effect = _chyba(error)
                response = self._post()
                self.assertEqual(json.loads(response.content)["redirect"], "/pas/detail/" + IDENT)
                self.nalez.igsn_update.assert_not_called()
                self.nalez.igsn_delete.assert_not_called()
                self.fedora_transaction.rollback_transaction.assert_called_once_with()

    def test_uz_presunuty_nalez_otevre_aktualni_detail(self):
        """Opakované odeslání: nález už je přesunutý, zruší se transakce a otevře se jeho aktuální detail."""
        self.nalez.presun_do_projektu.side_effect = _chyba(PresunNalezuNeniMozny)
        self.nalez.ident_cely = "M-1-N00001"
        response = self._post()
        self.assertEqual(json.loads(response.content)["redirect"], "/pas/detail/M-1-N00001")
        self.fedora_transaction.rollback_transaction.assert_called_once_with()

    def test_necekana_vyjimka_zrusi_transakci_a_propaguje_se(self):
        """Neočekávaná výjimka zruší Fedora transakci a pohled ji znovu vyvolá."""
        self.nalez.presun_do_projektu.side_effect = ValueError("neocekavana")
        with self.assertRaises(ValueError):
            self._post()
        self.fedora_transaction.rollback_transaction.assert_called_once_with()


class PresunoutProjektRadekTest(SimpleTestCase):
    """Testy pohledu ``presunout_projekt_radek`` (detail cílového projektu v modalu přesunu)."""

    def setUp(self):
        """Připraví GET požadavek, mock nálezu a patche závislostí pohledu."""
        self.request = RequestFactory().get("/pas/presunout/" + IDENT + "/projekt", {"id": "7"})
        self.request.user = MagicMock(is_authenticated=True)
        self.nalez = MagicMock(ident_cely=IDENT)
        self.nabidka = MagicMock()
        form = MagicMock()
        form.fields = {"projekt": MagicMock(queryset=self.nabidka)}
        self.projekt = MagicMock()
        self.get_object = MagicMock(side_effect=[self.nalez, self.projekt])
        patches = {
            "get_object_or_404": patch.object(views, "get_object_or_404", self.get_object),
            "permission": patch.object(views, "check_presun_permission", return_value=True),
            "form": patch.object(views, "PresunNalezForm", return_value=form),
            "render": patch.object(views, "render_to_string", return_value="<tr id='d7'></tr>"),
        }
        self.mocks = {}
        for name, patcher in patches.items():
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)

    def test_vraci_radek_projektu_z_nabidky(self):
        """Projekt se hledá jen v nabídce formuláře a vrátí se vykreslený řádek tabulky."""
        response = views.presunout_projekt_radek(self.request, IDENT)
        self.assertEqual(response.content, b"<tr id='d7'></tr>")
        self.assertEqual(self.get_object.call_args_list[1].args[0], self.nabidka)
        self.assertEqual(self.get_object.call_args_list[1].kwargs, {"pk": 7})

    def test_bez_opravneni_vraci_403(self):
        """Uživatel, který nález nesmí přesunout, nezíská detail žádného projektu."""
        self.mocks["permission"].return_value = False
        with self.assertRaises(PermissionDenied):
            views.presunout_projekt_radek(self.request, IDENT)
        self.mocks["render"].assert_not_called()

    def test_neplatne_id_vraci_404(self):
        """Chybějící nebo nečíselné ``id`` je 404 a do databáze se nesahá."""
        for value in ("", "abc", "-1", "\u00b2", "\u0663", "1" * 5000):
            with self.subTest(value=value):
                request = RequestFactory().get("/x", {"id": value})
                request.user = self.request.user
                self.get_object.side_effect = [self.nalez, self.projekt]
                with self.assertRaises(Http404):
                    views.presunout_projekt_radek(request, IDENT)

    def test_projekt_mimo_nabidku_vraci_404(self):
        """Projekt mimo nabídku formuláře (``get_object_or_404`` selže) se nezobrazí."""
        self.get_object.side_effect = [self.nalez, Http404()]
        with self.assertRaises(Http404):
            views.presunout_projekt_radek(self.request, IDENT)


class PresunNalezFormTest(SimpleTestCase):
    """Testy formuláře pro výběr cílového projektu."""

    def test_aktualni_projekt_je_vynechan_z_nabidky(self):
        """Nabídka vychází ze standardních pravidel výběru projektů a vynechává aktuální projekt nálezu."""
        user = MagicMock()
        nalez = MagicMock(projekt_id=42)
        queryset = MagicMock()
        with patch("pas.forms.Projekt.get_pruzkum_projekty_pro_uzivatele", return_value=queryset) as getter, patch(
            "pas.forms.ProjectModelChoiceField"
        ) as field:
            form = PresunNalezForm(user=user, nalez=nalez)
        getter.assert_called_once_with(user)
        queryset.exclude.assert_called_once_with(pk=42)
        self.assertIs(field.call_args.kwargs["queryset"], queryset.exclude.return_value)
        self.assertEqual(form.prefix, "presun")

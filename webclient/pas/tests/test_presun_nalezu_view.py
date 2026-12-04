"""
Testy pohledu ``pas.views.presunout`` a formuláře ``PresunNalezForm`` (bez přístupu do databáze, s mocky).
"""

import json
from unittest.mock import MagicMock, patch

from core.exceptions import MaximalIdentNumberError
from core.repository_connector import FedoraError, IdentChangeFedoraError
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.test import RequestFactory, SimpleTestCase
from pas import views
from pas.forms import PresunNalezForm
from pas.models import PresunNalezuNeniMozny
from pid.exceptions import DoiNoTransactionError, DoiWriteError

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
        """Fedora, DOI, DB i chyba změny identu zruší Fedora transakci; DataCite se nemění (maže se až po commitu)."""
        for error in (FedoraError, DoiWriteError, DoiNoTransactionError, IdentChangeFedoraError, IntegrityError):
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

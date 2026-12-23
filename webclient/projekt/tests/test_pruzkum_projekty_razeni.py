"""
Testy řazení nabídky průzkumných projektů ``Projekt.get_pruzkum_projekty_pro_uzivatele`` (bez přístupu do databáze).
"""

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase
from projekt.models import ROLE_BADATEL_ID, Projekt


class PruzkumProjektyRazeniTest(SimpleTestCase):
    """Nabídka projektů pro výběr (zápis a přesun nálezu) musí být seřazená podle identifikátoru projektu."""

    def _user(self, role_pk):
        """Vytvoří mock uživatele s danou hlavní rolí."""
        return MagicMock(hlavni_role=MagicMock(pk=role_pk))

    def test_badatel_dostane_projekty_serazene_podle_identu(self):
        """Pro badatele (dotaz s ``distinct()``) se ``order_by("ident_cely")`` volá na výsledném querysetu."""
        objects = MagicMock()
        with patch.object(Projekt, "objects", objects):
            result = Projekt.get_pruzkum_projekty_pro_uzivatele(self._user(ROLE_BADATEL_ID))
        chain = objects.filter.return_value.select_related.return_value.distinct.return_value
        chain.order_by.assert_called_once_with("ident_cely")
        self.assertIs(result, chain.order_by.return_value)

    def test_ostatni_role_dostanou_projekty_serazene_podle_identu(self):
        """Pro archeology a archiváře se ``order_by("ident_cely")`` volá na výsledném querysetu."""
        objects = MagicMock()
        with patch.object(Projekt, "objects", objects):
            result = Projekt.get_pruzkum_projekty_pro_uzivatele(self._user(ROLE_BADATEL_ID + 1000))
        chain = objects.filter.return_value.select_related.return_value
        chain.order_by.assert_called_once_with("ident_cely")
        self.assertIs(result, chain.order_by.return_value)

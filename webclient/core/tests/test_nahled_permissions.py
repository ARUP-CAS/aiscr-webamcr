"""
Testy oprávnění k náhledům souborů podle trasy a vykreslení nepřístupného náhledu (issue #4527).

Malý a velký náhled sdílejí název akce, ale mají různé řádky matice oprávnění. Testy nepotřebují databázi;
dotaz na ``Permissions`` je nahrazen mockem.
"""

from unittest import mock

from core.models import NAHLED_MALY_ROUTE, NAHLED_VELKY_ROUTE, check_nahled_permissions
from core.utils import render_nahled_html
from django.test import SimpleTestCase


def _user(authenticated=True):
    """Vytvoří náhradního uživatele."""
    return mock.Mock(is_authenticated=authenticated, hlavni_role=mock.Mock())


def _pravidla(*vysledky):
    """Vytvoří náhradní množinu pravidel, jejichž ``check_concrete_permission`` vrací dané výsledky."""
    pravidla = [mock.Mock(check_concrete_permission=mock.Mock(return_value=v)) for v in vysledky]
    qs = mock.MagicMock()
    qs.exists.return_value = bool(pravidla)
    qs.__iter__.return_value = iter(pravidla)
    return qs


class CheckNahledPermissionsTest(SimpleTestCase):
    """Ověřuje vyhodnocení oprávnění k malému a velkému náhledu funkcí ``check_nahled_permissions``."""

    def _check(self, velky, qs, typ_vazby="dokument", user=None):
        with mock.patch("core.models.Permissions.objects.filter", return_value=qs) as flt:
            vysledek = check_nahled_permissions(typ_vazby, velky, user or _user(), "X-1")
        return vysledek, flt

    def test_bez_pravidel_je_povoleno(self):
        """Pravidlo bez omezení se do DB neimportuje, proto prázdná množina znamená povoleno."""
        vysledek, _flt = self._check(False, _pravidla())
        self.assertTrue(vysledek)

    def test_pravidlo_povoluje(self):
        """Stačí jedno splněné pravidlo."""
        vysledek, _flt = self._check(True, _pravidla(False, True))
        self.assertTrue(vysledek)

    def test_pravidla_zakazuji(self):
        """Když žádné pravidlo nevyhovuje, náhled není přístupný."""
        vysledek, _flt = self._check(True, _pravidla(False, False))
        self.assertFalse(vysledek)

    def test_filtruje_se_podle_trasy(self):
        """Malý a velký náhled se vyhodnocují podle svých tras, ne podle samotné akce."""
        _vysledek, flt = self._check(False, _pravidla())
        self.assertEqual(flt.call_args.kwargs["address_in_app"], NAHLED_MALY_ROUTE)
        _vysledek, flt = self._check(True, _pravidla())
        self.assertEqual(flt.call_args.kwargs["address_in_app"], NAHLED_VELKY_ROUTE)

    def test_neznamy_typ_vazby(self):
        """Neznámý typ vazby nemá přístup."""
        vysledek, _flt = self._check(True, _pravidla(), typ_vazby="neexistuje")
        self.assertFalse(vysledek)

    def test_neprihlaseny_uzivatel(self):
        """Nepřihlášený uživatel nemá přístup."""
        vysledek, _flt = self._check(False, _pravidla(), user=_user(authenticated=False))
        self.assertFalse(vysledek)


class RenderNahledHtmlTest(SimpleTestCase):
    """Ověřuje ``render_nahled_html`` pro přístupný a nepřístupný velký náhled."""

    def test_pristupny(self):
        """Přístupný velký náhled se otevírá v modalu."""
        html = render_nahled_html("/maly", "/velky", True)
        self.assertIn('data-bs-toggle="modal"', html)
        self.assertIn('data-fullsrc="/velky"', html)
        self.assertNotIn("app-nahled-block", html)

    def test_nepristupny(self):
        """Nepřístupný velký náhled nemá modal ani URL velkého náhledu a zobrazí ikonu zákazu."""
        html = render_nahled_html("/maly", "/velky", False)
        self.assertIn('src="/maly"', html)
        self.assertNotIn("/velky", html)
        self.assertNotIn("data-bs-toggle", html)
        self.assertIn("app-nahled-block", html)

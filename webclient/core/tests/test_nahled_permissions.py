"""
Testy oprávnění k náhledům souborů podle trasy a vykreslení nepřístupného náhledu (issue #4527).

Malý a velký náhled sdílejí název akce, ale mají různé řádky matice oprávnění. Testy nepotřebují databázi;
dotaz na ``Permissions`` je nahrazen mockem.
"""

from types import SimpleNamespace
from unittest import mock

from core.models import NAHLED_MALY_ROUTE, NAHLED_VELKY_ROUTE, check_nahled_permissions
from core.utils import render_nahled_html, velky_nahled_pristupny
from django.test import SimpleTestCase


def _user(authenticated=True):
    """Vytvoří náhradního uživatele."""
    return mock.Mock(is_authenticated=authenticated, hlavni_role=mock.Mock())


def _pravidla(*vysledky):
    """Vytvoří náhradní pravidla s podmínkou (bez zkratky), jejichž ``check_concrete_permission`` vrací dané výsledky."""
    return [mock.Mock(base=True, status="D1", check_concrete_permission=mock.Mock(return_value=v)) for v in vysledky]


def _pravidlo_bez_omezeni():
    """Vytvoří pravidlo bez stavové, vlastnické a přístupnostní podmínky."""
    return mock.Mock(base=True, status=None, ownership=None, accessibility=None, check_concrete_permission=mock.Mock())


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

    def test_pravidlo_bez_omezeni_povoluje_bez_vyhodnoceni(self):
        """Pravidlo bez podmínek povolí hned, takže se nevyhodnocuje (a nenačítá záznam)."""
        pravidlo = _pravidlo_bez_omezeni()
        vysledek, _flt = self._check(True, [pravidlo])
        self.assertTrue(vysledek)
        pravidlo.check_concrete_permission.assert_not_called()

    def test_predana_pravidla_nenacitaji_db(self):
        """Předaná pravidla se použijí a matice se znovu nečte."""
        with mock.patch("core.models.Permissions.objects.filter") as flt:
            vysledek = check_nahled_permissions("dokument", True, _user(), "X-1", pravidla=_pravidla(True))
        self.assertTrue(vysledek)
        flt.assert_not_called()

    def test_predany_objekt_se_pouzije(self):
        """Už načtený objekt záznamu se předá pravidlu, aby se záznam nehledal znovu."""
        pravidla = _pravidla(True)
        objekt = mock.Mock()
        check_nahled_permissions("dokument", True, _user(), "X-1", permission_object=objekt, pravidla=pravidla)
        self.assertIs(pravidla[0].check_concrete_permission.call_args.kwargs["permission_object"], objekt)


class VelkyNahledPristupnyTest(SimpleTestCase):
    """Ověřuje, že ``velky_nahled_pristupny`` načítá pravidla jednou na tabulku, ne pro každý řádek."""

    def test_pravidla_se_nactou_jednou(self):
        """Pro více řádků téže tabulky proběhne jediný dotaz na matici oprávnění."""
        tabulka = SimpleNamespace(request=SimpleNamespace(user=_user()))
        zaznamy = [mock.Mock(ident_cely=f"X-{i}") for i in range(3)]
        with mock.patch("core.models.Permissions.objects.filter", return_value=_pravidla(True)) as flt:
            vysledky = [velky_nahled_pristupny(tabulka, "dokument", z) for z in zaznamy]
        self.assertEqual(vysledky, [True, True, True])
        self.assertEqual(flt.call_count, 1)

    def test_bez_pozadavku_je_zakazano(self):
        """Bez požadavku (např. export) není velký náhled přístupný."""
        tabulka = SimpleNamespace(request=None)
        self.assertFalse(velky_nahled_pristupny(tabulka, "dokument", mock.Mock(ident_cely="X-1")))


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

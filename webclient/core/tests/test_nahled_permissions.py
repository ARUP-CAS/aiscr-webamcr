"""
Testy oprávnění k náhledům souborů podle trasy a vykreslení nepřístupného náhledu (issue #4527).

Malý a velký náhled sdílejí název akce, ale mají různé řádky matice oprávnění. Testy nepotřebují databázi;
dotaz na ``Permissions`` je nahrazen mockem.
"""

import csv
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core.models import NAHLED_ACTIONS, NAHLED_MALY_ROUTE, NAHLED_VELKY_ROUTE, Permissions, check_nahled_permissions
from core.utils import ZaznamSNactenymTvurcem, oznac_velky_nahled, render_nahled_html, velky_nahled_pristupny
from django.test import SimpleTestCase
from django.urls import get_resolver


def _user(authenticated=True):
    """Vytvoří náhradního uživatele."""
    return mock.Mock(is_authenticated=authenticated, hlavni_role=mock.Mock())


def _pravidla(*vysledky):
    """Vytvoří náhradní pravidla s podmínkou (bez zkratky), jejichž ``check_concrete_permission`` vrací dané výsledky."""
    return [
        mock.Mock(base=True, status="D1", je_bez_podminek=False, check_concrete_permission=mock.Mock(return_value=v))
        for v in vysledky
    ]


def _pravidlo_bez_omezeni():
    """Vytvoří pravidlo bez stavové, vlastnické a přístupnostní podmínky."""
    return mock.Mock(
        base=True,
        status=None,
        ownership=None,
        accessibility=None,
        je_bez_podminek=True,
        check_concrete_permission=mock.Mock(),
    )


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


def _tabulka(user, zaznamy):
    """Vytvoří náhradní tabulku se stránkou řádků."""
    return SimpleNamespace(
        request=SimpleNamespace(user=user),
        page=SimpleNamespace(object_list=[SimpleNamespace(record=z) for z in zaznamy]),
    )


def _zaznam(i):
    """Vytvoří náhradní záznam řádku seznamu."""
    objekt = mock.Mock(ident_cely=f"X-{i}", historie_id=100 + i, pristupnost_id=863)
    objekt.get_permission_object.return_value = objekt
    return objekt


class VelkyNahledPristupnyTest(SimpleTestCase):
    """Ověřuje, že ``velky_nahled_pristupny`` načítá podklady hromadně, ne pro každý řádek zvlášť."""

    def test_podklady_se_nactou_jednou(self):
        """Pro více řádků jedné tabulky proběhne jeden dotaz na matici, tvůrce i ``PermissionsSkip``."""
        tvurce = mock.Mock()
        historie = [mock.Mock(vazba_id=100 + i, uzivatel=tvurce) for i in range(3)]
        zaznamy = [_zaznam(i) for i in range(3)]
        tabulka = _tabulka(_user(), zaznamy)
        with (
            mock.patch("core.models.Permissions.objects.filter", return_value=_pravidla(True)) as pravidla,
            mock.patch("core.models.PermissionsSkip.objects.filter") as skips,
            mock.patch("historie.models.Historie.objects.filter") as hist,
        ):
            skips.return_value.values_list.return_value = []
            hist.return_value.select_related.return_value.order_by.return_value = historie
            vysledky = [velky_nahled_pristupny(tabulka, "dokument", z) for z in zaznamy]
        self.assertEqual(vysledky, [True, True, True])
        self.assertEqual(pravidla.call_count, 1)
        self.assertEqual(skips.call_count, 1)
        self.assertEqual(hist.call_count, 1)

    def test_pravidlo_bez_omezeni_nenacita_dalsi_podklady(self):
        """Když pravidlo nemá podmínky, nečtou se tvůrci ani ``PermissionsSkip``."""
        zaznamy = [_zaznam(i) for i in range(3)]
        tabulka = _tabulka(_user(), zaznamy)
        with (
            mock.patch("core.models.Permissions.objects.filter", return_value=[_pravidlo_bez_omezeni()]),
            mock.patch("core.models.PermissionsSkip.objects.filter") as skips,
            mock.patch("historie.models.Historie.objects.filter") as hist,
        ):
            vysledky = [velky_nahled_pristupny(tabulka, "dokument", z) for z in zaznamy]
        self.assertEqual(vysledky, [True, True, True])
        skips.assert_not_called()
        hist.assert_not_called()

    def test_bez_pozadavku_je_zakazano(self):
        """Bez požadavku (např. export) není velký náhled přístupný."""
        tabulka = SimpleNamespace(request=None)
        self.assertFalse(velky_nahled_pristupny(tabulka, "dokument", _zaznam(1)))


class OznacVelkyNahledTest(SimpleTestCase):
    """Ověřuje hromadné označení dokumentů atributem ``velky_nahled_pristupny``."""

    def test_oznaci_dokumenty_a_modely_3d_zvlast(self):
        """Dokumenty a modely 3D se vyhodnocují každé podle své trasy; podklady se načtou jednou pro skupinu."""
        dokument, model = _zaznam(1), _zaznam(2)
        dokument.je_model_3d, model.je_model_3d = False, True
        with mock.patch("core.models.Permissions.objects.filter", return_value=[_pravidlo_bez_omezeni()]) as flt:
            vysledek = oznac_velky_nahled(_user(), [dokument, model])
        self.assertEqual(vysledek, [dokument, model])
        self.assertTrue(dokument.velky_nahled_pristupny and model.velky_nahled_pristupny)
        self.assertEqual(flt.call_count, 2)


class ZaznamSNactenymTvurcemTest(SimpleTestCase):
    """Ověřuje obal záznamu, který vrací tvůrce a přístupnost bez dotazů."""

    def test_tvurce_a_organizace(self):
        """Tvůrce i jeho organizace se berou z načtených hodnot."""
        tvurce = mock.Mock()
        obal = ZaznamSNactenymTvurcem(_zaznam(1), tvurce)
        self.assertEqual(obal.get_create_user(), (tvurce,))
        self.assertEqual(obal.get_create_org(), (tvurce.organizace,))

    def test_organizace_samostatneho_nalezu(self):
        """U samostatného nálezu se organizace berou ze záznamu (projekt, předaná organizace), ne od tvůrce."""
        zaznam = _zaznam(1)
        zaznam.get_create_org.return_value = ("organizace projektu",)
        obal = ZaznamSNactenymTvurcem(zaznam, mock.Mock(), organizace_tvurce=False)
        self.assertEqual(obal.get_create_org(), ("organizace projektu",))

    def test_neznamy_tvurce(self):
        """Bez známého tvůrce jsou n-tice prázdné, stejně jako u záznamu bez historie."""
        obal = ZaznamSNactenymTvurcem(_zaznam(1), None)
        self.assertEqual(obal.get_create_user(), ())
        self.assertEqual(obal.get_create_org(), ())

    def test_pristupnost_a_ostatni_atributy(self):
        """Přístupnost je dostupná jako ``pk`` bez dotazu, ostatní atributy se předávají záznamu."""
        obal = ZaznamSNactenymTvurcem(_zaznam(1), None)
        self.assertEqual(obal.pristupnost.pk, 863)
        self.assertEqual(obal.ident_cely, "X-1")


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


def _trasy(patterns, prefix=""):
    """Rekurzivně vrátí všechny trasy URL konfigurace jako řetězce (stejný tvar jako ``resolver.route``)."""
    for pattern in patterns:
        route = prefix + str(pattern.pattern)
        if hasattr(pattern, "url_patterns"):
            yield from _trasy(pattern.url_patterns, route)
        else:
            yield route


class JeBezPodminekTest(SimpleTestCase):
    """Vlastnost ``Permissions.je_bez_podminek`` odpovídá bezpodmínečným řádkům matice."""

    def test_pouze_zakladni_radek_bez_omezeni(self):
        """Bezpodmínečný je jen základní řádek (``base``) bez vyplněných podmínek."""
        self.assertTrue(Permissions(base=True).je_bez_podminek)
        self.assertFalse(Permissions(base=False).je_bez_podminek)

    def test_jakakoli_podminka_pravidlo_omezuje(self):
        """Vyplněný stav, vlastnictví nebo přístupnost dělá z pravidla podmíněné."""
        self.assertFalse(Permissions(base=True, status="D1").je_bez_podminek)
        self.assertFalse(Permissions(base=True, ownership=Permissions.ownershipChoices.my).je_bez_podminek)
        self.assertFalse(Permissions(base=True, accessibility="A").je_bez_podminek)


class NahledKonstantyTest(SimpleTestCase):
    """
    Hlídá, aby konstanty tras a akcí náhledů odpovídaly URL konfiguraci, výčtu akcí a matici oprávnění.

    Při přejmenování trasy či akce by ``nahled_pravidla`` vrátilo prázdný seznam a seznamy s detaily by náhled
    tiše povolily, zatímco endpoint chrání ``PermissionMiddleware`` podle skutečné trasy.
    """

    def test_trasy_existuji_v_url_konfiguraci(self):
        """Obě trasy náhledů jsou v URL konfiguraci."""
        trasy = set(_trasy(get_resolver().url_patterns))
        self.assertIn(NAHLED_MALY_ROUTE, trasy)
        self.assertIn(NAHLED_VELKY_ROUTE, trasy)

    def test_akce_existuji_ve_vyctu(self):
        """Každá akce náhledu je v ``Permissions.actionChoices``."""
        self.assertTrue(set(NAHLED_ACTIONS.values()) <= set(Permissions.actionChoices.values))

    def test_matice_ma_radky_pro_kazdou_trasu_a_akci(self):
        """Matice oprávnění (CSV) obsahuje řádek pro každou kombinaci trasy a akce náhledu."""
        cesta = Path(__file__).resolve().parent.parent / "resources" / "uzivatelska_prava.csv"
        with open(cesta, encoding="utf-8", newline="") as soubor:
            radky = {(r["URL"], r["action"]) for r in csv.DictReader(soubor)}
        for trasa in (NAHLED_MALY_ROUTE, NAHLED_VELKY_ROUTE):
            for akce in NAHLED_ACTIONS.values():
                self.assertIn((trasa, akce), radky)

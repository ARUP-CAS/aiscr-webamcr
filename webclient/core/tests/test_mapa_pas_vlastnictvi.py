"""
Testy výběru samostatných nálezů pro mapu v detailu a formulářích záznamu (endpoint ``mapa-pian-pas``, issue #4694).

Mapa musí archeologovi ukazovat tytéž nearchivované nálezy jako přehled ``pas/vyber`` a detail nálezu: vlastníkem
nálezu je organizace projektu nebo ``predano_organizace`` včetně nadřazených organizací, ne organizace uživatele,
který nález zapsal. Testy běží nad databází. Řádky matice oprávnění pro mapu, přehled a detail se načtou
z ``core/resources/uzivatelska_prava.csv`` metodou ``PermissionService.save_permission`` jako při importu. Záznamy
se zakládají přes ``bulk_create``, aby se nespouštěly signály zapisující do Fedory.
"""

import json
from pathlib import Path

from core.constants import (
    ROLE_ADMIN_ID,
    ROLE_ARCHEOLOG_ID,
    ROLE_ARCHIVAR_ID,
    ROLE_BADATEL_ID,
    SAMOSTATNY_NALEZ_RELATION_TYPE,
    SN_ODESLANY,
    SN_POTVRZENY,
    SN_ZAPSANY,
    ZAPSANI_SN,
)
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.urls import resolve, reverse

#: Matice oprávnění, ze které se berou testované řádky.
CESTA_MATICE = Path(__file__).resolve().parents[1] / "resources" / "uzivatelska_prava.csv"
#: Řádky matice (``app``, ``URL``, ``action``) pro mapu v detailu záznamu, přehled nálezů a detail nálezu.
RADKY_MATICE = (
    ("core", "mapa-pian-pas", "mapa_pas"),
    ("pas", "vyber", None),
    ("pas", "detail/<str:ident_cely>", None),
)
#: Výřez mapy (WGS 84) mimo území republiky, aby se testovací nálezy nepotkaly se skutečnými daty.
VYREZ = {
    "topLeft": {"lng": 9.99, "lat": 45.01},
    "topRight": {"lng": 10.01, "lat": 45.01},
    "bottomRight": {"lng": 10.01, "lat": 44.99},
    "bottomLeft": {"lng": 9.99, "lat": 44.99},
}

#: Nález v projektu podřízené organizace, který zapsal badatel cizí organizace.
PROJEKT_P_ZAPSAL_C = "C-202694602-N00001"
#: Nález v projektu cizí organizace předaný podřízené organizaci, který zapsal badatel cizí organizace.
PREDANO_P_ZAPSAL_C = "C-202694603-N00001"
#: Nález v projektu cizí organizace, který zapsal badatel podřízené organizace.
PROJEKT_C_ZAPSAL_P = "C-202694603-N00002"
#: Nález v projektu nadřazené organizace, který zapsal její archeolog.
PROJEKT_N_ZAPSAL_N = "C-202694601-N00001"
VSECHNY_NALEZY = {PROJEKT_P_ZAPSAL_C, PREDANO_P_ZAPSAL_C, PROJEKT_C_ZAPSAL_P, PROJEKT_N_ZAPSAL_N}


def _skupiny_roli():
    """
    Vrátí skupiny hlavních rolí, případně je založí; na nich stojí řádky matice i role uživatelů.

    :return: Slovník ``{id role: Group}``.
    """
    from django.contrib.auth.models import Group

    return {
        role: Group.objects.get_or_create(pk=role, defaults={"name": f"Role {role} 4694"})[0]
        for role in (ROLE_BADATEL_ID, ROLE_ARCHEOLOG_ID, ROLE_ARCHIVAR_ID, ROLE_ADMIN_ID)
    }


def _nahraj_matici():
    """
    Uloží do databáze řádky matice oprávnění pro mapu v detailu záznamu, přehled a detail nálezu.

    Bezpodmínečné řádky archiváře a administrátora zůstanou uložené, i když je import maže. Filtr i kontrola
    detailu je vyhodnotí stejně, jako kdyby chyběly.
    """
    import pandas as pd
    from core.models import Permissions
    from core.services import PermissionService

    matice = pd.read_csv(CESTA_MATICE)
    sluzba = PermissionService()
    for app, url, akce in RADKY_MATICE:
        vyber = (matice["app"] == app) & (matice["URL"] == url)
        vyber &= matice["action"].isna() if akce is None else matice["action"] == akce
        radky = matice[vyber]
        if len(radky) != 1:
            raise AssertionError(f"Matice musí mít právě jeden řádek {app}/{url}/{akce}, má {len(radky)}.")
        adresa = url if app == "core" else f"{app}/{url}"
        Permissions.objects.filter(address_in_app=adresa, action=akce).delete()
        radek = radky.iloc[0]
        for role in range(4):
            if not sluzba.save_permission(radek.copy(), role):
                raise AssertionError(f"Řádek matice {adresa} se pro roli {role + 1} nepodařilo uložit.")


def _vytvor_data(skupiny):
    """
    Založí organizace, uživatele, projekty a nálezy s historií zapsání.

    Podřízená organizace je součástí nadřazené. Badatel cizí organizace zapisuje nálezy, které vlastní podřízená
    organizace (přes projekt a přes ``predano_organizace``), a badatel podřízené organizace zapisuje nález
    v projektu cizí organizace.

    :param skupiny: Skupiny hlavních rolí z ``_skupiny_roli``.
    :return: Slovník uživatelů podle role a organizace.
    """
    from django.contrib.gis.geos import MultiPolygon, Point, Polygon
    from heslar.hesla import HESLAR_LICENCE, HESLAR_ORGANIZACE_TYP, HESLAR_PRISTUPNOST, HESLAR_PROJEKT_TYP
    from heslar.models import Heslar, HeslarNazev, RuianKatastr, RuianKraj, RuianOkres
    from historie.models import Historie, HistorieVazby
    from pas.models import SamostatnyNalez
    from projekt.models import Projekt
    from uzivatel.models import Organizace, User

    hesla = {}
    for nazev_heslare, klic in (
        (HESLAR_PRISTUPNOST, "pristupnost"),
        (HESLAR_ORGANIZACE_TYP, "typ_organizace"),
        (HESLAR_LICENCE, "licence"),
        (HESLAR_PROJEKT_TYP, "typ_projektu"),
    ):
        HeslarNazev.objects.get_or_create(pk=nazev_heslare, defaults={"nazev": f"Test 4694 {klic}"})
        hesla[klic] = Heslar.objects.bulk_create(
            [Heslar(ident_cely=f"HES-4694-{klic}", heslo=klic, heslo_en=klic, nazev_heslare_id=nazev_heslare)]
        )[0]

    ctverec = Polygon.from_bbox((-420000, -950000, -419000, -949000))
    ctverec.srid = 5514
    kraj = RuianKraj.objects.bulk_create(
        [RuianKraj(nazev="Kraj 4694", nazev_en="Region 4694", kod=994694, rada_id="C")]
    )[0]
    okres = RuianOkres.objects.bulk_create(
        [
            RuianOkres(
                nazev="Okres 4694",
                nazev_en="District 4694",
                kraj=kraj,
                spz="Q94",
                kod=994694,
                hranice=MultiPolygon(ctverec),
            )
        ]
    )[0]
    katastr = RuianKatastr.objects.bulk_create(
        [
            RuianKatastr(
                okres=okres,
                nazev="Katastr 4694",
                kod=994694,
                hranice=MultiPolygon(ctverec),
                definicni_bod=Point(-419500, -949500, srid=5514),
            )
        ]
    )[0]

    def organizace(znak, soucast=None):
        """
        Založí organizaci se sdílenými hesly.

        :param znak: Písmeno odlišující identifikátor a názvy organizace.
        :param soucast: Nadřazená organizace, nebo ``None``.
        :return: Uložená ``Organizace``.
        """
        return Organizace.objects.bulk_create(
            [
                Organizace(
                    ident_cely=f"ORG-4694-{znak}",
                    nazev=f"Organizace 4694 {znak}",
                    nazev_zkraceny=f"O4694{znak}",
                    nazev_zkraceny_en=f"O4694{znak}",
                    typ_organizace=hesla["typ_organizace"],
                    zverejneni_pristupnost=hesla["pristupnost"],
                    licence=hesla["licence"],
                    soucast=soucast,
                )
            ]
        )[0]

    nadrazena = organizace("N")
    podrizena = organizace("P", soucast=nadrazena)
    cizi = organizace("C")

    definice = {
        "archeolog_n": (nadrazena, ROLE_ARCHEOLOG_ID),
        "archeolog_p": (podrizena, ROLE_ARCHEOLOG_ID),
        "archeolog_c": (cizi, ROLE_ARCHEOLOG_ID),
        "badatel_p": (podrizena, ROLE_BADATEL_ID),
        "badatel_c": (cizi, ROLE_BADATEL_ID),
        "archivar": (cizi, ROLE_ARCHIVAR_ID),
        "admin": (cizi, ROLE_ADMIN_ID),
    }
    uzivatele = dict(
        zip(
            definice,
            User.objects.bulk_create(
                User(
                    ident_cely=f"U-4694{poradi:02d}",
                    first_name=klic,
                    last_name="Test 4694",
                    email=f"{klic}.4694@example.invalid",
                    password="!",
                    organizace=org,
                    is_active=True,
                )
                for poradi, (klic, (org, _role)) in enumerate(definice.items())
            ),
        )
    )
    User.groups.through.objects.bulk_create(
        User.groups.through(user_id=uzivatele[klic].pk, group_id=skupiny[role].pk)
        for klic, (_org, role) in definice.items()
    )

    projekty = dict(
        zip(
            ("N", "P", "C"),
            Projekt.objects.bulk_create(
                Projekt(
                    typ_projektu=hesla["typ_projektu"],
                    ident_cely=f"C-20269460{poradi}",
                    hlavni_katastr=katastr,
                    organizace=org,
                )
                for poradi, org in enumerate((nadrazena, podrizena, cizi), start=1)
            ),
        )
    )

    nalezy = (
        (PROJEKT_P_ZAPSAL_C, projekty["P"], None, "badatel_c", SN_ZAPSANY),
        (PREDANO_P_ZAPSAL_C, projekty["C"], podrizena, "badatel_c", SN_POTVRZENY),
        (PROJEKT_C_ZAPSAL_P, projekty["C"], None, "badatel_p", SN_ODESLANY),
        (PROJEKT_N_ZAPSAL_N, projekty["N"], None, "archeolog_n", SN_ODESLANY),
    )
    vazby = HistorieVazby.objects.bulk_create(
        HistorieVazby(typ_vazby=SAMOSTATNY_NALEZ_RELATION_TYPE) for _nalez in nalezy
    )
    Historie.objects.bulk_create(
        Historie(
            vazba=vazba,
            typ_zmeny=ZAPSANI_SN,
            uzivatel=uzivatele[zapsal],
            organizace_snapshot=uzivatele[zapsal].organizace,
        )
        for vazba, (_ident, _projekt, _predano, zapsal, _stav) in zip(vazby, nalezy)
    )
    SamostatnyNalez.objects.bulk_create(
        SamostatnyNalez(
            ident_cely=ident,
            projekt=projekt,
            predano_organizace=predano,
            stav=stav,
            pristupnost=hesla["pristupnost"],
            geom=Point(10.0 + poradi * 0.001, 45.0, srid=4326),
            geom_system="4326",
            historie=vazba,
        )
        for poradi, (vazba, (ident, projekt, predano, _zapsal, stav)) in enumerate(zip(vazby, nalezy))
    )
    return uzivatele


class MapaPasVlastnictviTest(TestCase):
    """Ověřuje, že mapa v detailu záznamu vybírá nálezy podle vlastníka stejně jako přehled a detail nálezu."""

    @classmethod
    def setUpTestData(cls):
        """Založí skupiny rolí, načte řádky matice oprávnění a založí testovací data."""
        skupiny = _skupiny_roli()
        _nahraj_matici()
        cls.uzivatele = _vytvor_data(skupiny)

    def _mapa(self, uzivatel):
        """
        Vrátí identifikátory testovacích nálezů z odpovědi endpointu ``mapa-pian-pas``.

        :param uzivatel: Přihlášený uživatel.
        :return: Množina ``ident_cely`` nálezů, které mapa ukáže.
        """
        from core.views import post_ajax_get_pas_and_pian_limit

        cesta = reverse("core:post_ajax_get_pas_pian_limit")
        telo = {"bounds": VYREZ, "zoom": 18, "pian": False, "pas": True}
        request = RequestFactory().post(cesta, data=json.dumps(telo), content_type="application/json")
        request.user = uzivatel
        request.resolver_match = resolve(cesta)
        odpoved = post_ajax_get_pas_and_pian_limit(request)
        self.assertEqual(odpoved.status_code, 200)
        data = json.loads(odpoved.content)
        self.assertEqual(data["algorithm"], "detail")
        return {bod["ident_cely"] for bod in data["points"]} & VSECHNY_NALEZY

    @staticmethod
    def _prehled(uzivatel):
        """
        Vrátí testovací nálezy, které propustí filtr oprávnění přehledu ``pas/vyber``.

        :param uzivatel: Přihlášený uživatel.
        :return: Množina ``ident_cely`` nálezů v přehledu.
        """
        from pas.models import SamostatnyNalez
        from pas.views import SamostatnyNalezListView

        cesta = reverse("pas:list")
        view = SamostatnyNalezListView()
        view.request = RequestFactory().get(cesta)
        view.request.user = uzivatel
        view.request.resolver_match = resolve(cesta)
        qs = SamostatnyNalez.objects.filter(ident_cely__in=VSECHNY_NALEZY)
        return set(view.check_filter_permission(qs).values_list("ident_cely", flat=True))

    @staticmethod
    def _detail_povolen(uzivatel, ident):
        """
        Vyhodnotí přístup k detailu nálezu stejně jako ``PermissionMiddleware`` při otevření stránky.

        :param uzivatel: Přihlášený uživatel.
        :param ident: ``ident_cely`` nálezu.
        :return: ``True``, pokud middleware detail pustí, ``False`` při ``PermissionDenied`` (HTTP 403).
        """
        from core.middleware import PermissionMiddleware

        cesta = reverse("pas:detail", kwargs={"ident_cely": ident})
        request = RequestFactory().get(cesta)
        request.user = uzivatel
        request.resolver_match = resolve(cesta)
        try:
            PermissionMiddleware(lambda _request: None).process_view(request, None, (), request.resolver_match.kwargs)
        except PermissionDenied:
            return False
        return True

    def test_archeolog_vidi_nalezy_sve_organizace_zapsane_cizim_uzivatelem(self):
        """Nález vlastní organizace (přes projekt i ``predano_organizace``) je v mapě, i když ho zapsal cizí badatel."""
        self.assertEqual(self._mapa(self.uzivatele["archeolog_p"]), {PROJEKT_P_ZAPSAL_C, PREDANO_P_ZAPSAL_C})

    def test_archeolog_nevidi_cizi_nalez_zapsany_svou_organizaci(self):
        """Nález cizí organizace v mapě není, i když ho zapsal uživatel organizace archeologa; detail vrátí 403."""
        archeolog_p = self.uzivatele["archeolog_p"]
        self.assertNotIn(PROJEKT_C_ZAPSAL_P, self._mapa(archeolog_p))
        self.assertFalse(self._detail_povolen(archeolog_p, PROJEKT_C_ZAPSAL_P))
        self.assertNotIn(PROJEKT_P_ZAPSAL_C, self._mapa(self.uzivatele["archeolog_c"]))

    def test_nadrazena_organizace_vidi_nalezy_podrizene(self):
        """Archeolog nadřazené organizace vidí i nálezy podřízené organizace, opačně to neplatí."""
        self.assertEqual(
            self._mapa(self.uzivatele["archeolog_n"]),
            {PROJEKT_P_ZAPSAL_C, PREDANO_P_ZAPSAL_C, PROJEKT_N_ZAPSAL_N},
        )
        self.assertNotIn(PROJEKT_N_ZAPSAL_N, self._mapa(self.uzivatele["archeolog_p"]))

    def test_obsah_mapy_podle_uzivatele(self):
        """Každý uživatel vidí v mapě přesně nálezy, které vlastní jeho organizace, zapsal sám, nebo smí vidět všechny."""
        ocekavane = {
            "archeolog_n": {PROJEKT_P_ZAPSAL_C, PREDANO_P_ZAPSAL_C, PROJEKT_N_ZAPSAL_N},
            "archeolog_p": {PROJEKT_P_ZAPSAL_C, PREDANO_P_ZAPSAL_C},
            "archeolog_c": {PREDANO_P_ZAPSAL_C, PROJEKT_C_ZAPSAL_P},
            "badatel_p": {PROJEKT_C_ZAPSAL_P},
            "badatel_c": {PROJEKT_P_ZAPSAL_C, PREDANO_P_ZAPSAL_C},
            "archivar": VSECHNY_NALEZY,
            "admin": VSECHNY_NALEZY,
        }
        for klic, nalezy in ocekavane.items():
            with self.subTest(uzivatel=klic):
                self.assertEqual(self._mapa(self.uzivatele[klic]), nalezy)

    def test_mapa_odpovida_prehledu_a_detailu(self):
        """Mapa ukáže v obou směrech tytéž nálezy jako přehled a právě ty, jejichž detail uživatel otevře."""
        for klic, uzivatel in self.uzivatele.items():
            with self.subTest(uzivatel=klic):
                mapa = self._mapa(uzivatel)
                self.assertEqual(mapa, self._prehled(uzivatel))
                detail = {ident for ident in VSECHNY_NALEZY if self._detail_povolen(uzivatel, ident)}
                self.assertEqual(mapa, detail)

    def test_ostatni_role_beze_zmeny(self):
        """Pro badatele, archiváře a administrátora dává oprava stejný výsledek jako původní filtr podle zapisujícího."""
        from core.models import Permissions
        from core.views import PermissionFilterMixin
        from pas.models import SamostatnyNalez

        cesta = reverse("core:post_ajax_get_pas_pian_limit")
        for klic in ("badatel_p", "badatel_c", "archivar", "admin"):
            with self.subTest(uzivatel=klic):
                puvodni = PermissionFilterMixin()
                puvodni.request = RequestFactory().post(cesta)
                puvodni.request.user = self.uzivatele[klic]
                puvodni.request.resolver_match = resolve(cesta)
                puvodni.typ_zmeny_lookup = ZAPSANI_SN
                qs = SamostatnyNalez.objects.filter(ident_cely__in=VSECHNY_NALEZY)
                puvodni_nalezy = set(
                    puvodni.check_filter_permission(qs, Permissions.actionChoices.mapa_pas).values_list(
                        "ident_cely", flat=True
                    )
                )
                self.assertEqual(self._mapa(self.uzivatele[klic]), puvodni_nalezy)

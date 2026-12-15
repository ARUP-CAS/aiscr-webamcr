"""
Testy filtrování podle územní příslušnosti (#4569).

Testy nepotřebují databázi. Podmínka předaná do ``filter()`` se vyhodnocuje nad vzorovými
identifikátory a cílový sloupec se ověřuje na sestaveném SQL.
"""

from arch_z.filters import AkceFilter, AkceFilterFormHelper
from arch_z.models import Akce
from core.constants import OBLAST_CECHY, OBLAST_MORAVA
from core.ident_cely import get_uzemni_prislusnost_q
from django.db.models import Q
from django.test import SimpleTestCase
from dokument.filters import DokumentFilter
from dokument.models import Dokument
from lokalita.filters import LokalitaFilter, LokalitaFilterFormHelper
from lokalita.models import Lokalita
from pas.filters import SamostatnyNalezFilter
from pas.models import SamostatnyNalez
from projekt.filters import ProjektFilter
from projekt.models import Projekt

CECHY = (
    "C-DD-202100034",
    "X-C-000001234",
    "C-201912345M-TX-1",
    "C-3D-202600001",
    "C-9000001A",
    "C-N1234567",
    "C-202100034-N00001",
)
MORAVA = (
    "M-DD-202100034",
    "X-M-000001234",
    "M-201912345C-TX-1",
    "X-M-3D-000000034",
    "M-9000002A",
    "X-M-L000123456",
    "M-202100035-N00001",
)
BEZ_REGIONU = ("3D-C-12345678-1", "3D-M-12345678-1", "ADB-PRAH43-000012", "BIB-1234567", "XC-1")
VZORKY = CECHY + MORAVA + BEZ_REGIONU

#: (filterset, metoda, model, cesta k identifikátoru, hodnoty pro Čechy a Moravu, tabulka)
FILTRY = (
    (DokumentFilter, "filter_uzemni_prislusnost", Dokument, "ident_cely", (["C-"], ["M-"]), "dokument"),
    (ProjektFilter, "filter_by_oblast", Projekt, "ident_cely", (["C"], ["M"]), "projekt"),
    (SamostatnyNalezFilter, "filter_by_oblast", SamostatnyNalez, "ident_cely", ("C", "M"), "samostatny_nalez"),
    (AkceFilter, "filter_by_oblast", Akce, "archeologicky_zaznam__ident_cely", (["C"], ["M"]), "archeologicky_zaznam"),
    (
        LokalitaFilter,
        "filter_by_oblast",
        Lokalita,
        "archeologicky_zaznam__ident_cely",
        (["C"], ["M"]),
        "archeologicky_zaznam",
    ),
)


def vyhovuje(podminka: Q, ident: str, lookup: str) -> bool:
    """
    Vyhodnotí podmínku nad jedním identifikátorem.

    :param podminka: Vyhodnocovaná podmínka.
    :param ident: Vzorový identifikátor.
    :param lookup: Očekávaná cesta k identifikátoru.

        :return: ``True``, pokud identifikátor podmínce vyhovuje.

        :raises AssertionError: Pokud podmínka obsahuje jiný tvar, než pravidlo používá.
    """
    if podminka.negated or (podminka.connector != Q.OR and len(podminka.children) != 1):
        raise AssertionError(f"Neočekávaný tvar podmínky: {podminka}")
    vysledky = []
    for potomek in podminka.children:
        if isinstance(potomek, Q):
            vysledky.append(vyhovuje(potomek, ident, lookup))
        else:
            klic, hodnota = potomek
            if klic != f"{lookup}__startswith":
                raise AssertionError(f"Neočekávaný lookup: {klic}")
            vysledky.append(ident.startswith(hodnota))
    return any(vysledky)


class ZaznamenavajiciQueryset:
    """Náhrada querysetu, která si pamatuje předané podmínky."""

    def __init__(self):
        """Inicializuje prázdný seznam podmínek."""
        self.podminky = []

    def filter(self, *args, **kwargs):
        """
        Zaznamená podmínku předanou filtrem místo dotazu do databáze.

        :param args: Objekty ``Q`` předané filtrem.
        :param kwargs: Klíčové podmínky předané filtrem.

            :return: Tentýž objekt.
        """
        self.podminky.append(Q(*args, **kwargs))
        return self


class PravidloTests(SimpleTestCase):
    """Testy sdíleného pravidla."""

    def vybrane(self, oblasti, lookup="ident_cely"):
        """
        Vrátí vzorky vyhovující pravidlu.

        :param oblasti: Vybrané oblasti.
        :param lookup: Cesta k identifikátoru.

            :return: N-tice vyhovujících identifikátorů.
        """
        podminka = get_uzemni_prislusnost_q(oblasti, lookup)
        return tuple(ident for ident in VZORKY if vyhovuje(podminka, ident, lookup))

    def test_jedna_oblast(self):
        """Každá oblast vybere jen identifikátory se svým úvodním segmentem."""
        self.assertEqual(self.vybrane([OBLAST_CECHY]), CECHY)
        self.assertEqual(self.vybrane([OBLAST_MORAVA]), MORAVA)

    def test_obe_oblasti(self):
        """Obě oblasti tvoří sjednocení bez identifikátorů bez regionu."""
        self.assertEqual(self.vybrane([OBLAST_CECHY, OBLAST_MORAVA]), CECHY + MORAVA)

    def test_vlastni_cesta(self):
        """Podmínka používá zadanou cestu k identifikátoru."""
        self.assertEqual(self.vybrane([OBLAST_CECHY], "a__ident_cely"), CECHY)


class FiltryTests(SimpleTestCase):
    """Testy metod filtrů pěti výběrů."""

    def test_vyber_vzorku(self):
        """Metody filtrů vybírají podle úvodního segmentu identifikátoru."""
        for filterset, metoda, _model, lookup, (cechy, morava), _tabulka in FILTRY:
            pripady = [(cechy, CECHY), (morava, MORAVA)]
            if isinstance(cechy, list):
                pripady.append((cechy + morava, CECHY + MORAVA))
            for hodnota, ocekavane in pripady:
                with self.subTest(filterset=filterset.__name__, hodnota=hodnota):
                    queryset = ZaznamenavajiciQueryset()
                    getattr(filterset, metoda)(None, queryset, "oblast", hodnota)
                    self.assertEqual(len(queryset.podminky), 1)
                    vybrane = tuple(i for i in VZORKY if vyhovuje(queryset.podminky[0], i, lookup))
                    self.assertEqual(vybrane, ocekavane)

    def test_bez_vyberu(self):
        """Bez vybrané hodnoty filtr výsledky neomezuje."""
        for filterset, metoda, *_ in FILTRY:
            for hodnota in ([], "", None):
                with self.subTest(filterset=filterset.__name__, hodnota=hodnota):
                    queryset = ZaznamenavajiciQueryset()
                    self.assertIs(getattr(filterset, metoda)(None, queryset, "oblast", hodnota), queryset)
                    self.assertEqual(queryset.podminky, [])

    def test_cilovy_sloupec(self):
        """Sestavené SQL filtruje sloupec identifikátoru správné tabulky."""
        for filterset, metoda, model, _lookup, (cechy, _morava), tabulka in FILTRY:
            with self.subTest(filterset=filterset.__name__):
                queryset = getattr(filterset, metoda)(None, model.objects.all(), "oblast", cechy)
                sql = str(queryset.query)
                self.assertIn(f'"{tabulka}"."ident_cely"::text LIKE C-%', sql)
                self.assertIn(f'"{tabulka}"."ident_cely"::text LIKE X-C-%', sql)

    def test_akce_a_lokality_deklaruji_filtr(self):
        """Akce i lokality mají filtr ``oblast`` ze sdíleného předka."""
        for filterset in (AkceFilter, LokalitaFilter):
            with self.subTest(filterset=filterset.__name__):
                self.assertEqual(filterset.base_filters["oblast"].method, "filter_by_oblast")

    def test_layout_akci_a_lokalit(self):
        """Formuláře akcí a lokalit zobrazují pole ``oblast`` za polem ``kraj``."""
        for helper in (AkceFilterFormHelper, LokalitaFilterFormHelper):
            with self.subTest(helper=helper.__name__):
                pole = [pointer.name for pointer in helper().layout.get_field_names()]
                self.assertEqual(pole[pole.index("kraj") + 1], "oblast")

"""Testy aplikace notifikací projektů."""

from django.contrib.gis.geos import MultiPolygon, Point, Polygon
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from heslar.models import RuianKraj, RuianOkres
from notifikace_projekty.forms import OKRES_CONTENT_TYPE, create_pes_form


def _hranice(x, y):
    """
    Vrátí čtvercovou hranici v S-JTSK se středem v zadaném bodě.

    :param x: Souřadnice X středu (EPSG:5514).
    :param y: Souřadnice Y středu (EPSG:5514).
    :return: ``MultiPolygon`` čtverce o straně 1 km.
    """
    body = ((x - 500, y - 500), (x + 500, y - 500), (x + 500, y + 500), (x - 500, y + 500), (x - 500, y - 500))
    return MultiPolygon(Polygon(body, srid=5514), srid=5514)


class PesOkresVolbyTest(TestCase):
    """Volby okresů ve formuláři hlídacího psa, který používá admin uživatele i stránka hlídacích psů."""

    @classmethod
    def setUpTestData(cls):
        """Založí dva kraje a tři okresy s hranicemi; ``bulk_create`` obchází signály ukládání metadat."""
        kraj_b, kraj_a = RuianKraj.objects.bulk_create(
            [
                RuianKraj(
                    nazev="Kraj okresy B",
                    nazev_en="Region districts B",
                    kod=997101,
                    rada_id="C",
                    hranice=_hranice(-700000, -1000000),
                    definicni_bod=Point(-700000, -1000000, srid=5514),
                ),
                RuianKraj(
                    nazev="Kraj okresy A",
                    nazev_en="Region districts A",
                    kod=997102,
                    rada_id="C",
                    hranice=_hranice(-600000, -1000000),
                    definicni_bod=Point(-600000, -1000000, srid=5514),
                ),
            ]
        )
        okresy = RuianOkres.objects.bulk_create(
            [
                RuianOkres(
                    nazev=f"Okres {znak}",
                    nazev_en=f"District {znak}",
                    kraj=kraj,
                    spz=f"Q7{cislo}",
                    kod=997200 + cislo,
                    hranice=_hranice(x, -1000000),
                    definicni_bod=Point(x, -1000000, srid=5514),
                )
                for znak, kraj, cislo, x in (
                    ("A2", kraj_a, 2, -600000),
                    ("B1", kraj_b, 3, -700000),
                    ("A1", kraj_a, 1, -600000),
                )
            ]
        )
        cls.okresy = {okres.nazev: okres.pk for okres in okresy}

    @staticmethod
    def _formular():
        """
        Vytvoří nový formulář hlídacího psa pro okres a zachytí jeho SQL dotazy.

        :return: Dvojice (formulář, seznam zachycených dotazů).
        """
        with CaptureQueriesContext(connection) as dotazy:
            formular = create_pes_form(model_typ=OKRES_CONTENT_TYPE)()
        return formular, dotazy.captured_queries

    def test_volby_seskupene_podle_kraje(self):
        """Okresy jsou ve skupinách podle kraje, kraje i okresy podle názvu, nový formulář začíná prázdnou volbou."""
        formular, _dotazy = self._formular()
        volby = list(formular.fields["object_id"].choices)

        self.assertEqual(tuple(volby[0]), ("", ""))
        skupiny = {kraj: [tuple(volba) for volba in okresy] for kraj, okresy in volby[1:]}
        self.assertEqual(
            skupiny["Kraj okresy A"],
            [(self.okresy["Okres A1"], "Okres A1"), (self.okresy["Okres A2"], "Okres A2")],
        )
        self.assertEqual(skupiny["Kraj okresy B"], [(self.okresy["Okres B1"], "Okres B1")])
        kraje = [kraj for kraj, _okresy in volby[1:]]
        self.assertLess(kraje.index("Kraj okresy A"), kraje.index("Kraj okresy B"))

    def test_volby_nenacitaji_geometrie(self):
        """Volby vzniknou jedním dotazem na okresy bez hranic a definičních bodů okresů a krajů."""
        _formular, dotazy = self._formular()
        dotazy_okresy = [dotaz["sql"] for dotaz in dotazy if "ruian_okres" in dotaz["sql"]]

        self.assertEqual(len(dotazy_okresy), 1)
        for sloupec in ("hranice", "definicni_bod"):
            self.assertNotIn(sloupec, dotazy_okresy[0])

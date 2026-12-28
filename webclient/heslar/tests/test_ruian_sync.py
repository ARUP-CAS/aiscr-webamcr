"""
Testy rizikových cest synchronizace heslářů RÚIAN (issue #372).

Pokrývají místa, kde chyba nevede k pádu, ale k tiché ztrátě nebo poškození
dat: parsování GML hranic, kontrolu úplnosti zdroje před destruktivním diffem,
kotvení denního cronu po HTTP 404, pořadí selhání PostgreSQL vs. Fedora,
dohledání chybějícího nadřazeného prvku a serializaci souběžných běhů.

Testy bez databáze jsou v :class:`django.test.SimpleTestCase`, aby se daly
spustit kdekoli. Ostatní používají :class:`django.test.TestCase`, tedy běží
v transakci, která se na konci vrátí – ``post_save`` signály heslářů plánují
zápis do Fedory přes ``transaction.on_commit()``, který se v ``TestCase``
nespouští, takže se při testech do repozitáře nesahá.
"""

import contextlib
import datetime
import logging
import os
import shutil
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from unittest import mock

from core.utils import reprezentativni_bod_sql
from cron import tasks
from django.apps import apps as django_apps
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Point, Polygon
from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from heslar.models import RuianKatastr, RuianKraj, RuianOkres, RuianSyncRun
from heslar.ruian_sync import reassign as reassign_mod
from heslar.ruian_sync import souhrn_varovani, syncer
from heslar.ruian_sync.provider import (
    EVENT_DELETE,
    EVENT_UPSERT,
    LEVEL_KATASTR,
    LEVEL_KRAJ,
    LEVEL_OKRES,
    RuianChangeEvent,
    RuianFullState,
    RuianKatastrDTO,
    RuianKrajDTO,
    RuianOkresDTO,
)
from heslar.ruian_sync.vfr_parser import (
    RuianMissingMandatoryFieldError,
    _lezi_uvnitr,
    _neznamy_geometricky_prvek,
    _parse_katastr_dto,
    _preved_vnorene_casti_na_diry,
)
from lxml import etree

GML = "http://www.opengis.net/gml/3.2"


def _ctverec(x0, y0, strana):
    """
    Vytvoří uzavřený čtvercový prsten pro testy vnořování částí.

    :param x0: X levého dolního rohu.
    :param y0: Y levého dolního rohu.
    :param strana: Délka strany.
    :return: Seznam bodů ``[(x, y), …]`` s uzavřeným prstencem.
    """
    return [
        (x0, y0),
        (x0 + strana, y0),
        (x0 + strana, y0 + strana),
        (x0, y0 + strana),
        (x0, y0),
    ]


class PrevodVnorenychCastiNaDiryTests(SimpleTestCase):
    """
    Testy převodu vnořených částí multipolygonu na díry ve vfr_parseru.

    Regrese na okres 3703 Brno-venkov: ČÚZK posílá enklávu jako samostatný
    ``surfaceMember`` s vlastním ``exterior`` místo jako ``gml:interior``.
    Doslovné převzetí nafoukne plochu o plochu enklávy.
    """

    def test_vnorena_cast_se_stane_dirou(self):
        """Část ležící celá uvnitř jiné se přesune mezi její vnitřní prstence."""
        vnejsi = [_ctverec(0, 0, 100)]
        vnitrni = [_ctverec(40, 40, 10)]

        vysledek = _preved_vnorene_casti_na_diry([vnejsi, vnitrni])

        self.assertEqual(len(vysledek), 1, "vnořená část nesmí zůstat samostatným polygonem")
        self.assertEqual(len(vysledek[0]), 2, "z vnořené části se má stát vnitřní prstenec")
        self.assertEqual(vysledek[0][1], _ctverec(40, 40, 10))

    def test_oddelene_casti_zustanou_samostatne(self):
        """Dvě části vedle sebe jsou dva polygony, ne polygon s dírou."""
        vysledek = _preved_vnorene_casti_na_diry([[_ctverec(0, 0, 10)], [_ctverec(50, 50, 10)]])

        self.assertEqual(len(vysledek), 2)
        for cast in vysledek:
            self.assertEqual(len(cast), 1, "u oddělených částí nesmí vzniknout díra")

    def test_jedina_cast_projde_beze_zmeny(self):
        """Multipolygon o jedné části se nemá čím vnořit."""
        casti = [[_ctverec(0, 0, 10)]]

        self.assertEqual(_preved_vnorene_casti_na_diry(casti), casti)

    def test_lezi_uvnitr_snese_bod_na_hranici(self):
        """
        Prsten, jehož první vrchol leží *na* obalující hranici, je pořád uvnitř.

        Přesně tenhle případ nastal u Brna-města: první vrchol enklávy leží na
        hranici okresu, takže test jediného vrcholu vracel nesprávně ``False``.
        Rozhoduje proto většina ze vzorku bodů.
        """
        obalujici = _ctverec(0, 0, 100)
        # První vrchol leží přesně na levé hraně obalujícího čtverce.
        dotykajici = [(0, 50), (40, 50), (40, 60), (10, 60), (0, 50)]

        self.assertTrue(_lezi_uvnitr(dotykajici, obalujici))


class NeznamyGeometrickyPrvekTests(SimpleTestCase):
    """
    Testy whitelistu podporovaných GML prvků v hranici územní jednotky.

    Whitelist je zvolen záměrně místo blacklistu: neznámý prvek se musí ohlásit,
    ne tiše přeskočit, jinak by se hranice uložila zkomolená.
    """

    @staticmethod
    def _hranice(vnitrek):
        """
        Sestaví element ``OriginalniHranice`` s předaným GML obsahem.

        :param vnitrek: XML řetězec vkládaný dovnitř kořenového elementu.
        :return: Naparsovaný kořenový element.
        """
        return etree.fromstring(f'<OriginalniHranice xmlns:gml="{GML}">{vnitrek}</OriginalniHranice>')

    def test_podporovana_geometrie_projde(self):
        """Kombinace MultiSurface/Polygon/LinearRing/posList je zpracovatelná."""
        elem = self._hranice(
            "<gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>"
            "<gml:LinearRing><gml:posList>0 0 1 0 1 1 0 0</gml:posList></gml:LinearRing>"
            "</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>"
        )

        self.assertIsNone(_neznamy_geometricky_prvek(elem))

    def test_kruhovy_oblouk_je_podporovany(self):
        """``ArcString``/``Curve``/``segments`` parser umí linearizovat."""
        elem = self._hranice(
            "<gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior><gml:Ring>"
            "<gml:curveMember><gml:Curve><gml:segments><gml:ArcString>"
            "<gml:posList>0 0 1 1 2 0</gml:posList>"
            "</gml:ArcString></gml:segments></gml:Curve></gml:curveMember>"
            "</gml:Ring></gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>"
        )

        self.assertIsNone(_neznamy_geometricky_prvek(elem))

    def test_neznamy_prvek_se_ohlasi_jmenem(self):
        """Vrací se local-name prvku, ať operátor z logu pozná, co přibylo."""
        elem = self._hranice(
            "<gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>"
            "<gml:LinearRing><gml:Bezier>0 0</gml:Bezier></gml:LinearRing>"
            "</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>"
        )

        self.assertEqual(_neznamy_geometricky_prvek(elem), "Bezier")

    def test_koren_se_nekontroluje(self):
        """Prázdná hranice nehlásí sama sebe jako neznámý prvek."""
        self.assertIsNone(_neznamy_geometricky_prvek(self._hranice("")))


class HraniceKatastruDtoTests(SimpleTestCase):
    """
    Testy rozlišení chybějící a odmítnuté hranice katastru v parseru.

    Katastr, který ve změnovém VFR přijde **bez hranice**, se může smazat jako
    zrušený. Hranice, kterou parser odmítl (nepodporovaný GML), je vada
    exportu a ke smazání vést nesmí – musí se proto dát odlišit.
    """

    @staticmethod
    def _dto(geometrie):
        """
        Naparsuje ``KatastralniUzemi`` s předaným obsahem elementu ``Geometrie``.

        :param geometrie: Obsah ``Geometrie``, nebo ``None`` pro prvek bez ní.
        :return: :class:`RuianKatastrDTO`.
        """
        vnitrek = "" if geometrie is None else f"<Geometrie>{geometrie}</Geometrie>"
        elem = etree.fromstring(
            f'<KatastralniUzemi xmlns:gml="{GML}"><Kod>798762</Kod><Nazev>Nové Petrovice</Nazev>'
            f"{vnitrek}</KatastralniUzemi>"
        )
        return _parse_katastr_dto(elem, obec_okres_map={})

    def test_chybejici_hranice(self):
        """Prvek bez ``Geometrie`` (Nové Petrovice 4. 11. 2026) – hranice chybí, ne odmítnutá."""
        dto = self._dto(None)

        self.assertIsNone(dto.hranice_wkt)
        self.assertFalse(dto.hranice_odmitnuta)

    def test_odmitnuta_hranice(self):
        """Nepodporovaný GML prvek v ``OriginalniHranice`` → hranice odmítnutá."""
        dto = self._dto(
            "<OriginalniHranice><gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>"
            "<gml:LinearRing><gml:Bezier>0 0</gml:Bezier></gml:LinearRing>"
            "</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface></OriginalniHranice>"
        )

        self.assertIsNone(dto.hranice_wkt)
        self.assertTrue(dto.hranice_odmitnuta)

    def test_platna_hranice(self):
        """Čitelná hranice se převede a odmítnutá není."""
        dto = self._dto(
            "<OriginalniHranice><gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>"
            "<gml:LinearRing><gml:posList>-700000 -1100000 -699000 -1100000 -699000 -1099000 "
            "-700000 -1100000</gml:posList></gml:LinearRing>"
            "</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface></OriginalniHranice>"
        )

        self.assertTrue(dto.hranice_wkt)
        self.assertFalse(dto.hranice_odmitnuta)

    def test_komentar_v_souboru_parser_neshodi(self):
        """
        XML komentář uvnitř katastru parser přeskočí, místo aby shodil celý den.

        ``tag`` komentáře není jméno prvku a ``etree.QName`` nad ním spadne.
        """
        from heslar.ruian_sync.vfr_parser import parse_changes

        adresar = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, adresar, ignore_errors=True)
        cesta = Path(adresar) / "20261104_ST_ZKSH.xml"
        cesta.write_text(
            f'<?xml version="1.0" encoding="UTF-8"?><VymennyFormat xmlns:gml="{GML}"><Data>'
            "<KatastralniUzemi><KatastralniUzemi><!-- komentář --><Kod>798762</Kod>"
            "<Nazev>Nové Petrovice</Nazev><?pi data?><Geometrie><OriginalniHranice><!-- hranice -->"
            "<gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>"
            "<gml:posList>-700000 -1100000 -699000 -1100000 -699000 -1099000 -700000 -1100000</gml:posList>"
            "</gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>"
            "</OriginalniHranice></Geometrie></KatastralniUzemi></KatastralniUzemi></Data></VymennyFormat>",
            encoding="utf-8",
        )

        udalosti = list(parse_changes(cesta))

        self.assertEqual([ev.kod for ev in udalosti], [798762])
        self.assertTrue(udalosti[0].payload.hranice_wkt)


class PopisZmenyKatastruTests(SimpleTestCase):
    """
    Testy skládání poznámky do historie bez zásahu do databáze.

    Změna hlavního katastru i M2M dalších katastrů musí skončit v **jednom**
    záznamu historie, ne ve dvou samostatných.
    """

    def test_popis_hlavniho_katastru(self):
        """Změna hlavního katastru se zapisuje šipkou."""
        self.assertEqual(reassign_mod._popis_zmeny_hlavniho("Jehnědí", "Horní Sloupnice"), "Jehnědí -> Horní Sloupnice")

    def test_popis_ostatnich_bez_zmeny_je_prazdny(self):
        """Bez přidaných i odebraných katastrů nevzniká žádný text."""
        self.assertEqual(reassign_mod._popis_zmeny_ostatnich(set(), set()), "")


#: Cacheops drží výsledky dotazů v Redis, který se s rollbackem testovací
#: transakce **nevrací** – výsledky by pak prosakovaly mezi testy. Třídy, které
#: čtou stav auditu opakovaně v rámci jednoho testu, ho proto mají vypnutý.
_BEZ_CACHEOPS = override_settings(CACHEOPS_ENABLED=False)


def _vytvor_ruian_data(pocet_katastru, *, prefix=900000):
    """
    Vytvoří minimální hesláře RÚIAN pro testy nezávisle na obsahu databáze.

    Zapisuje přes ``bulk_create``, které obchází ``save()`` – ten u
    :class:`~heslar.models.RuianKatastr` ověřuje stav kontejneru ve Fedoře
    a v testech by sahal na repozitář.

    Katastry dostanou čtvercové hranice vedle sebe v EPSG:5514 (záporná
    konvence), aby na nich šly zkoušet i prostorové dotazy.

    :param pocet_katastru: Kolik katastrů vytvořit.
    :param prefix: Základ číselné řady kódů, ať nekolidují s reálnými daty.
    :return: Trojice ``(kraj, okres, seznam katastrů)``.
    """
    (kraj,) = RuianKraj.objects.bulk_create(
        [
            RuianKraj(
                nazev=f"Testovací kraj {prefix}",
                kod=prefix,
                rada_id="T",
                nazev_en=f"Test region {prefix}",
            )
        ]
    )
    (okres,) = RuianOkres.objects.bulk_create(
        [
            RuianOkres(
                nazev=f"Testovací okres {prefix}",
                kraj=kraj,
                spz=f"T{(prefix // 1000) % 100:02d}",
                kod=prefix + 1,
                nazev_en=f"Test district {prefix}",
            )
        ]
    )
    katastry = []
    for i in range(pocet_katastru):
        x0 = -700000.0 - i * 1000
        y0 = -1000000.0
        ctverec = Polygon(((x0, y0), (x0 + 900, y0), (x0 + 900, y0 + 900), (x0, y0 + 900), (x0, y0)), srid=5514)
        katastry.append(
            RuianKatastr(
                okres=okres,
                nazev=f"Testovací KÚ {prefix + i}",
                kod=prefix + 100 + i,
                definicni_bod=Point(x0 + 450, y0 + 450, srid=5514),
                hranice=MultiPolygon(ctverec, srid=5514),
            )
        )
    RuianKatastr.objects.bulk_create(katastry)
    return kraj, okres, katastry


@_BEZ_CACHEOPS
class UplnostZdrojeTests(TestCase):
    """
    Testy kontroly úplnosti plného stavu před destruktivním diffem.

    Kontrola musí běžet **před** destruktivním diffem: plný stav je snapshot a
    prvek, který v něm chybí, se maže. Neúplný, ale neprázdný vstup by tak
    smazal katastry i s reassignem navázaných záznamů.
    """

    def setUp(self):
        """
        Připraví audit záznam a vlastní hesláře.

        Katastrů se zakládá o dva víc, než je práh, aby šlo zkoušet obě strany
        hranice. Krajů a okresů vznikají tři: jejich práh je jeden chybějící
        prvek, takže „nad prahem“ znamená dva – a zdroj přitom nesmí zůstat
        prázdný, protože prázdnou úroveň řeší jiná pojistka.
        """
        self.run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_FULL,
            source="shp",
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            data_valid_to=datetime.date(2026, 1, 1),
            variant="ZKSH",
        )
        _vytvor_ruian_data(syncer._MAX_UBYTEK_KATASTRU + 2, prefix=900000)
        _vytvor_ruian_data(1, prefix=910000)
        _vytvor_ruian_data(1, prefix=911000)
        self.kody_katastru = list(RuianKatastr.objects.values_list("kod", flat=True))
        self.kody_okresu = list(RuianOkres.objects.values_list("kod", flat=True))
        self.kody_kraju = list(RuianKraj.objects.values_list("kod", flat=True))

    def _stav(self, chybi_katastru=0, chybi_okresu=0, chybi_kraju=0):
        """
        Sestaví plný stav odvozený z databáze, zkrácený o zadaný počet prvků.

        :param chybi_katastru: Kolik katastrů ve zdroji vynechat.
        :param chybi_okresu: Kolik okresů ve zdroji vynechat.
        :param chybi_kraju: Kolik krajů ve zdroji vynechat.
        :return: Instance :class:`RuianFullState`.
        """
        kraje = self.kody_kraju[: len(self.kody_kraju) - chybi_kraju]
        okresy = self.kody_okresu[: len(self.kody_okresu) - chybi_okresu]
        katastry = self.kody_katastru[: len(self.kody_katastru) - chybi_katastru]
        return RuianFullState(
            kraje=[RuianKrajDTO(kod=k, nazev="x") for k in kraje],
            okresy=[RuianOkresDTO(kod=k, nazev="x", kraj_kod=self.kody_kraju[0]) for k in okresy],
            katastry=[RuianKatastrDTO(kod=k, nazev="x", okres_kod=self.kody_okresu[0]) for k in katastry],
        )

    def test_uplny_zdroj_projde(self):
        """Snapshot shodný s databází nic nezastaví."""
        syncer._zkontroluj_uplnost_zdroje(self._stav(), self.run)

    def test_uklidnujici_ubytek_projde(self):
        """Úbytek pod prahem odpovídá reálnému slučování katastrů."""
        syncer._zkontroluj_uplnost_zdroje(self._stav(chybi_katastru=syncer._MAX_UBYTEK_KATASTRU - 1), self.run)

    def test_velky_ubytek_katastru_zastavi_beh(self):
        """Nad prahem se běh zastaví dřív, než se cokoli smaže."""
        with self.assertRaises(syncer.RuianNeuplnyZdrojError):
            syncer._zkontroluj_uplnost_zdroje(self._stav(chybi_katastru=syncer._MAX_UBYTEK_KATASTRU + 1), self.run)

        self.run.refresh_from_db()
        self.assertIn("Neúplný zdroj", self.run.warnings or "", "důvod zastavení musí zůstat v auditu")

    def test_chybejici_okresy_zastavi_beh(self):
        """Zánik okresu je změna „jednou za generaci“, víc než jeden = vadný vstup."""
        with self.assertRaises(syncer.RuianNeuplnyZdrojError):
            syncer._zkontroluj_uplnost_zdroje(self._stav(chybi_okresu=syncer._MAX_UBYTEK_OKRESU + 1), self.run)

    def test_chybejici_kraje_zastavi_beh(self):
        """Totéž pro kraje."""
        with self.assertRaises(syncer.RuianNeuplnyZdrojError):
            syncer._zkontroluj_uplnost_zdroje(self._stav(chybi_kraju=syncer._MAX_UBYTEK_KRAJU + 1), self.run)

    def test_prazdna_uroven_resi_jina_pojistka(self):
        """
        Úplně prázdná úroveň tuhle kontrolu neshodí.

        Prázdný zdroj znamená „nemám data pro tuto úroveň“ a řeší ho pojistka
        v :func:`~heslar.ruian_sync.syncer._apply_full_state`, která mazání
        přeskočí. Kdyby to zastavovala i tahle kontrola, hlásily by se dvě
        různé chyby na tentýž stav.
        """
        syncer._zkontroluj_uplnost_zdroje(RuianFullState(kraje=[], okresy=[], katastry=[]), self.run)


class DohledaniOkresuTests(TestCase):
    """
    Testy prostorového dohledání okresu u katastru bez vazby na obec.

    Denní změnový soubor odkazuje okres katastru přes obec. Když obec ve
    stejném souboru není, parser doplní ``okres_kod=0``. U nového katastru
    pak není z čeho vzít povinný cizí klíč.
    """

    def setUp(self):
        """Vytvoří vlastní kraj, okres a katastr s hranicí i definičním bodem."""
        _, self.okres, katastry = _vytvor_ruian_data(1, prefix=920000)
        self.vzor = katastry[0]

    def test_okres_se_dohleda_podle_definicniho_bodu(self):
        """Bod uvnitř území určí okres jednoznačně – katastr leží celý v jednom."""
        dto = RuianKatastrDTO(
            kod=999001,
            nazev="Testovací KÚ",
            okres_kod=0,
            definicni_bod_wkt=self.vzor.definicni_bod.wkt,
        )

        # Testovací okres nemá vyplněnou ``hranice``, takže se uplatní záložní
        # cesta přes hranici katastru – právě ta drží dohledání funkční i tam,
        # kde okresy polygony z RÚIAN naplněné nemají.
        self.assertEqual(syncer._dohledej_okres_prostorove(dto).pk, self.okres.pk)

    def test_bod_mimo_uzemi_nedohleda_nic(self):
        """Mimo ČR není co najít – vrací se ``None``, ne náhodný okres."""
        dto = RuianKatastrDTO(kod=999002, nazev="Mimo ČR", okres_kod=0, definicni_bod_wkt="POINT(0 0)")

        self.assertIsNone(syncer._dohledej_okres_prostorove(dto))

    def test_bez_definicniho_bodu_nedohleda_nic(self):
        """Bez bodu se nedá dohledat nic prostorově."""
        dto = RuianKatastrDTO(kod=999003, nazev="Bez bodu", okres_kod=0, definicni_bod_wkt=None)

        self.assertIsNone(syncer._dohledej_okres_prostorove(dto))

    def test_novy_katastr_bez_okresu_vyhodi_vyjimku(self):
        """
        Nedohledatelný okres u nového katastru musí běh shodit, ne ho zahodit.

        Dřív se jen zalogovala chyba a vrátilo ``(False, False)``: den doběhl
        jako úspěšný, kotva se posunula a katastr nikdy nevznikl ani se
        nezopakoval.
        """
        dto = RuianKatastrDTO(kod=999004, nazev="Nedohledatelný", okres_kod=0, definicni_bod_wkt="POINT(0 0)")

        with self.assertRaises(RuianMissingMandatoryFieldError):
            syncer._upsert_katastr(None, dto, None)

    def test_existujici_katastr_si_okres_ponecha(self):
        """U existujícího katastru ``okres_kod=0`` znamená „neměň okres“."""
        dto = RuianKatastrDTO(kod=self.vzor.kod, nazev=self.vzor.nazev, okres_kod=0, definicni_bod_wkt=None)
        self.vzor.suppress_signal = True

        syncer._upsert_katastr(self.vzor, dto, None)

        self.assertEqual(RuianKatastr.objects.get(pk=self.vzor.pk).okres_id, self.vzor.okres_id)


class HistorieZmenyKatastruTests(TestCase):
    """
    Testy zápisu změny katastrů do historie jedním záznamem.

    Recenze PR #4066 žádala, aby změna hlavního katastru a změna M2M dalších
    katastrů nevytvářely dva samostatné řádky historie.

    Zápis do :class:`~historie.models.Historie` je odstíněný mockem: testuje se
    **kolik** řádků vznikne a s jakou poznámkou, ne uložení jako takové. Bez
    toho by test potřeboval existujícího admin uživatele, který s testovanou
    logikou nesouvisí.
    """

    def setUp(self):
        """Nahradí zápis historie i načtení uživatele mockem."""
        self.historie = mock.patch.object(reassign_mod, "Historie").start()
        self.addCleanup(mock.patch.stopall)

    def _poznamky(self):
        """
        Vrátí poznámky předané do ``Historie.objects.create``.

        :return: Seznam textů poznámek.
        """
        return [volani.kwargs["poznamka"] for volani in self.historie.objects.create.call_args_list]

    def test_hlavni_i_ostatni_v_jednom_zaznamu(self):
        """Obě změny najednou dají jeden řádek se spojenou poznámkou."""
        reassign_mod.log_katastr_change(
            1,
            reassign_mod._popis_zmeny_hlavniho("Starý", "Nový"),
            reassign_mod._popis_zmeny_ostatnich({101}, {102}),
        )

        poznamky = self._poznamky()
        self.assertEqual(len(poznamky), 1, "nesmí vzniknout dva samostatné záznamy")
        self.assertEqual(poznamky[0], "Starý -> Nový, +101, -102")

    def test_prazdne_casti_se_preskoci(self):
        """Změna jen hlavního katastru nemá za sebou vláčet prázdný M2M popis."""
        reassign_mod.log_katastr_change(1, reassign_mod._popis_zmeny_hlavniho("A", "B"), "")

        self.assertEqual(self._poznamky(), ["A -> B"])

    def test_zadna_zmena_nezapisuje(self):
        """Bez jakékoli změny nevzniká řádek historie."""
        reassign_mod.log_katastr_change(1, "", "")

        self.historie.objects.create.assert_not_called()

    def test_bez_vazby_se_nezapisuje(self):
        """Záznam bez vazby na historii se tiše přeskočí."""
        reassign_mod.log_katastr_change(None, "A -> B")

        self.historie.objects.create.assert_not_called()


class _FakeFedoraTransakce:
    """Náhrada :class:`FedoraTransaction`, která nesahá na repozitář."""

    def __init__(self, commit_selze=False):
        """
        :param commit_selze: Když ``True``, commit projde a teprve navazující
            krok selže – simuluje stav, kdy Fedora zápis má, ale DB se vrací.
        """
        self.uid = "test-tx"
        self.status = reassign_mod.FedoraTransactionStatus.ACTIVE
        self.commit_selze = commit_selze
        self.rollbacknuta = False

    def mark_transaction_as_closed(self):
        """
        Uzavře transakci commitem – druhý pokus odmítne stejně jako Fedora.

        Reálný repozitář na opakovaný commit odpoví ``Transaction … has
        already been committed``; tahle náhrada to napodobuje, aby se dvojitý
        commit v testu projevil, a ne tiše prošel.
        """
        if self.status is reassign_mod.FedoraTransactionStatus.COMMITTED:
            raise RuntimeError(f"Transaction with transactionId: {self.uid} has already been committed.")
        self.status = reassign_mod.FedoraTransactionStatus.COMMITTED
        if self.commit_selze:
            raise RuntimeError("commit prošel, navazující krok spadl")

    def rollback_transaction(self):
        """Označí transakci za odvolanou."""
        self.rollbacknuta = True
        self.status = reassign_mod.FedoraTransactionStatus.ABORTED


class PoradiSelhaniDbAFedoryTests(TestCase):
    """
    Testy pořadí selhání databáze a repozitáře Fedora při reassignu.

    Dřív běžely změny FK, M2M i řádek historie v autocommitu **před** vznikem
    Fedora transakce. Když pak commit selhal, volající chybu odchytil, ale
    zapsané vazby už nedokázal vrátit.

    Jako databázový zápis slouží :class:`~heslar.models.RuianSyncRun` – nemá
    povinné cizí klíče, takže test měří jen chování transakce.
    """

    ZNACKA = "test _db_a_fedora"

    def _zapis_do_db(self):
        """Provede uvnitř bloku databázový zápis, který jde snadno ověřit."""
        RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_DELTA,
            source="file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_CRON,
            data_valid_to=datetime.date(2026, 5, 5),
            variant="ZKSH",
            note=self.ZNACKA,
        )

    def _pocet_zaznamu(self):
        """
        Spočítá řádky zapsané uvnitř testovaného bloku.

        :return: Počet záznamů.
        """
        return RuianSyncRun.objects.filter(note=self.ZNACKA).count()

    def test_uspech_commituje_a_zapis_zustava(self):
        """Při úspěchu se transakce commitne a databázový zápis platí."""
        fake = _FakeFedoraTransakce()
        with mock.patch.object(reassign_mod, "FedoraTransaction", lambda: fake):
            with reassign_mod._db_a_fedora("TEST-001"):
                self._zapis_do_db()

        self.assertEqual(fake.status, reassign_mod.FedoraTransactionStatus.COMMITTED)
        self.assertFalse(fake.rollbacknuta)
        self.assertEqual(self._pocet_zaznamu(), 1)

    def test_chyba_uvnitr_vrati_databazi_i_fedoru(self):
        """Výjimka uvnitř bloku odvolá Fedora transakci i databázový zápis."""
        fake = _FakeFedoraTransakce()
        with mock.patch.object(reassign_mod, "FedoraTransaction", lambda: fake):
            with self.assertRaises(ValueError):
                with reassign_mod._db_a_fedora("TEST-002"):
                    self._zapis_do_db()
                    raise ValueError("zápis selhal")

        self.assertTrue(fake.rollbacknuta)
        self.assertEqual(fake.status, reassign_mod.FedoraTransactionStatus.ABORTED)
        self.assertEqual(self._pocet_zaznamu(), 0, "databázová část se musí vrátit")

    def test_rozpad_db_a_fedory_se_zaloguje(self):
        """
        Když Fedora commit prošel a DB se přesto vrací, musí to jít dohledat.

        Tenhle případ ošetřit nejde (repozitář commit už má), proto se aspoň
        loguje na ``ERROR`` s ``ident_cely`` a UID transakce.
        """
        fake = _FakeFedoraTransakce(commit_selze=True)
        with mock.patch.object(reassign_mod, "FedoraTransaction", lambda: fake):
            with self.assertLogs(reassign_mod.logger, level=logging.ERROR) as zachyt:
                with self.assertRaises(RuntimeError):
                    with reassign_mod._db_a_fedora("TEST-003"):
                        self._zapis_do_db()

        self.assertTrue(
            any("rozpad_db_fedora" in radek for radek in zachyt.output),
            f"rozpad se neohlásil: {zachyt.output}",
        )
        self.assertEqual(self._pocet_zaznamu(), 0)


class _FakeDatetimeModul:
    """Náhrada modulu ``datetime`` v ``cron.tasks`` s pevným „dnes“."""

    timedelta = datetime.timedelta

    def __init__(self, dnes):
        """
        :param dnes: Datum, které má vracet ``datetime.date.today()``.
        """
        self.date = type("D", (), {"today": staticmethod(lambda: dnes)})


@_BEZ_CACHEOPS
class KotvaPo404Tests(TestCase):
    """
    Testy kotvení :func:`~cron.tasks.sync_ruian_changes` při HTTP 404.

    404 u staršího dne obvykle znamená „ten den nebyly změny“, ale úplně stejně
    vypadá i změněná URL na straně ČÚZK. Den se proto neuzavírá jako úspěch
    hned – potvrdí ho až pozdější den, který se opravdu stáhne.
    """

    DEN0 = datetime.date(2000, 1, 1)
    DNES = datetime.date(2000, 2, 1)

    def setUp(self):
        """Založí výchozí úspěšný běh, od kterého se odvíjí kotva."""
        RuianSyncRun.objects.all().delete()
        RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_FULL,
            source="shp",
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            data_valid_to=self.DEN0,
            status=RuianSyncRun.STATUS_SUCCESS,
            variant="ZKSH",
        )

    def _spust(self, vydane_dny):
        """
        Spustí denní sync s kontrolovanou sadou dostupných dnů.

        :param vydane_dny: Množina dnů, pro které zdroj vrátí soubor; ostatní
            skončí jako HTTP 404.
        """

        def stahni(day, target_dir=None):
            return mock.Mock(path=None) if day in vydane_dny else None

        with mock.patch.object(tasks, "datetime", _FakeDatetimeModul(self.DNES)), mock.patch(
            "heslar.ruian_sync.vfr_download.get_target_dir", return_value="/tmp"
        ), mock.patch("heslar.ruian_sync.FileVfrSource.download_for_day", side_effect=stahni), mock.patch(
            "heslar.ruian_sync.syncer.sync_delta", return_value=None
        ), mock.patch.object(
            tasks, "_zkontroluj_stari_poslednich_dat", lambda today: None
        ):
            tasks._sync_ruian_changes_locked(reassign_records=False)

    def _kotva(self):
        """
        Vrátí den poslední úspěšné synchronizace.

        :return: ``data_valid_to`` posledního úspěšného běhu, nebo ``None``.
        """
        posledni = RuianSyncRun.last_successful()
        return posledni.data_valid_to if posledni else None

    def _cekajicich(self):
        """
        Spočítá dny čekající na potvrzení.

        :return: Počet běhů s poznámkou :data:`cron.tasks.NOTE_404_NEPOTVRZENO`.
        """
        return RuianSyncRun.objects.filter(note=tasks.NOTE_404_NEPOTVRZENO).count()

    def _vsechny_dny(self):
        """
        Vrátí sadu všech dnů v testovaném rozsahu.

        :return: Množina dat od ``DEN0 + 1`` dál.
        """
        return {self.DEN0 + datetime.timedelta(days=n) for n in range(1, 40)}

    def test_rozbita_url_neposune_kotvu(self):
        """Samá 404 nesmí posunout kotvu – jinak se dny po opravě nedotáhnou."""
        self._spust(set())

        self.assertEqual(self._kotva(), self.DEN0)
        self.assertGreater(self._cekajicich(), 0)

    def test_opakovany_beh_nezaklada_duplicity(self):
        """Nepotvrzený den se při dalším cronu recykluje, ne zakládá znovu."""
        self._spust(set())
        po_prvnim = self._cekajicich()

        self._spust(set())

        self.assertEqual(self._cekajicich(), po_prvnim)

    def test_po_oprave_url_se_dotahnou_vsechny_dny(self):
        """Po opravě zdroje se kotva dostane až na poslední den, nic se nepřeskočí."""
        self._spust(set())

        self._spust(self._vsechny_dny())

        self.assertEqual(self._kotva(), self.DNES - datetime.timedelta(days=1))
        self.assertEqual(self._cekajicich(), 0, "potvrzené dny nesmí zůstat viset")

    def test_dlouha_pauza_ve_vydavani_nezablokuje_sync(self):
        """
        Delší legitimní pauza ve vydávání nesmí sync zaseknout.

        Regrese: dokud se běh u prahu podezřelé série zastavoval, smyčka se
        nikdy nedostala k prvnímu dni s daty a kotva stála natrvalo.
        """
        pauza = {self.DEN0 + datetime.timedelta(days=n) for n in range(1, 8)}

        self._spust(self._vsechny_dny() - pauza)

        self.assertEqual(self._kotva(), self.DNES - datetime.timedelta(days=1))

    def test_cerstvy_den_se_nepovazuje_za_prazdny(self):
        """
        U dnešního dne 404 znamená „ještě nevydáno“, ne „bez změn“.

        Kotva zůstane před ním, aby se den zkusil znovu, až ho ČÚZK vydá.
        """
        vcerejsek = self.DNES - datetime.timedelta(days=1)
        self._spust(self._vsechny_dny() - {vcerejsek})

        self.assertLess(self._kotva(), vcerejsek)


@_BEZ_CACHEOPS
class StariPoslednichDatTests(TestCase):
    """
    Testy dvouúrovňového hlášení stáří posledních stažených dat.

    Hlásí se ve dvou úrovních podle toho, jestli se mezera dá ještě dohnat:
    do retence zdroje stačí opravit URL, za ní už pomůže jen plný sync.
    """

    DNES = datetime.date(2026, 9, 8)

    def setUp(self):
        """Vyprázdní audit, ať stáří určuje jen připravený běh."""
        RuianSyncRun.objects.all().delete()

    def _hlaska(self, stari_dnu):
        """
        Spustí kontrolu nad během starým zadaný počet dnů.

        :param stari_dnu: Stáří posledního běhu s daty; ``None`` = žádný běh.
        :return: Seznam názvů zalogovaných ``ERROR`` hlášek.
        """
        if stari_dnu is not None:
            RuianSyncRun.objects.create(
                mode=RuianSyncRun.MODE_DELTA,
                source="file_vfr",
                triggered_by=RuianSyncRun.TRIGGER_CRON,
                data_valid_to=self.DNES - datetime.timedelta(days=stari_dnu),
                status=RuianSyncRun.STATUS_SUCCESS,
                variant="ZKSH",
                source_path="/tmp/test.zip",
            )
        zachyceno = []
        handler = type(
            "Zachyt",
            (logging.Handler,),
            {"emit": lambda _self, record: zachyceno.append(record.msg)},
        )()
        tasks.logger.addHandler(handler)
        try:
            tasks._zkontroluj_stari_poslednich_dat(self.DNES)
        finally:
            tasks.logger.removeHandler(handler)
        return [str(m).rsplit(".", 1)[-1] for m in zachyceno]

    def test_cerstva_data_neohlasi_nic(self):
        """Běžný provoz včetně svátků se hlásit nemá."""
        self.assertEqual(self._hlaska(tasks.RUIAN_NO_DOWNLOAD_ERROR_DAYS), [])

    def test_dlouho_bez_dat(self):
        """Za prahem se hlásí podezření na změnu URL; dny jsou ještě ke stažení."""
        self.assertIn("dlouho_bez_dat", self._hlaska(tasks.RUIAN_NO_DOWNLOAD_ERROR_DAYS + 1))

    def test_tesne_pred_retenci_stale_jen_varovani(self):
        """
        Dokud je první zameškaný den (kotva + 1) v retenci, denní sync ho ještě dožene.

        Kotva stará 93 dnů → první den starý 92 dnů, ČÚZK ho ještě nabízí.
        """
        hlasky = self._hlaska(tasks.RUIAN_RETENCE_ZDROJE_DNU + 1)

        self.assertIn("dlouho_bez_dat", hlasky)
        self.assertNotIn("mimo_retenci_zdroje", hlasky)

    def test_za_retenci_vyzve_k_plnemu_syncu(self):
        """
        Za retencí zdroje už soubory na serveru nejsou.

        Rada „ověřte URL“ by tu byla zavádějící, proto ji nahradí výzva
        ke spuštění plného syncu.
        """
        hlasky = self._hlaska(tasks.RUIAN_RETENCE_ZDROJE_DNU + 2)

        self.assertIn("mimo_retenci_zdroje", hlasky)
        self.assertNotIn("dlouho_bez_dat", hlasky)

    def test_zadna_stazena_data(self):
        """Bez jediného běhu s daty se hlásí samostatná chyba."""
        self.assertIn("zadna_stazena_data", self._hlaska(None))


class SerializaceBehuTests(TestCase):
    """
    Testy serializace souběžných běhů denní synchronizace RÚIAN.

    Dva souběžné běhy by četly stejnou kotvu, stahovaly do stejné cesty
    a dvakrát aplikovaly tytéž změny do DB, historie i Fedory.
    """

    def test_druha_session_zamek_nedostane(self):
        """Zámek drží napříč spojeními, ne jen uvnitř jednoho procesu."""
        with tasks._ruian_sync_lock() as ziskan:
            self.assertTrue(ziskan)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = %s",
                    [tasks.RUIAN_SYNC_LOCK_KEY & 0xFFFFFFFF],
                )
                self.assertEqual(cursor.fetchone()[0], 1, "zámek se nedrží")

    def test_zamek_se_uvolni(self):
        """Po opuštění bloku zámek nesmí zůstat viset."""
        with tasks._ruian_sync_lock():
            pass

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = %s",
                [tasks.RUIAN_SYNC_LOCK_KEY & 0xFFFFFFFF],
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_beh_bez_zamku_se_preskoci_a_ohlasi(self):
        """Bez zámku se běh vůbec nespustí a stav se zaloguje na ERROR."""
        import contextlib

        @contextlib.contextmanager
        def _nezisakn():
            yield False

        with mock.patch.object(tasks, "_ruian_sync_lock", _nezisakn), mock.patch.object(
            tasks, "_sync_ruian_changes_locked"
        ) as telo:
            with self.assertLogs(tasks.logger, level=logging.ERROR) as zachyt:
                tasks.sync_ruian_changes(reassign_records=False)

        telo.assert_not_called()
        self.assertTrue(any("lock_not_acquired" in radek for radek in zachyt.output))


class PianGeomTriggerTests(TestCase):
    """
    Regrese na migraci ``pian.0008_pian_geom_sjtsk_povinny``.

    Trigger ``trg_validate_geometries`` je ``BEFORE INSERT OR UPDATE OF geom,
    geom_sjtsk`` a validuje **obě** kolony včetně ``NEW.geom``. V datech přitom
    jsou starší piany, jejichž ``geom`` dnešní ``validategeom`` neuznává, takže
    backfill ``geom_sjtsk`` na takovém řádku shodil celou migraci i nasazení.
    """

    def test_migrace_nechala_trigger_zapnuty(self):
        """
        Backfill trigger dočasně vypíná – po migraci musí být zase zapnutý.

        Kdyby zůstal vypnutý, přestala by platit validace geometrií pro celou
        aplikaci a nikdo by si toho nevšiml.
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT tgenabled FROM pg_trigger
                WHERE tgname = 'trg_validate_geometries' AND NOT tgisinternal
                """)
            radek = cursor.fetchone()

        self.assertIsNotNone(radek, "trigger trg_validate_geometries neexistuje")
        self.assertEqual(radek[0], "O", "trigger zůstal po migraci vypnutý")

    def test_zadny_pian_nezustal_bez_geom_sjtsk(self):
        """Po migraci nesmí zbýt ``geom_sjtsk IS NULL`` – sloupec je ``NOT NULL``."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pian WHERE geom_sjtsk IS NULL")

            self.assertEqual(cursor.fetchone()[0], 0)


class SpatialQueryKandidatuTests(TestCase):
    """
    Testy SQL, které po změně hranic vybírá záznamy k přepočtu.

    Archeologický záznam navázaný na změněný katastr **jen přes M2M**
    ``az.katastry`` dřív nebyl kandidátem: první větev ho nechytila (jiný
    hlavní katastr) a prostorová větev už zmenšenou hranici neprotínala.
    """

    def test_sql_kandidatu_az_ma_tri_vetve(self):
        """Dotaz musí brát hlavní katastr, průnik PIANů i M2M vazbu."""
        self.assertEqual(
            syncer._SQL_AZ_CANDIDATES.count("UNION"),
            2,
            "chybí větev pro některý zdroj kandidátů",
        )
        self.assertIn("archeologicky_zaznam_katastr", syncer._SQL_AZ_CANDIDATES)

    def test_sql_kandidatu_az_je_spustitelne(self):
        """Dotaz se třemi parametry musí projít proti reálnému schématu."""
        _, _, katastry = _vytvor_ruian_data(3, prefix=930000)
        kody = [k.kod for k in katastry]

        with connection.cursor() as cursor:
            cursor.execute(syncer._SQL_AZ_CANDIDATES, [kody, kody, kody])
            radky = cursor.fetchall()

        self.assertIsInstance(radky, list)

    def test_kandidati_projektu_nezahrnuji_m2m(self):
        """
        Další katastry projektu se při změně hranic záměrně nemění.

        Podle zadání issue #372 se u projektů upravuje pouze hlavní katastr,
        takže M2M větev v dotazu být nesmí – jinak by se přepočítávaly
        projekty, u kterých se stejně nic nezmění.
        """
        self.assertNotIn("projekt_katastr", syncer._SQL_PROJEKT_CANDIDATES)


@_BEZ_CACHEOPS
class DeltaMazaniTests(TestCase):
    """
    Testy sémantiky mazání v denním změnovém souboru.

    Na rozdíl od plného stavu tu chybějící prvek neznamená „zanikl“, ale
    „o tomhle prvku dnes nic nevím“. Useknutý denní soubor proto nesmí vést
    k mazání – jen se aplikuje míň událostí.
    """

    def test_prazdny_zmenovy_soubor_nic_nesmaze(self):
        """Bez událostí se počet katastrů nezmění."""
        pred = RuianKatastr.objects.count()
        run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_DELTA,
            source="file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_CRON,
            data_valid_to=datetime.date(2026, 1, 1),
            variant="ZKSH",
        )

        with transaction.atomic():
            syncer._apply_changes([], run)

        self.assertEqual(RuianKatastr.objects.count(), pred)
        self.assertEqual(run.katastr_deletes, 0)


class DefinicniBodTests(SimpleTestCase):
    """Kontrola, že testovací data pracují v očekávaném souřadnicovém systému."""

    def test_sjtsk_ma_zaporne_souradnice(self):
        """
        EPSG:5514 se v projektu drží v záporné konvenci.

        Kdyby se do dat dostaly kladné hodnoty, prostorové dotazy by tiše
        nevracely nic – proto to hlídá vlastní test.
        """
        bod = Point(-850715.79, -995389.44, srid=5514)

        self.assertLess(bod.x, 0)
        self.assertLess(bod.y, 0)
        self.assertEqual(bod.srid, 5514)


@_BEZ_CACHEOPS
class VynuceniMetadatPoSelhaniTests(TestCase):
    """
    Testy dohnání metadat ve Fedoře po dni, který selhal až po commitu.

    Upsert zapisuje do PostgreSQL uvnitř ``transaction.atomic``, ale metadata
    posílá do Fedory až ``transaction.on_commit`` callback v
    ``heslar.signals``. Když ten callback selže, databáze změnu má a repozitář
    ne. Při opakování dne by se DTO rovnalo řádku v databázi, ``changed`` by
    vyšlo ``False`` a ``save()`` by se už nikdy nezavolal.
    """

    def setUp(self):
        """Vytvoří kraj, jehož data se proti zdroji nebudou lišit."""
        self.kraj, _, _ = _vytvor_ruian_data(0, prefix=940000)

    def _dto(self):
        """
        Sestaví DTO shodné s uloženým krajem.

        :return: Instance :class:`RuianKrajDTO` beze změny proti databázi.
        """
        return RuianKrajDTO(kod=self.kraj.kod, nazev=self.kraj.nazev)

    def test_beze_zmeny_se_normalne_neuklada(self):
        """Za běžného běhu se shodný prvek neukládá – žádný zápis do Fedory."""
        with mock.patch.object(RuianKraj, "save") as zapis:
            zmeneno = syncer._upsert_kraj(self.kraj, self._dto())

        self.assertFalse(zmeneno)
        zapis.assert_not_called()

    def test_pri_opakovani_se_zapis_vynuti(self):
        """
        Při opakování po selhání se ``save()`` zavolá i u shodného prvku.

        Tím se znovu spustí ``post_save`` signál, který metadata do Fedory
        pošle – jinak by zůstala zastaralá natrvalo.
        """
        with mock.patch.object(RuianKraj, "save") as zapis:
            zmeneno = syncer._upsert_kraj(self.kraj, self._dto(), vynutit_metadata=True)

        self.assertFalse(zmeneno, "vynucený zápis nesmí hlásit změnu dat")
        zapis.assert_called_once()

    def test_vynuceni_nezkresli_countery(self):
        """
        Vynucený zápis se nesmí započítat jako upsert.

        Audit by jinak u opakovaného dne hlásil změny, ke kterým nedošlo.
        """
        run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_DELTA,
            source="file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_CRON,
            data_valid_to=datetime.date(2026, 3, 3),
            variant="ZKSH",
        )
        udalost = RuianChangeEvent(level=LEVEL_KRAJ, event_type=EVENT_UPSERT, kod=self.kraj.kod, payload=self._dto())

        with mock.patch.object(RuianKraj, "save"):
            syncer._apply_changes([udalost], run, vynutit_metadata=True)

        self.assertEqual(run.kraj_upserts, 0)


@_BEZ_CACHEOPS
class RozpoznaniOpakovaniTests(TestCase):
    """
    Testy rozpoznání dne, který se opakuje po selhání se staženými daty.

    Rozhoduje o tom, jestli se metadata vynutí. Běh, který skončil na 404,
    se k datům nedostal a nemá co dohánět.
    """

    DEN = datetime.date(2026, 4, 4)
    DNES = datetime.date(2026, 4, 6)

    def _spust(self, predchozi_behy):
        """
        Spustí denní sync a vrátí hodnotu ``vynutit_metadata`` předanou dál.

        :param predchozi_behy: Seznam dvojic ``(status, source_path)`` běhů,
            které pro testovaný den už v auditu jsou.
        :return: Hodnota ``vynutit_metadata`` ze zachyceného volání.
        """
        RuianSyncRun.objects.all().delete()
        RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_FULL,
            source="shp",
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            data_valid_to=self.DEN - datetime.timedelta(days=1),
            status=RuianSyncRun.STATUS_SUCCESS,
            variant="ZKSH",
        )
        for status, cesta in predchozi_behy:
            RuianSyncRun.objects.create(
                mode=RuianSyncRun.MODE_DELTA,
                source="file_vfr",
                triggered_by=RuianSyncRun.TRIGGER_CRON,
                data_valid_to=self.DEN,
                status=status,
                variant="ZKSH",
                source_path=cesta,
            )

        with mock.patch.object(tasks, "datetime", _FakeDatetimeModul(self.DNES)), mock.patch(
            "heslar.ruian_sync.vfr_download.get_target_dir", return_value="/tmp"
        ), mock.patch(
            "heslar.ruian_sync.FileVfrSource.download_for_day", return_value=mock.Mock(path=None)
        ), mock.patch(
            "heslar.ruian_sync.syncer.sync_delta"
        ) as delta, mock.patch.object(
            tasks, "_zkontroluj_stari_poslednich_dat", lambda today: None
        ):
            tasks._sync_ruian_changes_locked(reassign_records=False)

        volani = [v for v in delta.call_args_list if v.kwargs["day"] == self.DEN]
        self.assertEqual(len(volani), 1, "den se měl zpracovat právě jednou")
        return volani[0].kwargs["vynutit_metadata"]

    def test_prvni_pokus_metadata_nevynucuje(self):
        """Bez dřívějšího selhání není co dohánět."""
        self.assertFalse(self._spust([]))

    def test_selhani_po_stazeni_metadata_vynuti(self):
        """Dřívější pokus data stáhl a selhal – metadata mohla zůstat nezapsaná."""
        self.assertTrue(self._spust([(RuianSyncRun.STATUS_FAILED, "/tmp/20260404_ST_ZKSH.xml.zip")]))

    def test_selhani_bez_stazeni_metadata_nevynuti(self):
        """Běh, který skončil na 404, se k datům nedostal."""
        self.assertFalse(self._spust([(RuianSyncRun.STATUS_FAILED, "")]))

    def test_preruseny_beh_se_bere_jako_selhani(self):
        """
        Běh zabitý zvenčí zůstal ``running`` – i ten musí vynutit opakování.

        Odpovídá incidentu na testu (6. 10. 2026), kdy swarm při restartu
        stacku zabil celery worker uprostřed přepočtu navázaných záznamů.
        """
        self.assertTrue(self._spust([(RuianSyncRun.STATUS_RUNNING, "/tmp/20260404_ST_ZKSH.xml.zip")]))

    def test_preruseny_beh_se_uzavre_jako_failed(self):
        """Osiřelý ``running`` řádek se v auditu uzavře s vysvětlující chybou."""
        self._spust([(RuianSyncRun.STATUS_RUNNING, "/tmp/20260404_ST_ZKSH.xml.zip")])

        preruseny = RuianSyncRun.objects.get(data_valid_to=self.DEN, error=tasks.ERROR_PRERUSENY_BEH)
        self.assertEqual(preruseny.status, RuianSyncRun.STATUS_FAILED)
        self.assertIsNotNone(preruseny.finished_at)
        self.assertFalse(
            RuianSyncRun.objects.filter(status=RuianSyncRun.STATUS_RUNNING).exists(),
            "po běhu nesmí zůstat žádný řádek running",
        )

    def test_opakovani_se_zapise_do_poznamky(self):
        """
        Opakování dne po selhání je informace, ne varování.

        Zapíše se do ``note``, aby ve výpisu běhů nevyvolalo ⚠.
        """
        self._spust([(RuianSyncRun.STATUS_FAILED, "/tmp/20260404_ST_ZKSH.xml.zip")])

        opakovany = RuianSyncRun.objects.filter(data_valid_to=self.DEN).order_by("-pk").first()
        self.assertEqual(opakovany.note, tasks.NOTE_OPAKOVANI_PO_SELHANI)
        self.assertEqual(opakovany.warnings, "")


class SouhrnVarovaniTests(SimpleTestCase):
    """
    Testy souhrnu varování z logu do auditu běhu.

    Varování z parseru, stahování a přepočtu se logují bez vazby na běh.
    :class:`SberVarovani` je zachytí a do ``warnings`` zapíše jeden řádek za
    druh události, aby byla vidět v administraci a tabulku nezaplavila.
    """

    def _sber(self, zaloguj, warnings=""):
        """
        Spustí sběr, zaloguje události a vrátí zapsané řádky.

        :param zaloguj: Funkce, která během sběru loguje.
        :param warnings: Výchozí obsah ``run.warnings``.
        :return: Seznam řádků předaných do ``_append_run_warning``.
        """
        run = RuianSyncRun(warnings=warnings)
        zapsano = []
        sber = souhrn_varovani.SberVarovani(run).start()
        try:
            zaloguj()
        finally:
            with mock.patch.object(syncer, "_append_run_warning", lambda r, radek: zapsano.append(radek)):
                sber.zapis()
        return zapsano

    def test_sledovana_udalost_se_shrne(self):
        """Opakovaná událost dá jediný řádek s počtem, příklady a klíčem události."""
        log = logging.getLogger("heslar.ruian_sync.reassign")

        def zaloguj():
            for ident in ("C-1", "C-2", "C-3"):
                log.warning("heslar.ruian_sync.reassign.reassign_projekt.no_geometry", extra={"ident_cely": ident})

        radky = self._sber(zaloguj)

        self.assertEqual(len(radky), 1)
        self.assertIn("Projekt bez geometrie", radky[0])
        self.assertIn("3×", radky[0])
        self.assertIn("C-1, C-2, C-3", radky[0])
        self.assertIn("[heslar.ruian_sync.reassign.reassign_projekt.no_geometry]", radky[0])

    def test_varovani_zapsana_syncerem_se_nezdvoji(self):
        """
        Události, které syncer zapisuje do ``warnings`` sám, se nesbírají.

        Prefix ``_delete_katastr.reassign_`` zachytí chyby Fedory při přesunu
        záznamů, ale ne ``_delete_katastr.restricted``.
        """
        log = logging.getLogger("heslar.ruian_sync.syncer")

        def zaloguj():
            log.error("heslar.ruian_sync.syncer._delete_katastr.restricted", extra={"kod": 1})
            log.error("heslar.ruian_sync.syncer._delete_katastr.reassign_az_fedora_error", extra={"ident_cely": "C-9"})

        radky = self._sber(zaloguj)

        self.assertEqual(len(radky), 1)
        self.assertIn("reassign_az_fedora_error", radky[0])

    def test_nesledovana_a_debug_udalost_se_ignoruje(self):
        """Debug zprávy ani nesledované události souhrn nevytvoří."""
        log = logging.getLogger("heslar.ruian_sync.syncer")

        def zaloguj():
            log.debug("heslar.ruian_sync.syncer._log_hranice_change_if_significant.significant")
            log.warning("heslar.ruian_sync.syncer.neco_jineho")

        self.assertEqual(self._sber(zaloguj), [])

    def test_jine_vlakno_se_nezapocita(self):
        """Varování z jiného vlákna téhož procesu do auditu běhu nepatří."""
        log = logging.getLogger("heslar.ruian_sync.syncer")

        def zaloguj():
            vlakno = threading.Thread(
                target=lambda: log.warning("heslar.ruian_sync.syncer._upsert_okres.precislovani", extra={"kod": 5})
            )
            vlakno.start()
            vlakno.join()

        self.assertEqual(self._sber(zaloguj), [])

    def test_stejny_radek_se_neopakuje(self):
        """Opakovaný pokus o tentýž den nepřipíše identický řádek znovu."""
        log = logging.getLogger("heslar.ruian_sync.vfr_download")

        def zaloguj():
            log.warning("heslar.ruian_sync.vfr_download.download_change_file.atom_failed", extra={"day": "2026-10-06"})

        prvni = self._sber(zaloguj)
        druhy = self._sber(zaloguj, warnings=prvni[0])

        self.assertEqual(len(prvni), 1)
        self.assertEqual(druhy, [])

    def test_fallback_centroidu_neni_chyba_vypoctu(self):
        """Dopočítaný centroid z fallbacku má vlastní řádek, oddělený od chyb výpočtu."""
        log = logging.getLogger("heslar.ruian_sync.shp_importer")

        def zaloguj():
            log.warning("heslar.ruian_sync.shp_importer._centroid_wkt.fallback_used", extra={"kod": 1})
            log.warning("heslar.ruian_sync.shp_importer._centroid_wkt.error", extra={"kod": 2})

        radky = self._sber(zaloguj)

        self.assertEqual(len(radky), 2)
        self.assertIn("použit centroid polygonu: 1×", radky[0])
        self.assertIn("Nepodařilo se spočítat centroid: 1×", radky[1])

    def test_selhani_zapisu_nevyhodi_vyjimku(self):
        """
        Selhaný zápis souhrnu jen zaloguje chybu.

        Volá se z ``finally`` – výjimka by přebila skutečnou chybu běhu nebo
        přeskočila uložení úspěšného stavu.
        """
        log = logging.getLogger("heslar.ruian_sync.syncer")
        sber = souhrn_varovani.SberVarovani(RuianSyncRun(warnings="")).start()
        log.warning("heslar.ruian_sync.syncer._upsert_okres.precislovani", extra={"kod": 5})

        def selze(run, radek):
            raise RuntimeError("spojení ztraceno")

        with mock.patch.object(syncer, "_append_run_warning", selze), self.assertLogs(
            "heslar.ruian_sync.souhrn_varovani", level="ERROR"
        ):
            self.assertEqual(sber.zapis(), ())

    def test_handler_se_po_zapisu_odpoji(self):
        """Po zápisu nesmí na loggerech zůstat handler sběru."""
        self._sber(lambda: None)

        for jmeno in souhrn_varovani.LOGGERY:
            self.assertFalse(
                [h for h in logging.getLogger(jmeno).handlers if isinstance(h, souhrn_varovani._Handler)],
                jmeno,
            )


@_BEZ_CACHEOPS
class VarovaniBehuTests(TestCase):
    """
    Testy oddělení varování od informativních poznámek běhu.

    Sloupec ⚠ ve výpisu běhů dřív hlídal ``note``, a tak se objevoval i u
    úspěšného dne bez změn s poznámkou ``no_changes (404)``. Varování proto
    mají vlastní pole ``warnings`` a ⚠ reaguje jen na ně.
    """

    def _run(self, **pole):
        """
        Založí audit záznam běhu.

        :param pole: Hodnoty polí ``note``/``warnings``.
        :return: Uložená instance :class:`RuianSyncRun`.
        """
        return RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_DELTA,
            source="file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_CRON,
            data_valid_to=datetime.date(2026, 10, 6),
            variant="ZKSH",
            status=RuianSyncRun.STATUS_SUCCESS,
            **pole,
        )

    def _sloupec(self, run):
        """
        Vrátí obsah sloupce ⚠ pro daný běh.

        :param run: Instance :class:`RuianSyncRun`.
        :return: HTML buňky sloupce.
        """
        from django.contrib.admin.sites import site
        from heslar.admin import RuianSyncRunAdmin

        return RuianSyncRunAdmin(RuianSyncRun, site).warnings_flag(run)

    def test_informativni_poznamka_varovani_nevyvola(self):
        """Úspěšný den bez změn (``no_changes (404)``) nemá ⚠."""
        self.assertEqual(self._sloupec(self._run(note="no_changes (404)")), "")

    def test_varovani_ukaze_pocet_a_text(self):
        """Sloupec ukáže počet varování a jejich text v tooltipu."""
        bunka = self._sloupec(self._run(warnings="Díra v pokrytí\nKatastr 1 nelze smazat"))

        self.assertIn("⚠ 2", bunka)
        self.assertIn('title="Díra v pokrytí', bunka)

    def test_zapis_varovani_nemeni_poznamku(self):
        """Varování ze synceru jde do ``warnings``, informativní ``note`` zůstane."""
        run = self._run(note="uzsz=UZSZ.xml.zip")

        syncer._append_run_warning(run, "První")
        syncer._append_run_warning(run, "Druhé")
        run.refresh_from_db()

        self.assertEqual(run.warnings, "První\nDruhé")
        self.assertEqual(run.note, "uzsz=UZSZ.xml.zip")

    def test_migrace_presune_jen_varovani(self):
        """
        Datová migrace přesune do ``warnings`` jen varování.

        Informativní řádky (404 poznámky, soubor ÚZSZ) zůstanou v ``note``.
        """
        import importlib

        migrace = importlib.import_module("heslar.migrations.0016_ruiansyncrun_warnings")
        jen_info = self._run(note="no_changes (404)")
        opakovany = self._run(note="opakovani_po_selhani")
        smisene = self._run(note="uzsz=UZSZ.xml.zip\nTopologická kontrola: 1 děr v pokrytí")

        migrace.presun_varovani(django_apps, None)
        jen_info.refresh_from_db()
        opakovany.refresh_from_db()
        smisene.refresh_from_db()

        self.assertEqual((jen_info.note, jen_info.warnings), ("no_changes (404)", ""))
        self.assertEqual((opakovany.note, opakovany.warnings), ("opakovani_po_selhani", ""))
        self.assertEqual(
            (smisene.note, smisene.warnings), ("uzsz=UZSZ.xml.zip", "Topologická kontrola: 1 děr v pokrytí")
        )


class KlasifikacePoznamekMigraceTests(SimpleTestCase):
    """
    Testy, které řádky ``note`` migrace 0016 nechá jako informativní.

    Informativní řádek přesunutý do ``warnings`` by vyvolal ⚠ za normální
    stav – i po návratu migrace a jejím opětovném nasazení.
    """

    def setUp(self):
        """Načte migraci (název modulu začíná číslicí, běžný import nejde)."""
        import importlib

        self.migrace = importlib.import_module("heslar.migrations.0016_ruiansyncrun_warnings")

    def test_informativni_poznamky_cronu(self):
        """Všechny poznámky, které cron a plný sync zapisují do ``note``, jsou informativní."""
        for poznamka in (
            "no_changes (404)",
            "not_published_yet (404)",
            tasks.NOTE_404_NEPOTVRZENO,
            tasks.NOTE_OPAKOVANI_PO_SELHANI,
            "uzsz=UZSZ.xml.zip",
        ):
            with self.subTest(poznamka=poznamka):
                self.assertTrue(self.migrace._je_informativni(poznamka))

    def test_varovani_neni_informativni(self):
        """Text zapsaný dřív přes ``_append_run_note`` je varování."""
        self.assertFalse(self.migrace._je_informativni("Topologická kontrola: 1 děr v pokrytí"))


@_BEZ_CACHEOPS
class UnieKatastruTests(TestCase):
    """
    Testy kontroly pokrytí sjednocením (:func:`syncer._zkontroluj_unii_pokryti`).

    Pokrytí tvoří mřížka 3 × 3 sousedících katastrů. Levý sloupec patří do
    jednoho okresu, zbytek do druhého, takže vady na rozhraní sloupců prochází
    oběma stupni sjednocení – uvnitř okresu i mezi okresy.

    Dotaz sjednocuje celou tabulku, proto se reálná data, která testovací
    databáze může obsahovat, na dobu testu skryjí nahrazením ``hranice``
    prázdným multipolygonem (sloupec je NOT NULL; prázdná geometrie do
    sjednocení nic nepřispěje) – vrátí se s rollbackem transakce testu.
    """

    STRANA = 1000.0
    X0 = -600000.0
    Y0 = -1100000.0

    def setUp(self):
        """Skryje existující hranice a připraví dva okresy pro mřížku."""
        RuianKatastr.objects.update(hranice=MultiPolygon(srid=5514))
        kraj, self.okres_levy, _ = _vytvor_ruian_data(0, prefix=950000)
        self.okres_pravy = RuianOkres.objects.create(
            nazev="Testovací okres 950002",
            kraj=kraj,
            spz="T96",
            kod=950002,
            nazev_en="Test district 950002",
        )
        self.run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_DELTA,
            source="file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_CRON,
            data_valid_to=datetime.date(2026, 10, 6),
            variant="ZKSH",
        )

    def _mrizka(self, *, vynechat=(), uprava=None):
        """
        Uloží mřížku 3 × 3 katastrů.

        :param vynechat: Pozice ``(sloupec, radek)``, kde katastr nebude.
        :param uprava: Volitelná funkce ``(sloupec, radek, x0, y0, x1, y1)``
            vracející upravené souřadnice obdélníku – slouží k vyrobení vady.
        """
        katastry = []
        for sloupec in range(3):
            for radek in range(3):
                if (sloupec, radek) in vynechat:
                    continue
                x0 = self.X0 + sloupec * self.STRANA
                y0 = self.Y0 + radek * self.STRANA
                x1, y1 = x0 + self.STRANA, y0 + self.STRANA
                if uprava is not None:
                    x0, y0, x1, y1 = uprava(sloupec, radek, x0, y0, x1, y1)
                ctverec = Polygon(((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)), srid=5514)
                kod = 950100 + sloupec * 10 + radek
                katastry.append(
                    RuianKatastr(
                        okres=self.okres_levy if sloupec == 0 else self.okres_pravy,
                        nazev=f"Testovací KÚ {kod}",
                        kod=kod,
                        definicni_bod=Point((x0 + x1) / 2, (y0 + y1) / 2, srid=5514),
                        hranice=MultiPolygon(ctverec, srid=5514),
                    )
                )
        RuianKatastr.objects.bulk_create(katastry)

    def test_ciste_pokryti_projde(self):
        """Souvislé pokrytí bez děr a překryvů není podezřelé."""
        self._mrizka()

        self.assertFalse(syncer._zkontroluj_unii_pokryti(self.run))
        self.assertEqual(self.run.warnings, "")

    def test_dira_se_odhali(self):
        """
        Chybějící prostřední katastr nechá v pokrytí díru.

        Díra sousedí s oběma okresy, takže se musí projevit až ve druhém
        stupni sjednocení.
        """
        self._mrizka(vynechat={(1, 1)})

        self.assertTrue(syncer._zkontroluj_unii_pokryti(self.run))
        self.assertIn("1 děr v pokrytí", self.run.warnings)

    def test_prekryv_mezi_okresy_se_odhali(self):
        """
        Katastr přesahující o 50 m do sousedního okresu je podezřelý.

        GEOS může překryv buď změřit (součet ploch převýší plochu sjednocení),
        nebo sjednocení odmítnout výjimkou – obojí kontrola hlásí jako nález.
        """

        def presah(sloupec, radek, x0, y0, x1, y1):
            if (sloupec, radek) == (0, 1):
                x1 += 50
            return x0, y0, x1, y1

        self._mrizka(uprava=presah)

        self.assertTrue(syncer._zkontroluj_unii_pokryti(self.run))

    def test_selhani_dotazu_nezablokuje_transakci(self):
        """
        Chyba databáze je nález a díky savepointu nechá spojení použitelné.

        Bez savepointu by uvnitř transakce další dotaz spadl na
        „current transaction is aborted“.
        """
        self._mrizka()

        with mock.patch.object(syncer, "_SQL_UNIE_POKRYTI", "SELECT 1 / 0"):
            self.assertTrue(syncer._zkontroluj_unii_pokryti(self.run))

        self.assertIn("Sjednocení pokrytí selhalo", self.run.warnings)
        self.assertEqual(RuianKatastr.objects.filter(okres=self.okres_pravy).count(), 6)


@_BEZ_CACHEOPS
class OpakovaniReassignuTests(TestCase):
    """
    Testy, že opakovaný den znovu spustí přepočet navázaných záznamů.

    Předchozí pokus mohl hranice zapsat a přepočet nedokončit. Při opakování
    jsou hranice v DB stejné jako v souboru, takže by je upsert nevyhodnotil
    jako změněné a přepočet by se už nikdy nedoběhl.
    """

    KOD = 990001

    def _spust(self, *, vynutit_metadata, hranice_wkt):
        """
        Aplikuje jednu událost katastru, jehož data se proti DB nezměnila.

        :param vynutit_metadata: Příznak opakování dne předávaný syncerem.
        :param hranice_wkt: Hranice v DTO, nebo ``None`` pro událost bez hranice.
        :return: Množina kódů katastrů určených k přepočtu.
        """
        run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_DELTA,
            source="file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_CRON,
            data_valid_to=datetime.date(2026, 10, 4),
            variant="ZKSH",
        )
        udalost = RuianChangeEvent(
            level=LEVEL_KATASTR,
            event_type=EVENT_UPSERT,
            kod=self.KOD,
            payload=RuianKatastrDTO(kod=self.KOD, nazev="x", okres_kod=1, hranice_wkt=hranice_wkt),
        )
        with mock.patch.object(syncer, "_upsert_katastr", return_value=(False, False)), mock.patch.object(
            syncer, "_check_katastry_topology"
        ), mock.patch.object(syncer, "_soucet_plochy_katastru", return_value=None):
            return syncer._apply_changes([udalost], run, vynutit_metadata=vynutit_metadata)

    def test_bezny_beh_neprepocitava_nezmenene(self):
        """Za běžného běhu se katastr se shodnou hranicí nepřepočítává."""
        self.assertEqual(self._spust(vynutit_metadata=False, hranice_wkt="MULTIPOLYGON(((0 0,1 0,1 1,0 0)))"), set())

    def test_opakovani_prepocita_katastr_s_hranici(self):
        """Při opakování dne se přepočet zopakuje i pro nezměněnou hranici."""
        self.assertEqual(
            self._spust(vynutit_metadata=True, hranice_wkt="MULTIPOLYGON(((0 0,1 0,1 1,0 0)))"), {self.KOD}
        )

    def test_opakovani_bez_hranice_neprepocitava(self):
        """Událost bez hranice (např. jen přejmenování) přepočet nespouští ani při opakování."""
        self.assertEqual(self._spust(vynutit_metadata=True, hranice_wkt=None), set())


@_BEZ_CACHEOPS
class GeometrieZdrojeTests(TestCase):
    """
    Testy topologické kontroly zdroje před destruktivním diffem.

    Kontrola počtů propustí vstup, který má všechny jednotky, ale poškozenou
    geometrii. Součet ploch a validita polygonů to zachytí ještě před tím, než
    se do databáze cokoli zapíše – na rozdíl od
    :func:`~heslar.ruian_sync.syncer._check_katastry_topology`, která ze své
    podstaty běží až po zápisu a sync nezastavuje.
    """

    def setUp(self):
        """Vytvoří katastry se známou plochou (čtverce 900 × 900 m)."""
        _, self.okres, self.katastry = _vytvor_ruian_data(4, prefix=950000)

    def _stav(self, meritko=1.0, nevalidni=0):
        """
        Sestaví plný stav odvozený od vytvořených katastrů.

        :param meritko: Násobek délky strany čtverce; ``1.0`` = shodné s DB.
        :param nevalidni: Kolik polygonů nahradit sebeprotínajícím se tvarem.
        :return: Instance :class:`RuianFullState`.
        """
        dtos = []
        for i, katastr in enumerate(self.katastry):
            if i < nevalidni:
                # Přesýpací hodiny – prsten protíná sám sebe.
                wkt = "MULTIPOLYGON(((0 0, 10 10, 10 0, 0 10, 0 0)))"
            else:
                strana = 900 * meritko
                x0 = -700000.0 - i * 1000
                y0 = -1000000.0
                wkt = (
                    f"MULTIPOLYGON((({x0} {y0}, {x0 + strana} {y0}, "
                    f"{x0 + strana} {y0 + strana}, {x0} {y0 + strana}, {x0} {y0})))"
                )
            dtos.append(
                RuianKatastrDTO(kod=katastr.kod, nazev=katastr.nazev, okres_kod=self.okres.kod, hranice_wkt=wkt)
            )
        return RuianFullState(kraje=[], okresy=[], katastry=dtos)

    def test_shodna_geometrie_projde(self):
        """Zdroj shodný s databází nemá co hlásit."""
        self.assertEqual(syncer._zkontroluj_geometrii_zdroje(self._stav(), len(self.katastry)), [])

    def test_scvrkle_hranice_se_zachyti(self):
        """Zmenšené hranice srazí součet ploch pod práh odchylky."""
        problemy = syncer._zkontroluj_geometrii_zdroje(self._stav(meritko=0.9), len(self.katastry))

        self.assertEqual(len(problemy), 1)
        self.assertIn("plocha", problemy[0])

    def test_nafouknute_hranice_se_zachyti(self):
        """Kontrola je oboustranná – hrubý překryv součet ploch nafoukne."""
        problemy = syncer._zkontroluj_geometrii_zdroje(self._stav(meritko=1.1), len(self.katastry))

        self.assertEqual(len(problemy), 1)
        self.assertIn("plocha", problemy[0])

    def test_nevalidni_polygon_se_zachyti(self):
        """Sebeprotínající se prsten je vada vstupu, ne běžný stav."""
        problemy = syncer._zkontroluj_geometrii_zdroje(self._stav(nevalidni=1), len(self.katastry))

        self.assertTrue(any("nevalidních" in p for p in problemy), problemy)

    def test_prvni_import_plochu_neporovnava(self):
        """Do prázdné databáze není proti čemu součet ploch porovnávat."""
        self.assertEqual(syncer._zkontroluj_geometrii_zdroje(self._stav(meritko=0.5), 0), [])

    def test_kontrola_bezi_pred_zapisem(self):
        """
        Vadná geometrie zastaví běh dřív, než se smaže jediný katastr.

        Tohle je jádro připomínky: dosud se stejný stav jen zapsal a teprve
        potom se o něm zalogovalo.
        """
        run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_FULL,
            source="shp",
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            data_valid_to=datetime.date(2026, 6, 6),
            variant="ZKSH",
        )
        pred = RuianKatastr.objects.count()

        with self.assertRaises(syncer.RuianNeuplnyZdrojError):
            syncer._apply_full_state(self._stav(meritko=0.5), run)

        self.assertEqual(RuianKatastr.objects.count(), pred, "nesmělo dojít k žádnému zápisu")


@_BEZ_CACHEOPS
class CommitVSignaluTests(TestCase):
    """
    Testy záznamů, které Fedora transakci uzavírají samy v ``on_commit``.

    Projekty mají ``close_active_transaction_when_finished = True``, takže
    jejich ``post_save`` signál registruje ``transaction.on_commit`` callback
    a ten transakci commitne. Callback se ale spustí až při commitu obalující
    ``transaction.atomic()``. Kdyby ji uzavřel i blok
    :func:`~heslar.ruian_sync.reassign._db_a_fedora`, přišel by druhý commit
    a Fedora ho odmítne chybou „has already been committed“.

    Regrese na plný sync z 8. 9. 2026, kde takhle selhalo šest projektů.

    Testuje se **kontrakt bloku**, tedy jestli transakci uzavírá, nebo ne.
    Samotné spuštění callbacku nasimulovat nejde: v ``TestCase`` se
    ``on_commit`` nikdy nespustí (testovací transakce se vrací) a
    ``TransactionTestCase`` by vyprázdnil sdílenou testovací databázi.
    """

    def _projed(self, commit_v_signalu, vyhodit=None):
        """
        Projede blok tak, jak to dělá reassign projektu.

        :param commit_v_signalu: Hodnota stejnojmenného parametru bloku.
        :param vyhodit: Výjimka vyhozená uvnitř bloku, nebo ``None``.
        :return: Dvojice ``(fake transakce, zachycená výjimka nebo None)``.
        """
        fake = _FakeFedoraTransakce()
        chyba = None
        try:
            with mock.patch.object(reassign_mod, "FedoraTransaction", lambda: fake):
                with reassign_mod._db_a_fedora("P-TEST", commit_v_signalu=commit_v_signalu):
                    if vyhodit is not None:
                        raise vyhodit
        except Exception as exc:  # noqa: BLE001 – test zkoumá i typ chyby
            chyba = exc
        return fake, chyba

    def test_s_priznakem_blok_transakci_neuzavira(self):
        """
        S příznakem nechá blok transakci otevřenou pro callback ze signálu.

        Tohle je jádro opravy – dřív ji blok uzavřel sám a callback pak narazil
        na „has already been committed“.
        """
        fake, chyba = self._projed(commit_v_signalu=True)

        self.assertIsNone(chyba)
        self.assertEqual(
            fake.status,
            reassign_mod.FedoraTransactionStatus.ACTIVE,
            "blok nesmí commitovat – transakci uzavře až callback ze signálu",
        )

    def test_bez_priznaku_blok_transakci_uzavre(self):
        """Bez příznaku commit patří bloku – tak fungují AZ a SN."""
        fake, chyba = self._projed(commit_v_signalu=False)

        self.assertIsNone(chyba)
        self.assertEqual(fake.status, reassign_mod.FedoraTransactionStatus.COMMITTED)

    def test_druhy_commit_by_fedora_odmitla(self):
        """
        Kontrola, že náhrada Fedory dvojitý commit opravdu odhalí.

        Bez toho by test výše prošel i s rozbitým kódem.
        """
        fake = _FakeFedoraTransakce()
        fake.mark_transaction_as_closed()

        with self.assertRaises(RuntimeError) as chyceno:
            fake.mark_transaction_as_closed()

        self.assertIn("already been committed", str(chyceno.exception))

    def test_chyba_uvnitr_bloku_vraci_obe_strany(self):
        """
        I s příznakem musí výjimka uvnitř bloku odvolat Fedoru i databázi.

        Callback ze signálu se v takovém případě vůbec nespustí, takže tu
        žádný rozpad nevzniká a nic se jako rozpad nehlásí.
        """
        with self.assertNoLogs(reassign_mod.logger, level=logging.ERROR):
            fake, chyba = self._projed(commit_v_signalu=True, vyhodit=ValueError("zápis selhal"))

        self.assertIsInstance(chyba, ValueError)
        self.assertTrue(fake.rollbacknuta)
        self.assertEqual(fake.status, reassign_mod.FedoraTransactionStatus.ABORTED)


@_BEZ_CACHEOPS
class UbytekPokrytiTests(TestCase):
    """
    Testy hlášení úbytku pokrytí podle režimu běhu a výsledku sjednocení.

    Pokles součtu ploch sám o sobě nerozliší díru od plošné výměny hranic.
    U delty se proto hlásí ``ERROR`` vždy (planý poplach je levnější než
    přehlédnutá díra), u plného synchu jen tehdy, když sjednocení opravdu
    našlo anomálii – jinak by poplach zazněl při každém plném synchu.

    Regrese na plný sync z 9. 9. 2026: pokles 10,35 km² při 7004 přepsaných
    katastrech, přitom sjednocení nenašlo jedinou díru ani překryv.
    """

    UBYTEK = 10_353_866.0

    def _run(self, mode):
        """
        Vytvoří audit záznam daného režimu.

        :param mode: ``RuianSyncRun.MODE_FULL`` nebo ``MODE_DELTA``.
        :return: Uložená instance :class:`RuianSyncRun`.
        """
        return RuianSyncRun.objects.create(
            mode=mode,
            source="shp" if mode == RuianSyncRun.MODE_FULL else "file_vfr",
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            data_valid_to=datetime.date(2026, 9, 9),
            variant="ZKSH",
        )

    def _ohlas(self, mode, podezrele):
        """
        Zavolá hlášení a vrátí úroveň, hlášku a poznámku z auditu.

        :param mode: Režim běhu.
        :param podezrele: Co vrátilo sjednocení.
        :return: Trojice ``(uroven, hlaska, note)``.
        """
        run = self._run(mode)
        with self.assertLogs(syncer.logger, level=logging.WARNING) as zachyt:
            syncer._ohlas_ubytek_pokryti(run, self.UBYTEK, podezrele=podezrele)
        run.refresh_from_db()
        uroven, _, hlaska = zachyt.output[0].partition(":")
        return uroven, hlaska, run.warnings or ""

    def test_full_bez_anomalie_je_jen_varovani(self):
        """Plošná výměna hranic při plném synchu není chyba."""
        uroven, hlaska, note = self._ohlas(RuianSyncRun.MODE_FULL, podezrele=False)

        self.assertEqual(uroven, "WARNING")
        self.assertIn("ubytek_bez_anomalie", hlaska)
        self.assertIn("nenašlo díru ani překryv", note)
        self.assertNotIn("pravděpodobně vznikla díra", note)

    def test_full_s_anomalii_je_chyba(self):
        """Když sjednocení našlo díru, mírnější hlášení by zakrylo vadu."""
        uroven, hlaska, note = self._ohlas(RuianSyncRun.MODE_FULL, podezrele=True)

        self.assertEqual(uroven, "ERROR")
        self.assertIn("pravděpodobně vznikla díra", note)

    def test_delta_je_prisna_i_bez_anomalie(self):
        """
        U denní změny se hlásí chyba i při čistém sjednocení.

        Delta mění hrstku katastrů, takže pokles nad prahem je podezřelý vždy.
        """
        uroven, hlaska, note = self._ohlas(RuianSyncRun.MODE_DELTA, podezrele=False)

        self.assertEqual(uroven, "ERROR")
        self.assertIn("pravděpodobně vznikla díra", note)

    def test_pokryti_beze_zmeny_nic_nehlasi(self):
        """Bez úbytku nad prahem se nevrací nic k hlášení."""
        run = self._run(RuianSyncRun.MODE_FULL)
        plocha = syncer._soucet_plochy_katastru()

        self.assertIsNone(syncer._zkontroluj_pokryti(run, plocha))

    def test_bez_vychoziho_stavu_se_kontrola_preskoci(self):
        """Bez plochy před syncem není s čím porovnávat."""
        self.assertIsNone(syncer._zkontroluj_pokryti(self._run(RuianSyncRun.MODE_FULL), None))


@_BEZ_CACHEOPS
class SouladUrovniTests(TestCase):
    """
    Testy porovnání ploch katastrů, okresů a krajů na závěr syncu.

    Každá úroveň má polygony z jiného souboru RÚIAN, ale popisují totéž území,
    takže se jejich součty musí shodovat. Po plném synchu z 9. 9. 2026 daly
    všechny tři 78 866 842 064,610 m² – rozdíl 0,000 m².

    Testy si stavějí vlastní úrovně, aby nezávisely na obsahu databáze:
    jeden kraj a jeden okres o ploše dvou katastrů.
    """

    def setUp(self):
        """Vytvoří dva katastry a k nim odpovídající okres a kraj."""
        self.run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_FULL,
            source="shp",
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            data_valid_to=datetime.date(2026, 9, 9),
            variant="ZKSH",
        )
        RuianKatastr.objects.all().delete()
        RuianOkres.objects.all().delete()
        RuianKraj.objects.all().delete()
        self.kraj, self.okres, self.katastry = _vytvor_ruian_data(2, prefix=970000)

    def _nastav_hranice_urovni(self, meritko_okresu=1.0, meritko_kraje=1.0):
        """
        Přiřadí okresu a kraji hranici o ploše obou katastrů, volitelně zvětšenou.

        :param meritko_okresu: Násobek plochy u okresu.
        :param meritko_kraje: Násobek plochy u kraje.
        """
        for objekt, meritko in ((self.okres, meritko_okresu), (self.kraj, meritko_kraje)):
            polygony = []
            for i in range(len(self.katastry)):
                strana = 900 * meritko
                x0 = -700000.0 - i * 1000
                y0 = -1000000.0
                polygony.append(
                    Polygon(
                        ((x0, y0), (x0 + strana, y0), (x0 + strana, y0 + strana), (x0, y0 + strana), (x0, y0)),
                        srid=5514,
                    )
                )
            objekt.hranice = MultiPolygon(*polygony, srid=5514)
            objekt.suppress_signal = True
            objekt.save()

    def test_shodne_plochy_projdou(self):
        """Když všechny tři úrovně pokrývají totéž, nic se nehlásí."""
        self._nastav_hranice_urovni()

        with self.assertNoLogs(syncer.logger, level=logging.WARNING):
            syncer._zkontroluj_soulad_urovni(self.run)

        self.run.refresh_from_db()
        self.assertEqual(self.run.warnings or "", "")

    def test_rozejity_okres_se_ohlasi(self):
        """
        Okres o jiné ploše než jeho katastry znamená nesoulad úrovní.

        Typicky když změnový soubor přinese posun hranice katastru na okraji
        okresu, ale odpovídající polygon okresu už ne.
        """
        self._nastav_hranice_urovni(meritko_okresu=1.5)

        with self.assertLogs(syncer.logger, level=logging.ERROR) as zachyt:
            syncer._zkontroluj_soulad_urovni(self.run)

        self.assertTrue(any("nesoulad" in radek for radek in zachyt.output), zachyt.output)
        self.run.refresh_from_db()
        self.assertIn("okresů", self.run.warnings or "")

    def test_hlasi_se_kazda_rozejita_uroven(self):
        """Rozejdou-li se obě nadřazené úrovně, musí být v poznámce obě."""
        self._nastav_hranice_urovni(meritko_okresu=1.5, meritko_kraje=0.5)

        with self.assertLogs(syncer.logger, level=logging.ERROR):
            syncer._zkontroluj_soulad_urovni(self.run)

        self.run.refresh_from_db()
        self.assertIn("okresů", self.run.warnings or "")
        self.assertIn("krajů", self.run.warnings or "")

    def test_chybejici_geometrie_je_chyba(self):
        """
        Okres či kraj bez vyplněné hranice je vada, ne důvod ke přeskočení.

        Přesně tenhle stav měla databáze před prvním plným syncem ze SHP –
        okresy i kraje tam byly, ale bez polygonů. Bez geometrie nejde spočítat
        pokrytí ani prostorově dohledat nadřazený prvek, takže v databázi
        zůstat nesmí.
        """
        with self.assertLogs(syncer.logger, level=logging.ERROR) as zachyt:
            syncer._zkontroluj_soulad_urovni(self.run)

        self.assertTrue(any("chybi_geometrie" in radek for radek in zachyt.output), zachyt.output)
        self.run.refresh_from_db()
        self.assertIn("nemá vyplněnou hranici", self.run.warnings or "")

    def test_pri_chybejici_geometrii_se_plochy_neporovnavaji(self):
        """
        U úrovně bez geometrie nemá porovnání ploch smysl.

        Rozdíl by jen opisoval chybějící prvky a zdvojoval hlášení, takže se
        hlásí pouze chybějící geometrie.
        """
        with self.assertLogs(syncer.logger, level=logging.ERROR) as zachyt:
            syncer._zkontroluj_soulad_urovni(self.run)

        self.assertFalse(any("nesoulad" in radek for radek in zachyt.output), zachyt.output)

    def test_castecne_vyplnena_uroven_je_chyba(self):
        """Stačí jediný okres bez hranice – kontrola nesmí projít."""
        self._nastav_hranice_urovni()
        druhy = RuianOkres.objects.create(
            nazev="Okres bez hranice",
            kraj=self.kraj,
            spz="TZZ",
            kod=979999,
            nazev_en="District without boundary",
        )
        self.addCleanup(druhy.delete)

        with self.assertLogs(syncer.logger, level=logging.ERROR) as zachyt:
            syncer._zkontroluj_soulad_urovni(self.run)

        self.assertTrue(any("chybi_geometrie" in radek for radek in zachyt.output), zachyt.output)


class KandidatiBezJtskTests(SimpleTestCase):
    """
    Testy podmínky na ``geom_sjtsk`` v dotazech na kandidáty (N1).

    Sloupec je nullable a ``_prefer_sjtsk`` existuje právě proto, aby se
    u starších záznamů použil ``geom`` ve 4326. Kdyby podmínka platila pro celý
    dotaz, vypadl by z kandidátů záznam, který na změněný katastr ukazuje cizím
    klíčem – a cílený reassign je jediná automatická cesta, jak se přepočítá.
    """

    def test_fk_vetev_nevyzaduje_zrovna_jtsk(self):
        """
        Cizí klíč musí vybrat kandidáta i bez vyplněného ``geom_sjtsk``.

        Sloupec je nullable a ``_prefer_sjtsk`` existuje právě proto, aby se
        u starších záznamů použil ``geom`` ve 4326.
        """
        for sql in (syncer._SQL_PROJEKT_CANDIDATES, syncer._SQL_SN_CANDIDATES):
            self.assertIn("geom IS NOT NULL AND NOT ST_IsEmpty(", sql)

    def test_fk_vetev_vyzaduje_nejakou_geometrii(self):
        """
        Záznam bez geometrie kandidátem být nemá.

        Přepočet mu nemá z čeho spočítat bod, skončil by na ``no_geometry`` –
        a takových projektů je zhruba polovina, takže by každá změna hranic
        vygenerovala tisíce hlášek o práci, která nemohla dopadnout jinak.
        """
        for sql in (syncer._SQL_PROJEKT_CANDIDATES, syncer._SQL_SN_CANDIDATES):
            self.assertEqual(sql.count("NOT ST_IsEmpty("), 2, sql)

    def test_prostorova_vetev_geometrii_vyzaduje(self):
        """Prostorový intersect bez JTSK geometrie provést nejde."""
        for sql in (syncer._SQL_PROJEKT_CANDIDATES, syncer._SQL_SN_CANDIDATES):
            self.assertIn("geom_sjtsk IS NOT NULL AND ST_Intersects", sql)


class ReprezentativniBodTests(SimpleTestCase):
    """
    Testy sdíleného SQL výrazu pro reprezentativní bod PIANu (B3).

    Výraz byl opsaný ve dvou modulech; kdyby se rozešly, vycházel by hlavní
    katastr u téhož PIANu jinak podle toho, kterou cestou se počítá.
    """

    def test_vsechny_tri_vetve(self):
        """Linie, plocha i ostatní typy mají vlastní větev."""
        vyraz = reprezentativni_bod_sql("x.geom")

        self.assertIn("ST_LineInterpolatePoint(x.geom, 0.5)", vyraz)
        self.assertIn("ST_PointOnSurface(x.geom)", vyraz)
        self.assertIn("ST_Centroid(x.geom)", vyraz)

    def test_sloupec_se_propise_vsude(self):
        """Výraz se skládá kolem předaného sloupce, ne kolem pevného jména."""
        vyraz = reprezentativni_bod_sql("dp.pian_geom")

        self.assertNotIn("geom_sjtsk", vyraz)
        self.assertEqual(vyraz.count("dp.pian_geom"), 5)


#: Funkce příkazu ``aktualizuj_ruian_shp`` vracející dnešní datum (nahrazuje se v testech).
_DNES_PRIKAZU = "heslar.management.commands.aktualizuj_ruian_shp._dnes"

#: Modul příkazu ``aktualizuj_ruian_shp`` pro nahrazování jeho importů v testech.
_PRIKAZ = "heslar.management.commands.aktualizuj_ruian_shp"


def _ctverec_wkt(x0, y0, strana, *, pocatek=0):
    """
    Vrátí čtverec jako WKT MULTIPOLYGON v záporné EPSG:5514.

    :param x0: Kladné X levého dolního rohu (posun od základního bodu).
    :param y0: Kladné Y levého dolního rohu (posun od základního bodu).
    :param strana: Délka strany v metrech.
    :param pocatek: Index vrcholu, kterým prstenec začíná – tutéž hranici
        tak jde zapsat různě, jako ji zapisují VFR a SHP.
    :return: WKT čtverce.
    """
    body = _ctverec(-700000 - x0, -1100000 - y0, -strana)[:-1]
    body = body[pocatek:] + body[:pocatek]
    body.append(body[0])
    return "MULTIPOLYGON(((" + ", ".join(f"{x} {y}" for x, y in body) + ")))"


def _udalost_okresu(kod, wkt):
    """
    Vrátí událost změnového souboru s novou hranicí okresu.

    :param kod: Kód okresu.
    :param wkt: Nová hranice jako WKT.
    :return: :class:`RuianChangeEvent` typu ``upsert``.
    """
    return RuianChangeEvent(
        level=LEVEL_OKRES,
        event_type=EVENT_UPSERT,
        kod=kod,
        payload=RuianOkresDTO(kod=kod, nazev=f"Okres {kod}", kraj_kod=116, hranice_wkt=wkt),
    )


def _udalost_kraje(kod, wkt):
    """
    Vrátí událost změnového souboru s novou hranicí kraje.

    :param kod: Kód kraje.
    :param wkt: Nová hranice jako WKT, nebo ``None``.
    :return: :class:`RuianChangeEvent` typu ``upsert``.
    """
    return RuianChangeEvent(
        level=LEVEL_KRAJ,
        event_type=EVENT_UPSERT,
        kod=kod,
        payload=RuianKrajDTO(kod=kod, nazev=f"Kraj {kod}", hranice_wkt=wkt),
    )


def _udalost_hranice(kod, wkt):
    """
    Vrátí událost změnového souboru s novou hranicí katastru.

    :param kod: Kód katastru.
    :param wkt: Nová hranice jako WKT.
    :return: :class:`RuianChangeEvent` typu ``upsert``.
    """
    return RuianChangeEvent(
        level=LEVEL_KATASTR,
        event_type=EVENT_UPSERT,
        kod=kod,
        payload=RuianKatastrDTO(kod=kod, nazev=f"KÚ {kod}", okres_kod=1, hranice_wkt=wkt),
    )


class DatumSnapshotuTests(SimpleTestCase):
    """
    Testy křížové kontroly ``--valid-to`` proti názvu ÚZSZ souboru (N10).

    ``valid_to`` se ukládá jako kotva a cron od ní pokračuje dál; pozdější
    hodnota než snapshot tiše přeskočí denní změny a hlídač stáří dat mlčí,
    protože kotva vypadá čerstvě.
    """

    def setUp(self):
        """Připraví instanci příkazu bez spouštění."""
        import io

        from heslar.management.commands.aktualizuj_ruian_shp import Command

        self.vystup = io.StringIO()
        self.command = Command(stdout=self.vystup)
        # Pevné „dnes“ kousek po datech v testech, ať je retence změnových
        # souborů nevyřadí s plynoucím časem. Testy retence si ho přenastaví.
        self.dnes = datetime.date(2026, 9, 1)
        patcher = mock.patch(_DNES_PRIKAZU, return_value=self.dnes)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _shp_zip(self, *casy):
        """
        Vytvoří dočasný ``1.zip`` s vrstvami vygenerovanými v daných časech.

        :param casy: Časy souborů ``.shp`` jako n-tice ``(rok, mesic, den, hod, min, s)``.
        :return: Cesta k archivu (smaže se po testu).
        """
        from pathlib import Path

        adresar = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, adresar, ignore_errors=True)
        cesta = Path(adresar) / "1.zip"
        with zipfile.ZipFile(cesta, "w") as zf:
            zf.writestr(zipfile.ZipInfo("1/", date_time=max(casy)), "")
            for poradi, cas in enumerate(casy):
                zf.writestr(zipfile.ZipInfo(f"1/VRSTVA{poradi}_P.shp", date_time=cas), b"x")
                zf.writestr(zipfile.ZipInfo(f"1/VRSTVA{poradi}_P.dbf", date_time=(2030, 1, 1, 0, 0, 0)), b"x")
        return cesta

    def test_datum_vygenerovani_z_nejstarsi_vrstvy(self):
        """Datum SHP se bere z nejstarší vrstvy ``.shp``, ne z adresáře ani ``.dbf``."""
        # Vrstvy z různých dnů (generování přes půlnoc) a nejstarší až druhá
        # v pořadí – projde jen ``min``, ne ``max`` ani první vrstva.
        cesta = self._shp_zip((2026, 11, 11, 0, 2, 6), (2026, 11, 10, 23, 58, 14))

        self.assertEqual(self.command._datum_vygenerovani_shp(cesta), datetime.date(2026, 11, 10))

    def test_valid_to_pozdejsi_nez_den_vygenerovani_se_odmitne(self):
        """
        Kotva po dni vygenerování SHP se odmítne – pozdější změny archiv obsahovat nemůže.

        Platí i pro kotvu zadanou s ``--bez-overeni-obsahu``, kde se obsah
        neporovnává.
        """
        from django.core.management.base import CommandError

        cesta = self._shp_zip((2026, 8, 13, 20, 27, 14))
        with self.assertRaises(CommandError) as chyceno:
            self.command._zkontroluj_valid_to(cesta, Path("/d/20260731_ST_UZSZ.xml.zip"), datetime.date(2026, 8, 14))

        self.assertIn("pozdější než den, kdy ČÚZK archiv vygeneroval", str(chyceno.exception))

    def test_valid_to_v_den_vygenerovani_projde(self):
        """
        Den vygenerování SHP je přípustná kotva.

        Archivy z 10. 11. a 9. 12. 2026 obsahovaly i změnový soubor téhož dne;
        jestli ho obsahuje konkrétní archiv, rozhoduje určení kotvy podle obsahu.
        """
        cesta = self._shp_zip((2026, 8, 13, 20, 27, 14))
        self.command._zkontroluj_valid_to(cesta, Path("/d/20260731_ST_UZSZ.xml.zip"), datetime.date(2026, 8, 13))

    def test_rucni_valid_to_mimo_retenci_se_odmitne(self):
        """
        I ručně zadaná kotva mimo retenci změnových souborů se odmítne – u ZIP i u adresáře.

        Plný sync ze starého archivu se starou kotvou by jinak kotvu vrátil do
        dnů, které ČÚZK už nenabízí, a denní sync by nenavázal.
        """
        from django.core.management.base import CommandError

        uzsz = Path("/d/20260731_ST_UZSZ.xml.zip")
        adresar = Path(tempfile.gettempdir())
        with mock.patch(_DNES_PRIKAZU, return_value=datetime.date(2026, 11, 20)):
            # Kotva 19. 8. → první den 20. 8. je starý 92 dnů, ČÚZK ho ještě nabízí.
            self.command._zkontroluj_valid_to(adresar, uzsz, datetime.date(2026, 8, 19))
            # Kotva 18. 8. → první den 19. 8. je starý 93 dnů, už není.
            for shp in (self._shp_zip((2026, 8, 20, 20, 27, 14)), adresar):
                with self.subTest(shp=shp), self.assertRaises(CommandError) as chyceno:
                    self.command._zkontroluj_valid_to(shp, uzsz, datetime.date(2026, 8, 18))
                self.assertIn("mimo retenci", str(chyceno.exception))

    def test_bez_valid_to_se_pouzije_kotva_podle_obsahu(self):
        """Bez ``--valid-to`` je kotvou den určený podle obsahu SHP."""
        self.assertEqual(self.command._vyber_kotvu(None, datetime.date(2026, 12, 9)), datetime.date(2026, 12, 9))
        self.assertIn("Podle obsahu SHP bude kotva 2026-12-09", self.vystup.getvalue())

    def test_drivejsi_zadana_kotva_ma_prednost(self):
        """Ručně zadaná kotva stejná nebo dřívější než určená se použije – dny navíc cron jen zopakuje."""
        for zadana in (datetime.date(2026, 10, 2), datetime.date(2026, 9, 30)):
            with self.subTest(zadana=zadana):
                self.assertEqual(self.command._vyber_kotvu(zadana, datetime.date(2026, 10, 2)), zadana)
        self.assertIn(
            "Použije se zadaná kotva 2026-09-30 (podle obsahu SHP by byla 2026-10-02)", self.vystup.getvalue()
        )

    def test_pozdejsi_zadana_kotva_se_odmitne(self):
        """
        Ručně zadaná kotva pozdější než stav podle obsahu SHP se odmítne.

        Přesně tahle chyba rozbila test: archiv vygenerovaný 12. 10. 2026
        obsahoval změny jen do 2. 10., kotva 11. 10. přeskočila změny z 5.–10. 10.
        """
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError) as chyceno:
            self.command._vyber_kotvu(datetime.date(2026, 10, 11), datetime.date(2026, 10, 2))

        self.assertIn("obsahuje změny jen do 2026-10-02", str(chyceno.exception))

    def test_neplatny_format_valid_to_se_odmitne(self):
        """Hodnota mimo ``YYYY-MM-DD`` se odmítne, nezadaná hodnota ne."""
        from django.core.management.base import CommandError

        self.assertIsNone(self.command._parsuj_valid_to(None))
        self.assertEqual(self.command._parsuj_valid_to("2026-10-01"), datetime.date(2026, 10, 1))
        # Prázdná hodnota (např. nenastavená proměnná shellu) se nebere jako nezadaná.
        for hodnota in ("12.10.2026", ""):
            with self.subTest(hodnota=hodnota), self.assertRaises(CommandError):
                self.command._parsuj_valid_to(hodnota)

    def test_kotva_podle_obsahu_stahuje_od_dne_vygenerovani(self):
        """
        Ověření stahuje změnové soubory od dne vygenerování zpět a vrátí den, jehož změny SHP obsahuje.

        Den vygenerování má změnu, kterou SHP neobsahuje, předchozí den
        změnu obsaženou – kotvou je předchozí den.
        """
        from heslar.ruian_sync.kotva_shp import PrvekShp

        stazene = []

        def stahni(den, adresar):
            stazene.append(den)
            return adresar / f"{den:%Y%m%d}.zip"

        def udalosti(cesta):
            if cesta.name.startswith("20261209"):
                return [_udalost_hranice(1, _ctverec_wkt(0, 0, 9))]
            return [_udalost_hranice(2, _ctverec_wkt(100, 0, 10))]

        source = mock.Mock()
        source.prvky_shp.side_effect = lambda level, kody: {
            k: PrvekShp(nazev=f"KÚ {k}", nadrazeny_kod=1, hranice_wkt=v)
            for k, v in {1: _ctverec_wkt(0, 0, 10), 2: _ctverec_wkt(100, 0, 10)}.items()
            if k in kody
        }
        with mock.patch(f"{_PRIKAZ}.download_change_file", side_effect=stahni), mock.patch(
            f"{_PRIKAZ}.parse_changes", side_effect=udalosti
        ), mock.patch(_DNES_PRIKAZU, return_value=datetime.date(2026, 12, 11)):
            kotva = self.command._urci_kotvu_podle_obsahu(source, datetime.date(2026, 12, 9))

        self.assertEqual(kotva, datetime.date(2026, 12, 8))
        # Stáhne se celé okno od dne vygenerování zpět.
        self.assertEqual(stazene[:2], [datetime.date(2026, 12, 9), datetime.date(2026, 12, 8)])
        self.assertEqual(len(stazene), 21)
        self.assertIn("2026-12-09: v SHP 0, chybí 1 (např. KÚ 1)", self.vystup.getvalue())
        # Indexy vrstev SHP se po hledání uvolní, plný import je nepotřebuje.
        source.uvolni_prvky_shp.assert_called_once()

    def test_kotva_podle_obsahu_bez_dukazu_se_odmitne(self):
        """Když SHP neobsahuje změny žádného dne v okně, sync se odmítne – kotvu nejde ověřit."""
        from django.core.management.base import CommandError

        with mock.patch(f"{_PRIKAZ}.download_change_file", return_value=None), self.assertRaises(
            CommandError
        ) as chyceno:
            self.command._urci_kotvu_podle_obsahu(mock.Mock(), datetime.date(2026, 8, 31))

        self.assertIn("SHP neobsahuje změny krajů, okresů a katastrů ze žádného dne", str(chyceno.exception))

    def test_selhani_stahovani_radi_rucni_kotvu(self):
        """Selhání stažení změnového souboru skončí chybou s radou na ``--bez-overeni-obsahu``."""
        from django.core.management.base import CommandError

        with mock.patch(f"{_PRIKAZ}.download_change_file", side_effect=OSError("spojení odmítnuto")), self.assertRaises(
            CommandError
        ) as chyceno:
            self.command._urci_kotvu_podle_obsahu(mock.Mock(), datetime.date(2026, 8, 31))

        self.assertIn("--bez-overeni-obsahu", str(chyceno.exception))

    def test_zmenovy_soubor_se_po_pruchodu_smaze(self):
        """Ověření kotvy drží na disku jen právě zpracovávaný změnový soubor – po průchodu ho smaže."""
        from heslar.management.commands.aktualizuj_ruian_shp import _udalosti_a_smaz

        adresar = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, adresar, ignore_errors=True)
        soubor = adresar / "20261209_ST_ZKSH.xml.zip"
        soubor.write_bytes(b"x")

        with mock.patch(f"{_PRIKAZ}.parse_changes", return_value=iter(["a", "b"])):
            udalosti = _udalosti_a_smaz(soubor)
            self.assertTrue(soubor.exists())
            self.assertEqual(list(udalosti), ["a", "b"])

        self.assertFalse(soubor.exists())

    def test_kotva_se_urcuje_az_pod_zamkem(self):
        """
        Bez zámku synchronizace se kotva neurčuje – nic se nestahuje ani nerozbaluje.

        Určení kotvy čte vrstvy SHP rozbalované do sdíleného adresáře vedle
        archivu; dva souběžné příkazy by si je jinak přepisovaly.
        """
        from django.core.management import call_command
        from django.core.management.base import CommandError

        @contextlib.contextmanager
        def zamek_obsazen():
            yield False

        adresar = Path(tempfile.gettempdir())
        with mock.patch(f"{_PRIKAZ}.ShpUzszSource"), mock.patch(
            f"{_PRIKAZ}.ruian_sync_lock", zamek_obsazen
        ), mock.patch(f"{_PRIKAZ}.download_change_file") as stahovani, self.assertRaises(CommandError):
            call_command("aktualizuj_ruian_shp", shp=str(adresar), uzsz=str(adresar))

        stahovani.assert_not_called()

    def test_neplatne_valid_to_se_odmitne_pred_stahovanim(self):
        """
        Budoucí ``--valid-to`` nebo kotva mimo retenci se odmítne dřív, než se cokoli stáhne.

        Chyba stahování (nedostupné ČÚZK) by jinak zakryla správný důvod odmítnutí.
        """
        from django.core.management import call_command
        from django.core.management.base import CommandError

        @contextlib.contextmanager
        def zamek_ziskan():
            yield True

        adresar = Path(tempfile.gettempdir())
        for valid_to, duvod in (("2026-09-02", "leží v budoucnosti"), ("2026-05-01", "mimo retenci")):
            with self.subTest(valid_to=valid_to), mock.patch(f"{_PRIKAZ}.ShpUzszSource"), mock.patch(
                f"{_PRIKAZ}.ruian_sync_lock", zamek_ziskan
            ), mock.patch(f"{_PRIKAZ}.download_change_file") as stahovani, self.assertRaises(CommandError) as chyceno:
                call_command("aktualizuj_ruian_shp", shp=str(adresar), uzsz=str(adresar), valid_to=valid_to)

            self.assertIn(duvod, str(chyceno.exception))
            stahovani.assert_not_called()

    def test_vadny_zmenovy_soubor_skonci_chybou_prikazu(self):
        """Chyba parseru při ověření kotvy skončí srozumitelnou ``CommandError``, ne tracebackem."""
        from django.core.management.base import CommandError

        def vadny_parser(cesta):
            raise zipfile.BadZipFile("File is not a zip file")
            yield  # pragma: no cover – generátor jako parse_changes

        source = mock.Mock()
        with mock.patch(
            f"{_PRIKAZ}.download_change_file", side_effect=lambda den, adresar: adresar / "x.zip"
        ), mock.patch(f"{_PRIKAZ}.parse_changes", side_effect=vadny_parser), self.assertRaises(CommandError) as chyceno:
            self.command._urci_kotvu_podle_obsahu(source, datetime.date(2026, 8, 31))

        self.assertIn("Ověření stavu SHP selhalo", str(chyceno.exception))
        source.uvolni_prvky_shp.assert_called_once()

    def test_bez_overeni_obsahu_nestahuje_a_kontroluje_kotvu(self):
        """
        S ``--bez-overeni-obsahu`` se nic nestahuje, kotva se ale zkontroluje proti ZIP i retenci.

        Platná kotva projde až do plného synchu; kotva po dni vygenerování
        archivu nebo mimo retenci se odmítne dřív, než se sync spustí.
        """
        from django.core.management import call_command
        from django.core.management.base import CommandError

        @contextlib.contextmanager
        def zamek_ziskan():
            yield True

        archiv = self._shp_zip((2026, 8, 13, 20, 27, 14))
        uzsz = Path(tempfile.gettempdir())
        for valid_to, duvod in (
            ("2026-08-13", None),
            ("2026-08-14", "pozdější než den, kdy ČÚZK archiv vygeneroval"),
            ("2026-05-01", "mimo retenci"),
        ):
            with self.subTest(valid_to=valid_to), mock.patch(f"{_PRIKAZ}.ShpUzszSource"), mock.patch(
                f"{_PRIKAZ}.ruian_sync_lock", zamek_ziskan
            ), mock.patch(f"{_PRIKAZ}.download_change_file") as stahovani, mock.patch.object(
                type(self.command), "_proved_sync"
            ) as sync:
                if duvod is None:
                    call_command(
                        "aktualizuj_ruian_shp",
                        shp=str(archiv),
                        uzsz=str(uzsz),
                        valid_to=valid_to,
                        bez_overeni_obsahu=True,
                        stdout=self.vystup,
                    )
                    self.assertEqual(sync.call_args.args[-1], datetime.date(2026, 8, 13))
                else:
                    with self.assertRaises(CommandError) as chyceno:
                        call_command(
                            "aktualizuj_ruian_shp",
                            shp=str(archiv),
                            uzsz=str(uzsz),
                            valid_to=valid_to,
                            bez_overeni_obsahu=True,
                            stdout=self.vystup,
                        )
                    self.assertIn(duvod, str(chyceno.exception))
                    sync.assert_not_called()
                stahovani.assert_not_called()

    def test_bez_overeni_obsahu_vyzaduje_valid_to(self):
        """``--bez-overeni-obsahu`` bez ``--valid-to`` se odmítne dřív, než se otevřou vstupy."""
        from django.core.management import call_command
        from django.core.management.base import CommandError

        adresar = Path(tempfile.gettempdir())
        with self.assertRaises(CommandError) as chyceno:
            call_command("aktualizuj_ruian_shp", shp=str(adresar), uzsz=str(adresar), bez_overeni_obsahu=True)

        self.assertIn("vyžaduje --valid-to", str(chyceno.exception))

    def test_datum_se_vycte_z_nazvu(self):
        """Očekávaný tvar ``YYYYMMDD_ST_UZSZ.xml.zip``."""
        from pathlib import Path

        self.assertEqual(
            self.command._datum_snapshotu(Path("/data/20260731_ST_UZSZ.xml.zip")),
            datetime.date(2026, 7, 31),
        )

    def test_nerozpoznany_nazev_vraci_none(self):
        """Ručně přejmenovaný soubor se nemá o co opřít."""
        from pathlib import Path

        self.assertIsNone(self.command._datum_snapshotu(Path("/data/uzsz.xml.zip")))

    def test_valid_to_v_budoucnosti_se_odmitne(self):
        """
        Stav, který ještě neexistuje, nemohl být stažen.

        Kotva by přeskočila všechny dny až k zadanému datu a protože by
        vypadala čerstvě, nespustil by se ani hlídač stáří dat.
        """
        from pathlib import Path

        from django.core.management.base import CommandError

        zitra = self.dnes + datetime.timedelta(days=1)
        with self.assertRaises(CommandError) as chyceno:
            self.command._zkontroluj_valid_to(Path("/d/neni_zip"), Path("/d/20260731_ST_UZSZ.xml.zip"), zitra)

        self.assertIn("leží v budoucnosti", str(chyceno.exception))

    def test_starsi_uzsz_nez_valid_to_je_v_poradku(self):
        """
        ÚZSZ starší než ``--valid-to`` je běžný provoz, ne chyba.

        Polygony nese nedatované ``1.zip`` (stejná URL vrací aktuální stav),
        zatímco ÚZSZ s definičními body vychází řidčeji – kombinace ÚZSZ
        z 31. 7. a dat platných k 13. 8. je tedy správná. Kontrolu proti
        datu SHP tu nahrazuje cesta, která není ZIP.
        """
        from pathlib import Path

        self.command._zkontroluj_valid_to(
            Path("/d/neni_zip"), Path("/d/20260731_ST_UZSZ.xml.zip"), datetime.date(2026, 8, 13)
        )

    def test_shodne_valid_to_projde(self):
        """Datum shodné s vydáním ÚZSZ je také správné použití."""
        from pathlib import Path

        self.command._zkontroluj_valid_to(
            Path("/d/neni_zip"), Path("/d/20260731_ST_UZSZ.xml.zip"), datetime.date(2026, 7, 31)
        )


class KotvaPodleObsahuShpTests(SimpleTestCase):
    """
    Testy určení kotvy plného synchu podle obsahu SHP (:mod:`heslar.ruian_sync.kotva_shp`).

    Z času souborů v ``1.zip`` stav dat poznat nejde: archiv vygenerovaný
    12. 10. 2026 obsahoval změny jen do 2. 10., archivy z 10. 11. a 9. 12.
    i změny téhož dne. Kotva se proto hledá porovnáním SHP se změnovými soubory.
    """

    def _urci(self, dny, shp, posledni_den=datetime.date(2026, 10, 12), okno_dnu=21, okresy=None, kraje=None):
        """
        Spustí :func:`urci_kotvu` nad připravenými změnovými soubory a stavem SHP.

        :param dny: Den → seznam událostí; den, který chybí, nemá změnový soubor.
        :param shp: Kód katastru → WKT hranice v SHP (název a okres jako
            u :func:`_udalost_hranice`), nebo rovnou :class:`PrvekShp`.
        :param posledni_den: Den, od kterého se hledá zpět.
        :param okno_dnu: Kolik dní nejvýš prohlédnout.
        :param okresy: Kód okresu → :class:`PrvekShp` ve vrstvě okresů.
        :param kraje: Kód kraje → :class:`PrvekShp` ve vrstvě krajů.
        :return: Výsledek :class:`UrceniKotvy`.
        """
        from heslar.ruian_sync.kotva_shp import PrvekShp, urci_kotvu

        vrstvy = {
            LEVEL_KATASTR: {
                k: v if isinstance(v, PrvekShp) else PrvekShp(nazev=f"KÚ {k}", nadrazeny_kod=1, hranice_wkt=v)
                for k, v in shp.items()
            },
            LEVEL_OKRES: okresy or {},
            LEVEL_KRAJ: kraje or {},
        }
        return urci_kotvu(
            posledni_den,
            dny.get,
            lambda level, kody: {k: vrstvy.get(level, {})[k] for k in kody if k in vrstvy.get(level, {})},
            okno_dnu=okno_dnu,
        )

    def test_shp_pozadu_kotvou_je_posledni_obsazeny_den(self):
        """
        Archiv pozadu za časem vygenerování: kotvou je poslední den, jehož změny obsahuje.

        Odpovídá archivu z 12. 10. 2026 – změny z 5. 10. a pozdější v něm
        nejsou, z 2. 10. ano. Dny bez souboru (víkend) kotvou nejsou.
        """
        d = datetime.date
        dny = {
            d(2026, 10, 12): [_udalost_hranice(1, _ctverec_wkt(0, 0, 11))],
            d(2026, 10, 5): [_udalost_hranice(2, _ctverec_wkt(100, 0, 11))],
            d(2026, 10, 2): [_udalost_hranice(3, _ctverec_wkt(200, 0, 10))],
            d(2026, 10, 1): [_udalost_hranice(4, _ctverec_wkt(300, 0, 10))],
        }
        shp = {k: _ctverec_wkt(100 * (k - 1), 0, 10) for k in (1, 2, 3, 4)}

        urceni = self._urci(dny, shp)

        self.assertEqual(urceni.kotva, d(2026, 10, 2))
        self.assertEqual([x.den for x in urceni.dny if x.chybi], [d(2026, 10, 12), d(2026, 10, 5)])
        # Prohlédne se celé okno – i dny před kotvou.
        self.assertEqual(len(urceni.dny), 21)
        self.assertEqual(urceni.dny[-1].den, d(2026, 9, 22))

    def test_shp_s_dnem_vygenerovani_je_kotvou_ten_den(self):
        """Archiv obsahující i změny dne vygenerování (10. 11. a 9. 12. 2026) má kotvu v ten den."""
        den = datetime.date(2026, 12, 9)
        dny = {den: [_udalost_hranice(1, _ctverec_wkt(0, 0, 10, pocatek=2))]}

        urceni = self._urci(dny, {1: _ctverec_wkt(0, 0, 10)}, posledni_den=den)

        self.assertEqual(urceni.kotva, den)

    def test_udalosti_se_projdou_jednim_pruchodem(self):
        """Události dne stačí jako generátor – parser je dodává proudem a nic se nehromadí."""
        den = datetime.date(2026, 12, 9)
        udalosti = (u for u in [_udalost_hranice(1, _ctverec_wkt(0, 0, 10))])

        urceni = self._urci({den: udalosti}, {1: _ctverec_wkt(0, 0, 10)}, posledni_den=den, okno_dnu=1)

        self.assertEqual(urceni.kotva, den)

    def test_katastr_zmeneny_pozdeji_se_v_drivejsim_dni_neposuzuje(self):
        """
        Stav katastru v SHP určuje jeho nejpozdější změna, dřívější se neposuzuje.

        Katastr 1 se změnil 2. 10. a znovu 6. 10.; SHP má verzi z 2. 10. Den
        6. 10. proto chybí, ale 2. 10. se katastr 1 už nepočítá ani jako
        chybějící (SHP ho má), ani jako důkaz – důkazem je katastr 2.
        """
        d = datetime.date
        verze_2_10 = _ctverec_wkt(0, 0, 10)
        dny = {
            d(2026, 10, 6): [_udalost_hranice(1, _ctverec_wkt(0, 0, 12))],
            d(2026, 10, 2): [_udalost_hranice(1, verze_2_10), _udalost_hranice(2, _ctverec_wkt(100, 0, 10))],
        }
        shp = {1: verze_2_10, 2: _ctverec_wkt(100, 0, 10)}

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 6))

        self.assertEqual(urceni.kotva, d(2026, 10, 2))
        self.assertEqual(next(x for x in urceni.dny if x.den == d(2026, 10, 2)).obsazeno, 1)

    def test_den_jen_s_pozdeji_zmenenymi_katastry_neni_dukaz(self):
        """Den, ve kterém se posuzovat nemá co, kotvou není – hledá se dál zpět."""
        d = datetime.date
        dny = {
            d(2026, 10, 6): [_udalost_hranice(1, _ctverec_wkt(0, 0, 12))],
            d(2026, 10, 5): [_udalost_hranice(1, _ctverec_wkt(0, 0, 10))],
            d(2026, 10, 2): [_udalost_hranice(2, _ctverec_wkt(100, 0, 10))],
        }
        shp = {1: _ctverec_wkt(0, 0, 12), 2: _ctverec_wkt(100, 0, 10)}

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 6))

        self.assertEqual(urceni.kotva, d(2026, 10, 6))
        dny[d(2026, 10, 6)] = [_udalost_hranice(1, _ctverec_wkt(0, 0, 13))]
        self.assertEqual(self._urci(dny, shp, posledni_den=d(2026, 10, 6)).kotva, d(2026, 10, 2))

    def test_den_s_castecne_obsazenymi_zmenami_neni_dukaz(self):
        """Den, jehož změny SHP obsahuje jen zčásti, kotvou není – opakovat ho je bezpečné."""
        d = datetime.date
        dny = {
            d(2026, 10, 6): [
                _udalost_hranice(1, _ctverec_wkt(0, 0, 10)),
                _udalost_hranice(2, _ctverec_wkt(100, 0, 11)),
            ],
            d(2026, 10, 5): [_udalost_hranice(3, _ctverec_wkt(200, 0, 10))],
        }
        shp = {k: _ctverec_wkt(100 * (k - 1), 0, 10) for k in (1, 2, 3)}

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 6))

        self.assertEqual(urceni.kotva, d(2026, 10, 5))
        self.assertEqual((urceni.dny[0].obsazeno, urceni.dny[0].chybi), (1, [(LEVEL_KATASTR, 2)]))

    def test_zmena_okresu_se_overuje_podle_atributu(self):
        """
        Změna okresu, jejíž název nebo kraj SHP nemá, den blokuje; hranice okresu se neporovnává.

        Kotva je globální, takže den se změnou okresu mimo SHP by se už nikdy
        neaplikoval. Hranice okresů a krajů ale SHP kreslí jinak než VFR
        i pro týž stav (0,01–3 m²), proto se při shodných atributech bere
        změna jako neprůkazná a den dokládají katastry.
        """
        from heslar.ruian_sync.kotva_shp import PrvekShp

        d = datetime.date
        dny = {
            d(2026, 10, 6): [
                _udalost_hranice(1, _ctverec_wkt(0, 0, 10)),
                _udalost_okresu(3701, _ctverec_wkt(0, 0, 50)),
            ],
            d(2026, 10, 5): [_udalost_hranice(2, _ctverec_wkt(100, 0, 10))],
        }
        shp = {1: _ctverec_wkt(0, 0, 10), 2: _ctverec_wkt(100, 0, 10)}
        jiny_kraj = {3701: PrvekShp(nazev="Okres 3701", nadrazeny_kod=108, hranice_wkt=_ctverec_wkt(0, 0, 50))}
        jina_hranice = {3701: PrvekShp(nazev="Okres 3701", nadrazeny_kod=116, hranice_wkt=_ctverec_wkt(0, 0, 49))}

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 6), okresy=jiny_kraj)
        self.assertEqual(urceni.kotva, d(2026, 10, 5))
        self.assertEqual(urceni.dny[0].chybi, [(LEVEL_OKRES, 3701)])
        self.assertIn("okres 3701", urceni.popis())

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 6), okresy=jina_hranice)
        self.assertEqual(urceni.kotva, d(2026, 10, 6))
        self.assertEqual((urceni.dny[0].obsazeno, urceni.dny[0].neprukazne), (1, 1))

    def test_pozdejsi_nepouzitelna_zmena_neprebije_drivejsi(self):
        """
        Odmítnutou pozdější hranici, nebo takovou, kterou GEOS vůbec nenačte, denní sync nepoužije.

        Rozhoduje pak dřívější změna a musí se posoudit.

        Katastr 1 dostal 6. 10. novou hranici a 10. 10. hranici, kterou denní
        sync odmítne. Kdyby pozdější změna dřívější vyřadila, stal by se
        6. 10. (s jinou obsaženou změnou) kotvou a hranice z 6. 10., kterou
        SHP nemá, by se už nikdy nepoužila.
        """
        d = datetime.date
        odmitnuta = _udalost_hranice(1, None)
        odmitnuta.payload.hranice_odmitnuta = True
        for pozdejsi in (odmitnuta, _udalost_hranice(1, "není WKT")):
            with self.subTest(pozdejsi=pozdejsi.payload.hranice_wkt):
                dny = {
                    d(2026, 10, 10): [pozdejsi],
                    d(2026, 10, 6): [
                        _udalost_hranice(1, _ctverec_wkt(0, 0, 11)),
                        _udalost_hranice(2, _ctverec_wkt(100, 0, 10)),
                    ],
                    d(2026, 10, 2): [_udalost_hranice(3, _ctverec_wkt(200, 0, 10))],
                }
                shp = {k: _ctverec_wkt(100 * (k - 1), 0, 10) for k in (1, 2, 3)}

                urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 10))
                self.assertEqual(urceni.kotva, d(2026, 10, 2))
                self.assertEqual(urceni.dny[4].chybi, [(LEVEL_KATASTR, 1)])

                # SHP má hranici z 6. 10. – den 6. 10. je důkazem, kotvu drží jen odmítnutá změna z 10. 10.
                shp[1] = _ctverec_wkt(0, 0, 11)
                self.assertEqual(self._urci(dny, shp, posledni_den=d(2026, 10, 10)).kotva, d(2026, 10, 6))

    def test_zanik_neprebije_drivejsi_zmenu(self):
        """
        Zánik katastru nepřebije jeho dřívější změnu, v SHP ani mimo něj.

        Denní sync katastr bez hranice ruší jen při dostatečném pokrytí sousedy
        a zrušení blokované odkazy neprovede; když katastr ponechá, platí jeho
        dřívější hranice. Kdyby zánik z 10. 10. dřívější změnu z 6. 10.
        vyřadil, stal by se 6. 10. kotvou a jeho hranice by se ztratila.
        Katastr, který v SHP chybí, mohl vzniknout až po stavu SHP (6. 10.)
        – jeho vznik chybí a kotva musí ležet před ním.
        """
        d = datetime.date
        for pozdejsi in (
            _udalost_hranice(1, None),
            RuianChangeEvent(level=LEVEL_KATASTR, event_type=EVENT_DELETE, kod=1),
        ):
            with self.subTest(pozdejsi=pozdejsi.event_type):
                dny = {
                    d(2026, 10, 10): [pozdejsi],
                    d(2026, 10, 6): [
                        _udalost_hranice(1, _ctverec_wkt(0, 0, 11)),
                        _udalost_hranice(2, _ctverec_wkt(100, 0, 10)),
                    ],
                    d(2026, 10, 2): [_udalost_hranice(3, _ctverec_wkt(200, 0, 10))],
                }
                shp = {k: _ctverec_wkt(100 * (k - 1), 0, 10) for k in (1, 2, 3)}

                urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 10))
                self.assertEqual(urceni.kotva, d(2026, 10, 2))
                self.assertEqual(urceni.dny[4].chybi, [(LEVEL_KATASTR, 1)])

                # Katastr v SHP není: mohl vzniknout 6. 10. až po stavu SHP, takže 6. 10. chybí.
                del shp[1]
                urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 10))
                self.assertEqual(urceni.kotva, d(2026, 10, 2))
                self.assertEqual(urceni.dny[4].chybi, [(LEVEL_KATASTR, 1)])

    def test_odmitnuta_hranice_blokuje_den(self):
        """Odmítnutou hranici ověřit nejde – denní sync ponechá starou, SHP může mít novou."""
        den = datetime.date(2026, 11, 4)
        udalost = _udalost_hranice(1, None)
        udalost.payload.hranice_odmitnuta = True
        dny = {den: [udalost, _udalost_hranice(2, _ctverec_wkt(100, 0, 10))]}

        urceni = self._urci(dny, {1: _ctverec_wkt(0, 0, 10), 2: _ctverec_wkt(100, 0, 10)}, posledni_den=den, okno_dnu=1)

        self.assertIsNone(urceni.kotva)
        self.assertEqual(urceni.dny[0].chybi, [(LEVEL_KATASTR, 1)])

    def test_katastr_bez_hranice_je_kandidat_zruseni(self):
        """
        Upsert katastru bez hranice se posuzuje jako zrušení, ne vynechá.

        Denní sync takový katastr ruší (Nové Petrovice 4. 11. 2026). Když ho
        SHP pořád má, den důkazem není – nástupce s novou hranicí ho nepřebije.
        """
        den = datetime.date(2026, 11, 4)
        dny = {den: [_udalost_hranice(7, None), _udalost_hranice(2, _ctverec_wkt(100, 0, 10))]}
        nastupce = {2: _ctverec_wkt(100, 0, 10)}

        self.assertEqual(self._urci(dny, nastupce, posledni_den=den, okno_dnu=1).kotva, den)
        urceni = self._urci(dny, {**nastupce, 7: _ctverec_wkt(0, 0, 10)}, posledni_den=den, okno_dnu=1)
        self.assertIsNone(urceni.kotva)
        self.assertEqual(urceni.dny[0].chybi, [(LEVEL_KATASTR, 7)])

    def test_zanik_katastru(self):
        """
        Zánik katastru, který v SHP pořád je, chybí; zánik nepřítomného katastru je neprůkazný.

        Nepřítomnost v SHP je i stav před vznikem katastru, který vznikl až po
        stavu SHP, takže zánik sám den nedoloží. Prvek, jehož geometrii převést
        nejde, ve vrstvě je – plný sync ho načte, zánik tedy chybí.
        """
        from heslar.ruian_sync.kotva_shp import PrvekShp

        den = datetime.date(2026, 11, 4)
        dny = {den: [RuianChangeEvent(level=LEVEL_KATASTR, event_type=EVENT_DELETE, kod=7)]}
        bez_geometrie = PrvekShp(nazev="KÚ 7", nadrazeny_kod=1, hranice_wkt=None)

        urceni = self._urci(dny, {}, posledni_den=den, okno_dnu=1)
        self.assertIsNone(urceni.kotva)
        self.assertEqual((urceni.dny[0].neprukazne, urceni.dny[0].chybi), (1, []))
        for prvek in (_ctverec_wkt(0, 0, 10), bez_geometrie):
            with self.subTest(prvek=prvek):
                urceni = self._urci(dny, {7: prvek}, posledni_den=den, okno_dnu=1)
                self.assertIsNone(urceni.kotva)
                self.assertEqual(urceni.dny[0].chybi, [(LEVEL_KATASTR, 7)])

    def test_vznik_a_zanik_po_stavu_shp_den_nedolozi(self):
        """
        Katastr vzniklý i zaniklý až po stavu SHP v SHP chybí – zánik přesto den nedoloží.

        Bez toho by se den zániku stal kotvou a denní sync by přeskočil
        ostatní změny mezi stavem SHP a tímto dnem.
        """
        d = datetime.date
        dny = {
            d(2026, 10, 9): [RuianChangeEvent(level=LEVEL_KATASTR, event_type=EVENT_DELETE, kod=9)],
            d(2026, 10, 7): [_udalost_hranice(9, _ctverec_wkt(500, 0, 10))],
            d(2026, 10, 6): [_udalost_hranice(2, _ctverec_wkt(100, 0, 11))],
            d(2026, 10, 2): [_udalost_hranice(3, _ctverec_wkt(200, 0, 10))],
        }
        shp = {2: _ctverec_wkt(100, 0, 10), 3: _ctverec_wkt(200, 0, 10)}

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 9))

        self.assertEqual(urceni.kotva, d(2026, 10, 2))

    def test_zmena_beze_zmeny_porovnavaneho_stavu_kotvu_neposune(self):
        """
        Den, jehož změna porovnávaný stav nezměnila, sedí i na starší SHP – kotvu za chybějící den neposune.

        Katastr 1 dostal 9. 10. jen jiný definiční bod: hranice, název i okres
        zůstaly, takže SHP z 2. 10. se s ním shoduje. Změna z 6. 10. ale v SHP
        chybí, kotva proto musí ležet před 6. 10.
        """
        d = datetime.date
        dny = {
            d(2026, 10, 9): [_udalost_hranice(1, _ctverec_wkt(0, 0, 10))],
            d(2026, 10, 6): [_udalost_hranice(2, _ctverec_wkt(100, 0, 11))],
            d(2026, 10, 2): [_udalost_hranice(3, _ctverec_wkt(200, 0, 10))],
        }
        shp = {k: _ctverec_wkt(100 * (k - 1), 0, 10) for k in (1, 2, 3)}

        urceni = self._urci(dny, shp, posledni_den=d(2026, 10, 9))

        self.assertTrue(urceni.dny[0].je_dukaz)
        self.assertEqual(urceni.kotva, d(2026, 10, 2))
        self.assertIn("2026-10-02: v SHP 1, chybí 0  <- kotva", urceni.popis())

    def test_kraj_a_okres_samy_den_nedolozi(self):
        """
        Kraj nebo okres se shodnými atributy je neprůkazný – den bez katastru kotvou není.

        Platí i bez hranice: tu u krajů a okresů parser odmítnutou od chybějící
        neodliší, ale se SHP se jejich hranice stejně neporovnává.
        """
        from heslar.ruian_sync.kotva_shp import PrvekShp

        den = datetime.date(2026, 11, 4)
        for udalost, vrstvy in (
            (_udalost_okresu(3701, None), {"okresy": {3701: PrvekShp("Okres 3701", 116, _ctverec_wkt(0, 0, 50))}}),
            (_udalost_kraje(116, _ctverec_wkt(0, 0, 90)), {"kraje": {116: PrvekShp("Kraj 116", None, None)}}),
        ):
            with self.subTest(level=udalost.level):
                urceni = self._urci({den: [udalost]}, {}, posledni_den=den, okno_dnu=1, **vrstvy)
                self.assertIsNone(urceni.kotva)
                self.assertEqual((urceni.dny[0].neprukazne, urceni.dny[0].chybi), (1, []))

    def test_prejmenovani_kraje_chybejici_v_shp_blokuje_den(self):
        """Nový název kraje, který SHP ještě nemá, den blokuje i při shodě katastrů."""
        from heslar.ruian_sync.kotva_shp import PrvekShp

        den = datetime.date(2026, 12, 3)
        dny = {den: [_udalost_kraje(116, _ctverec_wkt(0, 0, 90)), _udalost_hranice(2, _ctverec_wkt(100, 0, 10))]}
        shp = {2: _ctverec_wkt(100, 0, 10)}

        for nazev, kotva in (("Kraj 116", den), ("Starý název", None)):
            with self.subTest(nazev=nazev):
                kraje = {116: PrvekShp(nazev=nazev, nadrazeny_kod=None, hranice_wkt=_ctverec_wkt(0, 0, 80))}
                self.assertEqual(self._urci(dny, shp, posledni_den=den, okno_dnu=1, kraje=kraje).kotva, kotva)

    def test_chybejici_nadrazeny_prvek_v_shp_je_neshoda(self):
        """Uvádí-li změna okres a SHP žádný nemá (chybějící nebo nulový atribut), změna chybí."""
        from heslar.ruian_sync.kotva_shp import PrvekShp

        den = datetime.date(2026, 11, 4)
        dny = {den: [_udalost_hranice(1, _ctverec_wkt(0, 0, 10))]}

        for nadrazeny in (None, 0):
            with self.subTest(nadrazeny=nadrazeny):
                prvek = PrvekShp(nazev="KÚ 1", nadrazeny_kod=nadrazeny, hranice_wkt=_ctverec_wkt(0, 0, 10))
                self.assertIsNone(self._urci(dny, {1: prvek}, posledni_den=den, okno_dnu=1).kotva)

    def test_nevalidni_geometrie_je_neshoda(self):
        """Geometrie, kterou GEOS nepřijme, je neshoda – určení kotvy kvůli ní nespadne."""
        from heslar.ruian_sync.kotva_shp import hranice_se_shoduji

        zaklad = _ctverec_wkt(0, 0, 10)
        for vadna in ("MULTIPOLYGON(((0 0, 1 1, 0 0)))", "MULTIPOLYGON(((0 0, nan 0, 1 1, 0 0)))", "není WKT"):
            with self.subTest(vadna=vadna):
                self.assertFalse(hranice_se_shoduji(vadna, zaklad))
                self.assertFalse(hranice_se_shoduji(zaklad, vadna))

    def test_zmena_nazvu_nebo_okresu_se_shodnou_hranici_neni_obsazena(self):
        """
        Shodná hranice nestačí – SHP musí mít i nový název a okres katastru.

        Přejmenování nebo převedení do jiného okresu beze změny hranice by
        jinak den doložilo, i když SHP drží starý stav.
        """
        from heslar.ruian_sync.kotva_shp import PrvekShp

        den = datetime.date(2026, 11, 4)
        dny = {den: [_udalost_hranice(1, _ctverec_wkt(0, 0, 10))]}
        hranice = _ctverec_wkt(0, 0, 10)

        for prvek in (
            PrvekShp(nazev="Starý název", nadrazeny_kod=1, hranice_wkt=hranice),
            PrvekShp(nazev="KÚ 1", nadrazeny_kod=2, hranice_wkt=hranice),
        ):
            with self.subTest(prvek=prvek):
                self.assertIsNone(self._urci(dny, {1: prvek}, posledni_den=den, okno_dnu=1).kotva)

    def test_neznamy_okres_v_delte_se_neporovnava(self):
        """Okres katastru, který změnový soubor neuvádí (obec mimo soubor), shodu neblokuje."""
        den = datetime.date(2026, 11, 4)
        udalost = _udalost_hranice(1, _ctverec_wkt(0, 0, 10))
        udalost.payload.okres_kod = 0
        dny = {den: [udalost]}

        self.assertEqual(self._urci(dny, {1: _ctverec_wkt(0, 0, 10)}, posledni_den=den, okno_dnu=1).kotva, den)

    def test_novy_katastr_chybejici_v_shp_neni_obsazen(self):
        """Katastr s hranicí z delty, který v SHP vůbec není, je změna, kterou SHP neobsahuje."""
        den = datetime.date(2026, 11, 4)
        dny = {den: [_udalost_hranice(8, _ctverec_wkt(0, 0, 10))]}

        urceni = self._urci(dny, {}, posledni_den=den, okno_dnu=1)

        self.assertIsNone(urceni.kotva)
        self.assertEqual(urceni.dny[0].chybi, [(LEVEL_KATASTR, 8)])

    def test_bez_souboru_v_okne_neni_kotva(self):
        """Bez jediného změnového souboru v okně kotvu nic nedokládá."""
        urceni = self._urci({}, {}, okno_dnu=3)

        self.assertIsNone(urceni.kotva)
        self.assertEqual(len(urceni.dny), 3)
        self.assertIn("změnový soubor neexistuje", urceni.popis())

    def test_shoda_hranic_nezavisi_na_zapisu(self):
        """Tutéž hranici zapsanou od jiného vrcholu nebo s šumem pod milimetr bere jako shodnou."""
        from heslar.ruian_sync.kotva_shp import hranice_se_shoduji

        zaklad = _ctverec_wkt(0, 0, 10)
        self.assertTrue(hranice_se_shoduji(zaklad, _ctverec_wkt(0, 0, 10, pocatek=3)))
        self.assertTrue(hranice_se_shoduji(zaklad, _ctverec_wkt(0.0004, 0, 10)))
        self.assertFalse(hranice_se_shoduji(zaklad, _ctverec_wkt(0, 0, 10.5)))
        # Posun o 1 cm na straně 10 m dává rozdíl 0,2 m² – skutečná změna.
        self.assertFalse(hranice_se_shoduji(zaklad, _ctverec_wkt(0.01, 0, 10)))

    def test_stejne_vrcholy_v_jinem_poradi_nejsou_shoda(self):
        """
        Tytéž vrcholy spojené v jiném pořadí ohraničují jinou plochu – nejsou shodná hranice.

        Případ z review: dva platné prstence z týchž pěti vrcholů, každý
        o ploše 75 m², se symetrickým rozdílem 50 m².
        """
        from heslar.ruian_sync.kotva_shp import hranice_se_shoduji

        def wkt(body):
            body = [(-700000 - x, -1100000 - y) for x, y in body] + [(-700000 - body[0][0], -1100000 - body[0][1])]
            return "MULTIPOLYGON(((" + ", ".join(f"{x} {y}" for x, y in body) + ")))"

        a = wkt([(0, 0), (10, 0), (10, 10), (5, 5), (0, 10)])
        b = wkt([(0, 0), (5, 5), (10, 0), (10, 10), (0, 10)])

        self.assertFalse(hranice_se_shoduji(a, b))


class PrvkyShpTests(SimpleTestCase):
    """
    Testy :meth:`ShpUzszSource.prvky_shp` – čtení stavu prvků pro ověření kotvy.

    Vrstva se nahrazuje jednoduchou náhradou ``DataSource``: atributy podle
    názvu, ``fid`` a geometrie s WKT v kladné EPSG:5514, jak ji dodává SHP.
    """

    class _Geom:
        """Náhrada geometrie GDAL s ``wkt``."""

        def __init__(self, wkt):
            """:param wkt: WKT v kladné EPSG:5514."""
            self.wkt = wkt

    class _Feat:
        """Náhrada prvku vrstvy s atributy, ``fid`` a geometrií."""

        def __init__(self, fid, atributy, wkt):
            """
            :param fid: Identifikátor prvku ve vrstvě.
            :param atributy: Atributy prvku podle názvu pole.
            :param wkt: WKT geometrie, nebo ``None`` pro prvek bez geometrie.
            """
            self.fid = fid
            self._atributy = atributy
            self.geom = None if wkt is None else PrvkyShpTests._Geom(wkt)

        def get(self, pole):
            """
            :param pole: Název pole.
            :return: Hodnota pole, nebo ``None``.
            """
            return self._atributy.get(pole)

    def _zdroj(self, vrstvy):
        """
        Vytvoří zdroj, jehož vrstvy vrací náhrada ``DataSource``.

        :param vrstvy: Název vrstvy (``KATUZE_P``…) → seznam prvků.
        :return: Dvojice ``(zdroj, mock DataSource)``.
        """
        from heslar.ruian_sync import shp_importer

        zdroj = shp_importer.ShpUzszSource.__new__(shp_importer.ShpUzszSource)
        zdroj.shp_path = Path("1.zip")

        def otevri(cesta):
            prvky = vrstvy[Path(cesta).stem]
            vrstva = mock.MagicMock()
            vrstva.__iter__.side_effect = lambda: iter(prvky)
            vrstva.__getitem__.side_effect = lambda fid: next(p for p in prvky if p.fid == fid)
            return [vrstva]

        patcher_ds = mock.patch.object(shp_importer, "DataSource", side_effect=otevri)
        patcher_vrstva = mock.patch.object(
            shp_importer.ShpUzszSource, "_resolve_shp_layer", side_effect=lambda nazev: Path(f"{nazev}.shp")
        )
        ds = patcher_ds.start()
        patcher_vrstva.start()
        self.addCleanup(patcher_ds.stop)
        self.addCleanup(patcher_vrstva.stop)
        return zdroj, ds

    def test_nadrazeny_prvek_geometrie_a_nepritomnost(self):
        """
        Okres katastru z ``OKRES_KOD``, kraj okresu z ``VUSC_KOD``, geometrie v záporné formě.

        Prvek bez geometrie ve výsledku je s ``hranice_wkt=None``, kód, který
        ve vrstvě není, ve výsledku chybí.
        """
        ctverec = "POLYGON((700000 1100000, 700010 1100000, 700010 1100010, 700000 1100010, 700000 1100000))"
        zdroj, _ = self._zdroj(
            {
                "KATUZE_P": [
                    self._Feat(0, {"KOD": 600001, "NAZEV": " Lhota ", "OKRES_KOD": 3701}, ctverec),
                    self._Feat(1, {"KOD": 600002, "NAZEV": "Bez geometrie", "OKRES_KOD": 3701}, None),
                ],
                "OKRESY_P": [self._Feat(0, {"KOD": 3701, "NAZEV": "Blansko", "VUSC_KOD": 116}, ctverec)],
            }
        )

        katastry = zdroj.prvky_shp("katastr", [600001, 600002, 600003])
        okresy = zdroj.prvky_shp("okres", [3701])

        self.assertEqual(sorted(katastry), [600001, 600002])
        self.assertEqual((katastry[600001].nazev, katastry[600001].nadrazeny_kod), ("Lhota", 3701))
        self.assertTrue(katastry[600001].hranice_wkt.startswith("MULTIPOLYGON"))
        self.assertIn("-700000", katastry[600001].hranice_wkt)
        self.assertIsNone(katastry[600002].hranice_wkt)
        self.assertEqual((okresy[3701].nazev, okresy[3701].nadrazeny_kod), ("Blansko", 116))

    def test_vrstva_se_otevre_jednou_za_hledani(self):
        """Index vrstvy se sestaví při prvním dotazu; další dny ho použijí a uvolnění ho zahodí."""
        ctverec = "POLYGON((700000 1100000, 700010 1100000, 700010 1100010, 700000 1100000))"
        zdroj, ds = self._zdroj({"KATUZE_P": [self._Feat(0, {"KOD": 1, "NAZEV": "A", "OKRES_KOD": 2}, ctverec)]})

        zdroj.prvky_shp("katastr", [1])
        zdroj.prvky_shp("katastr", [1])
        self.assertEqual(ds.call_count, 1)

        zdroj.uvolni_prvky_shp()
        zdroj.prvky_shp("katastr", [1])
        self.assertEqual(ds.call_count, 2)


class PollingProtokolTests(SimpleTestCase):
    """
    Testy sdíleného polling protokolu a jeho tří oprav (N7).

    ``ContinueKatastrProcessing`` protokol dřív reimplementoval a nesl tři
    opravy, které bázová třída neměla: dělení nulou u prázdné fronty,
    ``AttributeError`` u vypršelého klíče a odchyt
    ``FedoraTransactionCommitFailedError``.
    """

    def test_je_podtridou_sdilene_baze(self):
        """Protokol se nesmí implementovat podruhé."""
        from fedora_management.views import AdminRecordProcessingView
        from heslar.views import ContinueKatastrProcessing

        self.assertTrue(issubclass(ContinueKatastrProcessing, AdminRecordProcessingView))

    def test_baze_odchytava_i_commit_failed(self):
        """
        ``FedoraTransactionCommitFailedError`` je potomek ``FedoraError`` (#4473).

        Báze ji přesto uvádí explicitně, aby odchyt nezávisel na dědění; jinak by prošla
        ven jako HTTP 500 – a to až poté, co se index v Redis posunul, tedy s přeskočením
        zbytku fronty.
        """
        from core.repository_connector import FedoraError, FedoraTransactionCommitFailedError
        from fedora_management.views import AdminRecordProcessingView

        self.assertTrue(issubclass(FedoraTransactionCommitFailedError, FedoraError))
        self.assertIn(FedoraTransactionCommitFailedError, AdminRecordProcessingView.zpracovani_chyby)

    def test_cizi_redis_klic_se_odmitne(self):
        """
        Endpoint nesmí sáhnout na klíč jiné úlohy.

        Redis je sdílený s ``import_data_*`` i ``update_metadata_*``; posun
        indexu na cizím klíči by rozbil běžící úlohu.
        """
        from heslar.views import ContinueKatastrProcessing as C

        self.assertTrue(C.je_platny_job_id("update_katastry_abc-DEF_123"))
        for cizi in ("import_data_status_message_x", "update_metadata_1", "update_katastry_", "update_katastry_a;b"):
            self.assertFalse(C.je_platny_job_id(cizi), cizi)

    def test_klic_ma_expiraci(self):
        """Nedokončená úloha nesmí v Redis zůstat natrvalo."""
        from heslar.views import ContinueKatastrProcessing as C

        self.assertEqual(C.job_expirace, 6 * 60 * 60)


@_BEZ_CACHEOPS
class KatastrBezHraniceTests(TestCase):
    """
    Testy katastru, který přišel ve změnovém VFR bez hranice.

    Při sloučení Nových Petrovic do Okříšek (rozhodnutí 7. 10. 2026) poslal
    ČÚZK 4. 11. Okříškám novou hranici s celým územím a Nové Petrovice bez
    hranice; formální zánik přijde až později. Ponechaná stará hranice dělala
    překryv 28 ha a chybné přiřazení AZ.

    Zápis varování a uložení běhu se nahrazují, aby test nezávisel na
    sloupci ``warnings`` v testovací databázi.
    """

    STRANA = 1000.0
    # Mimo území ČR: pokrytí se počítá ze všech katastrů v DB a testovací
    # databáze může obsahovat reálná data, která by čtverce překrývala.
    X0 = -300000.0
    Y0 = -1500000.0
    RUSENY = 960101
    NASTUPCE = 960102

    def setUp(self):
        """Založí okres a rušený katastr (čtverec 1 × 1 km)."""
        _, self.okres, _ = _vytvor_ruian_data(0, prefix=960000)
        self.run = RuianSyncRun(mode=RuianSyncRun.MODE_DELTA, data_valid_to=datetime.date(2026, 11, 4))
        self.varovani = []
        self._katastr(self.RUSENY, self.X0, self.X0 + self.STRANA)

    def _katastr(self, kod, x0, x1):
        """
        Uloží obdélníkový katastr přes ``bulk_create`` (bez Fedory).

        :param kod: Kód katastru.
        :param x0: Levá souřadnice X.
        :param x1: Pravá souřadnice X.
        """
        y0, y1 = self.Y0, self.Y0 + self.STRANA
        ctverec = Polygon(((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)), srid=5514)
        RuianKatastr.objects.bulk_create(
            [
                RuianKatastr(
                    okres=self.okres,
                    nazev=f"Testovací KÚ {kod}",
                    kod=kod,
                    definicni_bod=Point((x0 + x1) / 2, (y0 + y1) / 2, srid=5514),
                    hranice=MultiPolygon(ctverec, srid=5514),
                )
            ]
        )

    def _udalost(self, kod, hranice_wkt=None, *, hranice_odmitnuta=False):
        """
        Sestaví upsert událost katastru.

        :param kod: Kód katastru.
        :param hranice_wkt: Hranice ve WKT, nebo ``None`` (přišel bez hranice).
        :param hranice_odmitnuta: Hranice přišla, ale parser ji odmítl.
        :return: Instance :class:`RuianChangeEvent`.
        """
        return RuianChangeEvent(
            level=LEVEL_KATASTR,
            event_type=EVENT_UPSERT,
            kod=kod,
            payload=RuianKatastrDTO(
                kod=kod,
                nazev=f"Testovací KÚ {kod}",
                okres_kod=self.okres.kod,
                hranice_wkt=hranice_wkt,
                hranice_odmitnuta=hranice_odmitnuta,
            ),
        )

    def _apply(self, udalosti):
        """
        Spustí ``_apply_changes`` s náhradou mazání a kontrol (bez Fedory).

        :param udalosti: Události změnového souboru.
        :return: Kódy katastrů, které by se smazaly.
        """
        smazane = []

        def smaz(katastr, run):
            smazane.append(katastr.kod)
            return True

        with self._patche(), mock.patch.object(syncer, "_delete_katastr", smaz), mock.patch.object(
            syncer, "_check_katastry_topology"
        ), mock.patch.object(syncer, "_soucet_plochy_katastru", return_value=None), mock.patch.object(self.run, "save"):
            syncer._apply_changes(udalosti, self.run)
        return smazane

    def test_odmitnuta_hranice_katastr_nemaze(self):
        """
        Hranice, kterou parser odmítl, nevede ke smazání ani při úplném pokrytí.

        Jde běžným upsertem, který stávající hranici ponechá – stejně jako
        před zavedením rušení katastrů bez hranice.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)

        smazane = self._apply([self._udalost(self.RUSENY, hranice_odmitnuta=True)])

        self.assertEqual(smazane, [])
        self.upsert.assert_called_once()
        self.assertTrue(RuianKatastr.objects.filter(kod=self.RUSENY).exists())

    def test_soused_s_odmitnutou_hranici_pokryti_nepodlozi(self):
        """
        Soused, jehož novou hranici parser odmítl, se do pokrytí nezapočítá.

        V DB mu zůstala stará hranice – o tom, jestli území rušeného katastru
        opravdu převzal, nic neříká. Katastr bez hranice se proto nesmaže.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)

        smazane = self._apply([self._udalost(self.RUSENY), self._udalost(self.NASTUPCE, hranice_odmitnuta=True)])

        self.assertEqual(smazane, [])
        self.assertIn("hranice ponechána", self.varovani[0])

    def test_soused_s_hranici_odmitnutou_geos_pokryti_nepodlozi(self):
        """
        Soused, jehož WKT parser přijal, ale GEOS odmítl, se do pokrytí nezapočítá.

        Běží skutečný ``_upsert_katastr``: GEOS nečitelné WKT odmítne, sousedovi
        zůstane stará hranice a upsert ho označí jako odmítnutý. Katastr bez
        hranice se proto nesmaže.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)
        stara_hranice = RuianKatastr.objects.get(kod=self.NASTUPCE).hranice
        smazane = []

        def smaz(katastr, run):
            smazane.append(katastr.kod)
            return True

        with mock.patch.object(
            syncer, "_append_run_warning", lambda run, text: self.varovani.append(text)
        ), mock.patch.object(syncer, "_delete_katastr", smaz), mock.patch.object(
            syncer, "_check_katastry_topology"
        ), mock.patch.object(
            syncer, "_soucet_plochy_katastru", return_value=None
        ), mock.patch.object(
            self.run, "save"
        ):
            syncer._apply_changes(
                [self._udalost(self.RUSENY), self._udalost(self.NASTUPCE, "MULTIPOLYGON (((nečitelné)))")], self.run
            )

        self.assertEqual(smazane, [])
        self.assertIn("hranice ponechána", self.varovani[0])
        self.assertTrue(RuianKatastr.objects.get(kod=self.NASTUPCE).hranice.equals(stara_hranice))

    def test_mazany_soused_pokryti_nepodlozi(self):
        """
        Katastr, který tentýž soubor maže, se do pokrytí nezapočítá.

        Po fázi mazání jeho území nikdo nepokrývá – zrušení katastru bez
        hranice by tím nebylo podložené.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)
        smazani_nastupce = RuianChangeEvent(
            level=LEVEL_KATASTR, event_type=EVENT_DELETE, kod=self.NASTUPCE, payload=None
        )

        smazane = self._apply([self._udalost(self.RUSENY), smazani_nastupce])

        self.assertEqual(smazane, [self.NASTUPCE])
        self.assertIn("hranice ponechána", self.varovani[0])

    def _patche(self):
        """
        Nahradí zápis varování (sbírá text) a upsert katastru (bez Fedory).

        :return: Kontextový manažer s oběma patchi.
        """
        stack = contextlib.ExitStack()
        stack.enter_context(
            mock.patch.object(syncer, "_append_run_warning", lambda run, text: self.varovani.append(text))
        )
        self.upsert = stack.enter_context(mock.patch.object(syncer, "_upsert_katastr", return_value=(False, False)))
        return stack

    def test_uzemi_prevzal_soused_katastr_se_rusi(self):
        """Nástupce pokrývající celé území rušeného katastru → katastr ke smazání."""
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)

        with self._patche():
            zrusit = syncer._vyhodnot_katastry_bez_hranice([self._udalost(self.RUSENY)], self.run)

        self.assertEqual(zrusit, [self.RUSENY])
        self.assertIn("bere se jako zrušený", self.varovani[0])
        self.upsert.assert_not_called()

    def test_bez_pokryti_se_hranice_ponecha(self):
        """Soused území nepokrývá → hranice zůstane, atributy se uloží, varování."""
        self._katastr(self.NASTUPCE, self.X0 + self.STRANA, self.X0 + 2 * self.STRANA)

        with self._patche():
            zrusit = syncer._vyhodnot_katastry_bez_hranice([self._udalost(self.RUSENY)], self.run)

        self.assertEqual(zrusit, [])
        self.assertIn("hranice ponechána", self.varovani[0])
        self.upsert.assert_called_once()

    def test_bez_sousedu_se_hranice_ponecha(self):
        """Katastr bez jediného souseda → pokrytí 0 %, nic se neruší."""
        with self._patche():
            zrusit = syncer._vyhodnot_katastry_bez_hranice([self._udalost(self.RUSENY)], self.run)

        self.assertEqual(zrusit, [])
        self.assertIn("jen 0.0 %", self.varovani[0])

    def test_jiny_katastr_bez_hranice_se_nezapocita(self):
        """
        Stará hranice jiného katastru bez hranice o převzetí území nevypovídá.

        Kdyby se počítala, dva katastry, které se v DB (třeba po chybě) překrývají
        a oba přijdou bez hranice, by se navzájem „pokryly“ a oba smazaly.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)

        with self._patche():
            zrusit = syncer._vyhodnot_katastry_bez_hranice(
                [self._udalost(self.RUSENY), self._udalost(self.NASTUPCE)], self.run
            )

        self.assertEqual(zrusit, [])

    def test_apply_changes_zruseny_katastr_smaze(self):
        """``_apply_changes`` předá zrušený katastr do mazání spolu se ZaniklePrvky."""
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)
        smazane = []
        udalosti = [
            self._udalost(self.NASTUPCE, hranice_wkt="MULTIPOLYGON(((0 0,1 0,1 1,0 0)))"),
            self._udalost(self.RUSENY),
        ]

        poradi = []

        def smaz(katastr, run):
            smazane.append(katastr.kod)
            poradi.append("smazani")
            return True

        with self._patche(), mock.patch.object(syncer, "_delete_katastr", smaz), mock.patch.object(
            syncer, "_check_katastry_topology", lambda run, plocha: poradi.append("topologie")
        ), mock.patch.object(
            syncer, "_soucet_plochy_katastru", side_effect=lambda: poradi.append("plocha_pred")
        ), mock.patch.object(
            self.run, "save"
        ):
            syncer._apply_changes(udalosti, self.run)

        # Součet ploch před změnami, mazání zrušeného katastru a teprve pak
        # topologická kontrola – jinak by sloučení hlásilo falešný překryv.
        self.assertEqual(poradi, ["plocha_pred", "smazani", "topologie"])

        self.assertEqual(smazane, [self.RUSENY])
        self.assertEqual(self.run.katastr_deletes, 1)

    def test_novy_katastr_bez_hranice_se_nezalozi(self):
        """Katastr bez hranice, který v DB není, se nezakládá – nespadne na NOT NULL."""
        with self._patche(), mock.patch.object(syncer, "_check_katastry_topology"), mock.patch.object(
            syncer, "_soucet_plochy_katastru", return_value=None
        ), mock.patch.object(self.run, "save"):
            syncer._apply_changes([self._udalost(960199)], self.run)

        self.upsert.assert_not_called()
        self.assertFalse(RuianKatastr.objects.filter(kod=960199).exists())
        self.assertIn("nezaložen", self.varovani[0])

    def test_novy_katastr_s_odmitnutou_hranici_se_nezalozi(self):
        """
        Nový katastr, jehož hranici odmítl parser nebo GEOS, se nezaloží – den nespadne.

        Běží skutečný ``_upsert_katastr``; dřív skončil na NOT NULL sloupci
        ``hranice`` a shodil celý den.
        """
        udalosti = [
            self._udalost(960198, hranice_odmitnuta=True),
            self._udalost(960199, "MULTIPOLYGON (((nečitelné)))"),
        ]

        with mock.patch.object(
            syncer, "_append_run_warning", lambda run, text: self.varovani.append(text)
        ), mock.patch.object(syncer, "_check_katastry_topology"), mock.patch.object(
            syncer, "_soucet_plochy_katastru", return_value=None
        ), mock.patch.object(
            self.run, "save"
        ):
            syncer._apply_changes(udalosti, self.run)

        self.assertFalse(RuianKatastr.objects.filter(kod__in=[960198, 960199]).exists())
        self.assertEqual(len(self.varovani), 2)
        self.assertTrue(all("nepodařilo načíst" in text for text in self.varovani))

    def test_novy_katastr_bez_definicniho_bodu_dostane_centroid(self):
        """
        Nový katastr bez definičního bodu se založí s centroidem hranice.

        Sloupec je NOT NULL; dřív uložení shodilo celý den. Plný sync dopočítává
        centroid stejně. Ukládání se nahrazuje, aby test nepsal do Fedory.
        """
        x0, x1, y0, y1 = self.X0 + 5 * self.STRANA, self.X0 + 6 * self.STRANA, self.Y0, self.Y0 + self.STRANA
        udalost = self._udalost(960197, f"MULTIPOLYGON((({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0})))")
        ulozene = []

        with mock.patch.object(RuianKatastr, "save", autospec=True, side_effect=ulozene.append), mock.patch.object(
            syncer, "_append_run_warning", lambda run, text: self.varovani.append(text)
        ):
            vysledek = syncer._upsert_katastr(None, udalost.payload, self.run)

        self.assertEqual(vysledek, (True, True))
        # Přibližný definiční bod musí být vidět v auditu běhu, ne jen v logu.
        self.assertEqual(len(self.varovani), 1)
        self.assertIn("centroid hranice", self.varovani[0])
        self.assertEqual(len(ulozene), 1)
        self.assertEqual(ulozene[0].definicni_bod.srid, 5514)
        self.assertAlmostEqual(ulozene[0].definicni_bod.x, (x0 + x1) / 2)
        self.assertAlmostEqual(ulozene[0].definicni_bod.y, (y0 + y1) / 2)

    def test_zruseni_po_rozsireni_nastupce_neni_dira(self):
        """
        Zrušení katastru, jehož území nástupce převzal už dřív, se nehlásí jako díra.

        Nástupce dostal novou hranici v souboru dřívějšího dne (součet ploch
        tehdy stoupl o překryv), rušený katastr přijde bez hranice až teď.
        Smazání součet sníží, ale území dál pokrývá nástupce. Součet ploch se
        počítá doopravdy, nahrazuje se jen zbytek topologické kontroly.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)
        ubytky = []

        def kontrola(run, plocha_pred):
            ubytky.append(syncer._zkontroluj_pokryti(run, plocha_pred))

        def smaz(katastr, run):
            # Přímo SQL – ``delete()`` by přes signály psal do Fedory.
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM ruian_katastr WHERE id = %s", [katastr.pk])
            return True

        with self._patche(), mock.patch.object(syncer, "_delete_katastr", smaz), mock.patch.object(
            syncer, "_check_katastry_topology", kontrola
        ), mock.patch.object(self.run, "save"):
            syncer._apply_changes([self._udalost(self.RUSENY)], self.run)

        self.assertFalse(RuianKatastr.objects.filter(kod=self.RUSENY).exists())
        self.assertEqual(ubytky, [None])

    def test_formalni_zanik_pokryteho_katastru_neni_dira(self):
        """
        Formální zánik (``ZaniklePrvky``) katastru, jehož území už pokrývá nástupce, se nehlásí jako díra.

        Runbook doporučuje na formální zánik počkat – ten pak nesmí vyvolat
        planý poplach. Součet ploch se počítá doopravdy.
        """
        self._katastr(self.NASTUPCE, self.X0, self.X0 + 2 * self.STRANA)
        ubytky = []

        def kontrola(run, plocha_pred):
            ubytky.append(syncer._zkontroluj_pokryti(run, plocha_pred))

        def smaz(katastr, run):
            # Přímo SQL – ``delete()`` by přes signály psal do Fedory.
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM ruian_katastr WHERE id = %s", [katastr.pk])
            return True

        zanik = RuianChangeEvent(level=LEVEL_KATASTR, event_type=EVENT_DELETE, kod=self.RUSENY, payload=None)
        with self._patche(), mock.patch.object(syncer, "_delete_katastr", smaz), mock.patch.object(
            syncer, "_check_katastry_topology", kontrola
        ), mock.patch.object(self.run, "save"):
            syncer._apply_changes([zanik], self.run)

        self.assertFalse(RuianKatastr.objects.filter(kod=self.RUSENY).exists())
        self.assertEqual(ubytky, [None])

    def test_zruseni_s_nastupcem_v_temze_souboru_hlasi_nepokryty_zbytek(self):
        """
        Nástupce rozšířený v tomtéž souboru: díra se hlásí za nepokrytý zbytek.

        Nástupce převezme 96 % území rušeného katastru až v tomtéž souboru.
        Jeho rozšíření součet ploch zvýší a zrušení ho sníží, takže úbytek je
        právě nepokrytá 4 % (40 000 m²). Odečíst od výchozího součtu i pokrytí
        změřené po upsertech by úbytek přebilo a díra by se neohlásila.
        """
        self._katastr(self.NASTUPCE, self.X0 + self.STRANA, self.X0 + 2 * self.STRANA)
        x0, x1 = self.X0 + 0.04 * self.STRANA, self.X0 + 2 * self.STRANA
        y0, y1 = self.Y0, self.Y0 + self.STRANA
        nova_hranice = f"MULTIPOLYGON((({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0})))"
        ubytky = []

        def kontrola(run, plocha_pred):
            ubytky.append(syncer._zkontroluj_pokryti(run, plocha_pred))

        def upsert(existing, dto, run, *, vynutit_metadata=False):
            # Přímo do DB – save() by přes signály psal do Fedory.
            if dto.hranice_wkt:
                RuianKatastr.objects.filter(kod=dto.kod).update(hranice=GEOSGeometry(dto.hranice_wkt, srid=5514))
                return True, True
            return False, False

        def smaz(katastr, run):
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM ruian_katastr WHERE id = %s", [katastr.pk])
            return True

        with self._patche(), mock.patch.object(syncer, "_upsert_katastr", upsert), mock.patch.object(
            syncer, "_delete_katastr", smaz
        ), mock.patch.object(syncer, "_check_katastry_topology", kontrola), mock.patch.object(self.run, "save"):
            syncer._apply_changes([self._udalost(self.NASTUPCE, nova_hranice), self._udalost(self.RUSENY)], self.run)

        self.assertFalse(RuianKatastr.objects.filter(kod=self.RUSENY).exists())
        self.assertEqual(len(ubytky), 1)
        self.assertAlmostEqual(ubytky[0], 0.04 * self.STRANA**2, delta=1.0)


class ZmenaKatastruAzTests(SimpleTestCase):
    """
    Testy, že se za změněný AZ počítá i změna jen ostatních katastrů (M2M).

    Na testu 7. 11. 2026 měly všechny AZ změnu jen v M2M ``katastry``
    (např. „+Okříšky“), historie ``ZMENA_KATASTRU`` se zapsala, ale audit běhu
    ukázal 0 dotčených AZ – čítač porovnával jen hlavní katastr.
    """

    def _az(self):
        """
        Sestaví neuložený AZ s hlavním katastrem a pomocnými metodami.

        :return: Mock se strukturou :class:`ArcheologickyZaznam`.
        """
        az = mock.Mock(ident_cely="C-202600001A", hlavni_katastr_id=1)
        az.hlavni_katastr = mock.Mock(pk=1)
        return az

    def _spust(self, zmeneno_m2m):
        """
        Zavolá ``reassign_az_se_zmenou`` pro AZ s DJ, kde se hlavní katastr nemění.

        :param zmeneno_m2m: Návratová hodnota ``_update_az_katastry_if_changed``.
        :return: Dvojice ``(hlavni_katastr, zmeneno)``.
        """
        prvni_dj = mock.Mock(typ_id=-1)
        dj_qs = mock.Mock()
        dj_qs.filter.return_value.order_by.return_value.first.return_value = prvni_dj
        az = self._az()
        with mock.patch.object(reassign_mod.DokumentacniJednotka, "objects", dj_qs), mock.patch.object(
            reassign_mod, "_update_az_katastry_if_changed", return_value=zmeneno_m2m
        ), mock.patch.object(reassign_mod, "_odkazuje_na_mazany_katastr", return_value=False):
            vysledek = reassign_mod.reassign_az_se_zmenou(az)
        self.assertIs(vysledek[0], az.hlavni_katastr, "hlavní katastr se nemění")
        return vysledek

    def test_zmena_jen_ostatnich_katastru_je_zmena(self):
        """Změna jen M2M ``katastry`` se hlásí jako změna, i když hlavní zůstal."""
        self.assertTrue(self._spust(zmeneno_m2m=True)[1])

    def test_beze_zmeny(self):
        """Bez zápisu se změna nehlásí."""
        self.assertFalse(self._spust(zmeneno_m2m=False)[1])

    def test_reassign_az_vraci_jen_katastr(self):
        """Obal ``reassign_az`` zachovává původní rozhraní – vrací jen katastr."""
        kat = mock.Mock()
        with mock.patch.object(reassign_mod, "reassign_az_se_zmenou", return_value=(kat, True)):
            self.assertIs(reassign_mod.reassign_az(self._az()), kat)

    def test_admin_pokracovani_bere_priznak_zmeny(self):
        """Pokračování v adminu převezme příznak změny z ``reassign_az_se_zmenou``."""
        from arch_z.models import ArcheologickyZaznam
        from heslar.views import ContinueKatastrProcessing

        reassign = mock.Mock()
        reassign.reassign_az_se_zmenou.return_value = (None, True)

        self.assertTrue(ContinueKatastrProcessing._process(ArcheologickyZaznam(), reassign))
        reassign.reassign_az_se_zmenou.assert_called_once()


class ZastaraleParametryKatastruTests(SimpleTestCase):
    """
    Testy přechodného přijetí parametrů ``long``/``lat`` (N12).

    Kontrakt endpointu se změnil z WGS84 na JTSK naráz; prohlížeč
    s cachovaným starším skriptem by jinak dostal prázdný objekt a políčko
    katastru by zůstalo nevyplněné bez jakékoli hlášky.
    """

    def setUp(self):
        """Připraví továrnu na požadavky."""
        from django.test import RequestFactory

        self.rf = RequestFactory()

    def test_stare_parametry_se_prevedou(self):
        """Souřadnice Prahy ve 4326 dají zápornou JTSK dvojici."""
        from heslar.views import _souradnice_ze_starych_parametru

        x, y = _souradnice_ze_starych_parametru(self.rf.get("/", {"long": "14.42", "lat": "50.08"}))

        self.assertLess(x, 0)
        self.assertLess(y, 0)

    def test_bez_starych_parametru_vraci_none(self):
        """Nové volání se přemostěním nemá zdržovat."""
        from heslar.views import _souradnice_ze_starych_parametru

        self.assertIsNone(_souradnice_ze_starych_parametru(self.rf.get("/", {"x": "-1", "y": "-2"})))

    def test_nesmyslna_hodnota_vraci_none(self):
        """Nečíselný vstup není důvod k pádu."""
        from heslar.views import _souradnice_ze_starych_parametru

        self.assertIsNone(_souradnice_ze_starych_parametru(self.rf.get("/", {"long": "abc", "lat": "50"})))


class OdkazZAtomFeeduTests(SimpleTestCase):
    """
    Testy ověření odkazu z ATOM feedu před stažením (S1).

    Dřív stačilo, aby odkaz jméno souboru obsahoval – podvržený feed tak mohl
    stahování nasměrovat kamkoli. Povolený hostitel přitom **není** hostitel
    feedu: ČÚZK podává feed z ``atom.cuzk.cz`` a soubory z ``vdp.cuzk.gov.cz``
    (ověřeno 17. 9. 2026).
    """

    FEED = "https://atom.cuzk.cz/RUIAN-S-K-Z/datasetFeeds/CZ-00025712-CUZK_RUIAN-S-K-Z_1.xml"
    JMENO = "20260915_ST_ZKSH.xml.zip"
    HOSTY = {"https://vdp.cuzk.gov.cz/vymenny_format/soucasna/", "https://atom.cuzk.cz/"}

    def _over(self, href):
        """
        Ověří odkaz proti pevné sadě povolených původů.

        :param href: Testovaný odkaz.
        :return: Výsledek ověření.
        """
        from heslar.ruian_sync.vfr_download import _je_duveryhodny_odkaz

        return _je_duveryhodny_odkaz(href, self.FEED, self.JMENO, povolene_hosty=self.HOSTY)

    def test_skutecny_odkaz_cuzk_projde(self):
        """Reálný tvar odkazu z datového feedu ČÚZK musí projít."""
        self.assertTrue(self._over(f"https://vdp.cuzk.gov.cz/vymenny_format/soucasna/{self.JMENO}"))

    def test_cizi_hostitel_se_odmitne(self):
        """Blind SSRF – ani interní adresa, ani cizí server."""
        self.assertFalse(self._over(f"https://evil.example/{self.JMENO}"))
        self.assertFalse(self._over(f"http://169.254.169.254/latest/{self.JMENO}"))

    def test_nepovolene_schema_se_odmitne(self):
        """``file://`` a podobná schémata se nestahují."""
        self.assertFalse(self._over(f"file:///etc/{self.JMENO}"))

    def test_jmeno_musi_sedet_presne(self):
        """Jméno souboru jen jako podřetězec nestačí."""
        self.assertFalse(self._over(f"https://vdp.cuzk.gov.cz/x/{self.JMENO}.exe"))
        self.assertFalse(self._over(f"https://vdp.cuzk.gov.cz/x/?f={self.JMENO}"))

    def test_jiny_port_je_jiny_puvod(self):
        """
        Port patří k původu.

        ``urlsplit().hostname`` ho zahazuje, takže bez porovnání portu by
        ``vdp.cuzk.gov.cz:8080`` prošel jako povolený ``vdp.cuzk.gov.cz``.
        """
        self.assertFalse(self._over(f"https://vdp.cuzk.gov.cz:8080/x/{self.JMENO}"))

    def test_vychozi_port_schematu_je_tentyz_puvod(self):
        """``https://h`` a ``https://h:443`` jsou totéž."""
        self.assertTrue(self._over(f"https://vdp.cuzk.gov.cz:443/vymenny_format/soucasna/{self.JMENO}"))

    def test_vadny_port_se_odmitne_bez_vyjimky(self):
        """
        Nesmyslný port je odmítnutí, ne pád.

        ``urlsplit().port`` u ``:abc`` i u hodnoty mimo rozsah vyhazuje
        ``ValueError``; z ověřování by unikl jako nečekaná chyba místo
        zalogovaného odmítnutí.
        """
        for vadny in (f"https://vdp.cuzk.gov.cz:abc/{self.JMENO}", f"https://vdp.cuzk.gov.cz:99999/{self.JMENO}"):
            self.assertFalse(self._over(vadny), vadny)

    def test_nerozlozitelna_adresa_se_odmitne_bez_vyjimky(self):
        """
        Rozbitá adresa je odmítnutí, ne pád.

        ``urlsplit("https://]h/…")`` vyhodí ``ValueError: Invalid IPv6 URL``
        ještě dřív, než se řeší port; z ověřování by to uniklo jako nečekaná
        chyba místo zalogovaného přeskočení.
        """
        self.assertFalse(self._over(f"https://]h/{self.JMENO}"))

    def test_schema_je_soucasti_puvodu(self):
        """
        ``http://h:443`` nesmí projít jako ``https://h``.

        Obojí má po rozložení tentýž hostitel i port, takže bez schématu
        v původu by se rovnaly.
        """
        self.assertFalse(self._over(f"http://vdp.cuzk.gov.cz:443/vymenny_format/soucasna/{self.JMENO}"))


class ZnamenkovaKonvenceTests(SimpleTestCase):
    """
    Testy sdílené detekce formy S-JTSK (D2).

    Dřív měl plný sync i denní delta vlastní predikát – jeden se rozhodoval
    podle znaménka první souřadnice X, druhý podle obou souřadnic.
    """

    def test_kladna_forma_se_prevrati(self):
        """SHP dodává kladnou formu, projekt ukládá zápornou."""
        from heslar.ruian_sync.sjtsk import na_zapornou_formu

        self.assertEqual(na_zapornou_formu("POINT(751802.14 1177969.41)"), "POINT(-751802.14 -1177969.41)")

    def test_zaporna_forma_zustane(self):
        """Už záporné WKT se nesmí převrátit zpět."""
        from heslar.ruian_sync.sjtsk import na_zapornou_formu

        wkt = "MULTIPOLYGON(((-1 -2, -3 -4, -1 -2)))"
        self.assertEqual(na_zapornou_formu(wkt), wkt)

    def test_smisena_forma_se_nemeni(self):
        """Smíšená znaménka jsou vadný vstup – měnit je by chybu zakrylo."""
        from heslar.ruian_sync.sjtsk import je_kladna_forma

        self.assertFalse(je_kladna_forma(751802.14, -1177969.41))

    def test_plny_sync_a_delta_rozhoduji_stejne(self):
        """Obě cesty musí dát pro tentýž vstup stejný výsledek."""
        from heslar.ruian_sync.shp_importer import ShpUzszSource
        from heslar.ruian_sync.vfr_parser import _normalize_sjtsk_wkt

        for wkt in ("POINT(1 2)", "POINT(-1 -2)", "MULTIPOLYGON(((5 6, 7 8, 5 6)))"):
            self.assertEqual(ShpUzszSource._ensure_negative_wkt(wkt), _normalize_sjtsk_wkt(wkt), wkt)

    def test_bod_z_pos(self):
        """Převod ``gml:pos`` sdílí plný sync i delta."""
        from heslar.ruian_sync.sjtsk import bod_z_pos

        self.assertEqual(bod_z_pos("751802.14 1177969.41"), "POINT(-751802.14 -1177969.41)")
        self.assertIsNone(bod_z_pos("abc"))
        self.assertIsNone(bod_z_pos(None))


class LogNeplatnychParametruTests(SimpleTestCase):
    """
    Testy logování neplatných parametrů veřejného endpointu (S2).

    Endpoint volá i nepřihlášený formulář oznámení, takže obsah parametrů je
    libovolný text od kohokoli a nesmí se propisovat do varovného logu.
    """

    def test_obsah_parametru_se_neloguje(self):
        """Do logu jdou jen jména parametrů a na DEBUG."""
        from django.test import RequestFactory
        from heslar import views

        pozadavek = RequestFactory().get("/", {"x": "abc", "podvrh": "<script>zly obsah</script>"})
        with self.assertLogs(views.logger, level=logging.DEBUG) as zachyt:
            views.zjisti_katastr_souradnic(pozadavek)

        zaznam = next(r for r in zachyt.records if "invalid_params" in r.getMessage())
        self.assertEqual(zaznam.levelno, logging.DEBUG)
        self.assertNotIn("zly obsah", str(zaznam.__dict__))


class PropagacePrejmenovaniTests(TestCase):
    """
    Testy propagace přejmenování katastru přes sdílený blok transakce (D1).

    Dřív tu byly tři kopírované bloky bez pojistek sdíleného ``_db_a_fedora``;
    výjimka z rollbacku ve ``finally`` ukončila celou propagaci.
    """

    def test_chyba_u_zaznamu_nezastavi_propagaci(self):
        """Selhání jednoho záznamu vrátí ``False``, ale nevyhodí výjimku."""
        zaznam = mock.Mock(ident_cely="C-TEST", historie_id=1)
        zaznam.save.side_effect = RuntimeError("Fedora spadla")
        with mock.patch.object(reassign_mod, "FedoraTransaction", _FakeFedoraTransakce), mock.patch.object(
            reassign_mod, "log_katastr_change"
        ):
            with self.assertLogs(syncer.logger, level=logging.ERROR):
                vysledek = syncer._propaguj_prejmenovani(zaznam, "projekt", "A -> B", zapsat_historii=True)

        self.assertFalse(vysledek)

    def test_bez_historie_se_nezapisuje(self):
        """Při opakování dne se jen obnoví metadata, historie se nezdvojí."""
        zaznam = mock.Mock(ident_cely="C-TEST", historie_id=1)
        with mock.patch.object(reassign_mod, "FedoraTransaction", _FakeFedoraTransakce), mock.patch.object(
            reassign_mod, "log_katastr_change"
        ) as historie:
            syncer._propaguj_prejmenovani(zaznam, "projekt", "A -> B", zapsat_historii=False)

        historie.assert_not_called()
        zaznam.save.assert_called_once()


class PresmerovaniPriStahovaniTests(SimpleTestCase):
    """
    Testy ověřování přesměrování při stahování (S3).

    Kontrola odkazu z feedu se dívá jen na první skok. Kdyby ``requests`` směl
    přesměrování vyřídit sám, stačilo by z povolené adresy odpovědět ``302``
    na libovolnou jinou a soubor by se stáhl odtamtud – přesně ta třída SSRF,
    kterou měla kontrola zavřít.
    """

    POVOLENE = {("https", "vdp.cuzk.gov.cz", 443)}

    @staticmethod
    def _odpoved(status, location=None):
        """
        Sestaví odpověď ``requests`` s daným stavem a hlavičkou ``Location``.

        :param status: HTTP stavový kód.
        :param location: Hodnota hlavičky ``Location``, nebo ``None``.
        :return: Instance :class:`requests.Response`.
        """
        import requests

        odpoved = requests.Response()
        odpoved.status_code = status
        odpoved.raw = mock.Mock()
        if location:
            odpoved.headers["Location"] = location
        return odpoved

    def test_presmerovani_mimo_povolene_puvody_se_odmitne(self):
        """Skok na cizí původ stahování zastaví, ne přesměruje."""
        from heslar.ruian_sync import vfr_download

        odpovedi = [self._odpoved(302, "https://evil.example/soubor.zip")]
        with mock.patch.object(vfr_download.requests, "get", side_effect=odpovedi):
            with self.assertRaises(vfr_download.RuianNeduveryhodnePresmerovaniError):
                vfr_download._otevri_s_overenim_presmerovani(
                    "https://vdp.cuzk.gov.cz/a.zip", timeout=5, povolene_puvody=self.POVOLENE
                )

    def test_presmerovani_v_ramci_povoleneho_puvodu_projde(self):
        """Přesměrování uvnitř téhož původu je legitimní."""
        from heslar.ruian_sync import vfr_download

        odpovedi = [
            self._odpoved(301, "https://vdp.cuzk.gov.cz/jinam/a.zip"),
            self._odpoved(200),
        ]
        with mock.patch.object(vfr_download.requests, "get", side_effect=odpovedi):
            odpoved = vfr_download._otevri_s_overenim_presmerovani(
                "https://vdp.cuzk.gov.cz/a.zip", timeout=5, povolene_puvody=self.POVOLENE
            )

        self.assertEqual(odpoved.status_code, 200)

    def test_zacykleni_se_utne(self):
        """Nekonečná smyčka přesměrování skončí chybou, ne zatuhnutím."""
        from heslar.ruian_sync import vfr_download

        smycka = [self._odpoved(302, "https://vdp.cuzk.gov.cz/a.zip") for _ in range(20)]
        with mock.patch.object(vfr_download.requests, "get", side_effect=smycka):
            with self.assertRaises(vfr_download.RuianNeduveryhodnePresmerovaniError):
                vfr_download._otevri_s_overenim_presmerovani(
                    "https://vdp.cuzk.gov.cz/a.zip", timeout=5, povolene_puvody=self.POVOLENE
                )

    def test_presmerovani_na_jine_schema_se_odmitne(self):
        """
        Skok z ``https`` na ``http`` na stejném hostiteli je změna původu.

        První odkaz schéma kontroluje ``_je_duveryhodny_odkaz``, u dalších
        skoků by bez schématu v původu invariant držela jen knihovna.
        """
        from heslar.ruian_sync import vfr_download

        odpovedi = [self._odpoved(302, "http://vdp.cuzk.gov.cz:443/a.zip")]
        with mock.patch.object(vfr_download.requests, "get", side_effect=odpovedi):
            with self.assertRaises(vfr_download.RuianNeduveryhodnePresmerovaniError):
                vfr_download._otevri_s_overenim_presmerovani(
                    "https://vdp.cuzk.gov.cz/a.zip", timeout=5, povolene_puvody=self.POVOLENE
                )

    def test_presmerovani_s_vadnym_portem_se_odmitne(self):
        """Nesmyslný port v ``Location`` je odmítnutí, ne ``ValueError``."""
        from heslar.ruian_sync import vfr_download

        odpovedi = [self._odpoved(302, "https://vdp.cuzk.gov.cz:abc/a.zip")]
        with mock.patch.object(vfr_download.requests, "get", side_effect=odpovedi):
            with self.assertRaises(vfr_download.RuianNeduveryhodnePresmerovaniError):
                vfr_download._otevri_s_overenim_presmerovani(
                    "https://vdp.cuzk.gov.cz/a.zip", timeout=5, povolene_puvody=self.POVOLENE
                )

    def test_stazeni_feedu_overuje_presmerovani(self):
        """
        I stažení ATOM feedu prochází kontrolou původu.

        ``atom_feed_url`` je editovatelná za běhu, takže požadavek může skončit
        jinde, než kam mířil – bez kontroly by šlo o slepý GET z workeru.
        """
        from heslar.ruian_sync import vfr_download

        odpovedi = [self._odpoved(302, "https://evil.example/feed.xml")]
        with mock.patch.object(vfr_download.requests, "get", side_effect=odpovedi):
            with self.assertRaises(vfr_download.RuianNeduveryhodnePresmerovaniError):
                vfr_download._stahni_atom_feed("https://atom.cuzk.cz/feed.xml", 5)

    def test_bez_presmerovani_vrati_odpoved(self):
        """Běžné stažení se nemá čím zdržet."""
        from heslar.ruian_sync import vfr_download

        with mock.patch.object(vfr_download.requests, "get", side_effect=[self._odpoved(200)]):
            odpoved = vfr_download._otevri_s_overenim_presmerovani("https://vdp.cuzk.gov.cz/a.zip", timeout=5)

        self.assertEqual(odpoved.status_code, 200)


class UzszKomentareTests(SimpleTestCase):
    """
    Testy, že XML komentář ani instrukce zpracování v ÚZSZ neshodí plný sync.

    Jejich ``tag`` není jméno prvku a ``etree.QName`` nad ním spadne – stejná
    třída chyb jako v parseru změnových VFR.
    """

    def _zdroj(self, obsah):
        """
        Zapíše ÚZSZ XML a sestaví nad ním :class:`ShpUzszSource` bez kontrol konstruktoru.

        :param obsah: Text XML.
        :return: Instance s nastaveným ``uzsz_path``.
        """
        from heslar.ruian_sync.shp_importer import ShpUzszSource

        adresar = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, adresar, ignore_errors=True)
        cesta = Path(adresar) / "20260731_ST_UZSZ.xml"
        cesta.write_text(obsah, encoding="utf-8")
        zdroj = ShpUzszSource.__new__(ShpUzszSource)
        zdroj.uzsz_path = cesta
        return zdroj

    def test_komentar_a_pi_neshodi_hlavicku_ani_definicni_body(self):
        """Hlavička se ověří a definiční bod katastru načte i s komentáři a instrukcemi zpracování."""
        zdroj = self._zdroj(
            f'<?xml version="1.0" encoding="UTF-8"?><VymennyFormat xmlns:gml="{GML}"><!-- export -->'
            "<Hlavicka><?pi data?><TypSouboru>ST_UZSZ</TypSouboru></Hlavicka><Data>"
            '<KatastralniUzemi><!-- bod --><gml:MultiPoint gml:id="DKU.668753">'
            '<gml:pointMember><gml:Point gml:id="DKU.668753.1"><?pi data?>'
            "<gml:pos>-700000.00 -1100000.00</gml:pos></gml:Point></gml:pointMember></gml:MultiPoint>"
            "</KatastralniUzemi></Data></VymennyFormat>"
        )

        zdroj._validate_uzsz_header()
        _kraje, _okresy, katastry = zdroj._load_uzsz_definicni_body()

        self.assertIn(668753, katastry)


class ZastaralaRozbalenaVrstvaTests(SimpleTestCase):
    """
    Testy rozbalení vrstvy SHP z novějšího archivu (#4455).

    Zastaralá rozbalená kopie se nesmí vrátit, když ji novější archiv
    neobsahuje – plný sync by jinak tiše naimportoval data z předchozího
    archivu.
    """

    def setUp(self):
        """Připraví dočasný adresář pro archiv a jeho rozbalenou kopii."""
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.zip_path = Path(self._tmp.name) / "1.zip"
        self.unpack_dir = Path(self._tmp.name) / "1_unpacked"

    def _zapis_archiv(self, soubory):
        """
        Zapíše ``1.zip`` s danými soubory a nastaví mu mtime do budoucna.

        :param soubory: Slovník ``{jméno v archivu: obsah}``.
        """
        with zipfile.ZipFile(self.zip_path, "w") as zf:
            for jmeno, obsah in soubory.items():
                zf.writestr(jmeno, obsah)
        budouci = time.time() + 3600
        os.utime(self.zip_path, (budouci, budouci))

    def _zastarala_kopie(self):
        """Vytvoří rozbalenou kopii vrstvy ``VUSC_P`` s obsahem ``stara``."""
        self.unpack_dir.mkdir()
        for pripona in (".shp", ".shx", ".dbf"):
            (self.unpack_dir / f"VUSC_P{pripona}").write_bytes(b"stara")

    def _zdroj(self):
        """
        Sestaví :class:`ShpUzszSource` bez kontroly UZSZ v konstruktoru.

        :return: Instance s nastaveným ``shp_path``.
        """
        from heslar.ruian_sync.shp_importer import ShpUzszSource

        zdroj = ShpUzszSource.__new__(ShpUzszSource)
        zdroj.shp_path = self.zip_path
        return zdroj

    def test_vrstva_chybejici_v_novejsim_archivu_vyhodi_chybu(self):
        """Novější archiv bez vrstvy skončí chybou a stará kopie zmizí."""
        self._zastarala_kopie()
        self._zapis_archiv({"OKRESY_P.shp": b"nova"})

        with self.assertLogs("heslar.ruian_sync.shp_importer", level="WARNING"):
            with self.assertRaises(FileNotFoundError):
                self._zdroj()._resolve_shp_layer("VUSC_P")

        self.assertEqual(list(self.unpack_dir.glob("VUSC_P.*")), [])

    def test_vrstva_v_novejsim_archivu_se_rozbali_znovu(self):
        """Novější archiv s vrstvou přepíše starou kopii novými daty."""
        self._zastarala_kopie()
        self._zapis_archiv({"data/VUSC_P.shp": b"nova", "data/VUSC_P.dbf": b"nova-dbf"})

        with self.assertLogs("heslar.ruian_sync.shp_importer", level="WARNING"):
            target = self._zdroj()._resolve_shp_layer("VUSC_P")

        self.assertEqual(target, self.unpack_dir / "VUSC_P.shp")
        self.assertEqual(target.read_bytes(), b"nova")
        self.assertEqual((self.unpack_dir / "VUSC_P.dbf").read_bytes(), b"nova-dbf")
        # .shx v novém archivu není, stará kopie se nesmí míchat s novými soubory.
        self.assertFalse((self.unpack_dir / "VUSC_P.shx").exists())

    def test_pozustatky_preruseneho_rozbaleni_se_smazou(self):
        """Bez ``.shp`` se zbylé pomocné soubory nesmí míchat s novým rozbalením."""
        self._zastarala_kopie()
        (self.unpack_dir / "VUSC_P.shp").unlink()
        self._zapis_archiv({"VUSC_P.shp": b"nova"})

        target = self._zdroj()._resolve_shp_layer("VUSC_P")

        self.assertEqual(target.read_bytes(), b"nova")
        self.assertEqual(sorted(p.name for p in self.unpack_dir.glob("VUSC_P.*")), ["VUSC_P.shp"])

    def test_vrstva_s_cestou_mimo_archiv_nesahne_vedle(self):
        """
        Název ``../VUSC_P.shp`` v archivu nepřepíše vrstvu souborem mimo rozbalovací adresář.

        ``extract()`` název očistí a zapíše do ``1_unpacked``; cesta sestavená
        ze surového názvu ale mířila na soubor vedle archivu a ten se přesunul
        přes rozbalenou vrstvu.
        """
        cizi = Path(self._tmp.name) / "VUSC_P.shp"
        cizi.write_bytes(b"cizi")
        self._zapis_archiv({"../VUSC_P.shp": b"nova"})

        target = self._zdroj()._resolve_shp_layer("VUSC_P")

        self.assertEqual(target, self.unpack_dir / "VUSC_P.shp")
        self.assertEqual(target.read_bytes(), b"nova")
        self.assertEqual(cizi.read_bytes(), b"cizi")

    def test_adresar_pojmenovany_jako_vrstva_se_preskoci(self):
        """
        Položka adresáře ``VUSC_P.shp/`` se nerozbalí jako vrstva.

        Jen adresář → chybí vrstva (``FileNotFoundError``), ne adresář pro GDAL.
        Adresář vedle skutečné vrstvy → vrátí se soubor.
        """
        self._zapis_archiv({"VUSC_P.shp/": b""})
        with self.assertRaises(FileNotFoundError):
            self._zdroj()._resolve_shp_layer("VUSC_P")

        self._zapis_archiv({"VUSC_P.shp/": b"", "data/VUSC_P.shp": b"nova"})
        target = self._zdroj()._resolve_shp_layer("VUSC_P")

        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), b"nova")

    def test_aktualni_kopie_se_nerozbaluje(self):
        """Kopie novější než archiv se vrátí beze změny a archiv se neotevře."""
        self._zastarala_kopie()
        self._zapis_archiv({"VUSC_P.shp": b"nova"})
        minuly = time.time() - 3600
        os.utime(self.zip_path, (minuly, minuly))

        with self.assertNoLogs("heslar.ruian_sync.shp_importer", level="INFO"):
            target = self._zdroj()._resolve_shp_layer("VUSC_P")

        self.assertEqual(target.read_bytes(), b"stara")
        self.assertEqual((self.unpack_dir / "VUSC_P.dbf").read_bytes(), b"stara")

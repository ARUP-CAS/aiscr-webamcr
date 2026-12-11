"""
Určení kotvy plného synchu podle obsahu SHP archivu ``1.zip``.

Kotva ``RuianSyncRun.data_valid_to`` říká, do kterého dne včetně jsou změny
RÚIAN v datech; denní sync pokračuje dnem po ní. Z ``1.zip`` samotného ale
stav dat zjistit nejde: archiv má stálou URL a nedatovaný název a časy
souborů uvnitř říkají jen to, kdy ho ČÚZK vygeneroval. Porovnání se stavovými
a změnovými VFR (issue #372, prosinec 2026) ukázalo, že to nestačí:

* archivy vygenerované 10. 11. a 9. 12. 2026 obsahovaly změny až do dne
  vygenerování včetně,
* archiv vygenerovaný 12. 10. 2026 obsahoval jen změny do 2. 10. – data
  byla o 8–10 dní starší, než napovídaly časy souborů. Kotva 11. 10.
  odvozená z času proto přeskočila změny z 5.–10. 10. a pokrytí na testu
  se rozpadlo (díry a ``TopologyException`` v ``ST_CoverageUnion``).

Kotva se proto určuje z obsahu: hranice katastrů změněných v denních
změnových souborech se porovnají se SHP a kotvou je poslední den, jehož
změny SHP obsahuje. Dny po ní denní sync znovu aplikuje – zopakování změny,
kterou data už mají, je neškodné.

Postup (:func:`urci_kotvu`) jde od posledního dne zpět:

* u každého dne se posuzují jen katastry, které se v pozdějších dnech už
  neměnily – jejich stav v SHP určuje nejpozdější změna, ne tahle;
* katastr s novou hranicí je **obsažen**, když se jeho hranice v SHP shoduje
  s hranicí z delty (:func:`hranice_se_shoduji`); zaniklý katastr je obsažen,
  když v SHP chybí;
* první den (od konce), ve kterém je obsažený každý posuzovaný katastr
  a aspoň jeden takový je, je kotva. Den, ve kterém některý chybí, se
  zapíše a hledá se dál zpět.

Dny bez změnového souboru (HTTP 404) a dny bez posuzovaného katastru
důkazem nejsou, kotvou se nestanou a přeskočí se. Kotva je tak nanejvýš
opatrná: dřívější kotva jen způsobí opakování dní, pozdější by změny
tiše ztratila.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional

from django.contrib.gis.geos import GEOSGeometry
from heslar.ruian_sync.provider import EVENT_DELETE, EVENT_UPSERT, LEVEL_KATASTR, RuianChangeEvent

logger = logging.getLogger(__name__)

#: Kolik dní zpět od posledního dne se hledá kotva. Archiv z 12. 10. 2026 byl
#: o 8–10 dní pozadu; tři týdny dávají rezervu a pořád jde jen o desítky MB.
OKNO_OVERENI_DNU = 21

#: Plocha symetrického rozdílu (m²), pod kterou se hranice považují za
#: shodné, i když se liší zápis (počátek prstence, zaokrouhlení). Skutečné
#: změny hranic mají jednotky až tisíce m², rozdíly zápisu jsou pod 0,001 m².
_TOLERANCE_PLOCHY_M2 = 0.01

#: Zaokrouhlení vrcholů (m) při porovnání množin vrcholů.
_ZAOKROUHLENI_VRCHOLU = 2


@dataclass
class VysledekDne:
    """
    Výsledek porovnání jednoho změnového souboru se SHP.

    :param den: Den změnového souboru.
    :param soubor: ``False``, když změnový soubor pro den neexistuje (HTTP 404).
    :param obsazeno: Počet posuzovaných katastrů, jejichž změnu SHP obsahuje.
    :param chybi: Kódy posuzovaných katastrů, jejichž změnu SHP neobsahuje.
    """

    den: date
    soubor: bool = True
    obsazeno: int = 0
    chybi: List[int] = field(default_factory=list)

    @property
    def je_dukaz(self) -> bool:
        """
        Zda den dokládá, že SHP obsahuje jeho změny.

        :return: ``True``, když je posuzovaný aspoň jeden katastr a žádný nechybí.
        """
        return self.obsazeno > 0 and not self.chybi


@dataclass
class UrceniKotvy:
    """
    Výsledek hledání kotvy podle obsahu SHP.

    :param kotva: Poslední den, jehož změny SHP obsahuje, nebo ``None``, když
        se v okně žádný takový den nenašel.
    :param dny: Prohlédnuté dny od nejpozdějšího.
    """

    kotva: Optional[date]
    dny: List[VysledekDne]

    def popis(self) -> str:
        """
        Sestaví čitelný přehled prohlédnutých dní pro výstup příkazu.

        :return: Víceřádkový text, jeden řádek na den.
        """
        radky = []
        for d in self.dny:
            if not d.soubor:
                stav = "změnový soubor neexistuje"
            elif not d.obsazeno and not d.chybi:
                stav = "žádná posuzovaná změna hranice"
            else:
                stav = f"v SHP {d.obsazeno}, chybí {len(d.chybi)}"
                if d.chybi:
                    stav += f" (např. KÚ {', '.join(str(k) for k in d.chybi[:5])})"
            radky.append(f"    {d.den.isoformat()}: {stav}")
        return "\n".join(radky)


def _vrcholy(geom: GEOSGeometry) -> Counter:
    """
    Vrátí multimnožinu vrcholů geometrie zaokrouhlených na centimetry.

    Uzavírací bod prstence se nepočítá, takže stejné prstence s jiným
    počátkem dají stejnou multimnožinu.

    :param geom: ``Polygon`` nebo ``MultiPolygon``.
    :return: :class:`collections.Counter` dvojic souřadnic.
    """
    vrcholy = Counter()
    polygony = geom if geom.geom_type == "MultiPolygon" else [geom]
    for polygon in polygony:
        for prstenec in polygon:
            for x, y in prstenec.coords[:-1]:
                vrcholy[(round(x, _ZAOKROUHLENI_VRCHOLU), round(y, _ZAOKROUHLENI_VRCHOLU))] += 1
    return vrcholy


def hranice_se_shoduji(wkt_a: str, wkt_b: str) -> bool:
    """
    Porovná dvě hranice katastru, každou z jiného zdroje (VFR, SHP).

    Zdroje zapisují tutéž hranici různě (počátek prstence, pořadí částí,
    zaokrouhlení), proto se nesrovnává text. Shoda je, když platí kterékoli
    z: geometrie jsou shodné s tolerancí 1 mm, mají stejnou multimnožinu
    vrcholů na centimetry, nebo je plocha jejich symetrického rozdílu pod
    :data:`_TOLERANCE_PLOCHY_M2`.

    :param wkt_a: WKT první hranice v EPSG:5514 (záporná forma).
    :param wkt_b: WKT druhé hranice v téže formě.
    :return: ``True``, když jde o tutéž hranici.
    """
    a = GEOSGeometry(wkt_a, srid=5514)
    b = GEOSGeometry(wkt_b, srid=5514)
    if a.equals_exact(b, 0.001) or _vrcholy(a) == _vrcholy(b):
        return True
    try:
        return a.sym_difference(b).area < _TOLERANCE_PLOCHY_M2
    except Exception:  # noqa: BLE001 — nevalidní geometrie se bere jako neshoda
        return False


def _posledni_zmeny(udalosti: Iterable[RuianChangeEvent]) -> Dict[int, Optional[str]]:
    """
    Vybere z událostí jednoho dne posuzovatelné změny katastrů.

    Posuzuje se nová hranice (``upsert`` s ``hranice_wkt``) a zánik
    (``delete``). Upsert bez hranice se nepočítá: hranice v souboru chybí
    nebo byla odmítnuta a se SHP ho porovnat nejde.

    :param udalosti: Události změnového souboru.
    :return: Kód katastru → WKT nové hranice, nebo ``None`` u zániku. Při
        více událostech téhož katastru platí poslední.
    """
    zmeny: Dict[int, Optional[str]] = {}
    for ev in udalosti:
        if ev.level != LEVEL_KATASTR:
            continue
        if ev.event_type == EVENT_DELETE:
            zmeny[ev.kod] = None
        elif ev.event_type == EVENT_UPSERT and getattr(ev.payload, "hranice_wkt", None):
            zmeny[ev.kod] = ev.payload.hranice_wkt
    return zmeny


def urci_kotvu(
    posledni_den: date,
    nacti_den: Callable[[date], Optional[Iterable[RuianChangeEvent]]],
    hranice_shp: Callable[[Iterable[int]], Dict[int, str]],
    *,
    okno_dnu: int = OKNO_OVERENI_DNU,
) -> UrceniKotvy:
    """
    Najde poslední den, jehož změny hranic katastrů SHP obsahuje.

    Postup popisuje docstring modulu. Hledá se od ``posledni_den`` nejvýš
    ``okno_dnu`` dní zpět a skončí u prvního dne, který je důkazem.

    :param posledni_den: Nejpozdější den, jehož změnový soubor se prohlédne –
        typicky den vygenerování archivu.
    :param nacti_den: Vrátí události změnového souboru pro den, nebo ``None``,
        když soubor neexistuje.
    :param hranice_shp: Pro kódy katastrů vrátí jejich hranice ze SHP (WKT
        v záporné EPSG:5514); kód, který v SHP není, ve výsledku chybí.
    :param okno_dnu: Kolik dní nejvýš prohlédnout.
    :return: :class:`UrceniKotvy` s kotvou (nebo ``None``) a prohlédnutými dny.
    """
    dny: List[VysledekDne] = []
    zmenene_pozdeji: set = set()
    for posun in range(okno_dnu):
        den = posledni_den - timedelta(days=posun)
        udalosti = nacti_den(den)
        if udalosti is None:
            dny.append(VysledekDne(den=den, soubor=False))
            continue
        zmeny = _posledni_zmeny(udalosti)
        posuzovane = {kod: wkt for kod, wkt in zmeny.items() if kod not in zmenene_pozdeji}
        zmenene_pozdeji.update(zmeny)
        vysledek = VysledekDne(den=den)
        shp = hranice_shp(posuzovane) if posuzovane else {}
        for kod, wkt in sorted(posuzovane.items()):
            if wkt is None:
                obsazeno = kod not in shp
            else:
                obsazeno = kod in shp and hranice_se_shoduji(wkt, shp[kod])
            if obsazeno:
                vysledek.obsazeno += 1
            else:
                vysledek.chybi.append(kod)
        dny.append(vysledek)
        logger.debug(
            "heslar.ruian_sync.kotva_shp.urci_kotvu.den",
            extra={"day": den.isoformat(), "count": vysledek.obsazeno, "missing": len(vysledek.chybi)},
        )
        if vysledek.je_dukaz:
            return UrceniKotvy(kotva=den, dny=dny)
    return UrceniKotvy(kotva=None, dny=dny)

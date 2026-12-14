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

Kotva se proto určuje z obsahu: změny krajů, okresů a katastrů z denních
změnových souborů se porovnají se SHP a kotvou je poslední den, jehož změny
SHP obsahuje všechny. Dny po ní denní sync znovu aplikuje – zopakování změny,
kterou data už mají, je neškodné.

Postup (:func:`urci_kotvu`) jde od posledního dne zpět:

* u každého dne se posuzují jen prvky, které se v pozdějších dnech už
  neměnily – jejich stav v SHP určuje nejpozdější změna, ne tahle;
* změna je **obsažena** podle :func:`_je_obsazena`: prvek s novou hranicí
  musí mít v SHP shodnou hranici (:func:`hranice_se_shoduji`), shodný název
  i nadřazený prvek (kraj u okresu, okres u katastru); zaniklý prvek
  a katastr bez hranice (kandidát zrušení) v SHP chybět musí; odmítnutou
  hranici ověřit nejde a změna se bere jako chybějící;
* první den (od konce), ve kterém je obsažená každá posuzovaná změna a aspoň
  jedna taková je, je kotva. Den, ve kterém některá chybí, se zapíše
  a hledá se dál zpět.

Dny bez změnového souboru (HTTP 404) a dny bez posuzované změny důkazem
nejsou, kotvou se nestanou a přeskočí se. Kotva je tak nanejvýš opatrná:
dřívější kotva jen způsobí opakování dní, pozdější by změny tiše ztratila.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from django.contrib.gis.geos import GEOSGeometry
from heslar.ruian_sync.provider import (
    EVENT_DELETE,
    EVENT_UPSERT,
    LEVEL_KATASTR,
    LEVEL_KRAJ,
    LEVEL_OKRES,
    RuianChangeEvent,
)

logger = logging.getLogger(__name__)

#: Kolik dní zpět od posledního dne se hledá kotva. Archiv z 12. 10. 2026 byl
#: o 8–10 dní pozadu; tři týdny dávají rezervu a pořád jde jen o desítky MB.
OKNO_OVERENI_DNU = 21

#: Plocha symetrického rozdílu (m²), pod kterou se hranice považují za
#: shodné, i když se liší zápis (počátek prstence, pořadí částí, zaokrouhlení).
#: Skutečné změny hranic mají jednotky až tisíce m².
_TOLERANCE_PLOCHY_M2 = 0.01

#: Úrovně v pořadí, v jakém se posuzují a vypisují.
_UROVNE = (LEVEL_KRAJ, LEVEL_OKRES, LEVEL_KATASTR)

#: Označení úrovně ve výpisu příkazu.
_POPIS_UROVNE = {LEVEL_KRAJ: "kraj", LEVEL_OKRES: "okres", LEVEL_KATASTR: "KÚ"}

#: Druhy posuzovaných změn – viz :func:`_posledni_zmeny`.
_HRANICE = "hranice"
_ATRIBUTY = "atributy"
_ZANIK = "zanik"
_NEOVERITELNA = "neoveritelna"


@dataclass
class PrvekShp:
    """
    Stav jednoho prvku (kraje, okresu, katastru) v SHP.

    :param nazev: Název prvku.
    :param nadrazeny_kod: Kód kraje u okresu, kód okresu u katastru, ``None``
        u kraje nebo když ho vrstva nemá.
    :param hranice_wkt: Hranice v záporné EPSG:5514, nebo ``None``, když prvek
        ve vrstvě je, ale jeho geometrii převést nejde.
    """

    nazev: str
    nadrazeny_kod: Optional[int]
    hranice_wkt: Optional[str]


@dataclass
class _Zmena:
    """
    Posuzovaná změna jednoho prvku ze změnového souboru.

    :param druh: :data:`_HRANICE`, :data:`_ATRIBUTY`, :data:`_ZANIK` nebo
        :data:`_NEOVERITELNA`.
    :param nazev: Nový název (u :data:`_HRANICE` a :data:`_ATRIBUTY`).
    :param nadrazeny_kod: Nový nadřazený prvek, ``None`` nebo ``0``, když ho
        změnový soubor neuvádí.
    :param hranice_wkt: Nová hranice (jen u :data:`_HRANICE`).
    """

    druh: str
    nazev: Optional[str] = None
    nadrazeny_kod: Optional[int] = None
    hranice_wkt: Optional[str] = None


@dataclass
class VysledekDne:
    """
    Výsledek porovnání jednoho změnového souboru se SHP.

    :param den: Den změnového souboru.
    :param soubor: ``False``, když změnový soubor pro den neexistuje (HTTP 404).
    :param obsazeno: Počet posuzovaných změn, které SHP obsahuje.
    :param chybi: Změny, které SHP neobsahuje, jako dvojice ``(úroveň, kód)``.
    """

    den: date
    soubor: bool = True
    obsazeno: int = 0
    chybi: List[Tuple[str, int]] = field(default_factory=list)

    @property
    def je_dukaz(self) -> bool:
        """
        Zda den dokládá, že SHP obsahuje jeho změny.

        :return: ``True``, když je posuzovaná aspoň jedna změna a žádná nechybí.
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
                stav = "žádná posuzovaná změna"
            else:
                stav = f"v SHP {d.obsazeno}, chybí {len(d.chybi)}"
                if d.chybi:
                    priklady = ", ".join(f"{_POPIS_UROVNE[u]} {k}" for u, k in d.chybi[:5])
                    stav += f" (např. {priklady})"
            radky.append(f"    {d.den.isoformat()}: {stav}")
        return "\n".join(radky)


def hranice_se_shoduji(wkt_a: str, wkt_b: str) -> bool:
    """
    Porovná dvě hranice prvku, každou z jiného zdroje (VFR, SHP).

    Zdroje zapisují tutéž hranici různě (počátek prstence, pořadí částí,
    zaokrouhlení), proto se nesrovnává text. Shoda je, když jsou geometrie
    shodné s tolerancí 1 mm, nebo když je plocha jejich symetrického rozdílu
    pod :data:`_TOLERANCE_PLOCHY_M2`. Samotná shoda množiny vrcholů nestačí –
    tytéž vrcholy spojené v jiném pořadí ohraničují jinou plochu.

    :param wkt_a: WKT první hranice v EPSG:5514 (záporná forma).
    :param wkt_b: WKT druhé hranice v téže formě.
    :return: ``True``, když jde o tutéž hranici; nevalidní geometrie, nad
        kterou GEOS rozdíl nespočítá, je neshoda.
    """
    a = GEOSGeometry(wkt_a, srid=5514)
    b = GEOSGeometry(wkt_b, srid=5514)
    if a.equals_exact(b, 0.001):
        return True
    try:
        return a.sym_difference(b).area < _TOLERANCE_PLOCHY_M2
    except Exception:  # noqa: BLE001 — nevalidní geometrie se bere jako neshoda
        return False


def _nadrazeny_kod(level: str, payload) -> Optional[int]:
    """
    Vrátí kód nadřazeného prvku z DTO změnového souboru.

    :param level: Úroveň prvku.
    :param payload: DTO z :class:`~heslar.ruian_sync.provider.RuianChangeEvent`.
    :return: Kód kraje u okresu, kód okresu u katastru, jinak ``None``.
    """
    if level == LEVEL_OKRES:
        return getattr(payload, "kraj_kod", None)
    if level == LEVEL_KATASTR:
        return getattr(payload, "okres_kod", None)
    return None


def _posledni_zmeny(udalosti: Iterable[RuianChangeEvent]) -> Dict[Tuple[str, int], _Zmena]:
    """
    Převede události jednoho dne na posuzované změny krajů, okresů a katastrů.

    Každá událost dá změnu, žádná se nevynechá:

    * ``delete`` → zánik prvku;
    * ``upsert`` s hranicí → nová hranice a atributy;
    * ``upsert`` s odmítnutou hranicí (``hranice_odmitnuta``) → změnu ověřit
      nejde; denní sync v tom případě ponechá starou hranici, SHP ji může mít
      jinou;
    * ``upsert`` katastru bez hranice → kandidát zrušení, stejně jako ho
      vyhodnocuje denní sync (``_vyhodnot_katastry_bez_hranice``);
    * ``upsert`` kraje nebo okresu bez hranice → změna atributů.

    Události se konzumují jedním průchodem, takže stačí i generátor
    z parseru, který drží v paměti jen rozpracovaný element.

    :param udalosti: Události změnového souboru.
    :return: ``(úroveň, kód)`` → změna; při více událostech téhož prvku platí
        poslední.
    """
    zmeny: Dict[Tuple[str, int], _Zmena] = {}
    for ev in udalosti:
        if ev.level not in _POPIS_UROVNE:
            continue
        klic = (ev.level, ev.kod)
        p = ev.payload
        if ev.event_type == EVENT_DELETE:
            zmeny[klic] = _Zmena(druh=_ZANIK)
        elif ev.event_type != EVENT_UPSERT:
            zmeny[klic] = _Zmena(druh=_NEOVERITELNA)
        elif getattr(p, "hranice_odmitnuta", False):
            zmeny[klic] = _Zmena(druh=_NEOVERITELNA)
        elif getattr(p, "hranice_wkt", None):
            zmeny[klic] = _Zmena(
                druh=_HRANICE,
                nazev=p.nazev,
                nadrazeny_kod=_nadrazeny_kod(ev.level, p),
                hranice_wkt=p.hranice_wkt,
            )
        elif ev.level == LEVEL_KATASTR:
            zmeny[klic] = _Zmena(druh=_ZANIK)
        else:
            zmeny[klic] = _Zmena(druh=_ATRIBUTY, nazev=p.nazev, nadrazeny_kod=_nadrazeny_kod(ev.level, p))
    return zmeny


def _je_obsazena(zmena: _Zmena, prvek: Optional[PrvekShp]) -> bool:
    """
    Rozhodne, zda SHP obsahuje změnu ze změnového souboru.

    :param zmena: Posuzovaná změna.
    :param prvek: Stav prvku v SHP, nebo ``None``, když ve vrstvě není.
    :return: ``True``, když stav v SHP odpovídá stavu po změně. Zánik je
        obsažen jen tehdy, když prvek ve vrstvě opravdu chybí – prvek, jehož
        geometrii převést nejde, ve vrstvě je. Nadřazený prvek se porovnává,
        jen když ho uvádí změnový soubor (u katastrů v jiné obci než změněné
        ho parser nezná).
    """
    if zmena.druh == _ZANIK:
        return prvek is None
    if zmena.druh == _NEOVERITELNA or prvek is None:
        return False
    if (zmena.nazev or "").strip() != (prvek.nazev or "").strip():
        return False
    if zmena.nadrazeny_kod and prvek.nadrazeny_kod and zmena.nadrazeny_kod != prvek.nadrazeny_kod:
        return False
    if zmena.druh == _ATRIBUTY:
        return True
    return bool(prvek.hranice_wkt) and hranice_se_shoduji(zmena.hranice_wkt, prvek.hranice_wkt)


def urci_kotvu(
    posledni_den: date,
    nacti_den: Callable[[date], Optional[Iterable[RuianChangeEvent]]],
    prvky_shp: Callable[[str, Iterable[int]], Dict[int, PrvekShp]],
    *,
    okno_dnu: int = OKNO_OVERENI_DNU,
) -> UrceniKotvy:
    """
    Najde poslední den, jehož změny krajů, okresů a katastrů SHP obsahuje.

    Postup popisuje docstring modulu. Hledá se od ``posledni_den`` nejvýš
    ``okno_dnu`` dní zpět a skončí u prvního dne, který je důkazem.

    :param posledni_den: Nejpozdější den, jehož změnový soubor se prohlédne –
        typicky den vygenerování archivu.
    :param nacti_den: Vrátí události změnového souboru pro den, nebo ``None``,
        když soubor neexistuje. Události se projdou hned a jen jednou.
    :param prvky_shp: Pro úroveň a kódy vrátí stav prvků v SHP
        (:class:`PrvekShp`); kód, který ve vrstvě není, ve výsledku chybí.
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
        posuzovane = {klic: z for klic, z in zmeny.items() if klic not in zmenene_pozdeji}
        zmenene_pozdeji.update(zmeny)
        vysledek = VysledekDne(den=den)
        for level in _UROVNE:
            kody = sorted(kod for (lvl, kod) in posuzovane if lvl == level)
            if not kody:
                continue
            shp = prvky_shp(level, kody)
            for kod in kody:
                if _je_obsazena(posuzovane[(level, kod)], shp.get(kod)):
                    vysledek.obsazeno += 1
                else:
                    vysledek.chybi.append((level, kod))
        dny.append(vysledek)
        logger.debug(
            "heslar.ruian_sync.kotva_shp.urci_kotvu.den",
            extra={"day": den.isoformat(), "count": vysledek.obsazeno, "missing": len(vysledek.chybi)},
        )
        if vysledek.je_dukaz:
            return UrceniKotvy(kotva=den, dny=dny)
    return UrceniKotvy(kotva=None, dny=dny)

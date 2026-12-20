"""
Určení kotvy plného synchu podle obsahu SHP archivu ``1.zip``.

Kotva ``RuianSyncRun.data_valid_to`` říká, do kterého dne včetně jsou změny
RÚIAN v datech; denní sync pokračuje dnem po ní. Z ``1.zip`` samotného ale
stav dat zjistit nejde: archiv má stálou URL a nedatovaný název a časy
souborů uvnitř říkají jen to, kdy ho ČÚZK vygeneroval. Porovnání se stavovými
a změnovými VFR (issue #372, prosinec 2026) ukázalo, že to nestačí:

* archivy vygenerované 10. 11., 9. 12. a 11. 12. 2026 obsahovaly změny až do
  dne vygenerování včetně,
* archiv vygenerovaný 12. 10. 2026 obsahoval jen změny do 2. 10. – data
  byla o 8–10 dní starší, než napovídaly časy souborů. Kotva 11. 10.
  odvozená z času proto přeskočila změny z 5.–10. 10. a pokrytí na testu
  se rozpadlo (díry a ``TopologyException`` v ``ST_CoverageUnion``).

Kotva se proto určuje z obsahu: změny krajů, okresů a katastrů z denních
změnových souborů se porovnají se SHP. Dny po kotvě denní sync znovu
aplikuje – zopakování změny, kterou data už mají, je neškodné.

Postup (:func:`urci_kotvu`) prohlédne **celé okno** dní od posledního zpět:

* u každého dne se posuzují jen prvky, které se v pozdějších dnech už
  neměnily – jejich stav v SHP určuje nejpozdější změna, ne tahle. Pozdější
  změna, u které není jisté, že ji denní sync použije, dřívější nepřebije
  (:func:`_sync_ji_pouzije`): odmítnutou nebo nečitelnou hranici nepoužije
  nikdy, zánik jen někdy (katastr bez hranice zruší jen při dostatečném
  pokrytí sousedy, smazání jen tehdy, když mu nebrání odkazy). Zánik proto
  dřívější změnu nepřebije nikdy – ani u prvku, který v SHP chybí: chybí
  v něm i prvek, který vznikl až po stavu SHP, a jeho vznik musí zůstat
  posouzený jako chybějící;
* každá změna se posoudí (:func:`_posud_zmenu`) jako **obsažená**,
  **chybějící** nebo **neprůkazná**. Nová hranice katastru je obsažená, když
  SHP má shodnou hranici (:func:`hranice_se_shoduji`), název i okres.
  Zánik (i katastru bez hranice) chybí, když prvek v SHP pořád je; když
  v SHP není, je neprůkazný – nepřítomnost je i stav před vznikem prvku,
  který vznikl po stavu SHP. Odmítnutou hranici katastru ověřit nejde –
  chybí vždy;
* u **krajů a okresů** se porovnává jen název a nadřazený kraj: neshoda
  chybí, shoda je neprůkazná. Jejich hranice v SHP se od VFR liší i pro týž
  stav – v archivu z 9. 12. 2026 u 28 z 90 krajů a okresů o 0,01–3 m²
  (pár vrcholů navíc nebo méně), přestože delta z 30. 11. se stavovým
  souborem ST_UKSH k témuž dni souhlasila přesně. Hranice krajů a okresů se
  ale skládají z hranic katastrů a jejich změnu dokládá ověření katastrů
  téhož dne;
* **důkazem** je den s aspoň jednou obsaženou a žádnou chybějící změnou;
* kotvou je poslední důkazní den **před nejstarším dnem s chybějící
  změnou** (bez chybějící změny poslední důkazní den vůbec). Samotný
  důkazní den totiž nestačí: změna, která porovnávaný stav nezměnila
  (jiný definiční bod, stejné atributy), sedí i na starší SHP. Den
  s chybějící změnou ale dokládá, že SHP je starší, a kotva musí ležet před
  ním.

Dny bez změnového souboru (HTTP 404) a dny bez posuzované změny důkazem
nejsou. Kotva je tak nanejvýš opatrná: dřívější kotva jen způsobí opakování
dní, pozdější by změny tiše ztratila.

Rozhodnutí o zrušení katastru bez hranice tu záměrně není stejné jako v denním
syncu (``syncer._vyhodnot_katastry_bez_hranice`` ho ruší jen při dostatečném
pokrytí sousedy): obě odchylky jsou bezpečné. Katastr, který denní sync
ponechá a SHP má, den zablokuje – kotva vyjde dřív a den se zopakuje;
katastr, který v SHP chybí, je neprůkazný a den nedoloží.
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

#: Kolik dní zpět od posledního dne se prohlíží. Archiv z 12. 10. 2026 byl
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

#: Výsledky posouzení změny – viz :func:`_posud_zmenu`.
_OBSAZENA = "obsazena"
_CHYBI = "chybi"
_NEPRUKAZNA = "neprukazna"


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

    :param druh: :data:`_HRANICE` (katastr), :data:`_ATRIBUTY` (kraj, okres),
        :data:`_ZANIK` nebo :data:`_NEOVERITELNA`.
    :param nazev: Nový název (u :data:`_HRANICE` a :data:`_ATRIBUTY`).
    :param nadrazeny_kod: Nový nadřazený prvek, ``None`` nebo ``0``, když ho
        změnový soubor neuvádí.
    :param hranice_wkt: Nová hranice (u :data:`_HRANICE`).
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
    :param neprukazne: Počet změn, které SHP nevyvrací, ale ani nedokládá –
        zánik prvku, který v SHP není, a kraj či okres se shodnými atributy.
    :param chybi: Změny, které SHP neobsahuje, jako dvojice ``(úroveň, kód)``.
    """

    den: date
    soubor: bool = True
    obsazeno: int = 0
    neprukazne: int = 0
    chybi: List[Tuple[str, int]] = field(default_factory=list)

    @property
    def je_dukaz(self) -> bool:
        """
        Zda den dokládá, že SHP obsahuje jeho změny.

        :return: ``True``, když je aspoň jedna změna obsažená a žádná nechybí.
        """
        return self.obsazeno > 0 and not self.chybi


@dataclass
class UrceniKotvy:
    """
    Výsledek hledání kotvy podle obsahu SHP.

    :param kotva: Poslední důkazní den před nejstarším dnem s chybějící
        změnou, nebo ``None``, když v okně takový den není.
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
            elif not d.obsazeno and not d.chybi and not d.neprukazne:
                stav = "žádná posuzovaná změna"
            else:
                stav = f"v SHP {d.obsazeno}, chybí {len(d.chybi)}"
                if d.neprukazne:
                    stav += f", neprůkazné {d.neprukazne}"
                if d.chybi:
                    priklady = ", ".join(f"{_POPIS_UROVNE[u]} {k}" for u, k in d.chybi[:5])
                    stav += f" (např. {priklady})"
            if d.den == self.kotva:
                stav += "  <- kotva"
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
    :return: ``True``, když jde o tutéž hranici. Geometrie, kterou GEOS
        nepřijme (krátký prstenec, nekonečné souřadnice) nebo nad kterou rozdíl
        nespočítá, je neshoda – den pak nedoloží, ale určení kotvy nespadne.
    """
    try:
        a = GEOSGeometry(wkt_a, srid=5514)
        b = GEOSGeometry(wkt_b, srid=5514)
        if a.equals_exact(b, 0.001):
            return True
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
    * ``upsert`` katastru s odmítnutou hranicí (``hranice_odmitnuta``) →
      ověřit nejde; denní sync v tom případě ponechá starou hranici, SHP ji
      může mít jinou;
    * ``upsert`` katastru bez hranice → zánik (kandidát zrušení);
    * ``upsert`` kraje nebo okresu → změna atributů; hranice se u nich se
      SHP neporovnává (viz docstring modulu), takže na tom, zda ji parser
      odmítl, nezáleží.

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
        elif ev.level != LEVEL_KATASTR:
            zmeny[klic] = _Zmena(druh=_ATRIBUTY, nazev=p.nazev, nadrazeny_kod=_nadrazeny_kod(ev.level, p))
        elif getattr(p, "hranice_odmitnuta", False):
            zmeny[klic] = _Zmena(druh=_NEOVERITELNA)
        elif getattr(p, "hranice_wkt", None):
            zmeny[klic] = _Zmena(
                druh=_HRANICE,
                nazev=p.nazev,
                nadrazeny_kod=_nadrazeny_kod(ev.level, p),
                hranice_wkt=p.hranice_wkt,
            )
        else:
            zmeny[klic] = _Zmena(druh=_ZANIK)
    return zmeny


def _sync_ji_pouzije(zmena: _Zmena) -> bool:
    """
    Zda denní sync změnu jistě použije, a přebije tak dřívější změny téhož prvku.

    :param zmena: Změna ze změnového souboru.
    :return: ``False`` pro neověřitelnou změnu (odmítnutá hranice katastru)
        a pro hranici, kterou GEOS nepřečte – denní sync u obou ponechá
        dosavadní hranici (``syncer._upsert_katastr``). ``False`` i pro
        každý zánik, protože jeho výsledek předem jistý není: katastr bez
        hranice ruší denní sync jen při dostatečném pokrytí sousedy
        (``syncer._vyhodnot_katastry_bez_hranice``) a smazání provede, pokud
        mu nebrání odkazy (``syncer._delete_katastr``). Nepřítomnost prvku
        v SHP to nerozhodne – může jít i o prvek, který vznikl až po stavu
        SHP a pak zanikl; kdyby zánik přebil jeho vznik, kotva by vznik
        přeskočila. Kde zánik proběhl, je posouzení dřívější změny jen
        opatrnější – kotva vyjde nanejvýš dřív. Jinak ``True``.
    """
    if zmena.druh in (_NEOVERITELNA, _ZANIK):
        return False
    if zmena.druh == _HRANICE:
        try:
            GEOSGeometry(zmena.hranice_wkt, srid=5514)
        except Exception:  # noqa: BLE001 — nečitelná hranice se nepoužije
            return False
    return True


def _posud_zmenu(zmena: _Zmena, prvek: Optional[PrvekShp]) -> str:
    """
    Posoudí, zda SHP obsahuje změnu ze změnového souboru.

    :param zmena: Posuzovaná změna.
    :param prvek: Stav prvku v SHP, nebo ``None``, když ve vrstvě není.
    :return: :data:`_OBSAZENA`, :data:`_CHYBI`, nebo :data:`_NEPRUKAZNA` pro
        zánik prvku, který v SHP není (zanikl, nebo vznikl až po stavu SHP),
        a pro kraj či okres se shodným názvem a krajem.
        Prvek, jehož geometrii převést nejde, ve vrstvě je. Nadřazený prvek se
        porovnává, když ho uvádí změnový soubor (u katastrů v jiné obci než
        změněné ho parser nezná); když ho uvádí a SHP ne, je to neshoda.
    """
    if zmena.druh == _ZANIK:
        return _NEPRUKAZNA if prvek is None else _CHYBI
    if zmena.druh == _NEOVERITELNA or prvek is None:
        return _CHYBI
    if (zmena.nazev or "").strip() != (prvek.nazev or "").strip():
        return _CHYBI
    if zmena.nadrazeny_kod and zmena.nadrazeny_kod != prvek.nadrazeny_kod:
        return _CHYBI
    if zmena.druh == _ATRIBUTY:
        return _NEPRUKAZNA
    if prvek.hranice_wkt and hranice_se_shoduji(zmena.hranice_wkt, prvek.hranice_wkt):
        return _OBSAZENA
    return _CHYBI


def urci_kotvu(
    posledni_den: date,
    nacti_den: Callable[[date], Optional[Iterable[RuianChangeEvent]]],
    prvky_shp: Callable[[str, Iterable[int]], Dict[int, PrvekShp]],
    *,
    okno_dnu: int = OKNO_OVERENI_DNU,
) -> UrceniKotvy:
    """
    Najde poslední den, jehož změny krajů, okresů a katastrů SHP obsahuje.

    Postup popisuje docstring modulu. Prohlédne se vždy celé okno
    ``okno_dnu`` dní od ``posledni_den`` zpět – nejstarší den s chybějící
    změnou může ležet i před prvním důkazním dnem.

    :param posledni_den: Nejpozdější den, jehož změnový soubor se prohlédne –
        typicky den vygenerování archivu.
    :param nacti_den: Vrátí události změnového souboru pro den, nebo ``None``,
        když soubor neexistuje. Události se projdou hned a jen jednou.
    :param prvky_shp: Pro úroveň a kódy vrátí stav prvků v SHP
        (:class:`PrvekShp`); kód, který ve vrstvě není, ve výsledku chybí.
    :param okno_dnu: Kolik dní prohlédnout.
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
        vysledek = VysledekDne(den=den)
        for level in _UROVNE:
            kody = sorted(kod for (lvl, kod) in posuzovane if lvl == level)
            if not kody:
                continue
            shp = prvky_shp(level, kody)
            for kod in kody:
                # Dřívější změnu prvku přebije jen pozdější změna, kterou denní
                # sync jistě použije – jinak rozhoduje dřívější a musí se posoudit.
                if _sync_ji_pouzije(posuzovane[(level, kod)]):
                    zmenene_pozdeji.add((level, kod))
                posudek = _posud_zmenu(posuzovane[(level, kod)], shp.get(kod))
                if posudek == _OBSAZENA:
                    vysledek.obsazeno += 1
                elif posudek == _NEPRUKAZNA:
                    vysledek.neprukazne += 1
                else:
                    vysledek.chybi.append((level, kod))
        dny.append(vysledek)
        logger.debug(
            "heslar.ruian_sync.kotva_shp.urci_kotvu.den",
            extra={"day": den.isoformat(), "count": vysledek.obsazeno, "missing": len(vysledek.chybi)},
        )

    dny_s_chybou = [d.den for d in dny if d.chybi]
    hranice = min(dny_s_chybou) if dny_s_chybou else None
    dukazy = [d.den for d in dny if d.je_dukaz and (hranice is None or d.den < hranice)]
    return UrceniKotvy(kotva=max(dukazy) if dukazy else None, dny=dny)

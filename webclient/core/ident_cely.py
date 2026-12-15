import logging
import re
from typing import Iterable, Optional, Type

from adb.models import Adb, AdbSekvence, Kladysm5, VyskovyBod
from arch_z.models import ArcheologickyZaznam
from core.constants import DOKUMENT_CAST_RELATION_TYPE, IDENTIFIKATOR_DOCASNY_PREFIX
from core.exceptions import (
    MaximalEventCount,
    MaximalIdentNumberError,
    NeznamaGeometrieError,
    PianNotInKladysm5Error,
)
from core.repository_connector import FedoraTransaction
from dj.models import DokumentacniJednotka
from django.contrib.gis.db.models.functions import Centroid
from django.contrib.gis.geos import LineString, Point, Polygon
from django.db import connection, connections
from django.db.models import Q
from django.shortcuts import get_object_or_404
from dokument.models import Dokument, Let
from ez.models import ExterniZdroj
from heslar.hesla import HESLAR_DOKUMENT_RADA
from heslar.models import Heslar, RuianKatastr, RuianKraj, RuianOkres
from komponenta.models import Komponenta, KomponentaVazby
from pas.models import SamostatnyNalez
from pian.models import Pian
from projekt.models import Projekt
from uzivatel.models import Organizace, Osoba, User
from xml_generator.models import ModelWithMetadata

logger = logging.getLogger(__name__)


def get_next_sequence(sequence_name: str) -> str:
    """
    Vrací next sequence.

    :param sequence_name: Textový název nebo klíč ``sequence_name`` používaný v rámci operace.
    :return: Načtená data odpovídající zadaným vstupům.
    """
    query = "select nextval(%s)"
    cursor = connections["urgent"].cursor()
    cursor.execute(query, [sequence_name])
    return cursor.fetchone()[0]


def get_uzemni_prislusnost_q(oblasti: Iterable[str], lookup: str = "ident_cely") -> Q:
    """
    Sestaví podmínku pro filtrování podle územní příslušnosti.

    Příslušnost určuje pouze úvodní segment identifikátoru: ``C-`` nebo ``X-C-`` pro Čechy,
    ``M-`` nebo ``X-M-`` pro Moravu a Slezsko. Pozdější výskyty a úvodní ``3D-`` se neberou v úvahu.

    :param oblasti: Vybrané oblasti (``OBLAST_CECHY``, ``OBLAST_MORAVA``).
    :param lookup: Cesta v ORM k poli s identifikátorem.

        :return: Sjednocení prefixových podmínek; pro prázdný výběr prázdný objekt ``Q``.
    """
    query = Q()
    for oblast in oblasti:
        for prefix in (f"{oblast}-", f"{IDENTIFIKATOR_DOCASNY_PREFIX}{oblast}-"):
            query |= Q(**{f"{lookup}__startswith": prefix})
    return query


def get_temporary_project_ident(region: str) -> str:
    """
    Metoda pro výpočet dočasného identu projektu. Přiděluje se pro projekty vytvoření v rámci oznámení.

    Logika složení je: "X-" + region (M nebo C) + "-" + 9místné číslo (id ze sequence projekt_xident_seq doplněno na 9 čísel nulama)
    Příklad: "X-M-000001234"

    :param region: Parametr ``region`` vstupuje do návratové hodnoty.
    :return: Vrací výsledek operace.
    """
    id_number = f"{get_next_sequence('projekt_xident_seq'):09}"
    return "X-" + region + "-" + id_number


def get_project_event_ident(project: Projekt) -> Optional[str]:
    """
    Metoda pro výpočet identu projektové akce.

    Logika složení je: ident_cely projektu + "A" + pořadové číslo akce v rámci projektu
    doplněné na 2 číslice nulami. Historické akce označené jedním písmenem (A–Z)
    se do pořadí nezapočítávají, nová řada čísel začíná vždy od "A01".
    Při překročení maxima akcí na projekt (99) se uživateli na web vrátí chybová hláška.
    Příklad: "M-202100034A01"

    :param project: Parametr ``project`` pracuje se s atributy ``ident_cely``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
    :return: Vrací výsledek operace.

        :raises MaximalEventCount: Vyvolá se při vyčerpání všech pořadových čísel akcí projektu.
    """
    MAXIMAL_PROJECT_EVENTS: int = 99
    last_digit_count = 2
    if not project.ident_cely:
        logger.error("core.ident_cely.get_project_event_ident.error", extra={"error": "Project is missing ident_cely"})
        return None
    with connection.cursor() as cursor:
        predicate = project.ident_cely + "%"
        query = (
            "select id, ident_cely from public.archeologicky_zaznam where ident_cely like %s order by ident_cely desc"
        )
        cursor.execute(query, [predicate])
        idents = {row[1] for row in cursor.fetchall()}  # Předpoklad: druhý sloupec je `ident_cely`.
    suffix_pattern = re.compile(rf"^A(\d{{{last_digit_count}}})$")
    max_count = 0
    for ident in idents:
        match = suffix_pattern.match(ident[len(project.ident_cely) :])
        if match:
            max_count = max(max_count, int(match.group(1)))
    # Obsazená čísla se přeskakují, aby se předešlo kolizi s importovanými identifikátory.
    for number in range(max_count + 1, MAXIMAL_PROJECT_EVENTS + 1):
        ident = project.ident_cely + "A" + str(number).zfill(last_digit_count)
        if ident not in idents:
            return ident
    logger.error(
        "core.ident_cely.get_project_event_ident.error",
        extra={"error": f"Maximal number of project events is {MAXIMAL_PROJECT_EVENTS}."},
    )
    raise MaximalEventCount(MAXIMAL_PROJECT_EVENTS)


#: Tvar permanentního identifikátoru dokumentu, např. "M-DD-202100034". Dvojice nečíselných znaků
#: v řadě záměrně vylučuje řadu 3D, která má vlastní formulář pro zápis. Pořadové číslo nesmí být
#: nulové – sekvence začínají od 1 a hledání mezer v ``Dokument.set_permanent_ident_cely`` by na
#: identifikátoru s nulovým pořadím selhalo. ``re.ASCII`` zajišťuje, že ``\d`` přijme jen číslice 0–9,
#: ne jejich unicodové obdoby, které by prošly kontrolou jedinečnosti jako jiný řetězec.
DOKUMENT_IDENT_REGEX = re.compile(r"(?P<region>C|M)-(?P<rada>\D{2})-(?P<rok>\d{4})(?P<poradi>(?!0{5})\d{5})", re.ASCII)


def get_dokument_rada_from_ident(ident_cely: str) -> Optional[Heslar]:
    """
    Vrátí heslo řady dokumentu odvozené z permanentního identifikátoru dokumentu.

    Používá se při zápisu dokumentu pod ručně zadaným identifikátorem (#3421), kdy se řada
    neurčuje z nastavení, ale musí odpovídat zadanému identifikátoru.

    :param ident_cely: Permanentní identifikátor dokumentu, např. "M-DD-202100034".
    :return: Heslo řady dokumentu, nebo ``None`` pokud identifikátor neodpovídá tvaru
        permanentního identu dokumentu nebo jeho řada v hesláři neexistuje.
    """
    match = DOKUMENT_IDENT_REGEX.fullmatch(ident_cely or "")
    if not match:
        return None
    return Heslar.objects.filter(nazev_heslare=HESLAR_DOKUMENT_RADA, zkratka=match.group("rada")).first()


def get_dokument_region_from_ident(ident_cely: str) -> Optional[str]:
    """
    Vrátí prefix regionu odvozený z permanentního identifikátoru dokumentu.

    Používá se při zápisu dokumentu pod ručně zadaným identifikátorem (#3421) pro kontrolu, že se
    region v identifikátoru shoduje s regionem zvoleným ve formuláři, resp. s regionem nadřazeného
    záznamu. Tvar prefixu ("C-" nebo "M-") odpovídá hodnotám pole ``region``.

    :param ident_cely: Permanentní identifikátor dokumentu, např. "M-DD-202100034".
    :return: Prefix regionu včetně pomlčky, nebo ``None`` pokud identifikátor neodpovídá tvaru
        permanentního identu dokumentu.
    """
    match = DOKUMENT_IDENT_REGEX.fullmatch(ident_cely or "")
    if not match:
        return None
    return match.group("region") + "-"


def get_temp_dokument_ident(rada, region):
    """
    Metoda pro výpočet dočasného identu dokumentu.

    Logika složení je: "X-" + region (M nebo C) + "-" + řada (TX/DD/3D) + "-" 9místné číslo (ID ze sekvence dokument_xident_seq doplněné na 9 číslic nulami)
    Příklad: "X-M-TX-000000034"

    :param rada: Parametr ``rada`` se předává do volání ``str()``.
    :param region: Parametr ``region`` se předává do volání ``str()``.

        :return: Vrací hodnotu podle větve zpracování.
    """
    sequence = f"{get_next_sequence('dokument_xident_seq'):09}"
    prefix = str(IDENTIFIKATOR_DOCASNY_PREFIX + region + rada + "-")
    return prefix + sequence


def get_cast_dokumentu_ident(dokument: Dokument) -> str:
    """
    Metoda pro výpočet identu části dokumentu.

    Logika složení je: ident_cely dokumentu + "-D" + pořadové číslo části per dokument doplněno na 3 číslice nulami.
    Při překročení maxima DJ u dokumentu (999) se uživateli na web vrátí chybová hláška.
    Příklad: "M-DD-202100034-D001"

    :param dokument: Parametr ``dokument`` pracuje se s atributy ``casti``, ``ident_cely``.
    :return: Vrací výsledek operace.

        :raises MaximalIdentNumberError: Vyvolá se při splnění podmínky ``max_count < MAXIMUM``.
    """
    MAXIMUM: int = 999
    last_digit_count = 3
    max_count = 0
    d = dokument.casti.all().order_by("-ident_cely")
    if d.exists():
        max_count = int(d[0].ident_cely[-last_digit_count:])
    doc_ident = dokument.ident_cely
    if max_count < MAXIMUM:
        ident = doc_ident + "-D" + str(max_count + 1).zfill(last_digit_count)
        return ident
    else:
        logger.error(
            "core.ident_cely.get_cast_dokumentu_ident.maximal_number_document_part", extra={"maximum": str(MAXIMUM)}
        )
        raise MaximalIdentNumberError(max_count)


def get_dj_ident(event: ArcheologickyZaznam) -> str:
    """
    Metoda pro výpočet identu dokumentační jednotky akce.

    Logika složení je: ident_cely arch záznamu + "-D" + pořadové číslo DJ per arch záznam doplněno na 2 číslice nulami.
    Při překročení maxima DJ u archeologického záznamu (99) se uživateli na web vrátí chybová hláška.
    Příklad: "M-202100034A01-D01"

    :param event: Parametr ``event`` pracuje se s atributy ``dokumentacni_jednotky_akce``, ``ident_cely``.
    :return: Vrací výsledek operace.

        :raises MaximalIdentNumberError: Vyvolá se při splnění podmínky ``max_count < MAXIMAL_EVENT_DJS``.
    """
    MAXIMAL_EVENT_DJS: int = 99
    dj_last_digit_count = 2
    max_count = 0
    dj = event.dokumentacni_jednotky_akce.all().order_by("-ident_cely")
    if dj.exists():
        max_count = int(dj[0].ident_cely[-dj_last_digit_count:])
    event_ident = event.ident_cely
    if max_count < MAXIMAL_EVENT_DJS:
        ident = event_ident + "-D" + str(max_count + 1).zfill(dj_last_digit_count)
        return ident
    else:
        logger.error("core.ident_cely.get_dj_ident.maximal_number_dj", extra={"maximum": str(MAXIMAL_EVENT_DJS)})
        raise MaximalIdentNumberError(max_count)


def get_komponenta_ident(zaznam: ArcheologickyZaznam | Dokument, fedora_transaction: FedoraTransaction) -> str:
    """
    Vypočítá identifikátor komponenty pro dokumentační jednotku nebo dokument.

    Logika složení je: ident_cely arch záznamu nebo dokumentu + "-K" + pořadové číslo komponenty per záznam doplněno na 3 číslice nulami.
    Při překročení maxima komponent u záznamu (999) se uživateli na web vrátí chybová hláška.
    Příklad: "M-202100034A01-K001", "M-DD-202100034-K001"

    :param zaznam: Archeologický záznam nebo dokument k zpracování.
    :param fedora_transaction: Aktivní transakce Fedora pro práci s repozitářem.
    :return: Vygenerovaný identifikátor komponenty.
    :raises MaximalIdentNumberError: Vyvolá se při překročení maxima komponent (999).
    """
    MAXIMAL_KOMPONENTAS: int = 999
    last_digit_count = 3
    max_count = 0
    if isinstance(zaznam, ArcheologickyZaznam):
        for dj in zaznam.dokumentacni_jednotky_akce.all():
            dj.active_transaction = fedora_transaction
            if dj.komponenty is None:
                k = KomponentaVazby(typ_vazby=DOKUMENT_CAST_RELATION_TYPE)
                k.save()
                dj.komponenty = k
                dj.save()
            for komponenta in dj.komponenty.komponenty.all():
                last_digits = int(komponenta.ident_cely[-last_digit_count:])
                if max_count < last_digits:
                    max_count = last_digits
    else:
        for dc in zaznam.casti.all():
            if dc.komponenty is not None:
                for komponenta in dc.komponenty.komponenty.all():
                    last_digits = int(komponenta.ident_cely[-last_digit_count:])
                    if max_count < last_digits:
                        max_count = last_digits
    event_ident = zaznam.ident_cely
    if max_count < MAXIMAL_KOMPONENTAS:
        ident = event_ident + "-K" + str(max_count + 1).zfill(last_digit_count)
        return ident
    else:
        logger.error(
            "core.ident_cely.get_komponenta_ident.maximal_number_komponent", extra={"maximum": str(MAXIMAL_KOMPONENTAS)}
        )
        raise MaximalIdentNumberError(max_count)


def get_sm_from_point(point):
    """
    Metoda pro získání kladu sm5 pro pian z bodu.

    :param point: Parametr ``point`` předává se do volání ``filter()``, ``PianNotInKladysm5Error()``.

        :return: Vrací proměnná ``mapovy_list``.
        :raises PianNotInKladysm5Error: Vyvolá se při splnění podmínky ``mapovy_list.count() == 1``.
    """
    mapovy_list = Kladysm5.objects.filter(geom__contains=point)
    if mapovy_list.count() == 1:
        return mapovy_list
    else:
        logger.error("core.ident_cely.get_sm_from_point.error")
        raise PianNotInKladysm5Error(point)


def get_temporary_pian_ident(zm50) -> str:
    """
    Metoda pro výpočet dočasného identu pianu.

    Logika složení je: "N-" + číslo zm50 (bez "-") + "-" + 9 místní číslo ze sekvence pian_xident_seq doplněno na 9 číslic.
    Příklad: "N-1224-000123456"

    :param zm50: Parametr ``zm50`` se předává do volání ``str()``, pracuje se s atributy ``cislo``.
    :return: Vrací výsledek operace.
    """
    prefix = "N-" + str(zm50.cislo).replace("-", "").zfill(4) + "-"
    sequence = f"{get_next_sequence('pian_xident_seq'):09}"
    return prefix + sequence


def get_sn_ident(projekt: Projekt) -> str:
    """
    Metoda pro výpočet identu samostatního nálezu projektu.

    Logika složení je: ident_cely projektu + "-N" + pořadové číslo SN per projekt doplněno na 5 číslic nulami.
    Při překročení maxima SN u projektu (99999) se uživateli na web vrátí chybová hláška.
    Příklad: "M-202100034-N00001"

    :param projekt: Parametr ``projekt`` předává se do volání ``filter()``, pracuje se s atributy ``ident_cely``.
    :return: Vrací výsledek operace.

        :raises MaximalIdentNumberError: Vyvolá se při splnění podmínky ``max_count < MAXIMAL_FINDS``.
    """
    MAXIMAL_FINDS: int = 99999
    last_digit_count = 5
    max_count = 0
    nalez = SamostatnyNalez.objects.filter(projekt=projekt).all().order_by("-ident_cely")
    if nalez.exists():
        max_count = int(nalez[0].ident_cely[-last_digit_count:])
    if max_count < MAXIMAL_FINDS:
        ident = projekt.ident_cely + "-N" + str(max_count + 1).zfill(last_digit_count)
        return ident
    else:
        logger.error("core.ident_cely.get_sn_ident.error", extra={"count": MAXIMAL_FINDS})
        raise MaximalIdentNumberError(max_count)


def get_adb_ident(pian: Pian) -> str:
    """
    Metoda pro výpočet identu ADB.

    Logika složení je: "ADB-" + mapno pro sm5 + "-" + číslo sekvence z tabulky 'adb_sekvence' (podle kladysm5) doplněno na 6 číslic nulami.
    Při překročení maxima sekvence u ADB (999999) se uživateli na web vrátí chybová hláška.
    Příklad: "ADB-PRAH43-000012"

    :param pian: Parametr ``pian`` předává se do volání ``isinstance()``, ``Centroid()``, pracuje se s atributy ``geom``, ovlivňuje větvení podmínek.
    :return: Vrací výsledek operace.

        :raises NeznamaGeometrieError: Vyvolá se při splnění podmínky ``isinstance(pian.geom, Polygon)``.
        :raises MaximalIdentNumberError: Vyvolá se při splnění podmínky ``sequence.sekvence < MAXIMAL_ADBS``.
    """
    MAXIMAL_ADBS: int = 999999
    point = None
    if isinstance(pian.geom, LineString):
        point = pian.geom.interpolate_normalized(0.5)
    elif isinstance(pian.geom, Point):
        point = pian.geom
    elif isinstance(pian.geom, Polygon):
        point = Centroid(pian.geom)
    else:
        logger.error("core.ident_cely.get_adb_ident.error", extra={"info": str(type(pian.geom))})
        raise NeznamaGeometrieError()
    sm5 = get_sm_from_point(point)[0]
    record_list = "ADB-" + sm5.mapno
    try:
        sequence = AdbSekvence.objects.get(kladysm5=sm5)
    except AdbSekvence.DoesNotExist:
        sequence = AdbSekvence.objects.using("urgent").create(kladysm5=sm5, sekvence=1)
    perm_ident_cely = record_list + "-" + f"{sequence.sekvence:06}"
    # Projde všechny importované identifikátory.
    while True:
        if Adb.objects.filter(ident_cely=perm_ident_cely).exists():
            sequence.sekvence += 1
            logger.warning(
                "core.ident_cely.get_adb_ident.already_exists",
                extra={"ident_cely": perm_ident_cely, "index": sequence.sekvence},
            )
            perm_ident_cely = record_list + "-" + f"{sequence.sekvence:06}"
        else:
            break
    if sequence.sekvence < MAXIMAL_ADBS:
        ident = perm_ident_cely
        sequence.sekvence += 1
        sequence.save(using="urgent")
        return ident, sm5
    else:
        logger.error("core.ident_cely.get_adb_ident.max_adbs_error", extra={"count": MAXIMAL_ADBS})
        raise MaximalIdentNumberError(sequence.sekvence)


def get_temp_lokalita_ident(typ, region):
    """
    Metoda pro výpočet dočasného identu lokality.

    Logika složení je: "X-" + region (M nebo C) + "-" + typ + 9místné číslo ze sekvence lokalita_xident_seq doplněné na 9 číslic.

    Příklad: "X-M-L000123456"

    :param typ: Parametr ``typ`` předává se do volání ``str()``.
    :param region: Parametr ``region`` se předává do volání ``str()``.

        :return: Vrací hodnotu podle větve zpracování.
    """
    prefix = str(IDENTIFIKATOR_DOCASNY_PREFIX + region + "-" + typ)
    sequence = f"{get_next_sequence('lokalita_xident_seq'):09}"
    return prefix + sequence


def get_temp_akce_ident(region):
    """
    Metoda pro výpočet dočasného identu samostatný akce.

    Logika složení je: "X-" + region (M nebo C) + "-9" + 9místné číslo ze sekvence akce_xident_seq doplněné na 9 číslic a suffix „-A“.

    Příklad: "X-M-9000123456A"

    :param region: Parametr ``region`` se předává do volání ``str()``, vstupuje do návratové hodnoty.

        :return: Vrací výsledek volání ``str()``.
    """
    id_number = f"{get_next_sequence('akce_xident_seq'):09}"
    return str(IDENTIFIKATOR_DOCASNY_PREFIX + region + "-9" + id_number + "A")


def get_temp_ez_ident():
    """
    Metoda pro výpočet dočasného identu externího zdroje.

    Logika složení je: "X-BIB" + 9 místní číslo ze sekvence externi_zdroj_xident_seq doplněno na 9 číslic.

    Příklad: "X-BIB-000123456"

        :return: Vrací výsledek volání ``str()``.
    """
    id_number = f"{get_next_sequence('externi_zdroj_xident_seq'):09}"
    return str(IDENTIFIKATOR_DOCASNY_PREFIX + "BIB-" + id_number)


def get_next_sequence_integrity_check(object_class: Type[ModelWithMetadata] | Type[User]) -> str:
    """
    Vrací next sequence integrity check.

    :param object_class: Parametr ``object_class`` předává se do volání ``get_next_sequence()``, pracuje se s atributy ``IDENT_PREFIX``, ``SEQUENCE_NAME``, ovlivňuje větvení podmínek.
    :return: Načtená data odpovídající zadaným vstupům.
    """
    while True:
        current_value = f"{object_class.IDENT_PREFIX}-{get_next_sequence(object_class.SEQUENCE_NAME):06}"
        if not object_class.objects.filter(ident_cely=current_value).exists():
            return current_value


def get_heslar_ident():
    """
    Metoda pro výpočet identu hesláře.

    :return: Vrací výsledek volání ``get_next_sequence_integrity_check()``.
    """
    return get_next_sequence_integrity_check(Heslar)


def get_uzivatel_ident():
    """
    Metoda pro výpočet identu uživatele.

    :return: Vrací výsledek volání ``get_next_sequence_integrity_check()``.
    """
    return get_next_sequence_integrity_check(User)


def get_organizace_ident():
    """
    Metoda pro výpočet identu organizce.

    :return: Vrací výsledek volání ``get_next_sequence_integrity_check()``.
    """
    return get_next_sequence_integrity_check(Organizace)


def get_osoba_ident():
    """
    Metoda pro výpočet identu osoby.

    :return: Vrací výsledek volání ``get_next_sequence_integrity_check()``.
    """
    return get_next_sequence_integrity_check(Osoba)


def get_record_from_ident(ident_cely):
    """
    Funkce pro získaní záznamu podle ident cely.

    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``bool()``, ``fullmatch()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``get_object_or_404()``, None.
    """
    from dokument.models import Dokument
    from pas.models import SamostatnyNalez
    from projekt.models import Projekt

    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\d{9}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.project", extra={"ident_cely": ident_cely})
        return get_object_or_404(Projekt, ident_cely=ident_cely)
    # Sufix projektové akce je historicky jedno písmeno, nově "A" + dvojciferné pořadí.
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\d{9}\D{1}\d{0,2}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.archeologicka_akce", extra={"ident_cely": ident_cely})
        return get_object_or_404(ArcheologickyZaznam, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-9\d{6,9}\D{1}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.samostatna_akce", extra={"ident_cely": ident_cely})
        return get_object_or_404(ArcheologickyZaznam, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-(N|L|K)\d{7,9}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.lokalita", extra={"ident_cely": ident_cely})
        return get_object_or_404(ArcheologickyZaznam, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(BIB|X-BIB)-\d{7,9}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.zdroj", extra={"ident_cely": ident_cely})
        return get_object_or_404(ExterniZdroj, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\w{7,10}\D{1}\d{0,2}-D\d{2}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.dokumentacni_jednotka", extra={"ident_cely": ident_cely})
        return get_object_or_404(DokumentacniJednotka, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-(N|L|K)\d{7,9}-D\d{2}", ident_cely)):
        logger.debug(
            "core.ident_cely.get_record_from_ident.dokumentacni_jednotka_lokality", extra={"ident_cely": ident_cely}
        )
        return get_object_or_404(DokumentacniJednotka, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\w{7,10}\D{1}\d{0,2}-K\d{3}", ident_cely)):
        logger.debug(
            "core.ident_cely.get_record_from_ident.komponenta_on_dokumentacni_jednotka",
            extra={"ident_cely": ident_cely},
        )
        return get_object_or_404(Komponenta, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-(N|L|K)\d{7,9}-K\d{3}", ident_cely)):
        logger.debug(
            "core.ident_cely.get_record_from_ident.komponenta_on_dokumentacni_jednotka_lokality",
            extra={"ident_cely": ident_cely},
        )
        return get_object_or_404(Komponenta, ident_cely=ident_cely)
    if bool(re.fullmatch(r"ADB-\D{4}\d{2}-\d{6}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.adb", extra={"ident_cely": ident_cely})
        return get_object_or_404(Adb, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(X-ADB|ADB)-\D{4}\d{2}-\d{4,6}-V\d{4}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.vyskovy_bod", extra={"ident_cely": ident_cely})
        return get_object_or_404(VyskovyBod, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(P|N)-\d{4}-\d{6,9}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.pian", extra={"ident_cely": ident_cely})
        return get_object_or_404(Pian, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-(3D)-\d{9}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.dokument_3D", extra={"ident_cely": ident_cely})
        return get_object_or_404(Dokument, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-(3D)-\d{9}-(D|K)\d{3}", ident_cely)) or bool(
        re.fullmatch(r"3D-(C|M|X-C|X-M)-\w{8,10}-\d{1,9}-(D|K)\d{3}", ident_cely)
    ):
        logger.debug("core.ident_cely.get_record_from_ident.obsah_cast_dokumentu_3D", extra={"ident_cely": ident_cely})
        return get_object_or_404(Dokument, ident_cely=ident_cely[:-5])
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\D{2}-\d{9}", ident_cely)) or bool(
        re.fullmatch(r"(C|M|X-C|X-M)-\w{8,10}-\D{2}-\d{1,9}", ident_cely)
    ):
        logger.debug("core.ident_cely.get_record_from_ident.dokument", extra={"ident_cely": ident_cely})
        return get_object_or_404(Dokument, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\D{2}-\d{9}-(D|K)\d{3}", ident_cely)) or bool(
        re.fullmatch(r"(C|M|X-C|X-M)-\w{8,10}-\D{2}-\d{1,9}-(D|K)\d{3}", ident_cely)
    ):
        logger.debug("core.ident_cely.get_record_from_ident.obsah_cast_dokumentu", extra={"ident_cely": ident_cely})
        return get_object_or_404(Dokument, ident_cely=ident_cely[:-5])
    if bool(re.fullmatch(r"(C|M|X-C|X-M)-\d{9}-N\d{5}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.samostatny_nalez", extra={"ident_cely": ident_cely})
        return get_object_or_404(SamostatnyNalez, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(U)-\d{6}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.uzivatel", extra={"ident_cely": ident_cely})
        return get_object_or_404(User, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(?:C-)?(LET)-\d{5,7}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.let", extra={"ident_cely": ident_cely})
        return get_object_or_404(Let, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(HES)-\d{6}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.heslar", extra={"ident_cely": ident_cely})
        return get_object_or_404(Heslar, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(ORG)-\d{6}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.organizace", extra={"ident_cely": ident_cely})
        return get_object_or_404(Organizace, ident_cely=ident_cely)
    if bool(re.fullmatch(r"(OS)-\d{6}", ident_cely)):
        logger.debug("core.ident_cely.get_record_from_ident.osoba", extra={"ident_cely": ident_cely})
        return get_object_or_404(Osoba, ident_cely=ident_cely)
    ruian_match = re.fullmatch(r"ruian-(\d{2,6})", ident_cely)
    if ruian_match:
        logger.debug("core.ident_cely.get_record_from_ident.ruian", extra={"ident_cely": ident_cely})
        kod = ruian_match.group(1)
        len_kod = len(kod)
        if 2 <= len_kod <= 3:
            return get_object_or_404(RuianKraj, kod=int(kod))
        if len_kod == 4:
            return get_object_or_404(RuianOkres, kod=int(kod))
        if len_kod > 4:
            return get_object_or_404(RuianKatastr, kod=int(kod))
    logger.debug("core.ident_cely.get_record_from_ident.no_match", extra={"ident_cely": ident_cely})
    return None

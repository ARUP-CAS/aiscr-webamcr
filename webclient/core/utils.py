import contextlib
import glob
import json
import logging
import mimetypes
import os
import tempfile
import uuid
from datetime import datetime
from types import SimpleNamespace

import core.message_constants as mc
import django
import pytz
from arch_z.models import ArcheologickyZaznam
from core.constants import (
    EPSG_WGS84,
    LIMIT_PRVKU_ZOBRAZENI_HEATMAP,
    PROJEKT_STAV_VYTVORENY,
    ZAPSANI_AZ,
    ZAPSANI_DOK,
    ZAPSANI_PROJ,
    ZAPSANI_SN,
)
from core.coordTransform import transform_geom_to_sjtsk, transform_geom_to_wgs84
from core.setting_models import CustomAdminSettings
from dj.models import DokumentacniJednotka
from django.apps import apps
from django.conf import ENVIRONMENT_VARIABLE, settings
from django.contrib.gis.db.models.functions import AsGeoJSON, PointOnSurface
from django.core.cache import caches
from django.core.paginator import Paginator
from django.db import OperationalError, connection, connections
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django_tables2.rows import BoundRows
from django_tables2_column_shifter.tables import ColumnShiftTableBootstrap4
from heslar.hesla_dynamicka import TYP_DJ_KATASTR
from heslar.models import RuianKatastr
from pian.models import Pian
from rosetta.conf import settings as rosetta_settings

logger = logging.getLogger(__name__)
cache = caches[rosetta_settings.ROSETTA_CACHE_NAME]


#: Kód chyby PostgreSQL ``lock_not_available`` vracený při ``SELECT ... FOR UPDATE NOWAIT``.
PG_LOCK_NOT_AVAILABLE = "55P03"


def is_lock_not_available(err: OperationalError) -> bool:
    """
    Určí, zda chyba DB znamená, že řádek zamkla jiná transakce.

    :param err: Zachycená chyba ``OperationalError`` z ``select_for_update(nowait=True)``.
    :return: ``True``, pokud původní chyba ovladače nese kód ``55P03``; jiné chyby (např. ztráta spojení) ne.
    """
    return getattr(err.__cause__, "pgcode", None) == PG_LOCK_NOT_AVAILABLE


class CannotFindCadasterCentre(Exception):
    """Implementuje komponentu ``CannotFindCadasterCentre`` v rámci aplikace."""

    pass


def file_validate_epsg(epsg):
    """
    Ověří, zda je zadaný EPSG kód podporován (aktuálně pouze WGS-84/4326).

    :param epsg: EPSG kód souřadnicového systému k ověření.
    :return: ``True`` pokud je EPSG=4326, ``False`` jinak.
    """
    if epsg == "4326":
        return True
    elif epsg == "5514":
        return True
    else:
        return False


def balanced_parentheses(expression):
    """
    Ověří, zda má výraz vyrovnané závorky (stejný počet otevíracích a zavíracích).

    :param expression: Řetězec výrazu k ověření.
    :return: ``True`` pokud jsou závorky vyrovnané, ``False`` jinak.
    """
    stack = 0
    for char in expression:
        if char == "(":
            stack += 1
        elif char == ")":
            if stack == 0:
                return False
            stack -= 1
    if stack != 0:
        return False
    return True


def load_database_translation_strings():
    """
    Načte database translation strings.

    :return: Vrací seznam.
    """
    return [
        _("pian.posgtres.importovatPian.check.unsupportedEPSG"),
        _("pian.posgtres.importovatPian.check.wrongGeometry"),
        _("pian.posgtres.importovatPian.check.dimension"),
        _("pian.posgtres.importovatPian.check.BBox"),
        _("pian.posgtres.importovatPian.check.geometryNotSimple"),
        _("pian.posgtres.importovatPian.check.geometryIsEmpty"),
        _("pian.posgtres.importovatPian.check.geometryIsMultipart"),
        _("pian.posgtres.importovatPian.check.tooFewPoints"),
        _("pian.posgtres.importovatPian.check.segmentsTooShort"),
    ]


def validate_and_split_geometry(geom):
    """
    Funkce pro validaci řetězce s WKT geometrií.

    :param geom: Parametr ``geom`` předává se do volání ``isinstance()``, ``append()``, pracuje se s atributy ``iloc``, ``copy``, ovlivňuje větvení podmínek.

        :return: Vrací proměnná ``new_rows``.
    """

    new_rows = []
    if not isinstance(geom.iloc[2], str) or geom.iloc[2] == "":
        geom["result"] = _("pian.views.importovatPianView.check.wrongGeometry")
        new_rows.append(geom)
        return new_rows
    query = """
WITH geom_to_insert AS (
    SELECT ST_GeomFromText(%s, %s) AS geom
),
dumped AS (
    SELECT (ST_Dump(geom)).geom AS geom
    FROM geom_to_insert
),
validated AS (
    SELECT
        g.geom,
        ST_GeometryType(g.geom) AS geom_type,
        ST_AsText(g.geom) AS wkt,
        CASE
            WHEN ST_NumGeometries(g.geom) > 1 THEN 'pian.posgtres.importovatPian.check.geometryIsMultipart'
            ELSE validategeom(ST_AsText(g.geom), %s)
        END AS validation_result
    FROM dumped g
),
rings AS (
    SELECT
        v.validation_result,
        ST_AsText((ST_DumpRings(v.geom)).geom) AS ring,
        v.geom_type
    FROM validated v
    WHERE v.geom_type = 'ST_Polygon'
),
others AS (
    SELECT
        v.validation_result,
        ST_AsText(v.geom) AS ring,
        v.geom_type
    FROM validated v
    WHERE v.geom_type != 'ST_Polygon'
)
SELECT * FROM rings
UNION ALL
SELECT * FROM others;
"""
    cursor = connections["urgent"].cursor()
    try:
        cursor.execute(query, [geom.iloc[2], geom.iloc[1], geom.iloc[1]])
    except Exception as e:
        logger.debug("core.utils.file_validate_geometry.exception", extra={"error": e})
        geom["result"] = _("pian.views.importovatPianView.check.wrongGeometry")
        new_rows.append(geom)
        return new_rows
    rows = cursor.fetchall()
    for index, row in enumerate(rows):
        new_geom = geom.copy()
        new_geom.iloc[2] = row[1]
        if len(rows) > 1:
            new_geom.iloc[0] = f"{geom.iloc[0]}_{index + 1}"
        if row[0] != "valid":
            new_geom["result"] = _(row[0])
            new_rows.append(new_geom)
            return new_rows
        try:
            if geom.iloc[1] == "4326":
                geom_jtsk = transform_geom_to_sjtsk(row[1])
                cursor.execute(query, [geom_jtsk[0], "5514", "5514"])
            else:
                geom_wgs = transform_geom_to_wgs84(row[1])
                cursor.execute(query, [geom_wgs[0], "4326", "4326"])
            row_trans = cursor.fetchone()
            if row_trans[0] != "valid":
                new_geom["result"] = _(row_trans[0])
                new_rows.append(new_geom)
                return new_rows
        except Exception as e:
            logger.debug("core.utils.file_validate_geometry.transformException", extra={"error": e})
            new_geom["result"] = _("pian.views.importovatPianView.check.wrongGeometry")
            new_rows.append(new_geom)
            return new_rows
        new_geom["result"] = True
        new_rows.append(new_geom)
    return new_rows


def get_mime_type(file_name):
    """
    Funkce pro získaní mime typu pro soubor.

    :param file_name: Parametr ``file_name`` se předává do volání ``guess_type()``, pracuje se s atributy ``endswith``, ovlivňuje větvení podmínek.

        :return: Vrací proměnná ``mime_type``.
    """
    mime_type = mimetypes.guess_type(file_name)[0]
    # Podle RFC 4180 je MIME typ CSV `text/csv`.
    if file_name.endswith(".csv"):
        mime_type = "text/csv"
    return mime_type


def get_cadastre_from_point(point, exclude_kod=None):
    """
    Vrátí katastr obsahující zadaný bod v EPSG:5514 (S-JTSK).

    Vstup je v JTSK v konvenci projektu (záporné hodnoty, viz
    ``core.coordTransform.convertToJTSK`` vracející ``[-Y, -X]``)

    :param point: Dvojice ``(x, y)`` v EPSG:5514 (záporná konvence projektu).
    :param exclude_kod: Volitelný kód katastru, který má být ze spatial query
        vyloučen. Používá se např. v ``heslar.ruian_sync.reassign`` při mazání
        katastru – aby spatial intersect nevrátil právě mazaný katastr (který
        je stále v DB až do okamžiku ``katastr.delete()``) a reassign měl
        šanci najít druhý nejbližší.

    :return: Instance :class:`RuianKatastr` nebo ``None``.
    """
    wkt_5514 = f"POINT({point[0]} {point[1]})"
    if exclude_kod is None:
        query = (
            "select id, nazev from public.ruian_katastr where "
            "ST_Contains(hranice, ST_GeomFromText(%s, 5514)) limit 1"
        )
        params = [wkt_5514]
    else:
        query = (
            "select id, nazev from public.ruian_katastr where "
            "ST_Contains(hranice, ST_GeomFromText(%s, 5514)) "
            "AND kod != %s limit 1"
        )
        params = [wkt_5514, exclude_kod]
    try:
        katastr = RuianKatastr.objects.raw(query, params)[0]
        logger.debug(
            "core.utils.get_cadastre_from_point.start",
            extra={"X": point[0], "Y": point[1], "katastr": katastr, "exclude_kod": exclude_kod},
        )
        return katastr
    except IndexError:
        logger.warning("core.utils.get_cadastre_from_point.error", extra={"X": point[0], "Y": point[1]})
        return None


def reprezentativni_bod_sql(sloupec: str) -> str:
    """
    Vrátí SQL výraz pro reprezentativní bod PIANu.

    Do prostorového porovnání s katastrem nevstupuje celá geometrie PIANu, ale
    jediný bod – viz issue #315: dokud se porovnávala celá geometrie, PIAN
    ležící přes dvě katastrální území matchoval obě a hlavní katastr vycházel
    nejednoznačně. Bod se volí podle typu geometrie:

    * ``LineString`` – ``ST_LineInterpolatePoint(geom, 0.5)``, střed linie;
    * ``Polygon`` / ``MultiPolygon`` – ``ST_PointOnSurface(geom)``, který na
      rozdíl od centroidu leží vždy uvnitř plochy;
    * ostatní – ``ST_Centroid(geom)``.

    Funkce existuje proto, aby týž výraz nebyl opsaný na dvou místech: používá
    ho :func:`get_all_pians_with_akce` i
    ``heslar.ruian_sync.reassign._compute_az_katastr_assignment``. Rozcházely
    by se jinak tiše a hlavní katastr by u téhož PIANu vycházel jinak podle
    toho, kterou cestou se počítá.

    :param sloupec: SQL výraz s geometrií PIANu v EPSG:5514 (název sloupce
        včetně aliasu tabulky, např. ``pian.geom_sjtsk``).
    :return: SQL ``CASE`` výraz vracející bod.
    """
    return (
        "CASE "
        f"WHEN ST_GeometryType({sloupec}) = 'ST_LineString' "
        f"THEN ST_LineInterpolatePoint({sloupec}, 0.5) "
        f"WHEN ST_GeometryType({sloupec}) IN ('ST_Polygon', 'ST_MultiPolygon') "
        f"THEN ST_PointOnSurface({sloupec}) "
        f"ELSE ST_Centroid({sloupec}) "
        "END"
    )


def get_all_pians_with_akce(ident_cely, exclude_kod=None):
    """
    Funkce pro získaní všech pianů s akci.

    Spatial intersect probíhá v EPSG:5514, vrácená geometrie ``pian_geom`` je
    ale ve WGS84 (EPSG:4326).

    Do ``ST_Intersects`` nevstupuje celá geometrie PIANu, ale **jediný
    reprezentativní bod**. Důvod je z issue #315: dokud se porovnávala celá
    geometrie, PIAN ležící přes dvě katastrální území matchoval obě a hlavní
    katastr vycházel nejednoznačně. Bod se volí podle typu geometrie:

    * ``LineString`` – ``ST_LineInterpolatePoint(geom, 0.5)``, střed linie;
    * ``Polygon`` / ``MultiPolygon`` – ``ST_PointOnSurface(geom)``, který leží
      **vždy uvnitř** (centroid může u konkávních tvarů padnout mimo);
    * ostatní (typicky ``Point``) – ``ST_Centroid(geom)``.

    .. note::
       Větev pro linie byla zamýšlená už při zavedení ``CASE`` (2022), ale
       kvůli dvěma shodným podmínkám na ``ST_LineString`` byla nedosažitelná –
       fakticky se pro všechny typy geometrie používal centroid. Issue #372
       mrtvou větev odstranilo a plochy navíc převedlo na
       ``ST_PointOnSurface``. Volba hlavního katastru se proto může u linií
       a konkávních ploch lišit od stavu před #372.

       Určení ``zm10``/``zm50`` PIANu (a tím i jeho ``ident_cely``) to
       **neovlivňuje** – počítá se nezávisle v :mod:`pian.forms` a
       :mod:`core.management.commands.check_pian_properties`, které si
       reprezentativní bod odvozují samy a u ploch dál používají centroid.

    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``execute()``.
    :param exclude_kod: Volitelný kód katastru, který se vyloučí ze
        spatial intersect (``ST_Intersects``). Používá se v
        ``heslar.ruian_sync.reassign`` při mazání katastru.

    :return: Seznam slovníků s klíči ``id``, ``pian_ident_cely``, ``pian_geom``,
        ``dj``, ``dj_katastr`` a ``dj_katastr_id``; ``None``, pokud dotaz skončí
        výjimkou.
    """
    exclude_clause = ""
    if exclude_kod is not None:
        exclude_clause = " AND katastr.kod != %s"
    reprezentativni_bod = reprezentativni_bod_sql("pian.geom_sjtsk")
    query = f"""
        (SELECT A.id,
              A.ident_cely,
              ST_AsText(A.geom_wgs84) AS geometry,
              A.dj,
              katastr.nazev AS katastr_nazev,
              katastr.id AS ku_id
        FROM public.ruian_katastr katastr
        JOIN
         (SELECT pian.id,
                 pian.ident_cely,
                 pian.geom AS geom_wgs84,
                 {reprezentativni_bod} AS geom,
                 dj.ident_cely AS dj
          FROM public.pian pian
          JOIN public.dokumentacni_jednotka dj ON pian.id=dj.pian
          AND dj.ident_cely LIKE %s
          WHERE dj.ident_cely IS NOT NULL) AS A ON ST_Intersects(katastr.hranice, A.geom){exclude_clause}
        ORDER BY A.dj,
                katastr.nazev
        LIMIT 1)
        UNION ALL
        (SELECT pian.id,
              pian.ident_cely,
              ST_AsText(pian.geom) AS geometry,
              dj.ident_cely AS dj,
              katastr.nazev AS katastr_nazev,
              katastr.id AS ku_id
        FROM public.pian pian
        LEFT JOIN public.dokumentacni_jednotka dj ON pian.id=dj.pian
        AND dj.ident_cely LIKE %s
        LEFT JOIN public.ruian_katastr katastr ON ST_Intersects(katastr.hranice, pian.geom_sjtsk){exclude_clause}
        WHERE dj.ident_cely IS NOT NULL
        ORDER BY dj.ident_cely,
                katastr_nazev
        LIMIT 990)
        """
    if exclude_kod is None:
        params = [ident_cely + "-%", ident_cely + "-%"]
    else:
        params = [ident_cely + "-%", exclude_kod, ident_cely + "-%", exclude_kod]
    try:
        cursor = connection.cursor()
        cursor.execute(query, params)
        back = []
        for line in cursor.fetchall():
            back.append(
                {
                    "id": line[0],
                    "pian_ident_cely": line[1],
                    "pian_geom": line[2],
                    "dj": line[3],
                    "dj_katastr": line[4],
                    "dj_katastr_id": line[5],
                }
            )
        return back

    except Exception as e:
        logger.debug("core.utils.get_all_pians_with_akce.exception", extra={"error": e})
        return None


def update_main_katastr_within_ku(ident_cely: str, katastr: RuianKatastr):
    """
    Funkce pro update katastru u akce podle katastrálního území.

    :param ident_cely: Parametr ``ident_cely`` pracuje se s atributy ``split``.
    :param katastr: Parametr ``katastr`` předává se do volání ``execute()``, pracuje se s atributy ``pk``.
    """
    akce_ident_cely = ident_cely.split("-D")[0]

    query_update_archz = (
        "update PUBLIC.archeologicky_zaznam set hlavni_katastr="
        " (select id from public.ruian_katastr where id=%s)"
        " where ident_cely = %s and typ_zaznamu IN('L')"
    )
    cursor = connection.cursor()
    cursor.execute(query_update_archz, [katastr.pk, akce_ident_cely])


def update_all_katastr_within_akce_or_lokalita(dj, fedora_transaction, exclude_kod=None):
    """
    Aktualizuje katastry pro všechny akce a lokality související s dokumentační jednotkou.

    :param dj: Dokumentační jednotka obsahující odkaz na akci/lokalitu.
    :param fedora_transaction: Aktivní Fedora transakce pro uložení metadat.
    :param exclude_kod: Volitelný kód katastru, který se vyloučí ze spatial
        intersect při výpočtu hlavního i ostatních katastrů. Používá se
        v ``heslar.ruian_sync.reassign.reassign_az`` při mazání katastru
        – aby se právě mazaný katastr nevybral zpět jako nové přiřazení.
    """
    logger.debug("core.utils.update_all_katastr_within_akce_or_lokalita.start")
    if dj.typ.id == TYP_DJ_KATASTR:
        pass
    else:
        akce_ident_cely = dj.archeologicky_zaznam.ident_cely
        hlavni_id = None
        ostatni_id = []
        for line in get_all_pians_with_akce(akce_ident_cely, exclude_kod=exclude_kod):
            if hlavni_id is None:
                hlavni_id = line["dj_katastr_id"]
            elif hlavni_id != line["dj_katastr_id"] and line["dj_katastr_id"] not in ostatni_id:
                ostatni_id.append(line["dj_katastr_id"])

        zaznam = ArcheologickyZaznam.objects.filter(ident_cely=akce_ident_cely).first()
        if zaznam:
            if hlavni_id is not None:
                zaznam.hlavni_katastr_id = hlavni_id
            zaznam.katastry.set(ostatni_id)
            zaznam.active_transaction = fedora_transaction
            zaznam.save()
    logger.debug("core.utils.update_all_katastr_within_akce_or_lokalita.end")


def get_pians_from_akce(katastr: RuianKatastr, akce_ident_cely):
    """
    Funkce pro sestavení seznamu bodů, geometrií a přesností pianů dokumentačních jednotek akce.

    Pro každou dokumentační jednotku akce s napojeným pianem vrátí centroid geometrie pianu,
    její WKT (mimo DJ typu katastr), zkratku přesnosti a barvu odlišující zobrazovanou DJ.
    Pokud akce žádné piany nemá, vrátí jediný bod s definičním bodem katastru a jeho bounding boxem.
    Definiční bod i hranice katastru jsou v DB v EPSG:5514 a transformují se na EPSG:4326 pro frontend.

    :param katastr: Katastr, z jehož definičního bodu a hranice se odvodí výchozí bod a bbox mapy.
    :param akce_ident_cely: Ident_cely akce nebo dokumentační jednotky; DJ se dohledávají
        podle prefixu před ``-D``.

    :return: Seznam slovníků s klíči ``lat``, ``lng``, ``zoom``, ``geom``, ``presnost``,
        ``pian_ident_cely``, ``color``, ``bbox`` a (u pianů DJ) ``DJ_ident_cely``.
    :raises CannotFindCadasterCentre: Pokud se nepodaří transformovat definiční bod nebo hranici
        katastru do EPSG:4326, nebo pokud při zpracování dat dojde k ``IndexError``.
    """
    logger.debug("core.utils.get_pians_from_akce.start", extra={"katastr": katastr, "ident_cely": akce_ident_cely})
    # katastr.definicni_bod a katastr.hranice jsou od migrace heslar.0014 v EPSG:5514.
    # Přečteme jako WKT a v Pythonu transformujeme na 4326 pro frontend (Leaflet).
    query = (
        "select id, ST_AsText(definicni_bod) AS db_wkt, ST_AsText(ST_Envelope(hranice)) AS bbox_wkt "
        " from public.ruian_katastr where "
        " id=%s"
    )
    from types import SimpleNamespace

    row = RuianKatastr.objects.raw(query, [katastr.pk])[0]
    db_wkt_4326, db_status = transform_geom_to_wgs84(row.db_wkt)
    bbox_wkt_4326, bbox_status = transform_geom_to_wgs84(row.bbox_wkt)
    if db_status != "OK" or bbox_status != "OK":
        logger.warning(
            "core.utils.get_pians_from_akce.transform_failed",
            extra={"value": db_status, "bbox_status": bbox_status, "katastr": katastr.pk},
        )
        raise CannotFindCadasterCentre()
    # Vyparsuj lat/lng z 4326 POINT WKT ``POINT(x y)`` → (lng, lat).
    _db_coords = db_wkt_4326[db_wkt_4326.index("(") + 1 : db_wkt_4326.rindex(")")].split()
    bod_ku = SimpleNamespace(
        lng=float(_db_coords[0]),
        lat=float(_db_coords[1]),
        bbox=bbox_wkt_4326,
    )
    pians = []
    try:
        if len(akce_ident_cely) > 1:
            akce = akce_ident_cely.split("-D")[0]
            DJs = (
                DokumentacniJednotka.objects.annotate(pian__centroid=PointOnSurface("pian__geom"))
                .filter(ident_cely__istartswith=akce)
                .order_by("ident_cely")
            )
            for dj in DJs:
                logger.debug(
                    "core.utils.get_pians_from_akce.loop_dj",
                    extra={"ident_cely": dj.ident_cely, "pian": getattr(dj.pian, "ident_cely", None)},
                )
                if dj.pian and dj.pian.geom:
                    bod = dj.pian__centroid
                    pians.append(
                        {
                            "lat": str(bod[1]),
                            "lng": str(bod[0]),
                            "zoom": 12 if dj.typ.id == TYP_DJ_KATASTR else 17,
                            "geom": (
                                ""
                                if dj.typ.id == TYP_DJ_KATASTR
                                else str(dj.pian.geom).split(";")[1].replace(", ", ",")
                            ),
                            "presnost": str(dj.pian.presnost.zkratka),
                            "pian_ident_cely": str(dj.pian.ident_cely),
                            "color": "gold" if akce_ident_cely == dj.ident_cely else "green",
                            "bbox": str(bod_ku.bbox) if dj.typ.id == TYP_DJ_KATASTR else "",
                            "DJ_ident_cely": dj.ident_cely_safe,
                        }
                    )

        if len(pians) == 0:

            bod = [bod_ku.lat, bod_ku.lng]
            pians.append(
                {
                    "lat": str(bod_ku.lat),
                    "lng": str(bod_ku.lng),
                    "zoom": "12",
                    "geom": "",
                    "presnost": 4,
                    "pian_ident_cely": "",
                    "color": "green",
                    "bbox": str(bod_ku.bbox),
                }
            )

        return pians
    except IndexError as err:
        logger.error(
            "core.utils.get_pians_from_akce.error",
            extra={"katastr": katastr, "ident_cely": akce_ident_cely, "error": err, "value": bod},
        )
        raise CannotFindCadasterCentre()


def get_dj_pians_centroid(ident_cely, lat, lng):
    """
    Funkce pro získaní pianů s DJ podle ident_cely DJ a souradnic.

    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``raw()``, pracuje se s atributy ``rindex``.
    :param lat: Parametr ``lat`` se předává do volání ``raw()``.
    :param lng: Parametr ``lng`` se předává do volání ``raw()``.

        :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``pians``, None.
    """
    query = (
        "select pian.id,pian.ident_cely,ST_AsText(pian.geom) as geometry,dj.ident_cely as dj from public.pian pian "
        " left join public.dokumentacni_jednotka dj on pian.id=dj.pian  and dj.ident_cely like %s "
        "where pian.geom is not null "
        " and abs(ST_Y(ST_Centroid(pian.geom))-%s)<0.1 and abs(ST_X(ST_Centroid(pian.geom))-%s)<0.1"
        " limit 20000"
    )
    try:
        pians = Pian.objects.raw(query, [ident_cely[0 : ident_cely.rindex("-")] + "%", lat, lng])
        return pians
    except Exception:
        logger.debug("core.utils.get_dj_pians_centroid.no_pians")
        return None


def get_num_pians_from_envelope(left, bottom, right, top):
    """
    Funkce pro získaní počtu pianů ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.

        :return: Vrací hodnotu podle větve zpracování, typicky: vybranou hodnotu z kolekce, None.
    """
    query = "select count(*) from public.pian pian where " "pian.geom && ST_MakeEnvelope(%s, %s, %s, %s,4326) limit 1"
    try:
        # num = Pian.objects.raw(query, [left, bottom, right, top])
        cursor = connection.cursor()
        cursor.execute(query, [left, bottom, right, top])
        return cursor.fetchone()[0]
    except IndexError:
        logger.debug(
            "core.utils.get_num_pians_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_dj_pians_from_envelope(left, bottom, right, top, ident_cely):
    """
    Funkce pro získaní pianů ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``raw()``, ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``raw()``, ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``raw()``, ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``raw()``, ``debug()``.
    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``raw()``.
    :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.
    """
    query = (
        "select pian.id,pian.ident_cely,"
        " ST_AsText(pian.geom) as geometry,"
        " ST_AsText(st_centroid(pian.geom)) as centroid, "
        " dj.ident_cely as dj,pian.presnost as presnost "
        " from public.pian pian "
        " left join public.dokumentacni_jednotka dj on pian.id=dj.pian  and dj.ident_cely like %s "
        "where pian.geom is not null and "
        "pian.geom && ST_MakeEnvelope(%s, %s, %s, %s,4326) limit 8000"
    )
    try:
        try:
            ident_cely = ident_cely + "%"
        except ValueError:
            ident_cely = ""

        pians = Pian.objects.raw(query, [ident_cely, left, bottom, right, top])
        return pians
    except IndexError:
        logger.debug(
            "core.utils.get_dj_pians_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_project_geom(ident_cely):
    """
    Funkce pro získaní geometrie projekt.

    Bez pristupnosti

    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``Q()``, ``debug()``.
    :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.
    """
    from django.db.models import Q
    from projekt.models import Projekt

    c1 = Q(geom__isnull=False)
    c3 = Q(ident_cely=ident_cely)
    queryset = Projekt.objects.filter(c1).filter(c3)
    try:
        return queryset.only("id", "ident_cely", "geom", "stav")
    except IndexError:
        logger.debug("core.utils.get_projects_from_envelope.no_points", extra={"ident_cely": ident_cely})
        return None


def get_num_projects_from_envelope(left, bottom, right, top, stavy, request):
    """
    Funkce pro získaní počtu projektů ze čtverce.

    Bez pristupnosti

    :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
    :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
    :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
    :param stavy: Číselná hodnota ``stavy`` použitá při výpočtu nebo transformaci.
    :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_num_projects_from_envelope``.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``count()``, None.
    """
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from projekt.models import Projekt
    from projekt.views import ProjektPermissionFilterMixin

    c1 = Q(geom__isnull=False)
    c2 = Q(geom__within=Polygon.from_bbox([right, top, left, bottom]))
    queryset = Projekt.objects.filter(c1).filter(c2).filter(Q(stav__in=stavy))

    perm_object = ProjektPermissionFilterMixin()
    perm_object.request = request
    perm_object.typ_zmeny_lookup = ZAPSANI_PROJ

    try:
        return perm_object.check_filter_permission(queryset).count()
    except IndexError:
        logger.debug(
            "core.utils.get_num_projects_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_projects_from_envelope(left, bottom, right, top, stavy, request):
    """
    Funkce pro získaní projektů ze čtverce.

    Bez pristupnosti

    :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
    :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
    :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
    :param stavy: Číselná hodnota ``stavy`` použitá při výpočtu nebo transformaci.
    :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_projects_from_envelope``.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``values()``, None.
    """
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from projekt.models import Projekt
    from projekt.views import ProjektPermissionFilterMixin

    c1 = Q(geom__isnull=False)
    c2 = Q(geom__within=Polygon.from_bbox([right, top, left, bottom]))
    queryset = Projekt.objects.filter(c1).filter(c2).filter(Q(stav__in=stavy))

    perm_object = ProjektPermissionFilterMixin()
    perm_object.request = request
    perm_object.typ_zmeny_lookup = ZAPSANI_PROJ

    try:
        return (
            perm_object.check_filter_permission(queryset)
            .annotate(geom_geojson=AsGeoJSON("geom"))
            .values("id", "ident_cely", "geom_geojson", "stav")
        )
    except IndexError:
        logger.debug(
            "core.utils.get_projects_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_project_pas_from_envelope(left, bottom, right, top, ident_cely):
    """
    Funkce pro získaní pas projekt ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``debug()``.
    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``Q()``.
    :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.
    """
    from django.db.models import Q
    from pas.models import SamostatnyNalez

    c1 = Q(geom__isnull=False)
    c3 = Q(projekt__ident_cely=ident_cely)
    queryset = SamostatnyNalez.objects.filter(c3).filter(c1)
    # Filtrování bbox je kvůli cache vypnuté; pro zapnutí přidejte .filter(c2).
    try:
        return queryset.only("id", "ident_cely", "geom")
    except IndexError:
        logger.debug(
            "core.utils.get_project_pas_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_project_pian_from_envelope(left, bottom, right, top, ident_cely):
    """
    Funkce pro získaní pianů projektu ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``debug()``.
    :param ident_cely: Parametr ``ident_cely`` se předává do volání ``filter()``.
    :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.
    """
    # Filtrování bbox je kvůli cache vypnuté; pro zapnutí přidejte
    # ``.filter(Q(pian__geom__within=Polygon.from_bbox([right, top, left, bottom])))``.
    pian_ids = (
        DokumentacniJednotka.objects.filter(
            archeologicky_zaznam__akce__projekt__ident_cely=ident_cely, pian__isnull=False
        )
        .values_list("pian__id", flat=True)
        .distinct()
    )
    return Pian.objects.filter(pk__in=pian_ids)


def get_3d_from_envelope(left, bottom, right, top, request):
    """
    Funkce pro získaní 3d ze čtverce.
    Bez pristupnosti

    :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
    :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
    :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
    :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_3d_from_envelope``.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``values()``, None.
    """
    from core.views import PermissionFilterMixin
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from dokument.models import DokumentExtraData

    c1 = Q(geom__isnull=False)
    c2 = Q(geom__within=Polygon.from_bbox([right, top, left, bottom]))
    queryset = DokumentExtraData.objects.filter(c1).filter(c2)
    perm_object = PermissionFilterMixin()
    perm_object.request = request
    perm_object.typ_zmeny_lookup = ZAPSANI_DOK

    try:
        return perm_object.check_filter_permission(queryset).values("dokument__id", "dokument__ident_cely", "geom")
    except IndexError:
        logger.debug(
            "core.utils.get_3d_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_num_pass_from_envelope(left, bottom, right, top, request):
    """
    Funkce pro získaní počtu pas ze čtverce.

    musi zohlednit pristupnost [mapa_pas]

    :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
    :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
    :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
    :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_num_pass_from_envelope``.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``count()``, None.
    """
    from core.models import Permissions as p
    from core.views import PermissionFilterMixin
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from pas.models import SamostatnyNalez

    c1 = Q(geom__isnull=False)
    c2 = Q(geom__within=Polygon.from_bbox([right, top, left, bottom]))
    queryset = SamostatnyNalez.objects.filter(c1).filter(c2)
    perm_object = PermissionFilterMixin()
    perm_object.request = request
    perm_object.typ_zmeny_lookup = ZAPSANI_SN

    try:
        return perm_object.check_filter_permission(queryset, p.actionChoices.mapa_pas).count()
    except IndexError:
        logger.debug(
            "core.utils.get_num_pas_from_envelope.no_points",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_pas_from_envelope(bounds, request):
    """
    Funkce pro získaní pas ze čtverce.

    musi zohlednit pristupnost [mapa_pas]

    :param bounds: Parametr ``bounds`` předává se do volání ``Q()``, ``Polygon()``.
    :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_pas_from_envelope``.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``only()``, None.
    """
    from core.models import Permissions as p
    from core.views import PermissionFilterMixin
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from pas.models import SamostatnyNalez

    c1 = Q(geom__isnull=False)
    c2 = Q(
        geom__within=Polygon(
            (
                (bounds["bottomLeft"]["lng"], bounds["bottomLeft"]["lat"]),
                (bounds["bottomRight"]["lng"], bounds["bottomRight"]["lat"]),
                (bounds["topRight"]["lng"], bounds["topRight"]["lat"]),
                (bounds["topLeft"]["lng"], bounds["topLeft"]["lat"]),
                (bounds["bottomLeft"]["lng"], bounds["bottomLeft"]["lat"]),
            )
        )
    )

    queryset = SamostatnyNalez.objects.filter(c2).filter(c1)
    perm_object = PermissionFilterMixin()
    perm_object.request = request
    perm_object.typ_zmeny_lookup = ZAPSANI_SN

    try:
        return perm_object.check_filter_permission(queryset, p.actionChoices.mapa_pas).only("id", "ident_cely", "geom")
    except IndexError:
        logger.debug("core.utils.get__pas_from_envelope.no_points")
        return None


def get_pian_from_envelope(bounds, zoom, request):
    """
    Funkce pro získaní pianů ze čtverce.

    musi zohlednit pristupnost [mapa_pian]

    :param bounds: Parametr ``bounds`` slouží jako vstup pro logiku funkce ``get_pian_from_envelope``.
    :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.
    :param request: Parametr ``request`` pracuje se s atributy ``user``, ovlivňuje větvení podmínek.

        :return: Vrací n-tici.
    """

    from core.constants import PIAN_POTVRZEN, ROLE_ARCHEOLOG_ID, ROLE_BADATEL_ID
    from django.db import connection
    from heslar.hesla import HESLAR_PIAN_PRESNOST
    from heslar.hesla_dynamicka import PRISTUPNOST_ANONYM_ID, PRISTUPNOST_ARCHEOLOG_ID, PRISTUPNOST_BADATEL_ID
    from heslar.models import Heslar

    bbox = """POLYGON((%s %s, %s %s, %s %s, %s %s, %s %s))"""
    bbox_query_params = [
        bounds["bottomLeft"]["lng"],
        bounds["bottomLeft"]["lat"],
        bounds["bottomRight"]["lng"],
        bounds["bottomRight"]["lat"],
        bounds["topRight"]["lng"],
        bounds["topRight"]["lat"],
        bounds["topLeft"]["lng"],
        bounds["topLeft"]["lat"],
        bounds["bottomLeft"]["lng"],
        bounds["bottomLeft"]["lat"],
    ]
    querysum = f"""select sum(p.count) from amcr_heat_pian_l2 p where "p"."st_centroid" && ST_GeomFromText('{bbox}', {EPSG_WGS84})"""

    pians = None
    with connection.cursor() as cursor:
        cursor.execute(querysum, bbox_query_params)
        result = cursor.fetchone()
        count = int(result[0]) if result[0] is not None else 0
        if count < LIMIT_PRVKU_ZOBRAZENI_HEATMAP * 2 or zoom > 7:
            presnost = Heslar.objects.filter(nazev_heslare__id=HESLAR_PIAN_PRESNOST).first().id - 1
            query = f"""select  p.ident_cely as "ident_cely", p.presnost-{presnost} as "presnost",'pian' as "type", ST_AsText(p.geom) as "geom",ST_AsText(ST_PointOnSurface(p.geom)) as "centroid" from pian p where ST_Intersects("p"."geom",ST_GeomFromText('{bbox}', {EPSG_WGS84}))"""
            query_params = list(bbox_query_params)
            if request.user.hlavni_role.id == ROLE_BADATEL_ID:
                query += f""" and (exists (select 1 from historie h where h.vazba = p.historie and h.uzivatel = {request.user.id} and h.typ_zmeny = 'PI01') or exists (select 1 from dokumentacni_jednotka dj where dj.pian = p.id and exists (select 1 from archeologicky_zaznam az where az.id = dj.archeologicky_zaznam and exists (select 1 from historie h2 where h2.vazba = az.historie and h2.uzivatel = {request.user.id} and h2.typ_zmeny = 'AZ01'))) or (exists (select 1 from dokumentacni_jednotka dj1 where dj1.pian = p.id and exists (select 1 from archeologicky_zaznam az where az.id = dj1.archeologicky_zaznam and az.pristupnost in ({PRISTUPNOST_ANONYM_ID}, {PRISTUPNOST_BADATEL_ID}))) and p.stav ={PIAN_POTVRZEN})) """
            elif request.user.hlavni_role.id == ROLE_ARCHEOLOG_ID:
                organization_ids = request.user.organizace_podstrom_ids
                query += f""" and (exists (select 1 from historie h where h.vazba = p.historie and h.organizace_snapshot_id = ANY(%s) and h.typ_zmeny = 'PI01') or exists (select 1 from dokumentacni_jednotka dj where dj.pian = p.id and exists (select 1 from archeologicky_zaznam az where az.id = dj.archeologicky_zaznam and exists (select 1 from historie h2 where h2.vazba = az.historie and h2.organizace_snapshot_id = ANY(%s) and h2.typ_zmeny = 'AZ01'))) or exists (select 1 from dokumentacni_jednotka dj where dj.pian = p.id and exists (select 1 from archeologicky_zaznam az where az.id = dj.archeologicky_zaznam and exists (select 1 from akce a1 where a1.archeologicky_zaznam = az.id and exists (select 1 from projekt p1 where p1.id = a1.projekt and p1.organizace = ANY(%s))))) or (exists (select 1 from dokumentacni_jednotka dj1 where dj1.pian = p.id and exists (select 1 from archeologicky_zaznam az where az.id = dj1.archeologicky_zaznam and az.pristupnost in ({PRISTUPNOST_ANONYM_ID}, {PRISTUPNOST_BADATEL_ID}, {PRISTUPNOST_ARCHEOLOG_ID}))) and p.stav = {PIAN_POTVRZEN}))"""
                query_params.extend([organization_ids] * 3)
            cursor.execute(query, query_params)
            pians = dictfetchall(cursor)
            count = len(pians)

    return pians, count


def get_list_map_records_in_envelope(layer, bounds, request):
    """
    Vrací permission-filtrovaný queryset záznamů daného workflow ve výřezu mapy pro DETAILNÍ
    zobrazení v mapovém výběru výpisu.

    Aplikuje stejná oprávnění jako příslušný výpis (přes route výpisu), takže uživatel v detailu
    uvidí jen záznamy, které smí vidět i v tabulce (role, organizace, vlastnictví, přístupnost).
    Geometrie akce/lokality je nesena PIANy přes dokumentační jednotky.

    :param layer: Identifikátor vrstvy (``"pas"`` | ``"projekt"`` | ``"akce"`` | ``"lokalita"`` | ``"3d"``).
    :param bounds: Rohy výřezu mapy (``topLeft``/``topRight``/``bottomRight``/``bottomLeft`` s ``lat``/``lng``).
    :param request: HTTP požadavek (kvůli uživateli a jeho oprávněním).

        :return: Trojici ``(queryset, typ_prvku, název_geometrického_pole)`` nebo ``(None, None, None)``
            pro neznámou vrstvu.
    """
    from copy import copy
    from types import SimpleNamespace

    from core.views import PermissionFilterMixin
    from django.contrib.gis.db.models.functions import PointOnSurface
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from heslar.hesla_dynamicka import PIAN_PRESNOST_KATASTR

    polygon = Polygon(
        (
            (bounds["bottomLeft"]["lng"], bounds["bottomLeft"]["lat"]),
            (bounds["bottomRight"]["lng"], bounds["bottomRight"]["lat"]),
            (bounds["topRight"]["lng"], bounds["topRight"]["lat"]),
            (bounds["topLeft"]["lng"], bounds["topLeft"]["lat"]),
            (bounds["bottomLeft"]["lng"], bounds["bottomLeft"]["lat"]),
        )
    )

    def perm_request(route):
        # kopie requestu s podstrčenou route výpisu, aby check_filter_permission použil jeho oprávnění
        # (a zároveň zůstaly dostupné ostatní atributy requestu – user, GET, META, session …)
        req = copy(request)
        req.resolver_match = SimpleNamespace(route=route, kwargs={})
        return req

    if layer == "pas":
        from pas.models import SamostatnyNalez
        from pas.views import PasPermissionFilterMixin

        qs = SamostatnyNalez.objects.filter(geom__isnull=False, geom__intersects=polygon)
        perm = PasPermissionFilterMixin()
        perm.request = perm_request("pas/vyber")
        perm.typ_zmeny_lookup = ZAPSANI_SN
        perm.permission_model_lookup = ""
        return perm.check_filter_permission(qs), "pas", "geom"

    if layer == "projekt":
        from projekt.models import Projekt
        from projekt.views import ProjektPermissionFilterMixin

        qs = Projekt.objects.filter(
            stav__gt=PROJEKT_STAV_VYTVORENY,
            geom__isnull=False,
            geom__intersects=polygon,
        )
        perm = ProjektPermissionFilterMixin()
        perm.request = perm_request("projekt/vyber")
        perm.typ_zmeny_lookup = ZAPSANI_PROJ
        perm.permission_model_lookup = ""
        return perm.check_filter_permission(qs), "projekt", "geom"

    if layer in ("akce", "lokalita"):
        from pian.models import Pian

        if layer == "akce":
            from arch_z.models import Akce as Model

            route = "arch-z/akce/vyber"
        else:
            from lokalita.models import Lokalita as Model

            route = "arch-z/lokalita/vyber"

        records = Model.objects.filter(
            archeologicky_zaznam__dokumentacni_jednotky_akce__pian__geom__isnull=False,
            archeologicky_zaznam__dokumentacni_jednotky_akce__pian__geom__intersects=polygon,
        )
        perm = PermissionFilterMixin()
        perm.request = perm_request(route)
        perm.typ_zmeny_lookup = ZAPSANI_AZ
        perm.permission_model_lookup = "archeologicky_zaznam__"
        records = perm.check_filter_permission(records)
        az_ids = records.values_list("archeologicky_zaznam_id", flat=True)
        pians = Pian.objects.filter(
            dokumentacni_jednotky_pianu__archeologicky_zaznam_id__in=az_ids,
            geom__intersects=polygon,
        ).distinct()
        # Katastrální PIAN se v mapě zobrazuje jako bod (viz pian_geom_expression), proto ho do výřezu
        # zahrneme jen tehdy, když ve výřezu leží i ten bod – jinak by se kreslily piny mimo obrazovku
        # a nafukovaly počty pro heatmapu. Hrubý filtr výše zůstává kvůli využití prostorového indexu.
        pians = pians.annotate(_pos=PointOnSurface("geom")).filter(
            ~Q(presnost=PIAN_PRESNOST_KATASTR) | Q(_pos__intersects=polygon)
        )
        return pians, "pian", "geom"

    if layer == "3d":
        from dokument.models import Dokument

        qs = Dokument.objects.filter(
            ident_cely__contains="3D", extra_data__geom__isnull=False, extra_data__geom__intersects=polygon
        )
        perm = PermissionFilterMixin()
        perm.request = perm_request("dokument/model/vyber")
        perm.typ_zmeny_lookup = ZAPSANI_DOK
        perm.permission_model_lookup = ""
        return perm.check_filter_permission(qs), "3d", "extra_data__geom"

    return None, None, None


def get_dj_akce_for_pian(pian_ident_cely, request):
    """
    Funkce pro pro ziskani dj/akce pro pian_ident_cely

    :param pian_ident_cely: Identifikátor ``pian_ident_cely`` používaný pro dohledání cílového záznamu.
    :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_dj_akce_for_pian``.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``values()``, None.
    """
    from core.views import PermissionFilterMixin
    from django.db.models import Q

    queryset = DokumentacniJednotka.objects.filter(Q(pian__geom__isnull=False)).filter(
        Q(pian__ident_cely=pian_ident_cely)
    )
    perm_object = PermissionFilterMixin()
    perm_object.request = request
    perm_object.typ_zmeny_lookup = ZAPSANI_AZ
    arch_zaznamy = ArcheologickyZaznam.objects.filter(dokumentacni_jednotky_akce__in=queryset)

    try:
        return queryset.filter(archeologicky_zaznam__in=perm_object.check_filter_permission(arch_zaznamy)).values(
            "ident_cely", "archeologicky_zaznam__ident_cely"
        )
    except IndexError:
        logger.debug(
            "core.utils.get_dj_akce_for_pian.no_records",
            extra={"ident_cely": pian_ident_cely},
        )
        return None


def dictfetchall(cursor):
    """
    Return all rows from a cursor as a dict

    :param cursor: Parametr ``cursor`` pracuje se s atributy ``description``, ``fetchall``, vstupuje do návratové hodnoty.

        :return: Vrací hodnotu podle větve zpracování.
    """
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def get_heatmap_pian(left, bottom, right, top, zoom):
    """
    Funkce pro získaní heat mapy pianů ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.
    :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``dictfetchall()``, None.
    """
    query = "select count, ST_AsText(st_centroid) as geometry from amcr_heat_pian_l2"
    query_zoom = (
        "select count*3 as count, ST_AsText(st_centroid) as geometry "
        "from amcr_heat_pian_lx2 where st_centroid && ST_MakeEnvelope(%s, %s, %s, %s,4326)"
    )
    try:
        # num = Pian.objects.raw(query, [left, bottom, right, top])
        cursor = connection.cursor()
        if zoom > 12:
            cursor.execute(query_zoom, [left, bottom, right, top])
        else:
            cursor.execute(query)
        return dictfetchall(cursor)
    except IndexError:
        logger.debug(
            "core.utils.get_heatmap_pian.no_heatmap",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_heatmap_pas(left, bottom, right, top, zoom):
    """
    Funkce pro získaní heat mapy pass ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.
    :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``dictfetchall()``, None.
    """
    query = "select count, ST_AsText(st_centroid) as geometry from amcr_heat_pas_l2"
    query_zoom = (
        "select count*3 as count, ST_AsText(st_centroid) as geometry "
        "from amcr_heat_pas_lx2 where st_centroid && ST_MakeEnvelope(%s, %s, %s, %s,4326)"
    )
    try:
        # num = Pian.objects.raw(query, [left, bottom, right, top])
        cursor = connection.cursor()
        if zoom > 12:
            cursor.execute(query_zoom, [left, bottom, right, top])
        else:
            cursor.execute(query)
        return dictfetchall(cursor)
    except IndexError:
        logger.debug(
            "core.utils.get_heatmap_pas.no_heatmap",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_heatmap_project(left, bottom, right, top, zoom):
    """
    Funkce pro získaní heat mapy projektů ze čtverce.

    :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
    :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
    :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
    :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.
    :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``dictfetchall()``, None.
    """
    query = "select count*30 as pocet, ST_AsGeoJSON(st_centroid) as geom_geojson from amcr_heat_projekt_l2"
    query_zoom = (
        "select count*30 as pocet, ST_AsGeoJSON(st_centroid) as geom_geojson from amcr_heat_projekt_lx2 "
        "where st_centroid && ST_MakeEnvelope(%s, %s, %s, %s,4326)"
    )
    try:
        # num = Pian.objects.raw(query, [left, bottom, right, top])
        cursor = connection.cursor()
        if zoom > 12:
            cursor.execute(query_zoom, [left, bottom, right, top])
        else:
            cursor.execute(query)
        return dictfetchall(cursor)
    except IndexError:
        logger.debug(
            "core.utils.get_heatmap_project.no_heatmap",
            extra={"left": left, "bottom": bottom, "right": right, "top": top},
        )
        return None


def get_message(az, message):
    """
    Funkce pro získaní textu správy podle záznamu.

    :param az: Parametr ``az`` se předává do volání ``str()``, ``getattr()``, pracuje se s atributy ``typ_zaznamu``, vstupuje do návratové hodnoty.
    :param message: Parametr ``message`` předává se do volání ``str()``, ``getattr()``, vstupuje do návratové hodnoty.

        :return: Vrací výsledek volání ``str()``.
    """
    return str(
        getattr(
            mc,
            str(dict(ArcheologickyZaznam.CHOICES)[az.typ_zaznamu].upper() + "_" + message),
        )
    )


class TwoQueryPaginator(Paginator):
    """
    Paginátor optimalizovaný pro tabulky se širokými řádky a řazením přes JOINy.

    Standardní stránkování řadí celou výsledkovou množinu i se širokými sloupci
    (TextFields ``popis``, ``poznamka`` apod.), což u velkých tabulek vynutí drahý
    quicksort. Tento paginátor nejprve seřadí a stránkuje pouze primární klíče
    (úzký řádek → rychlý top-N heapsort) a teprve pro konkrétní stránku načte plné
    objekty přes ``pk__in``. Řazení i ``select_related``/``prefetch_related``
    zůstávají z původního querysetu zachovány.

    První fáze předpokládá, že queryset vrací každý primární klíč nejvýše jednou.
    Deduplikaci zajišťují filtry (``distinct=True`` na poli, lokální ``.distinct()``
    v metodě filtru, nebo ``Exists`` poddotaz) a u některých výpisů také
    ``distinct("pk", *sort)`` na querysetu. Kdyby přesto duplicity vznikly
    (např. nový filtr bez deduplikace), stránka se dopočítá znovu s ``distinct()``
    – viz metoda ``page``. Pokud ``object_list`` není queryset, padá se zpět
    na standardní chování.
    """

    def _unwrap(self):
        """
        Získá podkladový queryset z ``object_list`` (BoundRows z django-tables2 nebo přímý QuerySet).

        :return: Dvojice ``(queryset, is_table)``; ``queryset`` je ``None``, neodpovídá-li struktura očekávání.
        """
        bound_rows = self.object_list
        if isinstance(bound_rows, QuerySet):
            # Přímé použití s QuerySetem (mimo django-tables2).
            return bound_rows, False
        # django-tables2: BoundRows -> TableData -> queryset.
        table_data = getattr(bound_rows, "data", None)
        queryset = getattr(table_data, "data", None)
        if isinstance(queryset, QuerySet):
            return queryset, True
        return None, True

    @cached_property
    def count(self):
        """
        Počet zobrazovaných záznamů = počet distinct primárních klíčů.

        Kdyby se počet počítal přes ``COUNT(*)`` z poddotazu s ``DISTINCT ON``
        (``distinct("pk", *sort)``), vynutilo by to setřídění celé množiny.
        Protože zobrazené řádky jsou jednoznačné podle pk, stačí
        ``COUNT(DISTINCT pk)`` bez řazení – řádově rychlejší. Platí stejně
        pro výpisy s list-level ``distinct("pk", *sort)`` i pro ty, které
        spoléhají na deduplikaci ve filtrech.

        :return: Počet záznamů.
        """
        queryset, _ = self._unwrap()
        if queryset is None:
            return len(self.object_list)
        return queryset.order_by().values("pk").distinct().count()

    def page(self, number):
        """
        Vrací stránku se záznamy načtenou dvoufázově (nejprve PK, pak plné objekty).

        :param number: Číslo požadované stránky.
        :return: Stránka paginátoru s objekty pro dané číslo stránky.
        """
        number = self.validate_number(number)
        bottom = (number - 1) * self.per_page
        top = bottom + self.per_page
        if top + self.orphans >= self.count:
            top = self.count

        queryset, is_table = self._unwrap()
        bound_rows = self.object_list

        if not isinstance(queryset, QuerySet):
            # Struktura neodpovídá očekávání (např. seznam místo querysetu) – fallback.
            return super().page(number)

        # Krok 1: seřadit a stránkovat pouze primární klíče (úzký řádek, rychlý sort).
        # select_related(None) odstraní JOINy přidané jen pro načtení souvisejících objektů;
        # JOINy nutné pro filter/order_by Django ponechá.
        pk_qs = queryset.select_related(None).values_list("pk", flat=True)
        pk_list = list(pk_qs[bottom:top])

        if len(pk_list) != len(set(pk_list)):
            # Pojistka: queryset joinuje víceřádkovou relaci bez deduplikace, takže se
            # klíče opakují a stránka by byla neúplná. Zopakujeme s distinct().
            logger.warning(
                "core.utils.TwoQueryPaginator.page.duplicate_pks",
                extra={"class_name": queryset.model.__name__},
            )
            pk_list = list(pk_qs.distinct()[bottom:top])

        # Krok 2: načíst plné objekty jen pro danou stránku; řazení zůstává z querysetu.
        page_qs = queryset.filter(pk__in=pk_list)

        if is_table:
            page_rows = BoundRows(data=page_qs, table=bound_rows.table, pinned_data=bound_rows.pinned_data)
            return self._get_page(page_rows, number, self)

        return self._get_page(page_qs, number, self)


def render_nahled_html(thumbnail_url, thumbnail_large_url, velky_pristupny):
    """
    Vykreslí HTML malého náhledu souboru v tabulce.

    Pokud je velký náhled uživateli nepřístupný, náhled se nedá otevřít v modalu; zobrazí se přes něj ikona
    zákazu a tooltip s informací, že je náhled nepřístupný.

    :param thumbnail_url: URL malého náhledu.
    :param thumbnail_large_url: URL velkého náhledu otevíraného v modalu.
    :param velky_pristupny: ``True``, pokud uživatel smí zobrazit velký náhled.
    :return: HTML řetězec s náhledem.
    """
    if velky_pristupny:
        return format_html(
            '<img src="{}" class="image-nahled" data-bs-toggle="modal" data-bs-target="#soubor-modal" '
            'loading="lazy" data-fullsrc="{}" style="opacity:0" onload="this.style.opacity=100">',
            thumbnail_url,
            thumbnail_large_url,
        )
    return format_html(
        '<span class="app-nahled-wrap" title="{}"><img src="{}" class="image-nahled image-nahled-blokovan" '
        'loading="lazy" style="opacity:0" onload="this.style.opacity=100">'
        '<span class="material-icons app-nahled-block" aria-hidden="true">block</span></span>',
        _("core.nahled.nepristupny.tooltip"),
        thumbnail_url,
    )


class ZaznamSNactenymTvurcem:
    """
    Obal záznamu pro vyhodnocení oprávnění, který má tvůrce záznamu a přístupnost už načtené.

    Metody ``Permissions`` si jinak tvůrce, jeho organizaci i přístupnost dohledávají dotazy pro každý záznam.
    Obal je vrací z hodnot načtených hromadně pro celou stránku seznamu a ostatní atributy (``stav``,
    ``ident_cely``) předává záznamu.
    """

    def __init__(self, zaznam, tvurce, organizace_tvurce=True):
        """
        Vytvoří obal.

        :param zaznam: Záznam, podle kterého se oprávnění vyhodnocuje (výsledek ``get_permission_object()``).
        :param tvurce: Uživatel, který záznam založil (s načtenou organizací), nebo ``None``.
        :param organizace_tvurce: ``True``, pokud je organizací záznamu organizace tvůrce (dokumenty); jinak se
            ``get_create_org()`` předá záznamu (samostatný nález vrací organizaci projektu a předanou organizaci).
        """
        self._zaznam = zaznam
        self._tvurce = tvurce
        self._organizace_tvurce = organizace_tvurce

    def __getattr__(self, name):
        """
        Předá ostatní atributy záznamu.

        :param name: Název atributu.
        :return: Hodnota atributu záznamu.
        """
        return getattr(self._zaznam, name)

    @property
    def pristupnost(self):
        """
        Vrátí přístupnost záznamu bez dotazu; k vyhodnocení oprávnění stačí její ``pk``.

        :return: Objekt s atributem ``pk`` (ID přístupnosti).
        """
        return SimpleNamespace(pk=self._zaznam.pristupnost_id)

    def get_create_user(self):
        """
        Vrátí uživatele, který záznam založil.

        :return: N-tice s tvůrcem, nebo prázdná n-tice, pokud není znám.
        """
        return (self._tvurce,) if self._tvurce else ()

    def get_create_org(self):
        """
        Vrátí organizace, podle kterých se posuzuje vlastnictví záznamu.

        :return: N-tice s organizací tvůrce (dokument), nebo organizace podle záznamu (samostatný nález);
            prázdná n-tice, pokud tvůrce není znám.
        """
        if not self._organizace_tvurce:
            return self._zaznam.get_create_org()
        return (self._tvurce.organizace,) if self._tvurce else ()


def nahled_kontext(typ_vazby, user, zaznamy):
    """
    Načte hromadně podklady pro vyhodnocení velkého náhledu všech záznamů jednoho seznamu.

    Pravidla matice se načtou vždy. Tvůrci záznamů a seznam ``PermissionsSkip`` se načtou jen tehdy, když
    pravidla obsahují podmínku, kterou nelze vyhodnotit bez nich; jinak vyhodnocení nepotřebuje další dotazy.

    :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d`` nebo ``pas``).
    :param user: Uživatel, pro kterého se oprávnění vyhodnocují.
    :param zaznamy: Záznamy seznamu (iterovatelné, projdou se jednou); ``historie_id`` určuje tvůrce.
    :return: Slovník s klíči ``pravidla``, ``tvurci`` (ID historie → tvůrce, nebo ``None``) a ``skips``;
        ``None``, pokud je náhled zakázán (neznámý typ vazby, nepřihlášený uživatel).
    """
    from core.constants import ZAPSANI_DOK, ZAPSANI_SN
    from core.models import PermissionsSkip, nahled_pravidla
    from historie.models import Historie

    pravidla = nahled_pravidla(typ_vazby, True, user)
    if pravidla is None:
        return None
    kontext = {"pravidla": pravidla, "tvurci": None, "skips": None}
    podminky = [p for p in pravidla if not (p.base and not (p.status or p.ownership or p.accessibility))]
    if not podminky or len(podminky) < len(pravidla):
        return kontext
    kontext["skips"] = list(PermissionsSkip.objects.filter(user=user).values_list("ident_list", flat=True))
    if any(p.ownership or p.accessibility for p in podminky):
        vazby = {z.historie_id for z in zaznamy if z.historie_id}
        typ_zmeny = ZAPSANI_SN if typ_vazby == "pas" else ZAPSANI_DOK
        tvurci = {}
        for zaznam in (
            Historie.objects.filter(vazba_id__in=vazby, typ_zmeny=typ_zmeny)
            .select_related("uzivatel__organizace")
            .order_by("pk")
        ):
            tvurci.setdefault(zaznam.vazba_id, zaznam.uzivatel)
        kontext["tvurci"] = tvurci
    return kontext


def velky_nahled_pristupny_v_kontextu(kontext, typ_vazby, user, record):
    """
    Vyhodnotí velký náhled jednoho záznamu z podkladů načtených ``nahled_kontext``, bez dalších dotazů.

    :param kontext: Výsledek ``nahled_kontext`` (``None`` znamená zakázáno).
    :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d`` nebo ``pas``).
    :param user: Uživatel, pro kterého se oprávnění vyhodnocuje.
    :param record: Záznam (má ``ident_cely``, ``historie_id`` a ``get_permission_object()``).
    :return: ``True``, pokud uživatel smí velký náhled zobrazit.
    """
    from core.models import check_nahled_permissions

    if kontext is None:
        return False
    objekt = record.get_permission_object()
    if kontext["tvurci"] is not None:
        objekt = ZaznamSNactenymTvurcem(
            objekt, kontext["tvurci"].get(record.historie_id), organizace_tvurce=typ_vazby != "pas"
        )
    return check_nahled_permissions(
        typ_vazby,
        True,
        user,
        record.ident_cely,
        permission_object=objekt,
        pravidla=kontext["pravidla"],
        perm_skips=kontext["skips"],
    )


def oznac_velky_nahled(user, dokumenty):
    """
    Označí dokumenty atributem ``velky_nahled_pristupny`` podle oprávnění uživatele k velkému náhledu.

    Podklady se načtou hromadně zvlášť pro běžné dokumenty a modely 3D, takže počet dotazů nezávisí na
    počtu dokumentů. Atribut používá šablona řádku tabulky dokumentů.

    :param user: Uživatel, pro kterého se oprávnění vyhodnocují.
    :param dokumenty: Dokumenty (iterovatelné, projdou se jednou).
    :return: Seznam označených dokumentů ve stejném pořadí.
    """
    dokumenty = list(dokumenty)
    for typ_vazby in ("dokument", "model3d"):
        skupina = [d for d in dokumenty if d.je_model_3d == (typ_vazby == "model3d")]
        kontext = nahled_kontext(typ_vazby, user, skupina)
        for dokument in skupina:
            dokument.velky_nahled_pristupny = velky_nahled_pristupny_v_kontextu(kontext, typ_vazby, user, dokument)
    return dokumenty


def velky_nahled_pristupny(table, typ_vazby, record):
    """
    Zjistí, zda smí uživatel tabulky zobrazit velký náhled záznamu v řádku seznamu.

    Podklady se načtou hromadně pro všechny řádky aktuální stránky při prvním řádku a uloží se na instanci
    tabulky, takže počet dotazů nezávisí na počtu řádků.

    :param table: Tabulka; uživatel se bere z ``table.request`` (nastavuje ho ``RequestConfig``).
    :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d`` nebo ``pas``).
    :param record: Záznam v řádku tabulky (má ``ident_cely``, ``historie_id`` a ``get_permission_object()``).
    :return: ``True``, pokud je velký náhled přístupný; bez požadavku (např. při exportu) ``False``.
    """
    user = getattr(getattr(table, "request", None), "user", None)
    cache = table.__dict__.setdefault("_nahled_kontext", {})
    if typ_vazby not in cache:
        radky = table.page.object_list if getattr(table, "page", None) is not None else getattr(table, "rows", ())
        cache[typ_vazby] = nahled_kontext(typ_vazby, user, (radek.record for radek in radky))
    return velky_nahled_pristupny_v_kontextu(cache[typ_vazby], typ_vazby, user, record)


class SearchTable(ColumnShiftTableBootstrap4):
    """
    Základní setup pro tabulky používané v aplikaci.

    Obsahuje metodu na získaní sloupců které mají byt zobrazeny.
    """

    columns_to_hide = []
    app = None
    column_excluded = ["ident_cely"]

    def get_column_default_show(self):
        """
        Vrací column default show.

        :return: Vrací výsledek volání ``get_column_default_show()``.
        """
        self.column_default_show = list(set(self.columns.columns.keys()) - set(self.columns_to_hide))
        return super(SearchTable, self).get_column_default_show()

    def render_nahled(self, value, record):
        """
        Metoda pro správně zobrazení náhledu souboru.

        :param value: Parametr ``value`` slouží jako vstup pro logiku funkce ``render_nahled``.
        :param record: Parametr ``record`` pracuje se s atributy ``soubory``, ``ident_cely``, ovlivňuje větvení podmínek.

            :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``format_html()``, str.
        """
        from core.models import prvni_soubor_dle_nazvu
        from pas.models import SamostatnyNalez

        record: SamostatnyNalez
        soubor = prvni_soubor_dle_nazvu(record.soubory.soubory.all())
        if soubor is not None:
            from core.models import Soubor

            soubor: Soubor
            soubor_url = soubor.thumbnail_url("pas", record.ident_cely)
            return format_html(
                '<img src="{}" class="image-nahled" data-bs-toggle="modal" data-bs-target="#soubor-modal" '
                'style="opacity:0" onload="this.style.opacity=100">',
                soubor_url,
            )
        return ""

    def get_all_idents(self):
        """
        Vrátí seznam identifikátorů záznamů tabulky.

        :return: Vrací výsledek volání ``join()``.
        """
        return ",".join([record.record.ident_cely for record in self.paginated_rows])


def find_pos_with_backup(lang, project_apps=True, django_apps=False, third_party_apps=False):
    """
    scans a couple possible repositories of gettext catalogs for the given

    language code

    :param lang: Textová hodnota `lang` používaná pro vyhledání, pojmenování nebo hlášení stavu.
    :param project_apps: Parametr ``project_apps`` ovlivňuje větvení podmínek.
    :param django_apps: Parametr ``django_apps`` ovlivňuje větvení podmínek.
    :param third_party_apps: Parametr ``third_party_apps`` ovlivňuje větvení podmínek.

        :return: Vrací výsledek volání ``list()``.
    """

    paths = []

    # project/locale
    if settings.SETTINGS_MODULE:
        parts = settings.SETTINGS_MODULE.split(".")
    else:
        # Pokud je `settings.SETTINGS_MODULE` None, pravděpodobně běží testovací režim.
        # a bylo použito `override_settings()`.
        # Viz: https://code.djangoproject.com/ticket/25911
        parts = os.environ.get(ENVIRONMENT_VARIABLE).split(".")
    project = __import__(parts[0], {}, {}, [])
    abs_project_path = os.path.normpath(os.path.abspath(os.path.dirname(project.__file__)))
    if project_apps:
        if os.path.exists(os.path.abspath(os.path.join(os.path.dirname(project.__file__), "locale"))):
            paths.append(os.path.abspath(os.path.join(os.path.dirname(project.__file__), "locale")))
        if os.path.exists(os.path.abspath(os.path.join(os.path.dirname(project.__file__), "..", "locale"))):
            paths.append(os.path.abspath(os.path.join(os.path.dirname(project.__file__), "..", "locale")))

    # Dočasný soubor slouží jen k ověření, zda souborový systém rozlišuje velikost písmen;
    # deskriptor se hned zavře a soubor smaže, aby se při každém volání nehromadily.
    tmphandle, tmppath = tempfile.mkstemp()
    try:
        case_sensitive_file_system = not os.path.exists(tmppath.upper())
    finally:
        os.close(tmphandle)
        with contextlib.suppress(OSError):
            os.unlink(tmppath)

    # django/locale
    if django_apps:
        django_paths = cache.get("rosetta_django_paths")
        if django_paths is None:
            django_paths = []
            for root, dirnames, filename in os.walk(os.path.abspath(os.path.dirname(django.__file__))):
                if "locale" in dirnames:
                    django_paths.append(os.path.join(root, "locale"))
                    continue
            cache.set("rosetta_django_paths", django_paths, 60 * 60)
        paths = paths + django_paths
    # settings
    for localepath in settings.LOCALE_PATHS:
        if os.path.isdir(localepath):
            paths.append(localepath)

    # project/app/locale
    for app_ in apps.get_app_configs():
        if rosetta_settings.EXCLUDED_APPLICATIONS and app_.name in rosetta_settings.EXCLUDED_APPLICATIONS:
            continue

        app_path = app_.path
        # django apps
        if "contrib" in app_path and "django" in app_path and not django_apps:
            continue

        # third party external
        if not third_party_apps and abs_project_path not in app_path:
            continue

        # local apps
        if not project_apps and abs_project_path in app_path:
            continue

        if os.path.exists(os.path.abspath(os.path.join(app_path, "locale"))):
            paths.append(os.path.abspath(os.path.join(app_path, "locale")))
        if os.path.exists(os.path.abspath(os.path.join(app_path, "..", "locale"))):
            paths.append(os.path.abspath(os.path.join(app_path, "..", "locale")))

    ret = set()
    langs = [lang]
    if "-" in lang:
        _l, _c = map(lambda x: x.lower(), lang.split("-", 1))
        langs += ["%s_%s" % (_l, _c), "%s_%s" % (_l, _c.upper()), "%s_%s" % (_l, _c.capitalize())]
    elif "_" in lang:
        _l, _c = map(lambda x: x.lower(), lang.split("_", 1))
        langs += ["%s-%s" % (_l, _c), "%s-%s" % (_l, _c.upper()), "%s_%s" % (_l, _c.capitalize())]

    paths = map(os.path.normpath, paths)
    paths = list(set(paths))
    for path in paths:
        # Exclude paths
        if path not in rosetta_settings.ROSETTA_EXCLUDED_PATHS:
            for lang_ in langs:
                dirname = os.path.join(path, lang_, "LC_MESSAGES")
                for fn in rosetta_settings.POFILENAMES:
                    filename = os.path.join(dirname, fn)
                    abs_path = os.path.abspath(filename)
                    # On case insensitive filesystems (looking at you, MacOS)
                    # Porovná absolutní cestu k PO souboru v malých písmenech.
                    # to all lowercased paths already collected.
                    # Na běžných souborových systémech to nepředstavuje problém.
                    if not case_sensitive_file_system:
                        if filename.lower() in [p.lower() for p in ret]:
                            continue
                    if os.path.isfile(abs_path):
                        ret.add(abs_path)
                pattern = os.path.join(dirname, "django_backup_*.po")
                matching_files = glob.glob(pattern)
                if matching_files:
                    for file_path in matching_files:
                        abs_path = os.path.abspath(file_path)
                        if not case_sensitive_file_system:
                            if file_path.lower() in [p.lower() for p in ret]:
                                continue
                        if os.path.isfile(abs_path):
                            ret.add(abs_path)
    return list(sorted(ret))


class SessionIdentifier:
    """Implementuje komponentu ``SessionIdentifier`` v rámci aplikace."""

    def __init__(self, request):
        """
        Inicializuje instanci třídy.

        :param request: Parametr ``request`` předává se do volání ``_generate_session_key()``.
        """
        self.cache_key = self._generate_session_key(request)

    def _generate_session_key(self, request):
        """
        Vygeneruje session key.

        :param request: Parametr ``request`` pracuje se s atributy ``session``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :return: Nově vytvořená hodnota připravená touto funkcí.
        """
        if "session_uuid" not in request.session:
            request.session["session_uuid"] = str(uuid.uuid4())  # Vytvoří unikátní ID
            request.session.modified = True
        return f"session_{request.session['session_uuid']}_key"

    def clear_cached_files(self):
        """Provádí operaci clear cached files."""
        cache.delete(f"{self.cache_key}_files")

    def set_ident(self, ident_cely, timeout=3600):
        """
        Uloží identifikátor záznamu do session cache.

        Při změně identifikátoru vymaže cache souborů.

        :param ident_cely: Identifikátor záznamu ukládaný do cache.
        :param timeout: Platnost hodnoty v cache v sekundách.
        """
        old_ident_cely = self.get_ident()
        if old_ident_cely != ident_cely:
            self.clear_cached_files()
        cache.set(self.cache_key, ident_cely, timeout)

    def get_ident(self):
        """
        Vrací ident. v aplikaci.

        :return: Vrací výsledek volání ``get()``.
        """
        return cache.get(self.cache_key, None)

    def add_file_reference(self, ident, timeout=3600):
        """
        Provádí operaci add file reference.

        :param ident: Identifikátor ``ident`` používaný pro dohledání cílového záznamu.
        :param timeout: Časový údaj ``timeout`` použitý při filtrování nebo výpočtu.
        """
        files = cache.get(f"{self.cache_key}_files", set())
        files.add(ident)
        cache.set(f"{self.cache_key}_files", files, timeout)

    def file_exists(self, ident):
        """
        Zjistí, zda je identifikátor mezi referencemi na soubory v session cache.

        :param ident: Identifikátor souboru nebo záznamu k ověření.
        """
        files = cache.get(f"{self.cache_key}_files", set())
        if ident in files:
            return True
        return False

    def remove_file_reference(self, ident):
        """
        Provádí operaci remove file reference.

        :param ident: Identifikátor ``ident`` používaný pro dohledání cílového záznamu.
        """
        files = cache.get(f"{self.cache_key}_files", set())
        if ident in files:
            files.remove(ident)
            cache.set(f"{self.cache_key}_files", files)

    def get_cached_files(self):
        """
        Vrací cached files.

        :return: Vrací proměnná ``files``.
        """
        files = cache.get(f"{self.cache_key}_files", set())
        return files

    def set_project_ownership(self, ident_cely, timeout=7200):
        """
        Uloží vlastnictví projektu pro anonymního uživatele do Redis.
        Používá se pro ověření, že anonymní uživatel může nahrávat soubory pouze k projektu, který sám vytvořil.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``set()``.
        :param timeout: Časový údaj ``timeout`` použitý při filtrování nebo výpočtu.
        """
        from core.connectors import RedisConnector

        r = RedisConnector.get_connection_decode()
        key = f"anonymous_project_owner_{self.cache_key}"
        r.set(key, ident_cely, ex=timeout)

    def verify_project_ownership(self, ident_cely):
        """
        Ověří, zda anonymní uživatel vlastní daný projekt.

        :param ident_cely: Parametr ``ident_cely`` vstupuje do návratové hodnoty.
        :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.
        """
        from core.connectors import RedisConnector

        r = RedisConnector.get_connection_decode()
        key = f"anonymous_project_owner_{self.cache_key}"
        stored_ident = r.get(key)
        return stored_ident == ident_cely


def get_set_maintenance_in_cache():
    """
    Funkce pro získání nastavení údržby z cache.

    :return: Vrací proměnná ``maintenance``.
    """
    maintenance = cache.get("maintenance")
    if maintenance is None:
        from core.models import OdstavkaSystemu

        odstavka = OdstavkaSystemu.objects.filter(
            info_od__lte=datetime.today(),
            status=True,
        ).order_by("-datum_odstavky", "-cas_odstavky")
        if odstavka.count() > 0:
            maintenance = odstavka[0]
            cache.set("maintenance", maintenance, settings.AUTO_LOGOUT.get("MAINTENANCE_CACHE_TIMEOUT", 600))
        else:
            cache.set("maintenance", False, settings.AUTO_LOGOUT.get("MAINTENANCE_CACHE_TIMEOUT", 600))
            maintenance = False
    return maintenance


def is_maintenance_in_progress():
    """
    Funkce pro zjištění, zda je údržba v průběhu.

    :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
    """
    maintenance = get_set_maintenance_in_cache()
    if maintenance:
        if get_timezone().localize(
            datetime.combine(maintenance.datum_odstavky, maintenance.cas_odstavky)
        ) <= datetime.now(get_timezone()):
            return True
    return False


def translate_status_value(raw):
    """Přeloží hodnotu načtenou z Redis (ID nebo obálka ``{id, params}``).

    Standardizační pravidlo: worker ukládá do Redis pouze překladová ID (případně obálku
    ``{"id": <id>, "params": {...}}`` pro parametrizované zprávy), nikoli přeložené texty. Tento
    helper překlad provádí až na straně čtenáře — v ``core.views`` v locale přihlášeného admina,
    v ``cron.tasks`` v jazyce aktivním při zápisu XLSX reportu.

    Protipól k ``cron.tasks.translation_value``, který obálku vytváří. Bydlí v ``core.utils``,
    protože ho potřebují oba čtenáři (``core.views`` i ``cron.tasks``) a ``cron.tasks`` (načítaný
    při startu Celery workeru) nesmí na úrovni modulu záviset na ``core.views``.

    :param raw: Hodnota z Redis — ``None``, plain ID (str/bytes), nebo JSON obálka (str/bytes)
        s klíči ``id``, volitelně ``params`` a ``raw``. Zpětně kompatibilní: pokud hodnota není
        obálka, přeloží se jako ID; pokud překlad chybí, ``_()`` vrátí ID doslova.
    :return: Přeložený řetězec, nebo ``None`` pokud je vstup ``None``.
    """
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return _(raw)
    if isinstance(obj, dict) and "id" in obj:
        params = obj.get("params") or {}
        if obj.get("raw"):
            # Raw exception message — composed at raise time from translated mapper fragments +
            # runtime data; rendered verbatim (carve-out, see translation_value docstring).
            return params.get("message", "")
        try:
            return _(obj["id"]).format(**params)
        except (KeyError, IndexError, ValueError):
            # ValueError covers a stray/literal brace in the translated string that breaks
            # str.format(); fall back to the untouched translation.
            return _(obj["id"])
    return _(raw)


IMPORT_REPORT_SUBDIRECTORY = "reports"


def check_import_report_directory(check_writable=True):
    """
    Ověří konfiguraci importního adresáře a připraví v něm podadresář pro reporty.

    Sdílená kontrola pro ``cron.tasks`` (běžící úlohy) i ``core.admin_sites`` (formulář před
    nahráním) — obě strany musí souhlasit, jinak by admin nahrál soubor, který by úloha odmítla
    zpracovat (a report by neměl kam uložit). Podadresář ``reports`` se vytvoří, pokud chybí;
    zápis se ověřuje vytvořením a smazáním dočasného souboru.

    :param check_writable: Pokud ``True``, ověří zapisovatelnost podadresáře reports vytvořením
        a smazáním dočasného souboru.
    :return: Trojice ``(import_directory_path, reports_directory_path, error)``. Při úspěchu je
        ``error`` ``None``; při chybě jsou obě cesty ``None`` a ``error`` obsahuje popis problému.
    """
    try:
        import_directory_settings_obj = CustomAdminSettings.objects.get(item_id="import_directory_settings")
        import_directory_settings = json.loads(import_directory_settings_obj.value)
        import_directory_path = import_directory_settings.get("DIRECTORY_PATH")
        if not import_directory_path:
            return None, None, "core.utils.check_import_report_directory.missing_directory_path"
        if not os.path.isdir(import_directory_path):
            return (
                None,
                None,
                "core.utils.check_import_report_directory.directory_not_found: {}".format(import_directory_path),
            )
    except (CustomAdminSettings.DoesNotExist, json.JSONDecodeError, ValueError, KeyError) as err:
        return None, None, "core.utils.check_import_report_directory.invalid_settings: {}".format(err)

    reports_directory_path = os.path.join(import_directory_path, IMPORT_REPORT_SUBDIRECTORY)
    try:
        os.makedirs(reports_directory_path, exist_ok=True)
    except OSError as err:
        return None, None, "core.utils.check_import_report_directory.cannot_create_reports_directory: {}".format(err)

    if check_writable:
        probe_path = os.path.join(reports_directory_path, ".write_check_{}".format(uuid.uuid4().hex))
        try:
            with open(probe_path, "wb"):
                pass
            os.remove(probe_path)
        except OSError as err:
            return None, None, "core.utils.check_import_report_directory.reports_directory_not_writable: {}".format(err)

    return import_directory_path, reports_directory_path, None


IMPORT_REPORT_INDEX_FILENAME = "index.json"


class ImportReportIndexError(Exception):
    """Vyvoláno, když index reportů odkazuje na XLSX soubor, který na disku fyzicky chybí."""

    def __init__(self, missing_job_ids):
        """
        Inicializuje instanci třídy.

        :param missing_job_ids: Seznam ``job_id`` úloh, jejichž report v indexu chybí na disku.
        """
        self.missing_job_ids = missing_job_ids
        super().__init__("Import report index references missing files for job_ids={}".format(missing_job_ids))


def _import_report_index_path(reports_directory_path):
    """
    Vrátí cestu k JSON indexu uložených importních reportů.

    :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
    :return: Absolutní cesta k souboru ``index.json``.
    """
    return os.path.join(reports_directory_path, IMPORT_REPORT_INDEX_FILENAME)


def read_import_report_index(reports_directory_path):
    """
    Načte index uložených importních reportů, seřazený od nejnovějšího.

    Chybějící nebo poškozený index se považuje za prázdný seznam (report ještě nebyl uložen,
    nebo je index dočasně nekonzistentní) — čtenář kvůli tomu nesmí spadnout.

    :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
    :return: Seznam záznamů ``{"job_id", "file_name", "stage", "updated_at"}``.
    """
    index_path = _import_report_index_path(reports_directory_path)
    try:
        with open(index_path, "r", encoding="utf-8") as f:
            entries = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        logger.error(
            "core.utils.read_import_report_index.corrupt_index",
            extra={"file": index_path, "error": str(err)},
        )
        return []
    entries.sort(key=lambda entry: entry.get("updated_at", ""), reverse=True)
    return entries


def upsert_import_report_index_entry(reports_directory_path, job_id, file_name, stage):
    """
    Zapíše nebo aktualizuje záznam importní úlohy v JSON indexu reportů.

    Volá se pokaždé, když ``cron.tasks.save_import_report_to_disk`` úspěšně zapíše XLSX, takže
    index vždy odpovídá poslední známé fázi úlohy — dohledatelnost reportů i po expiraci Redis
    klíčů (zákaznický požadavek). Zápis je atomický (dočasný soubor + ``os.replace``).

    :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
    :param job_id: Identifikátor importní úlohy.
    :param file_name: Jméno XLSX souboru reportu (bez cesty).
    :param stage: Aktuální fáze úlohy (``cron.tasks.IMPORT_PHASE_*``).
    """
    index_path = _import_report_index_path(reports_directory_path)
    entries = [entry for entry in read_import_report_index(reports_directory_path) if entry.get("job_id") != job_id]
    entries.append(
        {
            "job_id": job_id,
            "file_name": file_name,
            "stage": stage,
            "updated_at": timezone.now().isoformat(),
        }
    )
    tmp_path = "{}.tmp".format(index_path)
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, index_path)


def check_import_report_index_files_exist(entries, reports_directory_path):
    """
    Ověří, že pro každý záznam indexu existuje odpovídající XLSX soubor na disku.

    Každému záznamu doplní klíč ``"exists"`` (mutace in-place), takže volající může zobrazit
    i položky s chybějícím souborem. Přesto na konci vyvolá výjimku, pokud nějaký soubor chybí —
    volající musí chybu buď zachytit a zobrazit, nebo ji nechat propagovat (zákaznický požadavek:
    nesoulad indexu a disku se nesmí tiše přehlédnout).

    :param entries: Seznam záznamů z ``read_import_report_index``.
    :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
    :raises ImportReportIndexError: Pokud index odkazuje na soubor, který na disku chybí.
    """
    missing_job_ids = []
    for entry in entries:
        file_name = os.path.basename(entry.get("file_name") or "")
        entry["exists"] = bool(file_name) and os.path.isfile(os.path.join(reports_directory_path, file_name))
        if not entry["exists"]:
            missing_job_ids.append(entry.get("job_id"))
    if missing_job_ids:
        logger.error(
            "core.utils.check_import_report_index_files_exist.missing_files",
            extra={"job_id": missing_job_ids, "file": reports_directory_path},
        )
        raise ImportReportIndexError(missing_job_ids)


def get_timezone():
    """
    Funkce pro získání časového pásma z nastavení.

    :return: Vrací výsledek volání ``timezone()``.
    """
    try:
        return pytz.timezone(settings.TIME_ZONE)
    except Exception as err:
        logger.error("core.utils.get_timezone.error", extra={"error": err, "value": settings.TIME_ZONE})
        return pytz.timezone("Europe/Prague")


def hodnota_pro_log(hodnota):
    """
    Převede strukturovanou hodnotu na JSON řetězec pro textové pole v ``extra`` logu.

    Šablona ``amcr_template`` v Elasticsearch mapuje pole jako ``data``, ``error``,
    ``initial`` nebo ``warning`` na typ ``text``. ``python-logstash`` posílá ``dict``
    a ``list`` beze změny (včetně podtříd jako ``QueryDict`` nebo ``ErrorDict``),
    takže v takovém poli dorazí JSON objekt, Elasticsearch dokument odmítne a Logstash
    celou událost zahodí (issue #4397). Proto se hodnota serializuje na řetězec už
    v aplikaci.

    Chyby formulářů (``ErrorDict``, ``ErrorList``) se převádí přes ``get_json_data()``:
    ``ErrorList`` je ``UserList``, takže přímý ``json.dumps`` by z něj udělal prázdný
    seznam. Vnořený řetězec, který je sám JSON objektem nebo polem (např.
    ``optimistic_lock_data`` ve ``form.initial``), se rozbalí, aby se nezakódoval podruhé
    a v logu nebyl plný escapovaných uvozovek. Ostatní neserializovatelné objekty (lazy
    překlady, modely, data, ``Decimal``) se převádí přes ``str()``.

    :param hodnota: Libovolná hodnota - dict, list, chyby formuláře či formsetu.
    :return: JSON řetězec (``ensure_ascii=False``).
    """

    def _normalizuj(obj):
        if hasattr(obj, "get_json_data"):
            return obj.get_json_data()
        if isinstance(obj, dict):
            return {str(klic): _normalizuj(polozka) for klic, polozka in obj.items()}
        if isinstance(obj, (list, tuple, set)):
            return [_normalizuj(polozka) for polozka in obj]
        if isinstance(obj, str) and obj[:1] in ("{", "["):
            try:
                return _normalizuj(json.loads(obj))
            except ValueError:
                return obj
        return obj

    return json.dumps(_normalizuj(hodnota), ensure_ascii=False, default=str)


def iter_pk_chunks(queryset, chunk_size=1000):
    """
    Prochází queryset po dávkách seřazených podle primárního klíče (keyset stránkování).

    Náhrada za ``QuerySet.iterator()``: obě databázová spojení mají ``DISABLE_SERVER_SIDE_CURSORS = True``,
    takže ``iterator()`` nestreamuje, ale jedním ``SELECT`` natáhne celou výslednou sadu na klienta.
    Takový dotaz musí včetně přenosu všech řádků doběhnout v rámci ``statement_timeout`` a u velkých
    tabulek drží celou sadu v paměti procesu. Tato funkce místo toho načítá každou dávku samostatným
    dotazem ``... WHERE pk > posledni_pk ORDER BY pk LIMIT chunk_size``, v paměti je vždy jen jedna
    dávka. Prefetch a ``select_related`` definované na querysetu se aplikují na každou dávku.

    Záznamy přidané během průchodu s vyšším PK se ještě zpracují, smazané se přeskočí; procházející
    kód nesmí měnit PK ani příslušnost záznamu do iterované množiny.

    :param queryset: Queryset ke zpracování (přeřadí se podle ``pk``).
    :param chunk_size: Počet záznamů načtených jedním dotazem.
    :return: Generátor instancí modelu v pořadí podle primárního klíče.
    """
    ordered = queryset.order_by("pk")
    last_pk = None
    while True:
        chunk_query = ordered if last_pk is None else ordered.filter(pk__gt=last_pk)
        chunk = list(chunk_query[:chunk_size])
        if not chunk:
            return
        yield from chunk
        if len(chunk) < chunk_size:
            return
        last_pk = chunk[-1].pk

import datetime
import functools
import math
import re
from abc import ABC
from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal

from adb.models import Adb, Kladysm5, VyskovyBod
from arch_z.models import Akce, AkceVedouci, ArcheologickyZaznam, ArcheologickyZaznamKatastr, ExterniOdkaz
from core.constants import DOKUMENT_RELATION_TYPE
from core.coordTransform import transform_geom_to_sjtsk, transform_geom_to_wgs84
from core.distribution_names import (
    IMPLICIT_DISTRIBUTION_NAMES,
    find_distribution_prefix_collisions,
    has_unsafe_distribution_segments,
    is_reserved_distribution_name,
    normalize_distribution_name,
)
from core.forms import ImportDataAdminForm
from core.ident_cely import get_record_from_ident
from core.models import Soubor, SouborVazby
from core.translation import format_message
from dj.models import DokumentacniJednotka
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.contrib.gis.db import models as pgmodels
from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException, GEOSGeometry
from django.contrib.postgres.fields import DateRangeField
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db import models, router
from django.db.backends.postgresql.psycopg_any import DateRange
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop
from dokument.models import (
    Dokument,
    DokumentAutor,
    DokumentCast,
    DokumentExtraData,
    DokumentJazyk,
    DokumentOsoba,
    DokumentPosudek,
    Let,
    Tvar,
)
from ez.models import ExterniZdroj, ExterniZdrojAutor, ExterniZdrojEditor
from heslar.hesla import (
    HESLAR_ADB_PODNET,
    HESLAR_ADB_TYP,
    HESLAR_AKCE_TYP,
    HESLAR_AKTIVITA,
    HESLAR_AREAL,
    HESLAR_DATUM_SPECIFIKACE,
    HESLAR_DJ_TYP,
    HESLAR_DOHLEDNOST,
    HESLAR_DOKUMENT_FORMAT,
    HESLAR_DOKUMENT_MATERIAL,
    HESLAR_DOKUMENT_NAHRADA,
    HESLAR_DOKUMENT_RADA,
    HESLAR_DOKUMENT_TYP,
    HESLAR_DOKUMENT_ULOZENI,
    HESLAR_DOKUMENT_ZACHOVALOST,
    HESLAR_EXTERNI_ZDROJ_TYP,
    HESLAR_JAZYK,
    HESLAR_JISTOTA_URCENI,
    HESLAR_LETFOTO_TVAR,
    HESLAR_LETISTE,
    HESLAR_LICENCE,
    HESLAR_LOKALITA_DRUH,
    HESLAR_LOKALITA_TYP,
    HESLAR_NALEZOVE_OKOLNOSTI,
    HESLAR_OBDOBI,
    HESLAR_OBJEKT_DRUH,
    HESLAR_OBJEKT_SPECIFIKACE,
    HESLAR_ORGANIZACE_TYP,
    HESLAR_PAMATKOVA_OCHRANA,
    HESLAR_PIAN_PRESNOST,
    HESLAR_PIAN_TYP,
    HESLAR_POCASI,
    HESLAR_POSUDEK_TYP,
    HESLAR_PREDMET_DRUH,
    HESLAR_PREDMET_SPECIFIKACE,
    HESLAR_PRISTUPNOST,
    HESLAR_PROJEKT_TYP,
    HESLAR_STAV_DOCHOVANI,
    HESLAR_UDALOST_TYP,
    HESLAR_VYSKOVY_BOD_TYP,
    HESLAR_ZEME,
)
from heslar.hesla_dynamicka import TYP_DJ_KATASTR
from heslar.models import (
    Heslar,
    HeslarDatace,
    HeslarDokumentTypMaterial,
    HeslarHierarchie,
    HeslarNazev,
    HeslarOdkaz,
    RuianKatastr,
    RuianKraj,
    RuianOkres,
)
from historie.models import Historie, HistorieVazby
from komponenta.models import Komponenta, KomponentaAktivita, KomponentaVazby
from lokalita.models import Lokalita
from nalez.models import NalezObjekt, NalezPredmet
from neidentakce.models import NeidentAkce, NeidentAkceVedouci
from notifikace_projekty.models import Pes
from oznameni.models import Oznamovatel
from pas.models import SamostatnyNalez, UzivatelSpoluprace
from pian.models import Kladyzm, Pian, vytvor_pian
from projekt.models import Projekt, ProjektKatastr
from uzivatel.models import Organizace, Osoba, User, UserNotificationType
from xml_generator.models import ModelWithMetadata


@dataclass
class ImportDataValidationResult:
    """
    Datová třída reprezentující výsledek validace jednoho záznamu při importu dat.

    :ivar item_order: Pořadové číslo záznamu v importu.
    :ivar file_name: Název CSV souboru, ze kterého záznam pochází.
    :ivar primary_key_import: Primární klíč záznamu v datovém souboru.
    :ivar primary_key_table: Primární klíč záznamu v databázi.
    :ivar validation_result: Textový popis výsledku validace (úspěch nebo chybová zpráva).
    """

    item_order: int
    file_name: str
    primary_key_import: str = ""
    primary_key_table: str = ""
    validation_result: str = ""

    def to_dict(self) -> dict:
        """
        Serializuje instanci do slovníku vhodného pro uložení jako JSON.

        :return: Slovník s atributy instance.
        """
        return {
            "item_order": self.item_order,
            "file_name": self.file_name,
            "primary_key_import": self.primary_key_import,
            "primary_key_table": self.primary_key_table,
            "validation_result": self.validation_result,
        }


class ImportDataError(Exception):
    """
    Základní výjimka pro chyby při importu dat.

    Výjimky se zprávou z ``format_message`` si pamatují překladové ID a parametry (``message_id``,
    ``message_params``), aby se zpráva do Redis ukládala jako ID a přeložila až při zobrazení.
    """

    message_id = None
    message_params: dict = {}

    def _init_message(self, message_id, **params) -> None:
        """
        Uloží překladové ID a parametry zprávy a nastaví přeložený text výjimky.

        :param message_id: Překladové ID zprávy označené ``gettext_noop``.
        :param params: Hodnoty pro zástupné znaky ve zprávě.
        """
        self.message_id = message_id
        self.message_params = params
        super().__init__(format_message(message_id, **params))


class ImportDataMessageError(ImportDataError):
    """Chyba dat řádku bez vlastní třídy, určená překladovým ID a parametry zprávy."""

    def __init__(self, message_id, **params):
        """
        Inicializuje instanci třídy.

        :param message_id: Překladové ID zprávy označené ``gettext_noop``.
        :param params: Hodnoty pro zástupné znaky ve zprávě.
        """
        self._init_message(message_id, **params)


class ImportDataIncorrectStructureError(ImportDataError):
    """
    Výjimka vyvolaná při nesouladu struktury importovaných dat s očekávanou strukturou (chybějící nebo přebývající sloupce).
    """

    def __init__(self, missing_columns, excess_columns):
        """
        Inicializuje instanci třídy.

        :param missing_columns: Parametr ``missing_columns`` se předává do volání ``__init__()``, ``join()``.
        :param excess_columns: Číselná hodnota ``excess_columns`` použitá při výpočtu nebo transformaci.
        """
        parts = [format_message(gettext_noop("core_admin.ImportDataIncorrectStructureError.message"))]
        if missing_columns:
            parts.append(
                format_message(
                    gettext_noop("core_admin.ImportDataIncorrectStructureError.message.missing_columns"),
                    columns=", ".join(missing_columns),
                )
            )
        if excess_columns:
            parts.append(
                format_message(
                    gettext_noop("core_admin.ImportDataIncorrectStructureError.message.excess_columns"),
                    columns=", ".join(excess_columns),
                )
            )
        super().__init__(" ".join(parts))


class ImportDataIncorrectStructureContentObjectError(ImportDataError):
    """
    Výjimka vyvolaná při nesouladu struktury obsahu importovaných dat s očekávanou strukturou (neplatná kombinace sloupců).
    """

    def __init__(self, columns, *expected_colummns_options):
        """
        Inicializuje instanci třídy.

        :param columns: Parametr ``columns`` se předává do volání ``__init__()``, ``join()``.
        :param expected_colummns_options: Parametr ``expected_colummns_options`` se předává do volání ``__init__()``, ``join()``.
        """
        self._init_message(
            gettext_noop("core_admin.ImportDataIncorrectStructureContentObjectError.message"),
            columns=", ".join(columns),
            options="; ".join([str(op) for op in expected_colummns_options]),
        )


class ImportDataMissingReferencedValueError(ImportDataError):
    """
    Výjimka vyvolaná při chybějící hodnotě referencovaného záznamu — buď v databázi, nebo v importovaných datech.
    """

    def __init__(self, missing_value_id, missing_model_name=None, missing_field_name=None):
        """
        Inicializuje instanci třídy.

        :param missing_value_id: Identifikátor objektu ``missing_value``.
        :param missing_model_name: Název modelu, ve kterém lookup selhal.
        :param missing_field_name: Název pole, ve kterém lookup selhal.
        """
        self.missing_value_id = missing_value_id
        self.missing_model_name = missing_model_name
        self.missing_field_name = missing_field_name
        if missing_model_name and missing_field_name:
            message_id = gettext_noop("core_admin.ImportDataMissingReferencedValueError.message.model_field")
        elif missing_model_name:
            message_id = gettext_noop("core_admin.ImportDataMissingReferencedValueError.message.model")
        elif missing_field_name:
            message_id = gettext_noop("core_admin.ImportDataMissingReferencedValueError.message.field")
        else:
            message_id = gettext_noop("core_admin.ImportDataMissingReferencedValueError.message")
        self._init_message(message_id, value=missing_value_id, model=missing_model_name, field=missing_field_name)


class ImportDataIntegrityError(ImportDataError):
    """
    Výjimka vyvolaná ve dvou případech:

    při insertu — pokud záznam se stejným primárním klíčem již v databázi existuje,
    při updatu — pokud záznam se zadaným primárním klíčem v databázi neexistuje.
    """

    message_id = gettext_noop("core_admin.ImportDataIntegrityError.message")

    def __init__(self, record_id, model_name, performed_action):
        """
        Inicializuje instanci třídy.

        :param record_id: Identifikátor objektu ``record``.
        :param model_name: Název modelu používaný pro cílení operace.
        :param performed_action: Parametr ``performed_action`` předává se do volání ``__init__()``, ``format()``.
        """
        self.record_id = record_id
        self.model_name = model_name
        self.performed_action = performed_action
        self._init_message(
            self.message_id,
            record=record_id,
            model=model_name,
            action=performed_action,
        )


class ImportDataDuplicateInBatchError(ImportDataIntegrityError):
    """
    Výjimka vyvolaná, pokud týž záznam vkládá nebo maže už dřívější řádek téže importní dávky.

    Záznamy se porovnávají podle rozparsovaného primárního klíče, takže ``vedo-13253``
    a ``vedo-013253`` jsou tentýž záznam.
    """

    message_id = gettext_noop("core_admin.ImportDataDuplicateInBatchError.message")


class ImportDataCascadeDeletedInBatchError(ImportDataIntegrityError):
    """
    Výjimka vyvolaná, pokud mazaný záznam zmizí už s jiným záznamem, který maže dřívější řádek téže importní dávky.

    Týká se databázové kaskády (předmět smazané komponenty) i mazání v signálech modelů (komponenta smazané
    dokumentační jednotky). Opakovaný DELETE téhož záznamu hlásí ``ImportDataDuplicateInBatchError``.
    """

    message_id = gettext_noop("core_admin.ImportDataCascadeDeletedInBatchError.message")


class SouborImportIntegrityError(ImportDataError):
    """
    Výjimka vyvolaná při importu souboru, pokud porušuje předpoklad o existenci:

    při insertu — soubor se stejným ``nazev`` navázaný na záznam ``vazba`` již existuje,
    při updatu — žádný takový soubor neexistuje.
    """

    def __init__(self, vazba, nazev):
        """
        Inicializuje instanci třídy.

        :param vazba: ``ident_cely`` navázaného záznamu, ke kterému soubor patří.
        :param nazev: Název souboru, kterého se konflikt týká.
        """
        self.vazba = vazba
        self.nazev = nazev
        self._init_message(gettext_noop("core_admin.SouborImportIntegrityError.message"), nazev=nazev, vazba=vazba)


class ImportDataFileExtensionNotAllowedError(ImportDataError):
    """
    Výjimka vyvolaná při importu souboru, jehož přípona neodpovídá žádnému MIME typu
    povolenému pro navázaný záznam.

    Skutečný MIME typ nelze při validaci CSV zjistit (binární obsah není k dispozici);
    kontrola proto vychází pouze z přípony v názvu souboru.
    """

    def __init__(self, nazev, vazba):
        """
        Inicializuje instanci třídy.

        :param nazev: Název souboru s nepovolenou příponou.
        :param vazba: ``ident_cely`` navázaného záznamu, pro který přípona není povolena.
        """
        self.nazev = nazev
        self.vazba = vazba
        self._init_message(
            gettext_noop("core_admin.ImportDataFileExtensionNotAllowedError.message"), nazev=nazev, vazba=vazba
        )


class ImportDataReservedDistributionError(ImportDataError):
    """
    Výjimka vyvolaná při importu alternativní distribuce, jejíž název je vyhrazený.

    Vyhrazené názvy (``orig``, ``paradata``, ``thumb/page`` a vše pod ním) nelze použít jako
    název kontejneru distribuce ve Fedoře.
    """

    def __init__(self, distribution):
        """
        Inicializuje instanci třídy.

        :param distribution: Vyhrazený název distribuce, který nelze použít.
        """
        self.distribution = distribution
        self._init_message(
            gettext_noop("core_admin.ImportDataReservedDistributionError.message"), distribution=distribution
        )


class ImportDataInvalidDistributionError(ImportDataError):
    """
    Výjimka vyvolaná při importu distribuce nebo paradat s neplatným názvem distribuce.

    Neplatný je název s prázdným segmentem (``ocr//alto-xml``) nebo se segmentem umožňujícím
    opustit kontejner souboru (``ocr/../orig``). Kontrola probíhá už při validaci, aby chyba
    nevznikla až při zápisu do Fedory.
    """

    def __init__(self, distribution):
        """
        Inicializuje instanci třídy.

        :param distribution: Neplatný název distribuce, který nelze použít.
        """
        self.distribution = distribution
        self._init_message(
            gettext_noop("core_admin.ImportDataInvalidDistributionError.message"), distribution=distribution
        )


class ImportDataDistributionPrefixCollisionError(ImportDataError):
    """
    Výjimka vyvolaná při importu distribucí (nebo paradat), jejichž názvy se v cestě kříží.

    Název ``ocr`` je předkem ``ocr/alto-xml``: tentýž název nesmí být zároveň binární distribucí
    a nadřazeným kontejnerem jiné distribuce, protože zápis listu by ve Fedoře vytvořil binární
    uzel tam, kde potomek očekává kontejner. Kontrola probíhá už nad celou dávkou, aby chyba
    nevznikla až při zápisu do repozitáře.
    """

    def __init__(self, soubor_ref, ancestor, descendant):
        """
        Inicializuje instanci třídy.

        :param soubor_ref: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).
        :param ancestor: Název distribuce, který je předkem ``descendant`` v cestě.
        :param descendant: Název distribuce, který je potomkem ``ancestor`` v cestě.
        """
        self.soubor_ref = soubor_ref
        self.ancestor = ancestor
        self.descendant = descendant
        super().__init__(
            "{}: {} -> {} ({})".format(
                _("core_admin.ImportDataDistributionPrefixCollisionError.message"),
                ancestor,
                descendant,
                soubor_ref,
            )
        )


class ImportDataDistributionPathConflictError(ImportDataError):
    """
    Výjimka vyvolaná při INSERTu distribuce (nebo paradat), jejíž cesta koliduje se stavem Fedory.

    Doplňuje ``ImportDataDistributionPrefixCollisionError``, která hlídá jen názvy jedné dávky:
    nadřazený segment cesty už ve Fedoře existuje jako binární obsah (``thumb`` pro ``thumb/x``),
    nebo na cestě už je kontejner jiných distribucí (``ocr`` při existujícím ``ocr/alto-xml``).
    Řádek se odmítne už při validaci, aby import neselhal až při zápisu do repozitáře.
    """

    def __init__(self, soubor_ref, distribution, conflicting_path):
        """
        Inicializuje instanci třídy.

        :param soubor_ref: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).
        :param distribution: Název zakládané distribuce.
        :param conflicting_path: Cesta zdroje ve Fedoře (pod souborem), se kterým zápis koliduje.
        """
        self.soubor_ref = soubor_ref
        self.distribution = distribution
        self.conflicting_path = conflicting_path
        super().__init__(
            "{}: {} -> {} ({})".format(
                _("core_admin.ImportDataDistributionPathConflictError.message"),
                distribution,
                conflicting_path,
                soubor_ref,
            )
        )


class DistribuceMissingRepositoryUuidError(ImportDataError):
    """
    Výjimka vyvolaná, pokud dotčený soubor nemá ve ``path`` uloženou cestu do Fedory.

    Bez UUID kontejneru souboru nelze distribuci ani paradata ve Fedoře umístit; kontrola
    probíhá už při validaci, aby import neselhal až v fázi zápisu do repozitáře.
    """

    def __init__(self, soubor_id):
        """
        Inicializuje instanci třídy.

        :param soubor_id: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).
        """
        self.soubor_id = soubor_id
        self._init_message(gettext_noop("core_admin.DistribuceMissingRepositoryUuidError.message"), soubor_id=soubor_id)


class DistribuceMissingVazbaError(ImportDataError):
    """
    Výjimka vyvolaná, pokud dotčený soubor nemá vazbu na nadřazený záznam (``navazany_objekt``).

    Bez navázaného záznamu nelze sestavit kontejner ve Fedoře, protože connector odvozuje cestu
    z ``ident_cely`` nadřazeného záznamu. Kontrola probíhá už při validaci, aby import neselhal
    až v fázi zápisu do repozitáře, a aby byl řádek označen jako neplatný místo pádu celé dávky.
    """

    def __init__(self, soubor_id):
        """
        Inicializuje instanci třídy.

        :param soubor_id: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).
        """
        self.soubor_id = soubor_id
        self._init_message(gettext_noop("core_admin.DistribuceMissingVazbaError.message"), soubor_id=soubor_id)


def is_empty_import_value(value) -> bool:
    """
    Určí, zda hodnota buňky importu znamená prázdnou hodnotu.

    Které texty jsou prázdné, rozhoduje jen admin v poli ``null_values`` formuláře importu: čtení CSV
    (``cron.tasks.run_data_import_validation``) takové buňky, prázdné buňky i buňky jen s mezerami převede
    na ``None``. Mappery proto žádný text nepovažují za prázdný; ``NaN`` se kontroluje jen pro hodnoty,
    které nepřišly z načteného CSV.

    :param value: Hodnota buňky.
    :return: ``True`` pro ``None`` a ``NaN``, jinak ``False``.
    """
    return value is None or (isinstance(value, float) and math.isnan(value))


# Path separators would escape the import directory; quotes and line breaks would break Content-Disposition.
UNSAFE_IMPORT_FILENAME_CHARS = ("/", "\\", '"', "\r", "\n")


def validate_import_filename(value: str | None) -> bool:
    """
    Ověří, že název souboru z importu je prostý a bezpečný název.

    Jediné pravidlo pro všechny importní cesty (``FileNameImportField`` u souborů i
    ``DistributionColumnsMixin`` u distribucí a paradat), aby se kontroly nerozcházely.
    Odmítne prázdný název, název s oddělovačem cesty, uvozovkami nebo koncem řádku
    (``UNSAFE_IMPORT_FILENAME_CHARS``) a název začínající tečkou – tím vyloučí i ``.`` a ``..``.
    Výjimku nevyvolává; volající ji obalí výjimkou odpovídající své fázi importu.

    :param value: Název souboru z importu.
    :return: ``True``, pokud je název bezpečný, jinak ``False``.
    """
    if not value or value.startswith("."):
        return False
    return not any(char in value for char in UNSAFE_IMPORT_FILENAME_CHARS)


class DistribuceUnsafeFilenameError(ImportDataError):
    """
    Výjimka vyvolaná, pokud název souboru z importu (``distribution_nazev`` / ``paradata_nazev``)
    není prostý název – obsahuje oddělovač cesty, ``..``, je absolutní, nebo obsahuje uvozovky
    či konec řádku, které by poškodily hlavičku ``Content-Disposition`` ve Fedoře.

    Takový název by se spojil s importním adresářem a mohl by z něj opustit, proto se kontroluje
    už při validaci, aby byl řádek označen jako neplatný místo pádu celé dávky ve fázi zápisu.
    """

    def __init__(self, nazev):
        """
        Inicializuje instanci třídy.

        :param nazev: Neplatný název souboru z importu.
        """
        self.nazev = nazev
        self._init_message(gettext_noop("core_admin.DistribuceUnsafeFilenameError.message"), nazev=nazev)


class DistribuceImportIntegrityError(ImportDataError):
    """
    Výjimka vyvolaná při importu alternativní distribuce, pokud porušuje předpoklad o existenci:

    při insertu — distribuce daného názvu pro soubor již existuje,
    při updatu/mazání — žádná taková distribuce neexistuje.
    """

    def __init__(self, soubor_id, distribution, performed_action):
        """
        Inicializuje instanci třídy.

        :param soubor_id: Identifikátor dotčeného souboru ve formátu importu (např. ``soub-100008``).
        :param distribution: Název distribuce, které se konflikt týká.
        :param performed_action: Prováděná importní akce.
        """
        self.soubor_id = soubor_id
        self.distribution = distribution
        self.performed_action = performed_action
        self._init_message(
            gettext_noop("core_admin.DistribuceImportIntegrityError.message"),
            distribution=distribution,
            soubor_id=soubor_id,
            performed_action=performed_action,
        )


class ImportDataLimitChoicesError(ImportDataError):
    """Výjimka vyvolaná při hodnotě cizího klíče, která nesplňuje omezení limit_choices_to."""

    def __init__(self, record_id, limit_choices_to: dict, target_field_verbose_name, import_field_verbose_name=None):
        """
        Inicializuje instanci třídy.

        :param record_id: Identifikátor objektu ``record``.
        :param limit_choices_to: Omezení ``limit_choices_to``, které nalezený záznam nesplňuje.
        :param target_field_verbose_name: Čitelný název cílového modelového pole.
        :param import_field_verbose_name: Název importovaného pole, ve kterém lookup selhal.
        """
        self.record_id = record_id
        self.limit_choices_to = limit_choices_to
        self.target_field_verbose_name = target_field_verbose_name
        self.import_field_verbose_name = import_field_verbose_name
        self._init_message(
            gettext_noop("core_admin.ImportDataLimitChoicesError.message"),
            record=record_id,
            import_field=import_field_verbose_name,
            heslar=target_field_verbose_name,
        )


class ImportDataMissingHeslarValueError(ImportDataError):
    """
    Výjimka vyvolaná, pokud hodnota není platnou položkou hesláře určeného omezením ``nazev_heslare``.
    """

    def __init__(self, field_name, heslar_name, value, target_field_verbose_name=None, import_field_verbose_name=None):
        """
        Inicializuje instanci třídy.

        :param field_name: Název pole, ve kterém lookup selhal.
        :param heslar_name: Název hesláře (hodnota ``nazev_heslare``), do kterého hodnota nepatří.
        :param value: Hodnota, která nebyla v hesláři nalezena.
        :param target_field_verbose_name: Čitelný název cílového modelového pole.
        :param import_field_verbose_name: Název importovaného pole, ve kterém lookup selhal.
        """
        self.field_name = field_name
        self.heslar_name = heslar_name
        self.value = value
        self.target_field_verbose_name = target_field_verbose_name
        self.import_field_verbose_name = import_field_verbose_name
        self._init_message(
            gettext_noop("core_admin.ImportDataMissingHeslarValueError.message"),
            value=value,
            import_field=import_field_verbose_name,
            heslar=target_field_verbose_name,
            field_name=field_name,
        )


class ImportDataUnsupportedFileError(ImportDataError):
    """Výjimka vyvolaná při výskytu nepodporovaného názvu souboru v importovaném archivu."""

    def __init__(self, file_name):
        """
        Inicializuje instanci třídy.

        :param file_name: Parametr ``file_name`` se předává do volání ``__init__()``, ``format()``.
        """
        self.file_name = file_name
        self._init_message(
            gettext_noop("core_admin.ImportDataUnsupportedFileError.message"),
            file=file_name,
        )


class ImportDataUnsupportedFilesError(ImportDataError):
    """
    Výjimka vyvolaná při výskytu jednoho nebo více nepodporovaných názvů souborů v importovaném archivu.
    """

    def __init__(self, file_names):
        """
        Inicializuje instanci třídy.

        :param file_names: Parametr ``file_names`` se předává do volání ``__init__()``, ``format()``.
        """
        self.file_names = file_names
        self._init_message(
            gettext_noop("core_admin.ImportDataUnsupportedFilesError.message"),
            files=", ".join(file_names),
        )


class ImportDataInvalidCsvError(ImportDataError):
    """Výjimka vyvolaná, pokud soubor z importního archivu nejde načíst jako CSV (kódování nebo formát)."""

    def __init__(self, message_id, file_name, **params):
        """
        Inicializuje instanci třídy; volající používají ``encoding`` nebo ``parse``.

        :param message_id: Překladové ID zprávy.
        :param file_name: Název souboru v archivu.
        :param params: Další parametry zprávy.
        """
        self.file_name = file_name
        self._init_message(message_id, file=file_name, **params)

    @classmethod
    def encoding(cls, file_name):
        """
        Vytvoří chybu pro soubor, který není v kódování UTF-8.

        :param file_name: Název souboru v archivu.
        :return: Instance výjimky.
        """
        return cls(gettext_noop("core_admin.ImportDataInvalidCsvError.message.encoding"), file_name)

    @classmethod
    def parse(cls, file_name, reason):
        """
        Vytvoří chybu pro soubor, který není platný CSV (prázdný nebo poškozený).

        :param file_name: Název souboru v archivu.
        :param reason: Popis chyby z knihovny pandas (např. řádek a počet polí).
        :return: Instance výjimky.
        """
        return cls(gettext_noop("core_admin.ImportDataInvalidCsvError.message.parse"), file_name, reason=reason)


class ImportDataIncorrectPrimaryKeyFormatError(ImportDataError):
    """Výjimka vyvolaná při nesouladu hodnoty primárního klíče s očekávaným formátem."""

    def __init__(self, primary_key_value):
        """
        Inicializuje instanci třídy.

        :param primary_key_value: Textový název nebo klíč ``primary_key_value`` používaný v rámci operace.
        """
        self.primary_key_value = primary_key_value
        super().__init__(
            "{} {}".format(
                _("core_admin.ImportDataIncorrectPrimaryKeyFormatError.message"),
                primary_key_value,
            )
        )


class ImportDataActiveUserCannotBeDeleted(ImportDataError):
    """
    Výjimka vyvolaná při snaze o smazání aktivního uživatele
    """

    def __init__(self, primary_key_value):
        """
        Inicializuje výjimku pro pokus o smazání právě aktivního uživatele.

        :param primary_key_value: Hodnota ``ident_cely`` uživatele, který nesmí být smazán.
        """
        self.primary_key_value = primary_key_value
        super().__init__(
            "{} {}".format(
                _("core_admin.ImportDataActiveUserCannotBeDeleted.message"),
                primary_key_value,
            )
        )


class ImportDataEmptyError(ImportDataError):
    """
    Výjimka vyvolaná při pokusu o import ZIP archivu bez platných záznamů.

    Vyvolá se po dokončení validační smyčky, pokud žádný CSV soubor neobsahuje žádný
    záznam k importu.
    """

    def __init__(self):
        """Inicializuje výjimku pro prázdný import."""
        super().__init__(_("core.admin.import_data.error.empty_import"))


class ImportDataMissingFileError(ImportDataError):
    """
    Výjimka vyvolaná při pokusu o import bez přiloženého souboru.

    Vyvolá se v případě, kdy formulář neobsahuje žádný nahraný soubor.
    """

    def __init__(self):
        """Inicializuje výjimku pro chybějící soubor."""
        super().__init__(_("core.admin.import_data.error.missing_file"))


class ImportDataBatchOrderingError(ImportDataError):
    """
    Výjimka vyvolaná při detekci dopředné reference v self-join poli v rámci jednoho importního souboru.

    Nastane, pokud záznam odkazuje přes pole na jiný záznam ze stejného souboru,
    který je definován až na pozdějším řádku a zároveň v databázi dosud neexistuje.
    Řešením je přesunout nadřazený záznam před podřízený.
    """

    def __init__(self, child_ident_cely, parent_ident_cely, field_name):
        """
        Inicializuje výjimku pro dopřednou referenci v rámci dávky.

        :param child_ident_cely: Identifikátor záznamu, který odkazuje na dosud neuvedený nadřazený záznam.
        :param parent_ident_cely: Identifikátor nadřazeného záznamu, který musí v CSV předcházet potomka.
        :param field_name: Název pole, přes které je reference definována.
        """
        self.child_ident_cely = child_ident_cely
        self.parent_ident_cely = parent_ident_cely
        self.field_name = field_name
        self._init_message(
            gettext_noop("core_admin.ImportDataBatchOrderingError.message"),
            child=child_ident_cely,
            field=field_name,
            parent=parent_ident_cely,
        )


class ImportDataOrganizationCycleError(ImportDataError):
    """Výjimka vyvolaná při vytvoření cyklu v hierarchii organizací."""

    def __init__(self, cycle):
        """
        Inicializuje výjimku s identifikátory organizací tvořících cyklus.

        :param cycle: Identifikátory organizací v pořadí průchodu po vazbě
            ``soucast``; první uzel je zopakován na konci.
        """
        self.cycle = cycle
        self._init_message(
            gettext_noop("core_admin.ImportDataOrganizationCycleError.message"),
            organizations=" -> ".join(cycle),
        )


class BaseImportField:
    """
    Základní třída pro importní pole. Neprovádí žádnou validaci ani zpracování hodnoty.

    Používá se především pro textová pole.
    """

    def __init__(self):
        """Inicializuje instanci třídy."""
        self._value = None
        self.model_field_verbose_name = None
        self.import_field_verbose_name = None

    def set_import_context(self, model_class, field_name, import_field_verbose_name=None):
        """
        Nastaví kontext cílového modelového pole pro chybové zprávy importu.

        :param model_class: Modelová třída, do které se importuje.
        :param field_name: Název cílového pole modelu.
        :param import_field_verbose_name: Název importovaného pole.
        """
        self.model_field_verbose_name = None
        self.import_field_verbose_name = import_field_verbose_name or field_name
        try:
            self.model_field_verbose_name = str(model_class._meta.get_field(field_name).verbose_name)
        except FieldDoesNotExist:
            self.model_field_verbose_name = field_name

    @property
    def value(self):
        """
        Provádí operaci value.

        :return: Vrací atribut objektu.
        """
        return self._value

    @value.setter
    def value(self, value):
        """
        Uloží hodnotu převedenou přes ``_process_value``.

        Žádný text (ani ``nan``) se tu nepřevádí na prázdnou hodnotu; prázdné hodnoty určuje načtení CSV
        (prázdná buňka a hodnota zvolená ve formuláři importu se načtou jako ``None``).

        :param value: Hodnota z CSV, případně ``None`` pro prázdnou buňku.
        """
        self._value = self._process_value(value)

    @property
    def instance_value(self):
        """
        Provádí operaci instance value.

        :return: Vrací atribut objektu.
        """
        return self._value

    @property
    def serialized_value(self):
        """
        Provádí operaci serialized value.

        :return: Vrací atribut objektu.
        """
        return self._value

    def _process_value(self, value):
        """
               Provádí operaci process value.

               :param value: Parametr ``value`` vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.
        """
        return value


class FileNameImportField(BaseImportField):
    """Importní pole pro název souboru bez cesty, skrytého prefixu a znaků poškozujících hlavičky."""

    def _process_value(self, value) -> str | None:
        """
        Ověří a normalizuje název souboru pro import.

        Hodnotu typu ``bytes`` dekóduje jako UTF-8, ostatní ne-řetězcové typy převede na ``str``.
        Název ověří funkcí ``validate_import_filename``: odmítne prázdný název, adresářové oddělovače
        (``/``, ``\\``), uvozovky, konce řádků a úvodní tečku, protože by vedly k průchodu adresáři,
        skrytým souborům nebo poškozené hlavičce ``Content-Disposition`` ve Fedoře.

        :param value: Název souboru k ověření; může být ``str``, ``bytes`` nebo jiný typ.
        :return: Ověřený název souboru jako řetězec, nebo ``None`` pokud je vstup ``None``.
        :raises ImportDataError: Vyvolá se, pokud název nevyhoví ``validate_import_filename``.
        """
        if value is None:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        elif not isinstance(value, str):
            value = str(value)
        if not validate_import_filename(value):
            raise ImportDataError(f"Invalid file name value: {value}")
        return value


class IntegerImportField(BaseImportField):
    """Importní pole pro hodnoty datového typu integer."""

    def _process_value(self, value) -> int | None:
        """
        Převede hodnotu na celé číslo; celá hodnota musí být číslo, číslice se z textu nevybírají.

        Přijme i zápis s nulovou desetinnou částí (``2010.0``), který vzniká exportem z tabulkových programů.

        :param value: Hodnota buňky nebo už převedené číslo.
        :return: Celé číslo, nebo ``None`` pro prázdnou hodnotu.
        :raises ImportDataError: Pokud hodnota není celé číslo (např. ``12.7``, ``1e2``, ``1,923`` nebo ``19x23``).
        """

        if is_empty_import_value(value):
            return None
        if isinstance(value, float):
            if not value.is_integer():
                raise ImportDataError(_("core_admin.ImportDataError.message.invalid_integer_value") + ": " + str(value))
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        stripped = str(value).strip()
        if re.fullmatch(r"-?\d+(?:\.0+)?", stripped):
            return int(stripped.split(".")[0])
        raise ImportDataError(_("core_admin.ImportDataError.message.invalid_integer_value") + ": " + str(value))


class PositiveIntegerImportField(IntegerImportField):
    """
    Importní pole pro kladné celočíselné hodnoty. Záporná čísla způsobí vyvolání ImportDataError.
    """

    def _process_value(self, value) -> int | None:
        """
               Provádí operaci process value.

               :param value: Parametr ``value`` předává se do volání ``_process_value()``, ``ImportDataError()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.

            :raises ImportDataError: Vyvolá se při splnění podmínky ``value is not None and value < 0``.
        """
        if value is not None and str(value).strip().startswith("-"):
            raise ImportDataError(
                _("core_admin.ImportDataError.message.invalid_positive_integer_value") + ": " + str(value)
            )
        value = super()._process_value(value)
        if value is not None and value < 0:
            raise ImportDataError(
                _("core_admin.ImportDataError.message.invalid_positive_integer_value") + ": " + str(value)
            )
        return value


def parse_prefixed_primary_key(value: str, prefix: str) -> int:
    """
    Převede text ``<prefix>-<číslo>`` (např. ``hdtm-769``) na číslo klíče; mezery kolem textu se ignorují.

    Jediné místo, kde se čte tvar prefixovaného primárního klíče: používá ho importní pole
    ``PrefixedPrimaryKeyImportField`` i validační parsery ``ImportModelMapper``, takže stejná buňka dopadne
    ve všech stejně.

    :param value: Text primárního klíče z importního souboru.
    :param prefix: Prefix klíče mapperu, např. ``hdtm``.
    :return: Číselná část klíče.
    :raises ImportDataIncorrectPrimaryKeyFormatError: Pokud text neodpovídá tvaru ``<prefix>-<číslo>``.
    """
    match = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", value.strip())
    if not match:
        raise ImportDataIncorrectPrimaryKeyFormatError(value)
    return int(match.group(1))


class PrefixedPrimaryKeyImportField(IntegerImportField):
    """
    Importní pole pro číselný primární klíč ve tvaru ``<prefix>-<číslo>`` (např. ``hdtm-769``).

    Text parsuje stejně jako ``ImportModelMapper._parse_primary_key`` při validaci, takže řádek uložený pro datovou
    fázi nese tentýž klíč. Obecný ``IntegerImportField`` by ``hdtm-769`` odmítl.
    """

    def __init__(self, prefix):
        """
        Inicializuje pole pro daný prefix klíče.

        :param prefix: Prefix primárního klíče mapperu, např. ``hdtm``.
        """
        super().__init__()
        self.prefix = prefix

    def _process_value(self, value) -> int | None:
        """
        Převede klíč ``<prefix>-<číslo>`` na číslo; číselnou hodnotu (už převedený klíč) zpracuje jako celé číslo.

        :param value: Hodnota primárního klíče z importního souboru nebo z uloženého řádku.
        :return: Číselná hodnota primárního klíče, nebo ``None`` pro prázdnou hodnotu.
        :raises ImportDataIncorrectPrimaryKeyFormatError: Pokud text neodpovídá tvaru ``<prefix>-<číslo>``.
        """
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        if isinstance(value, str):
            return parse_prefixed_primary_key(value, self.prefix)
        return super()._process_value(value)


class DecimalImportField(BaseImportField):
    """Importní pole pro desetinná čísla (float)."""

    pattern = re.compile(r"^-?\d+\.?\d*$")

    def _process_value(self, value) -> float | None:
        """
               Provádí operaci process value.

               :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``str()``, pracuje se s atributy ``decode``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.

            :raises ImportDataError: Vyvolá se při splnění podmínky ``value``.
        """
        if not value:
            return None
        if isinstance(value, Decimal) or isinstance(value, float):
            value = str(value)
        elif isinstance(value, bytes):
            value = value.decode("utf-8")
        match = self.pattern.fullmatch(value)
        if match:
            return float(match.group())
        raise ImportDataError(_("core_admin.DecimalImportField.message.invalid_decimal_value") + ": " + str(value))


class BooleanImportField(BaseImportField):
    """Importní pole pro hodnoty datového typu boolean."""

    def _process_value(self, value) -> bool | None:
        """
        Převede hodnotu na bool; prázdnou hodnotu vrátí jako ``None``.

        Zda pole prázdnou hodnotu dovoluje, tady není známo: u polí bez ``null`` ji odmítne
        ``check_required_fields`` nebo ``validate_model_records`` mapperu.

        :param value: Hodnota buňky nebo už převedená hodnota.
        :return: ``True``, ``False``, nebo ``None`` pro prázdnou hodnotu.
        :raises ImportDataError: Pokud hodnota není ``true``/``1``/``-1``/``1.0`` ani ``false``/``0``/``0.0``.
        """

        if is_empty_import_value(value):
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        normalized_value = str(value).strip().lower()
        if normalized_value in ("true", "1", "-1", "1.0"):
            return True
        if normalized_value in ("false", "0", "0.0"):
            return False
        raise ImportDataError(_("core_admin.BooleanImportField.message.invalid_boolean_value") + ": " + str(value))


class DateImportField(BaseImportField):
    """Importní pole pro hodnoty datového typu date."""

    pattern_iso = re.compile(
        r"(?P<date>\d{4}-\d{1,2}-\d{1,2})"
        r"(?:[ T](?P<hour>\d{1,2}):(?P<minute>\d{1,2})(?::\d{1,2})?(?:\.\d+)?"
        r"(?P<tz>Z|[+-]\d{2}:?\d{2})?)?"
    )
    pattern_dotted_year_first = re.compile(r"(\d{4}\.\d{1,2}\.\d{1,2})(?: \d{1,2}:\d{1,2}(?::\d{1,2})?)?")
    pattern_localized = re.compile(r"(\d{1,2}\. ?\d{1,2}\. ?\d{4})(?: \d{1,2}:\d{1,2}(?::\d{1,2})?)?")

    @property
    def value(self):
        """
        Provádí operaci value.

        :return: Vrací hodnotu podle větve zpracování.
        """
        return self._value.isoformat() if self._value else None

    @value.setter
    def value(self, value):
        """
        Provádí operaci value.

        :param value: Parametr ``value`` předává se do volání ``_process_value()``, pracuje se s atributy ``setter``.
        """
        self._value = self._process_value(value)

    @property
    def serialized_value(self):
        """
        Provádí operaci serialized value.

        :return: Vrací hodnotu podle větve zpracování.
        """
        return self._value.strftime("%Y-%m-%d") if self._value else None

    def _process_value(self, value) -> datetime.date | None:
        """
        Převede vstupní hodnotu na ``date``.

        Podporované formáty jsou ``YYYY-MM-DD``, ``YYYY.MM.DD`` a ``DD.MM.YYYY``.
        Případná časová složka vstupu (např. ``"2026-05-31 13:45:59"``) se ignoruje
        a zpracuje se pouze část s datem. Je-li u formátu ISO uveden posun časového
        pásma (``Z`` nebo ``+HH:MM``), čas se před určením data převede do časové zóny
        aplikace (``TIME_ZONE``), protože posun může datum posunout přes půlnoc.

        :param value: Vstupní hodnota.
        :return: Hodnota ``date`` nebo ``None`` pro prázdnou hodnotu.
        :raises ImportDataError: Vyvolá se, pokud hodnota neodpovídá podporovanému formátu nebo převod
            do časové zóny aplikace přesáhne rozsah ``datetime`` (např. ``9999-12-31T23:30Z``).
        """
        if is_empty_import_value(value):
            return None
        if isinstance(value, str):
            # fullmatch (not match): the optional time suffix must consume the rest of the string,
            # otherwise trailing junk (e.g. "2026.05.31junk") would be silently accepted.
            try:
                if match := self.pattern_iso.fullmatch(value):
                    date_obj = datetime.datetime.strptime(match.group("date"), "%Y-%m-%d").date()
                    tz = match.group("tz")
                    if tz:
                        # an offset can push the wall-clock date across midnight once
                        # projected onto the app's TIME_ZONE (Europe/Prague).
                        naive_dt = datetime.datetime.combine(
                            date_obj,
                            datetime.time(int(match.group("hour")), int(match.group("minute"))),
                        )
                        if tz == "Z":
                            offset = datetime.timedelta()
                        else:
                            sign = 1 if tz[0] == "+" else -1
                            digits = tz[1:].replace(":", "")
                            offset = sign * datetime.timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
                        aware_dt = naive_dt.replace(tzinfo=datetime.timezone(offset))
                        date_obj = aware_dt.astimezone(timezone.get_current_timezone()).date()
                    return date_obj
                if match := self.pattern_dotted_year_first.fullmatch(value):
                    return datetime.datetime.strptime(match.group(1), "%Y.%m.%d").date()
                if match := self.pattern_localized.fullmatch(value):
                    return datetime.datetime.strptime(match.group(1).replace(" ", ""), "%d.%m.%Y").date()
            except (ValueError, OverflowError):
                raise ImportDataError(_("core_admin.ImportDataError.message.invalid_date_value") + ": " + str(value))
        if isinstance(value, datetime.date):
            return value
        raise ImportDataError(_("core_admin.ImportDataError.message.invalid_date_value") + ": " + str(value))


class DateTimeImportField(BaseImportField):
    """
    Importní pole pro hodnoty datového typu datetime.

    Podporované formáty vstupu:

    .. list-table::
       :header-rows: 1
       :widths: 30 35 35

       * - Formát
         - Příklad
         - Výstup
       * - ``YYYY-MM-DD HH:MM:SS``
         - ``2026-05-31 13:45:59``
         - ``2026-05-31 13:45:59``
       * - ``YYYY.MM.DD HH:MM:SS``
         - ``2026.05.31 13:45:59``
         - ``2026-05-31 13:45:59``
       * - ``DD.MM.YYYY HH:MM:SS``
         - ``31.05.2026 13:45:59``
         - ``2026-05-31 13:45:59``
    """

    patterns = (
        (re.compile(r"(\d{4}-\d{1,2}-\d{1,2} \d{1,2}:\d{1,2}:\d{1,2})"), "%Y-%m-%d %H:%M:%S"),
        (re.compile(r"(\d{4}\.\d{1,2}\.\d{1,2} \d{1,2}:\d{1,2}:\d{1,2})"), "%Y.%m.%d %H:%M:%S"),
        (re.compile(r"(\d{1,2}\.\d{1,2}\.\d{4} \d{1,2}:\d{1,2}:\d{1,2})"), "%d.%m.%Y %H:%M:%S"),
    )

    @property
    def value(self):
        """
        Provádí operaci value.

        :return: Vrací hodnotu podle větve zpracování.
        """
        return self._value.strftime("%Y-%m-%d %H:%M:%S") if self._value else None

    @value.setter
    def value(self, value):
        """
        Provádí operaci value.

        :param value: Parametr ``value`` předává se do volání ``_process_value()``, pracuje se s atributy ``setter``.
        """
        self._value = self._process_value(value)

    @property
    def serialized_value(self):
        """
        Provádí operaci serialized value.

        :return: Vrací hodnotu podle větve zpracování.
        """
        return self._value.strftime("%Y-%m-%d %H:%M:%S") if self._value else None

    def _process_value(self, value) -> datetime.datetime | None:
        """
        Převede vstupní hodnotu na ``datetime`` v lokální časové zóně.

        :param value: Vstupní hodnota.
        :return: Hodnota ``datetime`` s časovou zónou, nebo ``None`` pro prázdnou hodnotu.
        :raises ImportDataError: Vyvolá se, pokud hodnota neodpovídá žádnému podporovanému formátu.
        """
        if is_empty_import_value(value):
            return None
        if isinstance(value, str):
            try:
                for pattern, datetime_format in self.patterns:
                    if match := pattern.fullmatch(value):
                        parsed_value = datetime.datetime.strptime(match.group(1), datetime_format)
                        return timezone.make_aware(parsed_value)
            except ValueError:
                raise ImportDataError(
                    _("core_admin.ImportDataError.message.invalid_date_time_value") + ": " + str(value)
                )
        if isinstance(value, datetime.datetime):
            return value
        raise ImportDataError(_("core_admin.ImportDataError.message.invalid_date_time_value") + ": " + str(value))


class DateRangeImportField(BaseImportField):
    """Importní pole pro hodnoty datového typu date range."""

    pattern = re.compile(r"\[\d{4}-\d{1,2}-\d{1,2}, ?\d{4}-\d{1,2}-\d{1,2}\)")

    @property
    def serialized_value(self):
        """
        Provádí operaci serialized value.

        :return: Vrací hodnotu podle větve zpracování.
        """
        if self.value is None:
            return None
        return f"[{self.value.lower.strftime('%Y-%m-%d')},{self.value.upper.strftime('%Y-%m-%d')})"

    def _process_value(self, value) -> DateRange | None:
        """
        Převede řetězec ve formátu ``[YYYY-MM-DD, YYYY-MM-DD)`` na ``DateRange``.

        Obě meze musí být existující data a dolní mez musí být menší než horní mez.
        Shodné meze jsou odmítnuty, protože rozsah ``[d, d)`` uloží Postgres jako prázdný
        rozsah a formulář projektu takovou hodnotu nedokáže reprezentovat.

        :param value: Buňka importu ve tvaru ``[YYYY-MM-DD, YYYY-MM-DD)`` nebo ``None``/``nan``
            pro prázdnou hodnotu.
        :return: Hodnota ``DateRange`` nebo ``None`` pro prázdnou hodnotu.
        :raises ImportDataError: Vyvolá se, pokud hodnota neodpovídá formátu, některá z mezí
            není platné datum nebo dolní mez není menší než horní mez.
        """

        if is_empty_import_value(value):
            return None
        if isinstance(value, str) and self.pattern.fullmatch(value):
            start, end = value.strip("[)").split(",")
            try:
                start = datetime.datetime.strptime(start.strip(), "%Y-%m-%d").date()
                end = datetime.datetime.strptime(end.strip(), "%Y-%m-%d").date()
            except ValueError:
                start = end = None
            if start is not None and end is not None and start < end:
                return DateRange(start, end)
        raise ImportDataError(_("core_admin.DateRangeImportField.message.invalid_date_range_value") + ": " + str(value))


class LookupImportField(BaseImportField):
    """Importní pole pro hodnoty odkazující na instanci jiného modelu (cizí klíč)."""

    _records_context = ContextVar("lookup_import_field_records", default=None)
    _lookup_cache_context = ContextVar("lookup_import_field_cache", default=None)

    def __init__(
        self,
        lookup_model_classes=None,
        lookup_field_name: str = "ident_cely",
        limit_choices_to: dict | None = None,
        verbose_limit_choices_to=None,
    ):
        """
        Inicializuje instanci třídy.

        :param lookup_model_classes: Parametr ``lookup_model_classes`` předává se do volání ``isinstance()``, ovlivňuje větvení podmínek.
        :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.
        :param limit_choices_to: Parametr ``limit_choices_to`` ovlivňuje větvení podmínek.
        :param verbose_limit_choices_to: Čitelný název pole pro chyby ``limit_choices_to``.

            :raises ValueError: Vyvolá se s textem ``core_admin.LookupImportField.message.limit_choices_to_unsupported_model``.
        """
        super().__init__()
        if not isinstance(lookup_model_classes, Iterable):
            self.lookup_model_class_list = [
                lookup_model_classes,
            ]
        elif lookup_model_classes is None:
            self.lookup_model_class_list = []
        else:
            self.lookup_model_class_list = lookup_model_classes
        self.lookup_field_name = lookup_field_name
        self._instance_value = None
        if limit_choices_to and lookup_model_classes != Heslar:
            raise ValueError(_("core_admin.LookupImportField.message.limit_choices_to_unsupported_model"))
        self.limit_choices_to = limit_choices_to
        self.verbose_limit_choices_to = verbose_limit_choices_to

    @classmethod
    def clear_cache(cls):
        """
        Vyčistí cache vyhledaných FK záznamů v aktuálním kontextu.

        :return: Funkce nevrací žádnou hodnotu.
        """
        cls._lookup_cache_context.set({})

    @classmethod
    def clear_records(cls):
        """
        Vyčistí seznam importovaných záznamů v aktuálním kontextu.

        :return: Funkce nevrací žádnou hodnotu.
        """
        cls._records_context.set([])

    @classmethod
    def set_records(cls, records):
        """
        Nastaví seznam dosud připravených importovaných záznamů pro aktuální kontext.

        :param records: Seznam záznamů dostupný pro FK lookup při validaci importu.
        :return: Funkce nevrací žádnou hodnotu.
        """
        cls._records_context.set(records)

    @classmethod
    def get_records(cls):
        """
        Vrátí seznam importovaných záznamů dostupný v aktuálním kontextu.

        :return: Seznam záznamů nebo prázdný seznam, pokud ještě nebyl nastaven.
        """
        records = cls._records_context.get()
        if records is None:
            records = []
            cls._records_context.set(records)
        return records

    @classmethod
    def get_lookup_cache(cls):
        """
        Vrátí cache vyhledaných FK záznamů pro aktuální kontext.

        :return: Slovník s cache lookup výsledků.
        """
        lookup_cache = cls._lookup_cache_context.get()
        if lookup_cache is None:
            lookup_cache = {}
            cls._lookup_cache_context.set(lookup_cache)
        return lookup_cache

    @property
    def instance_value(self):
        """
        Provádí operaci instance value.

        :return: Vrací atribut objektu.
        """
        return self._instance_value

    @staticmethod
    def _get_record_lookup_value(record, lookup_field_name):
        """
        Vrátí hodnotu atributu z importovaného záznamu i pro lookup cesty s oddělovačem ``__``.

        :param record: Parametr ``record`` předává se do volání ``getattr()``.
        :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.

        :return: Vrací hodnotu atributu nebo ``None``, pokud cestu nelze vyhodnotit.
        """
        value = record
        for attribute in lookup_field_name.split("__"):
            if value is None:
                return None
            value = getattr(value, attribute, None)
        return value

    @staticmethod
    def _get_cache_key(model_class, lookup_field_name, value):
        """
        Sestaví klíč pro sdílenou cache vyhledaných instancí.

        :param model_class: Třída modelu použitá pro lookup.
        :param lookup_field_name: Název lookup pole.
        :param value: Vyhledávaná hodnota.
        :return: N-tice použitelná jako klíč cache.
        """
        return model_class, lookup_field_name, value

    def _check_limit_choices_to(self, record):
        """
        Ověří limit choices to.

        :param record: Parametr ``record`` předává se do volání ``all()``, ``getattr()``, ovlivňuje větvení podmínek.
        :return: Vrací výsledek ověření nebo validačního pravidla.

            :raises ImportDataLimitChoicesError: Vyvolá se při splnění podmínky ``not all((getattr(record, k).pk == v for k, v in self.limit_choices_to.items()))``.
        """
        if self.limit_choices_to:
            if not all(getattr(record, k).pk == v for k, v in self.limit_choices_to.items()):
                target_field_verbose_name = self.verbose_limit_choices_to or self.model_field_verbose_name
                raise ImportDataLimitChoicesError(
                    record,
                    self.limit_choices_to,
                    target_field_verbose_name,
                    self.import_field_verbose_name,
                )

    def _process_value(self, value):
        """
               Provádí operaci process value.

               Ověří existenci hodnoty v databázi nebo v importovaných záznamech a vrátí odpovídající záznam.
               Pokud referencovaný záznam neexistuje a lookup je omezen přes ``nazev_heslare``,
               vyvolá ImportDataMissingHeslarValueError; jinak ImportDataMissingReferencedValueError.

               :param value: Parametr ``value`` předává se do volání ``str()``, ``len()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.

            :raises ImportDataMissingHeslarValueError: Vyvolá se, pokud hodnota neodpovídá hesláři určenému omezením ``nazev_heslare``.
            :raises ImportDataMissingReferencedValueError: Vyvolá se v ostatních případech, kdy referencovaný záznam nebyl nalezen.
        """

        self._instance_value = None
        if is_empty_import_value(value):
            return None
        lookup_cache = self.get_lookup_cache()
        records = self.get_records()
        for current_class in self.lookup_model_class_list:
            cache_key = self._get_cache_key(current_class, self.lookup_field_name, value)
            record = lookup_cache.get(cache_key)
            if record:
                self._check_limit_choices_to(record)
                self._instance_value = record
                return value
            record = current_class.objects.filter(**{self.lookup_field_name: value}).first()
            if record:
                lookup_cache[cache_key] = record
                self._check_limit_choices_to(record)
                self._instance_value = record
                return value
            filtered_records = [
                record
                for record in records
                if isinstance(record, current_class)
                and self._get_record_lookup_value(record, self.lookup_field_name) == value
            ]
            if len(filtered_records) == 1:
                lookup_cache[cache_key] = filtered_records[0]
                self._check_limit_choices_to(filtered_records[0])
                self._instance_value = filtered_records[0]
                return value
        if self.limit_choices_to and "nazev_heslare" in self.limit_choices_to:
            target_field_verbose_name = self.verbose_limit_choices_to or self.model_field_verbose_name
            raise ImportDataMissingHeslarValueError(
                self.lookup_field_name,
                self.limit_choices_to["nazev_heslare"],
                value,
                target_field_verbose_name,
                self.import_field_verbose_name,
            )
        raise ImportDataMissingReferencedValueError(
            value,
            ", ".join([current_class.__name__ for current_class in self.lookup_model_class_list]),
            self.lookup_field_name,
        )


class RuianLookupImportField(LookupImportField):
    """
    Rozšíření LookupImportField pro import dat z RUIAN. Odstraní prefix "ruian-" a převede hodnotu na integer.
    """

    @LookupImportField.value.setter
    def value(self, value):
        """
        Převede textovou hodnotu ve tvaru ``ruian-<kód>`` na číselný kód RÚIAN.

        :param value: Kód RÚIAN; textová hodnota musí mít přesně tvar ``ruian-<číslice>``.
        :raises ImportDataError: Vyvolá se, pokud textová hodnota nemá tvar ``ruian-<číslice>``.
        """
        if isinstance(value, str):
            match = re.fullmatch(r"ruian-(\d+)", value.strip())
            if match is None:
                raise ImportDataError(_("core_admin.RuianLookupImportField.message.invalid_ruian_value") + ": " + value)
            value = int(match.group(1))
        LookupImportField.value.fset(self, value)


class VazbaLookupImportField(LookupImportField):
    """Importní pole pro referencované modely přes vazbu (relaci). Relace je 1:1 místo 1:N."""

    def __init__(self, lookup_model_classes=None, lookup_field_name: str = "ident_cely", read_field_name: str = None):
        """
        Inicializuje instanci třídy.

        :param lookup_model_classes: Parametr ``lookup_model_classes`` předává se do volání ``__init__()``.
        :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.
        :param read_field_name: Textový název nebo klíč ``read_field_name`` používaný v rámci operace.
        """
        super().__init__(lookup_model_classes, lookup_field_name)
        self.read_field_name = read_field_name

    def _process_value(self, value):
        """
        Dohledá odkazovaný záznam podle identifikátoru a připraví jeho vazbu (``read_field_name``).

        Identifikátor části dokumentu i komponenty dokumentu vrátí ``get_record_from_ident`` jako dokument,
        proto se část dokumentu dohledává zvlášť. Záznam, který v databázi není, se hledá mezi dřívějšími
        řádky téže dávky (``_get_relation_from_batch``).

        :param value: Identifikátor odkazovaného záznamu, nebo ``None`` pro prázdnou buňku.
        :return: Původní identifikátor, nebo ``None`` pro prázdnou buňku.
        :raises ImportDataMissingReferencedValueError: Pokud odkazovaný záznam neexistuje nebo identifikátor
            patří záznamu jiného typu (např. komponentě místo části dokumentu).
        """
        if value is None:
            return None
        try:
            record = get_record_from_ident(value)
        except Exception:
            record = None
        if record and self.lookup_model_class_list:
            if isinstance(record, Dokument):
                if Dokument in self.lookup_model_class_list:
                    self._instance_value = record
                    return value
                elif DokumentCast in self.lookup_model_class_list:
                    dokument_cast = DokumentCast.objects.filter(ident_cely=value).first()
                    if dokument_cast is None:
                        self._instance_value = self._get_relation_from_batch(value)
                        return value
                    self._instance_value = (
                        getattr(dokument_cast, self.read_field_name)
                        if self.read_field_name and hasattr(dokument_cast, self.read_field_name)
                        else dokument_cast
                    )
                    return value
                elif DokumentacniJednotka in self.lookup_model_class_list:
                    dokumentacni_jednotka = DokumentacniJednotka.objects.filter(ident_cely=value).first()
                    self._instance_value = dokumentacni_jednotka or self._get_relation_from_batch(value)
                    return value
        if record and hasattr(record, self.read_field_name):
            self._instance_value = getattr(record, self.read_field_name)
            return value
        self._instance_value = self._get_relation_from_batch(value)
        return value

    def _get_relation_from_batch(self, value):
        """
        Vrátí vazbu záznamu, který v databázi není, ale vkládá ho dřívější řádek téže importní dávky.

        Vazba takového záznamu vznikne až při jeho uložení v datové fázi. U pole s určenými modely
        (``lookup_model_class_list``) ji proto zastoupí neuložená instance, jejíž chybějící primární klíč
        validace modelu přeskočí; nikdy se neukládá, datová fáze řádek mapuje znovu podle identifikátoru.

        :param value: Identifikátor odkazovaného záznamu.
        :return: Vazba nalezeného záznamu, nebo její neuložený zástupce.
        :raises ImportDataMissingReferencedValueError: Pokud záznam povoleného typu v dávce není nebo jeho vazba
            ještě neexistuje a pole nemá určené modely.
        """
        allowed_models = tuple(model for model in self.lookup_model_class_list if model is not None)
        lookup_cache = self.get_lookup_cache()
        cache_key = self._get_cache_key(type(self), self.read_field_name, value)
        record = lookup_cache.get(cache_key)
        if record is None:
            matching_records = [
                record
                for record in self.get_records()
                if getattr(record, self.lookup_field_name, None) == value
                and hasattr(record, self.read_field_name)
                and (not allowed_models or isinstance(record, allowed_models))
            ]
            if len(matching_records) == 1:
                record = lookup_cache[cache_key] = matching_records[0]
        relation = getattr(record, self.read_field_name) if record is not None else None
        if relation is None and record is not None and allowed_models:
            relation = record._meta.get_field(self.read_field_name).related_model()
        if relation is None:
            raise ImportDataMissingReferencedValueError(
                value, ", ".join(model.__name__ for model in allowed_models) or None, self.lookup_field_name
            )
        return relation


class GeomImportField(BaseImportField):
    """Importní pole pro geometrické hodnoty."""

    def __init__(self, srid, dim=2):
        """
        Inicializuje instanci třídy.

        :param srid: Souřadnicový systém, ve kterém je geometrie uložena.
        :param dim: Počet rozměrů sloupce v databázi; 3 má jen výškový bod (``VyskovyBod.geom``).
        """
        super().__init__()
        self.srid = srid
        self.dim = dim

    @property
    def serialized_value(self):
        """
        Provádí operaci serialized value.

        :return: Vrací výsledek volání ``getattr()``.
        """
        return getattr(self._value, "wkt", None)

    def _process_value(self, value) -> GEOSGeometry | None:
        """
               Provádí operaci process value.

               Převede řetězec na objekt GEOSGeometry. Pokud převod selže, nebo geometrie nemá stejný počet rozměrů
               jako sloupec v databázi, vyvolá ImportDataError.

               :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``GEOSGeometry()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.

            :raises ImportDataError: Vyvolá se v konkrétních chybových větvích této funkce.
        """
        if not value:
            return None
        if isinstance(value, str):
            try:
                value = GEOSGeometry(value, srid=self.srid)
            except (ValueError, GEOSException, GDALException):
                raise ImportDataError(_("core_admin.GeomImportField.message.invalid_geometry_value") + ": " + value)
        if isinstance(value, GEOSGeometry):
            if value.srid != self.srid:
                raise ImportDataError(
                    _("core_admin.GeomImportField.message.srid_mismatch") + f": {value.srid} != {self.srid}"
                )
            dimension = 3 if value.hasz else 2
            if dimension != self.dim:
                raise ImportDataMessageError(
                    gettext_noop("core_admin.GeomImportField.message.invalid_dimension"),
                    value=value.wkt,
                    dimension=dimension,
                    expected=self.dim,
                )
            return value
        raise ImportDataError(_("core_admin.GeomImportField.message.invalid_date_value") + ": " + str(value))


class GenericForeignKeyImportField(LookupImportField):
    """Importní pole pro generický cizí klíč."""

    def __init__(
        self, lookup_model_classes=None, lookup_field_name: str = "ident_cely", serialized_attribute: str = None
    ):
        """
        Inicializuje instanci třídy.

        :param lookup_model_classes: Parametr ``lookup_model_classes`` předává se do volání ``__init__()``.
        :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.
        :param serialized_attribute: Parametr ``serialized_attribute`` slouží jako vstup pro logiku funkce ``__init__``.
        """
        super().__init__(lookup_model_classes, lookup_field_name)
        self.serialized_attribute = serialized_attribute

    @property
    def serialized_value(self):
        """
        Provádí operaci serialized value.

        :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``getattr()``, atribut objektu.
        """
        if self.serialized_attribute:
            if self._instance_value is None:
                return None
            return getattr(self._instance_value, self.serialized_attribute)
        else:
            return self._value

    def _process_value(self, value: str | int):
        """
        Vyhledá objekt generického cizího klíče v databázi a vrátí původní identifikátor.

        Model instanci ukládá do ``self._instance_value`` — stejný kontrakt jako ``LookupImportField``.
        Původní identifikátor (string nebo int) se vrací jako návratová hodnota, čímž je zachován
        LSP kontrakt s rodičovskou třídou.

        :param value: Identifikátor záznamu — string ve formátu ``"<prefix>-<číslo>"`` nebo číslo.
        :return: Původní identifikátor po případné konverzi na int.
        :raises ImportDataMissingReferencedValueError: Vyvolá se, pokud hodnota není nalezena v žádném z modelů.
        :raises ImportDataError: Vyvolá se, pokud textová hodnota nemá tvar ``<prefix>-<číslice>`` nebo ``<číslice>``.
        """
        if isinstance(value, str):
            if match := re.fullmatch(r"(?:\w+-)?(\d+)", value.strip()):
                value = int(match.group(1))
            else:
                raise ImportDataError(_("core_admin.ImportDataError.message.invalid_integer_value") + ": " + value)

        for current_class in self.lookup_model_class_list:
            try:
                self._instance_value = current_class.objects.get(**{self.lookup_field_name: value})
                return value
            except current_class.DoesNotExist:
                continue
        raise ImportDataMissingReferencedValueError(
            value,
            ", ".join([current_class.__name__ for current_class in self.lookup_model_class_list]),
            self.lookup_field_name,
        )


class ImportModelMapper(ABC):
    """
    Základní třída pro hromadný import dat. Načítá data z importovaného souboru,

    předzpracovává hodnoty podle cílového pole a vytváří záznamy.

    Kontrakt read-only během validace: ve validační fázi
    (``cron.tasks.run_data_import_validation``) se metody mapperu ``map``,
    ``check_required_fields``, ``import_validation`` a ``create_records`` používají výhradně
    read-only. ``create_records`` staví in-memory objekty pouze pro serializaci a nesmí volat
    ``save()``/``delete()`` ani jinak měnit databázi či externí úložiště (Fedora). Kontrakt je
    vynucen dokumentací a testy, nikoli runtime guardem.
    """

    fields = tuple()
    column_to_field_mapping = {}
    model_class = None
    primary_key = "ident_cely"
    primary_key_filter_field = None
    historie_typ_vazby = None
    soubory_typ_vazby = None
    komponenty_vazba = False
    # DELETE řádek maže záznam vrácený ``create_records``; mappery, které ho jen dohledávají, nastaví ``False``.
    deletes_record = True
    require_primary_key_value = None
    primary_key_prefix = None
    allow_update = True
    # Actions whose target record must not repeat within one import batch.
    BATCH_UNIQUE_ACTIONS = (
        ImportDataAdminForm.PERFORMED_ACTION_INSERT,
        ImportDataAdminForm.PERFORMED_ACTION_DELETE,
    )

    _registry: dict[str, type["ImportModelMapper"]] = {}

    @classmethod
    def register(cls, file_key: str):
        """Dekorátor pro registraci třídy mapperu pod daným klíčem souboru.

        :param file_key: Klíč (název souboru bez přípony), pod kterým se mapper registruje.
        :return: Vrací dekorátor přijímající třídu mapperu.
        """

        def decorator(mapper_cls: type["ImportModelMapper"]) -> type["ImportModelMapper"]:
            cls._registry[file_key] = mapper_cls
            return mapper_cls

        return decorator

    def __init__(self, value_dict):
        """
        Inicializuje instanci třídy.

        :param value_dict: Kolekce nebo datová struktura `value_dict` zpracovávaná touto funkcí.
        """
        self.value_dict = value_dict
        if self.require_primary_key_value is None:
            self.require_primary_key_value = isinstance(self.primary_key, tuple)

    @classmethod
    def get_import_data_mapper_dict(cls):
        """
        Vrátí slovník mapující názvy importních souborů na příslušné třídy mapperů.

        :return: Vrací slovník registrovaných mapperů.
        """

        return cls._registry

    @classmethod
    def get_import_data_mapper(cls, file_name: str) -> type["ImportModelMapper"]:
        """
        Vrátí třídu mapperu odpovídající zadanému názvu souboru (bez přípony).

        :param file_name: Parametr ``file_name`` se předává do volání ``get()``, pracuje se s atributy ``split``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``get()``.

            :raises ImportDataUnsupportedFilesError: Vyvolá se, pokud souboru neodpovídá žádný registrovaný mapper.
        """
        mapper = cls.get_import_data_mapper_dict().get(file_name.split(".")[0])
        if mapper is None:
            raise ImportDataUnsupportedFilesError({file_name})
        return mapper

    @classmethod
    def get_file_name_for_mapper(cls, mapper_class):
        """
        Vrátí název souboru odpovídající zadané třídě mapperu.

        :param mapper_class: Třída mapperu, podle které se vyhledá odpovídající název souboru.
        """

        return [k for k, v in cls.get_import_data_mapper_dict().items() if v == mapper_class][0]

    @classmethod
    def get_mapping(cls, include_primary_key=False) -> dict:
        """
        Vrátí slovník mapování polí pomocí metody map_field.

        :param include_primary_key: Parametr ``include_primary_key`` ovlivňuje větvení podmínek.
        :return: Vrací výsledek operace.
        """

        field_mapping = {}
        for item in cls.fields:
            field_mapping[item] = cls.map_field(item)
        if include_primary_key:
            if isinstance(cls.primary_key, str) and cls.primary_key not in field_mapping:
                if isinstance(cls.primary_key_prefix, str):
                    field_mapping[cls.primary_key] = PrefixedPrimaryKeyImportField(cls.primary_key_prefix)
                else:
                    field_mapping[cls.primary_key] = cls.map_field(cls.primary_key)
            elif isinstance(cls.primary_key, tuple):
                for primary_key in cls.primary_key:
                    if primary_key not in field_mapping:
                        field_mapping[primary_key] = cls.map_field(primary_key)
        return field_mapping

    @classmethod
    def load_record_from_db(cls, record):
        """
        Načte aktuální podobu záznamu z databáze podle jeho primárního klíče.

        Načítá model záznamu, ne ``model_class`` mapperu: doplňkový záznam (např. ``Akce``) sdílí primární
        klíč s hlavním záznamem a podle ``model_class`` by se načetl hlavní záznam.

        :param record: Instance modelu, jejíž aktuální stav má být z databáze znovu načten.
        :return: Nalezený záznam z databáze, jinak ``None`` při chybě nebo nepodporovaném primárním klíči.
        """
        if isinstance(cls.primary_key, str):
            try:
                return type(record).objects.get(pk=record.pk)
            except Exception:
                return None

    def _get_filter_kwargs_primary_key(self) -> dict | None:
        """
        Vrátí slovník s názvem (názvy) a hodnotou (hodnotami) primárního klíče pro filtrování.

        :return: Vrací hodnotu typu ``dict | None``; podle větve může jít o: None, slovník, hodnotu podle větve zpracování.
        """

        def value_dict_name(value):
            """
            Provádí operaci value dict name.

            :param value: Parametr ``value`` pracuje se s atributy ``split``, vstupuje do návratové hodnoty.

                :return: Vrací hodnotu podle větve zpracování.
            """
            return value.split("__")[0] if "__" in value else value

        if (
            not self.require_primary_key_value
            and isinstance(self.primary_key, str)
            and self.primary_key not in self.value_dict
        ):
            return None

        if isinstance(self.primary_key, str):
            primary_key_filter_field = self.primary_key_filter_field or self.primary_key
            return {
                primary_key_filter_field: self._parse_primary_key(self.value_dict[value_dict_name(self.primary_key)])
            }
        elif isinstance(self.primary_key, Iterable):
            prefix_list = self.primary_key_prefix or [None] * len(self.primary_key)
            if self.primary_key_filter_field:
                primary_key_zipped = zip(self.primary_key, self.primary_key_filter_field, prefix_list)
                return {
                    primary_key_filter_field: self._parse_primary_key_custom_prefix(
                        self.value_dict[value_dict_name(primary_key)], prefix
                    )
                    for primary_key, primary_key_filter_field, prefix in primary_key_zipped
                }
            else:
                return {
                    key: self._parse_primary_key_custom_prefix(self.value_dict[value_dict_name(key)], prefix)
                    for key, prefix in zip(self.primary_key, prefix_list)
                }

    @classmethod
    def _parse_primary_key(cls, value):
        """
               Zpracuje primary key.

               :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``match()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.

            :raises ImportDataIncorrectPrimaryKeyFormatError: Vyvolá se při splnění podmínky ``match``.
        """
        if isinstance(value, str) and cls.primary_key_prefix:
            return parse_prefixed_primary_key(value, cls.primary_key_prefix)
        return value

    @staticmethod
    def _parse_primary_key_custom_prefix(value, prefix):
        """
               Zpracuje primary key custom prefix.

               :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``int()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
               :param prefix: Číselná hodnota ``prefix`` použitá při výpočtu nebo transformaci.
        :return: Výstup funkce odpovídající implementované logice.

            :raises ImportDataIncorrectPrimaryKeyFormatError: Vyvolá se, pokud ``value`` neodpovídá formátu ``{prefix}-<číslo>``.
        """
        if isinstance(value, str) and prefix:
            return parse_prefixed_primary_key(value, prefix)
        return value

    @classmethod
    def map_field(cls, field_name):
        """
        Namapuje pole modelu na odpovídající instanci BaseImportField nebo její podtřídy.

        :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.

            :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``BaseImportField()``, výsledek volání ``IntegerImportField()``, výsledek volání ``PositiveIntegerImportField()``.
            :raises ImportDataError: Vyvolá se v konkrétních chybových větvích této funkce.
        """
        return cls._import_field_for_model_field(cls.model_class, field_name)

    @classmethod
    def _import_field_for_model_field(cls, model_class, field_name):
        """
        Vrátí instanci importního pole odpovídající typu pole ``field_name`` v ``model_class``.

        :param model_class: Modelová třída, na které se pole hledá.
        :param field_name: Název pole modelu.
        :return: Instance ``BaseImportField`` nebo její podtřídy, případně ``None`` pro ``ForeignKey``.
        :raises ImportDataError: Pokud typ pole není podporován.
        """
        model_field = model_class._meta.get_field(field_name)
        if (
            isinstance(model_field, models.TextField)
            or isinstance(model_field, models.CharField)
            or isinstance(model_field, models.URLField)
        ):
            return BaseImportField()
        if isinstance(model_field, models.PositiveIntegerField):
            return PositiveIntegerImportField()
        if isinstance(model_field, models.IntegerField):
            return IntegerImportField()
        if isinstance(model_field, models.DecimalField):
            return DecimalImportField()
        if isinstance(model_field, models.DateTimeField):
            return DateTimeImportField()
        if isinstance(model_field, models.DateField):
            return DateImportField()
        if isinstance(model_field, models.BooleanField):
            return BooleanImportField()
        if isinstance(model_field, pgmodels.GeometryField):
            return GeomImportField(model_field.srid, model_field.dim)
        if isinstance(model_field, DateRangeField):
            return DateRangeImportField()
        if isinstance(model_field, models.ForeignKey):
            return None
        raise ImportDataError(
            format_message(gettext_noop("core.admin.ImportModelMapper.map_field.error"), field=field_name)
        )

    @classmethod
    def is_field_required(cls, field_name) -> bool:
        """
        Určí, zda field required.

        :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.
        :return: Vrací výsledek ověření nebo validačního pravidla.
        """
        try:
            model_field = cls.model_class._meta.get_field(field_name)
            return not model_field.null
        except FieldDoesNotExist:
            return False

    def create_records(self, performed_action) -> list:
        """
        Vytvoří instanci záznamu nebo více instancí modelů připravených k uložení do databáze.

        :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``ImportDataError()``, ovlivňuje větvení podmínek.
        :return: Nově vytvořená hodnota připravená touto funkcí.

            :raises ImportDataError: Vyvolá se při splnění podmínky ``performed_action not in (ImportDataAdminForm.PERFORMED_ACTION_INSERT, ImportDataAdminForm.PERFORMED_ACTION_UPDATE, ImportDataAdminForm.PERFO``.
        """

        mapping_dict = self.map(performed_action, True)
        if performed_action not in (
            ImportDataAdminForm.PERFORMED_ACTION_INSERT,
            ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
            ImportDataAdminForm.PERFORMED_ACTION_DELETE,
        ):
            raise ImportDataError(
                _("core_admin.ImportDataError.message.invalid_performed_action") + ": " + str(performed_action)
            )
        mapping_dict = {self.map_column_name_to_field_name(field): value for field, value in mapping_dict.items()}
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            return [
                self.model_class(**mapping_dict),
            ]
        if performed_action in (
            ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
            ImportDataAdminForm.PERFORMED_ACTION_DELETE,
        ):
            record = self.model_class.objects.get(**self._get_filter_kwargs_primary_key())
            for field_name, field_value in mapping_dict.items():
                if isinstance(self.primary_key, str) and field_name != self.primary_key:
                    setattr(record, field_name, field_value)
                elif isinstance(self.primary_key, tuple) and field_name not in self.primary_key:
                    setattr(record, field_name, field_value)
            return [
                record,
            ]
        return []

    @classmethod
    def validate_batch_ordering(cls, payloads: list[dict]) -> None:
        """
        Ověří, že záznamy v dávce nejsou v pořadí, které by způsobilo dopřednou referenci v self-join poli.

        Výchozí implementace neprovádí žádnou kontrolu. Podtřídy s self-join FK polem
        tuto metodu přepíší a vyvolají ``ImportDataBatchOrderingError`` při nalezení porušení.

        :param payloads: Seznam surových řádkových slovníků ze CSV souboru v původním pořadí.
        :raises ImportDataBatchOrderingError: Vyvolá se při nalezení dopředné reference.
        """
        pass

    def _check_duplicate_key_in_batch(self, performed_action, filter_kwargs: dict | None, seen_in_batch: set | None):
        """
        Odmítne řádek, jehož záznam už vkládá nebo maže dřívější řádek téže importní dávky.

        Validace ověřuje existenci záznamu v nezměněné DB, takže opakovaný řádek téhož klíče
        by prošel a selhal až při importu: druhý DELETE skončí ``DoesNotExist`` a odvolá celou
        datovou transakci, druhý INSERT u modelu s přirozeným primárním klíčem (např.
        ``HeslarDatace.obdobi``) první záznam tiše přepíše, protože ``save()`` s existujícím pk
        provede UPDATE. Klíčem je rozparsovaný primární klíč (filtrační podmínky), nikoli text
        řádku, takže ``vedo-13253`` a ``vedo-013253`` jsou tentýž záznam.

        :param performed_action: Prováděná importní akce; kontrolují se akce z ``BATCH_UNIQUE_ACTIONS``.
        :param filter_kwargs: Rozparsované filtrační podmínky primárního klíče; ``None`` nebo prázdná
            část klíče (klíč se generuje až při importu) kontrolu vypne.
        :param seen_in_batch: Množina klíčů záznamů již zpracovaných řádků dávky; ``None`` kontrolu vypne.
        :raises ImportDataDuplicateInBatchError: Pokud týž záznam zpracovává už dřívější řádek dávky.
        """
        if performed_action not in self.BATCH_UNIQUE_ACTIONS or seen_in_batch is None or not filter_kwargs:
            return
        if any(
            value is None
            or (isinstance(value, str) and not value.strip())
            or (isinstance(value, float) and math.isnan(value))
            for value in filter_kwargs.values()
        ):
            return
        key = (performed_action, self.model_class, tuple(sorted(filter_kwargs.items())))
        if key in seen_in_batch:
            raise ImportDataDuplicateInBatchError(filter_kwargs, self.model_class.__name__, performed_action)
        seen_in_batch.add(key)

    def import_validation(self, performed_action, *args, seen_in_batch: set | None = None, **kwargs) -> dict | None:
        """
        Provede validaci na základě primárního klíče. Při insertu záznam nesmí existovat,

        při updatu a mazání musí existovat. Při insertu a mazání se navíc nesmí týž záznam opakovat
        v jedné dávce. Vrátí slovník s primárními klíči, nebo vyvolá ImportDataIntegrityError.
        Při insertu se existence ověřuje jen u klíče, který insert zapisuje (složený klíč nebo pole
        v ``get_mapping``); umělý klíč (např. ``id``) insert ignoruje a databáze přidělí nový.

        :param performed_action: Parametr ``performed_action`` předává se do volání ``ImportDataIntegrityError()``, ovlivňuje větvení podmínek.
        :param args: Dodatečné poziční argumenty zachované kvůli jednotné signatuře, metoda je nepoužívá.
        :param seen_in_batch: Množina klíčů záznamů již zpracovaných řádků dávky; pokud je předána,
            detekuje opakovaný INSERT nebo DELETE téhož záznamu v rámci jednoho importu.
        :param kwargs: Dodatečné pojmenované argumenty zachované kvůli jednotné signatuře, metoda je nepoužívá.
        :return: Vrací výsledek operace.

            :raises ImportDataIntegrityError: Vyvolá se při splnění podmínky ``performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT and self.model_class.objects.filter(**self._get_filter_kwargs_primary_key())``; nebo při splnění podmínky ``performed_action in (ImportDataAdminForm.PERFORMED_ACTION_UPDATE, ImportDataAdminForm.PERFORMED_ACTION_DELETE) and (not self.model_class.obj``.
            :raises ImportDataDuplicateInBatchError: Vyvolá se, pokud týž záznam vkládá nebo maže už dřívější řádek dávky.
        """

        if self.primary_key and self._get_filter_kwargs_primary_key():
            if (
                performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT
                and (isinstance(self.primary_key, tuple) or self.primary_key in self.get_mapping())
                and self.model_class.objects.filter(**self._get_filter_kwargs_primary_key()).exists()
            ):
                raise ImportDataIntegrityError(
                    self._get_filter_kwargs_primary_key(), self.model_class.__name__, performed_action
                )
            elif (
                performed_action
                in (ImportDataAdminForm.PERFORMED_ACTION_UPDATE, ImportDataAdminForm.PERFORMED_ACTION_DELETE)
                and not self.model_class.objects.filter(**self._get_filter_kwargs_primary_key()).exists()
            ):
                raise ImportDataIntegrityError(
                    self._get_filter_kwargs_primary_key(), self.model_class.__name__, performed_action
                )
            self._check_duplicate_key_in_batch(performed_action, self._get_filter_kwargs_primary_key(), seen_in_batch)
            return self._get_filter_kwargs_primary_key()

    @classmethod
    def expected_column_set(cls, include_primary_key=False) -> set:
        """
        Vrátí množinu sloupců CSV, které import třídy očekává při INSERT.

        Jsou to klíče ``get_mapping`` sjednocené se sloupci primárního klíče. Stejnou množinu používá
        ``_check_column_structure`` i kontrola souladu exportních dotazů kopie DB s importem
        (``core.db_copy.drift``, ověřená testem ``core.tests.test_db_copy_drift``).

        :param include_primary_key: Předává se do ``get_mapping``; výsledek na něm nezávisí, protože
            sloupce primárního klíče jsou v množině vždy.
        :return: Množina názvů sloupců.
        """
        primary_keys = set((cls.primary_key,) if isinstance(cls.primary_key, str) else cls.primary_key)
        return set(cls.get_mapping(include_primary_key).keys()) | primary_keys

    def _check_column_structure(self, performed_action, include_primary_key=False):
        """
        Ověří column structure.

        :param performed_action: Parametr ``performed_action`` ovlivňuje větvení podmínek.
        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``set()``, ``get_mapping()``.
        :return: Vrací výsledek ověření nebo validačního pravidla.

            :raises ImportDataIncorrectStructureError: Vyvolá se při splnění podmínky ``missing_columns or excess_columns``.
        """
        primary_keys = set((self.primary_key,) if isinstance(self.primary_key, str) else self.primary_key)
        mapping_column_set = set(self.value_dict.keys())
        value_dict_column_set = self.expected_column_set(include_primary_key)
        missing_columns = set()
        excess_columns = set()

        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            if mapping_column_set != value_dict_column_set:
                excess_columns = mapping_column_set - value_dict_column_set
                missing_columns = (
                    value_dict_column_set
                    - mapping_column_set
                    - (
                        {self.primary_key}
                        if isinstance(self.primary_key, str) and self.require_primary_key_value is False
                        else set()
                    )
                )
        elif performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE:
            missing_columns = primary_keys - set(self.value_dict.keys())
            excess_columns = mapping_column_set - value_dict_column_set
            if missing_columns or excess_columns:
                raise ImportDataIncorrectStructureError(missing_columns, excess_columns)
        elif performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            missing_columns = primary_keys - set(self.value_dict.keys())
            excess_columns = mapping_column_set - primary_keys
        if missing_columns or excess_columns:
            raise ImportDataIncorrectStructureError(missing_columns, excess_columns)

    def map(self, performed_action, instance_values=False, serialize=False, include_primary_key=False) -> dict:
        """
        Nejprve ověří strukturu sloupců souboru — při nesouladu vyvolá ImportDataIncorrectStructureError.

        Poté vrátí slovník s názvy polí jako klíči a instancemi BaseImportField s načtenými hodnotami jako hodnotami.

        :param performed_action: Parametr ``performed_action`` předává se do volání ``_check_column_structure()``.
        :param instance_values: Parametr ``instance_values`` ovlivňuje větvení podmínek.
        :param serialize: Parametr ``serialize`` slouží jako vstup pro logiku funkce ``map``.
        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``_check_column_structure()``, ``get_mapping()``.
        :return: Vrací výsledek operace.
        """

        self._check_column_structure(performed_action, include_primary_key)

        mapping_dict = {}
        for field_name, field_instance in self.get_mapping(include_primary_key).items():
            if field_name in self.value_dict:
                field_value = self.value_dict[field_name]
                field_instance.set_import_context(
                    self.model_class,
                    self.map_column_name_to_field_name(field_name),
                    field_name,
                )
                field_instance.value = field_value
                if instance_values:
                    mapping_dict[field_name] = (
                        field_instance.instance_value if not serialize else field_instance.serialized_value
                    )
                else:
                    mapping_dict[field_name] = (
                        field_instance.value if not serialize else field_instance.serialized_value
                    )
        return mapping_dict

    def _derived_columns(self) -> set:
        """
        Vrátí sloupce, které mapper dopočítá sám, a proto v řádku nemusí být vyplněné.

        :return: Množina názvů sloupců; výchozí implementace vrací prázdnou.
        """
        return set()

    def check_required_fields(self, performed_action):
        """
        Ověří required fields; sloupce z ``_derived_columns`` nevyžaduje.

        :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``check_required_fields``.

            :raises ImportDataError: Vyvolá se, pokud je povinné pole prázdné (``is_empty_import_value``).
        """
        derived_columns = self._derived_columns()
        for key, value in self.value_dict.items():
            if key not in derived_columns and self.is_field_required(key) and is_empty_import_value(value):
                raise ImportDataError(_("core_admin.ImportDataError.message.missing_required_field") + ": " + str(key))

    def map_column_name_to_field_name(self, column_name):
        """
        Provádí operaci map column name to field name.

        Převede název sloupce z importního souboru na název pole Django modelu.
        Používá se, pokud se název pole liší od názvu databázového sloupce.

        :param column_name: Textový název nebo klíč ``column_name`` používaný v rámci operace.

            :return: Vrací výsledek volání ``get()``.
        """

        return self.column_to_field_mapping.get(column_name, column_name)

    @classmethod
    def create_relations(cls, instance):
        """
        Vytvoří vazební záznamy pro Historie, Komponenty a Soubory, pokud ještě neexistují.

        :param instance: Parametr ``instance`` předává se do volání ``getattr()``, pracuje se s atributy ``historie``, ``soubory``, ovlivňuje větvení podmínek.
        """

        if cls.historie_typ_vazby and not getattr(instance, "historie", None):
            hv = HistorieVazby(typ_vazby=cls.historie_typ_vazby)
            hv.save()
            instance.historie = hv
        if cls.soubory_typ_vazby and not getattr(instance, "soubory", None):
            sv = SouborVazby(typ_vazby=cls.soubory_typ_vazby)
            sv.save()
            instance.soubory = sv
        if cls.komponenty_vazba is True and not getattr(instance, "komponenty", None):
            kv = KomponentaVazby()
            kv.save()
            instance.komponenty = kv

    @classmethod
    def record_postprocessing(cls, record, performed_action, fedora_transaction):
        """
        Provádí operaci record postprocessing.

        :param record: Parametr ``record`` vstupuje do návratové hodnoty.
        :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``record_postprocessing``.
        :param fedora_transaction: Parametr ``fedora_transaction`` slouží jako vstup pro logiku funkce ``record_postprocessing``.

            :return: Vrací proměnná ``record``.
        """
        return record

    @classmethod
    def fedora_update_targets(cls, record) -> set:
        """
        Vrátí cíle pro následnou aktualizaci ve Fedoře odvozené z navázaných záznamů.

        :param record: Záznam, po jehož změně se mají vyhledat dotčené objekty s ``ident_cely``.
        :return: Množina dvojic ``(třída, primární_klíč)`` pro záznamy, které mají být ve Fedoře aktualizovány.
        """
        return {
            (item.__class__, item.pk)
            for item in cls._get_updated_ident_cely_record_list(record)
            if item and getattr(item, "ident_cely", None)
        }

    @staticmethod
    def _get_updated_ident_cely_record_list(record) -> list:
        """
        Vrátí výchozí seznam záznamů, jejichž ``ident_cely`` se má po změně přegenerovat.

        :param record: Záznam zpracovávaný importem.
        :return: Seznam obsahující přímo ``record`` pro modely s metadaty, jinak prázdný seznam.
        """
        if isinstance(record, ModelWithMetadata):
            return [record]
        else:
            return []

    @staticmethod
    def get_record_history(record):
        """
        Určí výchozí cíl pro zápis historie importované změny.

        :param record: Záznam, pro který se má najít objekt určený pro historii.
        :return: ``None``, pokud mapper nemá definovaný konkrétní cílový objekt historie.
        """
        return None

    @staticmethod
    def get_related_update_targets(record) -> list:
        """
        Vrátí další záznamy, kterých se import záznamu dotkl mimo ``get_record_history``.

        Datová fáze je zařadí mezi cíle historie i Fedory, např. původní archeologický záznam
        při přesunu ADB na dokumentační jednotku jiného záznamu.

        :param record: Záznam zpracovaný importem (instance po ``record_postprocessing``).
        :return: Seznam dotčených záznamů, výchozí implementace vrací prázdný seznam.
        """
        return []

    @staticmethod
    def before_record_delete(record, fedora_transaction):
        """
        Připraví smazání záznamu v datové fázi importu těsně před voláním ``record.delete()``.

        Slouží mapperům, jejichž záznam kaskádně maže objekty se signály volajícími Fedoru; takové objekty
        je nutné smazat explicitně s transakcí importu. Výchozí implementace nedělá nic.

        :param record: Záznam, který se bude mazat.
        :param fedora_transaction: Transakce Fedory pro mazání, kterou datová fáze nastaví i mazanému záznamu.
        """
        pass

    @staticmethod
    def after_record_change(record) -> None:
        """
        Zpracuje důsledky uložení nebo smazání záznamu v datové fázi importu, hned po ``save()``/``delete()``.

        Výchozí implementace nedělá nic.

        :param record: Uložený nebo smazaný záznam.
        """
        pass

    def validate_model_records(self, records, performed_action, batch_state: dict) -> None:
        """
        Ověří záznamy řádku sestavené ``create_records`` proti pravidlům modelu a databáze.

        U INSERT a UPDATE kontroluje jen pole, která řádek nastavuje: ``null`` u povinných polí a validátory pole
        včetně délky (bez ``blank`` a ``choices``), check a unique constrainty proti DB (``validate_constraints``, ``validate_unique``)
        a unikátnost v rámci dávky. Constrainty se u UPDATE ověřují proti výslednému stavu záznamu.
        U DELETE odmítne záznam, na který odkazuje ``RESTRICT``/``PROTECT`` vazba, pokud odkazující záznam
        nesmaže dřívější řádek dávky, a záznam, který dřívější řádek smaže spolu s jeho rodičem.
        Metoda jen čte, databázi nemění.

        :param records: Instance modelů vrácené ``create_records`` pro tento řádek.
        :param performed_action: Typ prováděné operace importu.
        :param batch_state: Stav sdílený řádky dávky: ``unique_keys`` (klíče unikátních hodnot s primárním klíčem
            záznamu, který je nastavil), ``deleted`` (množina dvojic ``(model, pk)`` mazaných dřívějšími řádky),
            ``cascaded`` (ty z nich, které zmizí jen jako následek smazání jiného záznamu) a ``written_keys``
            (poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky). Chybějící ``cascaded``
            a ``written_keys`` se založí.
        :raises ImportDataCascadeDeletedInBatchError: Vyvolá se u DELETE, pokud záznam smaže už dřívější řádek dávky
            spolu s jeho rodičem; datová fáze by ho už nenašla.
        :raises ImportDataError: Vyvolá se, pokud záznam porušuje pravidlo modelu, opakuje unikátní hodnotu
            v dávce nebo ho nelze smazat kvůli odkazujícím záznamům.
        """
        model_records = [record for record in records if isinstance(record, models.Model)]
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            batch_cascaded = batch_state.setdefault("cascaded", set())
            if any((record.__class__, record.pk) in batch_cascaded for record in model_records):
                raise ImportDataCascadeDeletedInBatchError(
                    self._get_filter_kwargs_primary_key(), self.model_class.__name__, performed_action
                )
            for record in model_records:
                if self.deletes_record and record.pk is not None:
                    self._validate_record_deletion(record, batch_state["deleted"], batch_cascaded)
            return
        row_fields = {self.map_column_name_to_field_name(column) for column in self.value_dict}
        batch_written_keys = batch_state.setdefault("written_keys", {})
        for record in model_records:
            self._validate_record_fields(record, row_fields, batch_state["unique_keys"], batch_written_keys)

    @staticmethod
    def _validate_record_fields(
        record, row_fields: set, batch_unique_keys: dict, batch_written_keys: dict | None = None
    ) -> None:
        """
        Spustí validaci modelu na polích, která nastavuje importovaný řádek.

        Vazební pole se kontrolují jen na povinnost (existenci odkazovaného záznamu ověřují importní pole
        a záznam vytvářený v téže dávce ještě nemá primární klíč). Primární klíč ověřuje ``import_validation``.
        Pravidla modelu nad vazbou na záznam z téže dávky se přeskočí: jeho chybějící primární klíč by se
        vyhodnotil jako NULL (např. ``akce_typ_check`` u projektové akce s projektem z dávky). Hlídá je
        databáze při uložení.
        U existujícího záznamu se check a unique constrainty, jejichž některé pole řádek nastavuje, ověřují celé:
        pole, která v řádku chybí, mají hodnotu z databáze (částečný UPDATE). U nového záznamu se constraint
        s chybějícím polem přeskočí, protože hodnotu může doplnit až datová fáze.

        :param record: Instance modelu sestavená z řádku.
        :param row_fields: Názvy polí modelu, které řádek nastavuje.
        :param batch_unique_keys: Klíče unikátních hodnot z dřívějších řádků dávky s primárním klíčem záznamu, který
            je nastavil; doplní se o klíče záznamu. Tentýž existující záznam může hodnotu v dávce zopakovat.
        :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky,
            klíčované ``(model, pole, pk)``; doplní se o hodnoty záznamu. Hodnota v DB, kterou její držitel
            dřívějším řádkem změnil na jinou, se nepočítá jako obsazená, protože datová fáze ukládá řádky
            ve stejném pořadí.
        :raises ImportDataError: Vyvolá se, pokud záznam porušuje pravidlo modelu nebo opakuje unikátní hodnotu.
        """
        concrete_fields = [field for field in record._meta.concrete_fields if not field.primary_key]
        checked_fields = [field for field in concrete_fields if field.name in row_fields]
        if not checked_fields:
            return
        errors = {}
        unsaved_relations = set()
        for field in checked_fields:
            if not field.is_relation:
                continue
            try:
                related = getattr(record, field.name)
            except field.related_model.DoesNotExist:
                related = None
            if related is None:
                if not field.null:
                    errors.setdefault(field.name, []).append(str(field.error_messages["null"]))
            elif related.pk is None:
                unsaved_relations.add(field.name)
        # Bez kontroly ``choices``: uložená data obsahují kódy, které v choices modelu chybí (např. typ_zmeny
        # ``DEL`` a ``IMP`` zapisuje sama aplikace), takže by se odmítaly platné řádky.
        # Bez kontroly ``blank``: jde o omezení formulářů aplikace, DB prázdný řetězec přijme; hlídá se jen ``null``.
        for field in checked_fields:
            if field.is_relation:
                continue
            value = getattr(record, field.attname)
            if value is None and not field.null:
                errors.setdefault(field.name, []).append(str(field.error_messages["null"]))
            else:
                try:
                    field.run_validators(value)
                except ValidationError as err:
                    errors.setdefault(field.name, []).extend(err.messages)
        if batch_written_keys is None:
            batch_written_keys = {}
        constraint_fields = {field.name for field in checked_fields}
        if not record._state.adding:
            constraint_fields |= ImportModelMapper._get_fields_sharing_constraint(
                record.__class__, frozenset(constraint_fields)
            )
        constraint_exclude = {field.name for field in record._meta.concrete_fields} - constraint_fields
        check_exclude = constraint_exclude | unsaved_relations | {record._meta.pk.name}
        checks = (
            (record.validate_constraints, ImportModelMapper._constraints_conflict_only_with_released_values),
            (record.validate_unique, ImportModelMapper._conflicts_only_with_released_values),
        )
        for check, conflicts_only_with_released_values in checks:
            try:
                check(exclude=check_exclude)
            except ValidationError as err:
                if conflicts_only_with_released_values(record, check_exclude, batch_written_keys):
                    continue
                for field_name, messages in err.message_dict.items():
                    errors.setdefault(field_name, []).extend(messages)
        if errors:
            details = "; ".join(f"{field_name}: {' '.join(messages)}" for field_name, messages in errors.items())
            raise ImportDataMessageError(
                gettext_noop("core_admin.ImportDataError.message.invalid_model_values"),
                model=record._meta.model_name,
                details=details,
            )
        unique_checks, _date_checks = record._get_unique_checks(
            exclude=constraint_exclude | {record._meta.pk.name}, include_meta_constraints=True
        )
        record_keys = []
        for model_class, field_names in unique_checks:
            values = tuple(getattr(record, record._meta.get_field(name).attname) for name in field_names)
            if any(value is None for value in values):
                continue
            key = (model_class._meta.label, field_names, values)
            if key in batch_unique_keys and (record.pk is None or batch_unique_keys[key] != record.pk):
                raise ImportDataMessageError(
                    gettext_noop("core_admin.ImportDataError.message.duplicate_in_batch"),
                    model=model_class._meta.model_name,
                    values=", ".join(f"{name}={value}" for name, value in zip(field_names, values)),
                )
            record_keys.append(key)
        batch_unique_keys.update(dict.fromkeys(record_keys, record.pk))
        if record.pk is not None:
            for label, field_names, values in record_keys:
                batch_written_keys[(label, field_names, record.pk)] = values

    @staticmethod
    @functools.lru_cache(maxsize=256)
    def _get_fields_sharing_constraint(model_class, field_names: frozenset) -> frozenset:
        """
        Vrátí pole všech check a unique constraintů modelu, které obsahují některé ze zadaných polí.

        :param model_class: Model, jehož ``unique_together`` a ``constraints`` se procházejí.
        :param field_names: Názvy polí, která nastavuje importovaný řádek.
        :return: Názvy polí dotčených constraintů včetně těch zadaných, která v nich jsou.
        """
        constraints_fields = [set(fields) for fields in model_class._meta.unique_together]
        for constraint in model_class._meta.constraints:
            fields = set(getattr(constraint, "fields", ()))
            condition = getattr(constraint, "condition", None)
            if isinstance(condition, models.Q):
                fields |= condition.referenced_base_fields
            constraints_fields.append(fields)
        return frozenset().union(*(fields for fields in constraints_fields if fields & field_names))

    @staticmethod
    def _held_only_by_released_values(record, model_class, field_names: tuple, batch_written_keys: dict) -> bool:
        """
        Zjistí, zda unikátní hodnotu záznamu v DB nedrží nikdo, koho dřívější řádek dávky nezměnil na jinou hodnotu.

        Držitel hodnoty se nepočítá, pokud ``batch_written_keys`` ukazuje, že ho dřívější řádek změnil na jinou
        hodnotu. Sám validovaný záznam se mezi držiteli nehledá.

        :param record: Validovaná instance modelu.
        :param model_class: Model, ve kterém platí unikátnost (u zděděných polí rodič ``record``).
        :param field_names: Názvy polí unikátní kontroly.
        :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky.
        :return: ``True``, pokud hodnotu v DB drží jen záznamy uvolněné dřívějšími řádky nebo nikdo, jinak ``False``.
        """
        attnames = [record._meta.get_field(name).attname for name in field_names]
        values = tuple(getattr(record, attname) for attname in attnames)
        if any(value is None for value in values):
            return True
        holders = model_class._default_manager.filter(**dict(zip(attnames, values)))
        if record.pk is not None:
            holders = holders.exclude(pk=record.pk)
        label = model_class._meta.label
        for holder_pk in holders.values_list("pk", flat=True):
            if batch_written_keys.get((label, field_names, holder_pk), values) == values:
                return False
        return True

    @staticmethod
    def _conflicts_only_with_released_values(record, exclude: set, batch_written_keys: dict) -> bool:
        """
        Zjistí, zda unikátní hodnoty záznamu v DB drží jen záznamy, které dřívější řádek dávky změnil na jinou hodnotu.

        Volá se jen po chybě ``validate_unique``. Prochází stejné kontroly jako ``validate_unique``; kontroly
        ``unique_for_date`` neumí posoudit, proto u nich vrací ``False``.

        :param record: Validovaná instance modelu.
        :param exclude: Pole vyloučená z kontrol, stejná jako u ``validate_unique``.
        :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky.
        :return: ``True``, pokud každou kolizi s DB uvolnil dřívější řádek dávky, jinak ``False``.
        """
        unique_checks, date_checks = record._get_unique_checks(exclude=exclude)
        if date_checks:
            return False
        return all(
            ImportModelMapper._held_only_by_released_values(record, model_class, field_names, batch_written_keys)
            for model_class, field_names in unique_checks
        )

    @staticmethod
    def _constraints_conflict_only_with_released_values(record, exclude: set, batch_written_keys: dict) -> bool:
        """
        Zjistí, zda všechny porušené constrainty záznamu jsou unikátní a drží je jen uvolněné hodnoty.

        Volá se jen po chybě ``validate_constraints``, která hlásí i check a podmíněné či výrazové constrainty.
        Proto se constrainty ověří jednotlivě a vynechá se jen ``UniqueConstraint`` nad poli bez podmínky; každé
        jiné porušení (včetně ``CheckConstraint``) znamená ``False``.

        :param record: Validovaná instance modelu.
        :param exclude: Pole vyloučená z kontrol, stejná jako u ``validate_constraints``.
        :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky.
        :return: ``True``, pokud každý porušený constraint je unikátní a jeho kolizi uvolnil dřívější řádek dávky.
        """
        using = router.db_for_write(record.__class__, instance=record)
        for model_class, constraints in record.get_constraints():
            for constraint in constraints:
                try:
                    constraint.validate(model_class, record, exclude=exclude, using=using)
                except ValidationError:
                    if not (
                        isinstance(constraint, models.UniqueConstraint)
                        and constraint.fields
                        and constraint.condition is None
                        and not constraint.expressions
                        and ImportModelMapper._held_only_by_released_values(
                            record, model_class, tuple(constraint.fields), batch_written_keys
                        )
                    ):
                        return False
        return True

    @staticmethod
    def _validate_record_deletion(record, batch_deleted: set, batch_cascaded: set | None = None) -> None:
        """
        Simuluje smazání záznamu (Django ``Collector``) a odmítne ho, pokud mu brání odkazující záznamy.

        Odkazující záznam nevadí, pokud ho smaže dřívější řádek dávky (přímo nebo kaskádou); datová fáze
        zpracovává řádky ve stejném pořadí jako validace.

        :param record: Instance modelu, která se má smazat.
        :param batch_deleted: Dvojice ``(model, pk)`` mazané dřívějšími řádky; doplní se o záznamy tohoto řádku.
        :param batch_cascaded: Dvojice ``(model, pk)`` smazané jen jako následek smazání jiného záznamu; doplní se
            o záznamy, které databáze nebo signály smažou spolu s ``record``.
        :raises ImportDataError: Vyvolá se, pokud na záznam odkazuje ``RESTRICT``/``PROTECT`` vazba
            ze záznamu, který dávka dříve nesmaže.
        """
        collector = Collector(using=router.db_for_write(record.__class__), origin=record)
        blocking = ()
        try:
            collector.collect([record])
        except ProtectedError as err:
            blocking = err.protected_objects
        except RestrictedError as err:
            blocking = err.restricted_objects
        remaining = [obj for obj in blocking if (obj.__class__, obj.pk) not in batch_deleted]
        if remaining:
            referencing = ", ".join(
                f"{obj._meta.model_name} {getattr(obj, 'ident_cely', None) or obj.pk}" for obj in remaining[:10]
            )
            if len(remaining) > 10:
                referencing += f" (+{len(remaining) - 10})"
            raise ImportDataMessageError(
                gettext_noop("core_admin.ImportDataError.message.delete_restricted"), referencing=referencing
            )
        record_key = (record.__class__, record.pk)
        removed = ImportModelMapper._get_collected_keys(collector) | {record_key}
        # Smazání souboru datová fáze odkládá až za ostatní řádky, jeho historie proto zatím nezmizí.
        pending = [] if isinstance(record, Soubor) else [collector]
        while pending:
            for related in ImportModelMapper._get_records_deleted_by_signals(
                pending.pop().data, batch_deleted | removed
            ):
                if (related.__class__, related.pk) in removed:
                    continue
                related_collector = Collector(using=collector.using, origin=related)
                try:
                    related_collector.collect([related])
                except (ProtectedError, RestrictedError):
                    pass
                removed |= ImportModelMapper._get_collected_keys(related_collector)
                removed.add((related.__class__, related.pk))
                pending.append(related_collector)
        batch_deleted |= removed
        if batch_cascaded is not None:
            batch_cascaded |= removed - {record_key}

    @staticmethod
    def _get_collected_keys(collector) -> set:
        """
        Vrátí záznamy, které smaže databázová kaskáda nasbíraná v ``collector``.

        :param collector: Django ``Collector`` po volání ``collect``.
        :return: Množina dvojic ``(model, pk)``.
        """
        keys = {(model_class, obj.pk) for model_class, instances in collector.data.items() for obj in instances}
        # Záznamy mazané hromadně (fast delete) nejsou v ``collector.data``, jen jako querysety.
        for queryset in collector.fast_deletes:
            keys.update((queryset.model, pk) for pk in queryset.values_list("pk", flat=True))
        return keys

    @staticmethod
    def _get_records_deleted_by_signals(deleted_instances: dict, deleted_keys: set) -> list:
        """
        Vrátí záznamy, které při mazání smažou signály modelů nebo import, a ``Collector`` je proto nenajde.

        Odpovídá signálům ``pre_delete``/``post_delete`` v aplikacích ``arch_z``, ``core``, ``dj``, ``dokument``,
        ``ez``, ``pas``, ``pian`` a ``uzivatel`` a metodě ``before_record_delete`` mapperů (části dokumentů
        archeologického záznamu); při jejich změně je nutné upravit i tuto metodu.

        :param deleted_instances: Mazané instance podle modelu (``Collector.data``).
        :param deleted_keys: Dvojice ``(model, pk)`` smazané tímto a dřívějšími řádky; rozhodují o osiření PIANu.
        :return: Instance mazané signály nebo importem (části dokumentů, komponenty, soubory, osiřelé PIANy
            a vazby historie).
        """
        related = []
        for model_class, instances in deleted_instances.items():
            instances = list(instances)
            if model_class is DokumentacniJednotka:
                related += Komponenta.objects.filter(komponenta_vazby__dokumentacni_jednotka__in=instances)
                # Nepotvrzený PIAN zanikne s poslední dokumentační jednotkou, která ho používá.
                for pian in Pian.objects.filter(
                    dokumentacni_jednotky_pianu__in=instances, ident_cely__startswith="N-"
                ).distinct():
                    dj_pks = DokumentacniJednotka.objects.filter(pian=pian).values_list("pk", flat=True)
                    if all((DokumentacniJednotka, pk) in deleted_keys for pk in dj_pks):
                        related.append(pian)
            elif model_class is ArcheologickyZaznam:
                related += DokumentCast.objects.filter(archeologicky_zaznam__in=instances)
            elif model_class is Dokument:
                for dokument in instances:
                    related += Komponenta.objects.filter(ident_cely__startswith=dokument.ident_cely)
            if model_class in (Dokument, SamostatnyNalez):
                soubory_pks = [obj.soubory_id for obj in instances if obj.soubory_id is not None]
                related += Soubor.objects.filter(vazba__in=soubory_pks)
            if model_class in (ExterniZdroj, Pian, SamostatnyNalez, Soubor, User, UzivatelSpoluprace):
                historie_field = "history_vazba" if model_class is User else "historie"
                historie_pks = [getattr(obj, f"{historie_field}_id") for obj in instances]
                related += HistorieVazby.objects.filter(pk__in=[pk for pk in historie_pks if pk is not None])
        return related


class GeometryTransformMixin:
    """
    Mixin pro mappery s geometrickými poli. Při insertu i updatu zajišťuje konverzi mezi souřadnicovými systémy:

    WGS84 (SRID 4326) → S-JTSK (SRID 5514) a naopak. Zdrojem pravdy je geometrie v systému daném polem
    ``geom_system``; odvozená geometrie se vždy přepočítá, aby update nemohl způsobit nesoulad v souřadnicích.
    """

    GEOMETRY_COLUMNS = ("geom", "geom_sjtsk", "geom_system")

    @staticmethod
    def _transform_geometry(value, transform_function):
        """
        Převede geometrii na WKT a provede transformaci mezi souřadnicovými systémy.

        :param value: Geometrie jako WKT string nebo ``GEOSGeometry``.
        :param transform_function: Funkce ``transform_geom_to_sjtsk`` nebo ``transform_geom_to_wgs84``.
        :return: Dvojice ``(převedený WKT, bool zda transformace uspěla)``.
        """
        wkt = getattr(value, "wkt", value)
        converted, status = transform_function(wkt)
        return converted, status == "OK"

    def _get_geometry_db_record(self):
        """
        Vrátí existující záznam z databáze, ze kterého se při updatu doplní geometrické hodnoty
        chybějící v importovaném souboru (``geom``, ``geom_sjtsk``, ``geom_system``).

        :return: Instance modelu s geometrickými poli, nebo ``None``, pokud záznam neexistuje.
        """
        filter_kwargs = self._get_filter_kwargs_primary_key()
        if not filter_kwargs:
            return None
        return self.model_class.objects.filter(**filter_kwargs).first()

    def _geometry_target_model(self):
        """
        Vrátí model, jehož pole ``geom_system`` je zdrojem výchozí hodnoty, když geometrický
        záznam v databázi ještě neexistuje (viz ``transform_geometries``). Výchozí implementace
        vrací ``model_class`` — mappery, kde geometrii nese jiný model (např. ``DokumentMapper``
        → ``DokumentExtraData``), musí tuto metodu přetížit stejně jako ``_get_geometry_db_record``.

        :return: Třída modelu s polem ``geom_system``.
        """
        return self.model_class

    def transform_geometries(self, mapping_dict, performed_action):
        """
        Zajistí konzistenci dvojice ``geom``/``geom_sjtsk`` podle ``geom_system``. Při insertu se odvozená
        geometrie dopočítá z hodnot v souboru; při updatu se hodnoty chybějící v souboru doplní
        z existujícího záznamu v databázi a odvozená geometrie se přepočítá.

        :param mapping_dict: Slovník mapovaných hodnot řádku; může být doplněn o přepočtenou geometrii.
        :param performed_action: Prováděná akce importu (INSERT/UPDATE/DELETE).

            :return: Vrací proměnná ``mapping_dict``.
        """
        # CSV empty cells become either ``None`` or whitespace strings.  They mean "not supplied",
        # never an instruction to persist an invalid blank coordinate-system value.
        geom_system_supplied = bool(str(mapping_dict.get("geom_system") or "").strip())
        if not geom_system_supplied:
            mapping_dict.pop("geom_system", None)
            # A blank geom_system means the row is not editing geometry at all — a full-export CSV
            # always carries the geom/geom_sjtsk headers too, so a blank cell there in that case must
            # mean "not touched", not "clear this", or every export-and-reimport would wipe geometry.
            # When geom_system IS explicitly supplied, a blank geom/geom_sjtsk still means an explicit
            # clear (see the elif branches below) — the user deliberately touched the geometry group.
            for column in ("geom", "geom_sjtsk"):
                if not str(mapping_dict.get(column) or "").strip():
                    mapping_dict.pop(column, None)
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            geom_system = str(mapping_dict.get("geom_system") or "").strip()
            if "geom_system" in mapping_dict:
                mapping_dict["geom_system"] = geom_system
            if geom_system == "4326" and mapping_dict.get("geom"):
                converted, status = transform_geom_to_sjtsk(getattr(mapping_dict["geom"], "wkt", mapping_dict["geom"]))
                if status != "OK":
                    raise ImportDataError(f"Transformace geometrie do S-JTSK selhala: {status}")
                mapping_dict["geom_sjtsk"] = converted
            elif geom_system == "5514" and mapping_dict.get("geom_sjtsk"):
                converted, status = transform_geom_to_wgs84(
                    getattr(mapping_dict["geom_sjtsk"], "wkt", mapping_dict["geom_sjtsk"])
                )
                if status != "OK":
                    raise ImportDataError(f"Transformace geometrie do WGS84 selhala: {status}")
                mapping_dict["geom"] = converted
        elif performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE:
            has_any_geometry_column = any(column in mapping_dict for column in GeometryTransformMixin.GEOMETRY_COLUMNS)
            if not has_any_geometry_column:
                return mapping_dict
            missing_geometry_column = any(
                column not in mapping_dict for column in GeometryTransformMixin.GEOMETRY_COLUMNS
            )
            geom_system_present = bool(mapping_dict.get("geom_system"))
            db_record = self._get_geometry_db_record() if (missing_geometry_column or not geom_system_present) else None
            if geom_system_present:
                geom_system = mapping_dict.get("geom_system")
            elif db_record is not None:
                geom_system = getattr(db_record, "geom_system", None)
            else:
                # No existing geometry row (e.g. Dokument without DokumentExtraData yet) — use the
                # target model's own default, matching what create_records() will persist.
                try:
                    geom_system = self._geometry_target_model()._meta.get_field("geom_system").get_default()
                except FieldDoesNotExist:
                    geom_system = None
            geom_system = str(geom_system or "")
            if geom_system == "4326":
                geom = mapping_dict["geom"] if "geom" in mapping_dict else getattr(db_record, "geom", None)
                if geom:
                    converted, ok = GeometryTransformMixin._transform_geometry(geom, transform_geom_to_sjtsk)
                    if ok:
                        mapping_dict["geom_sjtsk"] = converted
                elif "geom" in mapping_dict:
                    mapping_dict["geom_sjtsk"] = None
            elif geom_system == "5514":
                geom_sjtsk = (
                    mapping_dict["geom_sjtsk"]
                    if "geom_sjtsk" in mapping_dict
                    else getattr(db_record, "geom_sjtsk", None)
                )
                if geom_sjtsk:
                    converted, ok = GeometryTransformMixin._transform_geometry(geom_sjtsk, transform_geom_to_wgs84)
                    if ok:
                        mapping_dict["geom"] = converted
                elif "geom_sjtsk" in mapping_dict:
                    mapping_dict["geom"] = None
        return mapping_dict


class MultipleClassImportModelMapper(ImportModelMapper):
    """Základní třída pro mappery importující data do více modelů najednou."""

    foreign_key_fields = tuple()
    classes = tuple()
    lookup_fields_mapping: dict = {}
    # Zda při UPDATE a DELETE musí existovat i záznam druhé třídy (``classes[1]``).
    class_1_required = True

    @classmethod
    def _field_to_model(cls):
        """
        Sestaví mapování ``field_name -> model_class`` na základě ``cls.fields``, ``cls.foreign_key_fields``
        a ``cls.classes``. Slouží k tomu, aby typově korektní importní pole bylo zvoleno i tehdy,
        když jeden mapper pokrývá více modelů.
        """
        alias_to_model = {entry[0]: entry[1] for entry in cls.classes}
        mapping = {}
        for model_alias, field_name in tuple(cls.fields) + tuple(cls.foreign_key_fields):
            if model_alias in alias_to_model:
                mapping[field_name] = alias_to_model[model_alias]
        return mapping

    @classmethod
    def map_field(cls, field_name):
        """
        Najde správný model pro ``field_name`` napříč všemi modely mapperu a vrátí
        odpovídající importní pole. Pole z ``lookup_fields_mapping`` má přednost.

        :param field_name: Název sloupce importovaného souboru.
        :return: Instance ``BaseImportField`` nebo její podtřídy.
        """
        if field_name in cls.lookup_fields_mapping:
            return cls.lookup_fields_mapping[field_name]
        model_class = cls._field_to_model().get(field_name)
        if model_class is None:
            return BaseImportField()
        model_field_name = cls.column_to_field_mapping.get(field_name, field_name)
        try:
            import_field = cls._import_field_for_model_field(model_class, model_field_name)
        except FieldDoesNotExist:
            return BaseImportField()
        if import_field is None:
            return BaseImportField()
        return import_field

    def import_validation(self, performed_action, *args, seen_in_batch: set | None = None, **kwargs):
        """
        Ověří existenci více-modelového záznamu podle ``ident_cely`` hlavního archeologického záznamu.

        :param performed_action: Typ prováděné operace importu.
        :param args: Další poziční argumenty předané nadřazené implementaci.
        :param seen_in_batch: Množina klíčů záznamů již zpracovaných řádků dávky; pokud je předána,
            detekuje opakovaný INSERT nebo DELETE téhož ``ident_cely`` v rámci jednoho importu.
        :param kwargs: Další klíčové argumenty předané nadřazené implementaci.
        :return: Slovník filtračních podmínek pro dohledání cílového záznamu.
        :raises ImportDataIntegrityError: Vyvolá se, pokud záznam při insertu již existuje nebo při updatu či mazání chybí.
        :raises ImportDataDuplicateInBatchError: Vyvolá se, pokud týž ``ident_cely`` vkládá nebo maže už dřívější řádek dávky.
        """
        if (
            performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT
            and self.value_dict.get("ident_cely")
            and self.model_class.objects.filter(ident_cely=self.value_dict["ident_cely"]).exists()
        ):
            raise ImportDataIntegrityError(
                self._get_filter_kwargs_primary_key(), self.model_class.__name__, performed_action
            )
        elif performed_action in (
            ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
            ImportDataAdminForm.PERFORMED_ACTION_DELETE,
        ):
            if not self.model_class.objects.filter(ident_cely=self.value_dict["ident_cely"]).exists():
                raise ImportDataIntegrityError(
                    self._get_filter_kwargs_primary_key(), self.model_class.__name__, performed_action
                )
            # class_0 (self.model_class) existing does not guarantee its class_1 companion row
            # does too (e.g. an ArcheologickyZaznam whose typ_zaznamu does not match this mapper's
            # specialization) — without this check, create_records()'s classes[1][1].objects.get()
            # would raise an unguarded DoesNotExist instead of a per-row ImportDataIntegrityError.
            if self.class_1_required:
                class_1_alias, class_1_model, class_1_fk_field = self.classes[1]
                if not class_1_model.objects.filter(
                    **{"{}__ident_cely".format(class_1_fk_field): self.value_dict["ident_cely"]}
                ).exists():
                    raise ImportDataIntegrityError(
                        self._get_filter_kwargs_primary_key(), class_1_model.__name__, performed_action
                    )
        self._check_duplicate_key_in_batch(performed_action, self._get_filter_kwargs_primary_key(), seen_in_batch)
        return self._get_filter_kwargs_primary_key()

    def _get_filter_kwargs_primary_key(self):
        """
        Vrací filter kwargs primary key.

        :return: Načtená data odpovídající zadaným vstupům.
        """
        return {"ident_cely": self.value_dict.get("ident_cely")}

    def create_records(self, performed_action) -> list:
        """
        Vytvoří records. v aplikaci.

        :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ovlivňuje větvení podmínek.
        :return: Nově vytvořená hodnota připravená touto funkcí.
        """
        class_0_fields = [item for model, item in self.fields + self.foreign_key_fields if model == self.classes[0][0]]
        class_1_fields = [item for model, item in self.fields + self.foreign_key_fields if model == self.classes[1][0]]
        mapping_dict = self.map(performed_action, True)
        mapping_dict_class_0 = {field: mapping_dict.get(field) for field in class_0_fields}
        mapping_dict_class_1 = {field: mapping_dict.get(field) for field in class_1_fields}
        mapping_dict_class_0 = {
            self.map_column_name_to_field_name(field): value for field, value in mapping_dict_class_0.items()
        }
        mapping_dict_class_1 = {
            self.map_column_name_to_field_name(field): value for field, value in mapping_dict_class_1.items()
        }
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            instance_class_0 = self.classes[0][1](**mapping_dict_class_0)
            instance_class_1 = self.classes[1][1](**mapping_dict_class_1)
            setattr(instance_class_1, self.classes[1][2], instance_class_0)
            return [instance_class_0, instance_class_1]
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE:
            instance_class_0 = self.classes[0][1].objects.get(ident_cely=mapping_dict["ident_cely"])
            instance_class_1 = self.classes[1][1].objects.get(archeologicky_zaznam=instance_class_0)
            for field_name, field_value in mapping_dict_class_0.items():
                if field_name in mapping_dict:
                    setattr(instance_class_0, field_name, field_value)
            for field_name, field_value in mapping_dict_class_1.items():
                if field_name in mapping_dict:
                    setattr(instance_class_1, field_name, field_value)
            return [instance_class_0, instance_class_1]
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            instance_class_0 = self.classes[0][1].objects.get(ident_cely=mapping_dict["ident_cely"])
            instance_class_1 = self.classes[1][1].objects.get(**{self.classes[1][2]: instance_class_0})
            return [instance_class_1, instance_class_0]
        return []

    @classmethod
    def is_field_required(cls, field_name) -> bool:
        """
        Určí, zda field required.

        :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.
        :return: Vrací výsledek ověření nebo validačního pravidla.
        """
        for mapper_class_tuple in cls.classes:
            mapper_class = mapper_class_tuple[1]
            try:
                model_field = mapper_class._meta.get_field(field_name)
                return not model_field.null and not model_field.has_default()
            except FieldDoesNotExist:
                continue
        return False


@ImportModelMapper.register("heslar")
class HeslarMapper(ImportModelMapper):
    """Mapovač pro model Heslar."""

    fields = (
        "ident_cely",
        "heslo",
        "heslo_en",
        "popis",
        "popis_en",
        "zkratka",
        "razeni",
    )
    model_class = Heslar
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["nazev_heslare"] = LookupImportField(HeslarNazev, "nazev")
        return field_mapping


@ImportModelMapper.register("heslar_datace")
class HeslarDataceMapper(ImportModelMapper):
    """Mapovač pro model HeslarDatace."""

    fields = (
        "rok_od_min",
        "rok_od_max",
        "rok_do_min",
        "rok_do_max",
        "poznamka",
    )
    model_class = HeslarDatace
    primary_key = "obdobi"
    primary_key_filter_field = "obdobi__ident_cely"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["obdobi"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_OBDOBI},
            verbose_limit_choices_to=_("core.import_data_mappers.HeslarDataceMapper.obdobi.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record) -> list:
        """
        Vrátí heslářové období navázané na importovanou dataci.

        :param record: Záznam ``HeslarDatace`` po importu.
        :return: Seznam s objektem ``obdobi``, jehož identifikátor se má případně aktualizovat.
        """
        return [record.obdobi]


@ImportModelMapper.register("heslar_dokument_typ_material")
class HeslarDokumentTypMaterialMapper(ImportModelMapper):
    """Mapovač pro model HeslarDokumentTypMaterial."""

    model_class = HeslarDokumentTypMaterial
    primary_key = "id"
    primary_key_prefix = "hdtm"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument_typ"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_TYP},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.HeslarDokumentTypMaterialMapper.dokument_typ.limit_choices"
            ),
        )
        field_mapping["dokument_material"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_MATERIAL},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.HeslarDokumentTypMaterialMapper.dokument_material.limit_choices"
            ),
        )
        return field_mapping


@ImportModelMapper.register("heslar_hierarchie")
class HeslarHierarchieMapper(ImportModelMapper):
    """Mapovač pro model HeslarHierarchie."""

    fields = ("typ",)
    model_class = HeslarHierarchie
    primary_key = "id"
    primary_key_prefix = "hier"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["heslo_nadrazene"] = LookupImportField(Heslar)
        field_mapping["heslo_podrazene"] = LookupImportField(Heslar)
        return field_mapping

    @classmethod
    def validate_batch_ordering(cls, payloads: list[dict]) -> None:
        """
        Ověří, že ``heslo_nadrazene`` a ``heslo_podrazene`` každého záznamu existují v DB
        nebo v záznamech validovaných dříve ve stejné dávce (např. nové Heslar ze souboru ``heslar.csv``).

        :param payloads: Seznam slovníků odpovídající řádkům souboru ``heslar_hierarchie.csv``.
        :raises ImportDataBatchOrderingError: Vyvolá se, pokud referencovaný Heslar neexistuje
            v DB ani v záznamy dávky zpracovaných před tímto souborem.
        """
        in_batch_ident_cely: set[str] = {
            record.ident_cely
            for record in LookupImportField.get_records()
            if isinstance(record, Heslar) and getattr(record, "ident_cely", None)
        }
        for row in payloads:
            row_label = "{}/{}".format(row.get("heslo_nadrazene"), row.get("heslo_podrazene"))
            for field_name in ("heslo_nadrazene", "heslo_podrazene"):
                value = row.get(field_name)
                if is_empty_import_value(value):
                    continue
                value_str = str(value)
                if value_str in in_batch_ident_cely:
                    continue
                if not Heslar.objects.filter(ident_cely=value_str).exists():
                    raise ImportDataBatchOrderingError(row_label, value_str, field_name)

    @staticmethod
    def _get_updated_ident_cely_record_list(record: HeslarHierarchie) -> list:
        """
        Vrátí oba heslářové uzly propojené importovanou hierarchií.

        :param record: Záznam ``HeslarHierarchie`` po importu.
        :return: Seznam nadřazeného a podřazeného hesla.
        """
        return [record.heslo_nadrazene, record.heslo_podrazene]


@ImportModelMapper.register("heslar_odkazy")
class HeslarOdkazMapper(ImportModelMapper):
    """Mapovač pro model HeslarOdkaz."""

    fields = (
        "zdroj",
        "nazev_kodu",
        "kod",
        "uri",
        "scheme_uri",
        "skos_mapping_relation",
    )
    model_class = HeslarOdkaz
    primary_key = "id"
    primary_key_prefix = "hodk"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["heslo"] = LookupImportField(Heslar)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: HeslarOdkaz) -> list:
        """
        Vrátí heslo navázané na importovaný externí odkaz hesláře.

        :param record: Záznam ``HeslarOdkaz`` po importu.
        :return: Seznam s heslem, jehož metadata mohou být změnou odkazu dotčena.
        """
        return [record.heslo]


@ImportModelMapper.register("organizace")
class OrganizaceMapper(ImportModelMapper):
    """Mapovač pro model Organizace."""

    fields = (
        "ident_cely",
        "nazev",
        "nazev_en",
        "nazev_zkraceny",
        "nazev_zkraceny_en",
        "oao",
        "mesicu_do_zverejneni",
        "email",
        "telefon",
        "adresa",
        "ico",
        "zanikla",
        "cteni_dokumentu",
        "ror",
        "web",
    )
    model_class = Organizace
    require_primary_key_value = True
    EXISTENCE_QUERY_BATCH_SIZE = 1000

    @staticmethod
    def _normalize_organization_identifier(value):
        """Vrátí prázdný identifikátor organizace jako ``None``, jinak text beze změny."""
        return None if is_empty_import_value(value) else str(value)

    def __init__(self, value_dict):
        """Normalizuje explicitní prázdnou vazbu ``soucast`` před zpracováním lookup pole."""
        value_dict = dict(value_dict)
        if "soucast" in value_dict:
            value_dict["soucast"] = self._normalize_organization_identifier(value_dict["soucast"])
        super().__init__(value_dict)

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["soucast"] = LookupImportField(Organizace)
        field_mapping["typ_organizace"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_ORGANIZACE_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.OrganizaceMapper.typ_organizace.limit_choices"),
        )
        field_mapping["zverejneni_pristupnost"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PRISTUPNOST},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.OrganizaceMapper.zverejneni_pristupnost.limit_choices"
            ),
        )
        field_mapping["licence"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LICENCE},
            verbose_limit_choices_to=_("core.import_data_mappers.OrganizaceMapper.licence.limit_choices"),
        )
        return field_mapping

    @classmethod
    def validate_batch_ordering(cls, payloads: list[dict], performed_action=None) -> None:
        """
        Ověří dopředné reference a cykly na cestách dotčených změnami v dávce.

        Pro kontrolu cyklů se sestaví výsledný graf z databáze a importovaných řádků, ale
        procházejí se pouze změněné vztahy a jejich dosažitelní předci. Nesouvisející
        historický cyklus proto import neblokuje. Prázdná hodnota ``soucast`` při
        aktualizaci vztah výslovně odstraní.

        :param payloads: Seznam surových řádkových slovníků ze CSV souboru v původním pořadí.
        :param performed_action: Akce importu; při ``DELETE`` se hierarchie nemění.
        :raises ImportDataBatchOrderingError: Vyvolá se, pokud je ``soucast`` dopředná reference.
        :raises ImportDataOrganizationCycleError: Vyvolá se, pokud výsledný graf obsahuje cyklus.
        """
        normalized_ident = cls._normalize_organization_identifier
        parent_idents = set()
        for row in payloads:
            parent_ident = normalized_ident(row.get("soucast"))
            if parent_ident is not None:
                parent_idents.add(parent_ident)
        existing_parent_idents = set()
        parent_ident_list = sorted(parent_idents)
        for batch_start in range(0, len(parent_ident_list), cls.EXISTENCE_QUERY_BATCH_SIZE):
            batch = parent_ident_list[batch_start : batch_start + cls.EXISTENCE_QUERY_BATCH_SIZE]
            existing_parent_idents.update(
                Organizace.objects.filter(ident_cely__in=batch).values_list("ident_cely", flat=True)
            )

        seen: set[str] = set()
        for row in payloads:
            ident = normalized_ident(row.get("ident_cely"))
            soucast_str = normalized_ident(row.get("soucast"))
            if soucast_str is not None and soucast_str not in seen and soucast_str not in existing_parent_idents:
                raise ImportDataBatchOrderingError(ident, soucast_str, "soucast")
            if ident is not None:
                seen.add(ident)

        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            return

        if not any("soucast" in row for row in payloads):
            return

        organization_graph = dict(Organizace.objects.values_list("ident_cely", "soucast__ident_cely"))
        existing_idents = set(organization_graph)

        changed_idents: set[str] = set()
        for row in payloads:
            ident = normalized_ident(row.get("ident_cely"))
            if ident is None or "soucast" not in row:
                continue
            if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT and ident in existing_idents:
                continue
            parent_ident = normalized_ident(row.get("soucast"))
            if ident not in organization_graph or organization_graph[ident] != parent_ident:
                changed_idents.add(ident)
            organization_graph[ident] = parent_ident

        cycles = Organizace.find_cycles(organization_graph, changed_idents)
        if cycles:
            raise ImportDataOrganizationCycleError(cycles[0])

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Organizace) -> list:
        """
        Vrátí přímo importovanou organizaci jako cíl pro následné aktualizace.

        :param record: Záznam ``Organizace`` po importu.
        :return: Jednoprvkový seznam obsahující importovanou organizaci.
        """
        return [record]


@ImportModelMapper.register("osoby")
class OsobaMapper(ImportModelMapper):
    """Mapovač pro model Osoba."""

    fields = (
        "ident_cely",
        "vypis_cely",
        "vypis",
        "jmeno",
        "prijmeni",
        "rodne_prijmeni",
        "rok_narozeni",
        "rok_umrti",
        "orcid",
        "wikidata",
    )
    model_class = Osoba
    require_primary_key_value = True


@ImportModelMapper.register("projekty")
class ProjektMapper(ImportModelMapper, GeometryTransformMixin):
    """Mapovač pro model Projekt."""

    fields = (
        "ident_cely",
        "stav",
        "lokalizace",
        "parcelni_cislo",
        "geom",
        "geom_system",
        "geom_sjtsk",
        "podnet",
        "planovane_zahajeni",
        "uzivatelske_oznaceni",
        "oznaceni_stavby",
        "kulturni_pamatka_cislo",
        "kulturni_pamatka_popis",
        "datum_zahajeni",
        "datum_ukonceni",
        "termin_odevzdani_nz",
    )
    model_class = Projekt
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["typ_projektu"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PROJEKT_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.ProjektMapper.typ_projektu.limit_choices"),
        )
        field_mapping["hlavni_katastr"] = RuianLookupImportField(RuianKatastr, "kod")
        field_mapping["vedouci_projektu"] = LookupImportField(Osoba)
        field_mapping["organizace"] = LookupImportField(Organizace)
        field_mapping["kulturni_pamatka"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PAMATKOVA_OCHRANA},
            verbose_limit_choices_to=_("core.import_data_mappers.ProjektMapper.kulturni_pamatka.limit_choices"),
        )
        return field_mapping

    def map(self, performed_action, instance_values=False, serialize=False, include_primary_key=False) -> dict:
        """
               Provádí operaci map.

               :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
               :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
               :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
               :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        mapping_dict = super().map(performed_action, instance_values, serialize, include_primary_key)
        return self.transform_geometries(mapping_dict, performed_action)

    @staticmethod
    def get_record_history(record: Projekt):
        """
        Vrátí projekt jako cíl pro zápis historie.

        :param record: Importovaný záznam ``Projekt``.
        :return: Přímo předaný projekt.
        """
        return record


@ImportModelMapper.register("projekty_katastry")
class ProjektKatastrMapper(ImportModelMapper):
    """Mapovač pro model ProjektKatastr."""

    model_class = ProjektKatastr
    primary_key = ("projekt", "katastr")
    allow_update = False
    primary_key_filter_field = ("projekt__ident_cely", "katastr__kod")
    primary_key_prefix = (None, "ruian")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["projekt"] = LookupImportField(Projekt)
        field_mapping["katastr"] = RuianLookupImportField(RuianKatastr, "kod")
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: ProjektKatastr) -> list:
        """
        Vrátí projekt navázaný na importovanou vazbu ke katastru.

        :param record: Záznam ``ProjektKatastr`` po importu.
        :return: Seznam s projektem, jehož identifikátor je potřeba zohlednit.
        """
        return [record.projekt]

    @staticmethod
    def get_record_history(record: ProjektKatastr):
        """
        Vrátí projekt související s importovanou vazbou na katastr.

        :param record: Záznam ``ProjektKatastr`` po importu.
        :return: Projekt, do jehož historie má být změna propsána.
        """
        return record.projekt


@ImportModelMapper.register("projekty_oznamovatele")
class ProjektOznamovatelMapper(ImportModelMapper):
    """Mapovač pro model Oznamovatel."""

    fields = ("oznamovatel", "odpovedna_osoba", "adresa", "telefon", "email", "poznamka")
    model_class = Oznamovatel
    primary_key = "projekt"
    primary_key_filter_field = "projekt__ident_cely"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["projekt"] = LookupImportField(Projekt)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Oznamovatel) -> list:
        """
        Vrátí projekt, k němuž patří importovaný oznamovatel.

        :param record: Záznam ``Oznamovatel`` po importu.
        :return: Seznam s navázaným projektem.
        """
        return [record.projekt]

    @staticmethod
    def get_record_history(record: Oznamovatel):
        """
        Vrátí projekt jako cíl pro historii změn oznamovatele.

        :param record: Záznam ``Oznamovatel`` po importu.
        :return: Projekt, k němuž se oznamovatel vztahuje.
        """
        return record.projekt


@ImportModelMapper.register("samostatne_nalezy")
class SamostatnyNalezMapper(ImportModelMapper, GeometryTransformMixin):
    """Mapovač pro model SamostatnyNalez."""

    fields = (
        "ident_cely",
        "igsn",
        "stav",
        "evidencni_cislo",
        "lokalizace",
        "geom_system",
        "geom",
        "geom_sjtsk",
        "hloubka",
        "datum_nalezu",
        "predano",
        "presna_datace",
        "pocet",
        "poznamka",
    )
    model_class = SamostatnyNalez
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["projekt"] = LookupImportField(Projekt)
        field_mapping["pristupnost"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PRISTUPNOST},
            verbose_limit_choices_to=_("core.import_data_mappers.SamostatnyNalezMapper.pristupnost.limit_choices"),
        )
        field_mapping["katastr"] = RuianLookupImportField(RuianKatastr, "kod")
        field_mapping["okolnosti"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_NALEZOVE_OKOLNOSTI},
            verbose_limit_choices_to=_("core.import_data_mappers.SamostatnyNalezMapper.okolnosti.limit_choices"),
        )
        field_mapping["nalezce"] = LookupImportField(Osoba)
        field_mapping["predano_organizace"] = LookupImportField(Organizace)
        field_mapping["obdobi"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_OBDOBI},
            verbose_limit_choices_to=_("core.import_data_mappers.SamostatnyNalezMapper.obdobi.limit_choices"),
        )
        field_mapping["druh_nalezu"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PREDMET_DRUH},
            verbose_limit_choices_to=_("core.import_data_mappers.SamostatnyNalezMapper.druh_nalezu.limit_choices"),
        )
        field_mapping["specifikace"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PREDMET_SPECIFIKACE},
            verbose_limit_choices_to=_("core.import_data_mappers.SamostatnyNalezMapper.specifikace.limit_choices"),
        )
        return field_mapping

    def map(self, performed_action, instance_values=False, serialize=False, include_primary_key=False) -> dict:
        """
               Provádí operaci map.

               :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
               :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
               :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
               :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        mapping_dict = super().map(performed_action, instance_values, serialize, include_primary_key)
        return self.transform_geometries(mapping_dict, performed_action)

    @staticmethod
    def _get_updated_ident_cely_record_list(record: SamostatnyNalez) -> list:
        """
        Vrátí samostatný nález a jeho projekt pro návaznou aktualizaci identifikátorů.

        :param record: Záznam ``SamostatnyNalez`` po importu.
        :return: Seznam obsahující nález a případně jeho projekt.
        """
        return [record, record.projekt]

    @staticmethod
    def get_record_history(record: SamostatnyNalez):
        """
        Vrátí samostatný nález jako cíl pro historii změn.

        :param record: Záznam ``SamostatnyNalez`` po importu.
        :return: Přímo předaný nález.
        """
        return record


def _delete_dokument_cast(cast: DokumentCast, fedora_transaction) -> None:
    """
    Smaže část dokumentu s transakcí importu.

    Neidentifikovaná akce části se maže s potlačeným signálem, který by jinak po commitu zapsal metadata dokumentu
    mimo fáze importu.

    :param cast: Mazaná část dokumentu.
    :param fedora_transaction: Transakce Fedory pro mazání, do níž se zaznamenají navázané záznamy.
    """
    if hasattr(cast, "neident_akce"):
        cast.neident_akce.suppress_signal = True
        cast.neident_akce.delete()
    cast.active_transaction = fedora_transaction
    cast.delete()


class ArcheologickyZaznamDeletionMixin:
    """Mixin pro mappery akcí a lokalit, který před smazáním archeologického záznamu smaže navázané záznamy."""

    @staticmethod
    def before_record_delete(record, fedora_transaction):
        """
        Smaže záznamy navázané na archeologický záznam s transakcí importu, stejně jako mazání v aplikaci.

        Maže dokumentační jednotky, externí odkazy a části dokumentů; samotné dokumenty zůstávají.

        Kaskádně mazané záznamy nemají transakci Fedory, kterou jejich signály potřebují. Signál dokumentační
        jednotky by navíc hledal vazbu komponent, kterou už smazal signál archeologického záznamu. Metadata
        mazaného archeologického záznamu se neaktualizují.

        :param record: Mazaný ``ArcheologickyZaznam``, ``Akce`` nebo ``Lokalita``; navázané záznamy se mažou
            jen u archeologického záznamu.
        :param fedora_transaction: Transakce Fedory pro mazání, do níž se zaznamenají navázané záznamy.
        """
        if not isinstance(record, ArcheologickyZaznam):
            return
        for related in (*record.dokumentacni_jednotky_akce.all(), *record.externi_odkazy.all()):
            related.suppress_signal_arch_z = True
            related.active_transaction = fedora_transaction
            related.delete()
        for cast in record.casti_dokumentu.all():
            cast.suppress_signal_arch_z = True
            _delete_dokument_cast(cast, fedora_transaction)


@ImportModelMapper.register("az_akce")
class ArcheologickyZaznamAkceMapper(ArcheologickyZaznamDeletionMixin, MultipleClassImportModelMapper):
    """Mapovač pro modely ArcheologickyZaznam a Akce."""

    fields = (
        ("archeologicky_zaznam", "ident_cely"),
        ("archeologicky_zaznam", "stav"),
        ("akce", "typ"),
        ("akce", "projekt"),
        ("archeologicky_zaznam", "pristupnost"),
        ("archeologicky_zaznam", "hlavni_katastr"),
        ("archeologicky_zaznam", "uzivatelske_oznaceni"),
        ("akce", "lokalizace_okolnosti"),
        ("akce", "je_nz"),
        ("akce", "odlozena_nz"),
        ("akce", "hlavni_vedouci"),
        ("akce", "organizace"),
        ("akce", "specifikace_data"),
        ("akce", "datum_zahajeni"),
        ("akce", "datum_ukonceni"),
        ("akce", "hlavni_typ"),
        ("akce", "vedlejsi_typ"),
        ("akce", "ulozeni_nalezu"),
        ("akce", "ulozeni_dokumentace"),
        ("akce", "souhrn_upresneni"),
    )
    foreign_key_fields = (
        ("akce", "projekt"),
        ("archeologicky_zaznam", "pristupnost"),
        ("archeologicky_zaznam", "hlavni_katastr"),
        ("akce", "hlavni_vedouci"),
        ("akce", "organizace"),
        ("akce", "specifikace_data"),
        ("akce", "hlavni_typ"),
        ("akce", "vedlejsi_typ"),
    )
    lookup_fields_mapping = {
        "projekt": LookupImportField(Projekt),
        "pristupnost": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PRISTUPNOST},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.ArcheologickyZaznamAkceMapper.pristupnost.limit_choices"
            ),
        ),
        "hlavni_katastr": RuianLookupImportField(RuianKatastr, "kod"),
        "hlavni_vedouci": LookupImportField(Osoba),
        "organizace": LookupImportField(Organizace),
        "specifikace_data": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DATUM_SPECIFIKACE},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.ArcheologickyZaznamAkceMapper.specifikace_data.limit_choices"
            ),
        ),
        "hlavni_typ": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_AKCE_TYP},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.ArcheologickyZaznamAkceMapper.hlavni_typ.limit_choices"
            ),
        ),
        "vedlejsi_typ": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_AKCE_TYP},
            verbose_limit_choices_to=_(
                "core.import_data_mappers.ArcheologickyZaznamAkceMapper.vedlejsi_typ.limit_choices"
            ),
        ),
    }
    model_class = ArcheologickyZaznam
    classes = (
        ("archeologicky_zaznam", ArcheologickyZaznam),
        ("akce", Akce, "archeologicky_zaznam"),
    )
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = {}
        for __, item in cls.fields:
            field_mapping[item] = cls.map_field(item)
        field_mapping = field_mapping | cls.lookup_fields_mapping
        return field_mapping

    def import_validation(self, performed_action, *args, **kwargs):
        """
        Ověří existenci archeologického záznamu a konzistenci typu akce s projektem.

        :param performed_action: Typ prováděné operace importu.
        :param args: Další poziční argumenty předané nadřazené implementaci.
        :param kwargs: Další klíčové argumenty předané nadřazené implementaci.
        :return: Slovník filtračních podmínek pro dohledání cílového záznamu.
        :raises ImportDataError: Vyvolá se, pokud ``typ`` a ``projekt`` porušují ``akce_typ_check``.
        """
        typ = self.value_dict.get("typ")
        projekt_value = self.value_dict.get("projekt")
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE and (
            "typ" not in self.value_dict or "projekt" not in self.value_dict
        ):
            # Partial UPDATE omits typ/projekt: merge the omitted field from the existing Akce
            # instead of treating its absence as an explicit NULL.
            filter_kwargs = self._get_filter_kwargs_primary_key()
            existing_akce = (
                Akce.objects.filter(**{f"archeologicky_zaznam__{k}": v for k, v in filter_kwargs.items()}).first()
                if filter_kwargs
                else None
            )
            if existing_akce is not None:
                if "typ" not in self.value_dict:
                    typ = existing_akce.typ
                if "projekt" not in self.value_dict:
                    projekt_value = existing_akce.projekt_id
        projekt_is_null = is_empty_import_value(projekt_value)
        if typ == Akce.TYP_AKCE_SAMOSTATNA and not projekt_is_null:
            raise ImportDataError(_("core_admin.ImportDataError.message.akce_typ_check.typ_n_requires_empty_projekt"))
        if typ == Akce.TYP_AKCE_PROJEKTOVA and projekt_is_null:
            raise ImportDataError(_("core_admin.ImportDataError.message.akce_typ_check.typ_r_requires_filled_projekt"))
        if not is_empty_import_value(typ) and typ not in (Akce.TYP_AKCE_SAMOSTATNA, Akce.TYP_AKCE_PROJEKTOVA):
            raise ImportDataError(
                format_message(gettext_noop("core_admin.ImportDataError.message.akce_typ_check.invalid_typ"), typ=typ)
            )
        return super().import_validation(performed_action, *args, **kwargs)

    @classmethod
    def record_postprocessing(cls, record, performed_action, fedora_transaction):
        """
        Provádí operaci record postprocessing.

        :param record: Parametr ``record`` předává se do volání ``isinstance()``, ``record_postprocessing()``, pracuje se s atributy ``typ_zaznamu``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param performed_action: Parametr ``performed_action`` předává se do volání ``record_postprocessing()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param fedora_transaction: Parametr ``fedora_transaction`` předává se do volání ``record_postprocessing()``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``record_postprocessing()``.
        """
        if isinstance(record, ArcheologickyZaznam) and performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            record.typ_zaznamu = ArcheologickyZaznam.TYP_ZAZNAMU_AKCE
        return super().record_postprocessing(record, performed_action, fedora_transaction)

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Akce | ArcheologickyZaznam) -> list:
        """
        Vrátí archeologický záznam a projekt dotčené akce podle typu importovaného objektu.

        :param record: Záznam ``Akce`` nebo ``ArcheologickyZaznam`` po importu.
        :return: Seznam souvisejícího archeologického záznamu a projektu.
        """
        if isinstance(record, ArcheologickyZaznam):
            # Při DELETE je navázaná Akce smazána dříve než ArcheologickyZaznam,
            # reverzní vazba proto už nemusí existovat.
            akce = getattr(record, "akce", None)
            projekt = akce.projekt if akce else None
            return [record, projekt] if projekt is not None else [record]
        elif isinstance(record, Akce):
            return [record.archeologicky_zaznam, record.projekt]

    @staticmethod
    def get_record_history(record: Akce | ArcheologickyZaznam):
        """
        Vrátí archeologický záznam, do jehož historie se změna akce zapisuje.

        :param record: Záznam ``Akce`` nebo ``ArcheologickyZaznam`` po importu.
        :return: Archeologický záznam odpovídající importované akci.
        """
        if isinstance(record, ArcheologickyZaznam):
            return record
        elif isinstance(record, Akce):
            return record.archeologicky_zaznam


@ImportModelMapper.register("az_lokality")
class LokalitaMapper(ArcheologickyZaznamDeletionMixin, MultipleClassImportModelMapper):
    """Mapovač pro modely ArcheologickyZaznam a Lokalita."""

    fields = (
        ("archeologicky_zaznam", "ident_cely"),
        ("lokalita", "igsn"),
        ("archeologicky_zaznam", "stav"),
        ("archeologicky_zaznam", "pristupnost"),
        ("archeologicky_zaznam", "hlavni_katastr"),
        ("lokalita", "nazev"),
        ("archeologicky_zaznam", "uzivatelske_oznaceni"),
        ("lokalita", "typ_lokality"),
        ("lokalita", "druh"),
        ("lokalita", "zachovalost"),
        ("lokalita", "jistota"),
        ("lokalita", "popis"),
        ("lokalita", "poznamka"),
    )
    foreign_key_fields = (
        ("archeologicky_zaznam", "pristupnost"),
        ("archeologicky_zaznam", "hlavni_katastr"),
        ("lokalita", "typ_lokality"),
        ("lokalita", "druh"),
        ("lokalita", "zachovalost"),
        ("lokalita", "jistota"),
    )
    lookup_fields_mapping = {
        "pristupnost": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PRISTUPNOST},
            verbose_limit_choices_to=_("core.import_data_mappers.LokalitaMapper.pristupnost.limit_choices"),
        ),
        "hlavni_katastr": RuianLookupImportField(RuianKatastr, "kod"),
        "typ_lokality": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LOKALITA_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.LokalitaMapper.typ_lokality.limit_choices"),
        ),
        "druh": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LOKALITA_DRUH},
            verbose_limit_choices_to=_("core.import_data_mappers.LokalitaMapper.druh.limit_choices"),
        ),
        "zachovalost": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_STAV_DOCHOVANI},
            verbose_limit_choices_to=_("core.import_data_mappers.LokalitaMapper.zachovalost.limit_choices"),
        ),
        "jistota": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_JISTOTA_URCENI},
            verbose_limit_choices_to=_("core.import_data_mappers.LokalitaMapper.jistota.limit_choices"),
        ),
    }
    model_class = ArcheologickyZaznam
    classes = (
        ("archeologicky_zaznam", ArcheologickyZaznam),
        ("lokalita", Lokalita, "archeologicky_zaznam"),
    )
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = {}
        for __, item in cls.fields:
            field_mapping[item] = cls.map_field(item)
        field_mapping = field_mapping | cls.lookup_fields_mapping
        return field_mapping

    @classmethod
    def record_postprocessing(cls, record, performed_action, fedora_transaction):
        """
        Provádí operaci record postprocessing.

        :param record: Parametr ``record`` předává se do volání ``isinstance()``, ``record_postprocessing()``, pracuje se s atributy ``typ_zaznamu``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param performed_action: Parametr ``performed_action`` předává se do volání ``record_postprocessing()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param fedora_transaction: Parametr ``fedora_transaction`` předává se do volání ``record_postprocessing()``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``record_postprocessing()``.
        """
        if isinstance(record, ArcheologickyZaznam) and performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            record.typ_zaznamu = ArcheologickyZaznam.TYP_ZAZNAMU_LOKALITA
        return super().record_postprocessing(record, performed_action, fedora_transaction)

    @staticmethod
    def get_record_history(record: ArcheologickyZaznam | Lokalita):
        """
        Vrátí archeologický záznam navázaný na lokalitu.

        :param record: Záznam ``Lokalita`` nebo přímo ``ArcheologickyZaznam`` po importu.
        :return: Archeologický záznam, ke kterému se historie váže.
        """
        if isinstance(record, Lokalita):
            return record.archeologicky_zaznam
        else:
            return record


@ImportModelMapper.register("az_akce_vedouci")
class AkceVedouciMapper(ImportModelMapper):
    """Mapovač pro model AkceVedouci."""

    model_class = AkceVedouci
    primary_key = "id"
    primary_key_prefix = "vedo"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["akce"] = LookupImportField(Akce, "archeologicky_zaznam__ident_cely")
        field_mapping["vedouci"] = LookupImportField(Osoba)
        field_mapping["organizace"] = LookupImportField(Organizace)
        return field_mapping

    @staticmethod
    def get_record_history(record: AkceVedouci):
        """
        Vrátí archeologický záznam akce, k níž je vedoucí navázán.

        :param record: Záznam ``AkceVedouci`` po importu.
        :return: Archeologický záznam nadřazené akce.
        """
        return record.akce.archeologicky_zaznam

    @staticmethod
    def _get_updated_ident_cely_record_list(record: AkceVedouci) -> list:
        """
        Vrátí archeologický záznam dotčený změnou vedoucího akce.

        :param record: Záznam ``AkceVedouci`` po importu.
        :return: Seznam s archeologickým záznamem navázané akce.
        """
        return [record.akce.archeologicky_zaznam]


@ImportModelMapper.register("az_katastry")
class ArcheologickyZaznamKatastrMapper(ImportModelMapper):
    """Mapovač pro model ArcheologickyZaznamKatastr."""

    model_class = ArcheologickyZaznamKatastr
    primary_key = ("archeologicky_zaznam", "katastr")
    allow_update = False
    primary_key_filter_field = ("archeologicky_zaznam__ident_cely", "katastr__kod")
    primary_key_prefix = (None, "ruian")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["archeologicky_zaznam"] = LookupImportField(ArcheologickyZaznam)
        field_mapping["katastr"] = RuianLookupImportField(RuianKatastr, "kod")
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: ArcheologickyZaznamKatastr) -> list:
        """
        Vrátí archeologický záznam propojený s importovanou vazbou na katastr.

        :param record: Záznam ``ArcheologickyZaznamKatastr`` po importu.
        :return: Seznam s navázaným archeologickým záznamem.
        """
        return [record.archeologicky_zaznam]

    @staticmethod
    def get_record_history(record: ArcheologickyZaznamKatastr):
        """
        Vrátí archeologický záznam jako cíl pro historii vazby na katastr.

        :param record: Záznam ``ArcheologickyZaznamKatastr`` po importu.
        :return: Navázaný archeologický záznam.
        """
        return record.archeologicky_zaznam


@ImportModelMapper.register("az_pian")
class PianMapper(ImportModelMapper, GeometryTransformMixin):
    """Mapovač pro model Pian."""

    fields = ("ident_cely", "stav", "geom_system", "geom", "geom_sjtsk")
    model_class = Pian
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["typ"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PIAN_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.PianMapper.typ.limit_choices"),
        )
        field_mapping["presnost"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PIAN_PRESNOST},
            verbose_limit_choices_to=_("core.import_data_mappers.PianMapper.presnost.limit_choices"),
        )
        field_mapping["zm10"] = LookupImportField(Kladyzm, "cislo")
        field_mapping["zm50"] = LookupImportField(Kladyzm, "cislo")
        return field_mapping

    def map(self, performed_action, instance_values=False, serialize=False, include_primary_key=False) -> dict:
        """
               Provádí operaci map.

               :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
               :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
               :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
               :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        mapping_dict = super().map(performed_action, instance_values, serialize, include_primary_key)
        return self.transform_geometries(mapping_dict, performed_action)

    def _derived_columns(self) -> set:
        """
        Vrátí sloupec geometrie v druhém systému, než určuje ``geom_system``; dopočte ho ``transform_geometries``.

        :return: Množina s názvem odvozeného sloupce, prázdná pro chybějící nebo neznámý ``geom_system``.
        """
        geom_system = str(self.value_dict.get("geom_system") or "").strip()
        return {"4326": {"geom_sjtsk"}, "5514": {"geom"}}.get(geom_system, set())

    @staticmethod
    def get_record_history(record: Pian):
        """
        Vrátí přímo importovaný PIAN jako cíl pro historii.

        :param record: Záznam ``Pian`` po importu.
        :return: Přímo předaný záznam ``Pian``.
        """
        return record


@ImportModelMapper.register("az_dokumentacni_jednotky")
class DokumentacniJednotkaMapper(ImportModelMapper):
    """Mapovač pro model DokumentacniJednotka."""

    fields = ("ident_cely", "negativni_jednotka", "nazev")
    model_class = DokumentacniJednotka
    require_primary_key_value = True
    komponenty_vazba = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["archeologicky_zaznam"] = LookupImportField(ArcheologickyZaznam)
        field_mapping["pian"] = LookupImportField(Pian)
        field_mapping["typ"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DJ_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentacniJednotkaMapper.typ.limit_choices"),
        )
        return field_mapping

    @classmethod
    def record_postprocessing(cls, record, performed_action, fedora_transaction):
        """
        Provádí operaci record postprocessing.

        :param record: Parametr ``record`` předává se do volání ``vytvor_pian()``, pracuje se s atributy ``archeologicky_zaznam``, ``pian``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``record_postprocessing``.
        :param fedora_transaction: Parametr ``fedora_transaction`` předává se do volání ``vytvor_pian()``.

            :return: Vrací proměnná ``record``.
        """
        record: DokumentacniJednotka
        if record.typ.id == TYP_DJ_KATASTR:
            if pian := record.archeologicky_zaznam.hlavni_katastr.pian:
                record.pian = pian
            else:
                record.pian = vytvor_pian(record.archeologicky_zaznam.hlavni_katastr, fedora_transaction)
        return record

    @staticmethod
    def _get_updated_ident_cely_record_list(record: DokumentacniJednotka) -> list:
        """
        Vrátí archeologický záznam navázaný na dokumentační jednotku.

        :param record: Záznam ``DokumentacniJednotka`` po importu.
        :return: Seznam s nadřazeným archeologickým záznamem.
        """
        return [record.archeologicky_zaznam]

    @staticmethod
    def get_record_history(record: DokumentacniJednotka):
        """
        Vrátí archeologický záznam jako cíl pro historii dokumentační jednotky.

        :param record: Záznam ``DokumentacniJednotka`` po importu.
        :return: Archeologický záznam navázaný na dokumentační jednotku.
        """
        return record.archeologicky_zaznam


@ImportModelMapper.register("az_adb")
class AdbMapper(ImportModelMapper):
    """Mapovač pro model Adb."""

    fields = (
        "ident_cely",
        "uzivatelske_oznaceni_sondy",
        "trat",
        "cislo_popisne",
        "parcelni_cislo",
        "stratigraficke_jednotky",
        "rok_popisu",
        "rok_revize",
        "poznamka",
    )
    model_class = Adb
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokumentacni_jednotka"] = LookupImportField(DokumentacniJednotka)
        field_mapping["typ_sondy"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_ADB_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.AdbMapper.typ_sondy.limit_choices"),
        )
        field_mapping["podnet"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_ADB_PODNET},
            verbose_limit_choices_to=_("core.import_data_mappers.AdbMapper.podnet.limit_choices"),
        )
        field_mapping["autor_popisu"] = LookupImportField(Osoba)
        field_mapping["autor_revize"] = LookupImportField(Osoba)
        field_mapping["sm5"] = LookupImportField(Kladysm5, "mapno")
        return field_mapping

    def import_validation(self, performed_action, *args, seen_in_batch: set | None = None, **kwargs):
        """
        Ověří existenci záznamu a při UPDATE přesun ADB na jinou dokumentační jednotku.

        Cílová dokumentační jednotka nesmí mít ADB v databázi ani být cílem přesunu jiného řádku dávky.

        :param performed_action: Požadovaná importní akce.
        :param seen_in_batch: Množina klíčů již zpracovaných řádků dávky; ukládají se do ní cílové
            dokumentační jednotky přesunů ve tvaru ``("dokumentacni_jednotka", ident_cely)``.
        :param args: Další poziční argumenty předané bázové validaci.
        :param kwargs: Další pojmenované argumenty předané bázové validaci.
        :return: Slovník s podmínkou pro dohledání záznamu z bázové validace.
        :raises ImportDataError: Vyvolá se, pokud cílová dokumentační jednotka přesunu už ADB má.
        """
        filter_kwargs = super().import_validation(performed_action, *args, seen_in_batch=seen_in_batch, **kwargs)
        target = self.value_dict.get("dokumentacni_jednotka")
        if performed_action != ImportDataAdminForm.PERFORMED_ACTION_UPDATE or not filter_kwargs or target is None:
            return filter_kwargs
        target = str(target).strip()
        current = (
            Adb.objects.filter(**filter_kwargs).values_list("dokumentacni_jednotka__ident_cely", flat=True).first()
        )
        if current is None or target == current:
            return filter_kwargs
        batch_key = ("dokumentacni_jednotka", target)
        if Adb.objects.filter(dokumentacni_jednotka__ident_cely=target).exists() or (
            seen_in_batch is not None and batch_key in seen_in_batch
        ):
            raise ImportDataMessageError(
                gettext_noop("core_admin.ImportDataError.message.adb.target_dokumentacni_jednotka_has_adb"),
                target=target,
            )
        if seen_in_batch is not None:
            seen_in_batch.add(batch_key)
        return filter_kwargs

    def validate_model_records(self, records, performed_action, batch_state: dict) -> None:
        """
        Ověří záznamy řádku; přesouvaný ADB ověří pod jeho původní dokumentační jednotkou.

        Dokumentační jednotka je primární klíč ADB. Po přiřazení cílové jednotky by kontrola unikátnosti
        nevyloučila původní řádek ADB a jeho ``ident_cely`` by hlásila jako duplicitní. Po dobu bázové
        validace se proto přesouvanému ADB vrátí původní jednotka a poté znovu cílová. Zda cílová jednotka
        nemá ADB, ověřuje ``import_validation``.

        :param records: Instance modelů vrácené ``create_records`` pro tento řádek.
        :param performed_action: Typ prováděné operace importu.
        :param batch_state: Stav sdílený řádky dávky, viz ``ImportModelMapper.validate_model_records``.
        :raises ImportDataError: Vyvolá se, pokud záznam porušuje pravidlo modelu nebo opakuje unikátní hodnotu.
        """
        moved = []
        for record in records:
            initial_dj = getattr(record, "initial_dokumentacni_jednotka", None) if isinstance(record, Adb) else None
            if initial_dj is not None and record.dokumentacni_jednotka_id != initial_dj.pk:
                moved.append((record, record.dokumentacni_jednotka))
                record.dokumentacni_jednotka = initial_dj
        try:
            super().validate_model_records(records, performed_action, batch_state)
        finally:
            for record, target_dj in moved:
                record.dokumentacni_jednotka = target_dj

    @classmethod
    def record_postprocessing(cls, record: Adb, performed_action, fedora_transaction):
        """
        Při UPDATE se změnou dokumentační jednotky přesune ADB i jeho výškové body na novou jednotku.

        Dokumentační jednotka je primární klíč ADB, takže ``save()`` by místo přesunu vložil nový řádek.
        Klíč se proto změní hromadnou aktualizací (ADB i ``VyskovyBod.adb``) a ``save()`` pak aktualizuje
        přesunutý řádek. Původní archeologický záznam se uloží do ``previous_archeologicky_zaznam``.

        :param record: Importovaný záznam ``Adb`` načtený z databáze a doplněný hodnotami z importu.
        :param performed_action: Typ prováděné operace importu.
        :param fedora_transaction: Transakce Fedory datové fáze (nepoužívá se).
        :return: Záznam ``record``.
        """
        previous_dj = getattr(record, "initial_dokumentacni_jednotka", None)
        if (
            performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE
            and previous_dj is not None
            and record.dokumentacni_jednotka_id != previous_dj.pk
        ):
            Adb.objects.filter(pk=previous_dj.pk).update(dokumentacni_jednotka=record.dokumentacni_jednotka)
            VyskovyBod.objects.filter(adb_id=previous_dj.pk).update(adb=record)
            record.previous_archeologicky_zaznam = previous_dj.archeologicky_zaznam
        return record

    @staticmethod
    def get_related_update_targets(record: Adb) -> list:
        """
        Vrátí původní archeologický záznam přesunutého ADB, jinak prázdný seznam.

        :param record: Záznam ``Adb`` po ``record_postprocessing``.
        :return: Seznam s původním archeologickým záznamem, pokud se ADB přesunul na jiný záznam.
        """
        previous_az = getattr(record, "previous_archeologicky_zaznam", None)
        if previous_az is None or previous_az.pk == record.dokumentacni_jednotka.archeologicky_zaznam_id:
            return []
        return [previous_az]

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Adb) -> list:
        """
        Vrátí ADB záznam a jeho nadřazený archeologický záznam pro aktualizaci identifikátorů.

        :param record: Záznam ``Adb`` po importu.
        :return: Seznam obsahující ADB záznam a archeologický záznam dokumentační jednotky.
        """
        return [record, record.dokumentacni_jednotka.archeologicky_zaznam]

    @staticmethod
    def get_record_history(record: Adb):
        """
        Vrátí archeologický záznam nadřazený importovanému ADB záznamu.

        :param record: Záznam ``Adb`` po importu.
        :return: Archeologický záznam propojený přes dokumentační jednotku.
        """
        return record.dokumentacni_jednotka.archeologicky_zaznam


@ImportModelMapper.register("az_adb_vyskove_body")
class AdbVyskovyBod(ImportModelMapper):
    """Mapovač pro model VyskovyBod."""

    fields = ("ident_cely", "geom")
    model_class = VyskovyBod
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["adb"] = LookupImportField(Adb)
        field_mapping["typ"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_VYSKOVY_BOD_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.AdbVyskovyBod.typ.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: VyskovyBod) -> list:
        """
        Vrátí výškový bod nepřímo přes ADB záznam a jeho archeologický kontext.

        :param record: Záznam ``VyskovyBod`` po importu.
        :return: Seznam s ADB záznamem a nadřazeným archeologickým záznamem.
        """
        return [record.adb, record.adb.dokumentacni_jednotka.archeologicky_zaznam]

    @staticmethod
    def get_record_history(record: VyskovyBod):
        """
        Vrátí archeologický záznam navázaný na importovaný výškový bod.

        :param record: Záznam ``VyskovyBod`` po importu.
        :return: Archeologický záznam dostupný přes navázaný ADB záznam.
        """
        return record.adb.dokumentacni_jednotka.archeologicky_zaznam


@ImportModelMapper.register("dokumenty_lety")
class DokumentLetMapper(ImportModelMapper):
    """Mapovač pro model Let."""

    fields = (
        "ident_cely",
        "uzivatelske_oznaceni",
        "datum",
        "hodina_zacatek",
        "hodina_konec",
        "fotoaparat",
        "pilot",
        "typ_letounu",
        "ucel_letu",
    )
    model_class = Let

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["letiste_start"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LETISTE},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentLetMapper.letiste_start.limit_choices"),
        )
        field_mapping["letiste_cil"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LETISTE},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentLetMapper.letiste_cil.limit_choices"),
        )
        field_mapping["pozorovatel"] = LookupImportField(Osoba)
        field_mapping["organizace"] = LookupImportField(Organizace)
        field_mapping["pocasi"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_POCASI},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentLetMapper.pocasi.limit_choices"),
        )
        field_mapping["dohlednost"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOHLEDNOST},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentLetMapper.dohlednost.limit_choices"),
        )
        return field_mapping


@ImportModelMapper.register("dokumenty")
class DokumentMapper(MultipleClassImportModelMapper, GeometryTransformMixin):
    """Mapovač pro modely Dokument a DokumentExtraData."""

    # DokumentExtraData je volitelná; create_records ji při UPDATE podle potřeby založí a DELETE se bez ní obejde.
    class_1_required = False

    fields = (
        ("dokument", "ident_cely"),
        ("dokument", "doi"),
        ("dokument", "stav"),
        ("dokument", "rok_vzniku"),
        ("dokument", "datum_zverejneni"),
        ("dokument", "oznaceni_originalu"),
        ("dokument", "popis"),
        ("dokument", "poznamka"),
        ("dokument_extra_data", "cislo_objektu"),
        ("dokument_extra_data", "meritko"),
        ("dokument_extra_data", "vyska"),
        ("dokument_extra_data", "sirka"),
        ("dokument_extra_data", "pocet_variant_originalu"),
        ("dokument_extra_data", "odkaz"),
        ("dokument_extra_data", "datum_vzniku"),
        ("dokument_extra_data", "udalost"),
        ("dokument_extra_data", "region"),
        ("dokument_extra_data", "rok_od"),
        ("dokument_extra_data", "rok_do"),
        ("dokument_extra_data", "duveryhodnost"),
        ("dokument_extra_data", "geom_system"),
        ("dokument_extra_data", "geom"),
        ("dokument_extra_data", "geom_sjtsk"),
    )
    foreign_key_fields = (
        ("dokument", "let"),
        ("dokument", "typ_dokumentu"),
        ("dokument", "material_originalu"),
        ("dokument", "rada"),
        ("dokument", "organizace"),
        ("dokument", "pristupnost"),
        ("dokument", "ulozeni_originalu"),
        ("dokument", "licence"),
        ("dokument_extra_data", "format"),
        ("dokument_extra_data", "zachovalost"),
        ("dokument_extra_data", "nahrada"),
        ("dokument_extra_data", "udalost_typ"),
        ("dokument_extra_data", "zeme"),
    )
    column_to_field_mapping = {"region": "region_extra"}
    lookup_fields_mapping = {
        "let": LookupImportField(Let),
        "typ_dokumentu": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.typ_dokumentu.limit_choices"),
        ),
        "material_originalu": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_MATERIAL},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.material_originalu.limit_choices"),
        ),
        "rada": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_RADA},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.rada.limit_choices"),
        ),
        "organizace": LookupImportField(Organizace),
        "pristupnost": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PRISTUPNOST},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.pristupnost.limit_choices"),
        ),
        "ulozeni_originalu": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_ULOZENI},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.ulozeni_originalu.limit_choices"),
        ),
        "licence": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LICENCE},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.licence.limit_choices"),
        ),
        "format": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_FORMAT},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.format.limit_choices"),
        ),
        "zachovalost": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_ZACHOVALOST},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.zachovalost.limit_choices"),
        ),
        "nahrada": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_NAHRADA},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.nahrada.limit_choices"),
        ),
        "udalost_typ": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_UDALOST_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.udalost_typ.limit_choices"),
        ),
        "zeme": LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_ZEME},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentMapper.zeme.limit_choices"),
        ),
    }
    model_class = Dokument
    historie_typ_vazby = DOKUMENT_RELATION_TYPE
    soubory_typ_vazby = DOKUMENT_RELATION_TYPE
    classes = (
        ("dokument", Dokument),
        ("dokument_extra_data", DokumentExtraData, "dokument"),
    )
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = {}
        for __, item in cls.fields:
            field_mapping[item] = cls.map_field(item)
        field_mapping = field_mapping | cls.lookup_fields_mapping
        return field_mapping

    def create_records(self, performed_action) -> list:
        """
        Vytvoří instanci Dokument a DokumentExtraData s vazbou na Dokument.

        :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ovlivňuje větvení podmínek.
        :return: Nově vytvořená hodnota připravená touto funkcí.
        """

        fields_dokument = [item for model, item in self.fields + self.foreign_key_fields if model == "dokument"]
        fields_dokument_extra_data = [
            item for model, item in self.fields + self.foreign_key_fields if model == "dokument_extra_data"
        ]
        mapping_dict = self.map(performed_action, True)
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            dokument = Dokument.objects.get(ident_cely=mapping_dict["ident_cely"])
            dokument_extra_data_query = DokumentExtraData.objects.filter(dokument=dokument)
            if dokument_extra_data_query.exists():
                return [dokument_extra_data_query.first(), dokument]
            else:
                return [dokument]
        mapping_dict_dokument = {field: mapping_dict[field] for field in fields_dokument if field in mapping_dict}
        mapping_dict_dokument_extra_data = {
            field: mapping_dict[field] for field in fields_dokument_extra_data if field in mapping_dict
        }
        mapping_dict_dokument = {
            self.map_column_name_to_field_name(field): value for field, value in mapping_dict_dokument.items()
        }
        mapping_dict_dokument_extra_data = {
            self.map_column_name_to_field_name(field): value
            for field, value in mapping_dict_dokument_extra_data.items()
        }
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            dokument = Dokument(**mapping_dict_dokument)
            dokument_extra_data = DokumentExtraData(**mapping_dict_dokument_extra_data)
            dokument_extra_data.dokument = dokument
            return [dokument, dokument_extra_data]
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE:
            dokument = Dokument.objects.get(ident_cely=mapping_dict["ident_cely"])
            dokument_extra_data_query = DokumentExtraData.objects.filter(dokument=dokument)
            for field_name, field_value in mapping_dict_dokument.items():
                setattr(dokument, field_name, field_value)
            if dokument_extra_data_query.exists():
                dokument_extra_data = dokument_extra_data_query.first()
            elif any(value is not None for value in mapping_dict_dokument_extra_data.values()):
                # Nový DokumentExtraData zakládáme jen pokud import skutečně nese nějaká data,
                # která do něj patří. Bez této kontroly by se ukládal záznam se samými NULL
                # hodnotami a narazil na NOT NULL constraint (např. geom_system).
                dokument_extra_data = DokumentExtraData(dokument=dokument)
            else:
                return [dokument]
            for field_name, field_value in mapping_dict_dokument_extra_data.items():
                setattr(dokument_extra_data, field_name, field_value)
            return [dokument_extra_data, dokument]
        return []

    def map(self, performed_action, instance_values=False, serialize=False, include_primary_key=False) -> dict:
        """
               Provádí operaci map.

               :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
               :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
               :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
               :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        mapping_dict = super().map(performed_action, instance_values, serialize, include_primary_key)
        return self.transform_geometries(mapping_dict, performed_action)

    def _get_geometry_db_record(self):
        """
        Vrátí ``DokumentExtraData`` navázaný na aktualizovaný dokument — geometrická pole
        u dokumentu nese tento záznam, nikoli samotný ``Dokument``.

        :return: Instance ``DokumentExtraData``, nebo ``None``, pokud záznam neexistuje.
        """
        filter_kwargs = self._get_filter_kwargs_primary_key()
        if not filter_kwargs:
            return None
        dokument_filter = {f"dokument__{field}": value for field, value in filter_kwargs.items()}
        return DokumentExtraData.objects.filter(**dokument_filter).first()

    def _geometry_target_model(self):
        """
        Geometrie dokumentu se ukládá do ``DokumentExtraData``, nikoli do ``Dokument``.

        :return: Třída ``DokumentExtraData``.
        """
        return DokumentExtraData

    @staticmethod
    def get_record_history(record: Dokument | DokumentExtraData):
        """
        Vrátí dokument, do jehož historie se má změna propsat.

        :param record: Záznam ``Dokument`` nebo ``DokumentExtraData`` po importu.
        :return: Přímo dokument nebo dokument navázaný přes extra data.
        """
        if isinstance(record, Dokument):
            return record
        else:
            return record.dokument

    @staticmethod
    def before_record_delete(record, fedora_transaction):
        """
        Před smazáním dokumentu smaže jeho části s transakcí importu, stejně jako mazání v aplikaci.

        Kaskádně mazaná část dokumentu nemá transakci Fedory a její signál by při aktualizaci navázaného
        archeologického záznamu nebo projektu selhal. Neidentifikovaná akce části se maže s potlačeným
        signálem, který by jinak po commitu zapsal metadata mazaného dokumentu.

        :param record: Mazaný ``Dokument`` nebo ``DokumentExtraData``; části se mažou jen u dokumentu.
        :param fedora_transaction: Transakce Fedory pro mazání, do níž se zaznamenají navázané záznamy.
        """
        if not isinstance(record, Dokument):
            return
        for cast in record.casti.all():
            cast.suppress_dokument_signal = True
            _delete_dokument_cast(cast, fedora_transaction)


def _refresh_snapshots(parent, field_names: tuple) -> None:
    """
    Přepočítá snapshoty nadřazeného záznamu po změně jeho vazeb a uloží jen tato pole.

    Ukládá přes ``QuerySet.update``, aby se nespustily signály nadřazeného záznamu (Fedoru aktualizuje import).

    :param parent: Nadřazený záznam s metodou ``set_snapshots`` (``Dokument`` nebo ``ExterniZdroj``).
    :param field_names: Názvy polí snapshotů, která se mají uložit.
    """
    parent.set_snapshots()
    type(parent).objects.filter(pk=parent.pk).update(**{name: getattr(parent, name) for name in field_names})


@ImportModelMapper.register("dokumenty_autori")
class DokumentAutorMapper(ImportModelMapper):
    """Mapovač pro model DokumentAutor."""

    fields = ("poradi",)
    model_class = DokumentAutor
    primary_key = ("dokument", "autor")
    allow_update = False
    primary_key_filter_field = ("dokument__ident_cely", "autor__ident_cely")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument"] = LookupImportField(Dokument)
        field_mapping["autor"] = LookupImportField(Osoba)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: DokumentAutor) -> list:
        """
        Vrátí dokument dotčený změnou pořadí nebo vazby autora.

        :param record: Záznam ``DokumentAutor`` po importu.
        :return: Seznam s navázaným dokumentem.
        """
        return [record.dokument]

    @staticmethod
    def after_record_change(record: DokumentAutor) -> None:
        """
        Po uložení nebo smazání vazby přepočítá snapshoty dokumentu.

        :param record: Uložená nebo smazaná vazba ``DokumentAutor``.
        """
        _refresh_snapshots(record.dokument, ("autori_snapshot", "osoby_snapshot"))

    @staticmethod
    def get_record_history(record: DokumentAutor):
        """
        Vrátí dokument jako cíl pro historii vazby autora.

        :param record: Záznam ``DokumentAutor`` po importu.
        :return: Navázaný dokument.
        """
        return record.dokument


@ImportModelMapper.register("dokumenty_jazyky")
class DokumentJazykMapper(ImportModelMapper):
    """Mapovač pro model DokumentJazyk."""

    model_class = DokumentJazyk
    primary_key = ("dokument", "jazyk")
    allow_update = False
    primary_key_filter_field = ("dokument__ident_cely", "jazyk__ident_cely")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument"] = LookupImportField(Dokument)
        field_mapping["jazyk"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_JAZYK},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentJazykMapper.jazyk.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: DokumentJazyk) -> list:
        """
        Vrátí dokument dotčený změnou jazykové vazby.

        :param record: Záznam ``DokumentJazyk`` po importu.
        :return: Seznam s navázaným dokumentem.
        """
        return [record.dokument]

    @staticmethod
    def get_record_history(record: DokumentJazyk):
        """
        Vrátí dokument jako cíl pro historii jazykové vazby.

        :param record: Záznam ``DokumentJazyk`` po importu.
        :return: Navázaný dokument.
        """
        return record.dokument


@ImportModelMapper.register("dokumenty_osoby")
class DokumentOsobaMapper(ImportModelMapper):
    """Mapovač pro model DokumentOsoba."""

    model_class = DokumentOsoba
    primary_key = ("dokument", "osoba")
    allow_update = False
    primary_key_filter_field = ("dokument__ident_cely", "osoba__ident_cely")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument"] = LookupImportField(Dokument)
        field_mapping["osoba"] = LookupImportField(Osoba)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: DokumentOsoba) -> list:
        """
        Vrátí dokument dotčený změnou osobní vazby.

        :param record: Záznam ``DokumentOsoba`` po importu.
        :return: Seznam s navázaným dokumentem.
        """
        return [record.dokument]

    @staticmethod
    def after_record_change(record: DokumentOsoba) -> None:
        """
        Po uložení nebo smazání vazby přepočítá snapshoty dokumentu.

        :param record: Uložená nebo smazaná vazba ``DokumentOsoba``.
        """
        _refresh_snapshots(record.dokument, ("autori_snapshot", "osoby_snapshot"))

    @staticmethod
    def get_record_history(record: DokumentOsoba):
        """
        Vrátí dokument jako cíl pro historii osobní vazby.

        :param record: Záznam ``DokumentOsoba`` po importu.
        :return: Navázaný dokument.
        """
        return record.dokument


@ImportModelMapper.register("dokumenty_posudky")
class DokumentPosudekMapper(ImportModelMapper):
    """Mapovač pro model DokumentPosudek."""

    model_class = DokumentPosudek
    primary_key = ("dokument", "posudek")
    allow_update = False
    primary_key_filter_field = ("dokument__ident_cely", "posudek__ident_cely")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument"] = LookupImportField(Dokument)
        field_mapping["posudek"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_POSUDEK_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.DokumentPosudekMapper.posudek.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: DokumentPosudek) -> list:
        """
        Vrátí dokument dotčený změnou vazby na posudek.

        :param record: Záznam ``DokumentPosudek`` po importu.
        :return: Seznam s navázaným dokumentem.
        """
        return [record.dokument]

    @staticmethod
    def get_record_history(record: DokumentPosudek):
        """
        Vrátí dokument jako cíl pro historii vazby na posudek.

        :param record: Záznam ``DokumentPosudek`` po importu.
        :return: Navázaný dokument.
        """
        return record.dokument


@ImportModelMapper.register("dokumenty_tvary")
class TvarMapper(ImportModelMapper):
    """Mapovač pro model Tvar."""

    fields = ("poznamka",)
    model_class = Tvar
    primary_key = "id"
    primary_key_prefix = "tvar"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument"] = LookupImportField(Dokument)
        field_mapping["tvar"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_LETFOTO_TVAR},
            verbose_limit_choices_to=_("core.import_data_mappers.TvarMapper.tvar.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Tvar) -> list:
        """
        Vrátí dokument dotčený změnou tvaru leteckého snímku.

        :param record: Záznam ``Tvar`` po importu.
        :return: Seznam s dokumentem, ke kterému tvar patří.
        """
        return [record.dokument]

    @staticmethod
    def get_record_history(record: Tvar):
        """
        Vrátí dokument jako cíl pro historii tvaru.

        :param record: Záznam ``Tvar`` po importu.
        :return: Navázaný dokument.
        """
        return record.dokument


@ImportModelMapper.register("dokumenty_casti")
class DokumentCastMapper(ImportModelMapper):
    """Mapovač pro model DokumentCast."""

    fields = ("ident_cely", "poznamka")
    model_class = DokumentCast
    require_primary_key_value = True
    komponenty_vazba = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument"] = LookupImportField(Dokument)
        field_mapping["archeologicky_zaznam"] = LookupImportField(ArcheologickyZaznam)
        field_mapping["projekt"] = LookupImportField(Projekt)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: DokumentCast) -> list:
        """
        Vrátí všechny hlavní entity navázané na importovanou část dokumentu.

        :param record: Záznam ``DokumentCast`` po importu.
        :return: Seznam dokumentu, archeologického záznamu a projektu, pokud jsou navázány.
        """
        return [record.dokument, record.archeologicky_zaznam, record.projekt]

    @staticmethod
    def get_record_history(record: DokumentCast):
        """
        Vrátí dokument jako cíl pro historii části dokumentu.

        :param record: Záznam ``DokumentCast`` po importu.
        :return: Nadřazený dokument.
        """
        return record.dokument


@ImportModelMapper.register("dokumenty_neident_akce")
class NeidentAkceMapper(ImportModelMapper):
    """Mapovač pro model NeidentAkce."""

    fields = ("rok_zahajeni", "rok_ukonceni", "lokalizace", "popis", "poznamka", "pian")
    model_class = NeidentAkce
    primary_key = "dokument_cast"
    primary_key_filter_field = "dokument_cast__ident_cely"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["dokument_cast"] = LookupImportField(DokumentCast)
        field_mapping["katastr"] = RuianLookupImportField(RuianKatastr, "kod")
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: NeidentAkce) -> list:
        """
        Vrátí dokument navázaný na neidentifikovanou akci přes část dokumentu.

        :param record: Záznam ``NeidentAkce`` po importu.
        :return: Seznam s nadřazeným dokumentem.
        """
        return [record.dokument_cast.dokument]

    @staticmethod
    def get_record_history(record: NeidentAkce):
        """
        Vrátí dokument jako cíl pro historii neidentifikované akce.

        :param record: Záznam ``NeidentAkce`` po importu.
        :return: Dokument navázaný přes část dokumentu.
        """
        return record.dokument_cast.dokument


@ImportModelMapper.register("dokumenty_neident_akce_vedouci")
class NeidentAkceVedouciMapper(ImportModelMapper):
    """Mapovač pro model NeidentAkceVedouci."""

    model_class = NeidentAkceVedouci
    primary_key = ("neident_akce", "vedouci")
    allow_update = False
    primary_key_filter_field = ("neident_akce__dokument_cast__ident_cely", "vedouci__ident_cely")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["neident_akce"] = LookupImportField(NeidentAkce, "dokument_cast__ident_cely")
        field_mapping["vedouci"] = LookupImportField(Osoba)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: NeidentAkceVedouci) -> list:
        """
        Vrátí dokument dotčený změnou vedoucího neidentifikované akce.

        :param record: Záznam ``NeidentAkceVedouci`` po importu.
        :return: Seznam s dokumentem navázaným přes neidentifikovanou akci.
        """
        return [record.neident_akce.dokument_cast.dokument]

    @staticmethod
    def get_record_history(record: NeidentAkceVedouci):
        """
        Vrátí dokument jako cíl pro historii vedoucího neidentifikované akce.

        :param record: Záznam ``NeidentAkceVedouci`` po importu.
        :return: Dokument navázaný přes neidentifikovanou akci.
        """
        return record.neident_akce.dokument_cast.dokument


@ImportModelMapper.register("komponenty")
class KomponentaMapper(ImportModelMapper):
    """Mapovač pro model Komponenta."""

    fields = ("ident_cely", "jistota", "presna_datace", "poznamka")
    column_to_field_mapping = {"vazba": "komponenta_vazby"}
    model_class = Komponenta
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["vazba"] = VazbaLookupImportField(
            (DokumentacniJednotka, DokumentCast), read_field_name="komponenty"
        )
        field_mapping["obdobi"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_OBDOBI},
            verbose_limit_choices_to=_("core.import_data_mappers.KomponentaMapper.obdobi.limit_choices"),
        )
        field_mapping["areal"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_AREAL},
            verbose_limit_choices_to=_("core.import_data_mappers.KomponentaMapper.areal.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _owner(komponenta_vazby: KomponentaVazby):
        """
        Vrátí vlastníka komponent podle typu objektu, na který vazba komponent patří.

        :param komponenta_vazby: Vazba komponent (``KomponentaVazby``).
        :return: Dokument části dokumentu, archeologický záznam dokumentační jednotky, jinak ``None``.
        """
        navazany_objekt = komponenta_vazby.navazany_objekt
        if isinstance(navazany_objekt, DokumentCast):
            return navazany_objekt.dokument
        if isinstance(navazany_objekt, DokumentacniJednotka):
            return navazany_objekt.archeologicky_zaznam
        return None

    @classmethod
    def record_postprocessing(cls, record: Komponenta, performed_action, fedora_transaction):
        """
        Při UPDATE se změnou vazby uloží původního vlastníka komponenty do ``previous_owner``.

        Vazba je v ``record`` už změněná, původní se proto načte z databáze před uložením.

        :param record: Importovaný záznam ``Komponenta`` načtený z databáze a doplněný hodnotami z importu.
        :param performed_action: Typ prováděné operace importu.
        :param fedora_transaction: Transakce Fedory datové fáze (nepoužívá se).
        :return: Záznam ``record``.
        """
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE:
            previous = Komponenta.objects.select_related("komponenta_vazby").get(pk=record.pk)
            if previous.komponenta_vazby_id != record.komponenta_vazby_id:
                record.previous_owner = cls._owner(previous.komponenta_vazby)
        return record

    @staticmethod
    def get_related_update_targets(record: Komponenta) -> list:
        """
        Vrátí původního vlastníka přesunuté komponenty, jinak prázdný seznam.

        :param record: Záznam ``Komponenta`` po ``record_postprocessing``.
        :return: Seznam s původním vlastníkem, pokud se komponenta přesunula k jinému vlastníkovi.
        """
        previous_owner = getattr(record, "previous_owner", None)
        return [previous_owner] if previous_owner is not None else []

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Komponenta) -> list:
        """
        Vrátí záznamy dotčené změnou komponenty podle typu navázaného objektu.

        :param record: Záznam ``Komponenta`` po importu.
        :return: Seznam s dokumentem části dokumentu, nebo s archeologickým záznamem dokumentační jednotky.
        """
        owner = KomponentaMapper._owner(record.komponenta_vazby)
        return [owner] if owner is not None else []

    @staticmethod
    def get_record_history(record: Komponenta):
        """
        Vrátí objekt, do jehož historie se má změna komponenty propsat.

        :param record: Záznam ``Komponenta`` po importu.
        :return: Dokument části dokumentu, nebo archeologický záznam dokumentační jednotky.
        """
        return KomponentaMapper._owner(record.komponenta_vazby)


@ImportModelMapper.register("komponenty_aktivity")
class KomponentaAktivitaMapper(ImportModelMapper):
    """Mapovač pro model KomponentaAktivita."""

    model_class = KomponentaAktivita
    primary_key = ("komponenta", "aktivita")
    allow_update = False
    primary_key_filter_field = ("komponenta__ident_cely", "aktivita__ident_cely")

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["komponenta"] = LookupImportField(Komponenta)
        field_mapping["aktivita"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_AKTIVITA},
            verbose_limit_choices_to=_("core.import_data_mappers.KomponentaAktivitaMapper.aktivita.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: KomponentaAktivita) -> list:
        """
        Vrátí stejné cílové záznamy jako navázaná komponenta.

        :param record: Záznam ``KomponentaAktivita`` po importu.
        :return: Seznam záznamů odvozený z mapperu komponenty.
        """
        komponenta = record.komponenta
        return KomponentaMapper._get_updated_ident_cely_record_list(komponenta)

    @staticmethod
    def get_record_history(record: KomponentaAktivita):
        """
        Vrátí objekt historie stejný jako u navázané komponenty.

        :param record: Záznam ``KomponentaAktivita`` po importu.
        :return: Cílový objekt historie odvozený z komponenty.
        """
        komponenta = record.komponenta
        return KomponentaMapper.get_record_history(komponenta)


class NalezMapper(ImportModelMapper):
    """Základní mapper pro nálezy."""

    fields = ("pocet", "poznamka")
    primary_key = "id"

    @staticmethod
    def _get_updated_ident_cely_record_list(record: NalezObjekt | NalezPredmet) -> list:
        """
        Vrátí cílové záznamy odvozené z komponenty, ke které nález patří.

        :param record: Záznam ``NalezObjekt`` nebo ``NalezPredmet`` po importu.
        :return: Seznam záznamů získaný z mapperu komponenty.
        """
        komponenta = record.komponenta
        return KomponentaMapper._get_updated_ident_cely_record_list(komponenta)

    @staticmethod
    def get_record_history(record: NalezObjekt | NalezPredmet):
        """
        Vrátí objekt historie odvozený z komponenty navázané na nález.

        :param record: Záznam ``NalezObjekt`` nebo ``NalezPredmet`` po importu.
        :return: Cílový objekt historie získaný z mapperu komponenty.
        """
        komponenta = record.komponenta
        return KomponentaMapper.get_record_history(komponenta)


@ImportModelMapper.register("komponenty_nalezy_objekty")
class NalezObjektMapper(NalezMapper):
    """Mapovač pro model NalezObjekt."""

    model_class = NalezObjekt
    primary_key_prefix = "nalo"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["komponenta"] = LookupImportField(Komponenta)
        field_mapping["druh"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_OBJEKT_DRUH},
            verbose_limit_choices_to=_("core.import_data_mappers.NalezObjektMapper.druh.limit_choices"),
        )
        field_mapping["specifikace"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_OBJEKT_SPECIFIKACE},
            verbose_limit_choices_to=_("core.import_data_mappers.NalezObjektMapper.specifikace.limit_choices"),
        )
        return field_mapping


@ImportModelMapper.register("komponenty_nalezy_predmety")
class NalezPredmetMapper(NalezMapper):
    """Mapovač pro model NalezPredmet."""

    model_class = NalezPredmet
    primary_key_prefix = "nalp"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["komponenta"] = LookupImportField(Komponenta)
        field_mapping["druh"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PREDMET_DRUH},
            verbose_limit_choices_to=_("core.import_data_mappers.NalezPredmetMapper.druh.limit_choices"),
        )
        field_mapping["specifikace"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_PREDMET_SPECIFIKACE},
            verbose_limit_choices_to=_("core.import_data_mappers.NalezPredmetMapper.specifikace.limit_choices"),
        )
        return field_mapping


@ImportModelMapper.register("externi_zdroje")
class ExterniZdrojMapper(ImportModelMapper):
    """Mapovač pro model ExterniZdroj."""

    fields = (
        "ident_cely",
        "doi",
        "stav",
        "rok_vydani_vzniku",
        "nazev",
        "sbornik_nazev",
        "edice_rada",
        "casopis_denik_nazev",
        "casopis_rocnik",
        "isbn",
        "issn",
        "misto",
        "vydavatel",
        "datum_rd",
        "paginace_titulu",
        "link",
        "organizace",
        "poznamka",
    )
    model_class = ExterniZdroj
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["typ"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_EXTERNI_ZDROJ_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.ExterniZdrojMapper.typ.limit_choices"),
        )
        field_mapping["typ_dokumentu"] = LookupImportField(
            Heslar,
            limit_choices_to={"nazev_heslare": HESLAR_DOKUMENT_TYP},
            verbose_limit_choices_to=_("core.import_data_mappers.ExterniZdrojMapper.typ_dokumentu.limit_choices"),
        )
        return field_mapping

    @staticmethod
    def get_record_history(record: ExterniZdroj):
        """
        Vrátí přímo importovaný externí zdroj jako cíl pro historii.

        :param record: Záznam ``ExterniZdroj`` po importu.
        :return: Přímo předaný externí zdroj.
        """
        return record


@ImportModelMapper.register("externi_zdroje_autori")
class ExterniZdrojAutorMapper(ImportModelMapper):
    """Mapovač pro model ExterniZdrojAutor."""

    fields = ("poradi",)
    primary_key = ("externi_zdroj", "autor")
    allow_update = False
    primary_key_filter_field = ("externi_zdroj__ident_cely", "autor__ident_cely")
    model_class = ExterniZdrojAutor

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["externi_zdroj"] = LookupImportField(ExterniZdroj)
        field_mapping["autor"] = LookupImportField(Osoba)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: ExterniZdrojAutor) -> list:
        """
        Vrátí externí zdroj dotčený změnou pořadí nebo vazby autora.

        :param record: Záznam ``ExterniZdrojAutor`` po importu.
        :return: Seznam s navázaným externím zdrojem.
        """
        return [record.externi_zdroj]

    @staticmethod
    def after_record_change(record: ExterniZdrojAutor) -> None:
        """
        Po uložení nebo smazání vazby přepočítá snapshoty externího zdroje.

        :param record: Uložená nebo smazaná vazba ``ExterniZdrojAutor``.
        """
        _refresh_snapshots(record.externi_zdroj, ("autori_snapshot", "editori_snapshot"))

    @staticmethod
    def get_record_history(record: ExterniZdrojAutor):
        """
        Vrátí externí zdroj jako cíl pro historii vazby autora.

        :param record: Záznam ``ExterniZdrojAutor`` po importu.
        :return: Navázaný externí zdroj.
        """
        return record.externi_zdroj


@ImportModelMapper.register("externi_zdroje_editori")
class ExterniZdrojEditorMapper(ImportModelMapper):
    """Mapovač pro model ExterniZdrojEditor."""

    fields = ("poradi",)
    primary_key = ("externi_zdroj", "editor")
    allow_update = False
    primary_key_filter_field = ("externi_zdroj__ident_cely", "editor__ident_cely")
    model_class = ExterniZdrojEditor

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["externi_zdroj"] = LookupImportField(ExterniZdroj)
        field_mapping["editor"] = LookupImportField(Osoba)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: ExterniZdrojEditor) -> list:
        """
        Vrátí externí zdroj dotčený změnou pořadí nebo vazby editora.

        :param record: Záznam ``ExterniZdrojEditor`` po importu.
        :return: Seznam s navázaným externím zdrojem.
        """
        return [record.externi_zdroj]

    @staticmethod
    def after_record_change(record: ExterniZdrojEditor) -> None:
        """
        Po uložení nebo smazání vazby přepočítá snapshoty externího zdroje.

        :param record: Uložená nebo smazaná vazba ``ExterniZdrojEditor``.
        """
        _refresh_snapshots(record.externi_zdroj, ("autori_snapshot", "editori_snapshot"))

    @staticmethod
    def get_record_history(record: ExterniZdrojEditor):
        """
        Vrátí externí zdroj jako cíl pro historii vazby editora.

        :param record: Záznam ``ExterniZdrojEditor`` po importu.
        :return: Navázaný externí zdroj.
        """
        return record.externi_zdroj


@ImportModelMapper.register("externi_odkazy")
class ExterniOdkazMapper(ImportModelMapper):
    """Mapovač pro model ExterniOdkaz."""

    fields = ("paginace",)
    model_class = ExterniOdkaz
    primary_key = "id"
    primary_key_prefix = "exto"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["archeologicky_zaznam"] = LookupImportField(ArcheologickyZaznam)
        field_mapping["externi_zdroj"] = LookupImportField(ExterniZdroj)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: ExterniOdkaz) -> list:
        """
        Vrátí externí zdroj a archeologický záznam propojené importovaným odkazem.

        :param record: Záznam ``ExterniOdkaz`` po importu.
        :return: Seznam navázaného externího zdroje a archeologického záznamu.
        """
        return [record.externi_zdroj, record.archeologicky_zaznam]

    @staticmethod
    def get_record_history(record: ExterniOdkaz):
        """
        Vrátí externí zdroj jako cíl pro historii externího odkazu.

        :param record: Záznam ``ExterniOdkaz`` po importu.
        :return: Navázaný externí zdroj.
        """
        return record.externi_zdroj


@ImportModelMapper.register("uzivatele")
class UzivatelMapper(ImportModelMapper):
    """Mapovač pro model User."""

    fields = (
        "ident_cely",
        "first_name",
        "last_name",
        "email",
        "telefon",
        "orcid",
        "jazyk",
        "is_active",
        "is_staff",
        "is_superuser",
        "date_joined",
        "last_login",
    )
    model_class = User
    require_primary_key_value = True

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["osoba"] = LookupImportField(Osoba)
        field_mapping["organizace"] = LookupImportField(Organizace)
        return field_mapping

    @staticmethod
    def get_record_history(record: User):
        """
        Vrátí uživatele jako cíl pro historii změn.

        :param record: Záznam ``User`` po importu.
        :return: Přímo předaný uživatel.
        """
        return record

    def import_validation(self, performed_action, user_id, *args, **kwargs) -> dict | None:
        """
        Zabrání smazání aktivního uživatele a jinak deleguje běžnou validaci mapperu.

        :param performed_action: Typ prováděné operace importu.
        :param user_id: Primární klíč aktuálně přihlášeného uživatele.
        :param args: Dodatečné poziční argumenty zachované kvůli jednotné signatuře, předávají se rodičovské metodě.
        :param kwargs: Dodatečné pojmenované argumenty zachované kvůli jednotné signatuře, předávají se rodičovské metodě.
        :return: Filtrační podmínky primárního klíče nebo ``None`` podle standardní validace mapperu.
        :raises ImportDataActiveUserCannotBeDeleted: Vyvolá se při pokusu smazat právě aktivního uživatele.
        """
        if (
            performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE
            and User.objects.get(pk=user_id).ident_cely == self.value_dict["ident_cely"]
        ):
            raise ImportDataActiveUserCannotBeDeleted(self.value_dict["ident_cely"])
        return super().import_validation(performed_action, *args, **kwargs)


@ImportModelMapper.register("uzivatele_notifikace_projekty")
class UzivatelNotifikaceProjektMapper(ImportModelMapper):
    """Mapovač pro model Pes (notifikace uživatele vázané na projekt či územní jednotku RUIAN)."""

    model_class = Pes
    primary_key = ("uzivatel", "ruian")
    allow_update = False
    primary_key_prefix = (None, "ruian")
    column_to_field_mapping = {"uzivatel": "user"}

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(False)
        field_mapping["uzivatel"] = LookupImportField(User, "ident_cely")
        field_mapping["ruian"] = GenericForeignKeyImportField([RuianKatastr, RuianOkres, RuianKraj], "kod", "kod")
        return field_mapping

    @functools.cached_property
    def _ruian_content_object(self) -> RuianKatastr | RuianOkres | RuianKraj:
        """
        Vrátí objekt RUIAN odpovídající hodnotě v importovaném záznamu.

        Výsledek je cachován per-instance — DB dotaz proběhne nejvýše jednou za řádek CSV,
        i když je ``_ruian_content_object`` voláno z více metod (``_get_filter_kwargs_primary_key``,
        ``map``, ``create_records``).

        :return: Instance modelu ``RuianKatastr``, ``RuianOkres`` nebo ``RuianKraj``.
        :raises ImportDataMissingReferencedValueError: Vyvolá se, pokud hodnota není nalezena v žádném z modelů.
        """
        field = GenericForeignKeyImportField([RuianKatastr, RuianOkres, RuianKraj], "kod", "kod")
        field.value = self.value_dict.get("ruian", self.value_dict.get("object_id"))
        return field._instance_value

    def _get_filter_kwargs_primary_key(self) -> dict | None:
        """
        Vrací filter kwargs primary key.

        :return: Načtená data odpovídající zadaným vstupům.
        """
        content_object = self._ruian_content_object
        return {
            "user__ident_cely": self.value_dict["uzivatel"],
            "content_type": ContentType.objects.get_for_model(content_object),
            "object_id": content_object.pk,
        }

    @classmethod
    def map_field(cls, field_name):
        """
        Provádí operaci map field.

        :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.

            :return: Vrací výsledek volání ``map_field()``.
        """
        if field_name == "uzivatel":
            field_name = "user"
        return super().map_field(field_name)

    def create_records(self, performed_action) -> list:
        """
        Vytvoří záznamy v aplikaci.

        :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``.
        :return: Nově vytvořená hodnota připravená touto funkcí.
        """
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            return [self.model_class.objects.get(**self._get_filter_kwargs_primary_key())]
        mapping_dict = self.map(performed_action, True)
        mapping_dict = {self.map_column_name_to_field_name(field): value for field, value in mapping_dict.items()}
        app_label, model = mapping_dict["content_type"].split(".")
        content_object = self._ruian_content_object
        return [
            Pes(
                user=mapping_dict["user"],
                content_type=ContentType.objects.get(app_label=app_label, model=model),
                content_object=content_object,
            )
        ]

    def _check_column_structure(self, performed_action, include_primary_key=False):
        """
        Ověří column structure.

        :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``_check_column_structure``.
        :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``_check_column_structure``.
        :return: Vrací výsledek ověření nebo validačního pravidla.

            :raises ImportDataIncorrectStructureContentObjectError: Vyvolá se při splnění podmínky ``mapping_column_set != expected_column_set_import and mapping_column_set != expected_column_set_job``.
        """
        mapping_column_set = set(self.value_dict.keys())
        expected_column_set_import = {"uzivatel", "ruian"}
        expected_column_set_job = {"uzivatel", "content_type", "object_id"}
        if mapping_column_set != expected_column_set_import and mapping_column_set != expected_column_set_job:
            raise ImportDataIncorrectStructureContentObjectError(
                mapping_column_set, expected_column_set_import, expected_column_set_job
            )

    def map(self, performed_action, instance_values=False, serialize=False, include_primary_key=False) -> dict:
        """
               Provádí operaci map.

               :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``.
               :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
               :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
               :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
        :return: Výstup funkce odpovídající implementované logice.
        :raises ImportDataError: Pokud zadaný ``content_type`` neodpovídá typu objektu podle kódu RÚIAN.
        """
        mapping_dict = super().map(performed_action, instance_values, serialize, include_primary_key)
        content_object = self._ruian_content_object
        content_type: ContentType = ContentType.objects.get_for_model(content_object)
        derived_content_type = f"{content_type.app_label}.{content_type.model}"
        supplied_content_type = self.value_dict.get("content_type")
        if supplied_content_type is not None and str(supplied_content_type).strip().lower() != derived_content_type:
            raise ImportDataMessageError(
                gettext_noop("core_admin.ImportDataError.message.content_type_mismatch"),
                supplied=supplied_content_type,
                derived=derived_content_type,
            )
        return {
            "uzivatel": mapping_dict["uzivatel"],
            "content_type": derived_content_type,
            "object_id": content_object.kod,
        }

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Pes) -> list:
        """
        Vrátí uživatele dotčeného změnou projektové notifikace.

        :param record: Záznam ``Pes`` po importu.
        :return: Seznam s uživatelem navázaným na notifikaci.
        """
        return [record.user]

    @staticmethod
    def get_record_history(record: Pes):
        """
        Vrátí uživatele jako cíl pro historii projektové notifikace.

        :param record: Záznam ``Pes`` po importu.
        :return: Uživatel navázaný na notifikaci.
        """
        return record.user


@ImportModelMapper.register("uzivatele_spoluprace")
class UzivatelSpolupraceMapper(ImportModelMapper):
    """Mapovač pro model UzivatelSpoluprace."""

    fields = ("stav",)
    model_class = UzivatelSpoluprace
    primary_key = "id"
    primary_key_prefix = "spol"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["vedouci"] = LookupImportField(User)
        field_mapping["spolupracovnik"] = LookupImportField(User)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: UzivatelSpoluprace) -> list:
        """
        Vrátí oba uživatele zapojené do spolupráce.

        :param record: Záznam ``UzivatelSpoluprace`` po importu.
        :return: Seznam vedoucího a spolupracovníka.
        """
        return [record.vedouci, record.spolupracovnik]

    @staticmethod
    def get_record_history(record: UzivatelSpoluprace):
        """
        Vrátí vedoucího uživatele jako cíl pro historii spolupráce.

        :param record: Záznam ``UzivatelSpoluprace`` po importu.
        :return: Vedoucí uživatel navázaný na spolupráci.
        """
        return record.vedouci


class UserRelationMapperMixin:
    """Sdílí import relací uživatele parametrizovaných cílovým modelem a jeho lookupem."""

    relation_field = None
    relation_model = None
    relation_lookup_field = None
    user_relation_accessor = None
    relation_error_label = None

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """Vrátí mapování uživatele a související hodnoty relace.

        Je to metoda třídy jako u ostatních mapperů, aby ji mohl volat i
        ``ImportModelMapper.expected_column_set``; čte jen atributy třídy.

        :param include_primary_key: Zachovaný parametr jednotného rozhraní mapperů, mapování relace neovlivňuje.
        :return: Slovník importních polí pro uživatele a cílovou relaci.
        """
        return {
            "uzivatel": LookupImportField(User),
            cls.relation_field: LookupImportField(cls.relation_model, cls.relation_lookup_field),
        }

    def _get_filter_kwargs_primary_key(self) -> dict:
        """Vrátí podmínku pro dohledání uživatele podle jeho úplného identifikátoru."""
        return {"ident_cely": self.value_dict["uzivatel"]}

    def _get_relation_error_identity(self) -> tuple[dict, str]:
        """Sestaví identifikátor řádku a název relace pro chybu integrity importu."""
        return {
            "uzivatel": self.value_dict["uzivatel"],
            self.relation_field: self.value_dict[self.relation_field],
        }, self.relation_error_label

    def _validate_supported_action(self, performed_action) -> None:
        """Ověří, zda mapper podporuje požadovanou importní akci."""
        if performed_action not in self.supported_actions:
            raise ImportDataError(
                _("core_admin.ImportDataError.message.invalid_performed_action") + ": " + str(performed_action)
            )

    def create_records(self, performed_action) -> list:
        """Dohledá uživatele, který bude při importu relace uložen nebo upraven.

        :param performed_action: Požadovaná importní akce, která musí patřit mezi podporované akce mapperu.
        :return: Jednoprvkový seznam s dohledaným uživatelem.
        :raises ImportDataError: Pokud mapper nepodporuje požadovanou importní akci.
        :raises ImportDataIntegrityError: Pokud importovaný uživatel neexistuje.
        """
        self._validate_supported_action(performed_action)
        try:
            return [User.objects.get(**self._get_filter_kwargs_primary_key())]
        except User.DoesNotExist:
            record_id, label = self._get_relation_error_identity()
            raise ImportDataIntegrityError(record_id, label, performed_action)

    def validate_model_records(self, records, performed_action, batch_state: dict) -> None:
        """
        Ověří záznamy řádku; u DELETE se maže jen vazba uživatele, ne uživatel.

        DELETE odebere pouze řádek M2M vazby (skupinu nebo typ notifikace), na který nic neodkazuje, a existenci
        vazby ověřuje ``import_validation``. Simulace smazání celého uživatele by řádek chybně odmítla kvůli
        ``RESTRICT`` vazbě ``Historie.uzivatel`` a zapsala by uživatele mezi záznamy mazané dávkou, proto se
        u DELETE přeskočí.

        :param records: Instance modelů vrácené ``create_records`` pro tento řádek.
        :param performed_action: Typ prováděné operace importu.
        :param batch_state: Stav sdílený řádky dávky, viz ``ImportModelMapper.validate_model_records``.
        :raises ImportDataError: Vyvolá se u INSERT, pokud záznam porušuje pravidlo modelu.
        """
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            return
        super().validate_model_records(records, performed_action, batch_state)

    def import_validation(self, performed_action, *args, **kwargs) -> dict:
        """Ověří, že import relace uživatele způsobí skutečnou změnu.

        :param performed_action: Požadovaná importní akce, která určuje očekávaný stav relace.
        :param args: Nepoužité poziční argumenty zachované kvůli jednotnému rozhraní mapperů.
        :param kwargs: Nepoužité pojmenované argumenty zachované kvůli jednotnému rozhraní mapperů.
        :return: Podmínka pro dohledání cílového uživatele.
        :raises ImportDataError: Pokud mapper nepodporuje požadovanou importní akci.
        :raises ImportDataIntegrityError: Pokud by import relace nezměnil její aktuální stav.
        """
        self._validate_supported_action(performed_action)
        try:
            user = User.objects.get(**self._get_filter_kwargs_primary_key())
            relation = self.relation_model.objects.get(
                **{self.relation_lookup_field: self.value_dict[self.relation_field]}
            )
            relation_exists = getattr(user, self.user_relation_accessor).filter(pk=relation.pk).exists()
        except (User.DoesNotExist, self.relation_model.DoesNotExist):
            relation_exists = False
        record_id, label = self._get_relation_error_identity()
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT and relation_exists:
            raise ImportDataIntegrityError(record_id, label, performed_action)
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE and not relation_exists:
            raise ImportDataIntegrityError(record_id, label, performed_action)
        return self._get_filter_kwargs_primary_key()


@ImportModelMapper.register("uzivatele_opravneni")
class UzivatelOpravneniMapper(UserRelationMapperMixin, ImportModelMapper):
    """Mapovač pro přiřazení skupinových oprávnění uživateli (model User)."""

    model_class = User
    primary_key = ("uzivatel", "skupina")
    allow_update = False
    supported_actions = (
        ImportDataAdminForm.PERFORMED_ACTION_INSERT,
        ImportDataAdminForm.PERFORMED_ACTION_DELETE,
    )
    column_to_field_mapping = {"uzivatel": "ident_cely"}
    relation_field = "skupina"
    relation_model = Group
    relation_lookup_field = "name"
    user_relation_accessor = "groups"
    relation_error_label = "User.groups"

    @staticmethod
    def get_record_history(record: User):
        """
        Vrátí uživatele jako cíl pro historii změn oprávnění.

        :param record: Záznam ``User`` po importu.
        :return: Přímo předaný uživatel.
        """
        return record

    @staticmethod
    def _get_updated_ident_cely_record_list(record: User) -> list:
        """
        Vrátí uživatele dotčeného změnou skupinového oprávnění.

        :param record: Záznam ``User`` po importu.
        :return: Jednoprvkový seznam s uživatelem.
        """
        return [record]


@ImportModelMapper.register("soubory")
class SouborMapper(ImportModelMapper):
    """Mapovač pro model Soubor."""

    fields = ("nazev",)
    model_class = Soubor
    primary_key = "id"
    primary_key_prefix = "soub"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["nazev"] = FileNameImportField()
        field_mapping["vazba"] = VazbaLookupImportField(read_field_name="soubory")
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Soubor) -> list:
        """
        Vrátí objekt navázaný na importovaný soubor.

        :param record: Záznam ``Soubor`` po importu.
        :return: Seznam s objektem dostupným přes vazbu souboru.
        """
        return [record.vazba.navazany_objekt]

    @staticmethod
    def get_record_history(record: Soubor):
        """
        Vrátí přímo soubor jako cíl pro historii změn.

        :param record: Záznam ``Soubor`` po importu.
        :return: Přímo předaný soubor.
        """
        return record

    @staticmethod
    def _validate_extension_allowed_for_vazba(nazev, vazba_instance):
        """
        Ověří, že přípona souboru může odpovídat MIME typu povolenému pro navázaný záznam.

        Skutečný MIME typ nelze při validaci CSV zjistit (binární obsah není k dispozici);
        kontroluje se proto, zda alespoň jeden MIME typ odpovídající příponě je ve whitelistu
        navázaného záznamu. Neznámé přípony se nekontrolují — rozhodne kontrola obsahu při importu.

        :param nazev: Název importovaného souboru.
        :param vazba_instance: Instance ``SouborVazby`` navázaného záznamu.
        :raises ImportDataFileExtensionNotAllowedError: Vyvolá se, pokud přípona neodpovídá
            žádnému MIME typu povolenému pro navázaný záznam.
        """
        if not nazev or vazba_instance is None:
            return
        extension = nazev.rsplit(".", 1)[-1].lower() if "." in nazev else ""
        possible_mimes = Soubor.mimes_for_extension(extension)
        if not possible_mimes:
            return
        allowed_mimes = Soubor.allowed_mimes_for_record(vazba_instance.navazany_objekt)
        if possible_mimes.isdisjoint(allowed_mimes):
            raise ImportDataFileExtensionNotAllowedError(
                nazev, getattr(vazba_instance.navazany_objekt, "ident_cely", None)
            )

    def import_validation(self, performed_action, *args, seen_in_batch: set | None = None, **kwargs):
        """
        Ověří, že při INSERT neexistuje soubor stejného ``nazev`` navázaný na stejný objekt,
        a že stejná kombinace nevyskytuje dvakrát v aktuální importní dávce.

        Při INSERT a UPDATE dále ověří, že přípona souboru může odpovídat MIME typu
        povolenému pro navázaný záznam.

        UPDATE a DELETE pracují s primárním klíčem (id) a delegují se na bázovou validaci.

        :param performed_action: Požadovaná importní akce.
        :param seen_in_batch: Množina klíčů ``(nazev, vazba_pk)`` již zpracovaných řádků dávky;
            pokud je předána, detekuje duplicity v rámci jednoho importu.
        :param args: Nepoužité poziční argumenty zachované kvůli sjednocenému rozhraní mapperů.
        :param kwargs: Nepoužité pojmenované argumenty zachované kvůli sjednocenému rozhraní mapperů.
        :return: Při INSERT slovník s názvem souboru a identifikátorem vlastníka z importu (pro report),
            jinak výsledek bázové validace.
        :raises SouborImportIntegrityError: Při INSERT, pokud soubor stejného jména už existuje v DB nebo v dávce.
        :raises ImportDataFileExtensionNotAllowedError: Při INSERT a UPDATE, pokud přípona souboru
            neodpovídá žádnému MIME typu povolenému pro navázaný záznam.
        """
        if performed_action in (
            ImportDataAdminForm.PERFORMED_ACTION_INSERT,
            ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
        ):
            mapping_dict = self.map(performed_action, instance_values=True)
            self._validate_extension_allowed_for_vazba(mapping_dict.get("nazev"), mapping_dict.get("vazba"))
        if performed_action != ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            return super().import_validation(performed_action, *args, seen_in_batch=seen_in_batch, **kwargs)
        nazev = mapping_dict.get("nazev")
        vazba_instance = mapping_dict.get("vazba")
        if Soubor.objects.filter(nazev=nazev, vazba=vazba_instance).exists():
            raise SouborImportIntegrityError(self.value_dict.get("vazba"), nazev)
        if seen_in_batch is not None:
            key = (nazev, vazba_instance.pk if vazba_instance is not None else None)
            if key in seen_in_batch:
                raise SouborImportIntegrityError(self.value_dict.get("vazba"), nazev)
            seen_in_batch.add(key)
        return {"nazev": nazev, "vazba": self.value_dict.get("vazba")}

    @staticmethod
    def get_related_history_targets(record: Soubor) -> list:
        """
        Vrátí záznamy, kterým má import binárního souboru zapsat historii.

        Vrátí přímo navázaný objekt souboru (``vazba.navazany_objekt``), pokud
        implementuje ``ModelWithMetadata``, jinak prázdný seznam.

        :param record: Importovaný záznam ``Soubor``.
        :return: Seznam záznamů s historií dotčenou importem souboru.
        """
        related_record = record.vazba.navazany_objekt if record.vazba_id else None
        if isinstance(related_record, ModelWithMetadata):
            return [related_record]
        return []


class DistributionColumnsMixin:
    """
    Mixin pro mappery pracující s kontejnery pod souborem (alternativní distribuce, paradata).

    Sloupce těchto importů nejsou průmětem modelu ``Soubor`` — ``distribution`` v modelu vůbec
    neexistuje a ``nazev`` s ``mimetype`` popisují nahrávaný binární obsah, ne řádek souboru.
    Nelze proto použít odvození z ``fields``; mixin definuje sadu sloupců i kontrolu struktury
    na jednom místě, aby se obě varianty importu nemohly rozejít. Odlišuje je jen sloupec
    odkazující na dotčený soubor (``KEY_COLUMN``).

    Mixin musí být v seznamu předků uveden **před** ``ImportModelMapper``, protože jeho metody
    přebíjejí bázové implementace.
    """

    # Sloupec odkazující na dotčený soubor; doplní konkrétní mapper (``id``, resp. ``path``).
    KEY_COLUMN = None
    DISTRIBUTION_COLUMN = "distribution"
    NAZEV_COLUMN = "nazev"
    MIMETYPE_COLUMN = "mimetype"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrátí mapování sloupců importu na importní pole.

        Odkaz na soubor je mapován průchozím polem, aby se hodnota ve formátu importu
        (např. ``soub-100008``) zachovala i po serializaci pro fázi importu.

        :param include_primary_key: Nepoužito — mapper vrací vždy plnou sadu sloupců.
        :return: Slovník sloupec → instance importního pole.
        """
        return {
            cls.KEY_COLUMN: BaseImportField(),
            cls.NAZEV_COLUMN: FileNameImportField(),
            cls.MIMETYPE_COLUMN: BaseImportField(),
            cls.DISTRIBUTION_COLUMN: BaseImportField(),
        }

    def _check_column_structure(self, performed_action, include_primary_key=False):
        """
        Ověří strukturu sloupců importu podle prováděné akce.

        INSERT/UPDATE očekávají odkaz na soubor, ``nazev``, ``mimetype`` a ``distribution``;
        DELETE očekává pouze odkaz na soubor a ``distribution``, protože ke smazání kontejneru
        není potřeba znát nahrávaný obsah.

        :param performed_action: Prováděná importní akce.
        :param include_primary_key: Nepoužito, zachováno kvůli sjednocenému rozhraní.
        :raises ImportDataIncorrectStructureError: Při nesouladu skutečných a očekávaných sloupců.
        """
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            expected = {self.KEY_COLUMN, self.DISTRIBUTION_COLUMN}
        else:
            expected = set(self.get_mapping().keys())
        actual = set(self.value_dict.keys())
        missing = expected - actual
        excess = actual - expected
        if missing or excess:
            raise ImportDataIncorrectStructureError(missing, excess)


@ImportModelMapper.register("distribution")
class DistribuceMapper(DistributionColumnsMixin, ImportModelMapper):
    """Mapovač pro alternativní distribuce existujících souborů (``distribution.csv``).

    Distribuce nemá vlastní databázový model — je reprezentována kontejnerem ve Fedoře a
    záznamy v historii dotčeného souboru (``DIST01``/``DIST11``/``DIST10``). Mapper proto
    pouze dohledá existující ``Soubor``, ověří vstup a předá hodnoty pro fázi importu, která
    provede zápis do Fedory a historie. V souladu s kontraktem read-only mapper nic nemění.
    """

    model_class = Soubor
    # DELETE odebere jen kontejner ve Fedoře, soubor v databázi zůstává.
    deletes_record = False
    primary_key = "id"
    primary_key_prefix = "soub"
    KEY_COLUMN = "id"
    # Relations the import reads for every row (record grouping, history link); loaded with the row.
    SOUBOR_RELATED = (
        "historie",
        "vazba__dokument_souboru",
        "vazba__projekt_souboru",
        "vazba__samostatny_nalez_souboru",
    )

    @staticmethod
    def distribution_exists(soubor: Soubor, distribution: str) -> bool:
        """
        Určí, zda je pro soubor aktuálně dostupná distribuce daného názvu.

        Zdrojem pravdy je Fedora, nikoli historie souboru: dotazem na ``fcr:metadata`` kontejneru
        distribuce se zjistí jeho skutečný stav. Historie je pouze záznamem o provedených změnách
        a mohla by se s repozitářem rozejít (distribuce založená nebo smazaná mimo import, ztracený
        zápis historie), takže validace importu by pak povolila zápis, který ve Fedoře selže.
        Smazaná distribuce po sobě zanechá tombstone a odpoví ``410`` – tedy neexistuje.

        Dotaz je read-only, což je v souladu s kontraktem validační fáze (nesmí měnit databázi
        ani repozitář).

        :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
        :param distribution: Název distribuce.
        :return: ``True``, pokud je distribuce dostupná, jinak ``False``.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví – existence se nedá určit
            a validace nesmí pokračovat s nepodloženým předpokladem.
        """
        from core.repository_connector import FedoraRepositoryConnector

        connector = FedoraRepositoryConnector(soubor.vazba.navazany_objekt)
        return connector.distribution_exists(soubor.repository_uuid, distribution)

    @staticmethod
    def path_conflict(soubor: Soubor, distribution: str) -> str | None:
        """
        Zjistí, zda zápis distribuce do Fedory nenarazí na už uložený zdroj na její cestě.

        Dotaz je read-only, v souladu s kontraktem validační fáze.

        :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
        :param distribution: Normalizovaný název zakládané distribuce.
        :return: Cesta konfliktního zdroje pod souborem, nebo ``None``.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        from core.repository_connector import FedoraRepositoryConnector

        connector = FedoraRepositoryConnector(soubor.vazba.navazany_objekt)
        return connector.find_distribution_path_conflict(soubor.repository_uuid, distribution)

    def _raise_if_path_conflict(self, soubor_ref, soubor: Soubor, distribution: str, performed_action) -> None:
        """
        Při INSERTu odmítne řádek, jehož cesta ve Fedoře koliduje s už uloženým zdrojem.

        UPDATE a DELETE pracují s existujícím binárním obsahem a novou cestu nezakládají.

        :param soubor_ref: Identifikace souboru z importu pro chybové hlášení (``id`` nebo ``path``).
        :param soubor: Dotčený ``Soubor``.
        :param distribution: Normalizovaný název distribuce.
        :param performed_action: Prováděná importní akce.
        :raises ImportDataDistributionPathConflictError: Pokud cesta koliduje se stavem Fedory.
        """
        if performed_action != ImportDataAdminForm.PERFORMED_ACTION_INSERT:
            return
        conflicting_path = self.path_conflict(soubor, distribution)
        if conflicting_path is not None:
            raise ImportDataDistributionPathConflictError(soubor_ref, distribution, conflicting_path)

    def _validate_distribution_name(self, allow_implicit=False):
        """
        Ověří a vrátí normalizovaný název distribuce ze sloupce ``distribution``.

        Používá stejná pravidla jako ``FedoraRepositoryConnector`` (funkce v ``core.distribution_names``),
        aby se neplatná hodnota zachytila už při validaci CSV, a ne až při zápisu do Fedory.

        :param allow_implicit: Pokud ``True``, jsou povoleny názvy kontejnerů vznikajících
            při importu souboru (``orig``, ``thumb``, ``thumb-large``) – využívají paradata.
        :return: Normalizovaný název distribuce.
        :raises ImportDataError: Pokud chybí název distribuce.
        :raises ImportDataInvalidDistributionError: Pokud název obsahuje nepovolený segment.
        :raises ImportDataReservedDistributionError: Pokud je název distribuce vyhrazený.
        """
        distribution = normalize_distribution_name(self.value_dict.get(self.DISTRIBUTION_COLUMN))
        if not distribution:
            raise ImportDataError(
                _("core_admin.ImportDataError.message.missing_required_field") + ": " + self.DISTRIBUTION_COLUMN
            )
        if has_unsafe_distribution_segments(distribution):
            raise ImportDataInvalidDistributionError(distribution)
        if is_reserved_distribution_name(distribution) and not (
            allow_implicit and distribution in IMPLICIT_DISTRIBUTION_NAMES
        ):
            raise ImportDataReservedDistributionError(distribution)
        return distribution

    def _validate_import_filename(self):
        """
        Ověří, že název souboru z importu je prostý název bez cesty.

        Název souboru (``distribution_nazev`` / ``paradata_nazev``) se ve fázi zápisu spojuje
        s importním adresářem, takže nesmí obsahovat oddělovače cesty ani ``..`` – jinak by
        mohl opustit importní adresář. Zakázání obou oddělovačů (``/`` i ``\\``) vylučuje i
        absolutní cestu. Kontroluje se už při validaci, aby se neplatný řádek označil jako
        neplatný místo pádu celé dávky ve fázi zápisu. Odmítnou se i uvozovky a konce řádků,
        protože se název zapisuje do hlavičky ``Content-Disposition`` ve Fedoře, odkud se pak
        čte název pro stažení. Pravidla sdílí s ``FileNameImportField`` přes ``validate_import_filename``,
        takže se odmítne i název začínající tečkou. DELETE se nevyhodnocuje, protože nemaže soubor
        z importního adresáře.

        :raises DistribuceUnsafeFilenameError: Pokud název souboru chybí, obsahuje cestu, uvozovky
            nebo konec řádku, nebo začíná tečkou (včetně ``.`` a ``..``).
        """
        nazev = self.value_dict.get(self.NAZEV_COLUMN)
        if not validate_import_filename(nazev):
            raise DistribuceUnsafeFilenameError(nazev)

    @classmethod
    def validate_batch_ordering(cls, payloads: list[dict]) -> None:
        """
        Ověří, že názvy distribucí jedné dávky nejsou pro tentýž soubor v předko-potomk vztahu.

        Název ``ocr`` je předkem ``ocr/alto-xml``: tentýž název nesmí být zároveň binární distribucí
        (list) i nadřazeným kontejnerem jiné distribuce, protože zápis listu by ve Fedoře
        vytvořil binární uzel tam, kde potomek očekává kontejner. Jmenný prostor kontejnerů je ve
        Fedoře jeden pro každý soubor, takže názvy se sdružují podle sloupce odkazujícího na soubor.
        Stejná kontrola platí pro paradata, která tento mapper dědí.

        :param payloads: Seznam surových řádkových slovníků ze souboru ``distribution.csv``.
        :raises ImportDataDistributionPrefixCollisionError: Pokud jsou dva názvy v předko-potomk
            vztahu pro tentýž soubor.
        """
        per_soubor: dict[str, list[str]] = {}
        for row in payloads:
            soubor_ref = row.get(cls.KEY_COLUMN)
            distribution = row.get(cls.DISTRIBUTION_COLUMN)
            if soubor_ref is None or distribution is None:
                continue
            per_soubor.setdefault(str(soubor_ref), []).append(str(distribution))
        for soubor_ref, names in per_soubor.items():
            collisions = find_distribution_prefix_collisions(names)
            if collisions:
                ancestor, descendant = collisions[0]
                raise ImportDataDistributionPrefixCollisionError(soubor_ref, ancestor, descendant)

    def _get_soubor(self, missing_value_id, missing_field_name):
        """
        Dohledá dotčený existující ``Soubor`` a ověří, že je uložen ve Fedoře.

        :param missing_value_id: Hodnota z importu použitá v hlášení o nenalezeném souboru.
        :param missing_field_name: Název sloupce, podle kterého se soubor dohledává.
        :return: Nalezený ``Soubor``.
        :raises ImportDataMissingReferencedValueError: Pokud dotčený soubor neexistuje.
        :raises DistribuceMissingRepositoryUuidError: Pokud soubor nemá cestu do Fedory.
        :raises DistribuceMissingVazbaError: Pokud soubor nemá vazbu na nadřazený záznam
            (``navazany_objekt`` je ``None``) — bez něj nelze ve Fedoře sestavit kontejner distribuce
            ani paradat.
        """
        soubor = self.model_class.objects.filter(**self._get_filter_kwargs_primary_key()).first()
        if soubor is None:
            raise ImportDataMissingReferencedValueError(missing_value_id, self.model_class.__name__, missing_field_name)
        if not soubor.repository_uuid:
            raise DistribuceMissingRepositoryUuidError(missing_value_id)
        if soubor.vazba.navazany_objekt is None:
            raise DistribuceMissingVazbaError(missing_value_id)
        return soubor

    def import_validation(self, performed_action, *args, seen_in_batch: set | None = None, **kwargs):
        """
        Ověří vstup pro import alternativní distribuce.

        Kontroluje neprázdný, platný a nevyhrazený název distribuce, existenci dotčeného souboru
        i jeho uložení ve Fedoře a — podle akce — existenci distribuce: INSERT vyžaduje, aby
        distribuce dosud neexistovala, UPDATE/DELETE naopak vyžadují její existenci. Protože
        historie vzniká až ve fázi importu, hlídá se navíc opakování téže dvojice
        (soubor, distribuce) v rámci jedné dávky.

        :param performed_action: Prováděná importní akce.
        :param seen_in_batch: Množina klíčů ``(soubor_pk, distribuce)`` již zpracovaných řádků dávky;
            pokud je předána, detekuje duplicity v rámci jednoho importu.
        :param args: Nepoužité poziční argumenty zachované kvůli sjednocenému rozhraní.
        :param kwargs: Nepoužité pojmenované argumenty zachované kvůli sjednocenému rozhraní.
        :return: Slovník s primárním klíčem pro dohledání souboru.
        :raises ImportDataError: Pokud chybí název distribuce.
        :raises ImportDataInvalidDistributionError: Pokud název distribuce obsahuje nepovolený segment.
        :raises ImportDataReservedDistributionError: Pokud je název distribuce vyhrazený.
        :raises DistribuceUnsafeFilenameError: Pokud název souboru (``nazev``) obsahuje cestu
            nebo ``..``; nevyhodnocuje se pro DELETE.
        :raises ImportDataMissingReferencedValueError: Pokud dotčený soubor neexistuje.
        :raises DistribuceMissingRepositoryUuidError: Pokud soubor nemá cestu do Fedory.
        :raises DistribuceMissingVazbaError: Pokud soubor nemá vazbu na nadřazený záznam.
        :raises DistribuceImportIntegrityError: Při porušení předpokladu o existenci distribuce
            nebo při opakování téže distribuce v jedné dávce.
        :raises ImportDataDistributionPathConflictError: Pokud cesta INSERTované distribuce koliduje
            se zdrojem, který už je ve Fedoře uložen.
        """
        distribution = self._validate_distribution_name()
        if performed_action != ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            self._validate_import_filename()
        soubor = self._get_soubor(self.value_dict.get("id"), "id")
        exists = self.distribution_exists(soubor, distribution)
        self._raise_if_existence_mismatched(self.value_dict.get("id"), distribution, performed_action, exists)
        self._raise_if_path_conflict(self.value_dict.get("id"), soubor, distribution, performed_action)
        if seen_in_batch is not None:
            key = (soubor.pk, distribution)
            if key in seen_in_batch:
                raise DistribuceImportIntegrityError(self.value_dict.get("id"), distribution, performed_action)
            seen_in_batch.add(key)
        return self._get_filter_kwargs_primary_key()

    @staticmethod
    def _raise_if_existence_mismatched(id_value, distribution: str, performed_action, exists: bool) -> None:
        """
        Ověří existenční stav distribuce (nebo paradat) vůči prováděné akci.

        :param id_value: Identifikátor řádku pro chybové hlášení (``id`` nebo ``path``).
        :param distribution: Název distribuce.
        :param performed_action: Prováděná importní akce.
        :param exists: Zda distribuce (nebo paradata) v cíli již existují.
        :raises DistribuceImportIntegrityError: Pokud INSERT naráží na existující cíl, nebo
            UPDATE/DELETE na cíl neexistující.
        """
        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT and exists:
            raise DistribuceImportIntegrityError(id_value, distribution, performed_action)
        if (
            performed_action
            in (ImportDataAdminForm.PERFORMED_ACTION_UPDATE, ImportDataAdminForm.PERFORMED_ACTION_DELETE)
            and not exists
        ):
            raise DistribuceImportIntegrityError(id_value, distribution, performed_action)

    def create_records(self, performed_action):
        """
        Dohledá existující ``Soubor`` a připojí k němu přechodné atributy distribuce.

        Nevytváří, neupravuje ani nemaže žádný databázový záznam ``Soubor`` — vrací pouze
        existující instanci s hodnotami ``distribution_name``/``distribution_nazev``/
        ``distribution_mimetype`` pro fázi importu, která provede zápis do Fedory a historie.

        :param performed_action: Prováděná importní akce.
        :return: Jednoprvkový seznam s dotčeným souborem.
        """
        soubor = self.model_class.objects.select_related(*self.SOUBOR_RELATED).get(
            **self._get_filter_kwargs_primary_key()
        )
        soubor.distribution_name = normalize_distribution_name(self.value_dict.get(self.DISTRIBUTION_COLUMN))
        soubor.distribution_nazev = self.value_dict.get(self.NAZEV_COLUMN)
        soubor.distribution_mimetype = self.value_dict.get(self.MIMETYPE_COLUMN)
        soubor.distribution_performed_action = performed_action
        return [soubor]


@ImportModelMapper.register("paradata")
class ParadataMapper(DistribuceMapper):
    """Mapovač pro paradata existujících souborů (``paradata.csv``).

    Paradata se ukládají do Fedory jako kontejner ``…/file/{uuid}/paradata/{distribution}`` a nemají
    vlastní řádek v databázi. Mapper sám nic nezapisuje, jen ověří vstup a předá hodnoty fázi importu;
    ta zapíše paradata do historie souboru (poznámka ``paradata/{distribution}``, F37) a ve stejné
    transakci přegeneruje metadata navázaného záznamu.

    Oproti ``DistribuceMapper`` se soubor dohledává podle ``path`` (nikoli ``id``) a sloupec
    ``distribution`` neoznačuje zakládanou distribuci, ale distribuci, ke které paradata patří.
    Proto jsou povoleny i kontejnery vznikající při importu souboru (``orig``, ``thumb``,
    ``thumb-large``); jejich existenci lze ověřit, protože zdrojem pravdy je Fedora.
    """

    model_class = Soubor
    primary_key = "path"
    primary_key_prefix = None
    KEY_COLUMN = "path"
    PATH_COLUMN = "path"

    def import_validation(
        self,
        performed_action,
        *args,
        seen_in_batch: set | None = None,
        pending_distributions: set | None = None,
        **kwargs,
    ):
        """
        Ověří vstup pro import paradat.

        Kontroluje neprázdnou cestu souboru, platný název distribuce, existenci dotčeného souboru
        i jeho uložení ve Fedoře a existenci distribuce, ke které paradata patří — včetně
        kontejnerů vzniklých při importu souboru (``orig``, ``thumb``, ``thumb-large``), protože
        zdrojem pravdy je Fedora, a ne historie, ve které tyto kontejnery nemají záznam.
        Navíc — stejně jako ``DistribuceMapper`` u distribuce samotné — ověřuje existenční stav
        kontejneru paradat vůči prováděné akci: INSERT vyžaduje, aby paradata dané distribuce
        ještě neexistovala, UPDATE a DELETE naopak vyžadují jejich existenci.
        Duplicitní dvojice (soubor, distribuce) v jedné dávce se odmítá, protože by druhý řádek
        beze stopy přepsal první.

        Při INSERTu se za existující považuje i distribuce, kterou zakládá tentýž import
        (``pending_distributions``): distribuce se zapisují před paradaty v jedné Fedora transakci
        záznamu, takže distribuce i její paradata mohou přijít v jedné dávce.

        :param performed_action: Prováděná importní akce.
        :param seen_in_batch: Množina klíčů ``(soubor_pk, distribuce)`` již zpracovaných řádků dávky;
            pokud je předána, detekuje duplicity v rámci jednoho importu.
        :param pending_distributions: Množina klíčů ``(soubor_pk, distribuce)`` z ``distribution.csv``
            téže dávky; při INSERTu se tyto distribuce považují za existující.
        :param args: Nepoužité poziční argumenty zachované kvůli sjednocenému rozhraní.
        :param kwargs: Nepoužité pojmenované argumenty zachované kvůli sjednocenému rozhraní.
        :return: Slovník s primárním klíčem pro dohledání souboru.
        :raises ImportDataError: Pokud chybí cesta souboru nebo název distribuce.
        :raises ImportDataInvalidDistributionError: Pokud název distribuce obsahuje nepovolený segment.
        :raises ImportDataReservedDistributionError: Pokud je název distribuce vyhrazený.
        :raises DistribuceUnsafeFilenameError: Pokud název souboru (``nazev``) obsahuje cestu
            nebo ``..``; nevyhodnocuje se pro DELETE.
        :raises ImportDataMissingReferencedValueError: Pokud dotčený soubor neexistuje.
        :raises DistribuceMissingRepositoryUuidError: Pokud soubor nemá cestu do Fedory.
        :raises DistribuceMissingVazbaError: Pokud soubor nemá vazbu na nadřazený záznam.
        :raises DistribuceImportIntegrityError: Pokud cílová distribuce není dostupná, existenční
            stav paradat neodpovídá prováděné akci, nebo se táž dvojice (soubor, distribuce)
            v dávce opakuje.
        :raises ImportDataDistributionPathConflictError: Pokud cesta INSERTovaných paradat koliduje
            se zdrojem, který už je ve Fedoře uložen.
        """
        path = (self.value_dict.get(self.PATH_COLUMN) or "").strip()
        if not path:
            raise ImportDataError(
                _("core_admin.ImportDataError.message.missing_required_field") + ": " + self.PATH_COLUMN
            )
        distribution = self._validate_distribution_name(allow_implicit=True)
        if performed_action != ImportDataAdminForm.PERFORMED_ACTION_DELETE:
            self._validate_import_filename()
        soubor = self._get_soubor(path, self.PATH_COLUMN)
        inserted_in_batch = performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT and (
            soubor.pk,
            distribution,
        ) in (pending_distributions or ())
        if not inserted_in_batch and not self.distribution_exists(soubor, distribution):
            raise DistribuceImportIntegrityError(path, distribution, performed_action)
        paradata_exists = self.paradata_exists(soubor, distribution)
        self._raise_if_existence_mismatched(path, distribution, performed_action, paradata_exists)
        self._raise_if_path_conflict(path, soubor, distribution, performed_action)
        if seen_in_batch is not None:
            key = (soubor.pk, distribution)
            if key in seen_in_batch:
                raise DistribuceImportIntegrityError(path, distribution, performed_action)
            seen_in_batch.add(key)
        return self._get_filter_kwargs_primary_key()

    @staticmethod
    def paradata_exists(soubor: Soubor, distribution: str) -> bool:
        """
        Určí, zda pro soubor existují paradata dané distribuce.

        Na rozdíl od zděděné ``distribution_exists`` (ta ověřuje rodičovskou distribuci, ke které
        paradata patří) se dotazuje přímo na kontejner paradat, aby INSERT/UPDATE/DELETE mohly
        ověřit stejnou existenční symetrii, jakou ``DistribuceMapper`` uplatňuje nad distribucí
        samotnou.

        :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
        :param distribution: Název distribuce, ke které paradata patří.
        :return: ``True``, pokud paradata dané distribuce existují, jinak ``False``.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví — existence se nedá určit
            a validace nesmí pokračovat s nepodloženým předpokladem.
        """
        from core.repository_connector import FedoraRepositoryConnector

        connector = FedoraRepositoryConnector(soubor.vazba.navazany_objekt)
        return connector.paradata_exists(soubor.repository_uuid, distribution)

    @staticmethod
    def path_conflict(soubor: Soubor, distribution: str) -> str | None:
        """
        Zjistí, zda zápis paradat do Fedory nenarazí na už uložený zdroj pod ``paradata/``.

        :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
        :param distribution: Normalizovaný název distribuce, ke které paradata patří.
        :return: Cesta konfliktního zdroje pod souborem, nebo ``None``.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        from core.repository_connector import FedoraRepositoryConnector

        connector = FedoraRepositoryConnector(soubor.vazba.navazany_objekt)
        return connector.find_paradata_path_conflict(soubor.repository_uuid, distribution)

    def create_records(self, performed_action):
        """
        Dohledá existující ``Soubor`` a připojí k němu přechodné atributy paradat.

        Nemění žádný databázový záznam — vrací pouze existující instanci s hodnotami
        ``paradata_distribution``/``paradata_nazev``/``paradata_mimetype`` pro fázi importu,
        která provede samotný zápis do Fedory.

        :param performed_action: Prováděná importní akce.
        :return: Jednoprvkový seznam s dotčeným souborem.
        """
        soubor = self.model_class.objects.select_related(*self.SOUBOR_RELATED).get(
            **self._get_filter_kwargs_primary_key()
        )
        soubor.paradata_distribution = normalize_distribution_name(self.value_dict.get(self.DISTRIBUTION_COLUMN))
        soubor.paradata_nazev = self.value_dict.get(self.NAZEV_COLUMN)
        soubor.paradata_mimetype = self.value_dict.get(self.MIMETYPE_COLUMN)
        soubor.paradata_performed_action = performed_action
        return [soubor]


@ImportModelMapper.register("uzivatele_notifikace")
class UzivatelNotifikaceMapper(UserRelationMapperMixin, ImportModelMapper):
    """Mapovač pro přiřazení typů notifikací uživateli (model User)."""

    model_class = User
    primary_key = ("uzivatel", "notifikace")
    allow_update = False
    supported_actions = (
        ImportDataAdminForm.PERFORMED_ACTION_INSERT,
        ImportDataAdminForm.PERFORMED_ACTION_DELETE,
    )
    column_to_field_mapping = {"uzivatel": "ident_cely"}
    relation_field = "notifikace"
    relation_model = UserNotificationType
    relation_lookup_field = "ident_cely"
    user_relation_accessor = "notification_types"
    relation_error_label = "User.notification_types"

    @staticmethod
    def get_record_history(record: User):
        """
        Vrátí uživatele jako cíl pro historii notifikačních preferencí.

        :param record: Záznam ``User`` po importu.
        :return: Přímo předaný uživatel.
        """
        return record

    @staticmethod
    def _get_updated_ident_cely_record_list(record: User) -> list:
        """
        Vrátí uživatele dotčeného změnou typu notifikace.

        :param record: Záznam ``User`` po importu.
        :return: Jednoprvkový seznam s uživatelem.
        """
        return [record]


@ImportModelMapper.register("historie")
class HistorieMapper(ImportModelMapper):
    """Mapovač pro model Historie."""

    fields = (
        "datum_zmeny",
        "typ_zmeny",
        "poznamka",
    )
    model_class = Historie
    primary_key = "id"
    primary_key_prefix = "hist"

    @classmethod
    def get_mapping(cls, include_primary_key=False):
        """
        Vrací mapping. v aplikaci.

        :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

            :return: Vrací proměnná ``field_mapping``.
        """
        field_mapping = super().get_mapping(include_primary_key)
        field_mapping["vazba"] = VazbaLookupImportField(read_field_name="historie")
        field_mapping["uzivatel"] = LookupImportField(User)
        return field_mapping

    @staticmethod
    def _get_updated_ident_cely_record_list(record: Historie) -> list:
        """
        Vrátí objekty dotčené importovaným historickým záznamem podle typu vazby.

        :param record: Záznam ``Historie`` po importu.
        :return: Seznam objektů navázaných přes ``vazba``, jejichž identifikátory je třeba aktualizovat.
        """
        navazany_objekt = record.vazba.navazany_objekt
        if isinstance(navazany_objekt, ModelWithMetadata) or isinstance(navazany_objekt, User):
            return [navazany_objekt]
        elif isinstance(navazany_objekt, UzivatelSpoluprace):
            return [navazany_objekt.spolupracovnik, navazany_objekt.vedouci]
        elif isinstance(navazany_objekt, Soubor):
            return [navazany_objekt]

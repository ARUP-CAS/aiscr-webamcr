import datetime
import functools
import io
import itertools
import json
import logging
import os
import subprocess
import threading
import time
import traceback
import zipfile
from collections import defaultdict
from contextlib import closing
from io import BytesIO

import pandas as pd
import requests
from arch_z.models import Akce
from cacheops import invalidate_model
from celery import current_task, shared_task
from celery.signals import task_postrun
from core.connectors import RedisConnector
from core.constants import (
    IMPORT,
    NAHRANI_DISTRIBUCE,
    OBLAST_CECHY,
    PRISTUPNOST_MIN_RAZENI,
    PROJEKT_STAV_VYTVORENY,
    PROJEKT_STAV_ZAPSANY,
    PROJEKT_STAV_ZRUSENY,
    RUSENI_PROJ,
    RUSENI_STARE_PROJ,
    SCHVALENI_OZNAMENI_PROJ,
    SMAZANI_DISTRIBUCE,
    STARY_PROJEKT_ZRUSEN,
    UDAJ_ODSTRANEN,
    UPDATE_DISTRIBUCE,
    ZAPSANI_PROJ,
)
from core.fedora_parallel import OutcomeStatus, run_parallel
from core.forms import ImportDataAdminForm
from core.ident_cely import get_record_from_ident
from core.import_data_mappers import (
    DistribuceMapper,
    ImportDataBatchOrderingError,
    ImportDataDistributionPrefixCollisionError,
    ImportDataEmptyError,
    ImportDataError,
    ImportDataIntegrityError,
    ImportDataInvalidCsvError,
    ImportDataMissingFileError,
    ImportDataOrganizationCycleError,
    ImportDataUnsupportedFileError,
    ImportDataUnsupportedFilesError,
    ImportDataValidationResult,
    ImportModelMapper,
    LookupImportField,
    OrganizaceMapper,
    ParadataMapper,
    SouborMapper,
    UzivatelNotifikaceMapper,
    UzivatelOpravneniMapper,
)
from core.import_settings import get_import_tuning
from core.models import AntivirusCheckResult, Soubor, SouborVazby
from core.news_feed import _parse_feed
from core.news_feed_config import fetch_configuration_fingerprint, get_news_feed_cache_keys, get_news_feed_config
from core.repository_connector import (
    DryRunFedoraTransaction,
    FedoraDeletionOnlyTransaction,
    FedoraError,
    FedoraNoResponseError,
    FedoraRepositoryConnector,
    FedoraTransaction,
    FedoraUpdatedByAnotherTransactionError,
    defer_digiarchiv_update,
)
from core.translation import format_message
from core.utils import (
    check_import_report_directory,
    hodnota_pro_log,
    is_lock_not_available,
    iter_pk_chunks,
    translate_status_value,
    upsert_import_report_index_entry,
)
from cron.zamek import (
    LOCK_CANCEL_OLD_PROJECTS,
    LOCK_DELETE_PERSONAL_DATA_CANCELED_PROJECTS,
    LOCK_DELETE_REPORTER_DATA_TEN_YEARS,
    LOCK_DELETE_UNSUBMITED_PROJECTS,
    cron_task_lock,
)
from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.gis.geos import GEOSGeometry
from django.core.cache import cache
from django.db import InterfaceError, OperationalError, connection, transaction
from django.db.models import F, Min, Model, Q
from django.db.models.functions import Coalesce, Upper
from django.forms.models import model_to_dict
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, override
from dokument.models import Dokument
from ez.models import ExterniZdroj
from heslar import hesla_dynamicka
from heslar.hesla import HESLAR_PRISTUPNOST
from heslar.hesla_dynamicka import DOKUMENT_LICENCE_NEZNAMA, TYP_PROJEKTU_ZACHRANNY_ID
from heslar.models import Heslar
from heslar.ruian_sync.vfr_download import RUIAN_RETENCE_ZDROJE_DNU, kotva_mimo_retenci
from heslar.ruian_sync.zamek import RUIAN_SYNC_LOCK_KEY, ruian_sync_lock  # noqa: F401 – reexport
from historie.models import Historie
from lokalita.models import Lokalita
from pas.models import SamostatnyNalez, UzivatelSpoluprace
from projekt.models import Projekt
from services.mailer import Mailer
from uzivatel.models import Organizace, User, UserNotificationType
from xml_generator.generator import sdilena_fk_cache
from xml_generator.models import ModelWithMetadata

import redis

logger = logging.getLogger(__name__)

IMPORT_DATA_EXPIRATION_SECONDS = 6 * 60 * 60  # 6 hodin — retence reportu po ukončení úlohy
IMPORT_DATA_RUNNING_TTL_SECONDS = 48 * 60 * 60  # 48 hodin — maximální očekávaná délka importu
IMPORT_DATA_AWAITING_APPROVAL_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 dní — maximální doba pro schválení validace

# Procentuální checkpointy sjednoceného progress baru importu (po dokončení dané fáze).
IMPORT_PROGRESS_PHASE_FAILED = 0
IMPORT_PROGRESS_PHASE_DATA_DONE = 25
IMPORT_PROGRESS_PHASE_HISTORY_DONE = 50
IMPORT_PROGRESS_PHASE_FEDORA_DONE = 75
IMPORT_PROGRESS_PHASE_FINISHED = 100

# Fáze životního cyklu importní úlohy (klíč ``import_data_phase_{job_id}``).
IMPORT_PHASE_VALIDATING = "validating"
IMPORT_PHASE_AWAITING_APPROVAL = "awaiting_approval"
IMPORT_PHASE_IMPORTING = "importing"
IMPORT_PHASE_FINISHED = "finished"
IMPORT_PHASE_STOPPED = "stopped"
IMPORT_PHASE_CANCELED = "canceled"
IMPORT_PHASE_FAILED = "failed"
IMPORT_TERMINAL_PHASES = (
    IMPORT_PHASE_FINISHED,
    IMPORT_PHASE_STOPPED,
    IMPORT_PHASE_CANCELED,
    IMPORT_PHASE_FAILED,
)

# Diskriminátor terminální fáze ``failed`` (klíč ``import_data_failure_reason_{job_id}``).
IMPORT_FAILURE_REASON_VALIDATION_REJECTED = "validation_rejected"
IMPORT_FAILURE_REASON_ERROR = "error"

# Záznam nemá Fedora cíl vůbec (na rozdíl od ``fedora_waiting_data_import`` — ten na cíl jen čeká).
# Sdíleno mezi hlavním per-záznamovým listem a listem ``Fedora`` (řádky bez skutečného pokusu
# o aktualizaci — zákaznický požadavek, transaction_uid zůstává prázdné).
FEDORA_SKIPPED_ID = "cron.tasks.run_data_import.fedora_skipped"

# Suffix pro Redis klíče, jejichž hodnota je překladové ID nebo obálka ``{id, params}``.
TRANSLATABLE_KEY_SUFFIX = "_tr"

# Suffixy per-job datových klíčů importní úlohy (bez sufixu ``_{job_id}``). Jedinný zdroj pravdy
# sdílený validačním taskem (persist/expire), importním taskem (terminální finally) a view
# (``_expire_import_data_keys``). Nový per-job klíč se přidává pouze sem.
IMPORT_DATA_JOB_KEY_SUFFIXES = (
    "import_data_validation_details",
    "import_data_validation_ids",
    "import_data_validation_progress",
    "import_data_validation_total",
    "import_data_invalid_records",
    "import_data_failure_reason",
    "import_data_count",
    "import_data_valid",
    "import_data_organization_record_ids",
    "import_data_phase",
    "import_data_primary_keys",
    "import_data_files",
    f"import_data_history_record_result{TRANSLATABLE_KEY_SUFFIX}",
    f"import_fedora_result{TRANSLATABLE_KEY_SUFFIX}",
    f"import_fedora_target_results{TRANSLATABLE_KEY_SUFFIX}",
    "import_data_progress",
    f"import_data_progress_details{TRANSLATABLE_KEY_SUFFIX}",
    "import_data_progress_ids",
    "import_data_history_progress",
    "import_data_history_total",
    "import_data_fedora_progress",
    "import_data_fedora_total",
    "import_data_files_progress",
    "import_data_files_total",
    f"import_data_status_message{TRANSLATABLE_KEY_SUFFIX}",
    "import_performed_action",
    "import_stop_when_error",
    "import_null_values",
    "import_data_user",
    "import_data_lock_token",
    "import_data_stop",
    "import_data_report_path",
    "import_data_report_saved_path",
)

# Jak často validační task aktualizuje textový stav průběhu. Výsledky se přidávají po řádcích do
# ``import_data_validation_details`` a report je rekonstruuje až při čtení.
VALIDATION_REDIS_UPDATE_INTERVAL = 50
IMPORT_DATA_RECORD_READ_BATCH_SIZE = 500


class RedisResultFlushThrottle:
    """Časové omezení průběžných zápisů celých map výsledků importu do Redisu.

    Mapy výsledků celého běhu se zapisují vcelku, proto se průběžně přepisují nejvýš jednou za interval,
    aby jejich serializace nerostla s kvadrátem počtu řádků. Konečný stav zapisuje každá fáze po svém
    dokončení. Interval nastavuje ``REDIS_RESULT_FLUSH_SECONDS`` v nastavení importu.
    """

    def __init__(self, interval_seconds):
        """Začne měřit interval od okamžiku vytvoření.

        :param interval_seconds: Nejkratší doba mezi dvěma průběžnými zápisy v sekundách.
        """
        self.interval_seconds = interval_seconds
        self.flushed_at = time.monotonic()

    def should_flush(self):
        """Vrátí, zda od posledního zápisu uplynul nastavený interval.

        Při kladné odpovědi si zaznamená aktuální čas jako okamžik zápisu, volající pak mapu zapíše.

        :return: ``True``, pokud má volající mapu zapsat; jinak ``False``.
        """
        now = time.monotonic()
        if now - self.flushed_at < self.interval_seconds:
            return False
        self.flushed_at = now
        return True


def _decode_staged_import_record(serialized_record):
    """Vrátí mapper a datovou část obálky importního záznamu uloženého v Redis."""
    envelope = json.loads(serialized_record)
    mapper_class = ImportModelMapper.get_import_data_mapper(envelope["__file_name"])
    payload = dict(envelope)
    payload.pop("__file_name")
    return mapper_class, payload


# Standardizační pravidlo: do Redis se ukládají pouze ID překladových řetězců (nikoli přeložené
# texty); překlad se provádí až na straně čtenáře (``DataImportProgress`` /
# ``DataImportProgressReportView``) v locale přihlášeného admina. Klíče, které drží překladové
# ID (případně obálku ``{id, params}`` pro parametrizované zprávy), mají suffix ``_tr``, takže je
# z názvu klíče poznat, že hodnotu je třeba před zobrazením přeložit.


def translation_value(message_id: str, raw: bool = False, **params) -> str:
    """Zabalí překladové ID (a případné parametry) pro uložení do Redis.

    Pro zprávy bez parametrů vrací přímo ID (plain string) — běžný případ. Pro parametrizované
    zprávy vrací JSON obálku ``{"id": <id>, "params": {...}}``, kterou čtenář rozbalí a interpoluje
    po překladu. Nikdy nevolá ``_()`` — překlad probíhá až na straně čtenáře.

    Pro výjimky, jejichž zpráva je složena za běhu (např. ``str(err)`` z mapperů), použijte
    ``raw=True``: obálka ``{"id": "cron.tasks.run_data_import.error.raw", "params": {"message": ...},
    "raw": true}`` se na čtenáři vrátí doslova bez překladu. ``raw`` je zde samostatný keyword
    argument (ne součást ``params``), aby v obálce skončil na nejvyšší úrovni, kde ho čtenář hledá.

    :param message_id: ID překladového řetězce (dotted key, např.
        ``cron.tasks.run_data_import.finished``).
    :param raw: Pokud ``True``, obálka nese příznak ``raw`` na nejvyšší úrovni a čtenář zprávu
        vrátí doslova (``params["message"]``) bez volání ``_()``.
    :param params: Parametry pro interpolaci přeloženého řetězce (např. ``n``, ``total``). Pro
        výjimku použijte ``raw=True`` a ``message=<str(err)>``.
    :return: Hodnota připravená k zápisu do Redis (ID nebo JSON obálka).
    """
    if raw:
        return json.dumps({"id": message_id, "params": params, "raw": True})
    if not params:
        return message_id
    return json.dumps({"id": message_id, "params": params})


def import_error_translation_value(err: Exception) -> str:
    """Převede chybu importu na hodnotu pro Redis, kterou přeloží až čtenář.

    Chyba s překladovým ID (``ImportDataError.message_id``) se uloží jako ID s parametry, takže se přeloží
    v jazyce čtenáře a nezávisí na překladech načtených workerem. Ostatní chyby se uloží jako text výjimky.

    :param err: Zachycená výjimka.
    :return: Hodnota pro Redis (obálka ``{id, params}`` nebo text výjimky).
    """
    message_id = getattr(err, "message_id", None)
    if message_id is None:
        return str(err)
    return translation_value(message_id, **{name: str(value) for name, value in err.message_params.items()})


# Registry všech překladových ID, která se ukládají do Redis (přes ``translation_value`` nebo jako
# bare ID do ``_tr`` klíčů / ``validation_result`` / ``additional_info_tr``). Každé ID je zabaleno
# do ``_()``, aby ho ``makemessages``/``xgettext`` extrahoval do .po souborů — hodnoty se nepoužívají
# za běhu (Redis stále dostává pouze bare ID přes ``translation_value``), slouží výhradně jako zdroj
# pro extrakci překladů. Při přidání nového překladového ID ho přidejte do ``TRANSLATABLE_MESSAGE_IDS``,
# jinak zůstane nepřeloženo (``translate_status_value`` vrátí na čtenáři neaplikovaný key doslova).
TRANSLATABLE_MESSAGE_IDS = (
    _("cron.tasks.run_data_import.validating"),
    _("cron.tasks.run_data_import.validating_progress"),
    _("cron.tasks.run_data_import.stopped_by_user"),
    _("cron.tasks.run_data_import.failed_lock_lost"),
    _("cron.tasks.run_data_import.failed_lock_acquisition"),
    _("cron.tasks.run_data_import.failed_during_data_import"),
    _("cron.tasks.run_data_import.importing_record_data"),
    _("cron.tasks.run_data_import.deleting_files_progress"),
    _("cron.tasks.run_data_import.saving_report"),
    _("cron.tasks.run_data_import.committing_data"),
    _("cron.tasks.run_data_import.success"),
    _("cron.tasks.run_data_import.file"),
    _("cron.tasks.run_data_import.file_removed"),
    _("cron.tasks.run_data_import.rolled_back"),
    _("cron.tasks.run_data_import.creating_history_records"),
    _("cron.tasks.run_data_import.creating_history_records_progress"),
    _("cron.tasks.run_data_import.history_record_skipped"),
    _("cron.tasks.run_data_import.history_record_created"),
    _("cron.tasks.run_data_import.history_record_created_for"),
    _("cron.tasks.run_data_import.failed_during_history"),
    _("cron.tasks.run_data_import.history_record_error"),
    _("cron.tasks.run_data_import.updating_fedora_records"),
    _("cron.tasks.run_data_import.updating_fedora_records_progress"),
    _("cron.tasks.run_data_import.fedora_skipped"),
    _("cron.tasks.run_data_import.fedora_waiting_data_import"),
    _("cron.tasks.run_data_import.fedora_record"),
    _("cron.tasks.run_data_import.fedora_error"),
    _("cron.tasks.run_data_import.fedora_delete_commit_failed"),
    _("cron.tasks.run_data_import.fedora_target_success"),
    _("cron.tasks.run_data_import.fedora_target_created"),
    _("cron.tasks.run_data_import.fedora_target_error"),
    _("cron.tasks.run_data_import.fedora_target_skipped"),
    _("cron.tasks.run_data_import.fedora_target_unattempted"),
    _("cron.tasks.run_data_import.failed_during_fedora"),
    _("cron.tasks.run_data_import.finalizing"),
    _("cron.tasks.run_data_import.file_import.validating_directory_settings"),
    _("cron.tasks.run_data_import.import_directory_not_configured"),
    _("cron.tasks.run_data_import.file_import.connected"),
    _("cron.tasks.run_data_import.file_name_exists_insert"),
    _("cron.tasks.run_data_import.file_name_exists_update"),
    _("cron.tasks.run_data_import.file_not_found_in_directory"),
    _("cron.tasks.run_data_import.cannot_read_from_directory"),
    _("cron.tasks.run_data_import.importing_distribution"),
    _("cron.tasks.run_data_import.importing_file"),
    _("cron.tasks.run_data_import.file_mime_type"),
    _("cron.tasks.run_data_import.failed_missing_repository_uuid"),
    _("cron.tasks.run_data_import.failed_mime_unsupported"),
    _("cron.tasks.run_data_import.failed_mime_extension_mismatch"),
    _("cron.tasks.run_data_import.failed_mime_not_allowed"),
    _("cron.tasks.run_data_import.finished"),
    _("cron.tasks.run_data_import.finished_with_skipped_files"),
    _("cron.tasks.run_data_import.finished_with_errors"),
    _("cron.tasks.run_data_import.cancelled"),
    _("cron.tasks.run_data_import.validation_rejected"),
    _("cron.tasks.run_data_import.validation_done"),
    _("cron.tasks.run_data_import.reset_by_admin"),
    _("core.admin.import_data.record_valid"),
    _("core.admin.import_data.error.unexpected_row_error"),
    _("core.admin.import_data.error.virus_found"),
    _("core.admin.import_data.error.zip_too_large"),
    _("core.admin.import_data.error.bad_zip_file"),
)


class SouborMissingRepositoryUuidError(RuntimeError):
    """Vyvoláno při pokusu o UPDATE binárního souboru, jehož ``repository_uuid`` je None.

    Indikuje poškozená data: záznam ``Soubor`` existuje v DB, ale nemá přiřazený
    Fedora UUID, tedy binární soubor v repositáři neexistuje nebo nebyl nikdy nahrán.
    """

    def __init__(self, soubor_pk, nazev):
        """
        Inicializuje instanci třídy.

        :param soubor_pk: Primární klíč záznamu ``Soubor`` s chybějícím ``repository_uuid``.
        :param nazev: Název souboru, u nějž chybí ``repository_uuid``.
        """
        self.soubor_pk = soubor_pk
        self.nazev = nazev
        super().__init__(
            "Soubor pk={} nazev={!r} has no repository_uuid — record is corrupted".format(soubor_pk, nazev)
        )


class SouborMimeUnsupportedError(RuntimeError):
    """Vyvoláno při importu souboru, jehož detekovaný MIME typ aplikace nepodporuje.

    Indikuje MIME typ mimo mapu podporovaných formátů ``Soubor.MIME_TO_EXTENSIONS``.
    """

    def __init__(self, nazev, mime_type):
        """
        Inicializuje instanci třídy.

        :param nazev: Název importovaného souboru.
        :param mime_type: MIME typ detekovaný z obsahu souboru.
        """
        self.nazev = nazev
        self.mime_type = mime_type
        super().__init__("Soubor nazev={!r}: detected mime type {!r} is not supported".format(nazev, mime_type))


class SouborMimeExtensionMismatchError(RuntimeError):
    """Vyvoláno při importu souboru, jehož přípona neodpovídá MIME typu detekovanému z obsahu.

    Indikuje přejmenovaný soubor (např. JPEG uložený s příponou ``.tif``), jehož import
    by vedl k nekonzistenci mezi názvem a skutečným obsahem souboru.
    """

    def __init__(self, nazev, extension, mime_type):
        """
        Inicializuje instanci třídy.

        :param nazev: Název souboru, u nějž byla zjištěna neshoda.
        :param extension: Přípona odvozená z názvu souboru.
        :param mime_type: MIME typ detekovaný z obsahu souboru.
        """
        self.nazev = nazev
        self.extension = extension
        self.mime_type = mime_type
        super().__init__(
            "Soubor nazev={!r}: extension {!r} does not match detected mime type {!r}".format(
                nazev, extension, mime_type
            )
        )


class SouborMimeNotAllowedError(RuntimeError):
    """Vyvoláno při importu souboru, jehož MIME typ není povolen pro typ navázaného záznamu.

    Whitelisty povolených MIME typů odpovídají kontrole ``Soubor.check_mime_for_url``
    používané při uživatelském uploadu.
    """

    def __init__(self, nazev, mime_type, navazany_ident_cely):
        """
        Inicializuje instanci třídy.

        :param nazev: Název importovaného souboru.
        :param mime_type: MIME typ detekovaný z obsahu souboru.
        :param navazany_ident_cely: Identifikátor navázaného záznamu, pro který MIME typ není povolen.
        """
        self.nazev = nazev
        self.mime_type = mime_type
        self.navazany_ident_cely = navazany_ident_cely
        super().__init__(
            "Soubor nazev={!r}: mime type {!r} is not allowed for record {!r}".format(
                nazev, mime_type, navazany_ident_cely
            )
        )


class FedoraTargetWriteError(Exception):
    """
    Zápis jednoho cíle Fedora fáze importu selhal.

    Nese původní výjimku, záznam a selhanou transakci, aby hlavní vlákno mohlo chybu zapsat do reportu
    stejně jako dřívější sériová smyčka.
    """

    def __init__(self, error, record, fedora_transaction):
        """
        Inicializuje výjimku.

        :param error: Původní výjimka zápisu.
        :param record: Zapisovaný záznam, nebo ``None``, pokud se ho nepodařilo načíst.
        :param fedora_transaction: Transakce, ve které zápis selhal, nebo ``None``.
        """
        super().__init__(str(error))
        self.error = error
        self.record = record
        self.fedora_transaction = fedora_transaction


class ImportLockLostError(RuntimeError):
    """Vyvoláno, když ``refresh_import_lock`` zjistí, že importní lock byl ztracen.

    Použito jako sentinel, aby vnější ``except Exception`` v ``run_data_import`` mohl
    rozlišit ztrátu zámku od ostatních selhání během importu dat a nastavil
    konkrétní status message ``failed_lock_lost``.
    """


@shared_task
def send_notifications_enz():
    """
    Každý den zkontrolovat a případně odeslat upozornění uživatelům na základě pole projekt.datum_odevzdani_NZ,

    pokud je projekt ve stavu <P5 a zároveň:
    -- pokud [dnes] + 90 dní = datum_odevzdani_NZ => email E-NZ-01
    -- pokud [dnes] - 1 den = datum_odevzdani_NZ => email E-NZ-02
    """
    try:
        logger.debug("cron.tasks.send_notifications_enz.do.start")
        Mailer.send_enz01()
        logger.debug("cron.tasks.send_notifications.do.send_enz_01.end")
        Mailer.send_enz02()
        logger.debug("cron.tasks.send_notifications_enz.do.end")
    except Exception as err:
        logger.error(
            "cron.tasks.send_notifications_enz.do.error", extra={"error": str(err), "traceback": traceback.format_exc()}
        )


@shared_task
def send_notification_enz03():
    """
    Kontrola a odeslání emailů E-NZ-03 pro akce čekající na archivaci déle než 90 dní.
    """
    try:
        logger.debug("cron.tasks.send_notification_enz03.do.start")
        Mailer.send_enz03()
        logger.debug("cron.tasks.send_notification_enz03.do.end")
    except Exception as err:
        logger.error(
            "cron.tasks.send_notification_enz03.do.error",
            extra={"error": str(err), "traceback": traceback.format_exc()},
        )


@shared_task
def send_notifications_en():
    """Každý den kontrola a odeslání emailů E-N-01 a E-N-02"""
    try:
        logger.debug("cron.tasks.send_notifications_en.do.start")
        dataEn01 = Mailer.get_en01_data()
        for email, projekt_ident_list in dataEn01.items():
            Mailer.send_en01(email, projekt_ident_list)
        dataEn02 = Mailer.get_en02_data()
        for email, projekt_ident_list in dataEn02.items():
            Mailer.send_en02(email, projekt_ident_list)
        logger.debug("cron.tasks.send_notifications_en.do.end")
    except Exception as err:
        logger.error(
            "cron.tasks.send_notifications_en.do.error", extra={"error": str(err), "traceback": traceback.format_exc()}
        )


#: Za kolik sekund se periodická úloha odložená kvůli běžícímu importu zkusí znovu.
DATA_IMPORT_GUARD_RETRY_COUNTDOWN_SECONDS = 15 * 60
#: Kolikrát se periodická úloha během importu nejvýš odloží, než se běh vynechá.
DATA_IMPORT_GUARD_MAX_RETRIES = 8


def skip_while_data_import_running(task_func):
    """
    Dekorátor periodické úlohy: během zapisující fáze importu dat se úloha odloží, případně vynechá.

    Spuštěná jako Celery úloha se odloží o ``DATA_IMPORT_GUARD_RETRY_COUNTDOWN_SECONDS``, nejvýš
    ``DATA_IMPORT_GUARD_MAX_RETRIES``krát; potom (a při přímém volání) se běh jen zaloguje a vynechá.
    Úlohy vybírají práci podle stavu dat, takže vynechaný běh dohoní další plánovaný běh. Zaseknutý
    import úlohy neblokuje trvale: ``RedisConnector.is_data_import_running`` platí jen s živým zámkem
    importu, který má TTL.

    :param task_func: Funkce periodické úlohy.
    :return: Obalená funkce.
    """

    @functools.wraps(task_func)
    def wrapper(*args, **kwargs):
        """Spustí úlohu, pokud právě nezapisuje import dat; jinak ji odloží nebo vynechá."""
        if not RedisConnector.is_data_import_running(RedisConnector.get_connection()):
            return task_func(*args, **kwargs)
        if (
            current_task
            and not current_task.request.called_directly
            and current_task.request.retries < DATA_IMPORT_GUARD_MAX_RETRIES
        ):
            logger.info("cron.tasks.deferred_during_data_import", extra={"task": task_func.__name__})
            raise current_task.retry(
                countdown=DATA_IMPORT_GUARD_RETRY_COUNTDOWN_SECONDS, max_retries=DATA_IMPORT_GUARD_MAX_RETRIES
            )
        logger.info("cron.tasks.skipped_during_data_import", extra={"task": task_func.__name__})
        return None

    return wrapper


#: Počet pokusů o zpracování jednoho projektu při konfliktu Fedora transakcí (HTTP 409).
FEDORA_CONFLICT_MAX_ATTEMPTS = 3
#: Základní prodleva mezi pokusy v sekundách; před n-tým opakováním se čeká ``n`` násobek.
FEDORA_CONFLICT_RETRY_DELAY_SECONDS = 5


class _ProjectLockedError(Exception):
    """Řádek projektu drží jiná transakce, takže ho cron v tomto běhu přeskočí."""


def _last_cancellation_date(projekt):
    """
    Vrátí datum posledního zrušení projektu z jeho historie.

    :param projekt: Projekt, jehož historie se prohledává.
    :return: Datum a čas nejnovější změny typu ``RUSENI_PROJ`` nebo ``RUSENI_STARE_PROJ``; ``None``, pokud projekt
        nemá historii nebo v ní zrušení není.
    """
    if projekt.historie is None:
        return None
    return (
        projekt.historie.historie_set.filter(typ_zmeny__in=(RUSENI_PROJ, RUSENI_STARE_PROJ))
        .order_by("-datum_zmeny")
        .values_list("datum_zmeny", flat=True)
        .first()
    )


def _process_project_in_fedora_transaction(projekt_pk, is_pending, apply_changes, log_prefix):
    """
    Zpracuje jeden projekt jako jednu transakci DB a Fedory a při konfliktu Fedory ji zopakuje.

    Změny v DB a požadavky na Fedoru (včetně uložení metadat projektu) probíhají uvnitř
    ``transaction.atomic()``. Metadata se proto ukládají přímo, ne přes ``transaction.on_commit``:
    chyba Fedory tak vrátí zpět i DB a projekt zůstane nezměněný a vybere se při dalším běhu.
    Fedora transakce se uzavře až po commitu DB. Při chybě konektor Fedora transakci vrací zpět sám.

    Projekt se načítá s ``select_for_update()`` až uvnitř atomic bloku a stav ověřuje ``is_pending``
    pod zámkem řádku. Souběžná změna projektu (např. vrácení zrušeného projektu) tak buď proběhne
    před ověřením, nebo počká na commit; mezi ověřením a zápisem se nemůže vklínit.
    Zámek řádku se drží po dobu požadavků do Fedory (u souborů a metadat jsou limity až stovky sekund
    na jedno volání). Je to záměrná cena za atomicitu: dávka zpracovává projekty jeden po druhém a zámek
    se týká jen aktuálního projektu. Zámek se bere s ``nowait``: pokud řádek drží jiná transakce
    (např. uživatel právě vrací projekt), projekt se v tomto běhu přeskočí s logem ``locked_skipped``
    a vybere se při dalším běhu, takže cron ani požadavek uživatele na sebe nečekají do ``statement_timeout``.

    Snapshot projektu v Redis se po commitu obnoví znovu, protože úloha zařazená signálem při
    ``item.save()`` mohla číst ještě nepotvrzený stav.

    Ztráta spojení s DB ukončí celý běh (výjimka se nechá propadnout): se spojením zaniká i advisory zámek
    úlohy a pokračování bez zámku by umožnilo souběh dvou běhů.

    Při HTTP 409 (záznam mění jiná transakce) se projekt načte znovu a zkusí se až
    ``FEDORA_CONFLICT_MAX_ATTEMPTS`` krát. Každá jiná chyba se zaloguje a vrátí ``False``,
    takže se nepřeruší zpracování dalších projektů.

    :param projekt_pk: Primární klíč zpracovávaného projektu.
    :param is_pending: Funkce ``is_pending(projekt) -> bool``, která na čerstvě načteném projektu ověří,
        že ještě čeká na zpracování (jiný běh ho mohl mezitím zpracovat).
    :param apply_changes: Funkce ``apply_changes(projekt)``, která provede změny dat projektu a jeho souborů.
    :param log_prefix: Prefix logovacích zpráv úlohy.
    :return: ``True``, pokud byl projekt zpracován; ``False``, pokud byl přeskočen nebo zpracování selhalo.
    """
    for attempt in range(1, FEDORA_CONFLICT_MAX_ATTEMPTS + 1):
        fedora_transaction = None
        db_committed = False
        try:
            with transaction.atomic():
                try:
                    item: Projekt = Projekt.objects.select_for_update(nowait=True).get(pk=projekt_pk)
                except OperationalError as err:
                    if is_lock_not_available(err):
                        raise _ProjectLockedError(projekt_pk) from err
                    raise
                if not is_pending(item):
                    logger.debug(f"{log_prefix}.do.project.skipped", extra={"projekt": item.ident_cely})
                    return False
                fedora_transaction = FedoraTransaction()
                item.active_transaction = fedora_transaction
                logger.debug(
                    f"{log_prefix}.do.project",
                    extra={"projekt": item.ident_cely, "transaction": fedora_transaction.uid, "attempt": attempt},
                )
                apply_changes(item)
                # Metadata ukládáme sami uvnitř atomic bloku, viz docstring; signál je proto potlačen.
                item.suppress_signal = True
                item.save()
                if item.hlavni_katastr in item.katastry.all():
                    item.katastry.remove(item.hlavni_katastr)
                item.save_metadata(fedora_transaction)
            db_committed = True
            _refresh_projekt_redis_snapshot(projekt_pk, log_prefix)
            fedora_transaction.mark_transaction_as_closed()
            return True
        except _ProjectLockedError:
            logger.warning(f"{log_prefix}.do.project.locked_skipped", extra={"projekt_pk": projekt_pk})
            return False
        except FedoraUpdatedByAnotherTransactionError as err:
            _rollback_fedora_transaction_quietly(fedora_transaction)
            if attempt < FEDORA_CONFLICT_MAX_ATTEMPTS:
                logger.warning(
                    f"{log_prefix}.do.project.conflict_retry",
                    extra={"projekt_pk": projekt_pk, "attempt": attempt, "error": str(err)},
                )
                time.sleep(FEDORA_CONFLICT_RETRY_DELAY_SECONDS * attempt)
                continue
            logger.error(
                f"{log_prefix}.do.project.error",
                extra={"projekt_pk": projekt_pk, "error": str(err), "attempts": attempt, "db_committed": db_committed},
            )
            return False
        except Exception as err:
            _rollback_fedora_transaction_quietly(fedora_transaction)
            if isinstance(err, (OperationalError, InterfaceError)) and not connection.is_usable():
                # Se spojením zaniká i session advisory zámek úlohy, takže v běhu bez zámku se nepokračuje.
                logger.error(f"{log_prefix}.do.project.connection_lost", extra={"projekt_pk": projekt_pk})
                raise
            logger.error(
                f"{log_prefix}.do.project.error",
                extra={
                    "projekt_pk": projekt_pk,
                    "error": str(err),
                    "traceback": traceback.format_exc(),
                    "db_committed": db_committed,
                },
            )
            return False
    return False


def _refresh_projekt_redis_snapshot(projekt_pk, log_prefix):
    """
    Zařadí obnovu Redis snapshotu projektu po commitu DB transakce.

    Úloha zařazená signálem při ``item.save()`` uvnitř atomic bloku mohla přečíst ještě nepotvrzený stav
    a zapsat do Redis starou hodnotu. Chyba při zařazení se jen zaloguje, protože DB změna je už potvrzená.

    :param projekt_pk: Primární klíč projektu, jehož snapshot se má obnovit.
    :param log_prefix: Prefix logovacích zpráv úlohy.
    """
    try:
        update_single_redis_snapshot.delay("Projekt", projekt_pk)
    except Exception as err:
        logger.warning(
            f"{log_prefix}.do.project.snapshot_refresh_failed", extra={"projekt_pk": projekt_pk, "error": str(err)}
        )


def _rollback_fedora_transaction_quietly(fedora_transaction):
    """
    Vrátí zpět Fedora transakci, pokud ještě běží, a případnou chybu jen zaloguje.

    Konektor transakci při chybě požadavku vrací sám; opakované volání je neškodné, protože
    ``rollback_transaction`` už zrušenou ani potvrzenou transakci neodesílá znovu.

    :param fedora_transaction: Transakce k vrácení zpět nebo ``None``, když ještě nevznikla.
    """
    if fedora_transaction is None:
        return
    try:
        fedora_transaction.rollback_transaction()
    except Exception as err:
        logger.warning("cron.tasks.rollback_fedora_transaction_quietly.failed", extra={"error": str(err)})


@shared_task
@skip_while_data_import_running
def delete_personal_data_canceled_projects():
    """
    Rok po zrušení projektu nahradit související údaje v tabulce oznamovatel řetězcem “RRRR-MM-DD: údaj odstraněn”,

    kromě pole projekt.oznamovatel + odstranit projektovou dokumentaci a vytvořit log (jako při archivaci projektu).

    Pole ``Oznamovatel.oznamovatel`` (jméno nebo označení oznamovatele) se záměrně nepřepisuje: základní údaje
    mají zůstat k dispozici i po anonymizaci ostatních osobních údajů.

    Projekt, který byl po zrušení vrácen a znovu zrušen, se zpracuje až rok po posledním zrušení.

    Úloha trvá hodiny, proto běží pod zámkem ``cron.zamek.cron_task_lock``; druhá instance se přeskočí.
    Každý projekt se zpracovává samostatně v :func:`_process_project_in_fedora_transaction`.
    """
    log_prefix = "core.cron.delete_personal_data_canceled_projects"
    try:
        with cron_task_lock(LOCK_DELETE_PERSONAL_DATA_CANCELED_PROJECTS) as lock_acquired:
            if not lock_acquired:
                logger.warning(f"{log_prefix}.do.already_running")
                return
            logger.debug(f"{log_prefix}.do.start")
            deleted_string = UDAJ_ODSTRANEN
            today = datetime.datetime.now().date()
            year_ago = today - datetime.timedelta(days=365)
            deleted_value = f"{today.strftime('%Y-%m-%d')}: {deleted_string}"
            project_pks = list(
                Projekt.objects.filter(stav=PROJEKT_STAV_ZRUSENY)
                .filter(~Q(oznamovatel__email__icontains=deleted_string))
                .filter(
                    Q(historie__historie__typ_zmeny__in=(RUSENI_PROJ, RUSENI_STARE_PROJ))
                    & Q(historie__historie__datum_zmeny__lt=year_ago)
                )
                .distinct()
                .values_list("pk", flat=True)
            )

            def is_pending(item: Projekt) -> bool:
                """Ověří, že projekt je zrušený naposledy před více než rokem a jeho oznamovatel ještě nebyl anonymizován."""
                if item.stav != PROJEKT_STAV_ZRUSENY or not item.has_oznamovatel():
                    return False
                if deleted_string in (item.oznamovatel.email or ""):
                    return False
                last_cancel = _last_cancellation_date(item)
                return last_cancel is not None and last_cancel.date() < year_ago

            def apply_changes(item: Projekt):
                """Přepíše údaje oznamovatele a odstraní projektovou dokumentaci."""
                item.oznamovatel.email = deleted_value
                item.oznamovatel.adresa = deleted_value
                item.oznamovatel.odpovedna_osoba = deleted_value
                item.oznamovatel.telefon = deleted_value
                item.oznamovatel.poznamka = deleted_value
                item.oznamovatel.save()
                item.archive_project_documentation()

            for projekt_pk in project_pks:
                _process_project_in_fedora_transaction(projekt_pk, is_pending, apply_changes, log_prefix)
            logger.debug(f"{log_prefix}.do.end")
    except Exception as err:
        logger.error(f"{log_prefix}.do.error", extra={"error": str(err), "traceback": traceback.format_exc()})


@shared_task
@skip_while_data_import_running
def delete_reporter_data_ten_years():
    """
    Deset let po zápisu projektu smazat související záznam z tabulky oznamovatel + odstranit projektovou dokumentaci

    a vytvořit log (jako při archivaci projektu).

    Úloha běží pod zámkem ``cron.zamek.cron_task_lock``; druhá instance se přeskočí.
    Každý projekt se zpracovává samostatně v :func:`_process_project_in_fedora_transaction`.
    """
    log_prefix = "core.cron.delete_reporter_data_canceled_projects"
    try:
        with cron_task_lock(LOCK_DELETE_REPORTER_DATA_TEN_YEARS) as lock_acquired:
            if not lock_acquired:
                logger.warning(f"{log_prefix}.do.already_running")
                return
            logger.debug(f"{log_prefix}.do.start")
            today = datetime.datetime.now().date()
            ten_years_ago = today - datetime.timedelta(days=365 * 10)
            project_pks = list(
                Projekt.objects.filter(oznamovatel__isnull=False)
                .filter(typ_projektu=TYP_PROJEKTU_ZACHRANNY_ID)
                .filter(
                    Q(historie__historie__typ_zmeny__in=(ZAPSANI_PROJ, SCHVALENI_OZNAMENI_PROJ))
                    & Q(historie__historie__datum_zmeny__lt=ten_years_ago)
                )
                .distinct()
                .values_list("pk", flat=True)
            )

            def is_pending(item: Projekt) -> bool:
                """Ověří, že projekt je stále záchranný a oznamovatele ještě nemá smazaného."""
                return item.typ_projektu_id == TYP_PROJEKTU_ZACHRANNY_ID and item.has_oznamovatel()

            def apply_changes(item: Projekt):
                """Smaže oznamovatele a odstraní projektovou dokumentaci."""
                item.oznamovatel.delete()
                item.archive_project_documentation()
                item.oznamovatel = None

            for projekt_pk in project_pks:
                _process_project_in_fedora_transaction(projekt_pk, is_pending, apply_changes, log_prefix)
            logger.debug(f"{log_prefix}.do.end")
    except Exception as err:
        logger.error(f"{log_prefix}.do.error", extra={"error": str(err), "traceback": traceback.format_exc()})


@shared_task
@skip_while_data_import_running
def change_document_accessibility():
    """
    Každý den změnit přístupnost dokumentů, u kterých datum_zverejneni<=[dnes], a to na přístupnost stanovenou

    v hesláři organizace (podle vazby dokument.organizace), ale nikdy ne na vyšší přístupnost, než má nejlépe
    přístupný připojený archeologický záznam (tj. když mají připojené AZ C a D, bude mít dokument nejvýše C).
    """
    invalidate_model(Dokument)
    invalidate_model(Akce)

    try:
        logger.debug("core.cron.change_document_accessibility.do.start")
        documents = (
            Dokument.objects.filter(datum_zverejneni__lte=datetime.datetime.now().date())
            .annotate(
                min_pristupnost_razeni=Coalesce(
                    Min(F("casti__archeologicky_zaznam__pristupnost__razeni")), PRISTUPNOST_MIN_RAZENI
                )
            )
            .filter(
                Q(pristupnost__razeni__gt=F("min_pristupnost_razeni"))
                & Q(pristupnost__razeni__gt=F("organizace__zverejneni_pristupnost__razeni"))
            )
            .distinct()
        )
        for item in documents:
            item: Dokument
            pristupnost_razeni = item.organizace.zverejneni_pristupnost.razeni
            pristupnost_az = [
                x.archeologicky_zaznam.pristupnost.razeni
                for x in item.casti.all()
                if x.archeologicky_zaznam is not None
            ]
            if pristupnost_az:
                az_pristupnost_razeni = min(pristupnost_az)
                if pristupnost_razeni < az_pristupnost_razeni:
                    pristupnost_razeni = az_pristupnost_razeni
            pristupnost = (
                Heslar.objects.filter(nazev_heslare=HESLAR_PRISTUPNOST).filter(razeni=pristupnost_razeni).first()
            )
            save = False
            if item.pristupnost != pristupnost:
                item.pristupnost = pristupnost
                save = True
            if item.licence_id == DOKUMENT_LICENCE_NEZNAMA:
                item.licence = item.organizace.licence
                save = True
            if save:
                item.active_transaction = FedoraTransaction()
                item.close_active_transaction_when_finished = True
                item.save()
                logger.debug(
                    "core.cron.change_document_accessibility.do.dokument", extra={"ident_cely": item.ident_cely}
                )
        logger.debug("core.cron.change_document_accessibility.do.end")
    except Exception as err:
        logger.error("core.cron.change_document_accessibility.do.error", extra={"error": err})


@shared_task
@skip_while_data_import_running
def delete_unsubmited_projects():
    """
    Každý den smazat projekty ve stavu -1, které vznikly před více než 12 hodinami.

    Běží pod zámkem ``cron.zamek.cron_task_lock``; souběžná druhá instance se přeskočí.
    """
    with cron_task_lock(LOCK_DELETE_UNSUBMITED_PROJECTS) as lock_acquired:
        if not lock_acquired:
            logger.warning("core.cron.delete_unsubmited_projects.do.already_running")
            return
        logger.debug("core.cron.delete_unsubmited_projects.do.start")
        now_minus_12_hours = timezone.now() - datetime.timedelta(hours=12)
        projekt_query = (
            Projekt.objects.filter(stav=PROJEKT_STAV_VYTVORENY)
            .filter(historie__historie__datum_zmeny__lt=now_minus_12_hours)
            .distinct("id")
        )
        admin_user = User.objects.filter(pk=hesla_dynamicka.ADMIN_USER).first()
        for item in projekt_query:
            item: Projekt
            logger.debug("core.cron.delete_unsubmited_projects.delete_projekt", extra={"ident_cely": item.ident_cely})
            fedora_transaction = FedoraTransaction(main_record=item, transaction_user=admin_user, suppress_message=True)
            item.active_transaction = fedora_transaction
            item.deleted_by_user = admin_user
            try:
                con = FedoraRepositoryConnector(item, fedora_transaction)
                if con.container_exists():
                    # Vytvoří proxy /model/deleted/member/X-... ukazující na record/X-...
                    con.record_deletion()
                    # Tombstone record/X-...; /model/projekt/member/X-... zůstává nedotčen.
                    con.delete_container(delete_tombstone=False, delete_link=False)
                if isinstance(item.soubory, SouborVazby):
                    for item_file in item.soubory.soubory.all():
                        item_file.suppress_signal = True
                        item_file.delete()
                    item.soubory.delete()
                    item.soubory = None
                item.suppress_signal = True
                item.delete()
                fedora_transaction.mark_transaction_as_closed()
            except Exception as err:
                fedora_transaction.rollback_transaction()
                logger.error("core.cron.delete_unsubmited_projects.do.error", extra={"error": err})
        logger.debug("core.cron.delete_unsubmited_projects.do.end")


@shared_task
@skip_while_data_import_running
def cancel_old_projects():
    """
    Každý den převést na P8 projekty v P1 starší tří let, které mají plánované datum zahájení více než rok

    v minulosti. Do poznámky ke zrušení uvést “Automatické zrušení projektů starších tří let, u kterých již
    nelze očekávat zahájení.”

    Běží pod zámkem ``cron.zamek.cron_task_lock``; souběžná druhá instance se přeskočí.
    """
    try:
        with cron_task_lock(LOCK_CANCEL_OLD_PROJECTS) as lock_acquired:
            if not lock_acquired:
                logger.warning("core.cron.cancel_old_projects.do.already_running")
                return
            logger.debug("core.cron.cancel_old_projects.do.start")
            today_minus_3_years = timezone.now() - datetime.timedelta(days=365 * 3)
            today_minus_1_year = timezone.now() - datetime.timedelta(days=365)
            projects = (
                Projekt.objects.filter(stav=PROJEKT_STAV_ZAPSANY)
                .filter(typ_projektu=TYP_PROJEKTU_ZACHRANNY_ID)
                .filter(
                    Q(historie__historie__typ_zmeny__in=(ZAPSANI_PROJ, SCHVALENI_OZNAMENI_PROJ))
                    & Q(historie__historie__datum_zmeny__lt=today_minus_3_years)
                )
                .annotate(upper=Upper("planovane_zahajeni"))
                .filter(upper__lte=today_minus_1_year)
                .distinct()
            )
            cancelled_string = STARY_PROJEKT_ZRUSEN
            for project in projects:
                project: Projekt
                project.active_transaction = FedoraTransaction()
                project.set_zruseny(
                    User.objects.get(pk=hesla_dynamicka.ADMIN_USER), cancelled_string, RUSENI_STARE_PROJ
                )
                if project.typ_projektu.pk == TYP_PROJEKTU_ZACHRANNY_ID and project.has_oznamovatel():
                    rep_bin_file = project.create_cancel_confirmation_document(
                        User.objects.get(pk=hesla_dynamicka.ADMIN_USER)
                    )
                else:
                    rep_bin_file = None
                project.close_active_transaction_when_finished = True
                project.save()
                reason = STARY_PROJEKT_ZRUSEN
                if project.ident_cely[0] == OBLAST_CECHY:
                    Mailer.send_ep06a(project=project, reason=reason, rep_bin_file=rep_bin_file)
                else:
                    Mailer.send_ep06b(project=project, reason=reason, rep_bin_file=rep_bin_file)
                logger.debug("core.cron.cancel_old_projects.do.project", extra={"ident_cely": project.ident_cely})
            logger.debug("core.cron.cancel_old_projects.do.end")
    except Exception as err:
        logger.error("core.cron.cancel_old_projects.do.error", extra={"error": err})


@shared_task
def update_snapshot_fields():
    """Aktualizuje snapshot fields."""
    try:
        logger.debug("core.cron.update_snapshot_fields.do.start")
        for item in ExterniZdroj.objects.filter(
            (Q(autori_snapshot__isnull=True) & Q(externizdrojautor__isnull=False))
            | (Q(editori_snapshot__isnull=True) & Q(externizdrojeditor__isnull=False))
        ):
            item.suppress_signal = True
            item.save()
        for item in Dokument.objects.filter(
            (Q(autori_snapshot__isnull=True) & Q(dokumentautor__isnull=False))
            | (Q(osoby_snapshot__isnull=True) & Q(dokumentosoba__isnull=False))
        ):
            item: Dokument
            item.suppress_signal = True
            item.save()
        for item in Lokalita.objects.filter(
            Q(dalsi_katastry_snapshot__isnull=True) & Q(archeologicky_zaznam__katastry__isnull=False)
        ):
            item: Lokalita
            item.suppress_signal = True
            item.save()
        for item in Akce.objects.filter(Q(vedouci_snapshot__isnull=True) & Q(akcevedouci__isnull=False)):
            item: Akce
            item.suppress_signal = True
            item.set_snapshots()
        for item in Historie.objects.filter(organizace_snapshot__isnull=True):
            item: Historie
            item.suppress_signal = True
            item.save()
        logger.debug("core.cron.update_snapshot_fields.do.end")
    except Exception as err:
        logger.error("core.cron.update_snapshot_fields.do.error", extra={"error": err})


REDIS_SNAPSHOT_BATCH_SIZE = 1000


def _update_redis_snapshots_for_class(r, current_class, rewrite_existing):
    """
    Aktualizuje Redis snapshoty všech záznamů jedné třídy modelu.

    Záznamy se zpracovávají po dávkách ``REDIS_SNAPSHOT_BATCH_SIZE``: existence klíčů se ověří jedním
    pipeline voláním na dávku a chybějící (nebo při ``rewrite_existing`` všechny) snapshoty se vygenerují
    jednou tabulkou přes ``generate_redis_snapshots()`` a zapíšou jedním pipeline voláním.

    :param r: Spojení na Redis.
    :param current_class: Třída modelu s vlastností ``redis_snapshot_id`` a metodou ``generate_redis_snapshots()``.
    :param rewrite_existing: Pokud je ``True``, přepíše i existující klíče; jinak zapisuje jen chybějící.
    :return: N-tice (počet prošlých záznamů, počet zapsaných snapshotů).
    """
    pipe = r.pipeline()
    query = current_class.objects.all()
    if current_class in (Akce, Lokalita):
        # redis_snapshot_id čte ident_cely z archeologického záznamu
        query = query.select_related("archeologicky_zaznam")
    processed = 0
    changed = 0
    for batch in itertools.batched(iter_pk_chunks(query, REDIS_SNAPSHOT_BATCH_SIZE), REDIS_SNAPSHOT_BATCH_SIZE):
        processed += len(batch)
        if rewrite_existing:
            missing = batch
        else:
            for item in batch:
                pipe.exists(item.redis_snapshot_id)
            missing = [item for item, exists in zip(batch, pipe.execute()) if not exists]
        if not missing:
            continue
        for key, value in current_class.generate_redis_snapshots(missing).items():
            if rewrite_existing:
                pipe.delete(key)
            pipe.hset(key, mapping=value)
            changed += 1
        pipe.execute()
    return processed, changed


@shared_task
def update_all_redis_snapshots(rewrite_existing=False, classes=None):
    """
    Aktualizuje Redis snapshots pro všechny nebo vybrané třídy modelů.

    Záznamy se načítají po dávkách podle primárního klíče (viz ``core.utils.iter_pk_chunks``). Chyba při zpracování
    jedné třídy se zaloguje a pokračuje se další třídou; pokud některá třída selže, úloha na konci
    vyvolá ``RuntimeError``, aby byl běh v Celery označen jako neúspěšný.

    :param rewrite_existing: Pokud je ``True``, přepíše i existující záznamy v Redis. Výchozí hodnota je ``False``.
    :param classes: Volitelný seznam tříd modelů, pro které se mají Redis snapshot záznamy aktualizovat.
        Pokud není zadán, použijí se výchozí třídy
        (Akce, Projekt, Dokument, Lokalita, ExterniZdroj, UzivatelSpoluprace, SamostatnyNalez).
    :raises RuntimeError: Pokud zpracování alespoň jedné třídy selhalo.
    """
    logger.debug("cron.tasks.update_all_redis_snapshots.start")
    r = RedisConnector.get_connection()
    default_classes = (Akce, Projekt, Dokument, Lokalita, ExterniZdroj, UzivatelSpoluprace, SamostatnyNalez)
    classes_list = classes if classes is not None else default_classes
    failed_classes = []
    for current_class in classes_list:
        class_name = current_class.__name__
        logger.debug("cron.tasks.update_all_redis_snapshots.class_start", extra={"class_name": class_name})
        start = time.monotonic()
        try:
            processed, changed = _update_redis_snapshots_for_class(r, current_class, rewrite_existing)
        except Exception as err:
            failed_classes.append(class_name)
            logger.exception(
                "cron.tasks.update_all_redis_snapshots.class_error",
                extra={"class_name": class_name, "error": str(err), "duration_s": time.monotonic() - start},
            )
            continue
        logger.debug(
            "cron.tasks.update_all_redis_snapshots.class_end",
            extra={
                "class_name": class_name,
                "count": processed,
                "number": changed,
                "duration_s": time.monotonic() - start,
            },
        )
    logger.debug("cron.tasks.update_all_redis_snapshots.end", extra={"info": ", ".join(failed_classes)})
    if failed_classes:
        raise RuntimeError(f"update_all_redis_snapshots failed for: {', '.join(failed_classes)}")


@shared_task
def update_single_redis_snapshot(class_name: str, record_pk):
    """
    Aktualizuje single redis snapshot.

    :param class_name: Parametr ``class_name`` předává se do volání ``error()``, ovlivňuje větvení podmínek.
    :param record_pk: Identifikátor ``record_pk`` používaný pro dohledání cílového záznamu.
    """
    r = RedisConnector.get_connection()
    if class_name == "Akce":
        item = Akce.objects.get(pk=record_pk)
    elif class_name == "Projekt":
        item = Projekt.objects.get(pk=record_pk)
    elif class_name == "Dokument":
        item = Dokument.objects.get(pk=record_pk)
    elif class_name == "Lokalita":
        item = Lokalita.objects.get(pk=record_pk)
    elif class_name == "ExterniZdroj":
        item = ExterniZdroj.objects.get(pk=record_pk)
    elif class_name == "UzivatelSpoluprace":
        item = UzivatelSpoluprace.objects.get(pk=record_pk)
    elif class_name == "SamostatnyNalez":
        item = SamostatnyNalez.objects.get(pk=record_pk)
    else:
        logger.error("cron.tasks.update_single_redis_snapshot.unsupported_class_name", extra={"class_name": class_name})
        return
    key, value = item.generate_redis_snapshot()
    if key and value:
        r.hset(key, mapping=value)


@shared_task
def update_materialized_views():
    """Aktualizuje materialized views."""
    logger.debug("cron.tasks.update_materialized_views.start")

    query = (
        "REFRESH MATERIALIZED VIEW amcr_heat_pas_l1;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pas_l2;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pas_lx1;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pas_lx2;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pian_l1;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pian_l2;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pian_lx1;"
        "REFRESH MATERIALIZED VIEW amcr_heat_pian_lx2;"
        "REFRESH MATERIALIZED VIEW amcr_heat_projekt_l1;"
        "REFRESH MATERIALIZED VIEW amcr_heat_projekt_l2;"
        "REFRESH MATERIALIZED VIEW amcr_heat_projekt_lx1;"
        "REFRESH MATERIALIZED VIEW amcr_heat_projekt_lx2;"
    )
    cursor = connection.cursor()
    cursor.execute(query)
    logger.debug("cron.tasks.update_materialized_views.end")


@shared_task
def call_digiarchiv_update_task():
    """Zavolá URL digiarchívu pro spuštění aktualizace dat."""
    logger.debug("cron.tasks.call_digiarchiv_update_task.start")
    url = settings.DIGIARCHIV_UPDATE
    requests.get(url, timeout=10)
    logger.debug("cron.tasks.call_digiarchiv_update_task.end")


# Prefix klíče s unix časem poslední úlohy dokončené workerem; celý klíč je
# ``<prefix>:<hostname workeru>`` (např. ``celery_worker_last_task_done:worker1@amcr``).
# Čte ho healthcheck scripts/run-healthcheck_celery.sh (redis-cli GET), prefix musí zůstat shodný.
CELERY_WORKER_LAST_TASK_DONE_KEY_PREFIX = "celery_worker_last_task_done"


@task_postrun.connect
def record_celery_worker_task_done(task=None, **kwargs):
    """
    Po každé dokončené úloze (úspěšné i neúspěšné) zapíše do Redisu aktuální unix čas
    pod klíč ``CELERY_WORKER_LAST_TASK_DONE_KEY_PREFIX:<hostname workeru>``.

    Handler běží v potomkovi prefork poolu, který úlohu vykonal, takže klíč dokládá, že worker
    úlohy skutečně zpracovává, nejen že hlavní proces odpovídá na řídící příkazy. Klíč je
    oddělený pro každý worker, aby zdravý worker nezamaskoval zaseknutý. Signál se posílá ještě
    před odebráním požadavku ze zásobníku, takže ``task.request.hostname`` je k dispozici. Úlohy
    spuštěné mimo worker (bez hostname) se nezapisují. Chyba Redisu se jen zaloguje, aby
    neovlivnila výsledek úlohy.

    :param task: Instance dokončené úlohy (argument ``task`` signálu ``task_postrun``).
    :param kwargs: Ostatní argumenty signálu ``task_postrun`` (nepoužívají se).
    """
    hostname = getattr(getattr(task, "request", None), "hostname", None)
    if not hostname:
        return
    try:
        RedisConnector.get_connection().set(f"{CELERY_WORKER_LAST_TASK_DONE_KEY_PREFIX}:{hostname}", int(time.time()))
    except redis.RedisError as err:
        logger.warning("cron.tasks.record_celery_worker_task_done.redis_error", extra={"error": err})


@shared_task(ignore_result=True)
def celery_worker_liveness_ping():
    """
    Prázdná úloha, kterou beat posílá každé 2 minuty (``CELERY_BEAT_SCHEDULE``).

    Zajišťuje, že i nečinný worker pravidelně dokončí úlohu, a tím obnoví klíč
    ``CELERY_WORKER_LAST_TASK_DONE_KEY_PREFIX`` (handler ``record_celery_worker_task_done``). Počet jejích
    úspěšných běhů exportuje celery_exporter jako ``celery_task_succeeded_total``, nad kterým lze
    postavit alert v monitoringu. Výsledek se neukládá, aby nepřibývaly záznamy
    v ``django_celery_results``.
    """


def _import_cell_value(cell, null_values: frozenset):
    """
    Vrátí hodnotu buňky importovaného CSV, nebo ``None`` pro prázdnou buňku.

    Prázdná je buňka bez textu nebo jen s mezerami a buňka, jejíž text bez okolních mezer je jednou
    z hodnot, které admin zadal do pole ``null_values`` formuláře importu. Jiné texty se nemění,
    mezery kolem nich zůstávají.

    :param cell: Hodnota buňky načtená jako text (chybějící buňka na konci řádku je ``NaN``).
    :param null_values: Hodnoty pro prázdnou buňku zvolené ve formuláři importu.
    :return: Původní text buňky, nebo ``None``.
    """
    if not isinstance(cell, str):
        return None
    stripped = cell.strip()
    return None if not stripped or stripped in null_values else cell


def _db_copy_outcome(outcome) -> dict:
    """
    Převede výsledek úlohy kopie DB na serializovatelný slovník pro výsledek Celery úlohy.

    :param outcome: Výsledek :class:`core.db_copy.jobs.JobOutcome`.
    :return: Slovník ``started``, ``succeeded``, ``reason`` a ``warnings``.
    """
    return {
        "started": outcome.started,
        "succeeded": outcome.succeeded,
        "reason": outcome.reason,
        "warnings": outcome.warnings,
    }


@shared_task
def db_copy_refresh(trigger="manual"):
    """
    Obnoví průběžnou kopii DB (schéma ``aktualni``) z jednoho snapshotu produkce.

    Spouští ji superadmin tlačítkem „Obnovit nyní“ na stránce kopie DB; úloha nezačne, když běží hromadný
    import nebo jiná úloha kopie (sdílený zámek importu).

    :param trigger: Původ spuštění pro log (``manual`` nebo ``schedule``).
    :return: Výsledek úlohy, viz :func:`_db_copy_outcome`.
    """
    from core.db_copy import jobs

    return _db_copy_outcome(jobs.run_refresh(trigger=trigger))


@shared_task
def db_copy_snapshot(name):
    """
    Vytvoří pojmenovaný snapshot kopie DB jako samostatné schéma.

    :param name: Název snapshotu zadaný superadminem.
    :return: Výsledek úlohy, viz :func:`_db_copy_outcome`.
    """
    from core.db_copy import jobs

    return _db_copy_outcome(jobs.run_snapshot(name))


@shared_task
def db_copy_delete_snapshot(name):
    """
    Smaže pojmenovaný snapshot kopie DB; snapshoty se jinak nemažou.

    :param name: Název snapshotu.
    :return: Výsledek úlohy, viz :func:`_db_copy_outcome`.
    """
    from core.db_copy import jobs

    return _db_copy_outcome(jobs.delete_snapshot(name))


@shared_task(ignore_result=True)
def db_copy_schedule_tick():
    """
    Plánovač kopie DB, který beat spouští každých 15 minut (``CELERY_BEAT_SCHEDULE``).

    Spustí obnovu průběžné kopie, jakmile dnes uplynul čas z nastavení kopie a poslední úspěšná obnova
    skončila před ním; když obnova nemůže začít (běží import), zkusí to další tik.
    """
    from core.db_copy import jobs

    jobs.schedule_tick()


def _normalize_import_file_name(name: str) -> str:
    """
    Normalizuje název souboru ze ZIP archivu na formát pro porovnání s mapery.

    :param name: Původní cesta nebo název souboru ze ZIP archivu.
    :return: Název souboru bez adresáře, oříznutý o bílé znaky a převedený na malá písmena.
    """
    if "/" in name:
        name = name.split("/")[-1]
    return name.strip().lower()


def _format_import_primary_key(pk):
    """
    Převede primární klíč importovaného záznamu na text pro validační výstup.

    :param pk: Primární klíč z mapperu, typicky slovník složeného klíče nebo skalární hodnota.
    :return: Textová reprezentace klíče vhodná pro zobrazení ve validační tabulce.
    """
    if isinstance(pk, dict):
        return ", ".join("{}: {}".format(k, v) for k, v in pk.items())
    return str(pk)


def _model_to_comparable_dict(record) -> dict:
    """
    Vrátí hodnoty polí záznamu pro zjištění změny importem.

    Geometrie se převádí na EWKB, protože porovnání ``GEOSGeometry`` ignoruje souřadnici Z.

    :param record: Instance modelu.
    :return: Slovník ``model_to_dict`` s geometriemi jako EWKB.
    """
    return {
        name: bytes(value.ewkb) if isinstance(value, GEOSGeometry) else value
        for name, value in model_to_dict(record).items()
    }


def reset_import_job(redis_connector, job_id):
    """Ruční superuživatelský reset zaseklé importní úlohy: uvolní globální lock a úlohu ukončí.

    Určeno pro případ, kdy worker validační/importní úlohy zemřel (OOM/SIGKILL) a lock zůstal
    držený — jediná povolená obnova je tato ruční akce administrátora (žádný automatický reaper).
    Uvolnění locku je token-checked: pokud lock mezitím legitimně získala jiná úloha, je release
    no-op a cizí lock zůstane nedotčen. Postup zrcadlí terminální ``finally`` importních tasků:
    nastaví stop sentinel (případný živý zombie task se zastaví při nejbližší kontrole a sám
    zruší svou právě otevřenou DB transakci), fázi ``failed`` s důvodem ``error``, vyčistí
    ukazatel běžící úlohy uživatele i zpětný odkaz ``IMPORT_DATA_ACTIVE_JOB_KEY``, uvolní případný
    nastagovaný ZIP a per-job datové klíče pouze expiruje (report zůstane stažitelný).

    Aktivní validaci/import lze resetovat až po pěti minutách bez checkpointu workeru.
    Značka ``import_data_recent_progress`` má vlastní krátké TTL; nesmí se persistovat
    společně s daty reportu. Stáří není důkazem ukončení workeru.

    :param redis_connector: Dekódující Redis spojení.
    :param job_id: Identifikátor resetované importní úlohy.
    :return: Zda byl reset přijat; při nedávné aktivitě nebo terminální fázi vrací ``False``.
    """
    logger.warning("cron.tasks.reset_import_job.start", extra={"job_id": job_id})

    def job_key(key):
        return "{}_{}".format(key, job_id)

    def to_str(value):
        return value.decode("utf-8") if isinstance(value, bytes) else value

    # Check freshness and revoke ownership atomically against worker checkpoints and Start.
    if not RedisConnector.begin_import_reset(
        redis_connector, job_id, IMPORT_DATA_RUNNING_TTL_SECONDS, IMPORT_DATA_EXPIRATION_SECONDS
    ):
        return False

    redis_connector.set(job_key("import_data_phase"), IMPORT_PHASE_FAILED, ex=IMPORT_DATA_EXPIRATION_SECONDS)
    redis_connector.set(
        job_key("import_data_failure_reason"), IMPORT_FAILURE_REASON_ERROR, ex=IMPORT_DATA_EXPIRATION_SECONDS
    )
    redis_connector.set(
        job_key("import_data_status_message_tr"),
        translation_value("cron.tasks.run_data_import.reset_by_admin"),
        ex=IMPORT_DATA_EXPIRATION_SECONDS,
    )

    job_user = to_str(redis_connector.get(job_key("import_data_user")))
    if job_user is not None:
        # Compare-then-delete: only clear the pointer if it still points at this job — a
        # replacement job may have already claimed it.
        RedisConnector.delete_if_value_matches(redis_connector, "import_data_current_job_{}".format(job_user), job_id)
    RedisConnector.delete_if_value_matches(redis_connector, RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, job_id)

    # Free any staged ZIP chunks the dead task never cleaned up (can be hundreds of MB).
    leftover_chunks_raw = redis_connector.get(job_key("import_data_file_chunks"))
    if leftover_chunks_raw:
        try:
            leftover_count = int(leftover_chunks_raw)
        except (TypeError, ValueError):
            leftover_count = 0
        stray_keys = ["import_data_file_{}_{}".format(job_id, i) for i in range(leftover_count)]
        stray_keys.append(job_key("import_data_file_chunks"))
        redis_connector.delete(*stray_keys)

    # Expire (not delete) the per-job data keys so the report stays downloadable during retention.
    count_raw = redis_connector.get(job_key("import_data_count"))
    try:
        count = int(count_raw) if count_raw else 0
    except (TypeError, ValueError):
        count = 0
    pipe = redis_connector.pipeline()
    for suffix in IMPORT_DATA_JOB_KEY_SUFFIXES:
        pipe.expire(job_key(suffix), IMPORT_DATA_EXPIRATION_SECONDS)
    for i in range(count):
        pipe.expire("import_data_{}_record_{}".format(job_id, i), IMPORT_DATA_EXPIRATION_SECONDS)
    pipe.execute()
    logger.warning("cron.tasks.reset_import_job.done", extra={"job_id": job_id, "job_user": job_user})
    return True


def get_or_create_import_report_path(job_id, redis_connector, reports_directory_path):
    """Vrátí cestu k XLSX reportu importní úlohy, poprvé ji odvodí a uloží do Redis.

    Report je vázaný na okamžik prvního volání (typicky začátek validace) — jméno souboru nese
    tento časový otisk plus ``job_id`` pro jednoznačnost. Cesta se persistuje do Redis, aby ji
    validace i navazující import (dvě samostatné Celery úlohy) použily shodně a psaly do stejného
    souboru (zákaznický požadavek: jeden XLSX report na import, dohledatelný podle času startu).

    :param job_id: Identifikátor importní úlohy.
    :param redis_connector: Redis spojení, přes které se cesta persistuje.
    :param reports_directory_path: Adresář, kam se report ukládá (podadresář ``reports``).
    :return: Absolutní cesta k XLSX souboru reportu této úlohy.
    """
    key = "import_data_report_path_{}".format(job_id)
    existing = redis_connector.get(key)
    reports_directory_path = os.path.realpath(reports_directory_path)
    if existing:
        existing = existing.decode("utf-8") if isinstance(existing, bytes) else existing
        if os.path.commonpath((reports_directory_path, os.path.realpath(existing))) == reports_directory_path:
            return existing
        raise ValueError(_("cron.tasks.get_or_create_import_report_path.persisted_path_outside_reports_directory"))
    started_at = timezone.now().strftime("%Y%m%d_%H%M%S")
    report_path = os.path.join(reports_directory_path, "import_report_{}_{}.xlsx".format(started_at, job_id))
    if os.path.commonpath((reports_directory_path, os.path.realpath(report_path))) != reports_directory_path:
        raise ValueError(_("cron.tasks.get_or_create_import_report_path.generated_path_outside_reports_directory"))
    redis_connector.set(key, report_path, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
    return report_path


def build_import_report_dataframe(job_id, redis_connector):
    """Sestaví DataFrame listu ``Import`` reportu importní úlohy z aktuálního stavu v Redis.

    Sestavení celého živého i archivovaného reportu popisuje
    :py:func:`write_import_report_sheets`.

    :param job_id: Identifikátor importní úlohy.
    :param redis_connector: Dekódující Redis spojení (klíče i hodnoty jako ``str``).
    :return: Dvojice ``(DataFrame, fáze)`` — ``fáze`` je aktuální ``import_data_phase_{job_id}``.
    """
    # cron.tasks callers pass RedisConnector.get_connection() (bytes mode, unlike the decode
    # connection core.views uses) — normalize phase/progress_ids to str so the "0"/"1"/... lookups
    # below match regardless of which connector mode the caller used.
    phase_raw = redis_connector.get("import_data_phase_{}".format(job_id)) or "unknown"
    phase = phase_raw.decode("utf-8") if isinstance(phase_raw, bytes) else phase_raw
    validation_results_raw = [
        json.loads(detail)
        for detail in redis_connector.lrange("import_data_validation_details_{}".format(job_id), 0, -1)
    ]
    validation_results = [
        {**item, "validation_result": translate_status_value(item.get("validation_result", ""))}
        for item in validation_results_raw
    ]
    primary_keys = json.loads(redis_connector.get("import_data_primary_keys_{}".format(job_id)) or "{}")
    progress_ids = [
        pid.decode("utf-8") if isinstance(pid, bytes) else pid
        for pid in redis_connector.lrange("import_data_progress_ids_{}".format(job_id), 0, -1)
    ]
    progress_details = redis_connector.lrange(f"import_data_progress_details{TRANSLATABLE_KEY_SUFFIX}_{job_id}", 0, -1)
    serialized_results = {rid: translate_status_value(detail) for rid, detail in zip(progress_ids, progress_details)}
    history_record_result = {
        rid: translate_status_value(value)
        for rid, value in json.loads(
            redis_connector.get(f"import_data_history_record_result{TRANSLATABLE_KEY_SUFFIX}_{job_id}") or "{}"
        ).items()
    }
    fedora_update_result = {
        rid: [translate_status_value(item) for item in items]
        for rid, items in json.loads(
            redis_connector.get(f"import_fedora_result{TRANSLATABLE_KEY_SUFFIX}_{job_id}") or "{}"
        ).items()
    }

    def build_row(item):
        i = item["item_order"]
        return {
            _("core.templates.admin.import_data.import_order"): i + 1,
            _("core.templates.admin.import_data.fila_name"): item.get("file_name", ""),
            _("core.templates.admin.import_data.primary_key_import"): item.get("primary_key_import", ""),
            _("core.templates.admin.import_data.primary_key_database"): primary_keys.get(str(i), ""),
            _("core.templates.admin.validation_result"): item.get("validation_result", ""),
            _("core.templates.admin.status"): serialized_results.get(str(i), ""),
            _("core.templates.admin.import_data.history_record_result"): history_record_result.get(str(i), ""),
            _("core.templates.admin.import_data.fedora_update_result"): ", ".join(fedora_update_result.get(str(i), [])),
        }

    rows = [build_row(item) for item in validation_results]
    if phase in (IMPORT_PHASE_VALIDATING, IMPORT_PHASE_IMPORTING):
        rows = [
            {
                _("core.templates.admin.import_data.import_order"): _(
                    "core.templates.admin.import_data.partial_report_banner"
                )
            }
        ] + rows
    return pd.DataFrame(rows), phase


def build_import_fedora_target_dataframe(job_id, redis_connector):
    """Sestaví DataFrame druhého listu reportu s výsledky Fedora aktualizací po cílech.

    Na rozdíl od hlavního listu (jeden řádek na importovaný záznam) obsahuje jeden řádek na
    skutečně provedenou aktualizaci Fedora metadat nad deduplikovanými cíli z
    ``fedora_update_targets_dict`` — víc importovaných záznamů může sdílet jeden Fedora cíl
    (zákaznický požadavek na list ``Fedora``). Navíc obsahuje řádek pro každý záznam, který žádný
    Fedora cíl neměl (``FEDORA_SKIPPED_ID``) — nový unikátní placeholder výsledku importu, ID
    transakce zůstává prázdné (zákaznický požadavek).

    :param job_id: Identifikátor importní úlohy.
    :param redis_connector: Dekódující Redis spojení.
    :return: DataFrame se sloupci ``ident_cely``, ID transakce Fedora a přeložený výsledek.
    """
    targets_raw = json.loads(
        redis_connector.get(f"import_fedora_target_results{TRANSLATABLE_KEY_SUFFIX}_{job_id}") or "[]"
    )
    fedora_result_raw = json.loads(
        redis_connector.get(f"import_fedora_result{TRANSLATABLE_KEY_SUFFIX}_{job_id}") or "{}"
    )
    validation_results_raw = [
        json.loads(detail)
        for detail in redis_connector.lrange("import_data_validation_details_{}".format(job_id), 0, -1)
    ]
    skipped_identity_by_record_id = {
        str(item["item_order"]): item.get("primary_key_import", "") for item in validation_results_raw
    }
    columns = [
        _("core.templates.admin.import_data.fedora_target.ident_cely"),
        _("core.templates.admin.import_data.fedora_target.transaction_uid"),
        _("core.templates.admin.import_data.fedora_target.affected_records"),
        _("core.templates.admin.import_data.fedora_target.result"),
    ]

    def build_row(ident_cely, transaction_uid, record_ids, result_id):
        return {
            columns[0]: ident_cely or "",
            columns[1]: transaction_uid or "",
            columns[2]: ", ".join(str(record_id + 1) for record_id in record_ids or []),
            columns[3]: translate_status_value(result_id),
        }

    rows = [
        build_row(
            item.get("ident_cely"), item.get("transaction_uid"), item.get("record_ids", []), item.get("result", "")
        )
        for item in targets_raw
    ]
    for record_id, items in fedora_result_raw.items():
        if items == [FEDORA_SKIPPED_ID]:
            rows.append(
                build_row(
                    skipped_identity_by_record_id.get(record_id, ""),
                    None,
                    [int(record_id)],
                    _("cron.tasks.run_data_import.fedora_target_skipped"),
                )
            )
    return pd.DataFrame(rows, columns=columns)


def write_import_report_sheets(writer, job_id, redis_connector):
    """Zapíše společné listy živého i archivovaného reportu v pořadí Import, Fedora.

    Hodnoty začínající ``=`` (např. identifikátor z CSV) zapíše jako text, aby se v tabulkovém procesoru
    nevyhodnotily jako vzorec.

    :param writer: Otevřený Excel writer spravovaný volajícím.
    :param job_id: Identifikátor importní úlohy, jejíž data se načítají z Redis.
    :param redis_connector: Redis spojení s bytovými nebo dekódovanými odpověďmi.
    :return: Fáze načtená při sestavení listu Import pro zápis do indexu reportů.
    """
    dataframe, phase = build_import_report_dataframe(job_id, redis_connector)
    fedora_dataframe = build_import_fedora_target_dataframe(job_id, redis_connector)
    for sheet_name, sheet in (("Import", dataframe), ("Fedora", fedora_dataframe)):
        sheet.to_excel(writer, index=False, sheet_name=sheet_name)
        # openpyxl stores text starting with "=" as a formula; the report never contains an intended one.
        for row in writer.sheets[sheet_name].iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    return phase


def save_import_report_to_disk(job_id, redis_connector, reports_directory_path):
    """Uloží aktuální stav reportu importní úlohy jako XLSX do adresáře reportů.

    Volá se na začátku validace/importu a po každé fázové tranzici i v except/finally větvích
    (zákaznický požadavek — report musí přežít TTL Redis klíčů). Zápis je
    atomický (dočasný soubor + ``os.replace``), takže souběžné čtení nikdy neuvidí částečně
    zapsaný XLSX. Chyba zápisu se loguje a vrací se ``None``; úvodní snapshot validačního či
    importního tasku tuto hodnotu používá jako fail-closed bránu před další prací.

    :param job_id: Identifikátor importní úlohy.
    :param redis_connector: Dekódující Redis spojení.
    :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
    :return: Cesta k uloženému souboru při úspěchu, jinak ``None``.
    """
    report_path = None
    try:
        report_path = get_or_create_import_report_path(job_id, redis_connector, reports_directory_path)
        # openpyxl's ExcelWriter validates the file extension against the engine, so the temp file
        # must still end in .xlsx (a plain ".tmp" suffix raises ValueError before anything is written).
        base_path, ext = os.path.splitext(report_path)
        tmp_path = "{}.tmp{}".format(base_path, ext)
        with pd.ExcelWriter(tmp_path, engine="openpyxl") as writer:
            phase = write_import_report_sheets(writer, job_id, redis_connector)
        os.replace(tmp_path, report_path)
        # Both the file and the index are derived from the validated directory, never a Redis path.
        upsert_import_report_index_entry(os.path.dirname(report_path), job_id, os.path.basename(report_path), phase)
        redis_connector.set(
            "import_data_report_saved_path_{}".format(job_id), report_path, ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        return report_path
    except Exception as err:
        logger.error(
            "cron.tasks.save_import_report_to_disk.error",
            extra={"job_id": job_id, "file": report_path, "error": str(err)},
        )
        return None


@shared_task
def run_data_import_validation(job_id, user_id, lock_token, performed_action):
    """
    Asynchronně zvaliduje nahraný ZIP archiv hromadného importu.

    Task převezme staged ZIP z Redis (chunky ``import_data_file_{job_id}_{i}``), projde
    všechny CSV řádky přes mappery (``map`` / ``check_required_fields`` / ``import_validation`` /
    ``create_records``) a inkrementálně zapisuje výsledky do Redis, aby je stránka mohla pollovat.
    Samotný import neprovádí — po úspěšné validaci nechává lock držený a přechází do fáze
    ``awaiting_approval``; při chybě nebo zastavení lock uvolní.

    CSV se čtou bez výchozích prázdných hodnot pandas (``NA``, ``null``, ``nan`` … zůstanou textem).
    Jako prázdná hodnota (``None``) se načte prázdná buňka a buňka rovná některé z hodnot v Redis klíči
    ``import_null_values_{job_id}`` (JSON seznam zvolený adminem ve formuláři importu); použité hodnoty se logují.

    Kontrakt read-only: ``create_records`` se během validace volá pouze pro serializaci a musí
    zůstat read-only — nesmí volat ``save()``/``delete()`` ani jinak měnit databázi.

    Paměťová charakteristika: reassembled komprimovaný blob (~250 MB pro maximální úlohu)
    NENÍ high-water mark workeru. Validační průchod (object-dtype DataFrame + kopie z ``to_dict`` +
    akumulující se seznam ``records``) dosahuje několika GB pro maximální úlohu — worker musí být
    dimenzován na tento peak, ne na ~250 MB komprimovaného blobu.

    :param job_id: Identifikátor importní úlohy (sufix všech per-job Redis klíčů).
    :param user_id: Identifikátor uživatele, který import spustil.
    :param lock_token: Token vlastnictví importního locku, obnovovaný jednou za řádek během validace.
    :param performed_action: Typ akce importu (insert/update/delete) z ``ImportDataAdminForm``.
    """
    logger.debug("cron.tasks.run_data_import_validation.start", extra={"job_id": job_id})

    redis_connector = RedisConnector.get_connection()

    def job_key(key):
        return "{}_{}".format(key, job_id)

    def record_key(record_id):
        return "import_data_{}_record_{}".format(job_id, record_id)

    def chunk_key(index):
        return "import_data_file_{}_{}".format(job_id, index)

    def refresh_lock_or_raise():
        if not RedisConnector.refresh_import_lock(
            redis_connector, lock_token, IMPORT_DATA_RUNNING_TTL_SECONDS, job_id=job_id
        ):
            raise ImportLockLostError("Import data lock lost during validation")

    # Per-job datové klíče: na úspěšné cestě expirují po sedmi dnech ve stavu awaiting_approval,
    # na terminální cestě expirují na 6 h kvůli retenci reportu. Sdílený zdroj pravdy — viz
    # ``IMPORT_DATA_JOB_KEY_SUFFIXES``.
    per_job_data_keys = list(IMPORT_DATA_JOB_KEY_SUFFIXES)

    failure_reason = None  # None = úspěch; jinak IMPORT_FAILURE_REASON_*
    stopped = False
    # Read before the early-return gates below (lock-lost, report directory, first report save) so
    # the finally block's chunk cleanup can free the staged ZIP even on those paths — otherwise it
    # runs with chunk_count == 0 and only the counter key is deleted, leaving the chunks themselves
    # to their 48h TTL.
    chunk_count_raw = redis_connector.get(job_key("import_data_file_chunks"))
    chunk_count = int(chunk_count_raw) if chunk_count_raw else 0
    records: list = []
    organization_record_ids: list[int] = []
    invalid_records: list = []
    record_id = 0  # index platných záznamů — sufix Redis klíče a records_count
    row_order = 0  # index každého CSV řádku (platný i neplatný) — item_order ve validačních výsledcích

    def fail_with_value(value):
        # Store the translation value (not a translated string); the reader translates it.
        nonlocal failure_reason
        failure_reason = IMPORT_FAILURE_REASON_ERROR
        redis_connector.set(job_key("import_data_status_message_tr"), value, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)

    def fail_error(message_id, **params):
        fail_with_value(translation_value(message_id, **params))

    def fail_lock_lost():
        nonlocal failure_reason
        failure_reason = IMPORT_FAILURE_REASON_ERROR
        redis_connector.set(
            job_key("import_data_status_message_tr"),
            translation_value("cron.tasks.run_data_import.failed_lock_lost"),
            ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
        )
        redis_connector.set(job_key("import_data_stop"), 1, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)

    def push_validation_result(vr):
        # Append each result once. Both the polling UI and XLSX reports reconstruct their output
        # from this list, avoiding repeated serialization of the complete growing result set.
        redis_connector.rpush(job_key("import_data_validation_details"), json.dumps(vr.to_dict()))
        redis_connector.rpush(job_key("import_data_validation_ids"), vr.item_order)
        redis_connector.incr(job_key("import_data_validation_progress"))

    LookupImportField.clear_cache()
    LookupImportField.clear_records()
    LookupImportField.set_records(records)

    # None until the reports directory check below succeeds; guards the finally block, which must
    # not attempt to save when the directory was never usable (customer requirement — the XLSX
    # report is the durable record of the run).
    reports_directory_path = None

    try:
        # Up-front lock refresh; on loss mirror run_data_import's ImportLockLostError pattern.
        try:
            refresh_lock_or_raise()
        except ImportLockLostError:
            fail_lock_lost()
            return

        # Gate the whole run on a usable report directory (defense in depth — core.admin_sites
        # already checks this before accepting the upload, but settings can change between the
        # POST and this async task running).
        _import_directory_path, reports_directory_path, dir_error = check_import_report_directory()
        if dir_error:
            logger.error(
                "cron.tasks.run_data_import_validation.report_directory_not_configured",
                extra={"job_id": job_id, "error": dir_error},
            )
            fail_error("cron.tasks.run_data_import.import_directory_not_configured")
            return
        if save_import_report_to_disk(job_id, redis_connector, reports_directory_path) is None:
            fail_error("core.admin.import_data.error.unexpected_error")
            return

        # Reassemble the staged ZIP from Redis chunks (chunk_count already read above).
        blob = bytearray()
        if chunk_count:
            pipe = redis_connector.pipeline()
            for i in range(chunk_count):
                pipe.get(chunk_key(i))
            chunk_values = pipe.execute()
            for i in range(len(chunk_values)):
                if chunk_values[i]:
                    blob.extend(chunk_values[i])
                # Free each chunk from worker memory as soon as it is appended.
                chunk_values[i] = None
        blob = bytes(blob)

        antivirus_result = Soubor.check_antivirus(io.BytesIO(blob))
        if antivirus_result == AntivirusCheckResult.VIRUS_FOUND:
            fail_error("core.admin.import_data.error.virus_found")
            return
        if antivirus_result == AntivirusCheckResult.CHECK_FAILED:
            logger.warning("cron.tasks.run_data_import_validation.antivirus_check_failed", extra={"job_id": job_id})

        redis_connector.set(
            job_key("import_data_status_message_tr"),
            translation_value("cron.tasks.run_data_import.validating"),
            ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
        )

        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                file_names = [
                    name for name in zf.namelist() if not name.startswith("__MACOSX") and not name.endswith("/")
                ]
                mapper_dict = ImportModelMapper.get_import_data_mapper_dict()
                mapper_key_order = {f"{name}.csv": i for i, name in enumerate(mapper_dict.keys())}
                allowed_file_names = set(
                    [
                        f"{name}.csv".lower()
                        for name, mapper in mapper_dict.items()
                        if performed_action != ImportDataAdminForm.PERFORMED_ACTION_UPDATE or mapper.allow_update
                    ]
                )
                normalized_imported_file_names = set(
                    [_normalize_import_file_name(file_name) for file_name in file_names]
                )
                if not normalized_imported_file_names.issubset(allowed_file_names):
                    raise ImportDataUnsupportedFilesError(normalized_imported_file_names - allowed_file_names)
                file_names.sort(
                    key=lambda fn: mapper_key_order.get(_normalize_import_file_name(fn), len(mapper_key_order))
                )
                # Lazy import to avoid a module-load cycle: the uncompressed-size guardrail lives on
                # the admin site next to IMPORT_DATA_REDIS_CHUNK_SIZE.
                from core.admin_sites import AmcrCustomAdminSite

                total_uncompressed_size = sum(zf.getinfo(fn).file_size for fn in file_names)
                if total_uncompressed_size > AmcrCustomAdminSite.IMPORT_ZIP_MAX_UNCOMPRESSED_SIZE:
                    raise ValueError("core.admin.import_data.error.zip_too_large")

                # Best-effort denominator for the validation progress bar: count data rows
                # across all CSVs. The sheets stay transient — the main loop re-reads each file, and
                # any real parse error surfaces there, not here.
                total_rows = 0
                seen_in_batch_by_mapper: dict[str, set] = {}
                # Shared across all files of the batch: unique values already used by earlier rows and
                # records the earlier DELETE rows remove (see ImportModelMapper.validate_model_records).
                model_validation_state = {"unique_keys": {}, "deleted": set()}
                for file_name in file_names:
                    try:
                        with zf.open(file_name) as file:
                            total_rows += len(pd.read_csv(file, dtype=str, usecols=[0]))
                    except Exception:
                        pass
                redis_connector.set(
                    job_key("import_data_validation_total"), total_rows, ex=IMPORT_DATA_RUNNING_TTL_SECONDS
                )

                # The admin's choice in the import form is the only list of empty values: pandas reads every
                # cell as text (keep_default_na=False keeps NA, null or nan as text) and _import_cell_value
                # turns blank cells and the chosen values into None. Mappers only check for None.
                null_values_raw = redis_connector.get(job_key("import_null_values"))
                null_values = json.loads(null_values_raw) if null_values_raw else []
                null_values_set = frozenset(null_values)
                logger.info(
                    "cron.tasks.run_data_import_validation.null_values", extra={"job_id": job_id, "value": null_values}
                )
                for file_name in file_names:
                    with zf.open(file_name) as file:
                        try:
                            sheet = pd.read_csv(file, dtype=str, keep_default_na=False)
                        except UnicodeDecodeError as err:
                            raise ImportDataInvalidCsvError.encoding(file_name) from err
                        except (pd.errors.EmptyDataError, pd.errors.ParserError) as err:
                            raise ImportDataInvalidCsvError.parse(file_name, str(err)) from err
                    # Plain dicts, not a DataFrame: pandas re-infers the string dtype for text columns and turns
                    # the None of an empty cell back into NaN (in DataFrame.map and again in iterrows).
                    sheet_rows = [
                        {column: _import_cell_value(cell, null_values_set) for column, cell in sheet_row.items()}
                        for sheet_row in sheet.to_dict("records")
                    ]
                    sheet = None
                    file_name = _normalize_import_file_name(file_name)
                    mapper_class = ImportModelMapper.get_import_data_mapper(file_name)
                    seen_in_batch = seen_in_batch_by_mapper.setdefault(file_name, set())
                    try:
                        if mapper_class is OrganizaceMapper:
                            mapper_class.validate_batch_ordering(sheet_rows, performed_action)
                        else:
                            mapper_class.validate_batch_ordering(sheet_rows)
                    except (
                        ImportDataBatchOrderingError,
                        ImportDataDistributionPrefixCollisionError,
                        ImportDataOrganizationCycleError,
                    ) as err:
                        push_validation_result(
                            ImportDataValidationResult(
                                item_order=row_order,
                                file_name=file_name,
                                validation_result=import_error_translation_value(err),
                            )
                        )
                        invalid_records.append(row_order)
                        row_order += 1
                        continue
                    for row in sheet_rows:
                        # Refresh the lock once per row and poll the stop sentinel — the same cadence
                        # the import task uses at the top of its record loop.
                        refresh_lock_or_raise()
                        if redis_connector.get(job_key("import_data_stop")) is not None:
                            stopped = True
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value("cron.tasks.run_data_import.stopped_by_user"),
                                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                            )
                            return
                        # Throttle the human-readable status message to one write per
                        # VALIDATION_REDIS_UPDATE_INTERVAL rows (plus the first row) — the numeric
                        # progress bar is driven separately by import_data_validation_progress, so
                        # this label only needs to advance coarsely. Avoids one Redis SET per row.
                        if row_order % VALIDATION_REDIS_UPDATE_INTERVAL == 0:
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value(
                                    "cron.tasks.run_data_import.validating_progress", n=row_order + 1, total=total_rows
                                ),
                                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                            )
                        if mapper_class:
                            try:
                                mapper = mapper_class(dict(row))
                                record = mapper.map(performed_action, serialize=True, include_primary_key=True)
                                mapper.check_required_fields(performed_action)
                                validation_kwargs = {"seen_in_batch": seen_in_batch}
                                if mapper_class is ParadataMapper:
                                    # distribution.csv is validated first, so its keys name the
                                    # distributions this batch adds before the paradata are written.
                                    validation_kwargs["pending_distributions"] = seen_in_batch_by_mapper.get(
                                        "{}.csv".format(ImportModelMapper.get_file_name_for_mapper(DistribuceMapper))
                                    )
                                primary_key = mapper.import_validation(performed_action, user_id, **validation_kwargs)
                                # create_records is called for serialization only and must remain
                                # read-only — it must not call save()/delete() or otherwise mutate
                                # the DB during validation (read-only contract).
                                row_records = mapper.create_records(performed_action)
                                mapper.validate_model_records(row_records, performed_action, model_validation_state)
                                records += row_records
                                record["__file_name"] = file_name
                            except ImportDataIntegrityError as err:
                                push_validation_result(
                                    ImportDataValidationResult(
                                        item_order=row_order,
                                        file_name=file_name,
                                        primary_key_import=_format_import_primary_key(err.record_id),
                                        validation_result=import_error_translation_value(err),
                                    )
                                )
                                invalid_records.append(row_order)
                            except ImportDataError as err:
                                push_validation_result(
                                    ImportDataValidationResult(
                                        item_order=row_order,
                                        file_name=file_name,
                                        validation_result=import_error_translation_value(err),
                                    )
                                )
                                invalid_records.append(row_order)
                            except (OperationalError, InterfaceError, FedoraNoResponseError):
                                # The database or Fedora is unavailable, so every following row would fail too.
                                raise
                            except Exception:
                                # An error nobody expected (usually a bug) rejects only its own row, so the
                                # user still gets the results of the remaining rows.
                                logger.exception(
                                    "cron.tasks.run_data_import_validation.unexpected_row_error",
                                    extra={"job_id": job_id, "file_name": file_name, "row_order": row_order},
                                )
                                push_validation_result(
                                    ImportDataValidationResult(
                                        item_order=row_order,
                                        file_name=file_name,
                                        validation_result="core.admin.import_data.error.unexpected_row_error",
                                    )
                                )
                                invalid_records.append(row_order)
                            else:
                                records.append(record)
                                push_validation_result(
                                    ImportDataValidationResult(
                                        item_order=row_order,
                                        file_name=file_name,
                                        primary_key_import=_format_import_primary_key(primary_key),
                                        validation_result="core.admin.import_data.record_valid",
                                    )
                                )
                                redis_connector.set(
                                    record_key(record_id),
                                    json.dumps(record),
                                    ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                                )
                                if mapper_class is OrganizaceMapper:
                                    organization_record_ids.append(record_id)
                                record_id += 1
                            row_order += 1
                        else:
                            raise ImportDataUnsupportedFileError(file_name)
                if row_order == 0:
                    raise ImportDataEmptyError()
        except ImportLockLostError:
            fail_lock_lost()
            return
        except zipfile.BadZipFile:
            fail_error("core.admin.import_data.error.bad_zip_file")
            return
        except (ImportDataUnsupportedFilesError, ImportDataUnsupportedFileError, ImportDataInvalidCsvError) as err:
            fail_with_value(import_error_translation_value(err))
            return
        except ImportDataEmptyError as err:
            fail_error("cron.tasks.run_data_import.error.raw", raw=True, message=str(err))
            return
        except ImportDataMissingFileError as err:
            fail_error("cron.tasks.run_data_import.error.raw", raw=True, message=str(err))
            return
        except ValueError as err:
            # ValueError carries a translation ID (e.g. zip_too_large) raised above.
            fail_error(str(err))
            return
        except Exception:
            logger.exception("cron.tasks.run_data_import_validation.unexpected_error", extra={"job_id": job_id})
            fail_error("core.admin.import_data.error.unexpected_error")
            return

        # Success path: all files parsed. Finalize the per-job keys the import phase/report consume.
        record_count = record_id
        redis_connector.set(job_key("import_data_count"), record_count, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        redis_connector.set(
            job_key("import_data_organization_record_ids"),
            json.dumps(organization_record_ids),
            ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
        )
        redis_connector.set(
            job_key("import_data_valid"), "1" if not invalid_records else "0", ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        redis_connector.set(job_key("import_data_primary_keys"), json.dumps({}), ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        # Append-only list (the progress poll reads it by cursor), so reset means delete, not set.
        redis_connector.delete(job_key("import_data_files"))
        redis_connector.set(
            job_key("import_data_history_record_result_tr"), json.dumps({}), ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        redis_connector.set(job_key("import_fedora_result_tr"), json.dumps({}), ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        redis_connector.set(
            job_key("import_fedora_target_results_tr"), json.dumps([]), ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        redis_connector.set(job_key("import_data_progress"), 0, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        if invalid_records:
            # Distinguish validation-rejected (fixable invalid rows) from a crash:
            # terminal failed phase with the lock released, but a distinct failure reason and a
            # distinct status message carrying the invalid-row count.
            redis_connector.set(
                job_key("import_data_invalid_records"),
                json.dumps(invalid_records),
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
            failure_reason = IMPORT_FAILURE_REASON_VALIDATION_REJECTED
            # Store the translation ID + the invalid-row count as an envelope; the reader interpolates
            # after translating. Never wrap _() in an f-string.
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.validation_rejected", count=len(invalid_records)),
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        else:
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.validation_done"),
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
    finally:
        LookupImportField.clear_records()
        LookupImportField.clear_cache()

        # Free the staged ZIP as soon as validation is done with the bytes — the import task
        # consumes the per-record JSON keys, not the ZIP.
        chunk_keys = [chunk_key(i) for i in range(chunk_count)]
        chunk_keys.append(job_key("import_data_file_chunks"))
        redis_connector.delete(*chunk_keys)

        all_data_keys = [job_key(k) for k in per_job_data_keys]
        all_data_keys += [record_key(i) for i in range(record_id)]

        if not stopped and failure_reason is None:
            # Validation OK, all rows valid → hold the lock across awaiting_approval for a bounded
            # seven-day approval window. No refresher runs while awaiting approval, so a rollback
            # cannot leave an indefinite lock behind.
            if not RedisConnector.finalize_validation(
                redis_connector, job_id, IMPORT_DATA_AWAITING_APPROVAL_TTL_SECONDS
            ):
                # The script refuses on phase change, stop sentinel, or lock loss alike — re-read
                # the stop sentinel/phase to tell a deliberate stop from a real lock loss. A phase
                # already moved past "validating" to something other than "stopped" (e.g. an admin
                # reset, which also sets the stop sentinel) is a real termination, not a plain stop.
                current_phase = redis_connector.get(job_key("import_data_phase"))
                if isinstance(current_phase, bytes):
                    current_phase = current_phase.decode("utf-8")
                stop_requested = redis_connector.get(job_key("import_data_stop")) is not None
                if current_phase == IMPORT_PHASE_STOPPED or (
                    current_phase == IMPORT_PHASE_VALIDATING and stop_requested
                ):
                    stopped = True
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.stopped_by_user"),
                        ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                    )
                else:
                    failure_reason = IMPORT_FAILURE_REASON_ERROR
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.failed_lock_lost"),
                        ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                    )
                    redis_connector.set(job_key("import_data_stop"), 1, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
                    stopped = False
            else:
                expiration_pipe = redis_connector.pipeline()
                for key in all_data_keys:
                    expiration_pipe.expire(key, IMPORT_DATA_AWAITING_APPROVAL_TTL_SECONDS)
                # The per-user "current job" pointer is keyed by user_id, not job_id, so it is NOT in
                # per_job_data_keys. Keep it, and the lock → job back-reference, for the same bounded
                # approval window so the reviewer can return to the job and an administrator can reset it.
                RedisConnector.schedule_import_routing_pointer_expirations(
                    expiration_pipe, user_id, IMPORT_DATA_AWAITING_APPROVAL_TTL_SECONDS
                )
                expiration_pipe.execute()
        if stopped or failure_reason is not None:
            # Terminal failure/stop → release the lock, clear the per-user pointer, and expire (not
            # delete) the data keys to 6 h so the page can still show why validation failed and the
            # report stays downloadable.
            if stopped:
                redis_connector.set(job_key("import_data_phase"), IMPORT_PHASE_STOPPED)
            else:
                redis_connector.set(job_key("import_data_phase"), IMPORT_PHASE_FAILED)
                redis_connector.set(job_key("import_data_failure_reason"), failure_reason)
            RedisConnector.release_import_lock(redis_connector, lock_token)
            user_pointer = redis_connector.get(job_key("import_data_user"))
            if user_pointer is not None:
                if isinstance(user_pointer, bytes):
                    user_pointer = user_pointer.decode("utf-8")
                # Compare-then-delete: a replacement job may already own this pointer.
                RedisConnector.delete_if_value_matches(
                    redis_connector, "import_data_current_job_{}".format(user_pointer), job_id
                )
            RedisConnector.delete_if_value_matches(redis_connector, RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, job_id)
            expire_pipe = redis_connector.pipeline()
            for key in all_data_keys:
                expire_pipe.expire(key, IMPORT_DATA_EXPIRATION_SECONDS)
            expire_pipe.execute()

        # Terminal snapshot — phase is now awaiting_approval/stopped/failed above, so this is the
        # report an operator sees if they never return to the polling page.
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)

    logger.debug(
        "cron.tasks.run_data_import_validation.end",
        extra={"job_id": job_id, "info": failure_reason, "stopped": stopped, "count": record_id},
    )


@shared_task
@defer_digiarchiv_update()
def run_data_import(job_id, user_id, lock_token):
    """
    Spustí data import.

    :param job_id: Identifikátor objektu ``job``.
    :param user_id: Identifikátor objektu ``user``.
    :param lock_token: Token pro ověření vlastnictví importního zámku v Redis.

    Import běží v ``defer_digiarchiv_update``: commity Fedora transakcí nespouštějí aktualizaci DigiArchivu
    jednotlivě, spustí se jednou po importu, pokud se ve Fedoře něco změnilo.

    Možné hodnoty Redis klíče ``import_data_status_message_tr_{job_id}`` (ukládá se překladové
    ID, případně obálka ``{id, params}`` pro parametrizované zprávy; překlad provádí až čtenář
    v locale přihlášeného admina — viz ``translation_value`` a ``translate_status_value``):

    .. list-table::
        :header-rows: 1
        :widths: 35 65

        * - Hodnota stavu
          - Situace, kdy se stav nastaví
        * - ``cron.tasks.run_data_import.failed_lock_lost``
          - Import už běžel, ale při obnově Redis locku se zjistí, že task lock ztratil.
        * - ``cron.tasks.run_data_import.failed_lock_acquisition``
          - Task na začátku nezíská nebo neobnoví importní lock, takže import nepokračuje.
        * - ``cron.tasks.run_data_import.importing_record_data {n}/{total}``
          - Během hlavní fáze importu dat, před zpracováním jednotlivého záznamu.
        * - ``cron.tasks.run_data_import.stopped_by_user``
          - Uživatel zastavil import přes ``import_data_stop_{job_id}``.
        * - ``cron.tasks.run_data_import.failed_during_data_import``
          - Selže zpracování datového záznamu, databázová transakce nebo hlavní fáze importu dat.
        * - ``cron.tasks.run_data_import.creating_history_records``
          - Hlavní import dat doběhl bez chyby a začíná fáze vytváření historie.
        * - ``cron.tasks.run_data_import.creating_history_records_progress {n}/{total}``
          - Během fáze historie, před vytvořením konkrétního historického záznamu.
        * - ``cron.tasks.run_data_import.failed_during_history``
          - Selže vytvoření některého záznamu historie.
        * - ``cron.tasks.run_data_import.updating_fedora_records``
          - Historie doběhla bez chyby a začíná fáze aktualizace Fedora metadat.
        * - ``cron.tasks.run_data_import.updating_fedora_records_progress {n}/{total}``
          - Během aktualizace jednotlivých Fedora záznamů.
        * - ``cron.tasks.run_data_import.failed_during_fedora``
          - Selže uložení metadat do Fedory pro některý z dotčených záznamů.
        * - ``cron.tasks.run_data_import.finalizing``
          - Fedora fáze doběhla bez chyby a import přechází do finální fáze.
        * - ``cron.tasks.run_data_import.file_import.validating_directory_settings``
          - Před importem binárních souborů se kontroluje konfigurace importního adresáře.
        * - ``cron.tasks.run_data_import.import_directory_not_configured``
          - Import souborů je potřeba, ale chybí nebo je neplatná konfigurace ``DIRECTORY_PATH``.
        * - ``cron.tasks.run_data_import.file_import.connected``
          - Konfigurace importního adresáře je validní a začíná příprava importu souborů.
        * - ``cron.tasks.run_data_import.importing_file {n}/{total}: {filename} ({ident_cely})``
          - Během importu konkrétního binárního souboru.
        * - ``cron.tasks.run_data_import.cannot_read_from_directory``
          - Při importu souborů nastane chyba čtení z adresáře nebo zpracování souboru.
        * - ``cron.tasks.run_data_import.finished``
          - Import doběhl úspěšně, nebyl zastaven a nebyla nastavena chyba.
        * - ``cron.tasks.run_data_import.finished_with_errors``
          - Import pokračoval po chybách (``import_stop_when_error_{job_id}`` = ``0``) a doběhl do konce.

    Redis klíč ``import_stop_when_error_{job_id}`` nese rozhodnutí admina z formuláře. Výchozí ``1``
    ukončí import po první chybě. Při ``0`` import pokračuje: chybný datový řádek se vrátí na svůj
    savepoint a vypadne z plánu historie i Fedory, chybný cíl historie, Fedory, soubor nebo skupina
    distribucí se zapíše do reportu a zpracování pokračuje dalším. Chyby, po kterých pokračovat nelze
    (uložení reportu, nastavení adresáře, selhání celé datové transakce), import ukončí vždy.

    Pokud import zpracovával organizační záznamy, závěrečný blok ``finally`` při úklidu po
    importní fázi zkontroluje celou hierarchii organizací, i když importní transakce selhala
    nebo byla vrácena zpět. Nalezené cykly pouze zaloguje spolu s ID úlohy; tato diagnostika
    nemění výsledek importu ani jeho terminální fázi. Stejně se pouze zaznamená chyba samotné
    kontroly a pokračuje úklid. Jde o kontrolu celé databáze, odlišnou od preimportní validace,
    která kontroluje jen změněné vztahy a jejich dosažitelné předky.

    :raises ValueError: Vyvolá se při splnění podmínky ``isinstance(record, Model)``; nebo s textem
        "Missing required DIRECTORY_PATH setting".
    """
    logger.debug("cron.tasks.run_data_import.start", extra={"job_id": job_id})

    redis_connector = RedisConnector().get_connection()
    record_count = 0
    organization_payloads = []
    has_organization_records = False
    failed = True
    stopped = False  # initialized up front so the terminal finally can set the phase safely
    # None until the reports directory check below succeeds; guards the except/finally blocks,
    # which must not attempt to save when the directory was never usable (customer requirement —
    # the XLSX report is the durable record of the run).
    reports_directory_path = None
    LookupImportField.clear_cache()
    LookupImportField.clear_records()

    try:

        def job_key(key):
            return "{}_{}".format(key, job_id)

        def record_key(record_id):
            return "import_data_{}_record_{}".format(job_id, record_id)

        def refresh_import_lock():
            if not RedisConnector.refresh_import_lock(
                redis_connector, lock_token, IMPORT_DATA_RUNNING_TTL_SECONDS, job_id=job_id
            ):
                redis_connector.set(
                    job_key("import_data_status_message_tr"),
                    translation_value("cron.tasks.run_data_import.failed_lock_lost"),
                )
                redis_connector.set(job_key("import_data_stop"), 1)
                raise ImportLockLostError("Import data lock lost")

        if not RedisConnector.refresh_import_lock(
            redis_connector, lock_token, IMPORT_DATA_RUNNING_TTL_SECONDS, job_id=job_id
        ):
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.failed_lock_acquisition"),
            )
            redis_connector.set(job_key("import_data_stop"), 1)
            logger.warning("cron.tasks.run_data_import.lock_not_owned", extra={"job_id": job_id})
            return

        # Read once per run: a change in the admin applies to the next import, never mid-run.
        import_tuning = get_import_tuning()
        result_flush_seconds = import_tuning.result_flush_seconds

        # Gate the whole run on a usable report directory (defense in depth — core.admin_sites
        # already checks this before accepting the upload, but settings can change between the
        # upload and this async task running).
        _import_directory_path, reports_directory_path, dir_error = check_import_report_directory()
        if dir_error:
            logger.error(
                "cron.tasks.run_data_import.report_directory_not_configured",
                extra={"job_id": job_id, "error": dir_error},
            )
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.import_directory_not_configured"),
            )
            redis_connector.set(job_key("import_data_stop"), 1)
            return
        if save_import_report_to_disk(job_id, redis_connector, reports_directory_path) is None:
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.failed_during_data_import"),
            )
            redis_connector.set(job_key("import_data_stop"), 1)
            logger.error("cron.tasks.run_data_import.initial_report_save_failed", extra={"job_id": job_id})
            return

        record_count_raw = redis_connector.get(job_key("import_data_count"))
        record_count = int(record_count_raw.decode("utf-8")) if record_count_raw else 0
        if record_count <= 0:
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.failed_during_data_import"),
            )
            redis_connector.set(job_key("import_data_stop"), 1)
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FAILED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
            logger.error(
                "cron.tasks.run_data_import.invalid_record_count",
                extra={"job_id": job_id, "count": record_count, "record_count_raw": record_count_raw},
            )
            return
        performed_action_raw = redis_connector.get(job_key("import_performed_action"))
        performed_action = performed_action_raw.decode("utf-8") if performed_action_raw else None
        # Rozhodnutí admina z formuláře: po chybě záznamu import skončí (výchozí), nebo pokračuje dalšími
        # záznamy. Chyby, po kterých nemá smysl pokračovat (report, adresář, celá datová transakce),
        # nastaví ``stop_when_error`` na ``True`` samy.
        stop_when_error = redis_connector.get(job_key("import_stop_when_error")) != b"0"

        def stop_after_error():
            """
            Rozhodne, zda chyba ukončuje import.

            :return: ``True``, pokud nastala chyba a import má po chybě skončit.
            """
            return failed and stop_when_error

        lock_lost_error = None

        def should_stop_parallel_phase():
            """
            Rozhodne, zda už se v paralelní fázi (``run_parallel``) nemají spouštět další úlohy.

            Sdílí ji zápis metadat do Fedory, nahrávání souborů i obnova metadat po souborech. Zastavení
            vyžádané uživatelem se tu zaznamená stejně jako dřív v sériové smyčce; ztráta importního zámku
            se uloží do ``lock_lost_error`` a fáze ji vyvolá až po doběhnutí rozběhnutých úloh.

            ``run_parallel`` ji volá i po zastavení, dokud rozběhnuté úlohy dobíhají; zámek se pak dál
            obnovuje, aby reset importu (povolený až po pěti minutách bez obnovy) neuvolnil zámek, zatímco
            úlohy ještě zapisují do Fedory a databáze.

            :return: ``True`` po chybě, zastavení uživatelem nebo ztrátě importního zámku.
            """
            nonlocal stopped, lock_lost_error
            if lock_lost_error is not None:
                return True
            if stop_after_error() or stopped:
                try:
                    refresh_import_lock()
                except ImportLockLostError as err:
                    lock_lost_error = err
                return True
            if redis_connector.get(job_key("import_data_stop")) is not None:
                stopped = True
                redis_connector.set(
                    job_key("import_data_status_message_tr"),
                    translation_value("cron.tasks.run_data_import.stopped_by_user"),
                )
                return True
            try:
                refresh_import_lock()
            except ImportLockLostError as err:
                lock_lost_error = err
                return True
            return False

        redis_connector.delete(
            job_key("import_data_progress_ids"),
            job_key("import_data_progress_details_tr"),
            job_key("import_data_files"),
        )
        redis_connector.set(
            job_key("import_data_history_record_result_tr"), json.dumps({}), ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        redis_connector.set(job_key("import_fedora_result_tr"), json.dumps({}), ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        redis_connector.set(
            job_key("import_fedora_target_results_tr"), json.dumps([]), ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        failed = False
        import_primary_keys = {}
        import_history_record_result = {}
        mapper_classes = {}
        import_files_list: list[Soubor] = []
        import_files_record_ids: set = set()
        # Alternative distributions and paradata operate on existing files, so they are collected
        # here and written to Fedora in the binary phase, not saved as database records (#3527).
        import_distributions_list: list[Soubor] = []
        import_paradata_list: list[Soubor] = []
        stopped = False
        fedora_update_targets_dict: dict = {}
        fedora_update_targets_record_ids_dict = defaultdict(set)
        # Opačné indexy ``record_id`` -> klíče cílů, aby vrácení selhaného řádku nemuselo procházet všechny cíle.
        # Mohou obsahovat klíče, které už z hlavních slovníků zmizely; ``discard_failed_row`` s tím počítá.
        fedora_target_keys_by_record_id = defaultdict(set)
        history_target_keys_by_record_id = defaultdict(set)
        # Fedora targets created by this import (INSERT); the report lists them as created, not updated.
        created_fedora_targets: set = set()

        def new_history_entry():
            """
            Vytvoří prázdný záznam cíle historie.

            ``own_record_ids`` jsou řádky, jejichž vlastní záznam je cílem historie; ostatní řádky
            (``record_ids`` bez nich) zapisují do historie jiného záznamu, např. část dokumentu do
            historie dokumentu. ``file_by_record_id`` drží název CSV souboru každého řádku, aby poznámka
            v historii uváděla jen soubory řádků, které zůstaly v ``record_ids`` po vrácení selhaných řádků.

            :return: Slovník se slovníkem ``file_by_record_id`` a množinami ``record_ids`` a ``own_record_ids``.
            """
            return {"file_by_record_id": {}, "record_ids": set(), "own_record_ids": set()}

        updated_history_dict = defaultdict(new_history_entry)
        # Records deleted by this import, (class, pk) -> ident_cely; they must not be targets of the
        # history or Fedora phases, which run after the commit and would no longer find them.
        deleted_records: dict = {}
        import_fedora_result = defaultdict(list)
        # One entry per planned deduplicated Fedora target (not per import record) — including
        # targets that remain unattempted after a failure or stop.
        fedora_target_items: list = []
        fedora_target_results: list = []
        transaction_user = User.objects.get(pk=user_id)

        pending_fedora_update = []
        pending_history_update = []
        pending_soubor_fedora_deletes: list = []
        # Ordered queue of Fedora deletion transactions committed only once the database transaction
        # has committed, so the database is the single commit point.
        pending_fedora_delete_commits: list = []

        def queue_fedora_delete_commit(record_id, fedora_transaction, identity=None):
            """Zařadí Fedora transakci mazání do fronty potvrzované až po commitu databáze.

            :param record_id: Pořadové číslo importovaného záznamu, pod kterým se hlásí případné selhání.
            :param fedora_transaction: Transakce, která se potvrdí až po úspěšném commitu databáze.
            :param identity: Popis mazaného objektu pro jeho dohledání ve Fedoře, pokud potvrzení selže."""
            pending_fedora_delete_commits.append(
                {"record_id": record_id, "transaction": fedora_transaction, "identity": identity or {}}
            )

        def rollback_pending_fedora_delete_commits():
            """Zruší všechny dosud nepotvrzené Fedora transakce mazání a vyprázdní frontu.

            Volá se na každé cestě, která ruší datovou fázi, aby ve Fedoře nezůstaly otevřené transakce
            po záznamech zpracovaných před chybou."""
            for entry in pending_fedora_delete_commits:
                rollback_fedora_delete_commit(entry)
            pending_fedora_delete_commits.clear()

        def rollback_fedora_delete_commit(entry):
            """Zruší jednu Fedora transakci mazání z fronty; selhání pouze zaloguje.

            :param entry: Položka fronty ``pending_fedora_delete_commits``."""
            try:
                entry["transaction"].rollback_transaction()
            except Exception as rollback_err:
                logger.error(
                    "cron.tasks.run_data_import.fedora_delete_rollback.error",
                    extra={"job_id": job_id, "index": entry["record_id"], "error": rollback_err},
                )

        def discard_failed_row(failed_record_id, row_fedora_transaction, deleted_records_before):
            """Odebere z plánu dalších fází všechno, co přidal řádek vrácený na svůj savepoint.

            Volá se jen při pokračování po chybě. Databázové změny řádku vrátil savepoint; tady se ruší
            jeho Fedora transakce mazání ve frontě, odložená mazání souborů, smazané záznamy a cíle fáze
            historie a Fedory, které patří jen tomuto řádku. Cíl sdílený s dřívějším řádkem zůstane.

            :param failed_record_id: Pořadové číslo selhaného řádku.
            :param row_fedora_transaction: Transakce řádku, kterou už vrátil volající.
            :param deleted_records_before: Počet smazaných záznamů před zpracováním řádku."""
            while pending_fedora_delete_commits and pending_fedora_delete_commits[-1]["record_id"] == failed_record_id:
                entry = pending_fedora_delete_commits.pop()
                if entry["transaction"] is not row_fedora_transaction:
                    rollback_fedora_delete_commit(entry)
            while pending_soubor_fedora_deletes and pending_soubor_fedora_deletes[-1]["record_id"] == failed_record_id:
                pending_soubor_fedora_deletes.pop()
            while len(deleted_records) > deleted_records_before:
                deleted_records.popitem()
            for target_key in fedora_target_keys_by_record_id.pop(failed_record_id, ()):
                target_record_ids = fedora_update_targets_record_ids_dict.get(target_key)
                if target_record_ids is None:
                    continue
                target_record_ids.discard(failed_record_id)
                if not target_record_ids:
                    del fedora_update_targets_record_ids_dict[target_key]
                    fedora_update_targets_dict.pop(target_key, None)
            for history_key in history_target_keys_by_record_id.pop(failed_record_id, ()):
                entry = updated_history_dict.get(history_key)
                if entry is None:
                    continue
                entry["record_ids"].discard(failed_record_id)
                entry["own_record_ids"].discard(failed_record_id)
                if not entry["record_ids"]:
                    del updated_history_dict[history_key]

        def commit_pending_fedora_delete_commits():
            """Potvrdí frontu Fedora transakcí mazání po úspěšném commitu databáze.

            Spouští se přes ``transaction.on_commit``, takže při rollbacku databáze neproběhne vůbec —
            databáze je jediný bod commitu. Selhání jednoho potvrzení nezastaví zbytek fronty: data jsou
            už potvrzená a zbývající mazání musí doběhnout. Nedokončené mazání zůstane ve Fedoře jako
            osiřelý objekt bez řádku v databázi, proto se loguje a hlásí u dotčeného záznamu. Metoda
            nesmí vyhodit výjimku — ta by na výstupu z ``atomic()`` označila potvrzený import za chybu."""
            failed_commits = False
            for entry in pending_fedora_delete_commits:
                try:
                    entry["transaction"].mark_transaction_as_closed()
                except Exception as commit_err:
                    failed_commits = True
                    logger.error(
                        "cron.tasks.run_data_import.fedora_delete_commit.error",
                        extra={
                            "job_id": job_id,
                            "index": entry["record_id"],
                            "list": hodnota_pro_log(entry["identity"]),
                            "error": commit_err,
                        },
                    )
                    # Parametrized envelope: the translation carries the whole sentence and names the
                    # object an operator has to clean up in Fedora by hand.
                    import_fedora_result[entry["record_id"]].append(
                        translation_value(
                            "cron.tasks.run_data_import.fedora_delete_commit_failed",
                            identity=str(entry["identity"]),
                            error=str(commit_err),
                        )
                    )
            pending_fedora_delete_commits.clear()
            if failed_commits:
                # Must not raise either — an exception here would escape on_commit() and mislabel
                # the already-committed import as failed.
                try:
                    redis_connector.set(job_key("import_fedora_result_tr"), json.dumps(import_fedora_result))
                except Exception as redis_err:
                    logger.error(
                        "cron.tasks.run_data_import.fedora_delete_commit.redis_write_failed",
                        extra={"job_id": job_id, "error": redis_err},
                    )

        def add_updated_history(mapper_class, history_target, record_id, own_record=False):
            if history_target:
                history_key = (history_target.__class__, history_target.pk)
                entry = updated_history_dict[history_key]
                history_target_keys_by_record_id[record_id].add(history_key)
                entry["file_by_record_id"][record_id] = mapper_class.get_file_name_for_mapper(mapper_class)
                entry["record_ids"].add(record_id)
                if own_record:
                    entry["own_record_ids"].add(record_id)

        def drop_deleted_record_targets():
            """Vyřadí záznamy smazané tímto importem z cílů fáze historie a fáze Fedory.

            Smazaný záznam se do cílů dostane z jiného řádku nebo ze signálu mazání (nadřazený záznam
            jako cíl historie, vlastní ``ident_cely`` z ``save_metadata`` pod
            ``FedoraDeletionOnlyTransaction``). Obě fáze běží až po commitu, kdy záznam už neexistuje,
            a jeho smazání zaznamenal signál mazání."""
            for record_key, ident_cely in deleted_records.items():
                updated_history_dict.pop(record_key, None)
                for target_key in (record_key, ident_cely):
                    if target_key is not None:
                        fedora_update_targets_dict.pop(target_key, None)
                        fedora_update_targets_record_ids_dict.pop(target_key, None)

        def add_item_fedora_update_target(items, record_id):
            for item in items:
                if item is None:
                    continue
                if isinstance(item, tuple) and len(item) == 2:
                    item_class, item_pk = item
                    record = item_class.objects.get(pk=item_pk)
                    if getattr(record, "ident_cely", None):
                        converted_key = record.ident_cely
                        fedora_update_targets_dict.setdefault(converted_key, None)
                        fedora_update_targets_record_ids_dict[converted_key].add(record_id)
                        fedora_target_keys_by_record_id[record_id].add(converted_key)
                        continue
                fedora_update_targets_dict.setdefault(item, None)
                fedora_update_targets_record_ids_dict[item].add(record_id)
                fedora_target_keys_by_record_id[record_id].add(item)

        def fedora_target_identity(item):
            """Return a stable, actionable identity without relying on a model instance repr."""
            if isinstance(item, str):
                return item
            if isinstance(item, tuple) and len(item) == 2:
                item_class, item_pk = item
                model_label = getattr(getattr(item_class, "_meta", None), "label", item_class.__name__)
                return "{}:{}".format(model_label, item_pk)
            return str(item)

        def save_record_metadata(record, transaction_user=None):
            """
            Zapíše metadata záznamu do Fedory v jediné transakci.

            Kontejner, metadata i chybějící link v ``/model/{model}/member`` se zapíšou v transakci záznamu a
            potvrdí se společně. Při chybě provede rollback této transakce; selhání rollbacku jen zaloguje,
            aby nepřekrylo původní chybu.

            :param record: Záznam, jehož metadata se zapisují.
            :param transaction_user: Uživatel, pod kterým transakce běží, nebo ``None``.
            :return: Potvrzená transakce záznamu.
            :raises FedoraTargetWriteError: Pokud zápis selže; nese původní chybu, záznam a selhanou transakci.
            """
            record_transaction = None
            try:
                record_transaction = FedoraTransaction(transaction_user=transaction_user)
                record.active_transaction = record_transaction
                record.save_metadata(record_transaction)
                record_transaction.mark_transaction_as_closed()
                return record_transaction
            except Exception as err:
                if record_transaction is not None:
                    try:
                        record_transaction.rollback_transaction()
                    except Exception as rollback_err:
                        logger.error(
                            "cron.tasks.run_data_import.fedora_rollback.error",
                            extra={"job_id": job_id, "error": rollback_err},
                        )
                raise FedoraTargetWriteError(err, record, record_transaction) from err

        def fedora_error_envelope(err):
            """Vrátí výsledek chyby Fedory pro report: surovou obálku ``fedora_error`` se zprávou výjimky.

            :param err: Výjimka zápisu do Fedory.
            :return: JSON obálka z ``translation_value``.
            """
            return translation_value(
                "cron.tasks.run_data_import.fedora_error",
                raw=True,
                message="{}: {}".format(_("cron.tasks.run_data_import.fedora_error"), err),
            )

        # Pozice řádku v seznamech ``import_data_progress_ids`` / ``import_data_progress_details_tr``;
        # drží se v paměti, aby přepis stavu řádku nemusel číst celý seznam z Redisu.
        row_progress_positions: dict = {}
        row_progress_count = 0

        def push_row_progress_id(row_record_id):
            """Přidá řádek do seznamu pořadí importu a zapamatuje si jeho pozici.

            Volající zapisuje stav řádku do ``import_data_progress_details_tr`` hned za tímto voláním,
            takže pozice v obou seznamech je stejná. Při opakovaném zápisu téhož řádku platí první pozice,
            stejně jako u ``list.index``.

            :param row_record_id: Pořadí řádku importu."""
            nonlocal row_progress_count
            redis_connector.rpush(job_key("import_data_progress_ids"), row_record_id)
            row_progress_positions.setdefault(str(row_record_id), row_progress_count)
            row_progress_count += 1

        def set_row_status(row_record_id, result):
            """Přepíše stav řádku importu podle výsledku binární fáze.

            Stav řádku zapisuje datová fáze ještě před zápisem do Fedory, proto ho chyba nebo přeskočení
            souboru, distribuce nebo paradat musí přepsat stejně jako relabel na ``rolled_back``.

            :param row_record_id: Pořadí řádku importu.
            :param result: Hodnota stavu řádku (ID zprávy nebo JSON obálka z ``translation_value``).
            """
            redis_connector.lset(
                job_key("import_data_progress_details_tr"), row_progress_positions[str(row_record_id)], result
            )

        def save_distribution_results():
            """Zapíše do Redisu celé výsledky historie a Fedory i cíle listu Fedora, které čte živý přehled i report.

            Struktury pokrývají celý běh a zapisují se vcelku, takže fáze distribucí je ukládá jen po
            dávkách skupin; poslední stav uloží volající v ``finally``.
            """
            redis_connector.set(
                job_key("import_data_history_record_result_tr"), json.dumps(import_history_record_result)
            )
            redis_connector.set(job_key("import_fedora_result_tr"), json.dumps(import_fedora_result))
            redis_connector.set(job_key("import_fedora_target_results_tr"), json.dumps(fedora_target_results))

        def import_distributions_and_paradata():
            """Zapíše do Fedory alternativní distribuce a paradata nasbíraná v datové fázi.

            Distribuce i paradata pracují s existujícími soubory, takže se neukládají jako
            databázní záznamy — mění se Fedora, historie souboru a metadata navázaného záznamu.
            Volá se z binární fáze, aby chyby spadly do jejích ošetření; proto se přes ``nonlocal`` udržují ``failed``, ``stopped``, ``record_id``,
            ``filename`` a ``fedora_transaction``, ze kterých ošetření skládají hlášení
            a provádějí rollback.

            Položky se zpracují po záznamech (navázaný objekt souboru): všechny distribuce,
            jejich paradata, historie i aktualizace metadat jednoho záznamu se zapíší v jediné
            Fedora transakci. Každá potvrzená transakce vytváří novou verzi celého OCFL objektu
            záznamu, takže jedna transakce na záznam a běh drží počet verzí na minimu i při
            hromadných importech. Distribuce se v rámci záznamu zapisují před paradaty, aby
            paradata mohla navázat na distribuci zakládanou týmž importem.

            Záznam je atomický: historie vzniká v databázové transakci, která se potvrdí až po
            commitu Fedora transakce, a selhání kterékoli položky vrátí celý záznam. Mezi záznamy
            atomická fáze není — dříve potvrzené záznamy zůstanou zapsané, stejně jako u importu
            binárních souborů; opakovaný import téhož CSV je zamýšlená cesta k dorovnání stavu.

            Historie distribucí i paradat se zapisuje pod ``ADMIN_USER``, jak vyžaduje zadání #3527;
            stejně ji pro náhledy zapisuje ``Soubor.zaznamenej_distribuce()``. Paradata mají stejné typy
            změny jako distribuce a poznámku ``paradata/<distribuce>``.
            """
            nonlocal failed, stopped, record_id, filename, fedora_transaction

            record_id = None
            filename = None
            fedora_transaction = None
            admin_user = User.objects.get(pk=hesla_dynamicka.ADMIN_USER)
            # Items grouped by the record that owns the file; dict order keeps distributions
            # (collected first) ahead of paradata within every group.
            record_groups: dict = {}
            for is_paradata, soubor in [(False, item) for item in import_distributions_list] + [
                (True, item) for item in import_paradata_list
            ]:
                navazany_objekt = soubor.vazba.navazany_objekt
                group = record_groups.setdefault(
                    (navazany_objekt.__class__, navazany_objekt.pk), {"record": navazany_objekt, "items": []}
                )
                group["items"].append((is_paradata, soubor))

            def add_fedora_target_result(group_ident_cely, group_rows, result_id):
                """Přidá záznam skupiny distribucí a paradat na list Fedora v reportu.

                Fáze přegeneruje metadata záznamu ve vlastní transakci, proto ho list Fedora musí uvést
                stejně jako cíle fáze metadat.

                :param group_ident_cely: Identifikátor záznamu, jehož metadata fáze přegenerovala.
                :param group_rows: Řádky importu skupiny.
                :param result_id: ID zprávy výsledku (``fedora_target_success`` nebo ``fedora_target_error``).
                """
                fedora_target_results.append(
                    {
                        "ident_cely": group_ident_cely,
                        "transaction_uid": getattr(fedora_transaction, "uid", None),
                        "record_ids": sorted(row["record_id"] for row in group_rows if row["record_id"] is not None),
                        "result": translation_value(result_id),
                    }
                )

            # Overall file count for the status message: soubory already imported + this phase.
            total_files = len(import_files_list) + len(import_distributions_list) + len(import_paradata_list)
            processed_files = len(import_files_list)
            results_flush = RedisResultFlushThrottle(result_flush_seconds)
            for (obj_class, obj_pk), group in record_groups.items():
                fedora_transaction = None
                record_id = None
                filename = None
                refresh_import_lock()
                # Polled before the transaction is opened so an in-flight Fedora write is never torn.
                if redis_connector.get(job_key("import_data_stop")) is not None:
                    stopped = True
                    logger.info("cron.tasks.run_data_import.distribution.stopped", extra={"job_id": job_id})
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.stopped_by_user"),
                    )
                    break
                ident_cely = group["record"].ident_cely
                rows = []
                for is_paradata, soubor in group["items"]:
                    soubor: Soubor
                    if is_paradata:
                        row = {
                            "distribution": soubor.paradata_distribution,
                            "action": soubor.paradata_performed_action,
                            "filename": soubor.paradata_nazev,
                            "mimetype": soubor.paradata_mimetype,
                        }
                    else:
                        row = {
                            "distribution": soubor.distribution_name,
                            "action": soubor.distribution_performed_action,
                            "filename": soubor.distribution_nazev,
                            "mimetype": soubor.distribution_mimetype,
                        }
                    row.update(
                        {
                            "is_paradata": is_paradata,
                            "soubor": soubor,
                            "record_id": getattr(soubor, "import_record_id", None),
                            "content": None,
                        }
                    )
                    rows.append(row)
                # Every binary of the record is read before the transaction is opened, so a missing
                # file stops the import (or skips the record) without leaving a half-written record behind.
                missing_file = False
                for row in rows:
                    if row["action"] == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
                        continue
                    record_id = row["record_id"]
                    filename = row["filename"]
                    file_path = os.path.join(import_directory_path, filename)
                    if not os.path.isfile(file_path):
                        redis_connector.rpush(
                            job_key("import_data_files"),
                            json.dumps(
                                {
                                    "ident_cely": ident_cely,
                                    "file_name": filename,
                                    "size_mb": None,
                                    "additional_info_tr": "cron.tasks.run_data_import.file_not_found_in_directory",
                                }
                            ),
                        )
                        missing_file = True
                        break
                    with open(file_path, "rb") as f:
                        row["content"] = BytesIO(f.read())
                if missing_file:
                    add_fedora_target_result(ident_cely, rows, "cron.tasks.run_data_import.fedora_target_error")
                    # Nothing of the group is written, so every row fails, not only the one with the missing file.
                    missing_file_result = translation_value("cron.tasks.run_data_import.file_not_found_in_directory")
                    for row in rows:
                        if row["record_id"] is not None:
                            import_fedora_result[row["record_id"]] = [missing_file_result]
                            set_row_status(row["record_id"], missing_file_result)
                    failed = True
                    if stop_when_error:
                        stopped = True
                        redis_connector.set(job_key("import_data_stop"), 1)
                        redis_connector.set(
                            job_key("import_data_status_message_tr"),
                            translation_value("cron.tasks.run_data_import.cannot_read_from_directory"),
                        )
                        break
                    processed_files += len(rows)
                    continue
                try:
                    fedora_transaction = FedoraTransaction()
                    conn = FedoraRepositoryConnector(group["record"], fedora_transaction, skip_container_check=False)
                    # (soubor pk, distribution) pairs whose paradata delete_distribution already removed.
                    deleted_distributions = set()
                    with transaction.atomic():
                        for row_index, row in enumerate(rows):
                            # A group may write many binaries; keep the lock alive so a reset cannot release it
                            # mid-group. A lost lock rolls the whole group back (atomic() and the outer handler).
                            refresh_import_lock()
                            record_id = row["record_id"]
                            filename = row["filename"]
                            soubor = row["soubor"]
                            distribution = row["distribution"]
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value(
                                    "cron.tasks.run_data_import.importing_distribution",
                                    n=processed_files + row_index + 1,
                                    total=total_files,
                                    filename=distribution,
                                    ident_cely=ident_cely,
                                ),
                            )
                            uuid = soubor.repository_uuid
                            # The mimetype from the CSV is stored as given, without detection (#3527).
                            if row["action"] == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
                                if row["is_paradata"]:
                                    # A second DELETE of the same path would answer 410 and roll back the record.
                                    if (soubor.pk, distribution) not in deleted_distributions:
                                        conn.delete_paradata(uuid, distribution)
                                else:
                                    conn.delete_distribution(uuid, distribution)
                                    deleted_distributions.add((soubor.pk, distribution))
                                typ_zmeny = SMAZANI_DISTRIBUCE
                                row["rep_bin_file"] = None
                            elif row["action"] == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
                                save = conn.save_paradata if row["is_paradata"] else conn.save_distribution
                                row["rep_bin_file"] = save(
                                    uuid, distribution, filename, row["mimetype"], row["content"]
                                )
                                typ_zmeny = NAHRANI_DISTRIBUCE
                            else:
                                update = conn.update_paradata if row["is_paradata"] else conn.update_distribution
                                row["rep_bin_file"] = update(
                                    uuid, distribution, filename, row["mimetype"], row["content"]
                                )
                                typ_zmeny = UPDATE_DISTRIBUCE
                            # Distributions and paradata are both recorded in the file history (F37); the note
                            # tells paradata apart by their Fedora path under the file.
                            if soubor.historie is None:
                                # Each row holds its own instance; an earlier row may have created the link already.
                                soubor.refresh_from_db(fields=["historie"])
                            if soubor.historie is None:
                                # Older files may lack a history link; the record metadata is refreshed below.
                                soubor.suppress_signal = True
                                soubor.create_soubor_vazby()
                            row["history_record"] = Historie.objects.create(
                                typ_zmeny=typ_zmeny,
                                uzivatel=admin_user,
                                vazba=soubor.historie,
                                poznamka=f"paradata/{distribution}" if row["is_paradata"] else distribution,
                            )
                        record_id = None
                        filename = None
                        obj = obj_class.objects.get(pk=obj_pk)
                        obj.active_transaction = fedora_transaction
                        obj.save_metadata(fedora_transaction)
                        # Committed inside atomic(): a failed commit also discards the history rows.
                        fedora_transaction.mark_transaction_as_closed()
                    add_fedora_target_result(ident_cely, rows, "cron.tasks.run_data_import.fedora_target_success")
                    for row in rows:
                        rid = row["record_id"]
                        distribution = row["distribution"]
                        # Distribution deletes drop their paradata too, so every written row stales the file table.
                        row["soubor"].invalidate_paradata_cache()
                        if rid is not None:
                            # The history phase labels every unrecognised record_id as "skipped";
                            # distributions and paradata write their own DIST* record here, so relabel it now.
                            import_history_record_result[rid] = translation_value(
                                "cron.tasks.run_data_import.history_record_created", pk=row["history_record"].pk
                            )
                            if import_fedora_result.get(rid) == [fedora_waiting_data_import_id]:
                                import_fedora_result[rid] = []
                            import_fedora_result.setdefault(rid, []).append(
                                translation_value(
                                    "cron.tasks.run_data_import.fedora_record",
                                    raw=True,
                                    message="{} ({})".format(fedora_transaction.uid, ident_cely),
                                )
                            )
                        logger.info(
                            "cron.tasks.run_data_import.distribution.saved",
                            extra={
                                "distribution": distribution,
                                "option": row["is_paradata"],
                                "value": row["action"],
                                "ident_cely": ident_cely,
                                "transaction": fedora_transaction.uid,
                                "job_id": job_id,
                            },
                        )
                        rep_bin_file = row["rep_bin_file"]
                        redis_connector.rpush(
                            job_key("import_data_files"),
                            json.dumps(
                                {
                                    "ident_cely": ident_cely,
                                    "file_name": row["filename"] or distribution,
                                    "size_mb": round(rep_bin_file.size_mb, 3) if rep_bin_file else None,
                                    "additional_info_tr": translation_value(
                                        "cron.tasks.run_data_import.distribution_written",
                                        raw=True,
                                        message=distribution,
                                    ),
                                }
                            ),
                        )
                except ImportLockLostError:
                    # Not a row error: the binary phase handler rolls back the Fedora transaction and ends the import.
                    raise
                except Exception as err:
                    add_fedora_target_result(ident_cely, rows, "cron.tasks.run_data_import.fedora_target_error")
                    error_result = report_file_phase_error(err)
                    # The group shares one transaction: every row was rolled back, not only the one being written
                    # (a failure in save_metadata or the commit has no current row at all).
                    for row in rows:
                        if row["record_id"] is not None:
                            import_fedora_result[row["record_id"]] = [error_result]
                            set_row_status(row["record_id"], error_result)
                    if stop_when_error:
                        break
                    processed_files += len(rows)
                    continue
                processed_files += len(rows)
                # Both dicts cover the whole run and are re-encoded on every write, so they are written on a timer.
                if results_flush.should_flush():
                    save_distribution_results()
                redis_connector.set(
                    job_key("import_data_files_progress"),
                    processed_files,
                    ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                )
            fedora_transaction = None

        # Tracks whether the data-phase atomic() block was rolled back (via set_rollback or a
        # propagating exception). Drives the success -> rolled_back relabel.
        data_rolled_back = False
        try:
            organization_record_ids_raw = redis_connector.get(job_key("import_data_organization_record_ids"))
            # Existing approval jobs may predate this index; scan once to keep them importable.
            organization_record_ids = (
                json.loads(organization_record_ids_raw.decode("utf-8"))
                if organization_record_ids_raw is not None
                else range(record_count)
            )
            organization_payloads = []
            for batch_start in range(0, len(organization_record_ids), IMPORT_DATA_RECORD_READ_BATCH_SIZE):
                refresh_import_lock()
                batch_ids = organization_record_ids[batch_start : batch_start + IMPORT_DATA_RECORD_READ_BATCH_SIZE]
                pipeline = redis_connector.pipeline()
                for staged_record_id in batch_ids:
                    pipeline.get(record_key(staged_record_id))
                serialized_records = pipeline.execute()
                for serialized_record in serialized_records:
                    mapper_class, payload = _decode_staged_import_record(serialized_record)
                    if mapper_class is OrganizaceMapper:
                        has_organization_records = True
                        organization_payloads.append(
                            {key: payload[key] for key in ("ident_cely", "soucast") if key in payload}
                        )
                serialized_records = None
                serialized_record = mapper_class = payload = None
                del batch_ids, pipeline

            with transaction.atomic():
                try:
                    if has_organization_records and performed_action != ImportDataAdminForm.PERFORMED_ACTION_DELETE:
                        OrganizaceMapper.validate_batch_ordering(organization_payloads, performed_action)
                finally:
                    organization_payloads.clear()
                    organization_payloads = None

                primary_keys_flush = RedisResultFlushThrottle(result_flush_seconds)
                for record_id in range(record_count):
                    refresh_import_lock()
                    primary_key_record = None
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value(
                            "cron.tasks.run_data_import.importing_record_data",
                            n=record_id + 1,
                            total=record_count,
                        ),
                    )
                    deleted_records_before = len(deleted_records)
                    try:
                        # Savepoint per row only when the import continues after an error, so a failed row
                        # is rolled back alone; otherwise the whole data transaction is rolled back below.
                        with transaction.atomic(savepoint=not stop_when_error):
                            if performed_action in (
                                ImportDataAdminForm.PERFORMED_ACTION_INSERT,
                                ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
                            ):
                                fedora_transaction = DryRunFedoraTransaction()
                            else:
                                fedora_transaction = FedoraDeletionOnlyTransaction()
                                fedora_transaction.override_tombstone = True
                            mapper_class, serialized_record = _decode_staged_import_record(
                                redis_connector.get(record_key(record_id))
                            )
                            mapper_classes[record_id] = mapper_class
                            records = mapper_class(serialized_record).create_records(performed_action)
                            if (
                                performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE
                                and not mapper_class.allow_update
                            ):
                                raise ImportDataError(_("cron.tasks.run_data_import.update_now_allowed"))
                            if mapper_class == SouborMapper:
                                if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
                                    for record in records:
                                        record: Soubor
                                        fedora_update_targets = mapper_class.fedora_update_targets(record)
                                        related_history_targets = SouborMapper.get_related_history_targets(record)
                                        for related_target in related_history_targets:
                                            if getattr(related_target, "ident_cely", None):
                                                fedora_update_targets.add((related_target.__class__, related_target.pk))
                                            add_updated_history(mapper_class, related_target, record_id)
                                        add_item_fedora_update_target(fedora_update_targets, record_id)
                                        pending_soubor_fedora_deletes.append(
                                            {
                                                "record_id": record_id,
                                                "soubor": record,
                                                "navazany_objekt": (
                                                    record.vazba.navazany_objekt if record.vazba_id else None
                                                ),
                                            }
                                        )
                                    # This transaction carries no Fedora work (the delete is deferred below),
                                    # but it is still queued so that nothing commits inside atomic().
                                    queue_fedora_delete_commit(record_id, fedora_transaction)
                                    push_row_progress_id(record_id)
                                    redis_connector.rpush(
                                        job_key("import_data_progress_details_tr"), "cron.tasks.run_data_import.success"
                                    )
                                    continue
                                for record in records:
                                    record.import_record_id = record_id
                                import_files_list += records
                                import_files_record_ids.add(record_id)
                                record: Soubor = records[0]
                                push_row_progress_id(record_id)
                                redis_connector.rpush(
                                    job_key("import_data_progress_details_tr"), "cron.tasks.run_data_import.file"
                                )
                                continue
                            if mapper_class in (DistribuceMapper, ParadataMapper):
                                # Distributions and paradata change only Fedora; the returned Soubor is an
                                # existing row that must not be saved or deleted by the generic branch below.
                                for record in records:
                                    record.import_record_id = record_id
                                if mapper_class is DistribuceMapper:
                                    import_distributions_list += records
                                else:
                                    import_paradata_list += records
                                import_files_record_ids.add(record_id)
                                push_row_progress_id(record_id)
                                redis_connector.rpush(
                                    job_key("import_data_progress_details_tr"),
                                    (
                                        "cron.tasks.run_data_import.file_removed"
                                        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE
                                        else "cron.tasks.run_data_import.file"
                                    ),
                                )
                                continue
                            for record in records:
                                record.active_transaction = fedora_transaction
                                if isinstance(record, ModelWithMetadata):
                                    primary_key_record = record
                                elif hasattr(record, "ident_cely") and primary_key_record is None:
                                    primary_key_record = record
                                if mapper_class == UzivatelOpravneniMapper:
                                    record: User
                                    group = Group.objects.get(name=serialized_record["skupina"])
                                    if (
                                        performed_action
                                        in (
                                            ImportDataAdminForm.PERFORMED_ACTION_INSERT,
                                            ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
                                        )
                                        and group not in record.groups.all()
                                    ):
                                        record.groups.add(group)
                                    elif (
                                        performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE
                                        and group in record.groups.all()
                                    ):
                                        record.groups.remove(group)
                                    else:
                                        continue
                                    pending_fedora_update.append((mapper_class, record))
                                    pending_history_update.append((mapper_class, record))
                                elif mapper_class == UzivatelNotifikaceMapper:
                                    record: User
                                    group = UserNotificationType.objects.get(ident_cely=serialized_record["notifikace"])
                                    if (
                                        performed_action
                                        in (
                                            ImportDataAdminForm.PERFORMED_ACTION_INSERT,
                                            ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
                                        )
                                        and group not in record.notification_types.all()
                                    ):
                                        record.notification_types.add(group)
                                    elif (
                                        performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE
                                        and group in record.notification_types.all()
                                    ):
                                        record.notification_types.remove(group)
                                    else:
                                        continue
                                    pending_fedora_update.append((mapper_class, record))
                                    pending_history_update.append((mapper_class, record))
                                else:
                                    if performed_action in (
                                        ImportDataAdminForm.PERFORMED_ACTION_INSERT,
                                        ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
                                    ):
                                        if isinstance(record, Model):
                                            record_db = mapper_class.load_record_from_db(record)
                                            record_db_dict = _model_to_comparable_dict(record_db) if record_db else None
                                            mapper_class.create_relations(record)
                                            mapper_class.record_postprocessing(
                                                record, performed_action, fedora_transaction
                                            )
                                            if (
                                                mapper_class is OrganizaceMapper
                                                and performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE
                                            ):
                                                update_fields = set(serialized_record) - {"ident_cely"}
                                                if update_fields:
                                                    record.save(update_fields=update_fields)
                                            else:
                                                record.save()
                                            mapper_class.after_record_change(record)
                                            record_saved = mapper_class.load_record_from_db(record)
                                            if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
                                                created_fedora_targets.add((record.__class__, record.pk))
                                                if getattr(record, "ident_cely", None):
                                                    created_fedora_targets.add(record.ident_cely)
                                            pending_fedora_update.append((mapper_class, record_saved or record))
                                            for related_target in mapper_class.get_related_update_targets(record):
                                                add_updated_history(mapper_class, related_target, record_id)
                                                add_item_fedora_update_target(
                                                    {(related_target.__class__, related_target.pk)}, record_id
                                                )
                                            record_dict = _model_to_comparable_dict(record_saved or record)
                                            if (
                                                performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT
                                                or record_dict != record_db_dict
                                            ) and mapper_class is not SouborMapper:
                                                pending_history_update.append((mapper_class, record_saved or record))

                                        else:
                                            raise ValueError(
                                                "{} {}".format(
                                                    _("cron.tasks.run_data_import.error.not_model"), record_id
                                                )
                                            )
                                    elif performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
                                        fedora_update_targets = mapper_class.fedora_update_targets(record)
                                        if isinstance(record, Model):
                                            fedora_update_targets = {
                                                target
                                                for target in fedora_update_targets
                                                if target != (record.__class__, record.pk)
                                                and target != getattr(record, "ident_cely", None)
                                            }
                                        add_item_fedora_update_target(fedora_update_targets, record_id)
                                        history_target = mapper_class.get_record_history(record)
                                        if history_target is not None and history_target is not record:
                                            add_updated_history(mapper_class, history_target, record_id)
                                        deleted_records[(record.__class__, record.pk)] = getattr(
                                            record, "ident_cely", None
                                        )
                                        mapper_class.before_record_delete(record, fedora_transaction)
                                        record.active_transaction = fedora_transaction
                                        record.delete()
                                        mapper_class.after_record_change(record)
                            # Defer the real commit until the database transaction has committed
                            # mirrors the Soubor delete deferral below.
                            if performed_action == ImportDataAdminForm.PERFORMED_ACTION_DELETE:
                                deleted_record = primary_key_record or (records[0] if records else None)
                                queue_fedora_delete_commit(
                                    record_id,
                                    fedora_transaction,
                                    {"ident_cely": getattr(deleted_record, "ident_cely", None)},
                                )
                            else:
                                fedora_transaction.mark_transaction_as_closed()

                            for item in pending_history_update:
                                mapper_class, record = item
                                history_target = mapper_class.get_record_history(record)
                                add_updated_history(
                                    mapper_class, history_target, record_id, own_record=history_target == record
                                )
                            pending_history_update.clear()

                            for item in pending_fedora_update:
                                mapper_class, record = item
                                add_item_fedora_update_target(mapper_class.fedora_update_targets(record), record_id)
                            pending_fedora_update.clear()

                            # Records the signals asked to delete during the row (e.g. an unconfirmed PIAN left
                            # without DJs); deleted like DELETE rows, with the Fedora part committed after the DB.
                            for orphan in getattr(fedora_transaction, "pending_deletions", ()):
                                orphan_transaction = FedoraDeletionOnlyTransaction()
                                queue_fedora_delete_commit(
                                    record_id, orphan_transaction, {"ident_cely": getattr(orphan, "ident_cely", None)}
                                )
                                deleted_records[(orphan.__class__, orphan.pk)] = getattr(orphan, "ident_cely", None)
                                orphan.active_transaction = orphan_transaction
                                orphan.skip_container_check = True
                                orphan.delete()

                            add_item_fedora_update_target(fedora_transaction.updated_ident_cely, record_id)
                            logger.info(
                                "cron.tasks.run_data_import.success", extra={"index": record_id, "job_id": job_id}
                            )
                            push_row_progress_id(record_id)
                            redis_connector.rpush(
                                job_key("import_data_progress_details_tr"), "cron.tasks.run_data_import.success"
                            )
                            if primary_key_record:
                                import_primary_keys[record_id] = "ident_cely: {}".format(primary_key_record.ident_cely)
                            else:
                                import_primary_keys[record_id] = records[0].pk
                            # The whole map is rewritten, so only on a timer; the final state is written after the loop.
                            if primary_keys_flush.should_flush():
                                redis_connector.set(
                                    job_key("import_data_primary_keys"),
                                    json.dumps(import_primary_keys),
                                    ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                                )
                    except Exception as err:
                        logger.error(
                            "cron.tasks.run_data_import.error",
                            extra={
                                "error": err,
                                "index": record_id,
                                "job_id": job_id,
                                "traceback": traceback.format_exc(),
                            },
                        )
                        fedora_transaction.rollback_transaction()
                        if stop_when_error:
                            transaction.set_rollback(True)
                            data_rolled_back = True
                        push_row_progress_id(record_id)
                        # Raw error envelope: the row-failure message is composed at raise time from
                        # a translated sentence + runtime data (err, serialized_record, action);
                        # rendered verbatim (carve-out, see translation_value docstring). The traceback
                        # goes only to the log above.
                        redis_connector.rpush(
                            job_key("import_data_progress_details_tr"),
                            translation_value(
                                "cron.tasks.run_data_import.error.row",
                                raw=True,
                                message=format_message(
                                    gettext_noop("cron.tasks.run_data_import.error.message"),
                                    error=err,
                                    record=serialized_record,
                                    action=performed_action,
                                ),
                            ),
                        )
                        if stop_when_error:
                            fedora_update_targets_dict = {}
                            updated_history_dict = defaultdict(new_history_entry)
                            deleted_records.clear()
                        else:
                            discard_failed_row(record_id, fedora_transaction, deleted_records_before)
                        pending_fedora_update.clear()
                        pending_history_update.clear()
                        failed = True
                    stopped = redis_connector.get(job_key("import_data_stop")) is not None or stop_after_error()
                    if stopped:
                        if not stop_after_error():
                            # User stop during the data phase: roll back every record committed so far
                            # so the abort leaves nothing persisted — a true abort.
                            transaction.set_rollback(True)
                            data_rolled_back = True
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value("cron.tasks.run_data_import.stopped_by_user"),
                            )
                        else:
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value("cron.tasks.run_data_import.failed_during_data_import"),
                            )
                        redis_connector.set(job_key("import_data_stop"), 1)
                        logger.info("cron.tasks.run_data_import.files.insert.stopped", extra={"job_id": job_id})
                        break
                redis_connector.set(
                    job_key("import_data_primary_keys"),
                    json.dumps(import_primary_keys),
                    ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                )
                if not stop_after_error() and not stopped and pending_soubor_fedora_deletes:
                    for delete_index, entry in enumerate(pending_soubor_fedora_deletes):
                        refresh_import_lock()
                        # Status label every VALIDATION_REDIS_UPDATE_INTERVAL files (plus the first one).
                        if delete_index % VALIDATION_REDIS_UPDATE_INTERVAL == 0:
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value(
                                    "cron.tasks.run_data_import.deleting_files_progress",
                                    n=delete_index + 1,
                                    total=len(pending_soubor_fedora_deletes),
                                ),
                            )
                        soubor = entry["soubor"]
                        navazany_objekt = entry["navazany_objekt"]
                        delete_fedora_transaction = FedoraDeletionOnlyTransaction()
                        delete_fedora_transaction.override_tombstone = True
                        # Identity is captured before delete() — afterwards Django clears the pk and
                        # the row is gone, so a post-commit failure could not be reported.
                        queue_fedora_delete_commit(
                            entry["record_id"],
                            delete_fedora_transaction,
                            {
                                "soubor": soubor.nazev,
                                "path": soubor.path,
                                "repository_uuid": soubor.repository_uuid,
                            },
                        )
                        try:
                            with transaction.atomic(savepoint=not stop_when_error):
                                soubor.active_transaction = delete_fedora_transaction
                                soubor.suppress_signal = True
                                soubor.delete()
                                if navazany_objekt is not None:
                                    FedoraRepositoryConnector(
                                        navazany_objekt, delete_fedora_transaction
                                    ).delete_binary_file(soubor)
                        except Exception as err:
                            logger.error(
                                "cron.tasks.run_data_import.soubor_delete.error",
                                extra={"job_id": job_id, "pk": soubor.pk, "error": err},
                            )
                            failed = True
                            if stop_when_error:
                                transaction.set_rollback(True)
                                data_rolled_back = True
                                redis_connector.set(
                                    job_key("import_data_status_message_tr"),
                                    translation_value("cron.tasks.run_data_import.failed_during_data_import"),
                                )
                                redis_connector.set(job_key("import_data_stop"), 1)
                                break
                            # The file stays in the database and in Fedora; only this delete is dropped, together
                            # with the row's history and Fedora targets. The row deleted no other records.
                            discard_failed_row(entry["record_id"], None, len(deleted_records))
                            delete_error_result = fedora_error_envelope(err)
                            import_fedora_result[entry["record_id"]].append(delete_error_result)
                            # The row was already reported as saved; its delete did not happen.
                            set_row_status(entry["record_id"], delete_error_result)
                if not stop_after_error() and not stopped:
                    drop_deleted_record_targets()
                    fedora_target_items = list(fedora_update_targets_dict)
                    fedora_target_results = [
                        {
                            "ident_cely": fedora_target_identity(item),
                            "transaction_uid": None,
                            "record_ids": sorted(fedora_update_targets_record_ids_dict.get(item, set())),
                            "result": translation_value("cron.tasks.run_data_import.fedora_target_unattempted"),
                        }
                        for item in fedora_target_items
                    ]
                    redis_connector.set(job_key("import_fedora_target_results_tr"), json.dumps(fedora_target_results))
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.saving_report"),
                    )
                    # Fail closed before the data transaction commits. Once the commit succeeds, a
                    # hard worker exit can no longer leave committed database changes without the
                    # complete actionable Fedora plan already present in the durable XLSX report.
                    if save_import_report_to_disk(job_id, redis_connector, reports_directory_path) is None:
                        transaction.set_rollback(True)
                        data_rolled_back = True
                        failed = True
                        stop_when_error = True
                        redis_connector.set(
                            job_key("import_data_status_message_tr"),
                            translation_value("cron.tasks.run_data_import.failed_during_data_import"),
                        )
                        redis_connector.set(job_key("import_data_stop"), 1)
                        logger.error(
                            "cron.tasks.run_data_import.fedora_plan_report_save_failed", extra={"job_id": job_id}
                        )
                if not stop_after_error() and not stopped:
                    # Recheck before committing a batch whose last work unit may have taken a long time.
                    refresh_import_lock()
                    # A stop can arrive while the final work unit or its durable report is being
                    # written.  It must still abort this open data transaction rather than leave
                    # the batch committed and only halt the later phases.
                    stopped = redis_connector.get(job_key("import_data_stop")) is not None
                    if stopped:
                        transaction.set_rollback(True)
                        data_rolled_back = True
                        redis_connector.set(
                            job_key("import_data_status_message_tr"),
                            translation_value("cron.tasks.run_data_import.stopped_by_user"),
                        )
                if stop_after_error() or stopped:
                    # Nothing from this batch will persist — do not leave the queued Fedora
                    # transactions open.
                    rollback_pending_fedora_delete_commits()
                else:
                    # The commit runs when atomic() exits and reports no progress of its own.
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.committing_data"),
                    )
                    if pending_fedora_delete_commits:
                        # The database is the single commit point: Fedora deletions are committed only
                        # after the database transaction commits, so a rollback — including a failure of
                        # the database commit itself — can never leave them committed.
                        transaction.on_commit(commit_pending_fedora_delete_commits)
        except Exception as err:
            # An exception propagating out of the atomic() block rolls the data phase back. This also
            # covers a failure of the database commit itself: Django then discards the on_commit
            # callbacks, so the queued Fedora deletions are still uncommitted and can be aborted here.
            rollback_pending_fedora_delete_commits()
            data_rolled_back = True
            if not isinstance(err, ImportLockLostError):
                redis_connector.set(
                    job_key("import_data_status_message_tr"),
                    translation_value("cron.tasks.run_data_import.failed_during_data_import"),
                )
            redis_connector.set(job_key("import_data_stop"), 1)
            logger.error("cron.tasks.run_data_import.database_error", extra={"error": err, "job_id": job_id})
            for record_id in range(record_count):
                push_row_progress_id(record_id)
                redis_connector.rpush(
                    job_key("import_data_progress_details_tr"),
                    translation_value(
                        "cron.tasks.run_data_import.error.database_error",
                        raw=True,
                        message="{}: {}, ".format(_("cron.tasks.run_data_import.error.database_error"), err),
                    ),
                )
            failed = True
            stop_when_error = True
            fedora_update_targets_dict = {}
            updated_history_dict = defaultdict(new_history_entry)
            deleted_records.clear()
            fedora_target_items = []
            fedora_target_results = []
            redis_connector.set(job_key("import_fedora_target_results_tr"), json.dumps(fedora_target_results))
            pending_fedora_update.clear()
            pending_history_update.clear()

        if stop_after_error():
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FAILED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        elif not stopped:
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_DATA_DONE,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        if not stop_after_error() and not stopped:
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.creating_history_records"),
            )
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)

        # Relabel committed "success" markers to "rolled_back" whenever the data phase was rolled
        # back — both on failure and on a user stop during the data phase.
        if data_rolled_back:
            success_marker = "cron.tasks.run_data_import.success".encode("utf-8")
            rollback_marker = "cron.tasks.run_data_import.rolled_back".encode("utf-8")
            details = redis_connector.lrange(job_key("import_data_progress_details_tr"), 0, -1)
            for index, detail in enumerate(details):
                if detail == success_marker:
                    redis_connector.lset(job_key("import_data_progress_details_tr"), index, rollback_marker)

        history_total = len(updated_history_dict)
        redis_connector.set(job_key("import_data_history_total"), history_total, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        redis_connector.set(job_key("import_data_history_progress"), 0, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        history_skipped_id = "cron.tasks.run_data_import.history_record_skipped"
        for record_id in range(record_count):
            if record_id not in import_history_record_result:
                import_history_record_result[record_id] = history_skipped_id
        redis_connector.set(job_key("import_data_history_record_result_tr"), json.dumps(import_history_record_result))
        history_results_flush = RedisResultFlushThrottle(result_flush_seconds)
        for history_index, (history_target_key, entry) in enumerate(updated_history_dict.items()):
            # Honor a stop — whether set during the data phase (skips history entirely) or arriving
            # now during the history phase. Data is already committed at this point, so
            # this only halts further work; it does not roll back.
            if not stop_after_error() and not stopped and redis_connector.get(job_key("import_data_stop")) is not None:
                stopped = True
                redis_connector.set(
                    job_key("import_data_status_message_tr"),
                    translation_value("cron.tasks.run_data_import.stopped_by_user"),
                )
            if stop_after_error() or stopped:
                break
            try:
                refresh_import_lock()
            except ImportLockLostError:
                redis_connector.set(
                    job_key("import_data_history_record_result_tr"), json.dumps(import_history_record_result)
                )
                raise
            if not stop_after_error() and not stopped:
                redis_connector.set(
                    job_key("import_data_status_message_tr"),
                    translation_value(
                        "cron.tasks.run_data_import.creating_history_records_progress",
                        n=history_index + 1,
                        total=history_total,
                    ),
                )
            history_target_class, history_target_pk = history_target_key
            record_ids = entry["record_ids"]
            files = {entry["file_by_record_id"][rid] for rid in record_ids}
            try:
                record = history_target_class.objects.get(pk=history_target_pk)
                historie_vazba = record.history_vazba if isinstance(record, User) else record.historie
                history_record = Historie(
                    typ_zmeny=IMPORT,
                    uzivatel=transaction_user,
                    vazba=historie_vazba,
                    poznamka=", ".join(sorted(files)),
                )
                history_record.save()
                history_result_value = translation_value(
                    "cron.tasks.run_data_import.history_record_created", pk=history_record.pk
                )
                target_ident_cely = getattr(record, "ident_cely", None)
                # Řádek, jehož změna se zapsala do historie jiného záznamu, ukáže identifikátor toho záznamu.
                other_record_result_value = (
                    translation_value(
                        "cron.tasks.run_data_import.history_record_created_for",
                        pk=history_record.pk,
                        ident_cely=target_ident_cely,
                    )
                    if target_ident_cely
                    else history_result_value
                )
                for record_id in record_ids:
                    import_history_record_result[record_id] = (
                        history_result_value if record_id in entry["own_record_ids"] else other_record_result_value
                    )
            except Exception as err:
                logger.error(
                    "cron.tasks.run_data_import.history.error",
                    extra={"job_id": job_id, "history_target": history_target_key, "error": err},
                )
                failed = True
                if stop_when_error:
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.failed_during_history"),
                    )
                    redis_connector.set(job_key("import_data_stop"), 1)
                history_error_value = translation_value(
                    "cron.tasks.run_data_import.history_record_error", message=str(err)
                )
                for record_id in record_ids:
                    import_history_record_result[record_id] = history_error_value
            redis_connector.set(
                job_key("import_data_history_progress"),
                history_index + 1,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
            if history_results_flush.should_flush():
                redis_connector.set(
                    job_key("import_data_history_record_result_tr"), json.dumps(import_history_record_result)
                )
        redis_connector.set(job_key("import_data_history_record_result_tr"), json.dumps(import_history_record_result))

        if stop_after_error():
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FAILED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        elif not stopped:
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_HISTORY_DONE,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        if not stop_after_error() and not stopped:
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.updating_fedora_records"),
            )
        fedora_total = len(fedora_update_targets_dict)
        redis_connector.set(job_key("import_data_fedora_total"), fedora_total, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        redis_connector.set(job_key("import_data_fedora_progress"), 0, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
        fedora_skipped_id = FEDORA_SKIPPED_ID
        fedora_waiting_data_import_id = "cron.tasks.run_data_import.fedora_waiting_data_import"
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)
        if not stop_after_error() and not stopped:
            fedora_pending_record_ids = set()
            for affected_ids in fedora_update_targets_record_ids_dict.values():
                fedora_pending_record_ids.update(affected_ids)
            for record_id in range(record_count):
                if record_id in import_fedora_result:
                    continue
                if record_id not in fedora_pending_record_ids:
                    if record_id in import_files_record_ids:
                        import_fedora_result[record_id] = [fedora_waiting_data_import_id]
                    else:
                        import_fedora_result[record_id] = [fedora_skipped_id]
            redis_connector.set(job_key("import_fedora_result_tr"), json.dumps(import_fedora_result))

            def write_fedora_target(item):
                """
                Zapíše metadata jednoho cíle do Fedory; běží ve vlákně ``run_parallel``.

                Zápis provede ``save_record_metadata``.

                :param item: Cíl Fedora fáze, dvojice ``(třída, pk)`` nebo ``ident_cely``.
                :return: Dvojice ``(záznam, transakce záznamu)``.
                :raises FedoraTargetWriteError: Pokud načtení nebo zápis selže; nese záznam a selhanou transakci.
                """
                try:
                    if isinstance(item, tuple) and len(item) == 2:
                        item_class, item_pk = item
                        record = item_class.objects.get(pk=item_pk)
                    else:
                        record = get_record_from_ident(item)
                except Exception as err:
                    raise FedoraTargetWriteError(err, None, None) from err
                return record, save_record_metadata(record, transaction_user)

            completed_targets = 0
            fedora_results_flush = RedisResultFlushThrottle(result_flush_seconds)

            # Číselníky jsou v tuto chvíli potvrzené, sdílená cache je tedy po zbytek fáze platná.
            def record_target_outcome(fedora_index, item, outcome):
                """
                Zaznamená výsledek zápisu jednoho cíle do výsledků řádků, listu Fedora a průběhu.

                Volá se pro každý výsledek z ``run_parallel`` a po předčasném ukončení fáze i přes
                ``on_abandoned`` pro cíle, které ještě doběhly a zapsaly data.

                :param fedora_index: Pořadí cíle ve ``fedora_target_items``.
                :param item: Cíl Fedora fáze.
                :param outcome: Výsledek zápisu cíle.
                """
                nonlocal completed_targets, failed
                if outcome.status is OutcomeStatus.UNATTEMPTED:
                    return
                completed_targets += 1
                affected_record_ids = fedora_update_targets_record_ids_dict.get(item, set())
                if outcome.status is OutcomeStatus.SUCCESS:
                    record, target_transaction = outcome.value
                    fedora_target_results[fedora_index].update(
                        {
                            "ident_cely": getattr(record, "ident_cely", None)
                            or fedora_target_results[fedora_index]["ident_cely"],
                            "transaction_uid": target_transaction.uid,
                            "result": translation_value(
                                "cron.tasks.run_data_import.fedora_target_created"
                                if item in created_fedora_targets
                                else "cron.tasks.run_data_import.fedora_target_success"
                            ),
                        }
                    )
                    for record_id in affected_record_ids:
                        if hasattr(record, "ident_cely"):
                            fedora_result_str = "{} ({})".format(target_transaction.uid, record.ident_cely)
                        else:
                            fedora_result_str = target_transaction.uid
                        # Raw envelope: the fedora transaction UID (+ ident_cely) is pure runtime data,
                        # not a translation; rendered verbatim.
                        import_fedora_result[record_id].append(
                            translation_value(
                                "cron.tasks.run_data_import.fedora_record", raw=True, message=fedora_result_str
                            )
                        )
                else:
                    target_error = outcome.error
                    err = target_error.error
                    logger.error(
                        "cron.tasks.run_data_import.fedora.error",
                        extra={
                            "job_id": job_id,
                            "list": sorted(affected_record_ids, key=str),
                            "error": err,
                            "traceback": outcome.traceback,
                        },
                    )
                    fedora_error_result = fedora_error_envelope(err)
                    for record_id in affected_record_ids:
                        import_fedora_result[record_id].append(fedora_error_result)
                    # The record may be unset (the exception can occur before it's loaded), and its
                    # ident_cely may be missing even when set — fall back to the raw target key.
                    fedora_target_results[fedora_index].update(
                        {
                            "ident_cely": getattr(target_error.record, "ident_cely", None)
                            or fedora_target_results[fedora_index]["ident_cely"],
                            "transaction_uid": getattr(target_error.fedora_transaction, "uid", None),
                            "result": translation_value("cron.tasks.run_data_import.fedora_target_error"),
                        }
                    )
                    if stop_when_error and not failed:
                        redis_connector.set(
                            job_key("import_data_status_message_tr"),
                            translation_value("cron.tasks.run_data_import.failed_during_fedora"),
                        )
                        redis_connector.set(job_key("import_data_stop"), 1)
                    failed = True
                # Both maps cover the whole run, so successes and failures alike are written only on the timer;
                # the final state is written after the phase on every exit.
                if fedora_results_flush.should_flush():
                    redis_connector.set(job_key("import_fedora_result_tr"), json.dumps(import_fedora_result))
                    redis_connector.set(job_key("import_fedora_target_results_tr"), json.dumps(fedora_target_results))
                # A lost lock keeps its error status message instead of a progress message over it.
                if lock_lost_error is None and not stop_after_error() and not stopped:
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value(
                            "cron.tasks.run_data_import.updating_fedora_records_progress",
                            n=completed_targets,
                            total=fedora_total,
                        ),
                    )
                redis_connector.set(
                    job_key("import_data_fedora_progress"),
                    completed_targets,
                    ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                )

            try:
                with sdilena_fk_cache():
                    # closing(): targets still running after an abort are recorded before the handler below.
                    with closing(
                        run_parallel(
                            fedora_target_items,
                            write_fedora_target,
                            workers=import_tuning.fedora_workers,
                            should_stop=should_stop_parallel_phase,
                            on_abandoned=record_target_outcome,
                        )
                    ) as target_outcomes:
                        for fedora_index, item, outcome in target_outcomes:
                            record_target_outcome(fedora_index, item, outcome)
            except BaseException:
                # Results are written only on the flush timer; the state at the abort, including targets
                # recorded through on_abandoned, must still reach the report.
                redis_connector.set(job_key("import_fedora_result_tr"), json.dumps(import_fedora_result))
                redis_connector.set(job_key("import_fedora_target_results_tr"), json.dumps(fedora_target_results))
                raise
            if lock_lost_error is not None:
                redis_connector.set(
                    job_key(f"import_fedora_result{TRANSLATABLE_KEY_SUFFIX}"), json.dumps(import_fedora_result)
                )
                redis_connector.set(
                    job_key(f"import_fedora_target_results{TRANSLATABLE_KEY_SUFFIX}"),
                    json.dumps(fedora_target_results),
                )
                raise lock_lost_error
        redis_connector.set(job_key("import_fedora_result_tr"), json.dumps(import_fedora_result))
        redis_connector.set(job_key("import_fedora_target_results_tr"), json.dumps(fedora_target_results))

        if stop_after_error():
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FAILED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        elif not stopped:
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FEDORA_DONE,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        if not stop_after_error() and not stopped:
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.finalizing"),
            )
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)

        skipped_files: list = []
        # Distributions and paradata need the binary phase for every action, including DELETE —
        # unlike soubory, where the delete happens in the data phase (#3527).
        import_binary_phase_needed = bool(import_distributions_list or import_paradata_list) or (
            bool(import_files_list)
            and performed_action
            in (
                ImportDataAdminForm.PERFORMED_ACTION_INSERT,
                ImportDataAdminForm.PERFORMED_ACTION_UPDATE,
            )
        )
        if not stop_after_error() and not stopped and import_binary_phase_needed:
            refresh_import_lock()
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.file_import.validating_directory_settings"),
            )
            # Re-validate right before using the directory for binary writes: a run can span up to
            # 48h (IMPORT_DATA_RUNNING_TTL_SECONDS), long enough for settings/mount state to change
            # since the start-of-task gate. Shared with core.admin_sites.
            import_directory_path, revalidated_reports_directory_path, dir_error = check_import_report_directory(
                check_writable=False
            )
            if dir_error:
                logger.error(
                    "cron.tasks.run_data_import.import_directory_not_configured",
                    extra={"job_id": job_id, "error": dir_error},
                )
                redis_connector.set(
                    job_key("import_data_status_message_tr"),
                    translation_value("cron.tasks.run_data_import.import_directory_not_configured"),
                )
                redis_connector.set(job_key("import_data_stop"), 1)
                failed = True
                stop_when_error = True
            else:
                reports_directory_path = revalidated_reports_directory_path
            if not stop_after_error():
                fedora_transaction = None
                filename = None
                record_id = None
                related_metadata_log_context = {}

                def report_file_phase_error(err, error_traceback=None):
                    """Zaznamená chybu souboru, distribuce nebo metadat navázaného záznamu ve fázi souborů.

                    Vrátí rozpracovanou Fedora transakci, chybu zaloguje a zapíše k řádku importu. Pokud má
                    import po chybě skončit, nastaví i stavovou zprávu a příznak zastavení importu.

                    :param err: Výjimka zachycená při zpracování položky.
                    :param error_traceback: Výpis zásobníku z vlákna ``run_parallel``, kde chyba vznikla; bez něj
                        se použije výpis právě ošetřované výjimky.
                    :return: Výsledek chyby pro report Fedory, který lze zapsat i k dalším dotčeným řádkům."""
                    nonlocal failed
                    if fedora_transaction is not None:
                        fedora_transaction.rollback_transaction()
                    log_extra = {"error": err, "job_id": job_id, "file": filename, **related_metadata_log_context}
                    error_result = translation_value("cron.tasks.run_data_import.error.raw", raw=True, message=str(err))
                    if isinstance(err, SouborMissingRepositoryUuidError):
                        log_event, status_id = "files.missing_repository_uuid", "failed_missing_repository_uuid"
                        log_extra["pk"] = err.soubor_pk
                    elif isinstance(err, SouborMimeUnsupportedError):
                        log_event, status_id = "files.mime_unsupported", "failed_mime_unsupported"
                        log_extra["mime_type"] = err.mime_type
                    elif isinstance(err, SouborMimeExtensionMismatchError):
                        log_event, status_id = "files.mime_extension_mismatch", "failed_mime_extension_mismatch"
                        log_extra["mime_type"] = err.mime_type
                    elif isinstance(err, SouborMimeNotAllowedError):
                        log_event, status_id = "files.mime_not_allowed", "failed_mime_not_allowed"
                        log_extra.update(mime_type=err.mime_type, info=err.navazany_ident_cely)
                    elif isinstance(err, FedoraError):
                        log_event, status_id = "files.fedora_error", "failed_during_fedora"
                        log_extra["traceback"] = error_traceback or traceback.format_exc()
                        error_result = fedora_error_envelope(err)
                    else:
                        log_event, status_id = "directory_error", "cannot_read_from_directory"
                        log_extra["traceback"] = error_traceback or traceback.format_exc()
                        error_result = translation_value(
                            "cron.tasks.run_data_import.cannot_read_from_directory",
                            raw=True,
                            message="{}: {}".format(_("cron.tasks.run_data_import.cannot_read_from_directory"), err),
                        )
                    logger.error("cron.tasks.run_data_import.{}".format(log_event), extra=log_extra)
                    if record_id is not None:
                        import_fedora_result[record_id] = [error_result]
                        set_row_status(record_id, error_result)
                    if stop_when_error:
                        redis_connector.set(job_key("import_data_stop"), 1)
                        redis_connector.set(
                            job_key("import_data_status_message_tr"),
                            translation_value("cron.tasks.run_data_import.{}".format(status_id)),
                        )
                    failed = True
                    return error_result

                try:
                    redis_connector.set(
                        job_key("import_data_status_message_tr"),
                        translation_value("cron.tasks.run_data_import.file_import.connected"),
                    )
                    redis_connector.set(
                        job_key("import_data_files_total"),
                        len(import_files_list) + len(import_distributions_list) + len(import_paradata_list),
                        ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
                    )
                    redis_connector.set(job_key("import_data_files_progress"), 0, ex=IMPORT_DATA_RUNNING_TTL_SECONDS)
                    pending_related_metadata: dict = {}
                    # Skip reasons per import row; a row whose files were all skipped shows them as its Fedora result.
                    skipped_file_reasons: dict = {}

                    def skip_file(skipped_ident_cely, skipped_filename, reason_tr):
                        """Zapíše přeskočený soubor do reportu.

                        Přeskočení se týká pouze deterministických podmínek vázaných na jeden řádek
                        (konflikt názvu, chybějící binární soubor). Zbytek importu pokračuje dál.

                        :param skipped_ident_cely: Identifikátor navázaného záznamu.
                        :param skipped_filename: Název přeskočeného souboru.
                        :param reason_tr: Překladové ID důvodu přeskočení.
                        """
                        skipped_files.append(skipped_filename)
                        redis_connector.rpush(
                            job_key("import_data_files"),
                            json.dumps(
                                {
                                    "ident_cely": skipped_ident_cely,
                                    "file_name": skipped_filename,
                                    "size_mb": None,
                                    "additional_info_tr": reason_tr,
                                }
                            ),
                        )
                        logger.info(
                            "cron.tasks.run_data_import.files.skipped",
                            extra={
                                "job_id": job_id,
                                "ident_cely": skipped_ident_cely,
                                "file": skipped_filename,
                                "info": reason_tr,
                            },
                        )

                    def upload_soubor(soubor):
                        """
                        Nahraje jeden soubor do Fedory a uloží ho do databáze; běží ve vlákně ``run_parallel``.

                        Kroky i kontroly jsou stejné jako v dřívější sériové smyčce. Do Redisu nic nezapisuje,
                        výsledek vrací hlavnímu vláknu. Při chybě vrátí svou Fedora transakci a chybu vyvolá dál.

                        :param soubor: Importovaný záznam ``Soubor``.
                        :return: Slovník výsledku se stavem ``uploaded`` nebo ``skipped`` a údaji pro report.
                        """
                        ident_cely = soubor.vazba.navazany_objekt.ident_cely
                        filename = soubor.nazev
                        file_path = os.path.join(import_directory_path, filename)
                        result = {"record_id": getattr(soubor, "import_record_id", None), "filename": filename}
                        name_conflict_query = Soubor.objects.filter(nazev=filename, vazba=soubor.vazba)
                        if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
                            if name_conflict_query.exists():
                                return {
                                    **result,
                                    "status": "skipped",
                                    "reason_tr": "cron.tasks.run_data_import.file_name_exists_insert",
                                }
                        elif performed_action == ImportDataAdminForm.PERFORMED_ACTION_UPDATE:
                            if name_conflict_query.exclude(pk=soubor.pk).exists():
                                return {
                                    **result,
                                    "status": "skipped",
                                    "reason_tr": "cron.tasks.run_data_import.file_name_exists_update",
                                }
                        if not os.path.isfile(file_path):
                            return {
                                **result,
                                "status": "skipped",
                                "reason_tr": "cron.tasks.run_data_import.file_not_found_in_directory",
                            }
                        upload_transaction = None
                        try:
                            if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
                                soubor = name_conflict_query.first() or soubor
                            upload_transaction = FedoraTransaction()
                            conn = FedoraRepositoryConnector(
                                soubor.vazba.navazany_objekt, upload_transaction, skip_container_check=False
                            )
                            with open(file_path, "rb") as f:
                                bio = BytesIO(f.read())
                            mimetype = Soubor.get_mime_types(bio)
                            mime_extensions = Soubor.extensions_for_mime(mimetype)
                            if not mime_extensions:
                                raise SouborMimeUnsupportedError(filename, mimetype)
                            file_extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
                            if file_extension not in mime_extensions:
                                raise SouborMimeExtensionMismatchError(filename, file_extension, mimetype)
                            if mimetype not in Soubor.allowed_mimes_for_record(soubor.vazba.navazany_objekt):
                                raise SouborMimeNotAllowedError(filename, mimetype, ident_cely)
                            if mimetype in ["image/png", "image/jpeg", "image/tiff"] and isinstance(
                                soubor.vazba.navazany_objekt, SamostatnyNalez
                            ):
                                bio = Soubor.remove_gps_data(bio)
                            if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
                                rep_bin_file = conn.save_binary_file(filename, mimetype, bio)
                            elif not soubor.repository_uuid:
                                raise SouborMissingRepositoryUuidError(soubor.pk, filename)
                            else:
                                rep_bin_file = conn.update_binary_file(
                                    filename, mimetype, bio, soubor.repository_uuid, save_thumbs=True
                                )

                            # The DB writes run as one unit and the Fedora transaction is committed as the last
                            # step inside it. A failure of any DB write rolls back the still-open Fedora
                            # transaction, so an UPDATE keeps its old binary together with its old checksum and
                            # an INSERT leaves no orphaned binary. A failed Fedora commit raises inside the block
                            # and rolls the DB back, so no row points at content Fedora never committed. Only a
                            # failure of the DB commit itself, after the Fedora commit, can leave them apart.
                            with transaction.atomic():
                                soubor.mimetype = mimetype
                                soubor.size_mb = rep_bin_file.size_mb
                                soubor.sha_512 = rep_bin_file.sha_512
                                soubor.path = rep_bin_file.url_without_domain
                                soubor.rozsah = soubor.calculate_rozsah(bio, filename)
                                soubor.suppress_signal = True
                                soubor.save()
                                if performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT:
                                    soubor.create_soubor_vazby()
                                # Až tady má soubor vazbu na historii — u INSERTu vzniká řádek i vazba
                                # teprve po zápisu do Fedory, takže náhledy se do historie doplňují zde.
                                soubor.zaznamenej_distribuce(rep_bin_file.thumb_writes)
                                history_record = Historie(
                                    typ_zmeny=IMPORT,
                                    uzivatel=transaction_user,
                                    vazba=soubor.historie,
                                    poznamka="{} {}".format(_("cron.tasks.run_data_import.imported_file"), filename),
                                )
                                history_record.save()
                                related_metadata = [
                                    (target.__class__, target.pk, target.ident_cely)
                                    for target in SouborMapper.get_related_history_targets(soubor)
                                    if getattr(target, "ident_cely", None)
                                ]
                                logger.info(
                                    "cron.tasks.run_data_import.files.insert.saved",
                                    extra={
                                        "file": filename,
                                        "ident_cely": ident_cely,
                                        "job_id": job_id,
                                    },
                                )
                                soubor.active_transaction = upload_transaction
                                soubor.save()
                                navazany = soubor.vazba.navazany_objekt
                                related_metadata.append((navazany.__class__, navazany.pk, navazany.ident_cely))
                                upload_transaction.mark_transaction_as_closed()
                        except Exception:
                            if upload_transaction is not None:
                                upload_transaction.rollback_transaction()
                            raise
                        return {
                            **result,
                            "status": "uploaded",
                            "size_mb": rep_bin_file.size_mb,
                            "mimetype": mimetype,
                            "history_pk": history_record.pk,
                            "related_metadata": related_metadata,
                        }

                    def upload_owner_files(owner_group):
                        """
                        Nahraje postupně všechny soubory jednoho vlastníka; běží ve vlákně ``run_parallel``.

                        Soubory jednoho vlastníka tak nikdy nezapisují do Fedory souběžně. Před každým souborem
                        ověří zastavení uživatelem a předčasné ukončení fáze (``files_abort``, např. po chybě
                        zápisu do Redisu v hlavním vlákně), jejíž výsledky by už nikdo nepřevzal; po chybě
                        souboru při volbě „zastavit po chybě“ další soubory vlastníka už nenahraje. Selže-li sama
                        kontrola zastavení (např. čtení z Redisu), vrátí výsledky dosud nahraných souborů a za nimi
                        výsledek ``failed`` s příznakem ``stops_import``, aby hlavní vlákno nahrané soubory zapsalo
                        do reportu a import zastavilo.

                        Chyba, která import zastavuje, nastaví ``files_abort`` hned ve vlákně: ostatní vlastníci tak
                        nezačnou další soubor dřív, než hlavní vlákno výsledek převezme a zapíše zastavení do Redisu.

                        S jedním vláknem běží v hlavním vlákně a ``run_parallel`` kontroluje zastavení jen jednou
                        za vlastníka. Před každým souborem proto volá ``should_stop_parallel_phase``, která obnoví
                        importní zámek: jinak by vlastník nahrávaný déle než pět minut umožnil reset běžícího
                        importu a uvolnění jeho zámku. S více vlákny zámek obnovuje hlavní vlákno během čekání.

                        :param owner_group: Slovník vlastníka s ``ident_cely`` a ``files``, seznamem dvojic
                            ``(pořadí souboru v importu, Soubor)`` v pořadí importu.
                        :return: Seznam výsledků zpracovaných souborů ve stejném pořadí; chyba souboru je
                            výsledek se stavem ``failed``, výjimkou a výpisem zásobníku.
                        """
                        results = []
                        for file_index, soubor in owner_group["files"]:
                            try:
                                if import_tuning.fedora_file_workers <= 1:
                                    stop = should_stop_parallel_phase()
                                else:
                                    stop = (
                                        files_abort.is_set()
                                        or redis_connector.get(job_key("import_data_stop")) is not None
                                    )
                            except Exception as err:
                                results.append(
                                    {
                                        "status": "failed",
                                        "record_id": None,
                                        "filename": None,
                                        "error": err,
                                        "traceback": traceback.format_exc(),
                                        "stops_import": True,
                                    }
                                )
                                files_abort.set()
                                break
                            if stop:
                                break
                            logger.debug(
                                "cron.tasks.run_data_import.files.import_started",
                                extra={"job_id": job_id, "index": file_index, "file": soubor.nazev},
                            )
                            try:
                                result = upload_soubor(soubor)
                            except Exception as err:
                                result = {
                                    "status": "failed",
                                    "record_id": getattr(soubor, "import_record_id", None),
                                    "filename": soubor.nazev,
                                    "error": err,
                                    "traceback": traceback.format_exc(),
                                }
                            results.append(result)
                            if result["status"] == "failed" and stop_when_error:
                                # Other owners must not wait for the main thread to write the stop key.
                                files_abort.set()
                                break
                        return results

                    owner_groups: dict = {}
                    for file_index, soubor in enumerate(import_files_list):
                        owner = soubor.vazba.navazany_objekt
                        owner_group = owner_groups.setdefault(
                            (owner.__class__, owner.pk), {"ident_cely": owner.ident_cely, "files": []}
                        )
                        owner_group["files"].append((file_index, soubor))
                    files_done = 0
                    file_results_flush = RedisResultFlushThrottle(result_flush_seconds)
                    files_abort = threading.Event()

                    def record_owner_outcome(_owner_index, owner_group, outcome):
                        """
                        Zaznamená výsledky nahrání souborů jednoho vlastníka do reportu, historie a průběhu.

                        Volá se pro každý výsledek z ``run_parallel`` a po předčasném ukončení fáze i přes
                        ``on_abandoned`` pro vlastníky, jejichž soubory ještě doběhly a zapsaly data.

                        :param _owner_index: Pořadí vlastníka v ``owner_groups``.
                        :param owner_group: Slovník vlastníka s ``ident_cely`` a ``files``.
                        :param outcome: Výsledek ``upload_owner_files`` pro vlastníka.
                        """
                        nonlocal stop_when_error, fedora_transaction, record_id, filename, files_done
                        if outcome.status is OutcomeStatus.UNATTEMPTED:
                            return
                        if outcome.status is OutcomeStatus.FAILED:
                            # An error outside a single file always stops the import.
                            stop_when_error = True
                            fedora_transaction = record_id = filename = None
                            report_file_phase_error(outcome.error, outcome.traceback)
                            return
                        ident_cely = owner_group["ident_cely"]
                        # A failed report write must not drop the owner's remaining results, which are already
                        # committed and nobody else would record (the owner's future is no longer in the
                        # ``running`` set of ``run_parallel``, so ``on_abandoned`` cannot recover them). The
                        # first error is raised after all of them are processed.
                        report_write_error = None
                        try:
                            for result in outcome.value:
                                record_id = result["record_id"]
                                filename = result["filename"]
                                if result.get("stops_import"):
                                    # An error outside a single file always stops the import.
                                    stop_when_error = True
                                else:
                                    files_done += 1
                                if result["status"] == "skipped":
                                    try:
                                        skip_file(ident_cely, filename, result["reason_tr"])
                                    except Exception as err:
                                        report_write_error = report_write_error or err
                                    if record_id is not None:
                                        record_reasons = skipped_file_reasons.setdefault(record_id, [])
                                        if result["reason_tr"] not in record_reasons:
                                            record_reasons.append(result["reason_tr"])
                                elif result["status"] == "failed":
                                    # The worker has already rolled back the file's Fedora transaction.
                                    fedora_transaction = None
                                    report_file_phase_error(result["error"], result["traceback"])
                                else:
                                    if record_id is not None:
                                        import_history_record_result[record_id] = translation_value(
                                            "cron.tasks.run_data_import.history_record_created", pk=result["history_pk"]
                                        )
                                    for related_class, related_pk, related_ident_cely in result["related_metadata"]:
                                        related_entry = pending_related_metadata.setdefault(
                                            (related_class, related_pk),
                                            {"ident_cely": related_ident_cely, "record_ids": set()},
                                        )
                                        if record_id is not None:
                                            related_entry["record_ids"].add(record_id)
                                    try:
                                        redis_connector.rpush(
                                            job_key("import_data_files"),
                                            json.dumps(
                                                {
                                                    "ident_cely": ident_cely,
                                                    "file_name": filename,
                                                    "size_mb": round(result["size_mb"], 3),
                                                    "additional_info_tr": translation_value(
                                                        "cron.tasks.run_data_import.file_mime_type",
                                                        message=result["mimetype"],
                                                    ),
                                                }
                                            ),
                                        )
                                    except Exception as err:
                                        report_write_error = report_write_error or err
                        finally:
                            # A later error outside a single file must not be written to this file's row.
                            record_id = filename = None
                        if report_write_error is not None:
                            raise report_write_error
                        last_filename = outcome.value[-1]["filename"] if outcome.value else None
                        # A failed stop check has no file name; a stopping import (error with "stop after error",
                        # lost lock, user stop) keeps its status message instead of a progress message over it.
                        if (
                            last_filename is not None
                            and lock_lost_error is None
                            and not stop_after_error()
                            and not stopped
                        ):
                            redis_connector.set(
                                job_key("import_data_status_message_tr"),
                                translation_value(
                                    "cron.tasks.run_data_import.importing_file",
                                    n=files_done,
                                    total=len(import_files_list),
                                    filename=last_filename,
                                    ident_cely=ident_cely,
                                ),
                            )
                        redis_connector.set(
                            job_key("import_data_files_progress"), files_done, ex=IMPORT_DATA_RUNNING_TTL_SECONDS
                        )
                        # Both result maps are rewritten whole, so only on a timer; the final state is written
                        # after the file phase.
                        if file_results_flush.should_flush():
                            save_distribution_results()

                    # closing(): uploads still running after an abort are recorded before the phase's finally
                    # writes the results.
                    with closing(
                        run_parallel(
                            list(owner_groups.values()),
                            upload_owner_files,
                            workers=import_tuning.fedora_file_workers,
                            should_stop=should_stop_parallel_phase,
                            abort_event=files_abort,
                            on_abandoned=record_owner_outcome,
                        )
                    ) as owner_outcomes:
                        for owner_index, owner_group, outcome in owner_outcomes:
                            record_owner_outcome(owner_index, owner_group, outcome)
                    if lock_lost_error is not None:
                        raise lock_lost_error
                    if stopped:
                        logger.info("cron.tasks.run_data_import.files.insert.stopped", extra={"job_id": job_id})
                    if not stop_after_error() and not stopped:
                        record_id = None
                        filename = None
                        fedora_transaction = None

                        def refresh_related_metadata(related_item):
                            """
                            Obnoví metadata záznamu dotčeného nahranými soubory; běží ve vlákně ``run_parallel``.

                            Metadata zapíše přes ``save_record_metadata`` stejně jako Fedora fáze a do historie
                            záznamu přidá záznam o importu souborů. Selhaný zápis vrátí zpět a vyvolá původní chybu.

                            :param related_item: Dvojice ``((třída, pk), údaje záznamu)`` z
                                ``pending_related_metadata``.
                            :return: UID potvrzené Fedora transakce záznamu.
                            """
                            obj_class, obj_pk = related_item[0]
                            obj = obj_class.objects.get(pk=obj_pk)
                            try:
                                refresh_transaction = save_record_metadata(obj)
                            except FedoraTargetWriteError as write_error:
                                raise write_error.error from None
                            related_history_vazba = obj.history_vazba if isinstance(obj, User) else obj.historie
                            Historie(
                                typ_zmeny=IMPORT,
                                uzivatel=transaction_user,
                                vazba=related_history_vazba,
                                poznamka=SouborMapper.get_file_name_for_mapper(SouborMapper),
                            ).save()
                            return refresh_transaction.uid

                        def record_related_outcome(_related_index, related_item, outcome):
                            """
                            Zaznamená výsledek obnovy metadat jednoho záznamu k řádkům jeho souborů.

                            Volá se pro každý výsledek z ``run_parallel`` a po předčasném ukončení fáze i přes
                            ``on_abandoned`` pro záznamy, jejichž obnova ještě doběhla a zapsala data.

                            :param _related_index: Pořadí záznamu v ``pending_related_metadata``.
                            :param related_item: Dvojice ``((třída, pk), údaje záznamu)``.
                            :param outcome: Výsledek obnovy metadat záznamu.
                            """
                            nonlocal related_metadata_log_context
                            (obj_class, obj_pk), entry = related_item
                            if outcome.status is OutcomeStatus.UNATTEMPTED:
                                return
                            if outcome.status is OutcomeStatus.FAILED:
                                related_metadata_log_context = {
                                    "related_metadata_model": obj_class._meta.label,
                                    "related_metadata_pk": obj_pk,
                                    "related_metadata_ident_cely": entry["ident_cely"],
                                }
                                error_result = report_file_phase_error(outcome.error, outcome.traceback)
                                for rid in entry["record_ids"]:
                                    if import_fedora_result.get(rid) == [fedora_waiting_data_import_id]:
                                        import_fedora_result[rid] = [error_result]
                                return
                            for rid in entry["record_ids"]:
                                if import_fedora_result.get(rid) == [fedora_waiting_data_import_id]:
                                    import_fedora_result[rid] = []
                                import_fedora_result[rid].append(
                                    translation_value(
                                        "cron.tasks.run_data_import.fedora_record",
                                        raw=True,
                                        message="{} ({})".format(outcome.value, entry["ident_cely"]),
                                    )
                                )

                        # closing(): refreshes still running after an abort are recorded before the phase's
                        # finally writes the results. The code-table cache is shared as in the metadata phase:
                        # every refresh regenerates a record's metadata.
                        with (
                            sdilena_fk_cache(),
                            closing(
                                run_parallel(
                                    list(pending_related_metadata.items()),
                                    refresh_related_metadata,
                                    workers=import_tuning.fedora_file_workers,
                                    should_stop=should_stop_parallel_phase,
                                    on_abandoned=record_related_outcome,
                                )
                            ) as related_outcomes,
                        ):
                            for related_index, related_item, outcome in related_outcomes:
                                record_related_outcome(related_index, related_item, outcome)
                        related_metadata_log_context = {}
                        if lock_lost_error is not None:
                            raise lock_lost_error
                    if not stop_after_error() and not stopped and (import_distributions_list or import_paradata_list):
                        try:
                            # Each group regenerates its record's metadata; share the code-table cache.
                            with sdilena_fk_cache():
                                import_distributions_and_paradata()
                        finally:
                            # Throttled writes may lag; the last state must reach the report on every exit.
                            save_distribution_results()
                    if not stop_after_error() and not stopped:
                        # Every file, distribution and paradata step has run; a record still waiting had all
                        # its files skipped, so its processing status and Fedora result are the skip reasons,
                        # the same ones the file table shows. A stopped run keeps "waiting": true there.
                        for rid, fedora_result in import_fedora_result.items():
                            if fedora_result != [fedora_waiting_data_import_id]:
                                continue
                            reasons = skipped_file_reasons.get(rid)
                            if reasons is None:
                                import_fedora_result[rid] = [fedora_skipped_id]
                                continue
                            import_fedora_result[rid] = reasons
                            # The data phase marked the row as an imported file; a soubory.csv row is one file.
                            set_row_status(rid, reasons[0])
                except ImportLockLostError:
                    if fedora_transaction is not None:
                        fedora_transaction.rollback_transaction()
                    raise
                except Exception as err:
                    # An error outside a single file (e.g. a Redis write) always stops the import.
                    stop_when_error = True
                    report_file_phase_error(err)
                finally:
                    # The file phase writes its results only on the flush timer; the final
                    # state must reach the report on every exit.
                    save_distribution_results()

        if failed and (stop_when_error or stopped):
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FAILED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
        elif failed:
            # Import pokračoval po chybách až do konce: průběh je úplný, terminální fáze zůstane ``failed``
            # (stránka ji ukáže červeným ukazatelem) a jednotlivé chyby jsou u řádků v reportu.
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FINISHED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                translation_value("cron.tasks.run_data_import.finished_with_errors"),
            )
        elif not stopped:
            redis_connector.set(
                job_key("import_data_progress"),
                IMPORT_PROGRESS_PHASE_FINISHED,
                ex=IMPORT_DATA_RUNNING_TTL_SECONDS,
            )
            redis_connector.set(
                job_key("import_data_status_message_tr"),
                (
                    translation_value("cron.tasks.run_data_import.finished")
                    if not skipped_files
                    else translation_value(
                        "cron.tasks.run_data_import.finished_with_skipped_files", skipped=len(skipped_files)
                    )
                ),
            )
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)
    except Exception as err:
        # Escaped a phase-local handler (e.g. a bare refresh_import_lock() call) — record it as a
        # failure so finally below doesn't report the job as finished.
        failed = True
        # Tasks still running when the lock was lost may have written their own status message since.
        status_id = "failed_lock_lost" if isinstance(err, ImportLockLostError) else "failed_during_data_import"
        redis_connector.set(
            job_key("import_data_status_message_tr"),
            translation_value("cron.tasks.run_data_import.{}".format(status_id)),
        )
        redis_connector.set(job_key("import_data_stop"), 1)
        redis_connector.set(
            job_key("import_data_progress"), IMPORT_PROGRESS_PHASE_FAILED, ex=IMPORT_DATA_RUNNING_TTL_SECONDS
        )
        logger.error(
            "cron.tasks.run_data_import.unhandled_error",
            extra={"job_id": job_id, "error": err, "traceback": traceback.format_exc()},
        )
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)
    finally:
        if organization_payloads is not None:
            organization_payloads.clear()
        if has_organization_records:
            try:
                cycles = Organizace.get_hierarchy_cycles()
                if cycles:
                    logger.error(
                        "cron.tasks.run_data_import.organization_hierarchy_cycles",
                        extra={"job_id": job_id, "cycles": cycles},
                    )
            except Exception:
                logger.exception(
                    "cron.tasks.run_data_import.organization_hierarchy_check_failed", extra={"job_id": job_id}
                )
        LookupImportField.clear_cache()
        LookupImportField.clear_records()
        for suffix in IMPORT_DATA_JOB_KEY_SUFFIXES:
            redis_connector.expire(job_key(suffix), IMPORT_DATA_EXPIRATION_SECONDS)
        for record_id in range(record_count):
            redis_connector.expire(record_key(record_id), IMPORT_DATA_EXPIRATION_SECONDS)
        # Set the terminal phase matching the outcome, clear the per-user in-flight pointer, and
        # defensively delete any staged ZIP chunk keys the validation task should already have
        # removed.
        if failed:
            redis_connector.set(job_key("import_data_phase"), IMPORT_PHASE_FAILED, ex=IMPORT_DATA_EXPIRATION_SECONDS)
            redis_connector.set(
                job_key("import_data_failure_reason"),
                IMPORT_FAILURE_REASON_ERROR,
                ex=IMPORT_DATA_EXPIRATION_SECONDS,
            )
        elif stopped:
            redis_connector.set(job_key("import_data_phase"), IMPORT_PHASE_STOPPED, ex=IMPORT_DATA_EXPIRATION_SECONDS)
        else:
            redis_connector.set(job_key("import_data_phase"), IMPORT_PHASE_FINISHED, ex=IMPORT_DATA_EXPIRATION_SECONDS)
        # Terminal snapshot — phase is now failed/stopped/finished above, so this is the report an
        # operator sees if they never return to the polling page.
        if reports_directory_path:
            save_import_report_to_disk(job_id, redis_connector, reports_directory_path)
        job_user = redis_connector.get(job_key("import_data_user"))
        if job_user is not None:
            if isinstance(job_user, bytes):
                job_user = job_user.decode("utf-8")
            # Compare-then-delete: a replacement job may already own this pointer.
            RedisConnector.delete_if_value_matches(
                redis_connector, "import_data_current_job_{}".format(job_user), job_id
            )
        RedisConnector.delete_if_value_matches(redis_connector, RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, job_id)
        leftover_chunks_raw = redis_connector.get(job_key("import_data_file_chunks"))
        if leftover_chunks_raw:
            try:
                leftover_count = int(leftover_chunks_raw)
            except (TypeError, ValueError):
                leftover_count = 0
            stray_keys = ["import_data_file_{}_{}".format(job_id, i) for i in range(leftover_count)]
            stray_keys.append(job_key("import_data_file_chunks"))
            redis_connector.delete(*stray_keys)
        RedisConnector.release_import_lock(redis_connector, lock_token)

    logger.debug("cron.tasks.run_data_import.end", extra={"job_id": job_id, "failed": failed, "count": record_count})


#: Kolik dní zpět musí den být, aby se HTTP 404 na jeho změnovém VFR dal
#: interpretovat jako „v RÚIAN ten den opravdu nebyly žádné změny".
#:
#: ČÚZK publikuje změnový soubor pro den D až kolem 22:00 **téhož dne**, takže
#: pro dnešek (a krátce po půlnoci případně i pro včerejšek) 404 znamená jen
#: „ještě nevydáno". Kdyby se takové 404 zapsalo jako ``success``, kotva
#: ``data_valid_to`` by se posunula za daný den a jeho skutečné změny by se
#: už nikdy nestáhly.
#:
#: Skutečné mezery existují (za sledovaných 60 dnů 2 dny bez souboru), proto
#: se u starších dnů 404 stále bere jako „bez změn" – jinak by se pipeline
#: na takové mezeře zaseklo natrvalo.
RUIAN_NOT_PUBLISHED_GRACE_DAYS = 2

#: Kolik po sobě jdoucích 404 dnů se ještě bere jako pravděpodobná pauza ve
#: vydávání změnových souborů. Při dosažení se **jen zaloguje ERROR** – běh
#: pokračuje dál. Zastavit se u prahu nesmí: kotva stojí před sérií a smyčka
#: by se nikdy nedostala k prvnímu dni s daty, takže by delší legitimní pauza
#: ve vydávání sync zablokovala natrvalo.
RUIAN_VAROVANI_404_DNU = 5

#: Strop počtu 404 dnů, které jedno spuštění cronu proskenuje, než to vzdá.
#: Chrání jen objem HTTP requestů při dlouhodobě nedostupném zdroji; kotva se
#: přes nepotvrzené dny neposouvá tak jako tak. Delší souvislý výpadek než
#: tento strop znamená, že je stejně potřeba zásah člověka (a dávno předtím
#: zahlásil chybu i :func:`_zkontroluj_stari_poslednich_dat`).
#:
#: .. warning::
#:    ČÚZK drží denní změnové soubory jen **3 měsíce zpět** (změřeno 8. 9. 2026:
#:    ``-92 dní`` ještě HTTP 200, ``-93 dní`` už 404). Zotavení popsané výše
#:    tedy funguje jen uvnitř tohoto okna – zameškané dny starší než 3 měsíce
#:    na serveru neexistují a nedají se dohnat ani po opravě URL. Jediná cesta
#:    zpět je pak plný sync přes ``manage.py aktualizuj_ruian_shp``. Na tenhle
#:    stav upozorní ERROR ``mimo_retenci_zdroje`` z
#:    :func:`_zkontroluj_stari_poslednich_dat`; předchází mu o desítky dní
#:    mírnější ``dlouho_bez_dat``, který se proto nesmí přehlížet.
RUIAN_MAX_404_POKUSU_ZA_BEH = 60

#: Poznámka označující den, který skončil na 404 a čeká na potvrzení pozdějším
#: úspěšně staženým dnem. Slouží i k recyklaci takového běhu při dalším cronu,
#: aby se pro tentýž den nehromadily duplicitní řádky auditu.
NOTE_404_NEPOTVRZENO = "no_changes_nepotvrzeno (404)"

#: Poznámka u dne, který se opakuje po dřívějším selhání se staženými daty
#: (metadata se vynutí a přepočet navázaných záznamů proběhne znovu).
NOTE_OPAKOVANI_PO_SELHANI = "opakovani_po_selhani"

#: Text chyby, kterým se uzavírá běh přerušený zvenčí (SIGKILL, OOM, restart
#: kontejneru). Takový běh nestihl zapsat ani ``failed``, ani ``success``.
ERROR_PRERUSENY_BEH = "Běh byl přerušen zvenčí (zabití procesu nebo restart kontejneru) a nedokončil se."

#: Po kolika dnech bez jediného **skutečně staženého** souboru se zaloguje
#: ``ERROR``.
#:
#: HTTP 404 se u starších dnů interpretuje jako „ten den nebyly změny" (viz
#: :data:`RUIAN_NOT_PUBLISHED_GRACE_DAYS`), což je správně – ale zároveň to
#: znamená, že změna URL na straně ČÚZK by vypadala úplně stejně jako klidné
#: období: samá 404, samé ``success``, a nikdo by si toho nevšiml. Tahle
#: pojistka takový stav odliší podle toho, kdy naposledy nějaký běh opravdu
#: dostal soubor (neprázdný ``source_path``).
#:
#: Reálné mezery jsou krátké (za sledovaných 60 dnů 2 dny bez souboru), takže
#: 10 dnů je bezpečně nad běžným provozem včetně svátků.
RUIAN_NO_DOWNLOAD_ERROR_DAYS = 10


def _zkontroluj_stari_poslednich_dat(today: datetime.date) -> None:
    """
    Zaloguje ``ERROR``, pokud se déle než :data:`RUIAN_NO_DOWNLOAD_ERROR_DAYS`
    dnů nepodařilo stáhnout žádný změnový soubor.

    Hlásí se ve dvou úrovních podle toho, jestli se mezera dá ještě dohnat:

    * od :data:`RUIAN_NO_DOWNLOAD_ERROR_DAYS` dnů – ``dlouho_bez_dat``, tedy
      „něco je špatně, ověřte URL“; zameškané dny jsou pořád ke stažení,
    * jakmile první zameškaný den vypadne z retence zdroje
      (:func:`~heslar.ruian_sync.vfr_download.kotva_mimo_retenci`, stejné
      pravidlo jako u ``--valid-to`` plného synchu) – ``mimo_retenci_zdroje``:
      soubory už ze serveru zmizely, denní sync mezeru nedožene a operátor
      musí spustit plný sync ``manage.py aktualizuj_ruian_shp``.

    Hledá poslední :class:`~heslar.models.RuianSyncRun` s neprázdným
    ``source_path`` – tedy běh, který skutečně dostal data. Běhy uzavřené jako
    ``no_changes (404)`` ``source_path`` nemají, takže se do stáří nezapočítají
    a dlouhá série 404 (typicky změněná URL u poskytovatele) se projeví.

    Volá se **až po** stažení všech dostupných dnů, ne před ním. Delší pauza
    v publikování je normální stav; kdyby se kontrola pouštěla na začátku,
    hlásila by chybu i tehdy, když ji právě probíhající běh vzápětí dožene.

    Nic nevyhazuje ani neblokuje sync – jen upozorní do logu, aby si toho
    monitoring všiml.

    :param today: Dnešní datum (předává volající, ať se dá test ustálit).
    """
    from heslar.models import RuianSyncRun

    posledni_s_daty = RuianSyncRun.objects.exclude(source_path="").order_by("-data_valid_to", "-started_at").first()
    if posledni_s_daty is None:
        logger.error(
            "cron.tasks.sync_ruian_changes.zadna_stazena_data",
            extra={"info": "Neexistuje žádný běh s neprázdným source_path – zkontrolujte URL zdroje."},
        )
        return

    stari = (today - posledni_s_daty.data_valid_to).days
    if kotva_mimo_retenci(posledni_s_daty.data_valid_to, today):
        # Nejstarší zameškané dny už ČÚZK nenabízí – denní sync je nedožene
        # ani po opravě URL. Tady už nestačí hlásit „dlouho bez dat“, operátor
        # musí vědět, že se z toho dostane výhradně plným syncem.
        logger.error(
            "cron.tasks.sync_ruian_changes.mimo_retenci_zdroje",
            extra={
                "count": stari,
                "limit": RUIAN_RETENCE_ZDROJE_DNU,
                "posledni_data_valid_to": posledni_s_daty.data_valid_to.isoformat(),
                "run_id": posledni_s_daty.pk,
                "info": (
                    f"Denní sync stojí {stari} dnů, což je za hranicí retence zdroje "
                    f"({RUIAN_RETENCE_ZDROJE_DNU} dnů). Zameškané změnové soubory už na "
                    "serveru ČÚZK nejsou a denní sync je nedožene. Je nutné spustit plný "
                    "sync: manage.py aktualizuj_ruian_shp."
                ),
            },
        )
        return

    if stari > RUIAN_NO_DOWNLOAD_ERROR_DAYS:
        logger.error(
            "cron.tasks.sync_ruian_changes.dlouho_bez_dat",
            extra={
                "count": stari,
                "limit": RUIAN_NO_DOWNLOAD_ERROR_DAYS,
                "posledni_data_valid_to": posledni_s_daty.data_valid_to.isoformat(),
                "run_id": posledni_s_daty.pk,
                "info": (
                    "Déle než "
                    f"{RUIAN_NO_DOWNLOAD_ERROR_DAYS} dnů se nestáhl žádný změnový VFR. "
                    "Může jít o změnu URL na straně ČÚZK – ověřte base_url/atom_feed_url "
                    "v CustomAdminSettings (skupina ruian_sync, item vfr_download)."
                ),
            },
        )


# Zámek serializující běhy RÚIAN synchronizace žije v
# ``heslar.ruian_sync.zamek``: sdílí ho i ruční plný sync
# (``manage.py aktualizuj_ruian_shp``), takže nepatří do cronu.
# Reexport drží zpětnou kompatibilitu pro volající i testy.
_ruian_sync_lock = ruian_sync_lock


@shared_task
@skip_while_data_import_running
def sync_ruian_changes(reassign_records: bool = True):
    """
    Periodická aktualizace heslářů RÚIAN podle denních změnových VFR souborů.

    Naváže na poslední úspěšný :class:`heslar.models.RuianSyncRun` (kotva
    ``data_valid_to``) a postupně stáhne a aplikuje denní změnové VFR od
    následujícího dne až do dnešního data. Pro každý zpracovaný den vznikne
    jeden ``RuianSyncRun`` s vlastním auditem.

    Po úspěšné aplikaci se stažený VFR ZIP **smaže** – jinak by se
    v cílovém adresáři (``target_dir`` z ``CustomAdminSettings``,
    skupina ``ruian_sync``) akumuloval (cca 10–30 MB / den). Při selhání
    syncu soubor zůstane na disku pro post-mortem; další pokus stejného
    dne ho přepíše. Cesta zůstává v ``RuianSyncRun.source_path``.

    Bezpečnostní pojistka: pokud zatím neexistuje žádný úspěšný běh
    (typicky před prvotním plným syncem přes ``manage.py
    aktualizuj_ruian_shp``), task pouze zaloguje chybu a skončí – nestahuje
    ani nemodifikuje data.

    :param reassign_records: Pokud ``True`` (default pro produkční cron),
        po aplikaci denních změn proběhne **cílený** spatial reassign
        Projekt/AZ/SN dotčených změnou hranic katastrů – viz
        :func:`heslar.ruian_sync.syncer._reassign_records_in_changed_katastry`.
        Iteruje jen kandidáty (záznamy s vazbou na změněné katastry nebo
        s geometrií protínající jejich novou hranici), nikoli celou DB.

        Předání ``False`` (např. při ručním spuštění z shellu pro test
        pouhého přijetí dat) reassign přeskočí; navázané záznamy se pak
        nepřepočítají, ale upserty/delete katastrů proběhnou normálně.
        Lze pak dohnat samostatně přes ``reassign_all`` nebo
        ``/admin/update-katastry/``.
    """
    with _ruian_sync_lock() as ziskan_zamek:
        if not ziskan_zamek:
            # Vědomě ERROR, ne WARNING: běh se přeskakuje celý a v produkci
            # to znamená, že buď předchozí sync visí, nebo je cron nastavený
            # hustěji, než stíhá doběhnout – obojí je potřeba vidět.
            logger.error(
                "cron.tasks.sync_ruian_changes.lock_not_acquired",
                extra={
                    "info": "Zámek synchronizace RÚIAN drží jiný proces (sync RÚIAN nebo anonymizace_dat), přeskakuji."
                },
            )
            return
        _sync_ruian_changes_locked(reassign_records)


def _potvrd_prazdne_dny(runy: list) -> None:
    """
    Uzavře jako úspěšné dny, které skončily na 404 a čekaly na potvrzení.

    Volá se ve chvíli, kdy se nějaký pozdější den opravdu stáhl – tím je
    doloženo, že URL funguje, a předcházející 404 tedy znamenaly „ten den
    nebyly změny“, ne nedostupný zdroj.

    :param runy: Seznam :class:`heslar.models.RuianSyncRun` čekajících na
        potvrzení, v pořadí podle dne.
    """
    from heslar.models import RuianSyncRun

    if not runy:
        return
    for run in runy:
        run.status = RuianSyncRun.STATUS_SUCCESS
        run.note = "no_changes (404)"
        run.save(update_fields=["status", "note"])
    logger.info(
        "cron.tasks.sync_ruian_changes.prazdne_dny_potvrzeny",
        extra={
            "count": len(runy),
            "od": runy[0].data_valid_to.isoformat(),
            "do": runy[-1].data_valid_to.isoformat(),
        },
    )


def _uzavri_prerusene_behy() -> None:
    """
    Uzavře jako ``failed`` běhy, které zůstaly ve stavu ``running``.

    Do stavu ``running`` se běh dostane při založení a opustí ho až ve
    vlastním ``except`` nebo po úspěchu. Proces zabitý zvenčí (SIGKILL po
    vypršení ``stop_grace_period`` při restartu swarm stacku, OOM killer)
    nestihne ani jedno, takže řádek zůstane ``running`` navždy. Detekce
    opakování dne v :func:`_sync_ruian_changes_locked` ale hledá jen
    ``failed`` – přerušený den by se pak zopakoval jako první pokus, bez
    vynuceného zápisu metadat a bez opakovaného přepočtu navázaných záznamů.

    Volá se pod advisory lockem :func:`heslar.ruian_sync.zamek.ruian_sync_lock`,
    který drží každý tvůrce ``RuianSyncRun`` (denní cron i
    ``aktualizuj_ruian_shp``). Žádný jiný běh tedy právě neprobíhá a každý
    ``running`` řádek je bezpečně osiřelý.
    """
    from heslar.models import RuianSyncRun

    prerusene = list(
        RuianSyncRun.objects.filter(status=RuianSyncRun.STATUS_RUNNING).values_list("pk", "data_valid_to", "mode")
    )
    if not prerusene:
        return
    RuianSyncRun.objects.filter(pk__in=[pk for pk, _, _ in prerusene]).update(
        status=RuianSyncRun.STATUS_FAILED,
        finished_at=timezone.now(),
        error=ERROR_PRERUSENY_BEH,
    )
    logger.warning(
        "cron.tasks.sync_ruian_changes.prerusene_behy_uzavreny",
        extra={
            "run_id": [pk for pk, _, _ in prerusene],
            "list": [den.isoformat() for _, den, _ in prerusene],
            "mody": [mod for _, _, mod in prerusene],
            "info": "Běhy zůstaly ve stavu running po zabití procesu; den se zopakuje jako po selhání.",
        },
    )


def _sync_ruian_changes_locked(reassign_records: bool = True):
    """
    Vlastní tělo :func:`sync_ruian_changes` běžící pod advisory lockem.

    :param reassign_records: Viz :func:`sync_ruian_changes`.
    """
    try:
        logger.debug("cron.tasks.sync_ruian_changes.do.start")

        from heslar.models import RuianSyncRun
        from heslar.ruian_sync import FileVfrSource
        from heslar.ruian_sync import syncer as ruian_syncer
        from heslar.ruian_sync.souhrn_varovani import SberVarovani
        from heslar.ruian_sync.vfr_download import get_target_dir

        _uzavri_prerusene_behy()

        last_run = RuianSyncRun.last_successful()
        if last_run is None:
            logger.error(
                "cron.tasks.sync_ruian_changes.no_initial_state",
                extra={"info": "Před spuštěním cronu je nutné provést prvotní full sync."},
            )
            return

        # ``target_dir`` se čte z ``CustomAdminSettings(group='ruian_sync',
        # item_id='vfr_download', key='target_dir')`` – admin může bez
        # restartu changeenout cíl pro stahování.
        target_dir = get_target_dir()
        today = datetime.date.today()

        day = last_run.data_valid_to + datetime.timedelta(days=1)
        #: Dny, které skončily na 404 a čekají na potvrzení pozdějším dnem,
        #: který se opravdu stáhne. Viz :data:`RUIAN_MAX_CONSECUTIVE_404`.
        nepotvrzene_404: list = []

        try:
            while day < today:
                # Dny čekající na potvrzení (404) se při každém spuštění cronu
                # zkoušejí znovu. Aby se pro ně nezakládal pokaždé nový řádek
                # auditu, existující nepotvrzený běh se recykluje.
                run = RuianSyncRun.objects.filter(
                    mode=RuianSyncRun.MODE_DELTA,
                    data_valid_to=day,
                    status=RuianSyncRun.STATUS_FAILED,
                    note=NOTE_404_NEPOTVRZENO,
                ).first()
                if run is None:
                    run = RuianSyncRun.objects.create(
                        mode=RuianSyncRun.MODE_DELTA,
                        source="file_vfr",
                        triggered_by=RuianSyncRun.TRIGGER_CRON,
                        data_valid_to=day,
                        since=last_run.data_valid_to,
                        variant="ZKSH",
                    )
                # Varování z hlubších vrstev (parser, stahování, přepočet) se
                # logují bez vazby na běh; sběr je shrne do ``run.warnings``,
                # aby byla vidět v administraci – viz ``SberVarovani``.
                sber_varovani = SberVarovani(run).start()
                try:
                    source = FileVfrSource.download_for_day(day, target_dir=target_dir)
                    if source is None:
                        # HTTP 404 má dva různé významy podle stáří dne – viz
                        # RUIAN_NOT_PUBLISHED_GRACE_DAYS.
                        if (today - day).days < RUIAN_NOT_PUBLISHED_GRACE_DAYS:
                            # Čerstvý den: soubor ještě nemusí být vydaný. Běh
                            # označíme jako neúspěšný, aby se kotva ``data_valid_to``
                            # neposunula, a zkusíme to znovu při příštím cronu.
                            run.status = RuianSyncRun.STATUS_FAILED
                            run.finished_at = timezone.now()
                            run.note = "not_published_yet (404)"
                            run.save(update_fields=["status", "finished_at", "note"])
                            logger.info(
                                "cron.tasks.sync_ruian_changes.not_published_yet",
                                extra={"day": day.isoformat(), "run_id": run.pk},
                            )
                            return
                        # Starší den: 404 *nejspíš* znamená „ten den nebyly
                        # změny“, ale úplně stejně vypadá i změněná URL na
                        # straně poskytovatele. Proto se takový den neuzavře
                        # jako úspěch hned – zůstane FAILED v bufferu a kotva
                        # se přes něj neposune. Potvrdí ho až pozdější den,
                        # který se opravdu stáhne (= URL funguje). Do té doby
                        # se dny při každém spuštění cronu zkusí znovu, takže
                        # se po opravě URL nic nepřeskočí.
                        run.status = RuianSyncRun.STATUS_FAILED
                        run.finished_at = timezone.now()
                        run.note = NOTE_404_NEPOTVRZENO
                        run.save(update_fields=["status", "finished_at", "note"])
                        nepotvrzene_404.append(run)
                        if len(nepotvrzene_404) == RUIAN_VAROVANI_404_DNU:
                            # Jen alarm, jednou za běh. Pokračujeme dál – další
                            # den může mít data a tím celou sérii potvrdit.
                            logger.error(
                                "cron.tasks.sync_ruian_changes.podezrela_serie_404",
                                extra={
                                    "count": len(nepotvrzene_404),
                                    "od": nepotvrzene_404[0].data_valid_to.isoformat(),
                                    "do": nepotvrzene_404[-1].data_valid_to.isoformat(),
                                    "info": (
                                        "Souvislá série 404 na změnových VFR. Kotva se neposouvá, "
                                        "dny se po opravě stáhnou znovu. Ověřte base_url/atom_feed_url "
                                        "v CustomAdminSettings (skupina ruian_sync, item vfr_download)."
                                    ),
                                },
                            )
                        if len(nepotvrzene_404) >= RUIAN_MAX_404_POKUSU_ZA_BEH:
                            logger.error(
                                "cron.tasks.sync_ruian_changes.strop_404_pokusu",
                                extra={
                                    "count": len(nepotvrzene_404),
                                    "od": nepotvrzene_404[0].data_valid_to.isoformat(),
                                    "do": nepotvrzene_404[-1].data_valid_to.isoformat(),
                                    "info": (
                                        "Dosažen strop 404 pokusů na jeden běh, končím. "
                                        "Zbytek se zkusí při dalším spuštění cronu."
                                    ),
                                },
                            )
                            return
                        day += datetime.timedelta(days=1)
                        continue

                    # Den se stáhl, takže URL prokazatelně funguje – tím se
                    # zpětně potvrdí, že předchozí 404 dny byly opravdu bez
                    # změn, a mohou se uzavřít jako úspěšné.
                    _potvrd_prazdne_dny(nepotvrzene_404)
                    nepotvrzene_404 = []

                    # U recyklovaného běhu (viz NOTE_404_NEPOTVRZENO výše) je
                    # potřeba starou poznámku smazat – den se tentokrát stáhl.
                    run.note = ""
                    run.source_path = str(getattr(source, "path", ""))
                    run.save(update_fields=["note", "source_path"])

                    # Opakuje se den, jehož dřívější pokus data stáhl a přesto
                    # selhal? Pak mohl PostgreSQL commitnout změnu, u které pak
                    # neprošel zápis metadat do Fedory (posílá ho až
                    # ``transaction.on_commit`` callback v ``heslar.signals``,
                    # tedy po commitu). Prvky by teď měly stejná data jako DB,
                    # upsert by je vyhodnotil jako nezměněné a metadata by se
                    # už nikdy nedopsala. Vynuceným zápisem se dohoní.
                    #
                    # Ze stejného důvodu se při opakování zopakuje i přepočet
                    # navázaných záznamů: hranice už v DB jsou, takže by je
                    # upsert nevyhodnotil jako změněné a nedokončený přepočet
                    # (typicky po zabití procesu) by se už nikdy nedoběhl.
                    #
                    # Filtr na neprázdný ``source_path`` je podstatný: běh, který
                    # skončil na 404, se k datům vůbec nedostal a nemá co dohánět.
                    opakovani_po_selhani = (
                        RuianSyncRun.objects.filter(
                            mode=RuianSyncRun.MODE_DELTA,
                            data_valid_to=day,
                            status=RuianSyncRun.STATUS_FAILED,
                        )
                        .exclude(pk=run.pk)
                        .exclude(source_path="")
                        .exists()
                    )
                    if opakovani_po_selhani:
                        # Informace, ne varování – do ``note``, aby nevyvolala ⚠.
                        run.note = NOTE_OPAKOVANI_PO_SELHANI
                        run.save(update_fields=["note"])
                        logger.warning(
                            "cron.tasks.sync_ruian_changes.opakovani_po_selhani",
                            extra={
                                "day": day.isoformat(),
                                "run_id": run.pk,
                                "info": (
                                    "Dřívější pokus o tento den selhal po stažení dat. "
                                    "Metadata se do Fedory zapíšou i u nezměněných prvků "
                                    "a přepočet navázaných záznamů proběhne znovu."
                                ),
                            },
                        )
                    ruian_syncer.sync_delta(
                        source=source,
                        run=run,
                        day=day,
                        reassign_records=reassign_records,
                        vynutit_metadata=opakovani_po_selhani,
                    )
                    run.refresh_from_db()
                    run.status = RuianSyncRun.STATUS_SUCCESS
                    run.finished_at = timezone.now()
                    run.save(update_fields=["status", "finished_at"])
                    last_run = run  # další den naváže od tohoto úspěšně dokončeného

                    # Po úspěšné aplikaci změn smažeme stažený VFR ZIP – jinak by
                    # se v ``target_dir`` akumuloval každý den jeden soubor
                    # (cca 10–30 MB). Cesta zůstává v ``run.source_path`` pro audit.
                    # Chyba mazání nesmí přerušit běh – jen zalogujeme a pokračujeme.
                    source_path = getattr(source, "path", None)
                    if source_path is not None:
                        try:
                            source_path.unlink(missing_ok=True)
                            logger.debug(
                                "cron.tasks.sync_ruian_changes.source_removed",
                                extra={"day": day.isoformat(), "file": str(source_path)},
                            )
                        except OSError as cleanup_err:
                            logger.warning(
                                "cron.tasks.sync_ruian_changes.source_remove_failed",
                                extra={
                                    "day": day.isoformat(),
                                    "file": str(source_path),
                                    "error": str(cleanup_err),
                                },
                            )
                except Exception as err:
                    run.error = traceback.format_exc()
                    run.status = RuianSyncRun.STATUS_FAILED
                    run.finished_at = timezone.now()
                    run.save(update_fields=["error", "status", "finished_at"])
                    logger.error(
                        "cron.tasks.sync_ruian_changes.day_failed",
                        extra={"day": day.isoformat(), "run_id": run.pk, "error": str(err)},
                    )
                    # Neúspěšný den přerušuje běh – další pokus proběhne v dalším spuštění
                    # cronu, který naváže od stejného `day` (last_successful nezměněno).
                    return
                finally:
                    sber_varovani.zapis()

                day += datetime.timedelta(days=1)

            if nepotvrzene_404:
                # Konec záběru (dnešek) a poslední dny skončily na 404. Kotva
                # se přes ně vědomě neposouvá – potvrdí je až první den, který
                # se opravdu stáhne, při některém z dalších spuštění cronu.
                logger.info(
                    "cron.tasks.sync_ruian_changes.prazdne_dny_cekaji",
                    extra={
                        "count": len(nepotvrzene_404),
                        "od": nepotvrzene_404[0].data_valid_to.isoformat(),
                        "do": nepotvrzene_404[-1].data_valid_to.isoformat(),
                    },
                )
        finally:
            _zkontroluj_stari_poslednich_dat(today)

        logger.debug("cron.tasks.sync_ruian_changes.do.end")
    except Exception as err:
        logger.error(
            "cron.tasks.sync_ruian_changes.do.error",
            extra={"error": str(err), "traceback": traceback.format_exc()},
        )


NEWS_FEED_MAX_RETRIES = 3
NEWS_FEED_RETRY_DELAY = 60
NEWS_FEED_LAST_GOOD_TTL = 30 * 24 * 60 * 60


@shared_task(bind=True, max_retries=NEWS_FEED_MAX_RETRIES, default_retry_delay=NEWS_FEED_RETRY_DELAY)
def load_news_feed(self, languages=None):
    """
    Načte a uloží novinkový kanál do cache.

    Úloha se spouští při startu aplikace, po změně konfigurace a podle plánu
    Celery Beat. Spravovaný interval vychází z cache_ttl - 60 sekund, vlastní
    plán může mít přednost. Před načítáním se pokusí sladit plán; chyba sladění
    nezabrání samotnému načítání.

    HTTP přesměrování se nenásledují a odpovědi 3xx jsou považovány za chybu.
    Při chybě se opakují pouze jazyky, které se nepodařilo načíst.

    :param languages: Seznam jazykových kódů ke zpracování; pokud není zadán,
        použije se seznam z nastavení aplikace.
    :return: ``True``, pokud zpracování skončilo bez vyžádání opakování úlohy;
        výsledek nepotvrzuje zveřejnění dat vyřazených kvůli změně konfigurace.
    """
    try:
        from core.news_feed_scheduler import reconcile_news_feed_schedule

        reconcile_news_feed_schedule()
    except Exception:
        logger.exception("Could not reconcile the news-feed schedule before refresh.")

    config = get_news_feed_config(force_refresh=True)
    cache_ttl = config.cache_ttl
    base_url = config.base_url
    languages = (
        config.languages if languages is None else [language for language in languages if language in config.languages]
    )
    failed_languages = []

    for language in languages:
        feed_url = f"{base_url}/{language}.json"
        try:
            response = requests.get(feed_url, timeout=config.timeout, allow_redirects=False)
            if 300 <= response.status_code < 400:
                raise requests.exceptions.HTTPError("News-feed redirects are not permitted.", response=response)
            response.raise_for_status()
            with override(language):
                feed = _parse_feed(response.json())
            current_config = get_news_feed_config(force_refresh=True)
            if fetch_configuration_fingerprint(current_config) != fetch_configuration_fingerprint(config):
                logger.info(
                    "Discarding news feed result for %s because its configuration changed during fetch.", language
                )
                continue
            cache_key, last_good_key = get_news_feed_cache_keys(language, config)
            cache.set(cache_key, feed, cache_ttl)

            if feed:
                cache.set(last_good_key, feed, NEWS_FEED_LAST_GOOD_TTL)
            else:
                logger.info("News feed for %s is valid but empty; preserving last-good copy.", language)

            logger.info("Successfully loaded news feed for %s", language)
        except Exception:
            logger.exception("Failed to load news feed for %s", language)
            failed_languages.append(language)

    if failed_languages:
        logger.warning("News feed loading failed for %s; retrying failed languages.", ", ".join(failed_languages))
        raise self.retry(
            exc=RuntimeError(f"Failed to load news feed for: {', '.join(failed_languages)}"),
            kwargs={"languages": failed_languages},
        )

    logger.info("News feed loading completed successfully")
    return True


def run_news_feed_warmup():
    """
    Spustí úlohu load_news_feed v pozadí jako nezávislý proces.

    Slouží jako alternativa k synchronnímu volání při startu kontejneru.
    Úloha běží v pozadí (nohup ... &), takže neblokují spuštění uwsgi/runserver.
    Pokud úloha selže, je zachycena a zalogována, nikdy se nešíří výjimka
    do entrypointu (safety_guard).

    Tato funkce je volána z entrypoint.sh a entrypoint.dev.sh.
    """
    logger.info("Starting background news feed warm-up")

    # Repair a schedule left stale by a transient post-commit database failure.
    try:
        from core.news_feed_scheduler import reconcile_news_feed_schedule

        reconcile_news_feed_schedule()
    except Exception:
        logger.exception("Could not reconcile the news-feed schedule during startup.")

    # Spustit úlohu přímo v samostatném procesu.
    warmup_command = 'python manage.py shell -c "from cron.tasks import load_news_feed; load_news_feed()"'
    # nohup zajistí, že proces přežije i po ukončení entrypointu
    background_command = f"nohup {warmup_command} >/proc/1/fd/1 2>&1 </dev/null &"
    subprocess.run(background_command, shell=True)
    logger.info("Background news feed warm-up started")


def safety_guard(func):
    """
    Dekorátor, který zajistí, že volaná funkce nikdy nevrátí výjimku.

    Slouží jako safeguard pro background warm-up. Pokud by funkce selhala,
    je chyba zachycena a zalogována, ale nikdy se nešíří do entrypointu.
    :param func: Funkce, kterou je třeba chránit výjimkami.
    """

    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
            return result
        except Exception as e:
            logger.error(f"News feed warm-up failed: {e}")
            return None

    return wrapper

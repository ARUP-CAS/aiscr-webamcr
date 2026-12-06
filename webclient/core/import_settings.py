"""Nastavení hromadného importu uložené v ``CustomAdminSettings``."""

import json
import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)

IMPORT_SETTINGS_ITEM_ID = "import_directory_settings"
DEFAULT_REDIS_RESULT_FLUSH_SECONDS = 30

REDIS_RESULT_FLUSH_SECONDS_KEY = "REDIS_RESULT_FLUSH_SECONDS"
FEDORA_IMPORT_WORKERS_KEY = "FEDORA_IMPORT_WORKERS"
FEDORA_IMPORT_FILE_WORKERS_KEY = "FEDORA_IMPORT_FILE_WORKERS"

# Nepovinné číselné klíče nastavení importu; hodnota musí být kladné celé číslo.
_INTEGER_KEYS = (REDIS_RESULT_FLUSH_SECONDS_KEY, FEDORA_IMPORT_WORKERS_KEY, FEDORA_IMPORT_FILE_WORKERS_KEY)


@dataclass(frozen=True)
class ImportTuning:
    """Hodnoty ladění importu načtené jednou na začátku běhu.

    :param result_flush_seconds: Interval průběžného zápisu celých map výsledků do Redisu v sekundách.
    :param fedora_workers: Počet vláken fáze metadat ve Fedoře.
    :param fedora_file_workers: Počet vláken fáze souborů a obnovy metadat po souborech.
    """

    result_flush_seconds: int
    fedora_workers: int
    fedora_file_workers: int


def _is_positive_integer(value):
    """Ověří, že hodnota je kladné celé číslo.

    :param value: Kontrolovaná hodnota z JSON; ``true`` ani ``30.0`` se nepřijímají.
    :return: ``True`` pro platnou hodnotu, jinak ``False``.
    """
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def validate_import_setting(instance):
    """Ověří JSON hodnotu nastavení importu před uložením v administraci.

    Na ostatní záznamy ``CustomAdminSettings`` se validace nevztahuje. Hodnota musí být JSON objekt;
    nepovinné klíče ``REDIS_RESULT_FLUSH_SECONDS``, ``FEDORA_IMPORT_WORKERS`` a ``FEDORA_IMPORT_FILE_WORKERS``
    musí být kladná celá čísla. Horní mez počtu vláken neplatí; volí ji administrátor.

    :param instance: Ukládaný záznam ``CustomAdminSettings``.
    :raises ValidationError: Pokud hodnota není JSON objekt nebo obsahuje neplatnou hodnotu.
    """
    if instance.item_id != IMPORT_SETTINGS_ITEM_ID:
        return
    try:
        payload = json.loads(instance.value)
    except (json.JSONDecodeError, TypeError) as err:
        raise ValidationError({"value": _("core.import_settings.validate_import_setting.invalid_json")}) from err
    if not isinstance(payload, dict):
        raise ValidationError({"value": _("core.import_settings.validate_import_setting.invalid_json")})
    for key in _INTEGER_KEYS:
        if key in payload and not _is_positive_integer(payload[key]):
            raise ValidationError(
                {"value": _("core.import_settings.validate_import_setting.positive_integer_required").format(key=key)}
            )


def _load_import_settings():
    """Načte JSON objekt nastavení importu.

    :return: Slovník nastavení; prázdný, pokud nastavení chybí nebo není platný JSON objekt
        (neplatná hodnota se zaloguje).
    """
    from core.setting_models import CustomAdminSettings

    raw_value = (
        CustomAdminSettings.objects.filter(item_id=IMPORT_SETTINGS_ITEM_ID).values_list("value", flat=True).first()
    )
    if raw_value is None:
        return {}
    try:
        payload = json.loads(raw_value)
    except (json.JSONDecodeError, TypeError):
        payload = None
    if not isinstance(payload, dict):
        logger.warning("core.import_settings.load_import_settings.invalid_json")
        return {}
    return payload


def _integer_setting(payload, key, default):
    """Vrátí platnou hodnotu číselného klíče, jinak výchozí hodnotu.

    :param payload: Načtený JSON objekt nastavení importu.
    :param key: Klíč z ``_INTEGER_KEYS``.
    :param default: Hodnota použitá, pokud klíč chybí nebo je neplatný (neplatná hodnota se zaloguje).
    :return: Hodnota klíče nebo ``default``.
    """
    if key not in payload:
        return default
    value = payload[key]
    if not _is_positive_integer(value):
        logger.warning(
            "core.import_settings.integer_setting.invalid_value", extra={"key": key, "value": value, "default": default}
        )
        return default
    return value


def get_import_tuning():
    """Načte ladění běhu importu z nastavení importu jedním dotazem.

    Chybějící klíč nebo neplatná uložená hodnota import nezastaví: interval zápisu má výchozí hodnotu
    ``DEFAULT_REDIS_RESULT_FLUSH_SECONDS``, počty vláken přebírají hodnoty ``settings.FEDORA_IMPORT_WORKERS``
    a ``settings.FEDORA_IMPORT_FILE_WORKERS`` z konfigurace nasazení.

    :return: Hodnoty ladění pro jeden běh importu.
    """
    payload = _load_import_settings()
    return ImportTuning(
        result_flush_seconds=_integer_setting(
            payload, REDIS_RESULT_FLUSH_SECONDS_KEY, DEFAULT_REDIS_RESULT_FLUSH_SECONDS
        ),
        fedora_workers=_integer_setting(payload, FEDORA_IMPORT_WORKERS_KEY, settings.FEDORA_IMPORT_WORKERS),
        fedora_file_workers=_integer_setting(
            payload, FEDORA_IMPORT_FILE_WORKERS_KEY, settings.FEDORA_IMPORT_FILE_WORKERS
        ),
    )

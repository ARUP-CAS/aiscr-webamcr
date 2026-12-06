"""Nastavení hromadného importu uložené v ``CustomAdminSettings``."""

import json
import logging

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)

IMPORT_SETTINGS_ITEM_ID = "import_directory_settings"
DEFAULT_REDIS_RESULT_FLUSH_SECONDS = 30


def _validate_positive_integer(payload, key):
    """Odmítne nepovinnou hodnotu, která není kladné celé číslo.

    :param payload: Načtený JSON objekt nastavení importu.
    :param key: Klíč kontrolované hodnoty; chybějící klíč je platný.
    :raises ValidationError: Pokud hodnota není kladné celé číslo (``true`` ani ``30.0`` se nepřijímají).
    """
    if key not in payload:
        return
    value = payload[key]
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValidationError(
            {"value": _("core.import_settings.validate_import_setting.positive_integer_required").format(key=key)}
        )


def validate_import_setting(instance):
    """Ověří JSON hodnotu nastavení importu před uložením v administraci.

    Na ostatní záznamy ``CustomAdminSettings`` se validace nevztahuje. Hodnota musí být JSON objekt;
    nepovinný klíč ``REDIS_RESULT_FLUSH_SECONDS`` musí být kladné celé číslo.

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
    _validate_positive_integer(payload, "REDIS_RESULT_FLUSH_SECONDS")


def get_redis_result_flush_seconds():
    """Vrátí interval průběžného zápisu celých map výsledků importu do Redisu.

    Hodnota se čte z klíče ``REDIS_RESULT_FLUSH_SECONDS`` nastavení importu. Chybějící nastavení,
    neplatný JSON nebo hodnota, která není kladné celé číslo, import nezastaví: použije se
    ``DEFAULT_REDIS_RESULT_FLUSH_SECONDS`` a neplatná hodnota se zaloguje.

    :return: Interval v sekundách.
    """
    from core.setting_models import CustomAdminSettings

    raw_value = (
        CustomAdminSettings.objects.filter(item_id=IMPORT_SETTINGS_ITEM_ID).values_list("value", flat=True).first()
    )
    if raw_value is None:
        return DEFAULT_REDIS_RESULT_FLUSH_SECONDS
    try:
        payload = json.loads(raw_value)
    except (json.JSONDecodeError, TypeError):
        payload = None
    if not isinstance(payload, dict):
        logger.warning("core.import_settings.get_redis_result_flush_seconds.invalid_json")
        return DEFAULT_REDIS_RESULT_FLUSH_SECONDS
    value = payload.get("REDIS_RESULT_FLUSH_SECONDS", DEFAULT_REDIS_RESULT_FLUSH_SECONDS)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        logger.warning("core.import_settings.get_redis_result_flush_seconds.invalid_value", extra={"value": value})
        return DEFAULT_REDIS_RESULT_FLUSH_SECONDS
    return value

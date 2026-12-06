"""Testy nastavení hromadného importu v ``CustomAdminSettings``."""

import json

from core.import_settings import (
    DEFAULT_REDIS_RESULT_FLUSH_SECONDS,
    IMPORT_SETTINGS_ITEM_ID,
    get_redis_result_flush_seconds,
)
from core.setting_models import CustomAdminSettings
from django.core.exceptions import ValidationError
from django.test import TestCase


def _import_setting(value):
    """Vytvoří neuložený záznam nastavení importu s danou textovou hodnotou."""
    return CustomAdminSettings(item_group="import", item_id=IMPORT_SETTINGS_ITEM_ID, value=value)


class ImportSettingValidationTest(TestCase):
    """Validace nastavení importu při uložení v administraci."""

    def test_accepts_settings_without_flush_interval(self):
        """Interval zápisu je nepovinný; stávající nastavení s adresářem projde."""
        _import_setting(json.dumps({"DIRECTORY_PATH": "/data/import"})).clean()

    def test_accepts_positive_integer_flush_interval(self):
        """Kladné celé číslo je platný interval zápisu."""
        _import_setting(json.dumps({"REDIS_RESULT_FLUSH_SECONDS": 5})).clean()

    def test_rejects_invalid_flush_interval(self):
        """Nula, záporné, desetinné, logické i textové hodnoty se odmítnou."""
        for value in (0, -5, 1.5, True, "30"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    _import_setting(json.dumps({"REDIS_RESULT_FLUSH_SECONDS": value})).clean()

    def test_rejects_value_that_is_not_json_object(self):
        """Hodnota musí být JSON objekt."""
        for value in ("not json", "[]"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    _import_setting(value).clean()


class RedisResultFlushSecondsTest(TestCase):
    """Načtení intervalu zápisu map výsledků importu."""

    def test_default_without_setting(self):
        """Bez nastavení importu se použije výchozí interval."""
        self.assertEqual(get_redis_result_flush_seconds(), DEFAULT_REDIS_RESULT_FLUSH_SECONDS)

    def test_reads_configured_value(self):
        """Nastavená hodnota se použije."""
        _import_setting(json.dumps({"REDIS_RESULT_FLUSH_SECONDS": 5})).save()
        self.assertEqual(get_redis_result_flush_seconds(), 5)

    def test_invalid_stored_value_falls_back_to_default(self):
        """Neplatná uložená hodnota (např. zapsaná mimo administraci) import nezastaví."""
        _import_setting(json.dumps({"REDIS_RESULT_FLUSH_SECONDS": 0})).save()
        self.assertEqual(get_redis_result_flush_seconds(), DEFAULT_REDIS_RESULT_FLUSH_SECONDS)

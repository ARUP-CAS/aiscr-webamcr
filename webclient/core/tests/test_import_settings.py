"""Testy nastavení hromadného importu v ``CustomAdminSettings``."""

import json

from core.import_settings import (
    DEFAULT_REDIS_RESULT_FLUSH_SECONDS,
    IMPORT_SETTINGS_ITEM_ID,
    ImportTuning,
    get_import_tuning,
)
from core.setting_models import CustomAdminSettings
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings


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

    def test_accepts_positive_worker_counts(self):
        """Počet vláken je kladné celé číslo bez horní meze."""
        for key in ("FEDORA_IMPORT_WORKERS", "FEDORA_IMPORT_FILE_WORKERS"):
            for value in (1, 200):
                with self.subTest(key=key, value=value):
                    _import_setting(json.dumps({key: value})).clean()

    def test_rejects_invalid_worker_counts(self):
        """Nula, záporné, desetinné, logické i textové počty vláken se odmítnou."""
        for key in ("FEDORA_IMPORT_WORKERS", "FEDORA_IMPORT_FILE_WORKERS"):
            for value in (0, -1, 2.5, True, "4"):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValidationError):
                        _import_setting(json.dumps({key: value})).clean()

    def test_rejects_value_that_is_not_json_object(self):
        """Hodnota musí být JSON objekt."""
        for value in ("not json", "[]"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    _import_setting(value).clean()


@override_settings(FEDORA_IMPORT_WORKERS=7, FEDORA_IMPORT_FILE_WORKERS=3)
class ImportTuningTest(TestCase):
    """Načtení ladění běhu importu z nastavení importu."""

    def _defaults(self):
        """Ladění bez nastavení v administraci podle ``override_settings`` třídy."""
        return ImportTuning(
            result_flush_seconds=DEFAULT_REDIS_RESULT_FLUSH_SECONDS, fedora_workers=7, fedora_file_workers=3
        )

    def test_defaults_without_setting(self):
        """Bez nastavení importu platí výchozí interval a počty vláken z konfigurace nasazení."""
        self.assertEqual(get_import_tuning(), self._defaults())

    def test_reads_configured_values(self):
        """Hodnoty nastavené v administraci mají přednost před výchozími."""
        payload = {"REDIS_RESULT_FLUSH_SECONDS": 5, "FEDORA_IMPORT_WORKERS": 12, "FEDORA_IMPORT_FILE_WORKERS": 2}
        _import_setting(json.dumps(payload)).save()
        expected = ImportTuning(result_flush_seconds=5, fedora_workers=12, fedora_file_workers=2)
        self.assertEqual(get_import_tuning(), expected)

    def test_invalid_stored_values_fall_back_to_defaults(self):
        """Neplatné uložené hodnoty (např. zapsané mimo administraci) import nezastaví."""
        payload = {
            "REDIS_RESULT_FLUSH_SECONDS": 0,
            "FEDORA_IMPORT_WORKERS": 0,
            "FEDORA_IMPORT_FILE_WORKERS": "2",
        }
        _import_setting(json.dumps(payload)).save()
        self.assertEqual(get_import_tuning(), self._defaults())

    def test_non_object_setting_falls_back_to_defaults(self):
        """Uložená hodnota, která není JSON objekt, import nezastaví."""
        _import_setting("[]").save()
        self.assertEqual(get_import_tuning(), self._defaults())

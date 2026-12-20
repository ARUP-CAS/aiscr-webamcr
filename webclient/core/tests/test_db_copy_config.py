"""Testy nastavení kopie DB (``core.db_copy.config``): validace položky, heslo ze secretu a parametry spojení."""

import json
from unittest import mock

from core.db_copy import config
from core.setting_models import CustomAdminSettings
from django.core.exceptions import ValidationError
from django.db import connections
from django.test import SimpleTestCase, TestCase, override_settings

VALID = {
    "HOST": "copy.internal.example",
    "PORT": 5433,
    "NAME": "amcr_kopie",
    "USER": "amcr_kopie_writer",
    "READER_ROLE": "amcr_kopie_read",
    "READER_ACCOUNTS": ["ctenar_a", "ctenar_b", "ctenar_a"],
    "REFRESH_TIME": "02:30",
    "PARALLEL_CONNECTIONS": 4,
}


class ParseSettingsValueTest(SimpleTestCase):
    """Převod a validace hodnoty ``db_copy_settings``."""

    def test_valid_value(self):
        """Platná hodnota se převede včetně času obnovy a bez duplicit v seznamu účtů."""
        parsed = config.parse_settings_value(json.dumps(VALID))
        self.assertEqual(parsed.host, "copy.internal.example")
        self.assertEqual(parsed.port, 5433)
        self.assertEqual(parsed.refresh_time, (2, 30))
        self.assertEqual(parsed.reader_accounts, ("ctenar_a", "ctenar_b"))
        self.assertEqual(
            parsed.public_summary(),
            {"host": "copy.internal.example", "port": 5433, "name": "amcr_kopie", "user": "amcr_kopie_writer"},
        )

    def test_defaults(self):
        """Bez volitelných klíčů platí výchozí port, 4 spojení a žádná plánovaná obnova."""
        minimal = {key: VALID[key] for key in ("HOST", "NAME", "USER", "READER_ROLE")}
        parsed = config.parse_settings_value(minimal)
        self.assertEqual((parsed.port, parsed.parallel_connections, parsed.refresh_time), (5432, 4, None))

    def test_unknown_key(self):
        """Neznámý klíč je odmítnut."""
        with self.assertRaisesMessage(ValueError, "Unknown keys: SCHEMA"):
            config.parse_settings_value({**VALID, "SCHEMA": "x"})

    def test_password_key_rejected(self):
        """Klíč s heslem je odmítnut s odkazem na serverový secret."""
        for key in ("PASSWORD", "DB_COPY_PASS", "writer_secret"):
            with self.subTest(key=key), self.assertRaisesMessage(ValueError, "DB_COPY_PASS"):
                config.parse_settings_value({**VALID, key: "x"})

    def test_malformed_time(self):
        """Čas obnovy musí mít tvar HH:MM."""
        for value in ("2:30", "24:00", "02:60", "dnes"):
            with self.subTest(value=value), self.assertRaisesMessage(ValueError, "HH:MM"):
                config.parse_settings_value({**VALID, "REFRESH_TIME": value})

    def test_missing_required_and_bad_types(self):
        """Chybějící povinný klíč, špatný typ a neplatné hodnoty jsou odmítnuty."""
        cases = [
            ({key: value for key, value in VALID.items() if key != "HOST"}, "Missing required keys: HOST"),
            ({**VALID, "PORT": "5432"}, "PORT must be of type int"),
            ({**VALID, "PARALLEL_CONNECTIONS": 0}, "PARALLEL_CONNECTIONS must be between 1"),
            ({**VALID, "READER_ACCOUNTS": ["ok", "bad name;"]}, "not a valid PostgreSQL role name"),
            ("[]", "must be a JSON object"),
        ]
        for value, message in cases:
            with self.subTest(message=message), self.assertRaisesMessage(ValueError, message):
                config.parse_settings_value(value)


class ConnectionKwargsTest(SimpleTestCase):
    """Heslo ze secretu a parametry spojení."""

    @override_settings(DB_COPY_PASS="")
    def test_missing_secret_names_key_only(self):
        """Chybějící secret vyvolá chybu s názvem klíče, bez hodnoty."""
        with self.assertRaisesMessage(config.CopyConfigurationError, "DB_COPY_PASS"):
            config.writer_password()

    @override_settings(DB_COPY_PASS="tajne-heslo")
    def test_target_connection_uses_secret(self):
        """Cílové spojení bere parametry z nastavení a heslo ze secretu."""
        kwargs = config.target_connection_kwargs(config.parse_settings_value(VALID))
        self.assertEqual(
            (kwargs["host"], kwargs["port"], kwargs["dbname"], kwargs["user"]),
            ("copy.internal.example", 5433, "amcr_kopie", "amcr_kopie_writer"),
        )
        self.assertEqual(kwargs["password"], "tajne-heslo")

    def test_production_connection_has_no_application_timeout(self):
        """Čtecí spojení do produkce nenese 90s ``statement_timeout`` aplikačních spojení."""
        kwargs = config.production_connection_kwargs()
        self.assertNotIn("90000", kwargs["options"])
        self.assertIn("statement_timeout=0", kwargs["options"])

    def test_production_connection_keeps_libpq_options(self):
        """Volby libpq z ``OPTIONS`` (např. ``sslmode``) zůstanou, Django volby se vynechají a ``options`` se nahradí."""
        extra = {"sslmode": "require", "options": "-c statement_timeout=90000", "isolation_level": 1}
        with mock.patch.dict(connections["default"].settings_dict["OPTIONS"], extra):
            kwargs = config.production_connection_kwargs()
        self.assertEqual(kwargs["sslmode"], "require")
        self.assertEqual(kwargs["options"], "-c statement_timeout=0")
        self.assertNotIn("isolation_level", kwargs)


class CustomAdminSettingsValidationTest(TestCase):
    """Validace položky ``db_copy_settings`` při ukládání ``CustomAdminSettings``."""

    def build(self, value, item_id=config.SETTINGS_ITEM):
        """
        Vytvoří neuloženou položku skupiny ``db_copy``.

        :param value: Slovník, který se uloží jako JSON hodnota položky.
        :param item_id: Identifikátor položky; výchozí je ``db_copy_settings``.
        :return: Neuložená instance ``CustomAdminSettings``.
        """
        return CustomAdminSettings(item_group=config.SETTINGS_GROUP, item_id=item_id, value=json.dumps(value))

    def test_valid_item_saves_and_loads(self):
        """Platná položka projde validací a ``load_settings`` ji načte."""
        item = self.build(VALID)
        item.full_clean()
        item.save()
        self.assertEqual(config.load_settings().name, "amcr_kopie")

    def test_password_rejected_on_save(self):
        """Položka s heslem neprojde validací."""
        with self.assertRaises(ValidationError) as context:
            self.build({**VALID, "PASSWORD": "x"}).full_clean()
        self.assertIn("DB_COPY_PASS", str(context.exception))

    def test_unsupported_item_and_duplicate(self):
        """Jiná položka skupiny ``db_copy`` a druhá položka ``db_copy_settings`` jsou odmítnuty."""
        with self.assertRaises(ValidationError):
            self.build(VALID, item_id="jine").full_clean()
        self.build(VALID).save()
        with self.assertRaises(ValidationError):
            self.build(VALID).full_clean()

    def test_missing_or_invalid_item_means_not_configured(self):
        """Bez položky nebo s neplatnou hodnotou ``load_settings`` vrátí ``None``."""
        self.assertIsNone(config.load_settings())
        CustomAdminSettings.objects.create(item_group=config.SETTINGS_GROUP, item_id=config.SETTINGS_ITEM, value="{}")
        self.assertIsNone(config.load_settings())

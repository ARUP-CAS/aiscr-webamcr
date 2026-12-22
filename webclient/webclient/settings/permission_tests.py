"""Nastavení pro izolované testy oprávnění s dočasnou PostGIS databází."""

import os

from .permissions_check import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "HOST": "127.0.0.1",
        "PORT": os.environ["PERMISSION_TEST_DB_PORT"],
        "NAME": "postgres",
        "USER": "postgres",
        "PASSWORD": os.environ["PERMISSION_TEST_DB_PASSWORD"],
    }
}
SILENCED_SYSTEM_CHECKS = ["django_recaptcha.recaptcha_test_key_error"]

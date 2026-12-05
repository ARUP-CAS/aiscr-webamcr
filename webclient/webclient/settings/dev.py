import socket

from .base import *

DEBUG = True
FEDORA_INTEGRATION_TESTS = True
USE_I18N = get_secret("USE_I18N", "true").lower() == "true"

ALLOWED_HOSTS = ["*"]

import sys

# Na vývojovém prostředí sdílí Fedora stroj s aplikací, proto méně vláken než výchozích 20.
FEDORA_IMPORT_WORKERS = int(get_secret("FEDORA_IMPORT_WORKERS", 10))
if "test" in sys.argv:
    FEDORA_IMPORT_WORKERS = 1

if "test" not in sys.argv:
    INSTALLED_APPS += [
        "debug_toolbar",
    ]

    MIDDLEWARE = [
        "debug_toolbar.middleware.DebugToolbarMiddleware",
    ] + MIDDLEWARE

    DEBUG_TOOLBAR_PANELS = [
        "debug_toolbar.panels.history.HistoryPanel",
        "debug_toolbar.panels.versions.VersionsPanel",
        "debug_toolbar.panels.timer.TimerPanel",
        "debug_toolbar.panels.settings.SettingsPanel",
        "debug_toolbar.panels.headers.HeadersPanel",
        "debug_toolbar.panels.request.RequestPanel",
        "debug_toolbar.panels.sql.SQLPanel",
        "debug_toolbar.panels.staticfiles.StaticFilesPanel",
        "debug_toolbar.panels.templates.TemplatesPanel",
        # CachePanel vypnut: django-debug-toolbar 8.0.0 porovnává výsledek cache.get přes ==, u pandas DataFrame padá (import PIANu)
        # "debug_toolbar.panels.cache.CachePanel",
        "debug_toolbar.panels.signals.SignalsPanel",
        "debug_toolbar.panels.logging.LoggingPanel",
        "debug_toolbar.panels.redirects.RedirectsPanel",
        "debug_toolbar.panels.profiling.ProfilingPanel",
    ]

# Pouze pro zobrazení debug toolbaru při vývoji v Dockeru.
hostname, _, ips = socket.gethostbyname_ex(socket.gethostname())
INTERNAL_IPS = [ip[:-1] + "1" for ip in ips] + ["127.0.0.1", "10.0.2.2"]

STORAGES = {
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    }
}

CRISPY_FAIL_SILENTLY = not DEBUG

SILENCED_SYSTEM_CHECKS = ["captcha.recaptcha_test_key_error"]

TEST_RUNNER = "core.tests.runner.AMCRSeleniumTestRunner"

INSTALLED_APPS.insert(0, "livereload")
MIDDLEWARE.append("livereload.middleware.LiveReloadScript")

SHELL_PLUS = "plain"
SHELL_PLUS_PRINT_SQL = True

# Development keys
# RECAPTCHA_PUBLIC_KEY =""
# RECAPTCHA_PRIVATE_KEY = ""

# Send emails to FTP
EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
EMAIL_FILE_PATH = "/vol/web/media/emails/"

# auto logout settings
AUTO_LOGOUT = {}
SITE_URL = "http://localhost:8000"

# Fake key
RECAPTCHA_PRIVATE_KEY = "OtKcTKoJwtIyCm0XFEf0EA5kVMV4hHaDaJfmyr"
RECAPTCHA_PUBLIC_KEY = ""
SKIP_RECAPTCHA = True

DEBUG_TOOLBAR_CONFIG = {
    "SHOW_TOOLBAR_CALLBACK": lambda _request: DEBUG,
    "IS_RUNNING_TESTS": False,
}

COMPRESS_REBUILD_TIMEOUT = 10
COMPRESS_DEBUG_TOGGLE = True

COMPRESS_ROOT = "code/static/"

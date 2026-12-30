"""
Překladová ID důvodů a zpráv kopie DB.

Úlohy ukládají důvody jako překladová ID (``{"id": ..., "params": ...}``) a přeloží je až stránka kopie
přes ``core.utils.translate_status_value``. Protože se ID předávají v proměnných, registruje je tento
modul přes ``gettext_noop``, aby je ``makemessages`` při startu kontejneru našel a nepřesunul do
zastaralých položek katalogu.
"""

from django.utils.translation import gettext_noop

#: Důvody, proč úloha nezačala nebo selhala, a upozornění úloh.
REASONS = (
    gettext_noop("core.db_copy.not_configured"),
    gettext_noop("core.db_copy.busy.import"),
    gettext_noop("core.db_copy.busy.copy"),
    gettext_noop("core.db_copy.failure.lock_lost"),
    gettext_noop("core.db_copy.failure.publish_busy"),
    gettext_noop("core.db_copy.failure.constraint"),
    gettext_noop("core.db_copy.failure.insufficient_resources"),
    gettext_noop("core.db_copy.failure.missing_reader_role"),
    gettext_noop("core.db_copy.failure.reader_access"),
    gettext_noop("core.db_copy.failure.reader_not_revoked"),
    gettext_noop("core.db_copy.failure.foreign_schema"),
    gettext_noop("core.db_copy.failure.configuration"),
    gettext_noop("core.db_copy.failure.connection"),
    gettext_noop("core.db_copy.failure.unexpected"),
    gettext_noop("core.db_copy.snapshot.invalid_name"),
    gettext_noop("core.db_copy.snapshot.reserved_name"),
    gettext_noop("core.db_copy.snapshot.name_taken"),
    gettext_noop("core.db_copy.snapshot.busy"),
    gettext_noop("core.db_copy.snapshot.not_found"),
    gettext_noop("core.db_copy.snapshot.not_owned"),
    gettext_noop("core.db_copy.warning.missing_account"),
    gettext_noop("core.db_copy.warning.retired_cleanup"),
    gettext_noop("core.db_copy.warning.schema_busy"),
)

#: Zprávy stránky kopie po provedené akci.
NOTICES = (
    gettext_noop("core.templates.admin.db_copy.queued.refresh"),
    gettext_noop("core.templates.admin.db_copy.queued.snapshot"),
    gettext_noop("core.templates.admin.db_copy.deleted"),
    gettext_noop("core.templates.admin.db_copy.unknown_action"),
)

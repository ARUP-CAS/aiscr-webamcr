CORE db_copy.messages
=====================

Modul db_copy.messages.

.. py:currentmodule:: core.db_copy.messages

Přehled modulu
--------------

Překladová ID důvodů a zpráv kopie DB.

Úlohy ukládají důvody jako překladová ID (``{"id": ..., "params": ...}``) a přeloží je až stránka kopie
přes ``core.utils.translate_status_value``. Protože se ID předávají v proměnných, registruje je tento
modul přes ``gettext_noop``, aby je ``makemessages`` při startu kontejneru našel a nepřesunul do
zastaralých položek katalogu.

CORE import_settings
====================

Modul import_settings.

.. py:currentmodule:: core.import_settings

Přehled modulu
--------------

Nastavení hromadného importu uložené v ``CustomAdminSettings``.

Třídy
------

.. py:class:: ImportTuning

   Hodnoty ladění importu načtené jednou na začátku běhu.

   :param result_flush_seconds: Interval průběžného zápisu celých map výsledků do Redisu v sekundách.
   :param fedora_workers: Počet vláken fáze metadat ve Fedoře.
   :param fedora_file_workers: Počet vláken fáze souborů a obnovy metadat po souborech.


Funkce
------

.. py:function:: _is_positive_integer(value)

   Ověří, že hodnota je kladné celé číslo.

   :param value: Kontrolovaná hodnota z JSON; ``true`` ani ``30.0`` se nepřijímají.
   :return: ``True`` pro platnou hodnotu, jinak ``False``.

.. py:function:: validate_import_setting(instance)

   Ověří JSON hodnotu nastavení importu před uložením v administraci.

   Na ostatní záznamy ``CustomAdminSettings`` se validace nevztahuje. Hodnota musí být JSON objekt;
   nepovinné klíče ``REDIS_RESULT_FLUSH_SECONDS``, ``FEDORA_IMPORT_WORKERS`` a ``FEDORA_IMPORT_FILE_WORKERS``
   musí být kladná celá čísla. Horní mez počtu vláken neplatí; volí ji administrátor.

   :param instance: Ukládaný záznam ``CustomAdminSettings``.
   :raises ValidationError: Pokud hodnota není JSON objekt nebo obsahuje neplatnou hodnotu.

.. py:function:: _load_import_settings()

   Načte JSON objekt nastavení importu.

   :return: Slovník nastavení; prázdný, pokud nastavení chybí nebo není platný JSON objekt
       (neplatná hodnota se zaloguje).

.. py:function:: _integer_setting(payload, key, default)

   Vrátí platnou hodnotu číselného klíče, jinak výchozí hodnotu.

   :param payload: Načtený JSON objekt nastavení importu.
   :param key: Klíč z ``_INTEGER_KEYS``.
   :param default: Hodnota použitá, pokud klíč chybí nebo je neplatný (neplatná hodnota se zaloguje).
   :return: Hodnota klíče nebo ``default``.

.. py:function:: get_import_tuning()

   Načte ladění běhu importu z nastavení importu jedním dotazem.

   Chybějící klíč nebo neplatná uložená hodnota import nezastaví: interval zápisu má výchozí hodnotu
   ``DEFAULT_REDIS_RESULT_FLUSH_SECONDS``, počty vláken přebírají hodnoty ``settings.FEDORA_IMPORT_WORKERS``
   a ``settings.FEDORA_IMPORT_FILE_WORKERS`` z konfigurace nasazení.

   :return: Hodnoty ladění pro jeden běh importu.

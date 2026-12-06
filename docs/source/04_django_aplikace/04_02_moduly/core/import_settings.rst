CORE import_settings
====================

Modul import_settings.

.. py:currentmodule:: core.import_settings

Přehled modulu
--------------

Nastavení hromadného importu uložené v ``CustomAdminSettings``.

Funkce
------

.. py:function:: _validate_positive_integer(payload, key)

   Odmítne nepovinnou hodnotu, která není kladné celé číslo.

   :param payload: Načtený JSON objekt nastavení importu.
   :param key: Klíč kontrolované hodnoty; chybějící klíč je platný.
   :raises ValidationError: Pokud hodnota není kladné celé číslo (``true`` ani ``30.0`` se nepřijímají).

.. py:function:: validate_import_setting(instance)

   Ověří JSON hodnotu nastavení importu před uložením v administraci.

   Na ostatní záznamy ``CustomAdminSettings`` se validace nevztahuje. Hodnota musí být JSON objekt;
   nepovinný klíč ``REDIS_RESULT_FLUSH_SECONDS`` musí být kladné celé číslo.

   :param instance: Ukládaný záznam ``CustomAdminSettings``.
   :raises ValidationError: Pokud hodnota není JSON objekt nebo obsahuje neplatnou hodnotu.

.. py:function:: get_redis_result_flush_seconds()

   Vrátí interval průběžného zápisu celých map výsledků importu do Redisu.

   Hodnota se čte z klíče ``REDIS_RESULT_FLUSH_SECONDS`` nastavení importu. Chybějící nastavení,
   neplatný JSON nebo hodnota, která není kladné celé číslo, import nezastaví: použije se
   ``DEFAULT_REDIS_RESULT_FLUSH_SECONDS`` a neplatná hodnota se zaloguje.

   :return: Interval v sekundách.

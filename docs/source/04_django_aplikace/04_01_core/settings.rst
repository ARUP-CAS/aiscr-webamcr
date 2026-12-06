Django settings
===============

.. TODO: Přidat obsah o Django settings struktuře

Novinkový kanál (News Feed)
---------------------------

Novinkový kanál se nastavuje v databázové skupině ``news_feed`` v administraci
``CustomAdminSettings``. Hodnoty, jejich výchozí nastavení a chování cache popisuje
:doc:`../../02_instalace_nasazeni/news_feed_settings`.

Hromadný import
---------------

Hromadný import se nastavuje v administraci ``CustomAdminSettings`` v záznamu s
identifikátorem ``import_directory_settings`` (skupina ``import``). Hodnota je JSON
objekt; při uložení v administraci se ověří, že jde o JSON objekt a že nepovinné
číselné hodnoty jsou kladná celá čísla.

.. list-table:: Klíče nastavení ``import_directory_settings``
   :header-rows: 1

   * - Klíč
     - Výchozí hodnota
     - Formát a význam
   * - ``DIRECTORY_PATH``
     - (povinný)
     - Cesta k adresáři s importovanými binárními soubory; v jeho podadresáři
       ``reports`` se ukládají reporty importu.
   * - ``NULL_VALUES``
     - prázdný text
     - Výchozí hodnoty, které formulář importu nabídne jako prázdné.
   * - ``REDIS_RESULT_FLUSH_SECONDS``
     - ``30``
     - Kladné celé číslo v sekundách. Jak často import během fáze průběžně
       zapisuje do Redisu celé mapy výsledků, ze kterých čte podrobná tabulka
       živého přehledu. Počty zpracovaných položek se zapisují po každé položce;
       konečný stav každé fáze se zapíše vždy. Neplatná uložená hodnota se
       zaloguje a použije se výchozí.

Periodické úlohy (Celery Beat)
------------------------------

.. rubric:: ``CELERY_BEAT_SCHEDULE``

Výchozí konfigurace periodických úloh pro Celery:

.. autodata:: webclient.settings.base.CELERY_BEAT_SCHEDULE

Periodická obnova novinkového kanálu se spravuje v databázi a její interval se
odvozuje od nastavení ``news_feed_cache_ttl``.

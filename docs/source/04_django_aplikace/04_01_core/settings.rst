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
číselné hodnoty jsou kladná celá čísla. Hodnoty se načtou
jednou na začátku importu; změna se tedy projeví až v dalším importu.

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
     - ``nan, NaN, none, None, null, NULL``
     - Výchozí hodnoty, které formulář importu nabídne jako prázdné (text oddělený
       čárkou). Jen hodnoty zvolené ve formuláři určují, co je prázdná buňka; buňka bez
       textu nebo jen s mezerami je prázdná vždy. Prázdný text znamená, že jiné hodnoty
       se jako prázdné nenabídnou. Bez klíče formulář nabídne uvedenou výchozí hodnotu.
   * - ``REDIS_RESULT_FLUSH_SECONDS``
     - ``30``
     - Kladné celé číslo v sekundách. Jak často import během fáze průběžně
       zapisuje do Redisu celé mapy výsledků, ze kterých čte podrobná tabulka
       živého přehledu. Počty zpracovaných položek se zapisují po každé položce;
       konečný stav každé fáze se zapíše vždy. Neplatná uložená hodnota se
       zaloguje a použije se výchozí.
   * - ``FEDORA_IMPORT_WORKERS``
     - proměnná prostředí ``FEDORA_IMPORT_WORKERS`` (20)
     - Kladné celé číslo, doporučeno nejvýš ``50``. Počet vláken, která souběžně
       zapisují metadata do Fedory. Každé vlákno drží vlastní spojení do
       PostgreSQL; nad doporučenou hodnotou import obvykle nezrychlí, jen zatíží
       Fedoru a databázi.
       Neplatná uložená hodnota se zaloguje a použije se hodnota z prostředí.
   * - ``FEDORA_IMPORT_FILE_WORKERS``
     - proměnná prostředí ``FEDORA_IMPORT_FILE_WORKERS`` (4)
     - Kladné celé číslo, doporučeno nejvýš ``16``. Počet vláken, která souběžně
       nahrávají soubory do Fedory a obnovují metadata dotčených záznamů. Každé
       vlákno drží vlastní spojení do PostgreSQL a celý nahrávaný soubor v
       paměti, proto je doporučená mez nižší.
       Neplatná uložená hodnota se zaloguje a použije se hodnota z prostředí.

.. rubric:: Rozpočet spojení do PostgreSQL

Fáze metadat a fáze souborů neběží současně a v jednu chvíli běží nejvýš jeden
import, import tedy drží nejvýš ``max(FEDORA_IMPORT_WORKERS,
FEDORA_IMPORT_FILE_WORKERS) + 1`` spojení. Spolu s 15 procesy uwsgi
(``scripts/uwsgi_site.ini``), dalšími třemi procesy Celery a Celery beat to při
výchozích hodnotách dělá zhruba 40 spojení, při doporučeném maximu 50 vláken
zhruba 70. Horní mez aplikace nevynucuje; o vyšší hodnotě rozhoduje administrátor.
``max_connections`` databáze (výchozí 100 v PostgreSQL) musí mít rezervu i pro
další klienty (monitoring, správa).

Periodické úlohy (Celery Beat)
------------------------------

.. rubric:: ``CELERY_BEAT_SCHEDULE``

Výchozí konfigurace periodických úloh pro Celery:

.. autodata:: webclient.settings.base.CELERY_BEAT_SCHEDULE

Periodická obnova novinkového kanálu se spravuje v databázi a její interval se
odvozuje od nastavení ``news_feed_cache_ttl``.

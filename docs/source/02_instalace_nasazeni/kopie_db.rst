Čitelná kopie databáze (Kopie DB)
=================================

Kopie DB je samostatná databáze PostgreSQL na jiném serveru, do které aplikace kopíruje data AMČR
ve tvaru CSV hromadného importu. Slouží ke čtení přes PgAdmin nebo MS Access (ODBC) bez přístupu
k produkční databázi. Kopii obnovují úlohy Celery; spravuje se na stránce
**Správa databáze → Kopie DB** v administraci (``/admin/db-copy/``), kterou vidí jen superuživatelé.

Tato stránka popisuje přípravu cílového serveru, nastavení aplikace a provoz kopie.

Jak kopie vzniká
----------------

* Úloha čte produkci v jedné konzistentní transakci (``REPEATABLE READ READ ONLY`` se sdíleným
  snapshotem pro všechna paralelní spojení). Produkci jen čte a nic v ní nezakládá. Čtecí spojení
  mají ``application_name`` ``amcr-db-copy`` a nemají časový limit dotazů aplikace.
* Data se nahrají do pracovního schématu na cílovém serveru, doplní se klíče, indexy a pohledy
  a teprve potom se pracovní schéma v jedné transakci přejmenuje na zveřejněný název. Čtenáři tak
  vždy vidí jen celou verzi; při jakémkoli selhání zůstane předchozí verze beze změny.
* Úloha kopie drží po celou dobu zámek hromadného importu. Během ní nelze spustit hromadný import
  ani jinou úlohu kopie a naopak; stránka kopie i stránka hromadného importu to oznámí.

Obsah kopie
-----------

* Schéma ``aktualni`` je průběžná kopie, kterou nahrazuje každá obnova. Názvy tabulek a pohledů
  zůstávají napříč obnovami stejné, takže uložené dotazy a propojené tabulky v MS Access fungují dál.
* Pojmenované snapshoty jsou samostatná schémata se stejnou strukturou; aplikace je nemaže
  automaticky.
* Každé schéma obsahuje tabulku pro každý exportní dotaz (sloupce odpovídají CSV hromadného
  importu, geometrie jsou text WKT), pohledy ``<tabulka>_rozsireny`` s popisky odkazovaných hodnot
  ve sloupcích ``*_pom`` a metadata běhu:

  * ``_kopie_info`` – okamžik snapshotu produkce (``snapshot_at``), konec běhu (``finished_at``),
    délka běhu v sekundách a verze aplikace;
  * ``_kopie_tabulky`` – počet řádků a doba přenosu každé tabulky.

* Každé schéma, které založila úloha kopie, nese komentář ``amcr-db-copy``. Schémata bez tohoto
  komentáře aplikace nevypisuje, nepřejmenuje ani nesmaže.

Příprava cílového serveru
-------------------------

Server a místo na disku
~~~~~~~~~~~~~~~~~~~~~~~

Cílový server potřebuje PostgreSQL 16 nebo novější; rozšíření PostGIS není potřeba, protože
geometrie se ukládají jako text. Jedna verze kopie zabírá podle měření na datech TEST přibližně
2 GB včetně indexů. Během obnovy existuje na disku současně předchozí i nová verze, takže je třeba
počítat nejméně s dvojnásobkem a k tomu s místem pro každý snapshot. Na vnitřní síti trvá celá
obnova řádově minuty.

Účty a role
~~~~~~~~~~~

Účty a hesla zakládají IT admini; aplikace hesla čtecích účtů nespravuje. Příkazy spouští
superuživatel cílového serveru (názvy jsou jen ukázkové):

.. code-block:: sql

   -- čtecí role bez přihlášení; zakládá ji superuživatel, aplikace jí uděluje práva na schémata kopie
   CREATE ROLE amcr_kopie_read NOLOGIN;

   -- zapisující účet aplikace: vlastník databáze kopie a správce členství ve čtecí roli
   CREATE ROLE amcr_kopie_writer LOGIN PASSWORD '<heslo>';
   GRANT amcr_kopie_read TO amcr_kopie_writer WITH ADMIN OPTION;
   CREATE DATABASE amcr_kopie OWNER amcr_kopie_writer;

   -- čtecí účty uživatelů; čtecí roli jim NEUDĚLUJTE ručně
   CREATE ROLE uzivatel_kopie LOGIN PASSWORD '<heslo>';

Pravidla pro členství ve čtecí roli:

* Čtecí účty dostávají čtecí roli jen od úloh kopie podle seznamu ``READER_ACCOUNTS`` v nastavení.
  Na začátku každé obnovy a snapshotu, ještě před čtením produkce, úloha udělí roli uvedeným účtům
  a odebere ji všem neuvedeným členům (kromě zapisujícího účtu), kterým členství dovoluje práva role
  používat (``INHERIT`` nebo ``SET``), i když mají ``ADMIN OPTION``.
* PostgreSQL 16 dovolí zapisujícímu účtu odebrat jen členství, která sám udělil. Pokud čtecí roli
  udělil účtu někdo jiný a účet v seznamu není, úloha skončí dřív, než čte produkci, a stránka kopie
  uvede jeho název (viz `Členství, které aplikace nemůže odebrat`_).
* Čtecí roli zakládá superuživatel. Správce bez práv superuživatele, který by ji založil
  s ``CREATEROLE``, by od PostgreSQL 16 automaticky dostal členství s ``ADMIN OPTION``.
* ``ADMIN OPTION`` na čtecí roli má jen zapisující účet. Členství jen s ``ADMIN OPTION`` (bez
  ``INHERIT`` a ``SET``) úloha ponechá, protože kopii číst nedovolí. Jeho držitel ale může čtecí roli
  udělit jinému účtu i sám sobě. Takové členství zapisující účet neudělil a nemůže ho odebrat: není-li
  účet v seznamu ``READER_ACCOUNTS``, příští úloha skončí dřív, než čte produkci, a stránka kopie
  uvede jeho název.

Síťový přístup
~~~~~~~~~~~~~~

* Kontejnery Celery workerů musí dosáhnout na cílový server (hostitel a port z nastavení) a server
  musí přijmout přihlášení zapisujícího účtu z jejich adres (``pg_hba.conf``).
* Čtecí účty se připojují ze stanic uživatelů; jejich přístup povoluje ``pg_hba.conf`` cílového
  serveru.
* Cílový server je ve stejné důvěryhodné vnitřní síti jako workery, proto nastavení kopie nemá volby
  TLS a spojení do kopie používá výchozí hodnoty libpq. Spojení do produkce přebírá ``OPTIONS``
  databázového spojení aplikace (např. ``sslmode``).

Heslo zapisujícího účtu
-----------------------

Heslo zapisujícího účtu je jen v serverovém secretu ``db_conf`` pod klíčem ``DB_COPY_PASS``
(viz :doc:`secrets`); v nastavení v administraci být nesmí. Secret se načítá při startu kontejneru,
po jeho doplnění nebo změně je proto třeba znovu nasadit kontejnery web a Celery. Bez hesla úlohy
kopie selžou s chybou nastavení, která uvede název klíče, nikdy jeho hodnotu.

Nastavení kopie v administraci
------------------------------

Parametry kopie jsou v administraci v **Systémových nastaveních** (``CustomAdminSettings``) jako
jediná položka ve skupině ``db_copy`` s identifikátorem ``db_copy_settings``. Hodnota je objekt
JSON:

.. code-block:: json

   {
     "HOST": "kopie-db.internal.example",
     "PORT": 5432,
     "NAME": "amcr_kopie",
     "USER": "amcr_kopie_writer",
     "READER_ROLE": "amcr_kopie_read",
     "READER_ACCOUNTS": ["uzivatel_kopie"],
     "REFRESH_TIME": "02:30",
     "PARALLEL_CONNECTIONS": 4
   }

.. list-table:: Klíče položky ``db_copy_settings``
   :header-rows: 1
   :widths: 25 15 60

   * - Klíč
     - Povinný
     - Význam
   * - ``HOST``
     - ano
     - Hostitel cílového serveru.
   * - ``PORT``
     - ne
     - Port cílového serveru, celé číslo 1–65535; výchozí ``5432``.
   * - ``NAME``
     - ano
     - Název databáze kopie.
   * - ``USER``
     - ano
     - Zapisující účet (vlastník databáze kopie s ``ADMIN OPTION`` na čtecí roli).
   * - ``READER_ROLE``
     - ano
     - Čtecí role, které aplikace uděluje ``USAGE`` a ``SELECT`` na schémata kopie.
   * - ``READER_ACCOUNTS``
     - ne
     - Seznam účtů, které mají kopii číst; výchozí prázdný seznam.
   * - ``REFRESH_TIME``
     - ne
     - Denní čas plánované obnovy ``HH:MM`` v časové zóně aplikace (Europe/Prague). Bez něj se
       kopie automaticky neobnovuje.
   * - ``PARALLEL_CONNECTIONS``
     - ne
     - Počet paralelních čtecích spojení do produkce, 1–16; výchozí ``4``.

Uložení položky ověří, že hodnota je objekt JSON jen se známými klíči správných typů, že názvy účtů
a rolí jsou platné názvy rolí PostgreSQL a že žádný klíč nepojmenovává heslo ani jiné tajemství
(``PASS``, ``PWD``, ``SECRET``, ``TOKEN``). Druhou položku stejného identifikátoru uložit nelze.

Kdo nastavení vidí: položka se upravuje přes obecnou administraci Systémových nastavení, která se
řídí oprávněními modelu, ne kontrolou superuživatele. Členové skupiny Administrátor mají jen
oprávnění ke čtení, takže vidí hostitele, port, databázi, zapisující účet, čtecí roli a seznam
čtecích účtů, nikdy heslo, ale položku změnit nemohou. Měnit ji smí stejní uživatelé jako ostatní
systémová nastavení.

První obnova a kontrola
-----------------------

1. Připravte cílový server, účty a síťový přístup (viz výše).
2. Doplňte ``DB_COPY_PASS`` do secretu ``db_conf`` a nasaďte aplikaci.
3. Založte položku ``db_copy_settings``, zatím bez ``REFRESH_TIME``.
4. Na stránce Kopie DB spusťte **Obnovit nyní**. Úloha běží na pozadí; stránka se během ní každých
   15 sekund obnoví.
5. Zkontrolujte, že stránka uvádí poslední obnovu bez selhání a že upozornění neobsahují nic
   neočekávaného (např. neexistující čtecí účet).
6. Připojte se k databázi kopie jedním z čtecích účtů a ověřte čtení i to, že zápis je odmítnut:

   .. code-block:: sql

      SELECT snapshot_at, finished_at, duration_seconds, app_version FROM aktualni._kopie_info;
      SELECT tabulka, radku FROM aktualni._kopie_tabulky ORDER BY tabulka;

7. Doplňte ``REFRESH_TIME``.

Plánovaná obnova
----------------

* Úloha Celery Beat ``db_copy_schedule_tick`` (úloha ``cron.tasks.db_copy_schedule_tick``) běží
  každých 15 minut. Obnovu spustí první tik po čase ``REFRESH_TIME``, pokud poslední úspěšná obnova
  skončila před dnešním plánovaným časem; spuštění se tedy může o několik minut opozdit.
* Plánovaná obnova začne nejvýš jednou denně, i když selže; selhání zůstane zobrazené na stránce
  kopie. Ručně lze obnovu spustit kdykoli.
* Obnova, která nezačala (zámek drží hromadný import, nastavení je neúplné), se zkusí při dalším
  tiku téhož dne.
* Plánovaná obnova nehlídá nasazení. Zvolte čas mimo okna nasazení: migrace při nasazení během čtení
  produkce čekají, až čtení skončí.

Snapshoty
---------

* Snapshot vytvoříte na stránce Kopie DB zadáním názvu a tlačítkem **Vytvořit snapshot**. Název
  smí obsahovat malá písmena bez diakritiky, číslice a podtržítko, začíná písmenem a má nejvýše
  40 znaků. Vyhrazené názvy (``aktualni``, ``public``, ``information_schema``, ``pg_*``) ani
  názvy existujících schémat použít nelze.
* Snapshot vznikne stejně jako obnova, jen se zveřejní pod zadaným názvem; průběžnou kopii nemění.
* Snapshoty se nemažou automaticky. Smazat je lze tlačítkem **Smazat** v seznamu snapshotů; snapshot,
  který právě někdo čte, se nesmaže a stránka to oznámí.
* Čtecí role dostane práva na všechna schémata kopie při každé obnově a snapshotu, takže čtecí účty
  čtou i dříve vytvořené snapshoty.

Upozornění, selhání a jejich řešení
-----------------------------------

Výsledek poslední úlohy, její upozornění a poslední selhání ukazuje stránka Kopie DB. Úlohy logují
události s předponou ``core.db_copy``; selhání na úrovni error. Chyby PostgreSQL se logují jen typem
chyby, kódem SQLSTATE a názvy schématu, tabulky, sloupce a omezení, nikdy textem zprávy, protože ten
může obsahovat hodnoty z produkce.

Cílová databáze není dostupná
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Když stránka Kopie DB nemůže databázi kopie přečíst, uvede „Cílová databáze není dostupná“ a za ní
důvod:

* **Chyba nastavení** s názvem klíče ``DB_COPY_PASS``: v secretu ``db_conf`` chybí heslo
  zapisujícího účtu. Doplňte ho a nasaďte aplikaci.
* **Spojení selhalo** s prvním řádkem zprávy, kterou vrátil klient PostgreSQL. Zpráva jmenuje
  server, port, účet nebo databázi a rozliší neznámého hostitele (``could not translate host
  name``), nedostupný server nebo port (``Connection refused``, ``timeout expired``), odmítnutý
  přístup ze serveru aplikace (``no pg_hba.conf entry``), odmítnuté heslo (``password
  authentication failed``) a chybějící databázi (``database … does not exist``). Heslo zpráva
  nikdy neobsahuje.
* **Neočekávaná chyba** jen s typem chyby: spojení se podařilo, ale dotaz na stav kopie selhal. Typ
  chyby, kód SQLSTATE a názvy objektů jsou v logu pod událostí ``core.db_copy.jobs.overview_failed``
  na úrovni warning; text chyby stránka neukáže ani se nezaloguje.

Nedostatek místa
~~~~~~~~~~~~~~~~

Dojde-li na cílovém serveru místo, úloha selže, zaloguje to na úrovni error a smaže svoje pracovní
schéma, takže místo uvolní. Předchozí verze zůstane. Uvolněte místo (např. smazáním starých
snapshotů) a obnovu spusťte znovu.

Schéma, které drží čtenář
~~~~~~~~~~~~~~~~~~~~~~~~~

Nahrazenou verzi kopie (schéma ``_retired_…``) nebo pozůstatek přerušené úlohy (schéma
``_staging_…``) nelze smazat, dokud ho čte otevřená transakce nebo spojení. Úloha přesto skončí
úspěšně, přidá upozornění s názvem schématu a každá další úloha se ho pokusí smazat znovu a znovu
upozorní.

Dokud takové schéma existuje, stránka Kopie DB ho uvádí v tabulce **Schémata čekající na smazání**
s druhem (pracovní schéma úlohy nebo nahrazená verze průběžné kopie), velikostí v MB a stavem:

* *Patří běžící úloze* – pracovní schéma právě běžící úlohy kopie.
* *Drží ho jiné spojení* – jiné spojení drží zámek na schématu nebo na některé jeho tabulce,
  takže smazání by čekalo.
* *Smaže ho příští obnova nebo snapshot* – schéma žádné jiné spojení nedrží.

Stav i velikost se zjišťují při načtení stránky. Drží-li schéma výlučný zámek, např. běžící úloha
při doplňování klíčů nebo probíhající mazání, a neuvolní ho do jedné sekundy, zobrazí se místo
velikosti „–“; stránka tak na úlohu nečeká. Tabulka nenabízí smazání, schémata maže úloha kopie.

Dlouho držené schéma zabírá místo na disku; lze ho odstranit ručně:

1. Najděte spojení, která schéma drží (v databázi kopie, jako superuživatel):

   .. code-block:: sql

      SELECT a.pid, a.usename, a.application_name, a.client_addr, a.state, a.xact_start
      FROM pg_stat_activity a
      WHERE a.pid IN (
          SELECT l.pid FROM pg_locks l
          JOIN pg_class c ON c.oid = l.relation
          JOIN pg_namespace n ON n.oid = c.relnamespace
          WHERE n.nspname = '_retired_<přípona>'
      );

2. Domluvte se s uživatelem na ukončení práce, nebo spojení ukončete
   (``SELECT pg_terminate_backend(<pid>);``).
3. Ověřte, že schéma nese komentář kopie, a smažte ho jako zapisující účet:

   .. code-block:: sql

      SELECT obj_description(oid, 'pg_namespace') FROM pg_namespace WHERE nspname = '_retired_<přípona>';
      -- musí vrátit amcr-db-copy
      DROP SCHEMA "_retired_<přípona>" CASCADE;

Místo ručního smazání stačí počkat: první úloha po uvolnění schéma smaže sama.

Zveřejnění čeká na zámek
~~~~~~~~~~~~~~~~~~~~~~~~

Zveřejnění nové verze čeká na zámek schématu nejvýše minutu. Pokud schéma ``aktualni`` (nebo
snapshot stejného názvu) mění jiná nepotvrzená transakce, např. ručně otevřená transakce s ``GRANT``
nebo ``ALTER`` na tomto schématu, úloha selže s důvodem, že zveřejnění nedostalo včas zámek;
dosavadní verze zůstane beze změny. Najděte a ukončete tuto transakci a obnovu spusťte znovu.

Úloha, která během čekání ztratí zámek hromadného importu, nic nezveřejní a selže s důvodem ztráty
zámku.

Členství, které aplikace nemůže odebrat
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Uvede-li stránka, že účty mohou dál číst přes čtecí roli, protože jim členství udělil jiný účet než
zapisující, úloha skončila před čtením produkce. Členství najděte a odeberte jako superuživatel
nebo jako role, která ho udělila:

.. code-block:: sql

   SELECT r.rolname AS clen, u.rolname AS udelil, m.admin_option, m.inherit_option, m.set_option
   FROM pg_auth_members m
   JOIN pg_roles g ON g.oid = m.roleid
   JOIN pg_roles r ON r.oid = m.member
   JOIN pg_roles u ON u.oid = m.grantor
   WHERE g.rolname = 'amcr_kopie_read';

   -- uzivatel_kopie a spravce nahraďte hodnotami ze sloupců clen a udelil
   REVOKE amcr_kopie_read FROM uzivatel_kopie GRANTED BY spravce;

Má-li účet kopii číst, místo odebrání ho doplňte do ``READER_ACCOUNTS``. Má-li ``ADMIN OPTION``
na čtecí roli jiný účet než zapisující, odeberte jeho členství stejným příkazem, aby roli nemohl
udělit znovu. Potom obnovu spusťte znovu.

Další upozornění a důvody
~~~~~~~~~~~~~~~~~~~~~~~~~

* *Účet … na cílovém serveru neexistuje* – účet ze seznamu ``READER_ACCOUNTS`` chybí na cílovém
  serveru; ostatní účty čtou dál.
* *Na cílovém serveru chybí čtecí role* – role z ``READER_ROLE`` neexistuje.
* *Schéma … v databázi kopie nezaložila kopie DB* – v databázi kopie je schéma ``aktualni`` bez
  komentáře ``amcr-db-copy``; aplikace ho nepřejmenuje ani nesmaže. Schéma přejmenujte nebo smažte
  ručně.
* *Data porušují klíč … tabulky …* – data produkce porušují cizí klíč deklarovaný pro kopii; obnova
  selže pokaždé, dokud se data nebo definice kopie neopraví.

Změna čtecí role
----------------

1. Superuživatel cílového serveru založí novou roli bez přihlášení a udělí ji zapisujícímu účtu
   s ``ADMIN OPTION``:

   .. code-block:: sql

      CREATE ROLE amcr_kopie_read2 NOLOGIN;
      GRANT amcr_kopie_read2 TO amcr_kopie_writer WITH ADMIN OPTION;

2. Superuživatel změní ``READER_ROLE`` v nastavení kopie.
3. Příští obnova nebo snapshot udělí novou roli uvedeným účtům a práva na všechna schémata kopie,
   takže účty čtou i dříve vytvořené snapshoty.
4. Práva staré role aplikace neodebírá. Po dokončení té úlohy je IT admini odstraní v databázi kopie
   a starou roli smažou:

   .. code-block:: sql

      DROP OWNED BY amcr_kopie_read;
      DROP ROLE amcr_kopie_read;

Vypnutí kopie a návrat ke starší verzi aplikace
-----------------------------------------------

1. Odeberte ``REFRESH_TIME`` z nastavení kopie, aby nezačala žádná plánovaná obnova.
2. Počkejte, až stránka Kopie DB neukazuje žádnou běžící úlohu.
3. Smažte položku ``db_copy_settings``, aby nešlo spustit ani ruční úlohu; po jejím smazání stránka
   kopie jen oznámí, že kopie není nastavená. Databázi kopie můžete podle potřeby smazat; přerušená
   úloha v ní nechá nejvýš pracovní schéma.
4. Před návratem k verzi aplikace bez kopie DB smažte v administraci periodickou úlohu
   ``db_copy_schedule_tick`` (Celery Beat). Plánovač ji drží jako řádek v databázi a sám neodstraní
   úlohy, které v kódu chybí, takže by starším workerům každých 15 minut posílal neznámou úlohu.
   Nasazení verze s kopií DB úlohu znovu založí.

V produkční databázi kopie nic nezakládá, takže tam není co vracet.

Soulad exportních dotazů s hromadným importem
---------------------------------------------

Exportní dotazy kopie jsou v ``webclient/core/db_copy/sql/`` (jeden soubor na tabulku), pohledy
s popisky v ``webclient/core/db_copy/views/`` a seznam tabulek s primárními a cizími klíči
v ``webclient/core/db_copy/manifest.toml``. Pre-commit hook ``db-copy-drift``
(``scripts/check_db_copy_drift.py``) porovná výstupní sloupce exportních dotazů se sloupci, které
očekává hromadný import, bez Djanga a bez databáze. Spouští se při každé změně v
``webclient/core/db_copy/``, ``webclient/core/import_data_mappers.py`` nebo v samotném skriptu,
a tedy i v pre-commit workflow u pull requestů. Ručně:

.. code-block:: bash

   pre-commit run db-copy-drift --all-files

Test ``core.tests.test_db_copy_drift`` navíc ověřuje, že statické odvození sloupců v hooku odpovídá
tomu, co hromadný import skutečně vyžaduje. Při změně mapperu hromadného importu proto upravte
i odpovídající exportní dotaz a manifest. Rozpory referenčních tabulek, které import nemají, hook
nehlídá; projeví se selháním obnovy.

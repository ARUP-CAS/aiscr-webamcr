CORE db_copy.pipeline
=====================

Modul db_copy.pipeline.

.. py:currentmodule:: core.db_copy.pipeline

Přehled modulu
--------------

Sestavení schématu kopie DB z jednoho snapshotu produkce a jeho zveřejnění.

Postup:

1. Smažou se označená pracovní a vyřazená schémata, která zanechaly přerušené běhy; běh drží zámek
   importu, takže je žádný jiný běh nepoužívá. Schéma, které ještě drží čtenář, zůstane do příštího
   běhu a běh ho ohlásí upozorněním s jeho názvem.
2. Vedoucí spojení do produkce otevře transakci ``REPEATABLE READ READ ONLY`` a exportuje snapshot.
3. Pracovní spojení převezmou snapshot (``SET TRANSACTION SNAPSHOT``) a každou tabulku přenesou
   proudově z ``COPY (dotaz) TO STDOUT`` do ``COPY ... FROM STDIN`` v pracovním schématu cílové DB.
4. Do pracovního schématu se doplní primární a cizí klíče, indexy cizích klíčů, pohledy rozšířené
   varianty a metadata běhu.
5. Zveřejnění je jedna transakce přejmenování schémat s časovým limitem zámků; čtenáři do té doby
   vidí předchozí verzi. Těsně před potvrzením se znovu ověří zámek importu: běh, který ho ztratil,
   transakci odvolá a nic nezveřejní. Potvrzením této transakce je běh úspěšný; následné smazání
   vyřazeného schématu je jen úklid, jehož selhání se ohlásí jako upozornění.

Chyby PostgreSQL se logují jen souhrnem z :func:`error_summary`: text chyby může citovat hodnoty
řádků produkce.

Každé schéma, které běh založí, nese komentář :data:`OWNER_MARKER`. Úlohy kopie přejmenovávají,
mažou, vypisují a zpřístupňují jen schémata s touto značkou; schémata, která v databázi kopie založil
někdo jiný, nechávají beze změny.

Při jakékoli chybě před zveřejněním se pracovní schéma odstraní a zveřejněná schémata zůstanou beze
změny.

Třídy
------

.. py:class:: CopyJobError

   Selhání úlohy kopie DB s důvodem pro administraci.

   :ivar reason_id: Překladové ID důvodu (zobrazuje se v administraci).
   :ivar params: Parametry důvodu.

   **Metody:**

   .. py:method:: __init__()

      Vytvoří chybu s překladovým ID důvodu.

      :param reason_id: Překladové ID důvodu.
      :param params: Parametry důvodu pro formátování zprávy.


.. py:class:: CopyAbortedError

   Úloha byla přerušena, protože ztratila zámek importu.


.. py:class:: ForeignKey

   Cizí klíč tabulky kopie podle manifestu.


.. py:class:: ExportTable

   Jedna exportovaná tabulka kopie.

   :ivar key: Název tabulky v kopii (klíč importní třídy nebo referenční tabulky).
   :ivar query: Exportní dotaz bez koncového středníku.
   :ivar primary_key: Sloupce primárního klíče, nebo prázdná n-tice.
   :ivar foreign_keys: Cizí klíče podle manifestu.
   :ivar view_query: Dotaz pohledu rozšířené varianty, nebo ``None``.


.. py:class:: TableResult

   Výsledek přenosu jedné tabulky.


.. py:class:: BuildResult

   Výsledek sestavení a zveřejnění jednoho schématu.

   :ivar schema: Název zveřejněného schématu.
   :ivar snapshot_at: Okamžik snapshotu produkce.
   :ivar seconds: Celková doba běhu v sekundách.
   :ivar tables: Výsledky jednotlivých tabulek.


.. py:class:: SchemaBuilder

   Sestaví schéma kopie z jednoho snapshotu produkce a zveřejní ho.

   :param source_kwargs: Parametry ``psycopg2.connect`` čtecího spojení do produkce.
   :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení do databáze kopie.
   :param tables: Exportované tabulky.
   :param parallel: Počet paralelních pracovních spojení.
   :param should_abort: Volání vracející ``True``, pokud má běh skončit (ztráta zámku importu).
   :param hooks: Volitelná volání pro testy, klíče ``snapshot_exported``, ``tables_loaded``,
       ``before_publish``.
   :ivar warnings: Upozornění posledního běhu ``{"id": ..., "params": ...}`` (např. nesmazané vyřazené
       schéma po zveřejnění).

   **Metody:**

   .. py:method:: __init__()

      Uloží parametry běhu; spojení se otevírají až v :meth:`build`.

   .. py:method:: build()

      Sestaví pracovní schéma a zveřejní ho pod názvem ``final_schema``.

      Před čtením produkce smaže označená pracovní a vyřazená schémata přerušených běhů. Po potvrzeném
      zveřejnění už běh neselže: nesmazané vyřazené schéma jen přidá upozornění do :attr:`warnings`.

      :param final_schema: Název zveřejněného schématu (``aktualni`` nebo název snapshotu).
      :param replace_existing: ``True`` nahradí existující schéma (průběžná kopie); ``False`` selže,
          pokud schéma existuje (snapshot).
      :param reader_role: Čtecí role, které se udělí přístup ke zveřejněnému schématu.
      :return: Výsledek běhu.
      :raises CopyJobError: Při selhání; pracovní schéma je odstraněno a zveřejněná schémata nezměněna.

   .. py:method:: _connect()

   .. py:method:: _hook()

   .. py:method:: _create_staging()

      Založí pracovní schéma a v téže transakci ho označí značkou :data:`OWNER_MARKER`.

   .. py:method:: _check_abort()

   .. py:method:: _load_tables()

      Přenese všechny tabulky pracovními spojeními sdílejícími snapshot.

   .. py:method:: _load_table()

      Popíše výsledek dotazu, založí tabulku v pracovním schématu a proudově přenese data.

   .. py:method:: _stream()

      Proudově přenese výsledek dotazu do cílové tabulky přes omezenou rouru.

   .. py:method:: _add_constraints()

      Doplní primární klíče, cizí klíče a indexy cizích klíčů.

   .. py:method:: _execute_constraint()

   .. py:method:: _create_views()

      Založí pohledy rozšířené varianty nad tabulkami pracovního schématu.

   .. py:method:: _write_metadata()

      Zapíše do schématu okamžik snapshotu, dobu běhu, verzi aplikace a počty řádků.

   .. py:method:: _publish()

      Zveřejní pracovní schéma v jedné transakci přejmenováním a udělí čtecí roli přístup.

      Transakce běží s časovým limitem zámků :data:`PUBLISH_LOCK_TIMEOUT` a těsně před potvrzením znovu
      ověří zámek importu; běh, který ho ztratil, transakci odvolá a nic nezveřejní. Schéma
      ``final_schema`` bez značky :data:`OWNER_MARKER` nepřejmenuje: u snapshotu je název obsazený,
      u průběžné kopie běh selže s důvodem ``core.db_copy.failure.foreign_schema``.

      :raises CopyAbortedError: Pokud běh před potvrzením ztratil zámek importu.
      :raises CopyJobError: ``core.db_copy.failure.publish_busy``, pokud zámek potřebný ke zveřejnění
          nebylo možné získat do časového limitu.

   .. py:method:: _drop_leftovers()

      Smaže označená schémata s danými předponami.

      Schéma, které jiné spojení drží déle než :data:`DROP_LOCK_TIMEOUT`, nechá na příští běh a přidá
      upozornění ``core.db_copy.warning.schema_busy`` s jeho názvem.

      :param target: Spojení do databáze kopie v režimu autocommit.
      :param prefixes: Předpony názvů mazaných schémat.
      :param tolerate_errors: ``True`` selhání smazání jednoho schématu jen zaloguje souhrnem chyby
          a upozorněním ``core.db_copy.warning.retired_cleanup`` a pokračuje dalším schématem;
          ``False`` chybu předá dál.
      :raises psycopg2.Error: Při selhání smazání bez ``tolerate_errors`` nebo při selhání výpisu schémat.

   .. py:method:: _drop_retired_after_publish()

      Po zveřejnění smaže vyřazená schémata; selhání jen zapíše jako upozornění a běh zůstane úspěšný.

   .. py:method:: _warn_retired_cleanup_failed()

   .. py:method:: _warn()

   .. py:method:: _drop_schema_quietly()


Funkce
------

.. py:function:: load_export_tables(manifest_path, sql_dir, views_dir)

   Načte definice tabulek kopie z manifestu, exportních dotazů a pohledů.

   :param manifest_path: Cesta k ``manifest.toml``.
   :param sql_dir: Adresář exportních dotazů.
   :param views_dir: Adresář pohledů rozšířené varianty.
   :return: Tabulky v pořadí manifestu.

.. py:function:: validate_snapshot_name(name)

   Ověří název pojmenovaného snapshotu.

   :param name: Požadovaný název schématu.
   :raises CopyJobError: Pokud název není malými písmeny psaný identifikátor do 40 znaků začínající
       písmenem, nebo je vyhrazený (``aktualni``, ``public``, ``information_schema``, ``pg_*``).

.. py:function:: is_insufficient_resources(error)

   Zjistí, zda chyba (nebo některá z jejích příčin) je PostgreSQL chyba třídy 53 (nedostatek prostředků).

   :param error: Zachycená výjimka.
   :return: ``True`` pro SQLSTATE ``53xxx`` (např. ``53100 disk_full``).

.. py:function:: error_summary(error)

   Popíše chybu pro log tak, aby záznam nenesl hodnoty řádků produkce.

   U chyby PostgreSQL vrátí jen typ, SQLSTATE a názvy schématu, tabulky, sloupce a omezení, které
   PostgreSQL uvádí v diagnostických polích; text chyby vynechá, protože ho cituje nejen ``DETAIL``
   a ``CONTEXT``, ale u chyb převodu typu (``invalid input syntax for type integer: "…"``) i hlavní
   zpráva. U jiné chyby vrátí typ a první řádek jejího textu.

   :param error: Zachycená výjimka, nebo ``None``.
   :return: ``{"type": ..., "pgcode": ...}`` doplněný o přítomná diagnostická pole s názvy objektů,
       u chyby mimo databázi ``{"type": ..., "message": ...}``; ``None`` bez chyby.

.. py:function:: grant_reader_access(cursor, schema, reader_role)

   Udělí čtecí roli ``USAGE`` na schéma kopie a ``SELECT`` na všechny jeho tabulky a pohledy.

   :param cursor: Kurzor zapisujícího spojení do databáze kopie.
   :param schema: Název schématu kopie.
   :param reader_role: Název čtecí role.

.. py:function:: schema_state(cursor, name)

   Zjistí, zda schéma existuje a zda ho založily úlohy kopie.

   :param cursor: Kurzor spojení do databáze kopie.
   :param name: Název schématu.
   :return: :data:`SCHEMA_MISSING`, :data:`SCHEMA_OWNED` (schéma nese :data:`OWNER_MARKER`),
       nebo :data:`SCHEMA_FOREIGN`.

.. py:function:: owned_schemas(cursor)

   Vrátí názvy všech schémat, která nesou značku :data:`OWNER_MARKER`.

   :param cursor: Kurzor spojení do databáze kopie.
   :return: Seřazené názvy včetně pracovních a vyřazených schémat.

.. py:function:: published_schemas(cursor)

   Vrátí zveřejněná schémata kopie: průběžnou kopii a snapshoty se značkou :data:`OWNER_MARKER`.

   :param cursor: Kurzor spojení do databáze kopie.
   :return: Seřazené názvy bez pracovních a vyřazených schémat.

.. py:function:: leftover_schemas(cursor)

   Vrátí pracovní a vyřazená schémata se značkou :data:`OWNER_MARKER`, která čekají na smazání.

   Pracovní schéma patří běžící úloze, nebo zůstalo po přerušené úloze; vyřazené schéma je nahrazená
   verze průběžné kopie. Příští obnova nebo snapshot smaže každé, které žádné jiné spojení nedrží.

   :param cursor: Kurzor spojení do databáze kopie.
   :return: Seřazené názvy pracovních a vyřazených schémat.

.. py:function:: _identifier(name)

   Popis není k dispozici.

.. py:function:: _columns(names)

   Popis není k dispozici.

.. py:function:: drop_schema(target, name, missing_ok, busy_ok)

   Smaže schéma kopie se vším obsahem; schéma bez značky :data:`OWNER_MARKER` nesmaže.

   :param target: Spojení do databáze kopie v režimu autocommit.
   :param name: Název schématu.
   :param missing_ok: Nevadí, pokud schéma neexistuje.
   :param busy_ok: Pokud schéma drží jiné spojení a zámek nelze získat do ``DROP_LOCK_TIMEOUT``,
       vrátí ``False`` místo chyby.
   :return: ``True``, pokud bylo schéma smazáno (nebo neexistovalo a ``missing_ok``).
   :raises CopyJobError: ``core.db_copy.snapshot.not_found`` u chybějícího schématu bez ``missing_ok``,
       ``core.db_copy.snapshot.not_owned`` u schématu, které úlohy kopie nezaložily,
       ``core.db_copy.snapshot.busy`` při obsazeném schématu bez ``busy_ok``.

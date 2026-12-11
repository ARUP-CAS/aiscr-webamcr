CORE db_copy.jobs
=================

Modul db_copy.jobs.

.. py:currentmodule:: core.db_copy.jobs

Přehled modulu
--------------

Úlohy kopie DB: obnova průběžné kopie, pojmenovaný snapshot, smazání snapshotu a plánovaná obnova.

Každá úloha drží globální zámek hromadného importu (``RedisConnector.IMPORT_DATA_LOCK_KEY``) s tokenem
začínajícím ``db_copy:``; tím se úlohy kopie vylučují s importem i navzájem. Zámek se uvolní vždy,
když úloha skončí. Stav úlohy pro stránku kopie v administraci (běžící úloha, poslední selhání,
upozornění) je jen pomocný zápis do Redis: jeho selhání se zaloguje a výsledek úlohy ani uvolnění
zámku neovlivní.

Třídy
------

.. py:class:: JobOutcome

   Výsledek pokusu o úlohu kopie DB.

   :ivar started: ``False``, pokud úloha nezačala (nenastaveno, obsazeno, neplatný název, chyba před získáním zámku).
   :ivar succeeded: ``True`` při úspěchu.
   :ivar reason: Důvod neúspěchu ``{"id": ..., "params": ...}``, nebo ``None``.
   :ivar result: Výsledek sestavení schématu, pokud nějaké proběhlo.
   :ivar warnings: Upozornění (např. chybějící čtecí účet).


.. py:class:: _ImportLock

   Zámek importu držený úlohou kopie, obnovovaný vláknem na pozadí spolu se stavem běžící úlohy.

   **Metody:**

   .. py:method:: __init__()

   .. py:method:: acquire()

   .. py:method:: _beat()

   .. py:method:: release()


Funkce
------

.. py:function:: _reason(reason_id, params)

   Popis není k dispozici.

.. py:function:: _bookkeep(action, operation)

   Provede pomocný zápis stavu do Redis; selhání jen zaloguje.

.. py:function:: lock_holder(connection)

   Zjistí, kdo drží zámek importu.

   :param connection: Redis spojení s dekódovanými odpověďmi.
   :return: ``"copy"`` pro úlohu kopie DB, ``"import"`` pro hromadný import, ``None`` bez zámku.

.. py:function:: _redis()

   Popis není k dispozici.

.. py:function:: _target_kwargs(copy_settings)

   Popis není k dispozici.

.. py:function:: _run(job, work, name, heartbeat_seconds)

   Společný průběh úlohy: nastavení, zámek, stav, zpracování chyb; zámek uvolní vždy.

   Chyba při čtení nastavení, získání zámku importu nebo zjištění jeho držitele se zaloguje jako
   selhání úlohy a vrátí jako nezačatá úloha s důvodem místo výjimky, takže plánovač uvolní zábor dne.

.. py:function:: _run_locked(job, work, name, copy_settings, redis, lock)

   Průběh úlohy s drženým zámkem; stav běžící úlohy nese token zámku a maže se jen s ním.

.. py:function:: _record_success(redis, warnings)

   Popis není k dispozici.

.. py:function:: _database_error_in_chain(error)

   Zjistí, zda výjimka nebo některá z jejích příčin či kontextů je chyba PostgreSQL.

.. py:function:: _failure_reason(job, error)

   Převede výjimku na důvod pro administraci a zaloguje ji na úrovni error.

   Chyby PostgreSQL se logují jen souhrnem z :func:`core.db_copy.pipeline.error_summary` a bez
   tracebacku: jejich text, a u chyb převodu typu i hlavní zpráva, může nést hodnoty řádků produkce.

.. py:function:: _ordered_tables(copy_settings)

   Seřadí tabulky od nejdelšího přenosu podle posledního běhu; bez historie ponechá pořadí manifestu.

.. py:function:: _sync_reader_access(target_kwargs, copy_settings)

   Sladí čtecí přístup před čtením produkce; selhání úlohu ukončí dřív, než cokoli zveřejní.

.. py:function:: _build(copy_settings, lock, final_schema, replace_existing, hooks, tables)

   Popis není k dispozici.

.. py:function:: run_refresh(trigger, hooks, heartbeat_seconds, tables)

   Obnoví průběžnou kopii (schéma ``aktualni``).

   :param trigger: ``"manual"`` z administrace, ``"schedule"`` z plánovače (jen pro log).
   :param hooks: Volání pro testy předaná :class:`core.db_copy.pipeline.SchemaBuilder`.
   :param heartbeat_seconds: Interval obnovy zámku importu.
   :param tables: Tabulky místo definic z manifestu (pro testy).
   :return: Výsledek úlohy.

.. py:function:: run_snapshot(name, hooks, heartbeat_seconds, tables)

   Vytvoří pojmenovaný snapshot jako samostatné schéma.

   :param name: Název snapshotu (schématu).
   :param hooks: Volání pro testy předaná :class:`core.db_copy.pipeline.SchemaBuilder`.
   :param heartbeat_seconds: Interval obnovy zámku importu.
   :param tables: Tabulky místo definic z manifestu (pro testy).
   :return: Výsledek úlohy; neplatný nebo obsazený název vrátí nezačatou úlohu s důvodem.

.. py:function:: delete_snapshot(name)

   Smaže pojmenovaný snapshot.

   :param name: Název snapshotu.
   :return: Výsledek úlohy; snapshot čtený jiným spojením vrátí důvod ``core.db_copy.snapshot.busy``
       a schéma, které úlohy kopie nezaložily, důvod ``core.db_copy.snapshot.not_owned``.

.. py:function:: _schema_sizes(cursor, names)

   Velikost schémat v bajtech: součet ``pg_total_relation_size`` jejich tabulek včetně indexů a TOAST.

.. py:function:: _schema_inventory(cursor)

   Zveřejněná schémata kopie s velikostí a metadaty běhu.

.. py:function:: _leftover_inventory(cursor)

   Pracovní a vyřazená schémata kopie, která čekají na smazání, s velikostí a tím, zda je drží jiné spojení.

   Schéma drží jiné spojení, pokud má zámek na schématu nebo na některé jeho tabulce; takový zámek
   nechá smazání schématu čekat. Velikost se zjišťuje s časovým limitem zámků
   :data:`OVERVIEW_LOCK_TIMEOUT`, protože ji výhradní zámek (klíče běžící úlohy, rozpracované
   smazání) jinak blokuje; schéma, jehož velikost se v limitu nezjistí, má velikost ``None``.

.. py:function:: _first_line(error)

   První řádek textu výjimky; další řádky libpq jen radí (např. „Is the server running…“).

.. py:function:: _overview_failure(reason)

   Sestaví přehled databáze kopie, kterou nelze přečíst: bez průběžné kopie, snapshotů a zbylých schémat.

   :param reason: Důvod pro stránku kopie ``{"id": ..., "params": ...}``.
   :return: Přehled ve tvaru výsledku :func:`target_overview` s důvodem v položce ``error``.

.. py:function:: target_overview(copy_settings)

   Načte z databáze kopie stav průběžné kopie, seznam snapshotů a schémata čekající na smazání.

   Vypisuje jen schémata, která založily úlohy kopie; jiná schémata databáze kopie vynechá.

   Když databázi kopie nelze přečíst, vrátí důvod pro stránku kopie. Spojení se otevírá zvlášť od
   dotazů: text chyby při otevírání spojení (hostitel, port, účet, databáze, důvod odmítnutí) se
   ukáže, protože mu nepředchází žádný dotaz a nemůže tedy nést řádek kopie, a heslo libpq do
   zprávy nevkládá. Chyba dotazu se ukáže jen typem a zaloguje souhrnem
   :func:`core.db_copy.pipeline.error_summary` bez textu zprávy.

   :param copy_settings: Ověřené nastavení kopie DB.
   :return: ``{"rolling": {...} | None, "snapshots": [...], "leftovers": [...], "error": None | dict}``;
       položka ``leftovers`` má klíče ``name``, ``kind`` (:data:`LEFTOVER_STAGING` nebo
       :data:`LEFTOVER_RETIRED`), ``size_bytes`` (``None``, pokud ji výhradní zámek nedovolil zjistit)
       a ``held`` (schéma drží jiné spojení). Položka ``error`` je důvod ``{"id": ..., "params": ...}``:
       ``core.db_copy.failure.configuration`` se zprávou o chybějícím heslu v ``detail``,
       ``core.db_copy.failure.connection`` s prvním řádkem chyby spojení v ``detail``, nebo
       ``core.db_copy.failure.unexpected`` s typem chyby dotazu v ``error``.

.. py:function:: snapshot_name_taken(name)

   Zjistí, zda v databázi kopie už existuje schéma daného názvu, ať ho založily úlohy kopie, nebo ne.

   :param name: Ověřený název snapshotu.
   :return: ``True``, pokud schéma existuje; ``False`` i tehdy, když kopie není nastavená nebo dostupná
       (obsazený název pak odmítne až zveřejnění).

.. py:function:: rolling_finished_at(copy_settings)

   Načte konec poslední úspěšné obnovy z metadat průběžné kopie.

   :param copy_settings: Ověřené nastavení kopie DB.
   :return: Čas ``finished_at`` z ``_kopie_info`` schématu ``aktualni``, nebo ``None``, pokud průběžná
       kopie neexistuje nebo cílová databáze není dostupná.

.. py:function:: status(connection)

   Vrátí stav úloh kopie pro administraci.

   Úloha kopie běží, dokud zámek importu drží token ``db_copy:``; uložený stav běžící úlohy doplní jen
   druh, název a začátek úlohy.

   :param connection: Redis spojení s dekódovanými odpověďmi; bez něj se použije výchozí.
   :return: ``{"running": dict | None, "last_failure": dict | None, "warnings": list, "lock_holder": str | None}``.

.. py:function:: schedule_due(now, refresh_time, last_success_at, attempted_on)

   Rozhodne, zda je plánovaná obnova na řadě.

   Obnova je na řadě, jakmile dnes uplynul nastavený čas, poslední úspěšná obnova skončila před ním
   a dnes ještě žádný tik plánovanou obnovu nezabral.

   :param now: Aktuální čas (aware).
   :param refresh_time: Nastavený čas ``(hodina, minuta)``, nebo ``None`` bez plánu.
   :param last_success_at: Konec poslední úspěšné obnovy (aware), nebo ``None``.
   :param attempted_on: Den, který tik naposledy zabral pro plánovanou obnovu, nebo ``None``.
   :return: ``True``, pokud se má obnova spustit.

.. py:function:: schedule_claim_key(day)

   Vrátí klíč Redis, kterým tik plánovače zabírá daný den plánované obnovy.

   :param day: Den plánované obnovy v časové zóně aplikace.
   :return: ``db_copy_schedule_claim:<YYYY-MM-DD>``.

.. py:function:: _claimed(redis, day)

   Zda je den plánované obnovy už zabraný; nečitelný Redis se bere jako nezabraný.

.. py:function:: schedule_tick(now)

   Plánovač: spustí obnovu, pokud je na řadě; jinak nic nedělá.

   Před spuštěním obnovy tik zabere dnešní den zápisem do Redis, který uspěje jen pro první tik dne
   (``SET NX``); ze dvou souběžných tiků tak obnovu spustí nejvýš jeden. Zabraný den zůstane, jakmile
   obnova začne, takže další tiky téhož dne obnovu nespustí, ani když selhala. Obnova, která nezačala
   (zámek drží import, chybí nastavení, čtení nastavení nebo zámku selhalo dřív, než obnova zámek
   držela), zábor uvolní a zkusí se při dalším tiku.

   :param now: Aktuální čas pro testy.
   :return: Výsledek obnovy, nebo ``None``, pokud obnova nebyla na řadě nebo den zabral jiný tik.

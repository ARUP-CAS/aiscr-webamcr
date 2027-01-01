CRON tasks
==========

Modul tasks.

.. py:currentmodule:: cron.tasks

Třídy
------

.. py:class:: RedisResultFlushThrottle

   Časové omezení průběžných zápisů celých map výsledků importu do Redisu.

   Mapy výsledků celého běhu se zapisují vcelku, proto se průběžně přepisují nejvýš jednou za interval,
   aby jejich serializace nerostla s kvadrátem počtu řádků. Konečný stav zapisuje každá fáze po svém
   dokončení. Interval nastavuje ``REDIS_RESULT_FLUSH_SECONDS`` v nastavení importu.

   **Metody:**

   .. py:method:: __init__()

      Začne měřit interval od okamžiku vytvoření.

      :param interval_seconds: Nejkratší doba mezi dvěma průběžnými zápisy v sekundách.

   .. py:method:: should_flush()

      Vrátí, zda od posledního zápisu uplynul nastavený interval.

      Při kladné odpovědi si zaznamená aktuální čas jako okamžik zápisu, volající pak mapu zapíše.

      :return: ``True``, pokud má volající mapu zapsat; jinak ``False``.


.. py:class:: SouborMissingRepositoryUuidError

   Vyvoláno při pokusu o UPDATE binárního souboru, jehož ``repository_uuid`` je None.

   Indikuje poškozená data: záznam ``Soubor`` existuje v DB, ale nemá přiřazený
   Fedora UUID, tedy binární soubor v repositáři neexistuje nebo nebyl nikdy nahrán.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param soubor_pk: Primární klíč záznamu ``Soubor`` s chybějícím ``repository_uuid``.
      :param nazev: Název souboru, u nějž chybí ``repository_uuid``.


.. py:class:: SouborMimeUnsupportedError

   Vyvoláno při importu souboru, jehož detekovaný MIME typ aplikace nepodporuje.

   Indikuje MIME typ mimo mapu podporovaných formátů ``Soubor.MIME_TO_EXTENSIONS``.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param nazev: Název importovaného souboru.
      :param mime_type: MIME typ detekovaný z obsahu souboru.


.. py:class:: SouborMimeExtensionMismatchError

   Vyvoláno při importu souboru, jehož přípona neodpovídá MIME typu detekovanému z obsahu.

   Indikuje přejmenovaný soubor (např. JPEG uložený s příponou ``.tif``), jehož import
   by vedl k nekonzistenci mezi názvem a skutečným obsahem souboru.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param nazev: Název souboru, u nějž byla zjištěna neshoda.
      :param extension: Přípona odvozená z názvu souboru.
      :param mime_type: MIME typ detekovaný z obsahu souboru.


.. py:class:: SouborMimeNotAllowedError

   Vyvoláno při importu souboru, jehož MIME typ není povolen pro typ navázaného záznamu.

   Whitelisty povolených MIME typů odpovídají kontrole ``Soubor.check_mime_for_url``
   používané při uživatelském uploadu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param nazev: Název importovaného souboru.
      :param mime_type: MIME typ detekovaný z obsahu souboru.
      :param navazany_ident_cely: Identifikátor navázaného záznamu, pro který MIME typ není povolen.


.. py:class:: FedoraTargetWriteError

   Zápis jednoho cíle Fedora fáze importu selhal.

   Nese původní výjimku, záznam a selhanou transakci, aby hlavní vlákno mohlo chybu zapsat do reportu
   stejně jako dřívější sériová smyčka.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku.

      :param error: Původní výjimka zápisu.
      :param record: Zapisovaný záznam, nebo ``None``, pokud se ho nepodařilo načíst.
      :param fedora_transaction: Transakce, ve které zápis selhal, nebo ``None``.


.. py:class:: ImportLockLostError

   Vyvoláno, když ``refresh_import_lock`` zjistí, že importní lock byl ztracen.

   Použito jako sentinel, aby vnější ``except Exception`` v ``run_data_import`` mohl
   rozlišit ztrátu zámku od ostatních selhání během importu dat a nastavil
   konkrétní status message ``failed_lock_lost``.


.. py:class:: _ProjectLockedError

   Řádek projektu drží jiná transakce, takže ho cron v tomto běhu přeskočí.


Funkce
------

.. py:function:: _decode_staged_import_record(serialized_record)

   Vrátí mapper a datovou část obálky importního záznamu uloženého v Redis.

.. py:function:: translation_value(message_id, raw, **params)

   Zabalí překladové ID (a případné parametry) pro uložení do Redis.

   Pro zprávy bez parametrů vrací přímo ID (plain string) — běžný případ. Pro parametrizované
   zprávy vrací JSON obálku ``{"id": <id>, "params": {...}}``, kterou čtenář rozbalí a interpoluje
   po překladu. Nikdy nevolá ``_()`` — překlad probíhá až na straně čtenáře.

   Pro výjimky, jejichž zpráva je složena za běhu (např. ``str(err)`` z mapperů), použijte
   ``raw=True``: obálka ``{"id": "cron.tasks.run_data_import.error.raw", "params": {"message": ...},
   "raw": true}`` se na čtenáři vrátí doslova bez překladu. ``raw`` je zde samostatný keyword
   argument (ne součást ``params``), aby v obálce skončil na nejvyšší úrovni, kde ho čtenář hledá.

   :param message_id: ID překladového řetězce (dotted key, např.
       ``cron.tasks.run_data_import.finished``).
   :param raw: Pokud ``True``, obálka nese příznak ``raw`` na nejvyšší úrovni a čtenář zprávu
       vrátí doslova (``params["message"]``) bez volání ``_()``.
   :param params: Parametry pro interpolaci přeloženého řetězce (např. ``n``, ``total``). Pro
       výjimku použijte ``raw=True`` a ``message=<str(err)>``.
   :return: Hodnota připravená k zápisu do Redis (ID nebo JSON obálka).

.. py:function:: import_error_translation_value(err)

   Převede chybu importu na hodnotu pro Redis, kterou přeloží až čtenář.

   Chyba s překladovým ID (``ImportDataError.message_id``) se uloží jako ID s parametry, takže se přeloží
   v jazyce čtenáře a nezávisí na překladech načtených workerem. Ostatní chyby se uloží jako text výjimky.

   :param err: Zachycená výjimka.
   :return: Hodnota pro Redis (obálka ``{id, params}`` nebo text výjimky).

.. py:function:: send_notifications_enz()

   Každý den zkontrolovat a případně odeslat upozornění uživatelům na základě pole projekt.datum_odevzdani_NZ,

   pokud je projekt ve stavu <P5 a zároveň:
   -- pokud [dnes] + 90 dní = datum_odevzdani_NZ => email E-NZ-01
   -- pokud [dnes] - 1 den = datum_odevzdani_NZ => email E-NZ-02

.. py:function:: send_notification_enz03()

   Kontrola a odeslání emailů E-NZ-03 pro akce čekající na archivaci déle než 90 dní.

.. py:function:: send_notifications_en()

   Každý den kontrola a odeslání emailů E-N-01 a E-N-02

.. py:function:: skip_while_data_import_running(task_func)

   Dekorátor periodické úlohy: během zapisující fáze importu dat se úloha odloží, případně vynechá.

   Spuštěná jako Celery úloha se odloží o ``DATA_IMPORT_GUARD_RETRY_COUNTDOWN_SECONDS``, nejvýš
   ``DATA_IMPORT_GUARD_MAX_RETRIES``krát; potom (a při přímém volání) se běh jen zaloguje a vynechá.
   Úlohy vybírají práci podle stavu dat, takže vynechaný běh dohoní další plánovaný běh. Zaseknutý
   import úlohy neblokuje trvale: ``RedisConnector.is_data_import_running`` platí jen s živým zámkem
   importu, který má TTL.

   :param task_func: Funkce periodické úlohy.
   :return: Obalená funkce.

.. py:function:: _last_cancellation_date(projekt)

   Vrátí datum posledního zrušení projektu z jeho historie.

   :param projekt: Projekt, jehož historie se prohledává.
   :return: Datum a čas nejnovější změny typu ``RUSENI_PROJ`` nebo ``RUSENI_STARE_PROJ``; ``None``, pokud projekt
       nemá historii nebo v ní zrušení není.

.. py:function:: _process_project_in_fedora_transaction(projekt_pk, is_pending, apply_changes, log_prefix)

   Zpracuje jeden projekt jako jednu transakci DB a Fedory a při konfliktu Fedory ji zopakuje.

   Změny v DB a požadavky na Fedoru (včetně uložení metadat projektu) probíhají uvnitř
   ``transaction.atomic()``. Metadata se proto ukládají přímo, ne přes ``transaction.on_commit``:
   chyba Fedory tak vrátí zpět i DB a projekt zůstane nezměněný a vybere se při dalším běhu.
   Fedora transakce se uzavře až po commitu DB. Při chybě konektor Fedora transakci vrací zpět sám.

   Projekt se načítá s ``select_for_update()`` až uvnitř atomic bloku a stav ověřuje ``is_pending``
   pod zámkem řádku. Souběžná změna projektu (např. vrácení zrušeného projektu) tak buď proběhne
   před ověřením, nebo počká na commit; mezi ověřením a zápisem se nemůže vklínit.
   Zámek řádku se drží po dobu požadavků do Fedory (u souborů a metadat jsou limity až stovky sekund
   na jedno volání). Je to záměrná cena za atomicitu: dávka zpracovává projekty jeden po druhém a zámek
   se týká jen aktuálního projektu. Zámek se bere s ``nowait``: pokud řádek drží jiná transakce
   (např. uživatel právě vrací projekt), projekt se v tomto běhu přeskočí s logem ``locked_skipped``
   a vybere se při dalším běhu, takže cron ani požadavek uživatele na sebe nečekají do ``statement_timeout``.

   Snapshot projektu v Redis se po commitu obnoví znovu, protože úloha zařazená signálem při
   ``item.save()`` mohla číst ještě nepotvrzený stav.

   Ztráta spojení s DB ukončí celý běh (výjimka se nechá propadnout): se spojením zaniká i advisory zámek
   úlohy a pokračování bez zámku by umožnilo souběh dvou běhů.

   Při HTTP 409 (záznam mění jiná transakce) se projekt načte znovu a zkusí se až
   ``FEDORA_CONFLICT_MAX_ATTEMPTS`` krát. Každá jiná chyba se zaloguje a vrátí ``False``,
   takže se nepřeruší zpracování dalších projektů.

   :param projekt_pk: Primární klíč zpracovávaného projektu.
   :param is_pending: Funkce ``is_pending(projekt) -> bool``, která na čerstvě načteném projektu ověří,
       že ještě čeká na zpracování (jiný běh ho mohl mezitím zpracovat).
   :param apply_changes: Funkce ``apply_changes(projekt)``, která provede změny dat projektu a jeho souborů.
   :param log_prefix: Prefix logovacích zpráv úlohy.
   :return: ``True``, pokud byl projekt zpracován; ``False``, pokud byl přeskočen nebo zpracování selhalo.

.. py:function:: _refresh_projekt_redis_snapshot(projekt_pk, log_prefix)

   Zařadí obnovu Redis snapshotu projektu po commitu DB transakce.

   Úloha zařazená signálem při ``item.save()`` uvnitř atomic bloku mohla přečíst ještě nepotvrzený stav
   a zapsat do Redis starou hodnotu. Chyba při zařazení se jen zaloguje, protože DB změna je už potvrzená.

   :param projekt_pk: Primární klíč projektu, jehož snapshot se má obnovit.
   :param log_prefix: Prefix logovacích zpráv úlohy.

.. py:function:: _rollback_fedora_transaction_quietly(fedora_transaction)

   Vrátí zpět Fedora transakci, pokud ještě běží, a případnou chybu jen zaloguje.

   Konektor transakci při chybě požadavku vrací sám; opakované volání je neškodné, protože
   ``rollback_transaction`` už zrušenou ani potvrzenou transakci neodesílá znovu.

   :param fedora_transaction: Transakce k vrácení zpět nebo ``None``, když ještě nevznikla.

.. py:function:: delete_personal_data_canceled_projects()

   Rok po zrušení projektu nahradit související údaje v tabulce oznamovatel řetězcem “RRRR-MM-DD: údaj odstraněn”,

   kromě pole projekt.oznamovatel + odstranit projektovou dokumentaci a vytvořit log (jako při archivaci projektu).

   Pole ``Oznamovatel.oznamovatel`` (jméno nebo označení oznamovatele) se záměrně nepřepisuje: základní údaje
   mají zůstat k dispozici i po anonymizaci ostatních osobních údajů.

   Projekt, který byl po zrušení vrácen a znovu zrušen, se zpracuje až rok po posledním zrušení.

   Úloha trvá hodiny, proto běží pod zámkem ``cron.zamek.cron_task_lock``; druhá instance se přeskočí.
   Každý projekt se zpracovává samostatně v :func:`_process_project_in_fedora_transaction`.

.. py:function:: delete_reporter_data_ten_years()

   Deset let po zápisu projektu smazat související záznam z tabulky oznamovatel + odstranit projektovou dokumentaci

   a vytvořit log (jako při archivaci projektu).

   Úloha běží pod zámkem ``cron.zamek.cron_task_lock``; druhá instance se přeskočí.
   Každý projekt se zpracovává samostatně v :func:`_process_project_in_fedora_transaction`.

.. py:function:: change_document_accessibility()

   Každý den změnit přístupnost dokumentů, u kterých datum_zverejneni<=[dnes], a to na přístupnost stanovenou

   v hesláři organizace (podle vazby dokument.organizace), ale nikdy ne na vyšší přístupnost, než má nejlépe
   přístupný připojený archeologický záznam (tj. když mají připojené AZ C a D, bude mít dokument nejvýše C).

.. py:function:: delete_unsubmited_projects()

   Každý den smazat projekty ve stavu -1, které vznikly před více než 12 hodinami.

   Běží pod zámkem ``cron.zamek.cron_task_lock``; souběžná druhá instance se přeskočí.

.. py:function:: cancel_old_projects()

   Každý den převést na P8 projekty v P1 starší tří let, které mají plánované datum zahájení více než rok

   v minulosti. Do poznámky ke zrušení uvést “Automatické zrušení projektů starších tří let, u kterých již
   nelze očekávat zahájení.”

   Běží pod zámkem ``cron.zamek.cron_task_lock``; souběžná druhá instance se přeskočí.

.. py:function:: update_snapshot_fields()

   Aktualizuje snapshot fields.

.. py:function:: _update_redis_snapshots_for_class(r, current_class, rewrite_existing)

   Aktualizuje Redis snapshoty všech záznamů jedné třídy modelu.

   Záznamy se zpracovávají po dávkách ``REDIS_SNAPSHOT_BATCH_SIZE``: existence klíčů se ověří jedním
   pipeline voláním na dávku a chybějící (nebo při ``rewrite_existing`` všechny) snapshoty se vygenerují
   jednou tabulkou přes ``generate_redis_snapshots()`` a zapíšou jedním pipeline voláním.

   :param r: Spojení na Redis.
   :param current_class: Třída modelu s vlastností ``redis_snapshot_id`` a metodou ``generate_redis_snapshots()``.
   :param rewrite_existing: Pokud je ``True``, přepíše i existující klíče; jinak zapisuje jen chybějící.
   :return: N-tice (počet prošlých záznamů, počet zapsaných snapshotů).

.. py:function:: update_all_redis_snapshots(rewrite_existing, classes)

   Aktualizuje Redis snapshots pro všechny nebo vybrané třídy modelů.

   Záznamy se načítají po dávkách podle primárního klíče (viz ``core.utils.iter_pk_chunks``). Chyba při zpracování
   jedné třídy se zaloguje a pokračuje se další třídou; pokud některá třída selže, úloha na konci
   vyvolá ``RuntimeError``, aby byl běh v Celery označen jako neúspěšný.

   :param rewrite_existing: Pokud je ``True``, přepíše i existující záznamy v Redis. Výchozí hodnota je ``False``.
   :param classes: Volitelný seznam tříd modelů, pro které se mají Redis snapshot záznamy aktualizovat.
       Pokud není zadán, použijí se výchozí třídy
       (Akce, Projekt, Dokument, Lokalita, ExterniZdroj, UzivatelSpoluprace, SamostatnyNalez).
   :raises RuntimeError: Pokud zpracování alespoň jedné třídy selhalo.

.. py:function:: update_single_redis_snapshot(class_name, record_pk)

   Aktualizuje single redis snapshot.

   :param class_name: Parametr ``class_name`` předává se do volání ``error()``, ovlivňuje větvení podmínek.
   :param record_pk: Identifikátor ``record_pk`` používaný pro dohledání cílového záznamu.

.. py:function:: update_materialized_views()

   Aktualizuje materialized views.

.. py:function:: call_digiarchiv_update_task()

   Zavolá URL digiarchívu pro spuštění aktualizace dat.

.. py:function:: record_celery_worker_task_done(task, **kwargs)

   Po každé dokončené úloze (úspěšné i neúspěšné) zapíše do Redisu aktuální unix čas
   pod klíč ``CELERY_WORKER_LAST_TASK_DONE_KEY_PREFIX:<hostname workeru>``.

   Handler běží v potomkovi prefork poolu, který úlohu vykonal, takže klíč dokládá, že worker
   úlohy skutečně zpracovává, nejen že hlavní proces odpovídá na řídící příkazy. Klíč je
   oddělený pro každý worker, aby zdravý worker nezamaskoval zaseknutý. Signál se posílá ještě
   před odebráním požadavku ze zásobníku, takže ``task.request.hostname`` je k dispozici. Úlohy
   spuštěné mimo worker (bez hostname) se nezapisují. Chyba Redisu se jen zaloguje, aby
   neovlivnila výsledek úlohy.

   :param task: Instance dokončené úlohy (argument ``task`` signálu ``task_postrun``).
   :param kwargs: Ostatní argumenty signálu ``task_postrun`` (nepoužívají se).

.. py:function:: celery_worker_liveness_ping()

   Prázdná úloha, kterou beat posílá každé 2 minuty (``CELERY_BEAT_SCHEDULE``).

   Zajišťuje, že i nečinný worker pravidelně dokončí úlohu, a tím obnoví klíč
   ``CELERY_WORKER_LAST_TASK_DONE_KEY_PREFIX`` (handler ``record_celery_worker_task_done``). Počet jejích
   úspěšných běhů exportuje celery_exporter jako ``celery_task_succeeded_total``, nad kterým lze
   postavit alert v monitoringu. Výsledek se neukládá, aby nepřibývaly záznamy
   v ``django_celery_results``.

.. py:function:: _import_cell_value(cell, null_values)

   Vrátí hodnotu buňky importovaného CSV, nebo ``None`` pro prázdnou buňku.

   Prázdná je buňka bez textu nebo jen s mezerami a buňka, jejíž text bez okolních mezer je jednou
   z hodnot, které admin zadal do pole ``null_values`` formuláře importu. Jiné texty se nemění,
   mezery kolem nich zůstávají.

   :param cell: Hodnota buňky načtená jako text (chybějící buňka na konci řádku je ``NaN``).
   :param null_values: Hodnoty pro prázdnou buňku zvolené ve formuláři importu.
   :return: Původní text buňky, nebo ``None``.

.. py:function:: _db_copy_outcome(outcome)

   Převede výsledek úlohy kopie DB na serializovatelný slovník pro výsledek Celery úlohy.

   :param outcome: Výsledek :class:`core.db_copy.jobs.JobOutcome`.
   :return: Slovník ``started``, ``succeeded``, ``reason`` a ``warnings``.

.. py:function:: db_copy_refresh(trigger)

   Obnoví průběžnou kopii DB (schéma ``aktualni``) z jednoho snapshotu produkce.

   Spouští ji superadmin tlačítkem „Obnovit nyní“ na stránce kopie DB; úloha nezačne, když běží hromadný
   import nebo jiná úloha kopie (sdílený zámek importu).

   :param trigger: Původ spuštění pro log (``manual`` nebo ``schedule``).
   :return: Výsledek úlohy, viz :func:`_db_copy_outcome`.

.. py:function:: db_copy_snapshot(name)

   Vytvoří pojmenovaný snapshot kopie DB jako samostatné schéma.

   :param name: Název snapshotu zadaný superadminem.
   :return: Výsledek úlohy, viz :func:`_db_copy_outcome`.

.. py:function:: db_copy_delete_snapshot(name)

   Smaže pojmenovaný snapshot kopie DB; snapshoty se jinak nemažou.

   :param name: Název snapshotu.
   :return: Výsledek úlohy, viz :func:`_db_copy_outcome`.

.. py:function:: db_copy_schedule_tick()

   Plánovač kopie DB, který beat spouští každých 15 minut (``CELERY_BEAT_SCHEDULE``).

   Spustí obnovu průběžné kopie, jakmile dnes uplynul čas z nastavení kopie a poslední úspěšná obnova
   skončila před ním; když obnova nemůže začít (běží import), zkusí to další tik.

.. py:function:: _normalize_import_file_name(name)

   Normalizuje název souboru ze ZIP archivu na formát pro porovnání s mapery.

   :param name: Původní cesta nebo název souboru ze ZIP archivu.
   :return: Název souboru bez adresáře, oříznutý o bílé znaky a převedený na malá písmena.

.. py:function:: _format_import_primary_key(pk)

   Převede primární klíč importovaného záznamu na text pro validační výstup.

   :param pk: Primární klíč z mapperu, typicky slovník složeného klíče nebo skalární hodnota.
   :return: Textová reprezentace klíče vhodná pro zobrazení ve validační tabulce.

.. py:function:: _model_to_comparable_dict(record)

   Vrátí hodnoty polí záznamu pro zjištění změny importem.

   Geometrie se převádí na EWKB, protože porovnání ``GEOSGeometry`` ignoruje souřadnici Z.

   :param record: Instance modelu.
   :return: Slovník ``model_to_dict`` s geometriemi jako EWKB.

.. py:function:: reset_import_job(redis_connector, job_id)

   Ruční superuživatelský reset zaseklé importní úlohy: uvolní globální lock a úlohu ukončí.

   Určeno pro případ, kdy worker validační/importní úlohy zemřel (OOM/SIGKILL) a lock zůstal
   držený — jediná povolená obnova je tato ruční akce administrátora (žádný automatický reaper).
   Uvolnění locku je token-checked: pokud lock mezitím legitimně získala jiná úloha, je release
   no-op a cizí lock zůstane nedotčen. Postup zrcadlí terminální ``finally`` importních tasků:
   nastaví stop sentinel (případný živý zombie task se zastaví při nejbližší kontrole a sám
   zruší svou právě otevřenou DB transakci), fázi ``failed`` s důvodem ``error``, vyčistí
   ukazatel běžící úlohy uživatele i zpětný odkaz ``IMPORT_DATA_ACTIVE_JOB_KEY``, uvolní případný
   nastagovaný ZIP a per-job datové klíče pouze expiruje (report zůstane stažitelný).

   Aktivní validaci/import lze resetovat až po pěti minutách bez checkpointu workeru.
   Značka ``import_data_recent_progress`` má vlastní krátké TTL; nesmí se persistovat
   společně s daty reportu. Stáří není důkazem ukončení workeru.

   :param redis_connector: Dekódující Redis spojení.
   :param job_id: Identifikátor resetované importní úlohy.
   :return: Zda byl reset přijat; při nedávné aktivitě nebo terminální fázi vrací ``False``.

.. py:function:: get_or_create_import_report_path(job_id, redis_connector, reports_directory_path)

   Vrátí cestu k XLSX reportu importní úlohy, poprvé ji odvodí a uloží do Redis.

   Report je vázaný na okamžik prvního volání (typicky začátek validace) — jméno souboru nese
   tento časový otisk plus ``job_id`` pro jednoznačnost. Cesta se persistuje do Redis, aby ji
   validace i navazující import (dvě samostatné Celery úlohy) použily shodně a psaly do stejného
   souboru (zákaznický požadavek: jeden XLSX report na import, dohledatelný podle času startu).

   :param job_id: Identifikátor importní úlohy.
   :param redis_connector: Redis spojení, přes které se cesta persistuje.
   :param reports_directory_path: Adresář, kam se report ukládá (podadresář ``reports``).
   :return: Absolutní cesta k XLSX souboru reportu této úlohy.

.. py:function:: build_import_report_dataframe(job_id, redis_connector)

   Sestaví DataFrame listu ``Import`` reportu importní úlohy z aktuálního stavu v Redis.

   Sestavení celého živého i archivovaného reportu popisuje
   :py:func:`write_import_report_sheets`.

   :param job_id: Identifikátor importní úlohy.
   :param redis_connector: Dekódující Redis spojení (klíče i hodnoty jako ``str``).
   :return: Dvojice ``(DataFrame, fáze)`` — ``fáze`` je aktuální ``import_data_phase_{job_id}``.

.. py:function:: build_import_fedora_target_dataframe(job_id, redis_connector)

   Sestaví DataFrame druhého listu reportu s výsledky Fedora aktualizací po cílech.

   Na rozdíl od hlavního listu (jeden řádek na importovaný záznam) obsahuje jeden řádek na
   skutečně provedenou aktualizaci Fedora metadat nad deduplikovanými cíli z
   ``fedora_update_targets_dict`` — víc importovaných záznamů může sdílet jeden Fedora cíl
   (zákaznický požadavek na list ``Fedora``). Navíc obsahuje řádek pro každý záznam, který žádný
   Fedora cíl neměl (``FEDORA_SKIPPED_ID``) — nový unikátní placeholder výsledku importu, ID
   transakce zůstává prázdné (zákaznický požadavek).

   :param job_id: Identifikátor importní úlohy.
   :param redis_connector: Dekódující Redis spojení.
   :return: DataFrame se sloupci ``ident_cely``, ID transakce Fedora a přeložený výsledek.

.. py:function:: write_import_report_sheets(writer, job_id, redis_connector)

   Zapíše společné listy živého i archivovaného reportu v pořadí Import, Fedora.

   Hodnoty začínající ``=`` (např. identifikátor z CSV) zapíše jako text, aby se v tabulkovém procesoru
   nevyhodnotily jako vzorec.

   :param writer: Otevřený Excel writer spravovaný volajícím.
   :param job_id: Identifikátor importní úlohy, jejíž data se načítají z Redis.
   :param redis_connector: Redis spojení s bytovými nebo dekódovanými odpověďmi.
   :return: Fáze načtená při sestavení listu Import pro zápis do indexu reportů.

.. py:function:: save_import_report_to_disk(job_id, redis_connector, reports_directory_path)

   Uloží aktuální stav reportu importní úlohy jako XLSX do adresáře reportů.

   Volá se na začátku validace/importu a po každé fázové tranzici i v except/finally větvích
   (zákaznický požadavek — report musí přežít TTL Redis klíčů). Zápis je
   atomický (dočasný soubor + ``os.replace``), takže souběžné čtení nikdy neuvidí částečně
   zapsaný XLSX. Chyba zápisu se loguje a vrací se ``None``; úvodní snapshot validačního či
   importního tasku tuto hodnotu používá jako fail-closed bránu před další prací.

   :param job_id: Identifikátor importní úlohy.
   :param redis_connector: Dekódující Redis spojení.
   :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
   :return: Cesta k uloženému souboru při úspěchu, jinak ``None``.

.. py:function:: run_data_import_validation(job_id, user_id, lock_token, performed_action)

   Asynchronně zvaliduje nahraný ZIP archiv hromadného importu.

   Task převezme staged ZIP z Redis (chunky ``import_data_file_{job_id}_{i}``), projde
   všechny CSV řádky přes mappery (``map`` / ``check_required_fields`` / ``import_validation`` /
   ``create_records``) a inkrementálně zapisuje výsledky do Redis, aby je stránka mohla pollovat.
   Samotný import neprovádí — po úspěšné validaci nechává lock držený a přechází do fáze
   ``awaiting_approval``; při chybě nebo zastavení lock uvolní.

   CSV se čtou bez výchozích prázdných hodnot pandas (``NA``, ``null``, ``nan`` … zůstanou textem).
   Jako prázdná hodnota (``None``) se načte prázdná buňka a buňka rovná některé z hodnot v Redis klíči
   ``import_null_values_{job_id}`` (JSON seznam zvolený adminem ve formuláři importu); použité hodnoty se logují.

   Kontrakt read-only: ``create_records`` se během validace volá pouze pro serializaci a musí
   zůstat read-only — nesmí volat ``save()``/``delete()`` ani jinak měnit databázi.

   Paměťová charakteristika: reassembled komprimovaný blob (~250 MB pro maximální úlohu)
   NENÍ high-water mark workeru. Validační průchod (object-dtype DataFrame + kopie z ``to_dict`` +
   akumulující se seznam ``records``) dosahuje několika GB pro maximální úlohu — worker musí být
   dimenzován na tento peak, ne na ~250 MB komprimovaného blobu.

   :param job_id: Identifikátor importní úlohy (sufix všech per-job Redis klíčů).
   :param user_id: Identifikátor uživatele, který import spustil.
   :param lock_token: Token vlastnictví importního locku, obnovovaný jednou za řádek během validace.
   :param performed_action: Typ akce importu (insert/update/delete) z ``ImportDataAdminForm``.

.. py:function:: run_data_import(job_id, user_id, lock_token)

   Spustí data import.

   :param job_id: Identifikátor objektu ``job``.
   :param user_id: Identifikátor objektu ``user``.
   :param lock_token: Token pro ověření vlastnictví importního zámku v Redis.

   Import běží v ``defer_digiarchiv_update``: commity Fedora transakcí nespouštějí aktualizaci DigiArchivu
   jednotlivě, spustí se jednou po importu, pokud se ve Fedoře něco změnilo.

   Možné hodnoty Redis klíče ``import_data_status_message_tr_{job_id}`` (ukládá se překladové
   ID, případně obálka ``{id, params}`` pro parametrizované zprávy; překlad provádí až čtenář
   v locale přihlášeného admina — viz ``translation_value`` a ``translate_status_value``):

   .. list-table::
       :header-rows: 1
       :widths: 35 65

       * - Hodnota stavu
         - Situace, kdy se stav nastaví
       * - ``cron.tasks.run_data_import.failed_lock_lost``
         - Import už běžel, ale při obnově Redis locku se zjistí, že task lock ztratil.
       * - ``cron.tasks.run_data_import.failed_lock_acquisition``
         - Task na začátku nezíská nebo neobnoví importní lock, takže import nepokračuje.
       * - ``cron.tasks.run_data_import.importing_record_data {n}/{total}``
         - Během hlavní fáze importu dat, před zpracováním jednotlivého záznamu.
       * - ``cron.tasks.run_data_import.stopped_by_user``
         - Uživatel zastavil import přes ``import_data_stop_{job_id}``.
       * - ``cron.tasks.run_data_import.failed_during_data_import``
         - Selže zpracování datového záznamu, databázová transakce nebo hlavní fáze importu dat.
       * - ``cron.tasks.run_data_import.creating_history_records``
         - Hlavní import dat doběhl bez chyby a začíná fáze vytváření historie.
       * - ``cron.tasks.run_data_import.creating_history_records_progress {n}/{total}``
         - Během fáze historie, před vytvořením konkrétního historického záznamu.
       * - ``cron.tasks.run_data_import.failed_during_history``
         - Selže vytvoření některého záznamu historie.
       * - ``cron.tasks.run_data_import.updating_fedora_records``
         - Historie doběhla bez chyby a začíná fáze aktualizace Fedora metadat.
       * - ``cron.tasks.run_data_import.updating_fedora_records_progress {n}/{total}``
         - Během aktualizace jednotlivých Fedora záznamů.
       * - ``cron.tasks.run_data_import.failed_during_fedora``
         - Selže uložení metadat do Fedory pro některý z dotčených záznamů.
       * - ``cron.tasks.run_data_import.finalizing``
         - Fedora fáze doběhla bez chyby a import přechází do finální fáze.
       * - ``cron.tasks.run_data_import.file_import.validating_directory_settings``
         - Před importem binárních souborů se kontroluje konfigurace importního adresáře.
       * - ``cron.tasks.run_data_import.import_directory_not_configured``
         - Import souborů je potřeba, ale chybí nebo je neplatná konfigurace ``DIRECTORY_PATH``.
       * - ``cron.tasks.run_data_import.file_import.connected``
         - Konfigurace importního adresáře je validní a začíná příprava importu souborů.
       * - ``cron.tasks.run_data_import.importing_file {n}/{total}: {filename} ({ident_cely})``
         - Během importu konkrétního binárního souboru.
       * - ``cron.tasks.run_data_import.cannot_read_from_directory``
         - Při importu souborů nastane chyba čtení z adresáře nebo zpracování souboru.
       * - ``cron.tasks.run_data_import.finished``
         - Import doběhl úspěšně, nebyl zastaven a nebyla nastavena chyba.
       * - ``cron.tasks.run_data_import.finished_with_errors``
         - Import pokračoval po chybách (``import_stop_when_error_{job_id}`` = ``0``) a doběhl do konce.

   Redis klíč ``import_stop_when_error_{job_id}`` nese rozhodnutí admina z formuláře. Výchozí ``1``
   ukončí import po první chybě. Při ``0`` import pokračuje: chybný datový řádek se vrátí na svůj
   savepoint a vypadne z plánu historie i Fedory, chybný cíl historie, Fedory, soubor nebo skupina
   distribucí se zapíše do reportu a zpracování pokračuje dalším. Chyby, po kterých pokračovat nelze
   (uložení reportu, nastavení adresáře, selhání celé datové transakce), import ukončí vždy.

   Pokud import zpracovával organizační záznamy, závěrečný blok ``finally`` při úklidu po
   importní fázi zkontroluje celou hierarchii organizací, i když importní transakce selhala
   nebo byla vrácena zpět. Nalezené cykly pouze zaloguje spolu s ID úlohy; tato diagnostika
   nemění výsledek importu ani jeho terminální fázi. Stejně se pouze zaznamená chyba samotné
   kontroly a pokračuje úklid. Jde o kontrolu celé databáze, odlišnou od preimportní validace,
   která kontroluje jen změněné vztahy a jejich dosažitelné předky.

   :raises ValueError: Vyvolá se při splnění podmínky ``isinstance(record, Model)``; nebo s textem
       "Missing required DIRECTORY_PATH setting".

.. py:function:: _zkontroluj_stari_poslednich_dat(today)

   Zaloguje ``ERROR``, pokud se déle než :data:`RUIAN_NO_DOWNLOAD_ERROR_DAYS`
   dnů nepodařilo stáhnout žádný změnový soubor.

   Hlásí se ve dvou úrovních podle toho, jestli se mezera dá ještě dohnat:

   * od :data:`RUIAN_NO_DOWNLOAD_ERROR_DAYS` dnů – ``dlouho_bez_dat``, tedy
     „něco je špatně, ověřte URL“; zameškané dny jsou pořád ke stažení,
   * jakmile první zameškaný den vypadne z retence zdroje
     (:func:`~heslar.ruian_sync.vfr_download.kotva_mimo_retenci`, stejné
     pravidlo jako u ``--valid-to`` plného synchu) – ``mimo_retenci_zdroje``:
     soubory už ze serveru zmizely, denní sync mezeru nedožene a operátor
     musí spustit plný sync ``manage.py aktualizuj_ruian_shp``.

   Hledá poslední :class:`~heslar.models.RuianSyncRun` s neprázdným
   ``source_path`` – tedy běh, který skutečně dostal data. Běhy uzavřené jako
   ``no_changes (404)`` ``source_path`` nemají, takže se do stáří nezapočítají
   a dlouhá série 404 (typicky změněná URL u poskytovatele) se projeví.

   Volá se **až po** stažení všech dostupných dnů, ne před ním. Delší pauza
   v publikování je normální stav; kdyby se kontrola pouštěla na začátku,
   hlásila by chybu i tehdy, když ji právě probíhající běh vzápětí dožene.

   Nic nevyhazuje ani neblokuje sync – jen upozorní do logu, aby si toho
   monitoring všiml.

   :param today: Dnešní datum (předává volající, ať se dá test ustálit).

.. py:function:: sync_ruian_changes(reassign_records)

   Periodická aktualizace heslářů RÚIAN podle denních změnových VFR souborů.

   Naváže na poslední úspěšný :class:`heslar.models.RuianSyncRun` (kotva
   ``data_valid_to``) a postupně stáhne a aplikuje denní změnové VFR od
   následujícího dne až do dnešního data. Pro každý zpracovaný den vznikne
   jeden ``RuianSyncRun`` s vlastním auditem.

   Po úspěšné aplikaci se stažený VFR ZIP **smaže** – jinak by se
   v cílovém adresáři (``target_dir`` z ``CustomAdminSettings``,
   skupina ``ruian_sync``) akumuloval (cca 10–30 MB / den). Při selhání
   syncu soubor zůstane na disku pro post-mortem; další pokus stejného
   dne ho přepíše. Cesta zůstává v ``RuianSyncRun.source_path``.

   Bezpečnostní pojistka: pokud zatím neexistuje žádný úspěšný běh
   (typicky před prvotním plným syncem přes ``manage.py
   aktualizuj_ruian_shp``), task pouze zaloguje chybu a skončí – nestahuje
   ani nemodifikuje data.

   :param reassign_records: Pokud ``True`` (default pro produkční cron),
       po aplikaci denních změn proběhne **cílený** spatial reassign
       Projekt/AZ/SN dotčených změnou hranic katastrů – viz
       :func:`heslar.ruian_sync.syncer._reassign_records_in_changed_katastry`.
       Iteruje jen kandidáty (záznamy s vazbou na změněné katastry nebo
       s geometrií protínající jejich novou hranici), nikoli celou DB.

       Předání ``False`` (např. při ručním spuštění z shellu pro test
       pouhého přijetí dat) reassign přeskočí; navázané záznamy se pak
       nepřepočítají, ale upserty/delete katastrů proběhnou normálně.
       Lze pak dohnat samostatně přes ``reassign_all`` nebo
       ``/admin/update-katastry/``.

.. py:function:: _potvrd_prazdne_dny(runy)

   Uzavře jako úspěšné dny, které skončily na 404 a čekaly na potvrzení.

   Volá se ve chvíli, kdy se nějaký pozdější den opravdu stáhl – tím je
   doloženo, že URL funguje, a předcházející 404 tedy znamenaly „ten den
   nebyly změny“, ne nedostupný zdroj.

   :param runy: Seznam :class:`heslar.models.RuianSyncRun` čekajících na
       potvrzení, v pořadí podle dne.

.. py:function:: _uzavri_prerusene_behy()

   Uzavře jako ``failed`` běhy, které zůstaly ve stavu ``running``.

   Do stavu ``running`` se běh dostane při založení a opustí ho až ve
   vlastním ``except`` nebo po úspěchu. Proces zabitý zvenčí (SIGKILL po
   vypršení ``stop_grace_period`` při restartu swarm stacku, OOM killer)
   nestihne ani jedno, takže řádek zůstane ``running`` navždy. Detekce
   opakování dne v :func:`_sync_ruian_changes_locked` ale hledá jen
   ``failed`` – přerušený den by se pak zopakoval jako první pokus, bez
   vynuceného zápisu metadat a bez opakovaného přepočtu navázaných záznamů.

   Volá se pod advisory lockem :func:`heslar.ruian_sync.zamek.ruian_sync_lock`,
   který drží každý tvůrce ``RuianSyncRun`` (denní cron i
   ``aktualizuj_ruian_shp``). Žádný jiný běh tedy právě neprobíhá a každý
   ``running`` řádek je bezpečně osiřelý.

.. py:function:: _sync_ruian_changes_locked(reassign_records)

   Vlastní tělo :func:`sync_ruian_changes` běžící pod advisory lockem.

   :param reassign_records: Viz :func:`sync_ruian_changes`.

.. py:function:: load_news_feed(self, languages)

   Načte a uloží novinkový kanál do cache.

   Úloha se spouští při startu aplikace, po změně konfigurace a podle plánu
   Celery Beat. Spravovaný interval vychází z cache_ttl - 60 sekund, vlastní
   plán může mít přednost. Před načítáním se pokusí sladit plán; chyba sladění
   nezabrání samotnému načítání.

   HTTP přesměrování se nenásledují a odpovědi 3xx jsou považovány za chybu.
   Při chybě se opakují pouze jazyky, které se nepodařilo načíst.

   :param languages: Seznam jazykových kódů ke zpracování; pokud není zadán,
       použije se seznam z nastavení aplikace.
   :return: ``True``, pokud zpracování skončilo bez vyžádání opakování úlohy;
       výsledek nepotvrzuje zveřejnění dat vyřazených kvůli změně konfigurace.

.. py:function:: run_news_feed_warmup()

   Spustí úlohu load_news_feed v pozadí jako nezávislý proces.

   Slouží jako alternativa k synchronnímu volání při startu kontejneru.
   Úloha běží v pozadí (nohup ... &), takže neblokují spuštění uwsgi/runserver.
   Pokud úloha selže, je zachycena a zalogována, nikdy se nešíří výjimka
   do entrypointu (safety_guard).

   Tato funkce je volána z entrypoint.sh a entrypoint.dev.sh.

.. py:function:: safety_guard(func)

   Dekorátor, který zajistí, že volaná funkce nikdy nevrátí výjimku.

   Slouží jako safeguard pro background warm-up. Pokud by funkce selhala,
   je chyba zachycena a zalogována, ale nikdy se nešíří do entrypointu.
   :param func: Funkce, kterou je třeba chránit výjimkami.

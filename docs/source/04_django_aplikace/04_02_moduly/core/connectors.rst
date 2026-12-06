CORE connectors
===============

Modul connectors.

.. py:currentmodule:: core.connectors

Třídy
------

.. py:class:: RedisConnector

   Implementuje komponentu ``RedisConnector`` v rámci aplikace.

   **Metody:**

   .. py:method:: _create_connection()

      Vytvoří connection.

      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: _create_connection_decode()

      Vytvoří connection decode.

      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: get_connection()

      Vrací connection. v aplikaci.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: get_connection_decode()

      Vrací connection decode.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: is_data_import_running()

      Ověří, zda aktivní import stále vlastní svůj Redis zámek a zapisuje data.

      :param connection: Redis spojení s bytovými nebo dekódovanými odpověďmi.
      :return: ``True`` pouze pro fázi ``importing`` s platným vlastnickým tokenem.

   .. py:method:: acquire_import_lock()

      Atomicky získá Redis lock pro běžící hromadný import.

      :param connection: Redis spojení, přes které se lock zapisuje.
      :param token: Jedinečný token vlastníka locku.
      :param ttl_seconds: Doba expirace locku v sekundách.
      :return: ``True``, pokud byl lock získán; jinak ``False``.

   .. py:method:: refresh_import_lock()

      Prodlouží expiraci importního locku pouze tehdy, pokud ho stále vlastní zadaný token.

      :param connection: Redis spojení, přes které se lock obnovuje.
      :param token: Jedinečný token vlastníka locku.
      :param ttl_seconds: Nová doba expirace locku v sekundách.
      :param job_id: U workeru ověří také token a aktivní fázi úlohy a na pět minut označí aktivitu.
      :return: ``True``, pokud byl lock úspěšně obnoven; jinak ``False``.

   .. py:method:: begin_import_reset()

      Atomicky odmítne aktivní úlohu, jinak nastaví stop a uvolní pouze její lock.

      :param connection: Redis spojení.
      :param job_id: Resetovaná úloha.
      :param running_ttl: Doba uchování stop příznaku v sekundách.
      :param retention_ttl: Doba uchování terminální fáze v sekundách.
      :return: Zda byl reset přijat; odmítnutí nemění žádné klíče.

   .. py:method:: release_import_lock()

      Uvolní importní lock pouze tehdy, pokud ho stále vlastní zadaný token.

      :param connection: Redis spojení, přes které se lock maže.
      :param token: Jedinečný token vlastníka locku.
      :return: ``True``, pokud byl lock odstraněn; jinak ``False``.

   .. py:method:: delete_if_value_matches()

      Smaže libovolný klíč pouze tehdy, pokud jeho aktuální hodnota odpovídá ``expected_value``.

      Chrání job-routing ukazatele (``import_data_current_job_{user}``,
      ``IMPORT_DATA_ACTIVE_JOB_KEY``) před tím, aby terminální úklid jedné úlohy smazal ukazatel
      již přepsaný nově nastartovanou úlohou.

      :param connection: Redis spojení, přes které se klíč maže.
      :param key: Klíč ke smazání.
      :param expected_value: Hodnota, kterou musí klíč stále mít, aby ke smazání došlo.
      :return: ``True``, pokud byl klíč smazán; jinak ``False``.

   .. py:method:: schedule_import_routing_pointer_expirations()

      Přidá expiraci obou ukazatelů importní úlohy do Redis pipeline.

      :param pipeline: Redis pipeline, do níž se vloží příkazy expirace.
      :param user_id: Identifikátor uživatele, kterému importní úloha patří.
      :param ttl_seconds: Doba expirace ukazatelů v sekundách.

   .. py:method:: claim_awaiting_import()

      Atomicky ověří fázi, platnost validace i vlastnictví locku importní úlohy a v jediném
      volání ji převede z ``expected_phase`` do ``new_phase``, přičemž obnoví TTL locku.
      Sloučení kontroly a zápisu do jednoho Lua skriptu zabraňuje tomu, aby dva souběžné
      požadavky na start téhož importu prošly kontrolou fáze oba a naplánovaly stejnou úlohu dvakrát.

      :param connection: Redis spojení, přes které se operace provádí.
      :param job_id: Identifikátor importní úlohy.
      :param expected_phase: Fáze, ve které se úloha musí nacházet, aby byla nárokována.
      :param new_phase: Fáze, do které se úloha při úspěchu převede.
      :param ttl_seconds: Nová doba expirace globálního locku v sekundách.
      :return: Dvojice ``(claimed, lock_token)``; ``claimed`` je ``True`` při úspěchu, ``lock_token``
          je vlastnící token nebo ``None``, pokud úloha nebyla nárokována.

   .. py:method:: cancel_awaiting_import()

      Atomicky zruší dosud nespouštěný import, pokud stále vlastní jeho lock.

      :param connection: Redis spojení použité pro atomické spuštění Lua skriptu.
      :param job_id: Identifikátor rušené importní úlohy.
      :param job_user: Identifikátor vlastníka úlohy použitý pro nalezení uživatelského ukazatele.
      :param status_message: Překladový identifikátor stavu uložený po úspěšném zrušení.
      :return: ``True``, pokud byla úloha zrušena; jinak ``False``.

   .. py:method:: finalize_validation()

      Atomicky převede vlastníkem drženou validaci do čekání na schválení.

      :param connection: Redis spojení použité pro atomické spuštění Lua skriptu.
      :param job_id: Identifikátor finalizované importní úlohy.
      :param approval_ttl_seconds: Doba v sekundách, po kterou lock zůstane při čekání na schválení platný.
      :return: ``True``, pokud úloha stále vlastní lock a přechod proběhl; jinak ``False``.

   .. py:method:: prepare_models_for_redis()

      Převede všechny řádky Django-tables2 tabulky na slovníky pro uložení do Redis cache.

      Sloupce s ``exclude_from_export`` se vynechají. Sloupce náhledů (název obsahuje ``nahled``) se ukládají
      jako prázdný řetězec a jejich hodnota se vůbec nevyhodnocuje, protože by vyžadovala dotazy na soubory.

      :param table: Tabulka (django-tables2) se záznamy, jejichž model má vlastnost ``redis_snapshot_id``.
      :return: Slovník ``{redis_snapshot_id záznamu: data řádku}``.


.. py:class:: ClamdError

   Základní třída výjimek pro chyby clamd.


.. py:class:: ClamdResponseError

   Výjimka vyvolaná při neočekávané odpovědi od clamd.


.. py:class:: ClamdBufferTooLongError

   Výjimka vyvolaná při překročení délky bufferu nad StreamMaxLength v clamd.conf.


.. py:class:: ClamdConnectionError

   Výjimka vyvolaná při chybách komunikace s clamd.


.. py:class:: ClamdNetworkSocket

   Třída pro komunikaci s ClamAV démonem přes síťový socket.

   Tato třída poskytuje metody pro skenování souborů na viry
   pomocí ClamAV démona naslouchajícího na TCP portu.

   **Metody:**

   .. py:method:: __init__()

      Inicializace třídy.

      Hodnoty host, port a timeout se načítají z nastavení aplikace.

   .. py:method:: instream()

      Skenuje buffer na přítomnost virů.

      :param buff: Binární stream (``BytesIO``) se souborem určeným ke kontrole.
      :return: Slovník ve formátu ``{filename: (status, reason)}`` pro odpověď clamd.
      :raises ClamdBufferTooLongError: Pokud je stream větší než povolený limit clamd.
      :raises ClamdConnectionError: Při chybě komunikace se službou clamd.

   .. py:method:: _basic_command()

      Odešle jednoduchý příkaz do clamd a vrátí jeho odpověď.

      :param command: Název příkazu zasílaného do clamd démona (např. 'PING', 'VERSION').

      :return: Výstup funkce odpovídající implementované logice.

      :raises ClamdResponseError: Vyvolá se při splnění podmínky ``len(response) > 1``.

   .. py:method:: _init_socket()

      Inicializuje socketové připojení k clamd.

      Pouze pro interní použití.
      :raises ClamdConnectionError: Pokud se nelze připojit ke clamd.

   .. py:method:: _error_message()

      Formátuje chybovou zprávu pro selhání socketového připojení.
      :param exception: Zachycená síťová výjimka při navazování spojení.
      :return: Formátovaná chybová zpráva pro logování.

   .. py:method:: _send_command()

             Odešle command.

             Používá prefix 'n' a ukončovač nového řádku podle doporučení `man clamd`.

      :param cmd: Textový název, klíč nebo zpráva ``cmd`` používaná v rámci operace.
      :param args: Parametr ``args`` se předává do volání ``join()``, ovlivňuje větvení podmínek.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _recv_response()

      Přijme jednořádkovou odpověď od clamd.
      :return: Dekódovaný řádek odpovědi od clamd.
      :raises ClamdConnectionError: Při chybě čtení ze socketu.

   .. py:method:: _parse_response()

      Parsuje odpovědi pro příkazy SCAN, CONTSCAN, MULTISCAN a STREAM.
      :param msg: Textová odpověď vrácená službou clamd.
      :return: N-tice ``(path, virus, status)`` extrahovaná z odpovědi.
      :raises ClamdResponseError: Pokud odpověď nelze naparsovat.

   .. py:method:: _close_socket()

      Uzavře socketové připojení k clamd.


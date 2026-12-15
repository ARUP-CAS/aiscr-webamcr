CORE repository_connector
=========================

Modul repository_connector.

.. py:currentmodule:: core.repository_connector

Třídy
------

.. py:class:: FedoraValidationError

   Implementuje komponentu ``FedoraValidationError`` v rámci aplikace.


.. py:class:: FedoraError

   Implementuje komponentu ``FedoraError`` v rámci aplikace.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje FedoraError výjimku.

      :param url: URL Fedora serveru.
      :param message: Chybová zpráva.
      :param code: HTTP kód chyby.
      :param headers: HTTP hlavičky odpovědi.
      :param fedora_transaction: Aktivní transakce Fedora.


.. py:class:: FedoraUpdatedByAnotherTransactionError

   Implementuje komponentu ``FedoraUpdatedByAnotherTransactionError`` v rámci aplikace.


.. py:class:: FedoraBinaryFileAlreadyDeletedError

   Mazaný binární soubor ve Fedoře už neexistuje, typicky proto, že ho mezitím smazal souběžný požadavek.

   Vyvolá ji ``_send_request`` u požadavků na smazání binárního souboru, pokud Fedora odpoví
   chybou a následný ověřovací dotaz mimo transakci potvrdí, že zdroj vrací 404 nebo 410.


.. py:class:: IdentChangeFedoraError

   Implementuje komponentu ``IdentChangeFedoraError`` v rámci aplikace.


.. py:class:: FedoraNoResponseError

   Implementuje komponentu ``FedoraNoResponseError`` v rámci aplikace.


.. py:class:: RepositoryBinaryFile

   Implementuje komponentu ``RepositoryBinaryFile`` v rámci aplikace.

   **Metody:**

   .. py:method:: get_url_without_domain()

      Vrací url without domain.

      :param url: Parametr ``url`` se předává do volání ``join()``, pracuje se s atributy ``split``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``join()``.

   .. py:method:: url_without_domain()

      Vrací URL bez domény.

      :return: URL bez předsazené domény.

   .. py:method:: uuid()

      Vrátí UUID souboru.

      :return: UUID souboru.

   .. py:method:: _calculate_sha_512()

      Vypočítá SHA-512 hash souboru.

      :return: None

   .. py:method:: size_mb()

      Vrátí velikost v MB.

      :return: Velikost souboru v MB.

   .. py:method:: mime_type()

      Vrátí MIME type souboru.

      :return: MIME type nebo None.

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param url: Parametr ``url`` slouží jako vstup pro logiku funkce ``__init__``.
      :param content: Textový nebo strukturální vstup `content` používaný při sestavení nebo zpracování obsahu.
      :param filename: Parametr ``filename`` slouží jako vstup pro logiku funkce ``__init__``.


.. py:class:: FedoraRequestType

   Implementuje komponentu ``FedoraRequestType`` v rámci aplikace.


.. py:class:: FedoraRepositoryConnector

   Implementuje komponentu ``FedoraRepositoryConnector`` v rámci aplikace.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param record: Parametr ``record`` předává se do volání ``debug()``, pracuje se s atributy ``ident_cely``.
      :param transaction: Parametr ``transaction`` se předává do volání ``isinstance()``, ``FedoraTransaction()``, pracuje se s atributy ``uid``, ``main_record``, ``override_tombstone``, ovlivňuje větvení podmínek.
      :param skip_container_check: Parametr ``skip_container_check`` slouží jako vstup pro logiku funkce ``__init__``.

   .. py:method:: override_tombstone()

      Vrací hodnotu ``override_tombstone`` z navázané transakce; bez transakce ``False``.

      Jediným zdrojem pravdy je ``BaseFedoraTransaction.override_tombstone``; connector
      tuto vlastnost pouze čte. Důvod: ``run_data_import`` neinstanciuje connectory přímo
      (vznikají uvnitř signálů a ``ModelWithMetadata`` metod), ale transakci propaguje
      do všech volání, takže nastavením příznaku jen na transakci ovlivní všechny
      downstream connectory automaticky.

      :return: ``True``, pokud má navázaná transakce nastaveno ``override_tombstone=True``;
          v ostatních případech (včetně absence transakce) ``False``.

   .. py:method:: _get_model_name()

      Vrací model name.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _get_creator_rdf_data()

      Vrací rdf inset data.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _get_creator()

      Vrací creator.

      :param url: Parametr ``url`` se předává do volání ``_send_request()``.
      :return: Načtená data odpovídající zadaným vstupům.

      :param only_uri: Parametr ``only_uri`` ovlivňuje větvení podmínek.

   .. py:method:: _update_creator()

      Aktualizuje creator.

      :param request_type: Parametr ``request_type`` předává se do volání ``_get_request_url()``, ``_send_request()``.
      :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``_get_request_url()``.
      :param path: Relativní cesta distribuce nebo paradat pod kontejnerem souboru.
      :return: Textová reprezentace UID transakce.

   .. py:method:: get_base_url()

      Vrací base url.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: _get_request_url()

      Vrací request url.

      :param request_type: Parametr ``request_type`` předává se do volání ``error()``, ovlivňuje větvení podmínek.
      :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
      :param ident_cely: Parametr ``ident_cely`` ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param path: Relativní cesta pod kontejnerem souboru (např. ``ocr/alto-xml`` nebo
          ``paradata/ocr/alto-xml``). I u typů ``CREATE_*`` jde o cestu zakládaného zdroje, protože
          se distribuce zakládají PUTem přímo na cílovou URL.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _get_binary_file_container_url()

      Sestaví URL kontejneru binárního souboru ``{base}/record/{ident_cely}/file/{uuid}``.

      Jediné místo, odkud se odvozuje URL předávané do ``RepositoryBinaryFile`` a tím i hodnota
      ``Soubor.path`` (``url_without_domain``). Autorita (schéma, host, port) se bere vždy z nastavení
      přes ``get_base_url()``, nikdy z odpovědi Fedory.

      :param uuid: UUID binárního souboru ve Fedoře.
      :param ident_cely: Identifikátor záznamu, pod kterým soubor leží; bez zadání ``self.record.ident_cely``.
      :return: Absolutní URL kontejneru binárního souboru.

   .. py:method:: _create_binary_file_resource()

      Vytvoří ve Fedoře prázdný kontejner binárního souboru a vrátí jeho UUID a URL.

      UUID se převezme z URI, které vrátí Fedora; URL se pak sestaví přes
      ``_get_binary_file_container_url``, aby se ``Soubor.path`` shodoval s ostatními cestami
      (``get_binary_file``, ``update_binary_file``). Porovnává se jen cesta bez autority - jinou
      autoritu (např. Fedora za proxy) toleruje. Pokud Fedora vytvořila zdroj na jiné cestě,
      vyvolá ``FedoraError``, aby se do ``Soubor.path`` nezapsala neexistující cesta.

      :return: Dvojice ``(uuid, container_url)``.
      :raises FedoraError: Pokud se cesta vrácená Fedorou liší od sestavené cesty kontejneru.

   .. py:method:: check_container_deleted()

      Ověří container deleted.

      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``_send_request()``.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: check_container_deleted_or_not_exists()

      Ověří container deleted or not exists.

      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``debug()``, ``send_request()``.
      :param model_name: Název modelu používaný pro cílení operace.
      :param fedora_transaction: Transakce, kterou volající otevřel před kontrolou. Kontrola ji
          nepoužívá, jen ji připojí k ``FedoraNoResponseError``, aby ``handle_fedora_error``
          provedl rollback i ve Fedoře a přesměroval na záznam.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
      :raises FedoraNoResponseError: Pokud Fedora na některý z dotazů neodpoví (výpadek spojení,
              vypršení timeoutu).

   .. py:method:: _get_auth()

      Vrací auth.

      :param request_type: Parametr ``request_type`` ovlivňuje větvení podmínek.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _get_session()

      Vrací ``requests.Session`` odpovídající identitě, pod kterou se požadavek odesílá.

      Session nesmí být sdílená napříč identitami ani napříč vlákny; obojí řeší
      :func:`_get_fedora_session`, viz komentář u ``_thread_local``.

      :param request_type: Typ požadavku určující, zda se použije admin nebo běžný účet.
      :return: Session aktuálního vlákna pro danou identitu.

   .. py:method:: _is_resource_gone()

      Ověří mimo transakci, zda zdroj na ``url`` ve Fedoře už neexistuje.

      Chybová odpověď na smazání binárního souboru sama nerozliší, zda soubor mezitím smazal
      souběžný požadavek, nebo jde o skutečnou chybu (autentizace, konfigurace, výpadek); v hlášeném
      případě navíc přišla 403 z Tomcatu, ne odpověď Fedory. Proto se stav ověří samostatným GET
      bez hlavičky ``Atomic-ID`` (transakce už je v tu chvíli odvolaná).

      :param url: URL mazaného binárního souboru.
      :return: ``True``, pokud Fedora na zdroj vrátí 404 nebo 410; jinak ``False``, včetně
          selhání samotného dotazu.

   .. py:method:: _send_request()

      Odešle request.

      :param url: Parametr ``url`` se předává do volání ``post()``, ``get()``.
      :param request_type: Parametr ``request_type`` předává se do volání ``_get_auth()``, pracuje se s atributy ``value``, ovlivňuje větvení podmínek.
      :param headers: Textový nebo strukturální vstup `headers` používaný při sestavení nebo zpracování obsahu.
      :param data: Kolekce ``data`` zpracovávaná touto funkcí.
      :return: Textová reprezentace UID transakce.

      :raises FedoraUpdatedByAnotherTransactionError: Vyvolá se při splnění podmínky ``response.status_code == 409``.
      :raises FedoraBinaryFileAlreadyDeletedError: Vyvolá se, pokud smazání binárního souboru skončí
              chybou a ``_is_resource_gone`` potvrdí, že soubor už ve Fedoře není.
      :raises FedoraError: Vyvolá se při jiné chybové odpovědi Fedory.
      :raises FedoraNoResponseError: Vyvolá se, pokud se požadavek nepodaří odeslat
              nebo Fedora neodpoví v rámci timeoutu (``FEDORA_READ_TIMEOUT``, mimo transakci
              u GET ``FEDORA_GET_READ_TIMEOUT``, u obsahu souborů ``FEDORA_CONTENT_READ_TIMEOUT``).

   .. py:method:: _create_container()

      Vytvoří kontejner záznamu v ``/record`` a s ním i link v ``/model/{model}/member``.

      Při ``defer_link`` se link nezakládá; jeho chybění pak zjistí a poznačí ``_check_container``.

   .. py:method:: create_link()

      Vytvoří link. v aplikaci.

      :param ident_cely_proxy: Identifikátor ``ident_cely_proxy`` používaný pro dohledání cílového záznamu.

   .. py:method:: container_exists()

      Ověří existenci kontejneru v Fedora repositáři.

      :return: True pokud kontejner existuje, False pokud byl smazán.

   .. py:method:: _connect_deleted_container()

      Obnoví smazaný záznam změnou metadata v Fedoře z 'deleted' na 'restored'.

      :return: Textová reprezentace UID transakce.

   .. py:method:: link_exists()

      Ověří existenci odkazu na kontejner v repositáři.

      :return: True pokud odkaz existuje, False pokud byl smazán.
      :raises FedoraNoResponseError: Vyvolá se, pokud repozitář nevrátí odpověď.

   .. py:method:: _delete_stale_files()

      Odstraní z obnoveného kontejneru soubory, které v něm zůstaly po předchozím záznamu.

      Kontejner označený jako smazaný (smazání záznamu, přesun nálezu na jiný ident) si ponechává podkontejner
      ``file`` se soubory původního záznamu, zatímco v databázi už žádné nejsou. Nový záznam se stejným identem
      by je zdědil jako své. Každý potomek ``file`` se proto smaže (``DELETE``, tombstone se nepurguje; nové soubory
      dostávají nové UUID, takže na tombstone nenarazí). Podkontejner ``file`` zůstává prázdný. Původní obsah
      zůstává dostupný v dřívějších verzích záznamu (``fcr:versions``), protože ``record/<ident>`` je
      ``ArchivalGroup``. Chybějící podkontejner (404, 410) se přeskočí.

      :raises FedoraError: Pokud výpis podkontejneru ``file`` selže jinak než 404 nebo 410 (chyba spojení, 403, 5xx).
          Staré soubory by jinak zůstaly a nový záznam by je zdědil; Fedora transakce se tak vrátí zpět.

   .. py:method:: _check_container()

      Ověří kontejner záznamu: chybějící založí, smazaný obnoví a doplní chybějící link.

      Při ``defer_link`` se chybějící link nezakládá, jen se nastaví ``record.fedora_link_missing``;
      volající ho pak založí v samostatné transakci.

   .. py:method:: _create_binary_file_container()

      Vytvoří binary file container.

      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: _check_binary_file_container()

      Ověří binary file container.

      :return: Vrací výsledek ověření nebo validačního pravidla.

   .. py:method:: _generate_metadata()

      Vygeneruje metadata.

      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: get_metadata()

      Vrací metadata. v aplikaci.

      :param update: Časový údaj ``update`` použitý při filtrování nebo výpočtu.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: get_metadata_historicka()

      Metoda varacející konkrétní verzi metadat

      :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.

      :return: Vrací atribut objektu.

   .. py:method:: parse_historie()

      Zpracuje historie. v aplikaci.

      :param response_text: Číselná hodnota ``response_text`` použitá při výpočtu nebo transformaci.

      :return: Vrací proměnná ``result`` - list dictů: {"datetime": datetime, "timestamp": str}

   .. py:method:: get_historie_metadat()

      Metoda k získání info o verzích metadat

      :return: Vrací proměnná ``result``.

   .. py:method:: get_historie_file()

      Metoda k získání info o verzích souborů

      :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.

      :return: Vrací proměnná ``result``.

   .. py:method:: save_metadata()

      Uloží metadata. v aplikaci.

      :param update: Časový údaj ``update`` použitý při filtrování nebo výpočtu.

      :raises FedoraNoResponseError: Vyvolá se při splnění podmínky ``result is None``.

   .. py:method:: save_binary_file()

      Uloží binary file.

      :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``RepositoryBinaryFile()``.
      :param content_type: Parametr ``content_type`` slouží jako vstup pro logiku funkce ``save_binary_file``.
      :param file: Soubor nebo cesta k souboru používaná při operaci.
      :param save_thumbs: Parametr ``save_thumbs`` ovlivňuje větvení podmínek.
      :return: Textová reprezentace UID transakce.

   .. py:method:: __generate_thumb()

      Vygeneruje thumb. v aplikaci.

      :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``__generate_thumb_from_icon()``, pracuje se s atributy ``lower``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param file_content: Parametr ``file_content`` se předává do volání ``convert_from_bytes()``, ``__generate_thumb_from_icon()``, pracuje se s atributy ``getvalue``, vstupuje do návratové hodnoty.
      :param large: Parametr ``large`` se předává do volání ``debug()``, ``resize_image()``, vstupuje do návratové hodnoty.

      :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``thumbnail``, výsledek volání ``__generate_thumb_from_icon()``.

   .. py:method:: save_thumbs()

      Uloží thumbs. v aplikaci.

      Vrací přehled skutečně zapsaných náhledů, aby volající mohl doplnit historii souboru
      (``DIST01``/``DIST11``) až po jeho uložení do databáze. Historii nelze zapsat zde:
      při vkládání souboru se náhledy generují dřív, než vůbec vznikne řádek ``Soubor``.

      :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``__generate_thumb()``, pracuje se s atributy ``rfind``.
      :param file: Soubor nebo cesta k souboru používaná při operaci.
      :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
      :param update: Časový údaj ``update`` použitý při filtrování nebo výpočtu.
      :param ident_cely_old: Identifikátor ``ident_cely_old`` používaný pro dohledání cílového záznamu.
      :param source_thumbs: Volitelný slovník ``{True: bytes|None, False: bytes|None}`` s již existujícím
          obsahem náhledů (velký/malý). Pokud je pro danou velikost k dispozici, náhled se nahraje přímo
          místo přegenerování z ``file`` (např. při migraci souboru na nový identifikátor).
      :return: Seznam dvojic ``(nazev_nahledu, aktualizace)``; ``aktualizace`` je ``True``,
          pokud šlo o přepis existujícího náhledu. Náhledy, které se nepodařilo vygenerovat,
          v seznamu nejsou.

   .. py:method:: migrate_binary_file()

      Migruje binární soubor do Fedora repositáře a vrátí wrapper se metadaty.

      Do historie souboru (``DIST01``) se zapíší jen náhledy, které se zde nově vygenerovaly.
      Náhledy zkopírované ze starého umístění při změně identifikátoru záznamu jsou přesunem
      a svou historii už mají.

      Při změně identifikátoru záznamu se do nového kontejneru souboru zkopírují i alternativní
      distribuce a paradata (``_collect_file_children``); jinak by zanikly se starým kontejnerem,
      přestože historie souboru je dál nabízí ke stažení. Historie se přitom nemění.

      :param soubor: Objekt `Soubor` k migraci s atributy ``pk`` a ``repository_uuid``.
      :param include_content: Pokud True, migruje i binární obsah souboru.
      :param check_if_exists: Pokud True, ověří existenci souboru v repositáři.
      :param ident_cely_old: Starý identifikátor pro mapování při změně identifikátoru záznamu.
      :return: Objekt `RepositoryBinaryFile` nebo None, pokud migrace selhala.

   .. py:method:: get_binary_file()

      Vrací binary file.

      :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
      :param ident_cely_old: Identifikátor ``ident_cely_old`` používaný pro dohledání cílového záznamu.
      :param thumb_small: Parametr ``thumb_small`` se předává do volání ``debug()``, ovlivňuje větvení podmínek.
      :param thumb_large: Parametr ``thumb_large`` se předává do volání ``debug()``, ovlivňuje větvení podmínek.
      :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: update_binary_file()

      Aktualizuje binary file.

      :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``RepositoryBinaryFile()``.
      :param content_type: Parametr ``content_type`` slouží jako vstup pro logiku funkce ``update_binary_file``.
      :param file: Soubor nebo cesta k souboru používaná při operaci.
      :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
      :param save_thumbs: Parametr ``save_thumbs`` předává se do volání ``debug()``, ovlivňuje větvení podmínek.
      :return: Textová reprezentace UID transakce.

   .. py:method:: _normalize_distribution_name()

      Ověří a normalizuje název distribuce použitý jako cesta kontejneru ve Fedoře.

      Pravidla jsou sdílená s validační fází importu (``core.distribution_names``), aby mapper
      i connector odmítly stejné hodnoty: vyhrazené názvy a segmenty, které by umožnily
      opustit kontejner souboru (``.``, ``..``, prázdný segment).

      :param distribution: Název distribuce z importu, např. ``ocr/alto-xml``.
      :param allow_orig: Pokud ``True``, je povolen název ``orig`` – používá se pro paradata,
          která lze připojit i k původní distribuci souboru.
      :return: Normalizovaný název bez okrajových lomítek a bílých znaků.
      :raises FedoraValidationError: Pokud je název prázdný, obsahuje nepovolený segment
          nebo je vyhrazený.

   .. py:method:: _ensure_child_containers()

      Zajistí existenci mezilehlých kontejnerů na cestě k distribuci nebo paradatům.

      Pro cestu ``ocr/alto-xml`` vznikne v případě potřeby kontejner ``ocr``; pro paradata
      i kontejner ``paradata``. Existence se nespoléhá na chování konkrétní verze Fedory,
      každý mezilehlý segment se ověří a případně založí explicitně. Za chybějící se považuje
      i kontejner se stavem 410 (tombstone po dřívějším smazání). Kontejner se zakládá PUTem
      přímo na jeho URL s hlavičkou ``Overwrite-Tombstone`` — tu Fedora respektuje jen u PUT;
      POST se Slugem by tombstone nepřepsal a kontejner by vznikl pod vygenerovaným názvem.

      :param uuid: UUID kontejneru souboru, pod kterým distribuce leží.
      :param path: Relativní cesta distribuce (poslední segment je binární obsah, nezakládá se zde).
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.

   .. py:method:: _file_child_write_payload()

      Připraví obsah a hlavičky pro zápis binárního obsahu distribuce nebo paradat.

      Sdílí ho ``_save_file_child`` i ``_update_file_child``, aby se hlavičky zápisu nemohly
      rozejít. Obsah se vždy ukládá jako binární zdroj (``Link: ldp:NonRDFSource``) a nese
      SHA-512 digest, podle kterého Fedora ověří, že dorazil celý.

      :param file: Ukládaný binární obsah; čte se od začátku.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param overwrite_tombstone: Pokud ``True``, přidá hlavičku ``Overwrite-Tombstone``.
      :return: Dvojice ``(data, headers)`` pro PUT do Fedory.

   .. py:method:: _save_file_child()

      Vytvoří nový binární kontejner pod kontejnerem souboru (distribuce nebo paradata).

      Obsah se vždy ukládá jako binární zdroj (``ldp:NonRDFSource``): bez hlavičky ``Link`` by
      Fedora obsah v RDF serializaci (např. paradata v ``application/ld+json``) rozparsovala
      jako RDF zdroj, který nemá ``fcr:metadata`` a nevrací původní bajty.

      Cílová URL je plně určena vstupem (uuid souboru a název distribuce), takže po dřívějším
      smazání téže distribuce na ní zůstává tombstone. Obsah se proto zakládá PUTem přímo na
      tuto URL s hlavičkou ``Overwrite-Tombstone`` (zadání #3527): Fedora ji respektuje jen
      u PUT, kdežto POST se Slugem kolidujícím s tombstonem uloží obsah pod vygenerovaný název
      a cílová cesta zůstane tombstonem. Hlavička se posílá bezpodmínečně, protože INSERT probíhá
      v samostatném importním běhu, do kterého se příznak ``override_tombstone`` mazací
      transakce nedostane.

      :param uuid: UUID kontejneru souboru.
      :param path: Relativní cesta pod kontejnerem souboru, např. ``ocr/alto-xml``.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param file: Binární obsah k uložení.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad uloženým obsahem s URL vzniklého kontejneru.

   .. py:method:: _update_file_child()

      Přepíše obsah existujícího kontejneru distribuce nebo paradat.

      PUT na živý zdroj zakládá ve Fedoře novou verzi obsahu, takže historie zůstane dostupná
      stejně jako u ``update_binary_file``.

      :param uuid: UUID kontejneru souboru.
      :param path: Relativní cesta pod kontejnerem souboru.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param file: Nový binární obsah.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :param overwrite_tombstone: Pokud ``True``, přidá hlavičku ``Overwrite-Tombstone``. Používá se
          pro paradata, u kterých se nevede historie, takže nelze rozlišit aktualizaci živého zdroje
          od opětovného nahrání na URL po dřívějším smazání, kde zůstal tombstone.
      :return: Wrapper nad uloženým obsahem s URL kontejneru.

   .. py:method:: _delete_file_child()

      Smaže kontejner distribuce nebo paradat.

      Tombstone se záměrně neodstraňuje: případné opětovné nahrání téže distribuce jej přepíše
      hlavičkou ``Overwrite-Tombstone`` v ``_save_file_child``.

      :param uuid: UUID kontejneru souboru.
      :param path: Relativní cesta pod kontejnerem souboru.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.

   .. py:method:: _get_file_child()

      Načte obsah kontejneru distribuce nebo paradat.

      :param uuid: UUID kontejneru souboru.
      :param path: Relativní cesta pod kontejnerem souboru.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad načteným obsahem s vyplněným ``content_type`` (MIME typ uložený ve Fedoře),
          nebo ``None``, pokud kontejner neexistuje.

   .. py:method:: _filename_from_content_disposition()

      Vrátí název souboru z hlavičky ``Content-Disposition`` odpovědi Fedory.

      Fedora hlavičku sestavuje z uloženého ``ebucore:filename``, tedy z názvu zapsaného při
      uložení nebo přejmenování obsahu. Název zapisujeme jako UTF-8, ``requests`` ale hlavičky
      dekóduje jako latin-1, proto se diakritika převede zpět; nejde-li to, vrátí se název beze změny.

      :param headers: Hlavičky odpovědi.
      :return: Uložený název souboru, nebo ``None``, pokud ho hlavička nenese.

   .. py:method:: save_distribution()

      Uloží novou alternativní distribuci souboru do kontejneru ``file/{uuid}/{distribution}``.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, např. ``ocr/alto-xml``.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param file: Binární obsah distribuce.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad uloženým obsahem.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: update_distribution()

      Přepíše obsah existující alternativní distribuce souboru.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, např. ``ocr/alto-xml``.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param file: Nový binární obsah distribuce.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad uloženým obsahem.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: delete_distribution()

      Smaže alternativní distribuci souboru včetně jejích paradat.

      Paradata leží mimo kontejner distribuce (``paradata/{distribuce}``), takže je smazání
      distribuce samo neodstraní; bez distribuce ale nesmí zůstat. Maže se jen tehdy, když
      paradata existují — DELETE neexistujícího zdroje by odvolal celou Fedora transakci.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, např. ``ocr/alto-xml``.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
      :raises FedoraNoResponseError: Pokud repozitář na dotaz na existenci paradat neodpoví.

   .. py:method:: get_distribution()

      Načte obsah alternativní distribuce souboru.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, např. ``ocr/alto-xml``.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad načteným obsahem, nebo ``None``, pokud distribuce neexistuje.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: distribution_exists()

      Zjistí, zda ve Fedoře existuje kontejner dané distribuce souboru.

      Dotazuje se na ``fcr:metadata`` distribuce, aby se nepřenášel binární obsah. Smazaná
      distribuce vrací ``410`` (tombstone) a považuje se za neexistující – stejně jako ``404``.
      Na rozdíl od zápisových metod je povolen i název ``orig`` a náhledy, protože jde
      o čistě čtecí dotaz, kterým se lze ptát na libovolný kontejner souboru.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, např. ``ocr/alto-xml``.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: ``True``, pokud kontejner existuje, jinak ``False``.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví – existenci nelze určit a volající
          se nesmí spolehnout na domnělou neexistenci.

   .. py:method:: _container_exists()

      Zjistí, zda ve Fedoře existuje kontejner na zadané cestě pod souborem.

      Cestu už nevaliduje — volající ji buď ověřil, nebo si ji sám sestavil (paradata).
      Díky tomu neprochází vnitřně skládaná cesta ``paradata/{distribuce}`` kontrolou
      vyhrazených názvů, která by ji odmítla, přestože ji vytvořil sám connector.

      :param uuid: UUID kontejneru souboru.
      :param path: Relativní cesta pod kontejnerem souboru.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: ``True``, pokud kontejner existuje, jinak ``False``.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: get_historie_distribution()

      Vrátí verze kontejneru distribuce z ``fcr:versions``.

      Používá se pro doplnění historie u náhledů vzniklých dřív, než se pro ně historie
      zapisovala; z časů verzí lze rekonstruovat první nahrání i následné aktualizace.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, např. ``thumb``.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Seznam slovníků ``{"datetime": …, "timestamp": …}`` seřazený tak, jak jej vrátila
          Fedora; prázdný seznam, pokud kontejner neexistuje nebo verze nemá.

   .. py:method:: paradata_exists()

      Zjistí, zda ve Fedoře existují paradata dané distribuce.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, ke které paradata patří.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: ``True``, pokud kontejner paradat existuje, jinak ``False``.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: has_paradata()

      Zjistí, zda má soubor ve Fedoře kontejner ``paradata`` pro paradata libovolné distribuce.

      Slouží jako levné předběžné ověření pro tabulku souborů: naprostá většina souborů paradata
      nemá, takže jedním dotazem odpadne ověřování každé distribuce zvlášť přes ``paradata_exists``.

      Na rozdíl od ``_container_exists`` se dotazuje přímo na URL kontejneru: ``paradata`` je RDF
      kontejner, nikoli binární obsah, takže ``fcr:metadata`` nemá a Fedora by vrátila ``404``.

      :param uuid: UUID kontejneru souboru.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: ``True``, pokud kontejner ``paradata`` existuje, jinak ``False``.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: find_distribution_path_conflict()

      Najde ve Fedoře zdroj, který by znemožnil založit distribuci na zadané cestě.

      Kontrola dávky (``find_distribution_prefix_collisions``) porovnává jen názvy jednoho CSV;
      tato metoda doplňuje stav, který už ve Fedoře je. Viz ``_find_path_conflict``.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název zakládané distribuce, např. ``ocr/alto-xml``.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Cesta konfliktního zdroje pod souborem, nebo ``None``, pokud konflikt není.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: find_paradata_path_conflict()

      Najde ve Fedoře zdroj, který by znemožnil založit paradata dané distribuce.

      Kontejner ``paradata`` sám je kontejnerem záměrně, takže se jako konflikt nehodnotí.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, ke které paradata patří.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Cesta konfliktního zdroje pod souborem, nebo ``None``, pokud konflikt není.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: _find_path_conflict()

      Najde zdroj, kvůli kterému by zápis binárního obsahu na cestu ve Fedoře selhal.

      Konflikt nastane ve dvou případech: některý nadřazený segment cesty už je binárním
      obsahem (např. ``thumb`` při zakládání ``thumb/x``), takže pod ním nelze založit kontejner,
      nebo na samotné cestě už je kontejner s potomky (např. ``ocr`` při existujícím
      ``ocr/alto-xml``), který nelze přepsat binárním obsahem. Binární obsah se pozná podle
      ``fcr:metadata``, které mají jen binární zdroje; obsah se tak nestahuje.

      Volá se jen pro INSERT po ověření, že cesta sama binárním obsahem není. Tombstone (410)
      konfliktem není, zápis jej přepíše hlavičkou ``Overwrite-Tombstone``.

      :param uuid: UUID kontejneru souboru.
      :param path: Relativní cesta zakládaného binárního obsahu pod kontejnerem souboru.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :param skip_segments: Počet úvodních segmentů, které jsou kontejnerem záměrně (``paradata``).
      :return: Cesta konfliktního zdroje, nebo ``None``, pokud konflikt není.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: _get_paradata_path()

      Sestaví cestu paradat pro zadanou distribuci.

      Paradata lze připojit i k původní distribuci ``orig``, proto je tento název na rozdíl
      od alternativních distribucí povolen.

      :param distribution: Název distribuce, ke které paradata patří.
      :return: Relativní cesta ``paradata/{distribution}`` pod kontejnerem souboru.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: save_paradata()

      Uloží paradata distribuce do kontejneru ``file/{uuid}/paradata/{distribution}``.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, ke které paradata patří.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param file: Binární obsah paradat.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad uloženým obsahem.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: update_paradata()

      Přepíše obsah existujících paradat distribuce.

      Zápis se posílá s hlavičkou ``Overwrite-Tombstone``: paradata nemají vlastní historii ani
      databázový záznam, takže nelze ověřit, zda cílová URL patří živému zdroji, nebo zda na ní
      po dřívějším smazání paradat zůstal tombstone, který by PUT odmítl stavem 410.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, ke které paradata patří.
      :param file_name: Název souboru zapsaný do ``Content-Disposition``.
      :param content_type: MIME typ ukládaného obsahu.
      :param file: Nový binární obsah paradat.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad uloženým obsahem.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: delete_paradata()

      Smaže paradata distribuce.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, ke které paradata patří.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: get_paradata()

      Načte obsah paradat distribuce.

      :param uuid: UUID kontejneru souboru.
      :param distribution: Název distribuce, ke které paradata patří.
      :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
      :return: Wrapper nad načteným obsahem, nebo ``None``, pokud paradata neexistují.
      :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.

   .. py:method:: update_file_name()

      Přejmenuje soubor ve Fedoře – upraví ``ebucore:filename`` u souboru i všech jeho potomků.

      Potomci (distribuce a paradata jako náhledy) se zjišťují dynamicky čtením ``ldp:contains``
      kontejneru souboru, protože jejich skutečné zastoupení nelze předem předvídat. U každého
      potomka se v hodnotě ``ebucore:filename`` nahradí podřetězec odpovídající starému názvu bez
      přípony za nový, takže se zachová případná odlišná přípona či dekorace potomka.

      :param soubor: Přejmenovávaný soubor s atributem ``repository_uuid``.
      :param old_nazev: Původní název souboru (včetně přípony).
      :param new_nazev: Nový název souboru (včetně přípony).

      :raises FedoraError: Vyvolá se, pokud soubor nemá ``repository_uuid``, kontejner není
              dostupný, byla překročena maximální hloubka rekurze, nebo se nepřejmenoval ani jeden
              potomek – aby se DB transakce rollbackla a nerozešla se s Fedorou.

   .. py:method:: _rename_filenames_in_container()

      Rekurzivně projde kontejner a přejmenuje ``ebucore:filename`` u všech binárních potomků.

      Potomci se zjišťují dynamicky z ``ldp:contains``. Pokud potomek není binární soubor (nemá
      ``fcr:metadata``), zanoří se do něj jako do kontejneru – tím se pokryjí i vnořené distribuce
      a paradata (např. ``file/{soubor}/paradata/{child}``), jejichž zastoupení nelze předvídat.
      Stejný průchod používá ``_collect_file_children``; změnu protokolu je třeba promítnout do obou.

      :param container_url: URL kontejneru, jehož potomci se procházejí.
      :param old_base: Původní název souboru bez přípony.
      :param new_base: Nový název souboru bez přípony.
      :param depth: Aktuální hloubka rekurze.
      :return: Počet úspěšně odeslaných PATCH úprav ``ebucore:filename`` v celém podstromu.

   .. py:method:: _collect_file_children()

      Načte alternativní distribuce a paradata souboru, aby je šlo zkopírovat jinam.

      Potomci se zjišťují stejně jako v ``_rename_filenames_in_container``: z ``ldp:contains``
      kontejneru a podle ``fcr:metadata`` (404 znamená kontejner, do kterého se zanoří). Kontejnery
      vznikající při importu souboru (``orig``, ``thumb``, ``thumb-large``) se vynechají, protože
      je ``migrate_binary_file`` kopíruje sám. Volá se na netransakčním spojení, protože starý
      kontejner už transakce změny identifikátoru smazala.

      :param uuid: UUID kontejneru souboru na starém umístění.
      :param ident_cely: Identifikátor záznamu, pod kterým soubor leží (starý identifikátor).
      :param container_url: URL právě procházeného kontejneru; ``None`` znamená kontejner souboru.
      :param depth: Aktuální hloubka rekurze.
      :return: Seznam čtveřic ``(relativni_cesta, nazev_souboru, mime_typ, obsah)`` binárních potomků.
      :raises FedoraError: Pokud kontejner nebo metadata potomka nejsou dostupné, nebo byla překročena
          maximální hloubka rekurze — aby změna identifikátoru neproběhla se ztrátou dat.

   .. py:method:: _parse_ldp_children()

      Vyparsuje URL potomků (``ldp:contains``) z n-triples reprezentace kontejneru.

      :param ntriples_text: Text odpovědi ve formátu n-triples.
      :return: Seznam URL potomků.

   .. py:method:: _rename_child_filename()

      Upraví ``ebucore:filename`` binárního potomka, pokud jeho hodnota obsahuje starý název.

      :param child_url: URL potomka.
      :param old_base: Původní název souboru bez přípony.
      :param new_base: Nový název souboru bez přípony.
      :return: Dvojice ``(is_binary, patch_count)`` – ``is_binary`` je ``True`` pro binární soubor
          (má ``fcr:metadata``), ``False`` pro kontejner (volající se do něj má zanořit);
          ``patch_count`` je počet odeslaných úprav ``ebucore:filename``.

   .. py:method:: delete_binary_file()

      Odstraní binary file.

      :param soubor: Parametr ``soubor`` se předává do volání ``debug()``, ``_get_request_url()``, pracuje se s atributy ``repository_uuid``, ``pk``, ovlivňuje větvení podmínek.

   .. py:method:: delete_binary_file_completely()

      Odstraní binary file completely.

      :param soubor: Parametr ``soubor`` se předává do volání ``debug()``, ``_get_request_url()``, pracuje se s atributy ``repository_uuid``.

   .. py:method:: delete_container()

      Odstraní container. v aplikaci.

      :param delete_tombstone: Pokud ``True``, smaže i tombstone záznamu.
      :param delete_link: Pokud ``True``, odstraní také link kontejner v ``/model/<typ>/member/`` i jeho tombstone.

   .. py:method:: _delete_link()

      Odstraní link.

      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``_get_request_url()``.
      :return: Vrací výsledek operace odstranění.

   .. py:method:: record_deletion()

      Označí záznam jako smazaný v Fedoře přidáním 'deleted' markeru.

      Pokud má navázaná transakce ``override_tombstone == True`` (čte se přes
      ``self.override_tombstone``), přidá k POST požadavku, který vytváří proxy
      ``/model/deleted/member/<ident_cely>``, hlavičku ``Overwrite-Tombstone: true``.
      Cyklus INSERT → DELETE → INSERT → DELETE totiž zanechá na této URL tombstone,
      který by jinak druhý DELETE tiše rozbil; hlavička dovolí Fedoře tombstone
      při opětovném vytvoření proxy přepsat.

   .. py:method:: add_replaces_triple()

      Přidá trojici ``dcterms:replaces`` do záznamu nového identifikátoru.

      :param ident_cely_old: Starý identifikátor, na který má nový záznam odkazovat.
      :param ident_cely_new: Nový identifikátor; pokud není zadán, použije se ``self.record.ident_cely``.

   .. py:method:: record_ident_change()

      Přejmenuje kontejner v Fedoře na základě změny identifikátoru záznamu.

      :param ident_cely_old: Starý identifikátor ``ident_cely``; používá se k dohledání původního kontejneru.
      :param delete_container: Pokud True, smaže původní kontejner po přejmenování.
      :raises IdentChangeFedoraError: Vyvolá se, pokud staný identifikátor není zadán nebo se rovná novému.


.. py:class:: FedoraTransactionQueueClosedError

   Implementuje komponentu ``FedoraTransactionQueueClosedError`` v rámci aplikace.


.. py:class:: FedoraTransactionNoIDError

   Implementuje komponentu ``FedoraTransactionNoIDError`` v rámci aplikace.


.. py:class:: FedoraTransactionCommitFailedError

   Selhání commitu (nebo rollbacku) Fedora transakce – chybová odpověď, výpadek spojení nebo vypršení timeoutu.

   Dědí z ``FedoraError``, aby ji zachytily ``handle_fedora_error``, ``ErrorMiddleware`` i obsluhy v API
   a selhání prošlo společnou cestou s rollbackem transakce a uvolněním zámku záznamu (#4473).

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku selhání commitu transakce.

      :param message: Chybová zpráva (text odpovědi Fedory nebo popis výjimky spojení).
      :param url: URL transakce ve Fedoře.
      :param code: HTTP kód odpovědi, pokud Fedora odpověděla.
      :param headers: HTTP hlavičky odpovědi.
      :param fedora_transaction: Transakce, jejíž commit selhal; používá se pro záložní rollback.


.. py:class:: FedoraTransactionUnsupportedOperationError

   Implementuje komponentu ``FedoraTransactionUnsupportedOperationError`` v rámci aplikace.


.. py:class:: FedoraTransactionOperation

   Implementuje komponentu ``FedoraTransactionOperation`` v rámci aplikace.


.. py:class:: FedoraTransactionPostCommitTasks

   Implementuje komponentu ``FedoraTransactionPostCommitTasks`` v rámci aplikace.


.. py:class:: FedoraTransactionResult

   Implementuje komponentu ``FedoraTransactionResult`` v rámci aplikace.


.. py:class:: FedoraTransactionStatus

   Implementuje komponentu ``FedoraTransactionStatus`` v rámci aplikace.


.. py:class:: BaseFedoraTransaction

   Abstraktní základní třída pro Fedora transakce.

   Definuje společné rozhraní pro všechny typy Fedora transakcí.
   Podtřídy implementují konkrétní chování pro skutečné, testovací (dry-run)
   a mazací transakce.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

   .. py:method:: mark_transaction_as_closed()

      Označí transakci jako uzavřenou. Výchozí implementace neprovádí žádnou akci.

   .. py:method:: rollback_transaction()

      Provede rollback transakce. Výchozí implementace neprovádí žádnou akci.


.. py:class:: DryRunFedoraTransaction

   Testovací (dry-run) Fedora transakce, která nevytváří skutečnou transakci v repozitáři.

   Používá se při importu dat, kdy se zápisy do Fedory provádí až samostatném kroku,
   aby nedocházelo k duplicitním úpravám jednotlivých kontejnerů.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

   .. py:method:: add_updated_ident_cely()

      Přidá identifikátor záznamu do množiny dotčených záznamů.

      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``add()``.


.. py:class:: FedoraTransaction

   Třída pro správu transakcí ve Fedora repozitáři.

   Zapouzdřuje vytvoření, commit a rollback transakce v Fedora repozitáři.
   Při inicializaci vytváří novou transakci ve Fedoře (pokud není předáno
   existující uid). Výsledek transakce se ukládá do Redis pro zobrazení uživateli.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param main_record: Parametr ``main_record`` slouží jako vstup pro logiku funkce ``__init__``. Hlavní záznam (ModelWithMetadata), ke kterému se transakce váže.
      :param transaction_user: Uživatel nebo osoba ``transaction_user``, v jejímž kontextu se operace provádí.
      :param success_message: Parametr ``success_message`` slouží jako vstup pro logiku funkce ``__init__``. Zpráva zobrazená při úspěšném dokončení.
      :param error_message: Parametr ``error_message`` slouží jako vstup pro logiku funkce ``__init__``. Zpráva zobrazená při chybě.
      :param uid: Identifikátor `uid` používaný pro dohledání cílového záznamu. Existující UID transakce; pokud není zadáno, vytvoří se nová transakce.
      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``__init__``. HTTP request pro předání kontextu.
      :param suppress_message: Pokud ``True``, výsledek transakce se neukládá do Redis.
      :param redirect_on_error: Pokud ``True``, při chybě se použije přesměrování.
      :param redirect_url: URL pro přesměrování při chybě transakce.
      :raises FedoraTransactionNoIDError: Pokud se nepodaří vytvořit transakci nebo získat její UID.

   .. py:method:: __str__()

      Vrací textovou reprezentaci objektu.

      :return: Textová reprezentace UID transakce.

   .. py:method:: get_transaction_redis_key()

      Vrací transaction redis key.

      :param ident_cely: Parametr ``ident_cely`` vstupuje do návratové hodnoty.
      :param transaction_user_id: Identifikátor objektu ``transaction_user``.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: _transaction_redis_key()

      Vrací klíč transakce v Redis pro cachování stavu.

      :return: Klíč ve formátu 'fedora-transaction-result-{ident}-{user_id}'.

   .. py:method:: status()

      Vrací aktuální stav transakce.

      :return: Stav transakce (běžící, dokončená, chyba).

   .. py:method:: _save_transaction_result_to_redis()

      Uloží transaction result to redis.

      :param result: Výsledek transakce určený k uložení do Redis.
      :return: Textová reprezentace UID transakce.

   .. py:method:: _send_transaction_request()

      Odešle požadavek na commit nebo rollback transakce do Fedory.

      :param operation: Parametr ``operation`` se předává do volání ``FedoraTransactionUnsupportedOperationError()``, ovlivňuje větvení podmínek.
      :return: Textová reprezentace UID transakce.

      :raises FedoraTransactionUnsupportedOperationError: Vyvolá se při splnění podmínky ``operation == FedoraTransactionOperation.ROLLBACK``.
      :raises FedoraTransactionCommitFailedError: Vyvolá se při splnění podmínky ``not str(response.status_code).startswith('2')``;
              nebo pokud Fedora na požadavek neodpoví (výpadek spojení, vypršení timeoutu).

   .. py:method:: rollback_transaction()

      Provede rollback transakce ve Fedora repozitáři, pokud transakce ještě nebyla zrušena.

   .. py:method:: mark_transaction_as_closed()

      Uzavře transakci: provede commit, spustí post-commit úlohy a případně aktualizaci digiarchívu.

   .. py:method:: _perform_post_commit_tasks()

      Provede úlohy naplánované po commitu transakce (např. vytvoření linků) v nové transakci.

   .. py:method:: __create_transaction()

      Vytvoří novou transakci ve Fedoře.

      :raises FedoraTransactionNoIDError: Vyvolá se při splnění podmínky ``not str(response.status_code).startswith('2')``; nebo při splnění podmínky ``match``.

   .. py:method:: call_digiarchiv_update()

      Spustí asynchronní aktualizaci DigiArchivu přes Celery task.

      Kontroluje duplicitní úlohy (již naplánovaná nebo běžící) a spouští jen pokud není aktivní.


.. py:class:: FedoraDeletionOnlyTransaction

   Fedora transakce určená pouze pro mazání záznamů při importu dat.

   Na rozdíl od běžné FedoraTransaction sbírá identifikátory dotčených záznamů, které jsou navázané
   na mazaný záznam a musejí být aktualizovány v následujícím kroku,
   podobně jako DryRunFedoraTransaction.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

   .. py:method:: add_updated_ident_cely()

      Přidá identifikátor záznamu do množiny dotčených záznamů.

      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``add()``.


Funkce
------

.. py:function:: _build_fedora_adapter()

   Sestaví ``HTTPAdapter`` se sdíleným connection poolem pro Fedora repozitář.

   HTTP keep-alive a sdružený pool socketů zásadně sníží počet otevíraných TCP
   spojení (a tedy i tlak na efemerální porty pod paralelní zátěží). Adapter
   se proto **sdílí napříč vlákny** – ``urllib3.PoolManager`` pod ním je
   thread-safe a pool zůstane jeden pro celý proces. Kdyby si každé vlákno
   stavělo vlastní adapter, násobil by se i pool a smysl sdružování socketů
   by se ztratil.

   :return: Nakonfigurovaná ``HTTPAdapter`` instance.

.. py:function:: _build_fedora_session()

   Sestaví ``requests.Session`` napojenou na sdílený connection pool.

   Požadavky přes tuto session posílá dispečer s ``verify=False`` záměrně: Fedora běží v interní
   síti a na produkci se volá přes HTTP (viz ``docs/source/02_instalace_nasazeni/fedora_repository.rst``).

   :return: Nakonfigurovaná ``requests.Session`` instance.

.. py:function:: _get_fedora_session(*, admin)

   Vrátí Fedora session pro aktuální vlákno a zadanou identitu.

   Session se **nesmí** sdílet napříč identitami, jinak by cookie
   ``JSESSIONID`` přenesla do admin požadavku subjekt přihlášený jako
   ``FEDORA_USER``. Mazání tombstone (viz ``_delete_link``) pak skončí na
   HTTP 403, protože role ``fedoraUser`` na něj nemá právo. Každá dvojice
   (vlákno, identita) má proto vlastní session; connection pool je společný.

   :param admin: ``True`` pro identitu ``FEDORA_ADMIN_USER``, jinak ``FEDORA_USER``.
   :return: Session příslušná aktuálnímu vláknu a identitě.

.. py:function:: _get_fedora_timeout(content, read_only)

   Vrátí timeout ``(connect, read)`` pro požadavek do Fedory.

   :param content: ``True`` pro přenos obsahu binárního souboru nebo commit transakce,
       kde se použije ``FEDORA_CONTENT_READ_TIMEOUT``.
   :param read_only: ``True`` pro GET mimo transakci (čtení pro zobrazení nebo stažení),
       kde se použije kratší ``FEDORA_GET_READ_TIMEOUT``. Jinak platí ``FEDORA_READ_TIMEOUT``.
   :return: Dvojice ``(connect, read)`` v sekundách pro parametr ``timeout`` knihovny ``requests``.

.. py:function:: defer_digiarchiv_update()

   Odloží aktualizaci DigiArchivu z commitů Fedora transakcí v bloku a po bloku ji spustí jednou.

   Commit se změnou (``FedoraTransaction.mark_transaction_as_closed``) v bloku jen zaznamená, že se něco
   změnilo, místo aby při každém commitu kontroloval fronty Celery a spouštěl aktualizaci. Používá ho
   import dat, který provádí tisíce commitů.

   Selhání spuštění aktualizace po bloku (např. nedostupný broker Celery) se jen zaloguje: data bloku
   jsou už potvrzená a výjimka by nahradila výsledek nebo chybu bloku. Zmeškanou aktualizaci dožene
   další commit se změnou, protože DigiArchiv aktualizuje všechny změny najednou.

   Pokud proces během bloku zanikne (worker ukončený signálem ``SIGKILL`` nebo kvůli nedostatku paměti),
   závěrečná část se neprovede a aktualizace se nespustí za celý blok, ne jen za poslední commity. Nic
   zmeškanou aktualizaci nezaznamená a žádná periodická úloha ji nespouští. DigiArchiv zůstane zastaralý
   do dalšího commitu se změnou, nebo do ručního spuštění ``cron.tasks.call_digiarchiv_update_task``.

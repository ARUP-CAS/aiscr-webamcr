CORE modely
===========

Definice modelů.

.. py:currentmodule:: core.models

Třídy
------

.. py:class:: AntivirusCheckResult

   Implementuje komponentu ``AntivirusCheckResult`` v rámci aplikace.


.. py:class:: SouborVazby

   Model pro relační tabulku mezi souborem a záznamem.

   Obsahuje typ vazby podle typu záznamu.

   **Metody:**

   .. py:method:: navazany_objekt()

      Vrátí navázaný objekt podle typu vazby.

      :return: Navázaný objekt (Projekt, Dokument nebo SamostatnyNalez).


.. py:class:: Soubor

   Model pro soubor. Obsahuje jeho základné data, vazbu na historii a souborovů vazbu.

   **Metody:**

   .. py:method:: url()

      Vrátí URL pro přístup k souboru.

      :return: URL souboru nebo prázdný řetězec.

   .. py:method:: repository_uuid()

      Vrátí UUID souboru v repozitáři.

      :return: Vrací vybranou hodnotu z kolekce.

   .. py:method:: calculate_sha_512()

      Vrátí SHA-512 hash souboru uloženého v Fedora repozitáři.

      :return: Haš souboru ze skladiště nebo prázdný řetězec, pokud soubor neexistuje.

   .. py:method:: delete()

      Odstraní záznam objektu.

      :param using: Alias databázového spojení použitý při operaci.
      :param keep_parents: Parametr ``keep_parents`` se předává do volání ``delete()``.

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací atribut objektu.

   .. py:method:: create_soubor_vazby()

      Metoda pro vytvoření vazby na historii.

   .. py:method:: calculate_rozsah()

      Spočítá rozsah souboru — počet stran u PDF, počet snímků u TIF, jinak 1.

      Pokud volající předá ``binary_data`` a/nebo ``nazev`` explicitně, použijí se ony;
      jinak se použijí atributy instance (``self.binary_data``, ``self.nazev``).

      Když binární data nejsou k dispozici (ani na instanci, ani v parametru), vrací
      stávající ``self.rozsah`` (nebo ``1``, pokud ještě není nastaven) — tj. nepřepisuje
      již spočítaný rozsah uloženého souboru.

      :param binary_data: Binární obsah souboru (např. ``BytesIO``); pokud chybí, použije
          se ``self.binary_data``.
      :param nazev: Název souboru pro odvození typu z přípony; pokud chybí, použije se
          ``self.nazev``.
      :return: Spočítaný rozsah.

   .. py:method:: vytvoreno()

      Vrátí záznam historie s typem zmény "Nahrání SBR" (prvního nahrání souboru).

      :return: Záznam historie nebo ``None``, pokud soubor nevlastní historii.

   .. py:method:: get_repository_content()

      Vrací repository content.

      :param ident_cely_old: Identifikátor ``ident_cely_old`` používaný pro dohledání cílového záznamu.
      :param thumb_small: Parametr ``thumb_small`` se předává do volání ``get_binary_file()``.
      :param thumb_large: Parametr ``thumb_large`` se předává do volání ``get_binary_file()``.
      :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: read_from_fedora()

      Zavolá čtení obsahu souboru z Fedory pro zobrazení nebo stažení a výpadek Fedory převede na ``None``.

      Neúspěšné GET do Fedory vyvolá ``FedoraNoResponseError`` (#4454). Náhledy a obsah se ale čtou
      i při vykreslení detailu záznamu, které nesmí kvůli nedostupné Fedoře skončit chybou 500;
      stránka se vykreslí bez náhledu, stažení skončí 404 stejně jako u chybějícího obsahu
      a e-mail se odešle bez přílohy.
      Zápisové cesty (např. přesun souboru při změně identu) volají ``get_repository_content``
      přímo, aby výpadek vyvolal rollback a obsah se tiše neztratil.

      :param read: Funkce čtoucí obsah z Fedory, např. ``get_repository_content``.
      :param args: Poziční argumenty pro ``read``.
      :param kwargs: Pojmenované argumenty pro ``read``.
      :return: Výsledek ``read``, nebo ``None``, pokud Fedora neodpověděla.

   .. py:method:: zaznamenej_nahrani()

      Metoda pro zapsáni vytvoření souboru do historie.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param file_name: Parametr ``file_name`` se předává do volání ``Historie()``.

   .. py:method:: zaznamenej_distribuce()

      Metoda pro zapsání vzniku nebo aktualizace náhledů souboru do historie.

      Náhledy jsou distribuce souboru jako každé jiné, takže se evidují stejnými typy změn
      (``DIST01``/``DIST11``) s poznámkou ``thumb``, resp. ``thumb-large``. Volá se až po
      uložení souboru: náhledy se do Fedory zapisují dřív, než při vkládání vznikne řádek
      ``Soubor``, takže connector historii sám zapsat nemůže a vrací jen přehled zápisů
      (``RepositoryBinaryFile.thumb_writes``).

      Změna se vždy připíše uživateli ``ADMIN_USER`` – stejně jako u distribucí nahraných importem
      (zadání #3527), nikoli uživateli, který soubor nahrál; náhledy generuje systém.

      Zápis je best-effort — selhání se pouze zaloguje, protože ztráta záznamu v historii
      nesmí shodit nahrání souboru ani generování náhledů. Probíhá ve vlastním savepointu
      (``transaction.atomic()``): volající často běží v otevřené databázové transakci a zachycená
      databázová chyba bez savepointu by ji poškodila, takže by selhal až další dotaz volajícího.

      :param thumb_writes: Seznam dvojic ``(nazev_nahledu, aktualizace)`` z ``save_thumbs()``.

   .. py:method:: zaznamenej_nahrani_nove_verze()

      Metoda pro zapsáni nahrání nové verze souboru do historie.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param nazev: Parametr ``nazev`` se předává do volání ``Historie()``, ovlivňuje větvení podmínek.

   .. py:method:: zaznamenej_prejmenovani()

      Metoda pro zapsání přejmenování souboru do historie.

      Do poznámky se uloží změna ve tvaru ``původní_název -> nový_název``.

      :param user: Uživatel, který přejmenování provedl.
      :param old_nazev: Původní název souboru.
      :param new_nazev: Nový název souboru.

   .. py:method:: get_file_extension_by_mime()

      Vrací file extension by mime.

      :param file: Soubor nebo cesta k souboru používaná při operaci.

      :return: Vrací výsledek volání ``get()``.

   .. py:method:: extensions_for_mime()

      Vrací povolené přípony pro daný MIME typ.

      :param mime_type: MIME typ, pro který se hledají přípony.
      :return: N-tice povolených přípon, nebo prázdný seznam pro neznámý MIME typ.

   .. py:method:: mimes_for_extension()

      Vrací množinu MIME typů, kterým může odpovídat daná přípona souboru.

      :param extension: Přípona souboru bez tečky, malými písmeny.
      :return: Množina MIME typů; prázdná pro neznámou příponu.

   .. py:method:: allowed_mimes_for_record()

      Vrací množinu povolených MIME typů souboru podle typu navázaného záznamu.

      Odpovídá whitelistům používaným při uživatelském uploadu (:meth:`check_mime_for_url`);
      dokumenty s ``3D`` v identifikátoru používají whitelist pro 3D modely.

      :param navazany_objekt: Navázaný hlavní záznam (Projekt, Dokument nebo SamostatnyNalez).
      :return: Množina povolených MIME typů.

   .. py:method:: _detect_mime()

      Detekuje MIME typ souboru pomocí ``libmagic`` s workaroundem pro regresi v ``libmagic >= 5.46``,
      kde běžný ZIP s obsahem je vrácen jako ``application/octet-stream``.

      :param file: File-like objekt s podporou ``seek`` a ``read``.
      :return: Detekovaný MIME typ.

   .. py:method:: get_thumb_icon()

      Vrací thumb icon.

      :param file: Soubor nebo cesta k souboru používaná při operaci.

      :return: Vrací n-tici.

   .. py:method:: get_mime_types()

      Vrací mime types.

      :param file: Soubor nebo cesta k souboru používaná při operaci.
      :param check_archive: Parametr ``check_archive`` předává se do volání ``debug()``, ovlivňuje větvení podmínek.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: remove_gps_data()

      Odstraní GPS metadata z fotografie uložené v paměti beze ztráty obrazových dat.

      Úprava probíhá přímo v bajtech souboru (:func:`core.gps_strip.remove_gps_lossless`), obraz se
      nedekóduje ani nepřekóduje, takže pixely, komprese, barevný profil i ostatní metadata zůstanou
      stejná a délka souboru se nezmění. Podporuje JPEG, PNG, TIFF a HEIF/HEIC/AVIF.

      Soubor bez GPS se vrací beze změny (stejný objekt). Soubor, který nelze spolehlivě rozebrat
      nebo u něhož nelze prokázat, že GPS neobsahuje, se nikdy nevrací; místo toho se vyvolá výjimka.

      :param bytes_io: Obsah souboru připravený ke kontrole antivirem.
      :return: Stejný objekt, pokud GPS nenese, jinak nový ``BytesIO`` s upraveným obsahem.
      :raises GpsDataRemovalError: Pokud soubor nelze rozebrat nebo po úpravě GPS obsahuje.

   .. py:method:: process_pas_photo()

      Zkontroluje a upraví fotografii PAS před archivací: odmítne příliš velký obraz a odstraní GPS.

      Obraz se nedekóduje; rozměr se čte z hlavičky souboru a GPS se odstraňuje bezeztrátově
      (:meth:`remove_gps_data`).

      :param bytes_io: Obsah fotografie.
      :return: Obsah bez GPS (stejný objekt, pokud GPS nenesl).
      :raises PasImageTooLargeError: Pokud má některá strana obrázku více než ``PAS_MAX_IMAGE_SIDE_PX`` pixelů.
      :raises GpsDataRemovalError: Pokud soubor nelze bezpečně zbavit GPS.

   .. py:method:: check_mime_for_url()

      Ověří, zda detekovaný MIME typ souboru spadá do whitelistu pro danou upload URL.

      Whitelisty per větev musí odpovídat seznamům v ``static/js/dz.js``.

      :param file: Soubor nebo cesta k souboru používaná při operaci.
      :param source_url: URL uploadu — určuje, který whitelist se použije
          (``pas``, ``dokument``, ``model3d`` nebo výchozí ``projekt``).
      :return: ``True``/``False`` podle výsledku kontroly, případně řetězec
          ``"encrypted"`` u zaheslovaných archivů.

   .. py:method:: check_antivirus()

      Zkontroluje soubor na přítomnost virů pomocí ClamAV.

      :param bytes_io: Obsah souboru připravený ke kontrole antivirem.
      :return: Výsledek antivirové kontroly (`PASSES`, `VIRUS_FOUND`, `CHECK_FAILED` nebo `SKIPPED`).

   .. py:method:: _create_file_response()

      Vytvoří file response.

      Hlavičku ``Content-Disposition`` sestaví ``FileResponse``: název uvozovkuje a pro
      neasciiové znaky doplní tvar ``filename*=utf-8''…`` podle RFC 6266. Ruční skládání
      hlavičky vedlo u názvů s mezerou nebo diakritikou (v AMČR běžné) k oříznutému
      nebo rozsypanému názvu staženého souboru.

      ``as_attachment`` je nutné předávat explicitně — ``FileResponse`` bez něj sestaví
      hlavičku s ``inline``, takže by se soubor v prohlížeči zobrazil místo stažení.

      :param rep_bin_file: Parametr ``rep_bin_file`` pracuje se s atributy ``content``.
      :param filename: Název, pod kterým se soubor nabídne ke stažení; výchozí je ``nazev``.
      :param as_attachment: Pokud ``False``, obsah se nabídne k zobrazení (``inline``)
          místo ke stažení; používají náhledy vykreslované přímo ve stránce.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: thumbnail_version()

      Vrátí token verze náhledu pro cache busting URL malého náhledu.

      Token se bere z již načteného sloupce ``sha_512`` (bez dotazu do Fedory); ten se mění při nahrazení souboru.
      Pro soubor bez hashe je stabilním náhradním tokenem ``pk``.

      :return: Prvních ``THUMBNAIL_VERSION_LENGTH`` znaků ``sha_512``, jinak ``pk`` jako řetězec.

   .. py:method:: thumbnail_url()

      Sestaví URL malého náhledu s verzovacím parametrem ``?v=``.

      Po nahrazení souboru se změní ``sha_512``, tedy i URL, a prohlížeč tak nepoužije 12h cache staré verze.
      Velký náhled se necachuje, proto se přes tuto metodu neskládá.

      :param typ_vazby: Typ vazby souboru (např. ``pas``, ``dokument``, ``model3d``).
      :param ident_cely: Identifikátor nadřazeného záznamu.
      :param endpoint: Název URL endpointu malého náhledu (výchozí ``core:download_thumbnail``).
      :return: URL náhledu včetně ``?v=<token>``.

   .. py:method:: large_thumbnail()

      Vrátí větší náhled obrázku.

      :return: FileResponse s náhledem nebo None.

   .. py:method:: small_thumbnail()

      Vrátí menší náhled obrázku.

      :return: FileResponse s náhledem nebo None.

   .. py:method:: content_file_response()

      Vrátí soubor jako HTTP response.

      :return: FileResponse se souborem nebo None.

   .. py:method:: distribution_history_prefetch()

      Vrátí ``Prefetch`` pro hromadné načtení historie distribucí u tabulky souborů.

      Bez něj se ``available_distributions()`` doptává na historii pro každý řádek zvlášť,
      takže počet dotazů roste s počtem souborů záznamu. Vyfiltrovaná a seřazená data se
      ukládají do ``distribuce_historie``, odkud si je metoda vyzvedne.

      Použití: ``.select_related("historie").prefetch_related(Soubor.distribution_history_prefetch())``

      :return: ``Prefetch`` k předání do ``prefetch_related()``.

   .. py:method:: available_distributions()

      Vrátí názvy distribucí souboru dostupných ke stažení, včetně původní ``orig``.

      Seznam se skládá z historie souboru: distribuce je dostupná, pokud k ní existuje záznam
      ``DIST01`` a zároveň neexistuje mladší ``DIST10`` se stejnou poznámkou. Na rozdíl od
      validace importu, která se ptá přímo Fedory, se zde čte z databáze — tabulka souborů
      vykresluje seznam pro každý řádek a jeden HTTP dotaz do repozitáře na řádek by byl
      neúnosný. Zdrojem tohoto pravidla je zadání issue #3527.

      Kontejnery vznikající už při importu souboru (``IMPLICIT_DISTRIBUTION_NAMES``) se do
      seznamu nezahrnují: ``orig`` je do něj přidán zvlášť jako první položka a náhledy mají
      vlastní endpointy (``core:download_thumbnail``, ``core:download_thumbnail_large``).
      Historii ``DIST01``/``DIST11`` si přitom náhledy vedou stejně jako ostatní distribuce.

      :return: Seznam názvů distribucí; ``orig`` je vždy první.

   .. py:method:: get_distribution_response()

      Vrátí obsah zvolené distribuce souboru jako HTTP odpověď.

      Distribuce má vlastní binární obsah, takže se ke stažení nabídne pod názvem uloženým ve Fedoře
      (``ebucore:filename``, tj. ``nazev`` z importního CSV); přípona se nedoplňuje — chybí-li, je to
      záměr. Jen když Fedora název nevrátí, odvodí se z názvu souboru a distribuce
      (``scan.pdf`` + ``ocr/alto-xml`` → ``scan.pdf.ocr_alto-xml``). Odpověď nese uložený MIME typ.

      :param distribution: Název distribuce; ``orig`` vrátí původní obsah souboru.
      :return: ``FileResponse`` s obsahem distribuce, nebo ``None``, pokud ji nelze načíst.

   .. py:method:: paradata_distributions()

      Vrátí názvy distribucí z ``available_distributions()``, ke kterým ve Fedoře existují paradata.

      Paradata nemají záznam v databázi ani v historii (zadání #3527), takže jejich existenci lze
      zjistit jen dotazem do Fedory. Nejprve se jedním dotazem ověří kontejner ``paradata``
      a teprve když existuje, ověří se jednotlivé distribuce. Výsledek se ukládá na instanci
      a navíc do sdílené cache (``PARADATA_CACHE_TIMEOUT``), aby tabulka souborů neposílala
      do Fedory dotaz za každý řádek při každém zobrazení detailu záznamu. Cache vyprazdňuje
      import distribucí a paradat (``invalidate_paradata_cache()``).

      Nedostupnost Fedory nebo neplatný název distribuce v historii se pouze zalogují a vrátí se
      prázdná množina, která se do cache neukládá — chyba při zjišťování paradat nesmí shodit
      vykreslení detailu záznamu ani skrýt paradata po obnovení Fedory.

      :return: Množina názvů distribucí (včetně ``orig``), které mají paradata.

   .. py:method:: paradata_cache_key()

      Vrátí klíč sdílené cache, pod kterým ``paradata_distributions`` ukládá výsledek pro soubor.

      :param repository_uuid: UUID kontejneru souboru ve Fedoře.
      :return: Klíč cache.

   .. py:method:: invalidate_paradata_cache()

      Odstraní z cache uložený výsledek ``paradata_distributions`` pro tento soubor.

      Volá se po zápisu distribucí nebo paradat do Fedory, aby tabulka souborů ukázala nový stav
      hned, a ne až po vypršení ``PARADATA_CACHE_TIMEOUT``.

   .. py:method:: get_paradata_response()

      Vrátí paradata zvolené distribuce souboru jako HTTP odpověď.

      Paradata se nabídnou ke stažení pod názvem uloženým ve Fedoře (``nazev`` z importního CSV
      ``paradata.csv``) a s uloženým MIME typem. Jen když Fedora název nevrátí, odvodí se z názvu
      souboru a distribuce (``scan.pdf`` + ``ocr/alto-xml`` → ``scan.pdf.ocr_alto-xml.paradata``).

      :param distribution: Název distribuce, ke které paradata patří; ``orig`` pro původní soubor.
      :return: ``FileResponse`` s obsahem paradat, nebo ``None``, pokud je nelze načíst.

   .. py:method:: getMock()

      Vrátí mock reprezentaci souboru.

      :return: Slovník s daty souboru.

   .. py:method:: get_historicke_verze()

      Metoda k získání údajů o historických verzích ve Fedoře pro tabulku historie

      :return: Vrací proměnná ``results``.

   .. py:method:: get_soubor_historicky()

      Metoda k získání vlastního souboru dané verze z Fedory

      :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.
      :return: Vrací výsledek operace.


.. py:class:: ProjektSekvence

   Model pro tabulku se sekvencemi projektu.


.. py:class:: OdstavkaSystemu

   Model pro tabulku s odstávkami systému.

   **Metody:**

   .. py:method:: clean()

      Metoda clean, kde se navíc kontrolu, jestli už není jedna odstávka uložena.

      :raises ValidationError: Vyvolá se při splnění podmínky ``odstavky.first().pk != self.pk``.

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      :return: Textová reprezentace odstávky systému.


.. py:class:: Permissions

   Implementuje komponentu ``Permissions`` v rámci aplikace.

   **Metody:**

   .. py:method:: check_concrete_permission()

      Ověří, zda má uživatel konkrétní oprávnění na daný záznam a typ.

      :param user: Uživatel, pro kterého se kontroluje oprávnění.
      :param ident: Identifikátor archeologického záznamu (např. C-XX-YYYYNNNNN).
      :param typ: Typ objektu, pro který se kontroluje oprávnění (např. projekt, lokalita).
      :param skip_status: Pokud ``True``, přeskočí stavovou podmínku oprávnění a vyhodnotí pouze
          základ, vlastnictví a přístupnost.
      :param permission_object: Už načtený objekt, podle kterého se oprávnění vyhodnocuje (výsledek
          ``get_permission_object()`` záznamu). Je-li zadán, nehledá se záznam znovu podle ``ident``;
          to šetří dotazy při vyhodnocení pro mnoho řádků seznamu.
      :param perm_skips: Už načtené hodnoty ``ident_list`` z ``PermissionsSkip`` uživatele; bez nich se
          načtou dotazem při každém vyhodnocení.
      :return: ``True`` pokud má uživatel oprávnění, ``False`` jinak.

   .. py:method:: check_base()

      Ověří base. v aplikaci.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: check_status()

      Ověří status. v aplikaci.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: je_bez_podminek()

      Říká, zda je pravidlo bezpodmínečné (základní řádek bez omezení stavem, vlastnictvím a přístupností).

      Stejnou podmínku (jako dotaz do databáze) používá ``PermissionService`` při mazání bezpodmínečných řádků
      matice, takže se tato vlastnost musí měnit společně s ním.

      :return: ``True``, pokud je ``base`` nastaveno a žádná z podmínek ``status``, ``ownership``, ``accessibility`` není vyplněna.

   .. py:method:: check_ownership()

      Ověří ownership. v aplikaci.

      :param ownership: Uživatel nebo osoba ``ownership``, v jejímž kontextu se operace provádí.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: check_accessibility()

      Ověří accessibility. v aplikaci.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: check_permission_skip()

      Ověří permission skip.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: get_permission_object()

      Vrací permission object.

   .. py:method:: permission_override()

      Metoda pro uplatneni specifickych obejiti opravneni podle nazvu akce.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.


.. py:class:: PermissionsSkip

   Implementuje komponentu ``PermissionsSkip`` v rámci aplikace.


Funkce
------

.. py:function:: get_upload_to(instance, filename)

   Určí cestu pro uložení souboru.

   :param instance: Instance souboru.
   :param filename: Název souboru.
   :return: Cesta pro uložení souboru.

.. py:function:: soubor_nazev_razeni_klic(soubor)

   Vrátí řadicí klíč souboru podle názvu.

   Při porovnání se tečka chová jako znak ``0``, což zachovává dosavadní pořadí
   výpisu souborů v detailu záznamu (např. ``foto.jpg`` před ``foto2.jpg``). Používá
   se pro jednotné určení pořadí souborů i výběr náhledového souboru napříč
   dokumenty, 3D modely i samostatnými nálezy.

   :param soubor: Soubor, z jehož názvu se klíč sestaví.
   :return: N-tice použitelná jako ``key`` pro ``sorted`` nebo ``min``.

.. py:function:: prvni_soubor_dle_nazvu(soubory)

   Vrátí náhledový soubor jako první soubor seřazený podle názvu.

   Pořadí odpovídá výpisu souborů v detailu (viz :func:`soubor_nazev_razeni_klic`),
   takže náhled je vždy první soubor v seznamu.

   :param soubory: Iterovatelná kolekce souborů.
   :return: Soubor s nejnižším řadicím klíčem názvu, nebo None pro prázdný vstup.

.. py:function:: check_permissions(action, user, ident, skip_status)

   Ověří permissions. v aplikaci.

   :param action: Identifikátor akce, která se má provést.
   :param user: Parametr ``user`` se předává do volání ``filter()``, ``append()``, pracuje se s atributy ``hlavni_role``.
   :param ident: Identifikátor ``ident`` používaný pro dohledání cílového záznamu.
   :param skip_status: Pokud ``True``, přeskočí stavovou podmínku při vyhodnocení konkrétního oprávnění.

   :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

.. py:function:: nahled_pravidla(typ_vazby, velky, user)

   Načte pravidla matice oprávnění pro malý nebo velký náhled daného typu vazby a role uživatele.

   Výsledek lze předat do ``check_nahled_permissions`` a použít pro více záznamů (řádky seznamu), takže se
   matice čte jednou, a ne pro každý řádek.

   :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d``, ``pas`` nebo ``projekt``).
   :param velky: ``True`` pro velký náhled, ``False`` pro malý.
   :param user: Uživatel, pro jehož roli se pravidla načítají.
   :return: Seznam pravidel (``Permissions``); prázdný, pokud pro trasu žádné pravidlo neexistuje, nebo
       ``None`` pro neznámý typ vazby či nepřihlášeného uživatele (náhled je zakázán).

.. py:function:: check_nahled_permissions(typ_vazby, velky, user, ident, permission_object, pravidla, perm_skips)

   Ověří oprávnění k malému nebo velkému náhledu souboru podle trasy, ne jen podle názvu akce.

   Malý a velký náhled sdílejí název akce (např. ``soubor_nahled_dokument``), ale mají různé řádky matice
   oprávnění: velký náhled je omezený přístupností, malý ne. ``check_permissions`` by řádky smísil, proto se
   zde filtruje i podle trasy. Řádek bez omezení se při importu matice nevytváří, takže chybějící pravidlo
   pro trasu znamená povoleno (stejně jako v ``PermissionMiddleware``). Pravidlo bez stavové, vlastnické
   a přístupnostní podmínky povoluje bez dalších dotazů.

   :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d``, ``pas`` nebo ``projekt``).
   :param velky: ``True`` pro velký náhled, ``False`` pro malý.
   :param user: Uživatel, pro kterého se oprávnění vyhodnocuje.
   :param ident: Identifikátor záznamu, ke kterému soubor patří.
   :param permission_object: Už načtený objekt záznamu (``get_permission_object()``); ušetří dotaz na záznam.
   :param pravidla: Pravidla z ``nahled_pravidla``; bez nich se načtou (jeden dotaz).
   :param perm_skips: Už načtené hodnoty ``ident_list`` z ``PermissionsSkip`` uživatele (viz
       ``check_concrete_permission``).
   :return: ``True``, pokud uživatel smí daný náhled zobrazit.

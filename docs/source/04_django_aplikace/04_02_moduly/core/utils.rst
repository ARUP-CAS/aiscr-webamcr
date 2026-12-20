CORE utils
==========

Modul utils.

.. py:currentmodule:: core.utils

Třídy
------

.. py:class:: CannotFindCadasterCentre

   Implementuje komponentu ``CannotFindCadasterCentre`` v rámci aplikace.


.. py:class:: TwoQueryPaginator

   Paginátor optimalizovaný pro tabulky se širokými řádky a řazením přes JOINy.

   Standardní stránkování řadí celou výsledkovou množinu i se širokými sloupci
   (TextFields ``popis``, ``poznamka`` apod.), což u velkých tabulek vynutí drahý
   quicksort. Tento paginátor nejprve seřadí a stránkuje pouze primární klíče
   (úzký řádek → rychlý top-N heapsort) a teprve pro konkrétní stránku načte plné
   objekty přes ``pk__in``. Řazení i ``select_related``/``prefetch_related``
   zůstávají z původního querysetu zachovány.

   První fáze předpokládá, že queryset vrací každý primární klíč nejvýše jednou.
   Deduplikaci zajišťují filtry (``distinct=True`` na poli, lokální ``.distinct()``
   v metodě filtru, nebo ``Exists`` poddotaz) a u některých výpisů také
   ``distinct("pk", *sort)`` na querysetu. Kdyby přesto duplicity vznikly
   (např. nový filtr bez deduplikace), stránka se dopočítá znovu s ``distinct()``
   – viz metoda ``page``. Pokud ``object_list`` není queryset, padá se zpět
   na standardní chování.

   **Metody:**

   .. py:method:: _unwrap()

      Získá podkladový queryset z ``object_list`` (BoundRows z django-tables2 nebo přímý QuerySet).

      :return: Dvojice ``(queryset, is_table)``; ``queryset`` je ``None``, neodpovídá-li struktura očekávání.

   .. py:method:: count()

      Počet zobrazovaných záznamů = počet distinct primárních klíčů.

      Kdyby se počet počítal přes ``COUNT(*)`` z poddotazu s ``DISTINCT ON``
      (``distinct("pk", *sort)``), vynutilo by to setřídění celé množiny.
      Protože zobrazené řádky jsou jednoznačné podle pk, stačí
      ``COUNT(DISTINCT pk)`` bez řazení – řádově rychlejší. Platí stejně
      pro výpisy s list-level ``distinct("pk", *sort)`` i pro ty, které
      spoléhají na deduplikaci ve filtrech.

      :return: Počet záznamů.

   .. py:method:: page()

      Vrací stránku se záznamy načtenou dvoufázově (nejprve PK, pak plné objekty).

      :param number: Číslo požadované stránky.
      :return: Stránka paginátoru s objekty pro dané číslo stránky.


.. py:class:: ZaznamSNactenymTvurcem

   Obal záznamu pro vyhodnocení oprávnění, který má tvůrce záznamu a přístupnost už načtené.

   Metody ``Permissions`` si jinak tvůrce, jeho organizaci i přístupnost dohledávají dotazy pro každý záznam.
   Obal je vrací z hodnot načtených hromadně pro celou stránku seznamu a ostatní atributy (``stav``,
   ``ident_cely``) předává záznamu.

   **Metody:**

   .. py:method:: __init__()

      Vytvoří obal.

      :param zaznam: Záznam, podle kterého se oprávnění vyhodnocuje (výsledek ``get_permission_object()``).
      :param tvurce: Uživatel, který záznam založil (s načtenou organizací), nebo ``None``.
      :param organizace_tvurce: ``True``, pokud je organizací záznamu organizace tvůrce (dokumenty); jinak se
          ``get_create_org()`` předá záznamu (samostatný nález vrací organizaci projektu a předanou organizaci).

   .. py:method:: __getattr__()

      Předá ostatní atributy záznamu.

      :param name: Název atributu.
      :return: Hodnota atributu záznamu.

   .. py:method:: pristupnost()

      Vrátí přístupnost záznamu bez dotazu; k vyhodnocení oprávnění stačí její ``pk``.

      :return: Objekt s atributem ``pk`` (ID přístupnosti).

   .. py:method:: get_create_user()

      Vrátí uživatele, který záznam založil.

      :return: N-tice s tvůrcem, nebo prázdná n-tice, pokud není znám.

   .. py:method:: get_create_org()

      Vrátí organizace, podle kterých se posuzuje vlastnictví záznamu.

      :return: N-tice s organizací tvůrce (dokument), nebo organizace podle záznamu (samostatný nález);
          prázdná n-tice, pokud tvůrce není znám.


.. py:class:: SearchTable

   Základní setup pro tabulky používané v aplikaci.

   Obsahuje metodu na získaní sloupců které mají byt zobrazeny.

   **Metody:**

   .. py:method:: get_column_default_show()

      Vrací column default show.

      :return: Vrací výsledek volání ``get_column_default_show()``.

   .. py:method:: render_nahled()

      Metoda pro správně zobrazení náhledu souboru.

      :param value: Parametr ``value`` slouží jako vstup pro logiku funkce ``render_nahled``.
      :param record: Parametr ``record`` pracuje se s atributy ``soubory``, ``ident_cely``, ovlivňuje větvení podmínek.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``format_html()``, str.

   .. py:method:: get_all_idents()

      Vrátí seznam identifikátorů záznamů tabulky.

      :return: Vrací výsledek volání ``join()``.


.. py:class:: SessionIdentifier

   Implementuje komponentu ``SessionIdentifier`` v rámci aplikace.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param request: Parametr ``request`` předává se do volání ``_generate_session_key()``.

   .. py:method:: _generate_session_key()

      Vygeneruje session key.

      :param request: Parametr ``request`` pracuje se s atributy ``session``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: clear_cached_files()

      Provádí operaci clear cached files.

   .. py:method:: set_ident()

      Uloží identifikátor záznamu do session cache.

      Při změně identifikátoru vymaže cache souborů.

      :param ident_cely: Identifikátor záznamu ukládaný do cache.
      :param timeout: Platnost hodnoty v cache v sekundách.

   .. py:method:: get_ident()

      Vrací ident. v aplikaci.

      :return: Vrací výsledek volání ``get()``.

   .. py:method:: add_file_reference()

      Provádí operaci add file reference.

      :param ident: Identifikátor ``ident`` používaný pro dohledání cílového záznamu.
      :param timeout: Časový údaj ``timeout`` použitý při filtrování nebo výpočtu.

   .. py:method:: file_exists()

      Zjistí, zda je identifikátor mezi referencemi na soubory v session cache.

      :param ident: Identifikátor souboru nebo záznamu k ověření.

   .. py:method:: remove_file_reference()

      Provádí operaci remove file reference.

      :param ident: Identifikátor ``ident`` používaný pro dohledání cílového záznamu.

   .. py:method:: get_cached_files()

      Vrací cached files.

      :return: Vrací proměnná ``files``.

   .. py:method:: set_project_ownership()

      Uloží vlastnictví projektu pro anonymního uživatele do Redis.
      Používá se pro ověření, že anonymní uživatel může nahrávat soubory pouze k projektu, který sám vytvořil.

      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``set()``.
      :param timeout: Časový údaj ``timeout`` použitý při filtrování nebo výpočtu.

   .. py:method:: verify_project_ownership()

      Ověří, zda anonymní uživatel vlastní daný projekt.

      :param ident_cely: Parametr ``ident_cely`` vstupuje do návratové hodnoty.
      :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.


.. py:class:: ImportReportIndexError

   Vyvoláno, když index reportů odkazuje na XLSX soubor, který na disku fyzicky chybí.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param missing_job_ids: Seznam ``job_id`` úloh, jejichž report v indexu chybí na disku.


Funkce
------

.. py:function:: is_lock_not_available(err)

   Určí, zda chyba DB znamená, že řádek zamkla jiná transakce.

   :param err: Zachycená chyba ``OperationalError`` z ``select_for_update(nowait=True)``.
   :return: ``True``, pokud původní chyba ovladače nese kód ``55P03``; jiné chyby (např. ztráta spojení) ne.

.. py:function:: file_validate_epsg(epsg)

   Ověří, zda je zadaný EPSG kód podporován (aktuálně pouze WGS-84/4326).

   :param epsg: EPSG kód souřadnicového systému k ověření.
   :return: ``True`` pokud je EPSG=4326, ``False`` jinak.

.. py:function:: balanced_parentheses(expression)

   Ověří, zda má výraz vyrovnané závorky (stejný počet otevíracích a zavíracích).

   :param expression: Řetězec výrazu k ověření.
   :return: ``True`` pokud jsou závorky vyrovnané, ``False`` jinak.

.. py:function:: load_database_translation_strings()

   Načte database translation strings.

   :return: Vrací seznam.

.. py:function:: validate_and_split_geometry(geom)

   Funkce pro validaci řetězce s WKT geometrií.

   :param geom: Parametr ``geom`` předává se do volání ``isinstance()``, ``append()``, pracuje se s atributy ``iloc``, ``copy``, ovlivňuje větvení podmínek.

   :return: Vrací proměnná ``new_rows``.

.. py:function:: get_mime_type(file_name)

   Funkce pro získaní mime typu pro soubor.

   :param file_name: Parametr ``file_name`` se předává do volání ``guess_type()``, pracuje se s atributy ``endswith``, ovlivňuje větvení podmínek.

   :return: Vrací proměnná ``mime_type``.

.. py:function:: get_cadastre_from_point(point, exclude_kod)

   Vrátí katastr obsahující zadaný bod v EPSG:5514 (S-JTSK).

   Vstup je v JTSK v konvenci projektu (záporné hodnoty, viz
   ``core.coordTransform.convertToJTSK`` vracející ``[-Y, -X]``)

   :param point: Dvojice ``(x, y)`` v EPSG:5514 (záporná konvence projektu).
   :param exclude_kod: Volitelný kód katastru, který má být ze spatial query
       vyloučen. Používá se např. v ``heslar.ruian_sync.reassign`` při mazání
       katastru – aby spatial intersect nevrátil právě mazaný katastr (který
       je stále v DB až do okamžiku ``katastr.delete()``) a reassign měl
       šanci najít druhý nejbližší.

   :return: Instance :class:`RuianKatastr` nebo ``None``.

.. py:function:: reprezentativni_bod_sql(sloupec)

   Vrátí SQL výraz pro reprezentativní bod PIANu.

   Do prostorového porovnání s katastrem nevstupuje celá geometrie PIANu, ale
   jediný bod – viz issue #315: dokud se porovnávala celá geometrie, PIAN
   ležící přes dvě katastrální území matchoval obě a hlavní katastr vycházel
   nejednoznačně. Bod se volí podle typu geometrie:

   * ``LineString`` – ``ST_LineInterpolatePoint(geom, 0.5)``, střed linie;
   * ``Polygon`` / ``MultiPolygon`` – ``ST_PointOnSurface(geom)``, který na
     rozdíl od centroidu leží vždy uvnitř plochy;
   * ostatní – ``ST_Centroid(geom)``.

   Funkce existuje proto, aby týž výraz nebyl opsaný na dvou místech: používá
   ho :func:`get_all_pians_with_akce` i
   ``heslar.ruian_sync.reassign._compute_az_katastr_assignment``. Rozcházely
   by se jinak tiše a hlavní katastr by u téhož PIANu vycházel jinak podle
   toho, kterou cestou se počítá.

   :param sloupec: SQL výraz s geometrií PIANu v EPSG:5514 (název sloupce
       včetně aliasu tabulky, např. ``pian.geom_sjtsk``).
   :return: SQL ``CASE`` výraz vracející bod.

.. py:function:: get_all_pians_with_akce(ident_cely, exclude_kod)

   Funkce pro získaní všech pianů s akci.

   Spatial intersect probíhá v EPSG:5514, vrácená geometrie ``pian_geom`` je
   ale ve WGS84 (EPSG:4326).

   Do ``ST_Intersects`` nevstupuje celá geometrie PIANu, ale **jediný
   reprezentativní bod**. Důvod je z issue #315: dokud se porovnávala celá
   geometrie, PIAN ležící přes dvě katastrální území matchoval obě a hlavní
   katastr vycházel nejednoznačně. Bod se volí podle typu geometrie:

   * ``LineString`` – ``ST_LineInterpolatePoint(geom, 0.5)``, střed linie;
   * ``Polygon`` / ``MultiPolygon`` – ``ST_PointOnSurface(geom)``, který leží
     **vždy uvnitř** (centroid může u konkávních tvarů padnout mimo);
   * ostatní (typicky ``Point``) – ``ST_Centroid(geom)``.

   .. note::
      Větev pro linie byla zamýšlená už při zavedení ``CASE`` (2022), ale
      kvůli dvěma shodným podmínkám na ``ST_LineString`` byla nedosažitelná –
      fakticky se pro všechny typy geometrie používal centroid. Issue #372
      mrtvou větev odstranilo a plochy navíc převedlo na
      ``ST_PointOnSurface``. Volba hlavního katastru se proto může u linií
      a konkávních ploch lišit od stavu před #372.

      Určení ``zm10``/``zm50`` PIANu (a tím i jeho ``ident_cely``) to
      **neovlivňuje** – počítá se nezávisle v :mod:`pian.forms` a
      :mod:`core.management.commands.check_pian_properties`, které si
      reprezentativní bod odvozují samy a u ploch dál používají centroid.

   :param ident_cely: Parametr ``ident_cely`` se předává do volání ``execute()``.
   :param exclude_kod: Volitelný kód katastru, který se vyloučí ze
       spatial intersect (``ST_Intersects``). Používá se v
       ``heslar.ruian_sync.reassign`` při mazání katastru.

   :return: Seznam slovníků s klíči ``id``, ``pian_ident_cely``, ``pian_geom``,
       ``dj``, ``dj_katastr`` a ``dj_katastr_id``; ``None``, pokud dotaz skončí
       výjimkou.

.. py:function:: update_main_katastr_within_ku(ident_cely, katastr)

   Funkce pro update katastru u akce podle katastrálního území.

   :param ident_cely: Parametr ``ident_cely`` pracuje se s atributy ``split``.
   :param katastr: Parametr ``katastr`` předává se do volání ``execute()``, pracuje se s atributy ``pk``.

.. py:function:: update_all_katastr_within_akce_or_lokalita(dj, fedora_transaction, exclude_kod)

   Aktualizuje katastry pro všechny akce a lokality související s dokumentační jednotkou.

   :param dj: Dokumentační jednotka obsahující odkaz na akci/lokalitu.
   :param fedora_transaction: Aktivní Fedora transakce pro uložení metadat.
   :param exclude_kod: Volitelný kód katastru, který se vyloučí ze spatial
       intersect při výpočtu hlavního i ostatních katastrů. Používá se
       v ``heslar.ruian_sync.reassign.reassign_az`` při mazání katastru
       – aby se právě mazaný katastr nevybral zpět jako nové přiřazení.

.. py:function:: get_pians_from_akce(katastr, akce_ident_cely)

   Funkce pro sestavení seznamu bodů, geometrií a přesností pianů dokumentačních jednotek akce.

   Pro každou dokumentační jednotku akce s napojeným pianem vrátí centroid geometrie pianu,
   její WKT (mimo DJ typu katastr), zkratku přesnosti a barvu odlišující zobrazovanou DJ.
   Pokud akce žádné piany nemá, vrátí jediný bod s definičním bodem katastru a jeho bounding boxem.
   Definiční bod i hranice katastru jsou v DB v EPSG:5514 a transformují se na EPSG:4326 pro frontend.

   :param katastr: Katastr, z jehož definičního bodu a hranice se odvodí výchozí bod a bbox mapy.
   :param akce_ident_cely: Ident_cely akce nebo dokumentační jednotky; DJ se dohledávají
       podle prefixu před ``-D``.

   :return: Seznam slovníků s klíči ``lat``, ``lng``, ``zoom``, ``geom``, ``presnost``,
       ``pian_ident_cely``, ``color``, ``bbox`` a (u pianů DJ) ``DJ_ident_cely``.
   :raises CannotFindCadasterCentre: Pokud se nepodaří transformovat definiční bod nebo hranici
       katastru do EPSG:4326, nebo pokud při zpracování dat dojde k ``IndexError``.

.. py:function:: get_dj_pians_centroid(ident_cely, lat, lng)

   Funkce pro získaní pianů s DJ podle ident_cely DJ a souradnic.

   :param ident_cely: Parametr ``ident_cely`` se předává do volání ``raw()``, pracuje se s atributy ``rindex``.
   :param lat: Parametr ``lat`` se předává do volání ``raw()``.
   :param lng: Parametr ``lng`` se předává do volání ``raw()``.

   :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``pians``, None.

.. py:function:: get_num_pians_from_envelope(left, bottom, right, top)

   Funkce pro získaní počtu pianů ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.

   :return: Vrací hodnotu podle větve zpracování, typicky: vybranou hodnotu z kolekce, None.

.. py:function:: get_dj_pians_from_envelope(left, bottom, right, top, ident_cely)

   Funkce pro získaní pianů ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``raw()``, ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``raw()``, ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``raw()``, ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``raw()``, ``debug()``.
   :param ident_cely: Parametr ``ident_cely`` se předává do volání ``raw()``.
   :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.

.. py:function:: get_project_geom(ident_cely)

   Funkce pro získaní geometrie projekt.

   Bez pristupnosti

   :param ident_cely: Parametr ``ident_cely`` se předává do volání ``Q()``, ``debug()``.
   :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.

.. py:function:: get_num_projects_from_envelope(left, bottom, right, top, stavy, request)

   Funkce pro získaní počtu projektů ze čtverce.

   Bez pristupnosti

   :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
   :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
   :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
   :param stavy: Číselná hodnota ``stavy`` použitá při výpočtu nebo transformaci.
   :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_num_projects_from_envelope``.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``count()``, None.

.. py:function:: get_projects_from_envelope(left, bottom, right, top, stavy, request)

   Funkce pro získaní projektů ze čtverce.

   Bez pristupnosti

   :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
   :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
   :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
   :param stavy: Číselná hodnota ``stavy`` použitá při výpočtu nebo transformaci.
   :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_projects_from_envelope``.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``values()``, None.

.. py:function:: get_project_pas_from_envelope(left, bottom, right, top, ident_cely)

   Funkce pro získaní pas projekt ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``debug()``.
   :param ident_cely: Parametr ``ident_cely`` se předává do volání ``Q()``.
   :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.

.. py:function:: get_project_pian_from_envelope(left, bottom, right, top, ident_cely)

   Funkce pro získaní pianů projektu ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``debug()``.
   :param ident_cely: Parametr ``ident_cely`` se předává do volání ``filter()``.
   :return: ``True``, pokud anonymní session vlastní projekt se zadaným identifikátorem.

.. py:function:: get_3d_from_envelope(left, bottom, right, top, request)

   Funkce pro získaní 3d ze čtverce.
   Bez pristupnosti

   :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
   :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
   :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
   :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_3d_from_envelope``.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``values()``, None.

.. py:function:: get_num_pass_from_envelope(left, bottom, right, top, request)

   Funkce pro získaní počtu pas ze čtverce.

   musi zohlednit pristupnost [mapa_pas]

   :param left: Parametr ``left`` se předává do volání ``Q()``, ``from_bbox()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``Q()``, ``from_bbox()``.
   :param right: Parametr ``right`` se předává do volání ``Q()``, ``from_bbox()``.
   :param top: Parametr ``top`` se předává do volání ``Q()``, ``from_bbox()``.
   :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_num_pass_from_envelope``.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``count()``, None.

.. py:function:: get_pas_from_envelope(bounds, request)

   Funkce pro získaní pas ze čtverce.

   musi zohlednit pristupnost [mapa_pas]

   :param bounds: Parametr ``bounds`` předává se do volání ``Q()``, ``Polygon()``.
   :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_pas_from_envelope``.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``only()``, None.

.. py:function:: get_pian_from_envelope(bounds, zoom, request)

   Funkce pro získaní pianů ze čtverce.

   musi zohlednit pristupnost [mapa_pian]

   :param bounds: Parametr ``bounds`` slouží jako vstup pro logiku funkce ``get_pian_from_envelope``.
   :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.
   :param request: Parametr ``request`` pracuje se s atributy ``user``, ovlivňuje větvení podmínek.

   :return: Vrací n-tici.

.. py:function:: get_list_map_records_in_envelope(layer, bounds, request)

   Vrací permission-filtrovaný queryset záznamů daného workflow ve výřezu mapy pro DETAILNÍ
   zobrazení v mapovém výběru výpisu.

   Aplikuje stejná oprávnění jako příslušný výpis (přes route výpisu), takže uživatel v detailu
   uvidí jen záznamy, které smí vidět i v tabulce (role, organizace, vlastnictví, přístupnost).
   Geometrie akce/lokality je nesena PIANy přes dokumentační jednotky.

   :param layer: Identifikátor vrstvy (``"pas"`` | ``"projekt"`` | ``"akce"`` | ``"lokalita"`` | ``"3d"``).
   :param bounds: Rohy výřezu mapy (``topLeft``/``topRight``/``bottomRight``/``bottomLeft`` s ``lat``/``lng``).
   :param request: HTTP požadavek (kvůli uživateli a jeho oprávněním).

   :return: Trojici ``(queryset, typ_prvku, název_geometrického_pole)`` nebo ``(None, None, None)``
           pro neznámou vrstvu.

.. py:function:: get_dj_akce_for_pian(pian_ident_cely, request)

   Funkce pro pro ziskani dj/akce pro pian_ident_cely

   :param pian_ident_cely: Identifikátor ``pian_ident_cely`` používaný pro dohledání cílového záznamu.
   :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get_dj_akce_for_pian``.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``values()``, None.

.. py:function:: dictfetchall(cursor)

   Return all rows from a cursor as a dict

   :param cursor: Parametr ``cursor`` pracuje se s atributy ``description``, ``fetchall``, vstupuje do návratové hodnoty.

   :return: Vrací hodnotu podle větve zpracování.

.. py:function:: get_heatmap_pian(left, bottom, right, top, zoom)

   Funkce pro získaní heat mapy pianů ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.
   :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``dictfetchall()``, None.

.. py:function:: get_heatmap_pas(left, bottom, right, top, zoom)

   Funkce pro získaní heat mapy pass ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.
   :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``dictfetchall()``, None.

.. py:function:: get_heatmap_project(left, bottom, right, top, zoom)

   Funkce pro získaní heat mapy projektů ze čtverce.

   :param left: Parametr ``left`` se předává do volání ``execute()``, ``debug()``.
   :param bottom: Parametr ``bottom`` se předává do volání ``execute()``, ``debug()``.
   :param right: Parametr ``right`` se předává do volání ``execute()``, ``debug()``.
   :param top: Parametr ``top`` se předává do volání ``execute()``, ``debug()``.
   :param zoom: Parametr ``zoom`` ovlivňuje větvení podmínek.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``dictfetchall()``, None.

.. py:function:: get_message(az, message)

   Funkce pro získaní textu správy podle záznamu.

   :param az: Parametr ``az`` se předává do volání ``str()``, ``getattr()``, pracuje se s atributy ``typ_zaznamu``, vstupuje do návratové hodnoty.
   :param message: Parametr ``message`` předává se do volání ``str()``, ``getattr()``, vstupuje do návratové hodnoty.

   :return: Vrací výsledek volání ``str()``.

.. py:function:: render_nahled_html(thumbnail_url, thumbnail_large_url, velky_pristupny)

   Vykreslí HTML malého náhledu souboru v tabulce (šablona ``core/nahled_obrazek.html``, společná se šablonami).

   Pokud je velký náhled uživateli nepřístupný, náhled se nedá otevřít v modalu; zobrazí se přes něj ikona
   zákazu a tooltip s informací, že je náhled nepřístupný.

   :param thumbnail_url: URL malého náhledu.
   :param thumbnail_large_url: URL velkého náhledu otevíraného v modalu.
   :param velky_pristupny: ``True``, pokud uživatel smí zobrazit velký náhled.
   :return: HTML řetězec s náhledem.

.. py:function:: nahled_kontext(typ_vazby, user, zaznamy)

   Načte hromadně podklady pro vyhodnocení velkého náhledu všech záznamů jednoho seznamu.

   Pravidla matice se načtou vždy. Tvůrci záznamů a seznam ``PermissionsSkip`` se načtou jen tehdy, když
   pravidla obsahují podmínku, kterou nelze vyhodnotit bez nich; jinak vyhodnocení nepotřebuje další dotazy.

   :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d`` nebo ``pas``).
   :param user: Uživatel, pro kterého se oprávnění vyhodnocují.
   :param zaznamy: Záznamy seznamu (iterovatelné, projdou se jednou); ``historie_id`` určuje tvůrce.
   :return: Slovník s klíči ``pravidla``, ``tvurci`` (ID historie → tvůrce, nebo ``None``) a ``skips``;
       ``None``, pokud je náhled zakázán (neznámý typ vazby, nepřihlášený uživatel).

.. py:function:: velky_nahled_pristupny_v_kontextu(kontext, typ_vazby, user, record)

   Vyhodnotí velký náhled jednoho záznamu z podkladů načtených ``nahled_kontext``, bez dalších dotazů.

   :param kontext: Výsledek ``nahled_kontext`` (``None`` znamená zakázáno).
   :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d`` nebo ``pas``).
   :param user: Uživatel, pro kterého se oprávnění vyhodnocuje.
   :param record: Záznam (má ``ident_cely``, ``historie_id`` a ``get_permission_object()``).
   :return: ``True``, pokud uživatel smí velký náhled zobrazit.

.. py:function:: oznac_velky_nahled(user, dokumenty)

   Označí dokumenty atributem ``velky_nahled_pristupny`` podle oprávnění uživatele k velkému náhledu.

   Podklady se načtou hromadně zvlášť pro běžné dokumenty a modely 3D, takže počet dotazů nezávisí na
   počtu dokumentů. Atribut používá šablona řádku tabulky dokumentů.

   :param user: Uživatel, pro kterého se oprávnění vyhodnocují.
   :param dokumenty: Dokumenty (iterovatelné, projdou se jednou).
   :return: Seznam označených dokumentů ve stejném pořadí.

.. py:function:: velky_nahled_pristupny(table, typ_vazby, record)

   Zjistí, zda smí uživatel tabulky zobrazit velký náhled záznamu v řádku seznamu.

   Podklady se načtou hromadně pro všechny řádky aktuální stránky při prvním řádku a uloží se na instanci
   tabulky, takže počet dotazů nezávisí na počtu řádků.

   :param table: Tabulka; uživatel se bere z ``table.request`` (nastavuje ho ``RequestConfig``).
   :param typ_vazby: Typ vazby souboru (``dokument``, ``model3d`` nebo ``pas``).
   :param record: Záznam v řádku tabulky (má ``ident_cely``, ``historie_id`` a ``get_permission_object()``).
   :return: ``True``, pokud je velký náhled přístupný; bez požadavku (např. při exportu) ``False``.

.. py:function:: find_pos_with_backup(lang, project_apps, django_apps, third_party_apps)

   scans a couple possible repositories of gettext catalogs for the given

   language code

   :param lang: Textová hodnota `lang` používaná pro vyhledání, pojmenování nebo hlášení stavu.
   :param project_apps: Parametr ``project_apps`` ovlivňuje větvení podmínek.
   :param django_apps: Parametr ``django_apps`` ovlivňuje větvení podmínek.
   :param third_party_apps: Parametr ``third_party_apps`` ovlivňuje větvení podmínek.

   :return: Vrací výsledek volání ``list()``.

.. py:function:: get_set_maintenance_in_cache()

   Funkce pro získání nastavení údržby z cache.

   :return: Vrací proměnná ``maintenance``.

.. py:function:: is_maintenance_in_progress()

   Funkce pro zjištění, zda je údržba v průběhu.

   :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

.. py:function:: translate_status_value(raw)

   Přeloží hodnotu načtenou z Redis (ID nebo obálka ``{id, params}``).

   Standardizační pravidlo: worker ukládá do Redis pouze překladová ID (případně obálku
   ``{"id": <id>, "params": {...}}`` pro parametrizované zprávy), nikoli přeložené texty. Tento
   helper překlad provádí až na straně čtenáře — v ``core.views`` v locale přihlášeného admina,
   v ``cron.tasks`` v jazyce aktivním při zápisu XLSX reportu.

   Protipól k ``cron.tasks.translation_value``, který obálku vytváří. Bydlí v ``core.utils``,
   protože ho potřebují oba čtenáři (``core.views`` i ``cron.tasks``) a ``cron.tasks`` (načítaný
   při startu Celery workeru) nesmí na úrovni modulu záviset na ``core.views``.

   :param raw: Hodnota z Redis — ``None``, plain ID (str/bytes), nebo JSON obálka (str/bytes)
       s klíči ``id``, volitelně ``params`` a ``raw``. Zpětně kompatibilní: pokud hodnota není
       obálka, přeloží se jako ID; pokud překlad chybí, ``_()`` vrátí ID doslova.
   :return: Přeložený řetězec, nebo ``None`` pokud je vstup ``None``.

.. py:function:: check_import_report_directory(check_writable)

   Ověří konfiguraci importního adresáře a připraví v něm podadresář pro reporty.

   Sdílená kontrola pro ``cron.tasks`` (běžící úlohy) i ``core.admin_sites`` (formulář před
   nahráním) — obě strany musí souhlasit, jinak by admin nahrál soubor, který by úloha odmítla
   zpracovat (a report by neměl kam uložit). Podadresář ``reports`` se vytvoří, pokud chybí;
   zápis se ověřuje vytvořením a smazáním dočasného souboru.

   :param check_writable: Pokud ``True``, ověří zapisovatelnost podadresáře reports vytvořením
       a smazáním dočasného souboru.
   :return: Trojice ``(import_directory_path, reports_directory_path, error)``. Při úspěchu je
       ``error`` ``None``; při chybě jsou obě cesty ``None`` a ``error`` obsahuje popis problému.

.. py:function:: _import_report_index_path(reports_directory_path)

   Vrátí cestu k JSON indexu uložených importních reportů.

   :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
   :return: Absolutní cesta k souboru ``index.json``.

.. py:function:: read_import_report_index(reports_directory_path)

   Načte index uložených importních reportů, seřazený od nejnovějšího.

   Chybějící nebo poškozený index se považuje za prázdný seznam (report ještě nebyl uložen,
   nebo je index dočasně nekonzistentní) — čtenář kvůli tomu nesmí spadnout.

   :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
   :return: Seznam záznamů ``{"job_id", "file_name", "stage", "updated_at"}``.

.. py:function:: upsert_import_report_index_entry(reports_directory_path, job_id, file_name, stage)

   Zapíše nebo aktualizuje záznam importní úlohy v JSON indexu reportů.

   Volá se pokaždé, když ``cron.tasks.save_import_report_to_disk`` úspěšně zapíše XLSX, takže
   index vždy odpovídá poslední známé fázi úlohy — dohledatelnost reportů i po expiraci Redis
   klíčů (zákaznický požadavek). Zápis je atomický (dočasný soubor + ``os.replace``).

   :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
   :param job_id: Identifikátor importní úlohy.
   :param file_name: Jméno XLSX souboru reportu (bez cesty).
   :param stage: Aktuální fáze úlohy (``cron.tasks.IMPORT_PHASE_*``).

.. py:function:: check_import_report_index_files_exist(entries, reports_directory_path)

   Ověří, že pro každý záznam indexu existuje odpovídající XLSX soubor na disku.

   Každému záznamu doplní klíč ``"exists"`` (mutace in-place), takže volající může zobrazit
   i položky s chybějícím souborem. Přesto na konci vyvolá výjimku, pokud nějaký soubor chybí —
   volající musí chybu buď zachytit a zobrazit, nebo ji nechat propagovat (zákaznický požadavek:
   nesoulad indexu a disku se nesmí tiše přehlédnout).

   :param entries: Seznam záznamů z ``read_import_report_index``.
   :param reports_directory_path: Adresář reportů (z ``check_import_report_directory``).
   :raises ImportReportIndexError: Pokud index odkazuje na soubor, který na disku chybí.

.. py:function:: get_timezone()

   Funkce pro získání časového pásma z nastavení.

   :return: Vrací výsledek volání ``timezone()``.

.. py:function:: hodnota_pro_log(hodnota)

   Převede strukturovanou hodnotu na JSON řetězec pro textové pole v ``extra`` logu.

   Šablona ``amcr_template`` v Elasticsearch mapuje pole jako ``data``, ``error``,
   ``initial`` nebo ``warning`` na typ ``text``. ``python-logstash`` posílá ``dict``
   a ``list`` beze změny (včetně podtříd jako ``QueryDict`` nebo ``ErrorDict``),
   takže v takovém poli dorazí JSON objekt, Elasticsearch dokument odmítne a Logstash
   celou událost zahodí (issue #4397). Proto se hodnota serializuje na řetězec už
   v aplikaci.

   Chyby formulářů (``ErrorDict``, ``ErrorList``) se převádí přes ``get_json_data()``:
   ``ErrorList`` je ``UserList``, takže přímý ``json.dumps`` by z něj udělal prázdný
   seznam. Vnořený řetězec, který je sám JSON objektem nebo polem (např.
   ``optimistic_lock_data`` ve ``form.initial``), se rozbalí, aby se nezakódoval podruhé
   a v logu nebyl plný escapovaných uvozovek. Ostatní neserializovatelné objekty (lazy
   překlady, modely, data, ``Decimal``) se převádí přes ``str()``.

   :param hodnota: Libovolná hodnota - dict, list, chyby formuláře či formsetu.
   :return: JSON řetězec (``ensure_ascii=False``).

.. py:function:: iter_pk_chunks(queryset, chunk_size)

   Prochází queryset po dávkách seřazených podle primárního klíče (keyset stránkování).

   Náhrada za ``QuerySet.iterator()``: obě databázová spojení mají ``DISABLE_SERVER_SIDE_CURSORS = True``,
   takže ``iterator()`` nestreamuje, ale jedním ``SELECT`` natáhne celou výslednou sadu na klienta.
   Takový dotaz musí včetně přenosu všech řádků doběhnout v rámci ``statement_timeout`` a u velkých
   tabulek drží celou sadu v paměti procesu. Tato funkce místo toho načítá každou dávku samostatným
   dotazem ``... WHERE pk > posledni_pk ORDER BY pk LIMIT chunk_size``, v paměti je vždy jen jedna
   dávka. Prefetch a ``select_related`` definované na querysetu se aplikují na každou dávku.

   Záznamy přidané během průchodu s vyšším PK se ještě zpracují, smazané se přeskočí; procházející
   kód nesmí měnit PK ani příslušnost záznamu do iterované množiny.

   :param queryset: Queryset ke zpracování (přeřadí se podle ``pk``).
   :param chunk_size: Počet záznamů načtených jedním dotazem.
   :return: Generátor instancí modelu v pořadí podle primárního klíče.

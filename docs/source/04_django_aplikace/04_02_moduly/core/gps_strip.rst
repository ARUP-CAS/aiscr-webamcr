CORE gps_strip
==============

Modul gps_strip.

.. py:currentmodule:: core.gps_strip

Přehled modulu
--------------

Bezeztrátové odstranění GPS metadat z fotografií na úrovni bajtů (issue #4229).

Obrazová data se nikdy nedekódují ani nekódují. Všechny úpravy se dělají přímo v bajtech souboru
a zachovávají jeho délku, takže pixely, kvantizační tabulky, podvzorkování, komprese, barevný profil
i ostatní metadata zůstanou shodná s originálem. Odstraňuje se jen:

* ukazatel na GPS IFD (tag ``0x8825``) a obsah GPS IFD včetně jeho hodnot uložených mimo záznam,
* XMP, které obsahuje řetězec ``GPS`` (JPEG APP1, PNG ``tEXt``/``zTXt``/``iTXt`` s klíčem ``XML:com.adobe.xmp``,
  TIFF tag ``0x02BC``).

Rozšířené XMP v JPEG (``xmp/extension``, XMP nad 64 kB rozdělené do více segmentů APP1, třeba mapa hloubky z Google
Camera) se skládá podle GUID a offsetu a kontroluje se jako celek, aby text GPS na hranici dvou segmentů neunikl. Neúplné
nebo nesouvislé rozšířené XMP se odmítne.

Jediná výjimka z „ostatní metadata zůstanou“ je profil ``Raw profile type exif`` / ``APP1`` v textovém chunku PNG
(výstup ImageMagick): je komprimovaný a uložený jako text, takže ho nelze upravit na místě beze změny délky chunku
a při nálezu GPS se neutralizuje celý (včetně ostatních tagů). Chunk ``eXIf`` se upravuje na místě.

Podporované formáty: JPEG (včetně obrázků připojených za koncem hlavního obrazu a miniatury v EXIF),
PNG, TIFF (všechny snímky řetězu IFD) a HEIF/HEIC/AVIF (položky EXIF a XMP v boxu ``meta``). Cokoli, co nelze spolehlivě rozebrat, vyvolá
:class:`GpsStripError`; funkce nikdy nevrací soubor, o němž by nebylo prokázáno, že GPS neobsahuje.

Před odstraněním GPS lze polohu vytěžit funkcí :func:`read_gps_position` (např. pro předvyplnění polohy nálezu,
issue #4301); čtení je best-effort, nic nemění a nikdy nevyvolá výjimku.

Třídy
------

.. py:class:: GpsStripError

   Soubor nelze spolehlivě zbavit GPS metadat, nebo jej nelze rozebrat.


.. py:class:: GpsStripBudgetError

   Rozbor souboru vyčerpal souhrnný rozpočet práce nebo počet boxů; soubor nemusí být poškozený.


.. py:class:: _Context

   Stav jednoho průchodu souborem.

   :param edit: Zda se nalezená GPS data i přepisují, nebo se jen počítají.
   :param collect: Zda se obsah nalezených GPS IFD navíc ukládá do ``gps_ifds`` (čtení polohy).

   **Metody:**

   .. py:method:: __init__()

   .. py:method:: xmp_has_gps_at()

      Zjistí, zda XMP v rozsahu nese text GPS; každý odlišný rozsah se prohledá jednou a má rozpočet.

      Odlišný rozsah stojí pevný počet jednotek práce a jeho bajty se počítají do rozpočtu prohledaných bajtů.
      Dlouhý rozsah se prohledává po oknech s překrytím, takže se nikdy nekopíruje celý.

      :param buf: Bajty souboru.
      :param begin: Začátek XMP.
      :param end: Konec XMP.
      :return: ``True``, pokud rozsah text GPS obsahuje.
      :raises GpsStripError: Pokud souhrn prohledaných bajtů nebo práce překročí rozpočet.

   .. py:method:: charge()

      Započítá práci do souhrnného rozpočtu průchodu.

      :param units: Počet započítávaných jednotek práce.
      :raises GpsStripError: Pokud je rozpočet vyčerpán.


.. py:class:: _Tiff

   Průchod blokem ve struktuře TIFF (EXIF v JPEG a PNG, samotný soubor TIFF).

   :param buf: Bajty souboru; při ``ctx.edit`` musí jít o ``bytearray``.
   :param start: Absolutní pozice začátku TIFF hlavičky; offsety v IFD se počítají od ní.
   :param end: Absolutní pozice konce bloku; odkazy za něj jsou chyba.
   :param ctx: Stav průchodu.

   **Metody:**

   .. py:method:: __init__()

   .. py:method:: _need()

      Ověří, že rozsah leží uvnitř bloku.

      :param absolute: Absolutní pozice začátku rozsahu.
      :param length: Délka rozsahu v bajtech.
      :raises GpsStripError: Pokud rozsah vybočuje z bloku.

   .. py:method:: process()

      Projde všechny IFD dosažitelné z hlavičky a nalezená GPS data započítá, případně přepíše.

   .. py:method:: _check_truncated_prefix()

      Ověří záznamy zkráceného IFD, které se do bloku ještě vejdou.

      Zkrácený IFD v řetězu se bere jako konec řetězu (čtečky ho nepřečtou), ale úplné záznamy před zkrácením
      nesmějí nést GPS, XMP ani ukazatele na další IFD, protože ty by zůstaly neprohlédnuté.

      :param offset: Offset zkráceného IFD od začátku TIFF bloku.
      :raises GpsStripError: Pokud některý úplný záznam nese GPS, XMP nebo ukazatel na další IFD.

   .. py:method:: _ifd_state()

      Určí, zda se na offsetu nachází IFD, který lze projít.

      Odkaz celý mimo blok (u reálných souborů bývá nesmyslný) čtečky ignorují. IFD, který začíná v bloku,
      ale jeho záznamy z bloku vybíhají, projít nelze; u řetězu IFD se to bere jako konec řetězu, u ukazatelů
      na Exif a Interoperability IFD jako chyba (nelze prokázat, že neobsahuje GPS). Chybějící koncový odkaz
      na další IFD (4 bajty) nevadí.

      :param offset: Offset IFD od začátku TIFF bloku (0 = žádný IFD).
      :return: ``"absent"`` (žádný nebo celý mimo blok), ``"truncated"`` (záznamy vybíhají z bloku)
          nebo ``"ok"``.

   .. py:method:: _link_size()

      Vrátí velikost koncového odkazu na další IFD (4 bajty), nebo 0, pokud IFD končí hranicí bloku.

      :param base: Absolutní pozice počtu záznamů IFD.
      :param count: Počet záznamů IFD.
      :return: ``4`` nebo ``0``.

   .. py:method:: _claim()

      Zaznamená rozsah bajtů, který patří jiné struktuře než GPS IFD (pole záznamů IFD, hodnoty tagů).

      :param begin: Absolutní začátek rozsahu.
      :param end: Absolutní konec rozsahu.

   .. py:method:: _claim_value()

      Zaznamená hodnotu uloženou mimo záznam, pokud je rozumně čitelná (jinak se mlčky přeskočí).

      :param entry: Absolutní pozice záznamu IFD.
      :param type_id: Typ pole TIFF.
      :param count: Počet hodnot v poli.
      :param value: Obsah čtyřbajtového pole hodnoty/offsetu.

   .. py:method:: _read_int_array()

      Přečte pole celých čísel (SHORT nebo LONG) z hodnoty tagu, nebo vrátí ``None``, pokud ho nelze bezpečně číst.

      :param entry: Absolutní pozice záznamu IFD.
      :param type_id: Typ pole TIFF.
      :param count: Počet hodnot.
      :param value: Obsah čtyřbajtového pole hodnoty/offsetu.
      :return: Seznam čísel, nebo ``None``.

   .. py:method:: _claim_image_data()

      Zaznamená bajty obrazových dat (pruhy a dlaždice) tohoto IFD, aby do nich metadata nezasahovala.

      :param image_tags: Záznamy tagů pruhů a dlaždic ``{tag: (záznam, typ, počet, hodnota)}``.

   .. py:method:: _merged_claims()

      Sloučí zaznamenané rozsahy do nepřekrývajících se seřazených intervalů.

      :return: Dvojice seznamů ``(začátky, konce)``.

   .. py:method:: _overlaps()

      Zjistí, zda rozsah zasahuje do některého ze sloučených intervalů.

      :param starts: Začátky sloučených intervalů (vzestupně).
      :param ends: Konce sloučených intervalů.
      :param begin: Začátek zkoumaného rozsahu.
      :param end: Konec zkoumaného rozsahu.
      :return: ``True``, pokud se rozsahy překrývají.

   .. py:method:: _inline_value()

      Vrátí hodnotu pole uloženou přímo v záznamu (typ SHORT je zarovnán na začátek pole).

      :param entry: Absolutní pozice 12bajtového záznamu IFD.
      :param type_id: Typ pole TIFF.
      :return: Celočíselná hodnota.

   .. py:method:: _pointer_value()

      Vrátí offset IFD z ukazatele (GPS, Exif, Interoperability); jiný typ než LONG/IFD nebo počet než 1 odmítne.

      Čtečky u takového ukazatele nemusí vzít stejný offset jako tento modul, a proto by se mohl odstranit nebo
      vynulovat jiný rozsah, než na který ukazatel míří.

      :param entry: Absolutní pozice záznamu IFD.
      :param type_id: Typ pole TIFF.
      :param count: Počet hodnot.
      :return: Offset IFD od začátku TIFF bloku.
      :raises GpsStripError: Pokud má ukazatel nepřípustný typ nebo počet.

   .. py:method:: _value_range()

      Vrátí absolutní rozsah dat pole, ať jsou v záznamu, nebo mimo něj.

      :param entry: Absolutní pozice záznamu IFD.
      :param type_id: Typ pole TIFF.
      :param count: Počet hodnot v poli.
      :param value: Obsah čtyřbajtového pole hodnoty/offsetu.
      :return: Dvojice ``(začátek, konec)`` v absolutních pozicích.
      :raises GpsStripError: Pokud je typ neznámý nebo rozsah mimo blok.

   .. py:method:: _process_ifd()

      Zpracuje jeden IFD.

      Záznamy s GPS a XMP s GPS se při úpravě jen označí a po průchodu všemi záznamy se IFD jednou přestaví
      (:meth:`_compact`); odstraňování posunem zbytku IFD po jednom záznamu by bylo kvadratické.

      :param offset: Offset IFD od začátku TIFF bloku.
      :param queue: Fronta IFD k projití; doplní se do ní vnořené SubIFD.
      :return: Offset dalšího IFD v řetězu (0 na konci).

   .. py:method:: _process_thumbnail()

      Projde JPEG miniaturu uloženou v EXIF, která může mít vlastní EXIF s GPS.

      Prohledá se celý deklarovaný rozsah miniatury, tedy i obrazy, které by za ní v rozsahu následovaly.

      :param offset: Offset miniatury od začátku TIFF bloku.
      :param length: Délka miniatury v bajtech.

   .. py:method:: _read_gps_ifd()

      Přečte záznamy GPS IFD bez jakékoli úpravy.

      :param offset: Offset GPS IFD od začátku TIFF bloku.
      :return: Slovník ``{tag: (typ pole, počet hodnot, bajty hodnoty)}``.
      :raises GpsStripError: Pokud IFD nebo jeho hodnoty vybočují z bloku.

   .. py:method:: _wipe_pending()

      Vynuluje všechny GPS IFD označené při průchodu a ověří, že nesahají do cizích dat.

      Rozsahy všech GPS IFD (pole záznamů i hodnoty) se nejdřív ověří a sloučí; každý bajt se nuluje nejvýš
      jednou, takže sdílený rozsah hodnot odkazovaný tisíci záznamy nezpůsobí opakované nulování.

      :raises GpsStripError: Pokud GPS IFD nebo jeho hodnoty zasahují do rozsahů jiných struktur (pole záznamů
          jiných IFD, hodnoty jiných tagů, obrazová data, miniatury).

   .. py:method:: _gps_ifd_ranges()

      Ověří GPS IFD a vrátí rozsahy bajtů, které se mají vynulovat (pole záznamů a hodnoty mimo záznam).

      :param offset: Offset GPS IFD od začátku TIFF bloku.
      :param starts: Začátky sloučených rozsahů obsazených jinými strukturami.
      :param ends: Konce těchto rozsahů.
      :return: Seznam dvojic ``(začátek, konec)``.
      :raises GpsStripError: Pokud IFD nebo hodnota zasahuje do cizích dat nebo je záznamů příliš mnoho.

   .. py:method:: _compact()

      Přestaví IFD bez odstraněných záznamů jedním průchodem; ostatní offsety zůstanou platné.

      Uvolněné bajty na konci IFD (za ukazatelem na další IFD, pokud existuje) se vynulují. Čtečky tolerují
      mezeru, protože IFD i jeho data se dohledávají podle absolutních offsetů.

      :param base: Absolutní pozice počtu záznamů IFD.
      :param count: Dosavadní počet záznamů IFD.
      :param removed: Pořadí odstraňovaných záznamů.


.. py:class:: GpsPosition

   Poloha přečtená z GPS metadat fotografie.

   :param latitude: Zeměpisná šířka ve stupních, kladná na sever (-90 až 90).
   :param longitude: Zeměpisná délka ve stupních, kladná na východ (-180 až 180).
   :param altitude: Nadmořská výška v metrech (záporná pod hladinou moře), pokud je v souboru.
   :param datum: Geodetický systém z tagu ``GPSMapDatum`` (obvykle ``WGS-84``), pokud je v souboru.


Funkce
------

.. py:function:: _merge_intervals(intervals)

   Sloučí rozsahy do seřazených nepřekrývajících se intervalů.

   :param intervals: Iterovatelné dvojice ``(začátek, konec)``.
   :return: Dvojice seznamů ``(začátky, konce)``.

.. py:function:: _intervals_overlap(starts, ends, begin, end)

   Zjistí, zda rozsah zasahuje do některého ze sloučených intervalů (půlením, ne porovnáním se všemi).

   :param starts: Začátky sloučených intervalů (vzestupně).
   :param ends: Konce sloučených intervalů.
   :param begin: Začátek zkoumaného rozsahu.
   :param end: Konec zkoumaného rozsahu.
   :return: ``True``, pokud se rozsahy překrývají.

.. py:function:: new_budget()

   Vytvoří stav průchodu jen pro čtení, jehož rozpočet práce lze sdílet mezi čtečkami struktury souboru.

   :return: Nový stav průchodu (bez úprav a sběru GPS).

.. py:function:: _xmp_has_gps(data)

   Zjistí, zda XMP obsahuje řetězec GPS v kterémkoli z kódování povolených pro XMP.

   XMP smí být kromě UTF-8 i UTF-16 a UTF-32; v nich se text ``GPS`` neobjeví jako sousední bajty ASCII.
   Dlouhé úseky base64 (binární data vložená do XMP) se u ASCII hledání přeskakují: tři náhodná písmena ``GPS``
   se v nich vyskytují běžně, nejde o vlastnost XMP a falešný nález by smazal mapu hloubky nebo zvuk. Názvy
   vlastností (``exif:GPSLatitude``) obsahují dvojtečku a uvozovky, takže dlouhý úsek base64 nevytvoří.

   :param data: Bajty XMP paketu (``bytes`` nebo ``bytearray``).
   :return: ``True``, pokud paket řetězec GPS nese.

.. py:function:: _scan_jpeg(buf, start, end, ctx)

   Projde markery jednoho JPEG a zpracuje segmenty APP1 s EXIF a XMP.

   :param buf: Bajty souboru.
   :param start: Pozice SOI markeru.
   :param end: Horní mez prohledávání.
   :param ctx: Stav průchodu.
   :return: Pozice těsně za EOI, nebo ``end`` u souboru bez EOI.
   :raises GpsStripError: Pokud je struktura segmentů porušená nebo za posledním segmentem zůstal EXIF, XMP s GPS
       či předpona rozšířeného XMP (``xmp/extension``, ta stačí sama, protože text GPS může ležet na hranici segmentů).

.. py:function:: _process_app1(buf, marker_pos, payload, payload_end, ctx)

   Zpracuje segment APP1 podle jeho identifikátoru.

   XMP s GPS se neodstraňuje vyjmutím (změnila by se délka souboru a offsety MPF), ale přetypuje na
   nepoužívaný segment APP15 a vynuluje; délka souboru zůstane stejná.

   Segmenty rozšířeného XMP (``xmp/extension``) se jen zaznamenají; po průchodu celým souborem se segmenty se stejným
   GUID složí a zkontrolují jako celek (:func:`_finish_extended_xmp`), protože text GPS může ležet na hranici dvou z nich.

   :param buf: Bajty souboru.
   :param marker_pos: Pozice bajtu ``FF`` markeru.
   :param payload: Pozice začátku dat segmentu.
   :param payload_end: Pozice konce segmentu.
   :param ctx: Stav průchodu.
   :raises GpsStripError: Pokud je hlavička segmentu rozšířeného XMP zkrácená nebo je GUID příliš mnoho.

.. py:function:: _collect_extended_xmp(buf, marker_pos, payload, payload_end, ctx)

   Zaznamená segment rozšířeného XMP (GUID, celková délka, offset a umístění dat) pro pozdější složení.

   :param buf: Bajty souboru.
   :param marker_pos: Pozice bajtu ``FF`` markeru segmentu.
   :param payload: Pozice začátku dat segmentu (předpona ``xmp/extension``).
   :param payload_end: Pozice konce segmentu.
   :param ctx: Stav průchodu.
   :raises GpsStripError: Pokud je hlavička segmentu zkrácená nebo je různých GUID příliš mnoho.

.. py:function:: _finish_extended_xmp(buf, ctx)

   Složí segmenty rozšířeného XMP podle GUID a offsetu, zkontroluje je jako celek a při GPS je neutralizuje.

   Text GPS rozdělený na hranici dvou segmentů se tak najde. Soubor s neúplným nebo nesouvislým rozšířeným XMP
   (mezera, překryv, jiná celková délka, než udává hlavička) nelze prohlédnout, a proto se odmítne.

   :param buf: Bajty souboru.
   :param ctx: Stav průchodu; po úpravě (``ctx.edit``) se segmenty s GPS přetypují na APP15 a vynulují.
   :raises GpsStripError: Pokud je rozšířené XMP neúplné nebo nesouvislé, nebo se nevejde do rozpočtu.

.. py:function:: _last_signature_positions(buf, start, end, ctx)

   Vrátí pozice posledních výskytů signatur metadat v rozsahu; rozsah se prochází jednou na horní mez.

   Signatura leží v ``[začátek, konec)`` právě tehdy, když její poslední výskyt v ``[nejnižší začátek, konec)``
   začíná na nebo za ``začátek``. Opakované dotazy na kratší zbytek (odmítnutí kandidáti na další JPEG) proto nestojí
   další průchod celým zbytkem souboru. Průchod se započítává do rozpočtu práce (jednotka na
   ``_SCAN_BYTES_PER_UNIT`` bajtů a signaturu) a při dotazu s nižším začátkem než dosud se provede znovu. Mezipaměť
   drží nejvýše ``_SIGNATURE_CACHE_MAX_ENTRIES`` záznamů a při překročení vyřadí nejstarší, takže mnoho drobných
   miniatur paměť nezvětší a rozsah libovolné délky se přesto prochází jen jednou.

   :param buf: Bajty souboru.
   :param start: Začátek rozsahu dotazu.
   :param end: Horní mez rozsahu.
   :param ctx: Stav průchodu (rozpočet práce a mezipaměť).
   :return: Slovník ``{signatura: pozice posledního výskytu}``; ``-1`` znamená, že se v rozsahu nevyskytuje.
       Texty GPS se do něj doplní až po nálezu základního XMP.
   :raises GpsStripError: Pokud je rozpočet práce vyčerpán.

.. py:function:: _has_metadata_signature(buf, start, end, ctx)

   Zjistí, zda rozsah může nést metadata s GPS, která by zůstala neprohlédnutá.

   Signatura EXIF (``Exif`` a dva nulové bajty) a předpona rozšířeného XMP (``xmp/extension``) stačí vždy: text GPS
   v rozšířeném XMP může ležet na hranici dvou segmentů, a proto ho v neprohlédnutém rozsahu nejde hledat jako souvislý
   řetězec. Základní XMP se bere jen tehdy, když se v rozsahu vyskytuje i text GPS; samotný jmenný prostor XMP bez GPS
   neškodí (nese ho každý paket XMP).

   Rozsah se prohledává pro každou horní mez jen jednou (:func:`_last_signature_positions`), takže opakované dotazy
   na jeho kratší zbytek nestojí další průchod; každý dotaz stojí jednu jednotku práce.

   :param buf: Bajty souboru.
   :param start: Začátek rozsahu.
   :param end: Konec rozsahu.
   :param ctx: Stav průchodu (rozpočet práce).
   :return: ``True``, pokud se v rozsahu nachází některá ze signatur metadat.
   :raises GpsStripError: Pokud je rozpočet práce vyčerpán.

.. py:function:: _scan_jpeg_run(buf, start, end, ctx)

   Projde JPEG na ``start`` a všechny obrazy, které za ním v rozsahu následují (MPF, náhledy, gain mapy).

   Připojená data, která se jako JPEG nedají rozebrat (například video u „motion photo"), se přeskočí, pokud
   za nimi neleží EXIF ani XMP. Zbytek za posledním obrazem se prohledá na signatury EXIF a XMP, protože i bez
   JPEG hlavičky (SOI) může nést metadata. Počet pokusů je omezen (``_MAX_TRAILING_CANDIDATES``).

   :param buf: Bajty souboru.
   :param start: Pozice SOI prvního obrazu.
   :param end: Horní mez prohledávání.
   :param ctx: Stav průchodu.
   :raises GpsStripError: Pokud je struktura porušená nebo zbytek může nést neprohlédnutelná metadata.

.. py:function:: _process_jpeg(buf, ctx)

   Zpracuje hlavní JPEG a obrazy připojené za jeho EOI.

   :param buf: Bajty souboru.
   :param ctx: Stav průchodu.

.. py:function:: _inflate_limited(data, ctx)

   Rozbalí zlib data s omezením výstupu na jeden chunk i na celý průchod souborem.

   :param data: Komprimovaná data.
   :param ctx: Stav průchodu; započítává se do něj souhrn rozbalených bajtů.
   :return: Rozbalená data.
   :raises GpsStripError: Pokud výstup přesáhne rozpočet, nebo jsou data neplatná či neúplná.

.. py:function:: _is_inspected_png_text(key)

   Zjistí, zda se text PNG s tímto klíčem hledá na GPS (XMP a raw profily).

   :param key: Klíč textového chunku.
   :return: ``True`` u XMP a profilů „Raw profile type“.

.. py:function:: _is_ignorable_png_text(buf, chunk_type, data_start, data_end)

   Zjistí, zda je nekomprimovaný textový chunk PNG takový, že se nečte (klíč není XMP ani raw profil).

   Klíč se čte přímo z bufferu a obsah se nekopíruje, takže velký chunk typu ``Comment`` nezabere paměť navíc.
   Komprimované chunky a chunky bez klíče se vždy rozeberou (:func:`_png_text`), aby se vadná struktura odmítla.

   :param buf: Bajty souboru.
   :param chunk_type: Typ chunku (``tEXt``, ``zTXt`` nebo ``iTXt``).
   :param data_start: Začátek dat chunku.
   :param data_end: Konec dat chunku.
   :return: ``True``, pokud lze chunk přeskočit bez kopie.

.. py:function:: _charge_plain_text(key, text, ctx)

   Započítá nekomprimovaný text PNG do stejného rozpočtu jako rozbalený text, ale jen u textů, které se čtou.

   :param key: Klíč textového chunku.
   :param text: Nekomprimovaný text.
   :param ctx: Stav průchodu.
   :return: Nezměněný text.
   :raises GpsStripError: Pokud je čtený text delší než limit jednoho chunku nebo rozpočet celku.

.. py:function:: _png_text(chunk_type, data, ctx)

   Rozebere textový chunk PNG.

   :param chunk_type: Typ chunku (``tEXt``, ``zTXt`` nebo ``iTXt``).
   :param data: Data chunku.
   :param ctx: Stav průchodu (rozpočet rozbalených bajtů).
   :return: Dvojice ``(klíč, text)``; text je u komprimovaných chunků rozbalený.
   :raises GpsStripError: Pokud chunk nelze rozebrat nebo se po rozbalení nevejde do rozpočtu.

.. py:function:: _raw_profile_has_gps(text, key, ctx)

   Zjistí, zda profil „Raw profile type" (hexadecimální EXIF nebo XMP z ImageMagick) nese GPS.

   :param text: Text chunku.
   :param key: Klíč chunku (obsahuje typ profilu).
   :param ctx: Stav průchodu; při čtení polohy se do něj přenesou nalezená GPS IFD.
   :return: Zda profil GPS obsahuje.

.. py:function:: _trailer_may_carry_gps(buf, begin, ctx)

   Zjistí, zda data za koncem PNG (IEND) vypadají jako metadata s možným GPS.

   Dekodéry data za IEND ignorují, ale jiné nástroje je čtou. Pokud se zbytek nedá rozebrat po chuncích
   a obsahuje EXIF nebo text GPS, nelze o souboru prohlásit, že GPS neobsahuje. Prohledání se započítává do
   rozpočtu práce a prohledaných bajtů XMP; zbytek se kopíruje jen po oknech omezené velikosti.

   :param buf: Bajty souboru.
   :param begin: Začátek bajtů za posledním rozebraným chunkem.
   :param ctx: Stav průchodu (rozpočet práce a prohledaných bajtů).
   :return: ``True``, pokud zbytek nese chunk ``eXIf``, signaturu Exif nebo text GPS.
   :raises GpsStripError: Pokud je rozpočet práce nebo prohledaných bajtů vyčerpán.

.. py:function:: _process_png(buf, ctx)

   Projde chunky PNG; po úpravě chunku přepočítá jeho CRC.

   :param buf: Bajty souboru.
   :param ctx: Stav průchodu.
   :raises GpsStripError: Pokud je struktura chunků porušená.

.. py:function:: iter_boxes(buf, start, end, ctx)

   Postupně vypisuje boxy ISO BMFF v daném rozsahu (generátor, nic se nematerializuje).

   Počet boxů jednoho kontejneru je omezen (``_MAX_BOXES``); je-li předán stav průchodu, každý box se navíc
   započítá do souhrnného rozpočtu práce.

   :param buf: Bajty souboru.
   :param start: Pozice prvního boxu.
   :param end: Konec rozsahu.
   :param ctx: Stav průchodu, do jehož rozpočtu se boxy započítávají (nepovinné).
   :return: Generátor trojic ``(typ, začátek dat, konec boxu)``.
   :raises GpsStripError: Pokud je velikost boxu neplatná nebo je boxů příliš mnoho.

.. py:function:: _read_uint(buf, pos, size)

   Přečte big-endian celé číslo dané šířky (0 bajtů = 0).

   :param buf: Bajty souboru.
   :param pos: Pozice čtení.
   :param size: Šířka v bajtech.
   :return: Načtená hodnota.
   :raises GpsStripError: Pokud čtení vybočuje ze souboru.

.. py:function:: _heif_items(buf, meta_start, meta_end, ctx)

   Najde v boxu ``meta`` položky EXIF a XMP a jejich umístění v souboru.

   :param buf: Bajty souboru.
   :param meta_start: Začátek dat boxu ``meta`` (za hlavičkou boxu).
   :param meta_end: Konec boxu ``meta``.
   :param ctx: Stav průchodu (rozpočet práce).
   :return: Slovník ``{id položky: (druh, začátek, konec)}``; druh je ``"exif"`` nebo ``"xmp"``.
   :raises GpsStripError: Pokud je umístění takové položky nepodporované nebo porušené.

.. py:function:: _process_heif(buf, ctx)

   Zpracuje položky EXIF a XMP souboru HEIF/HEIC/AVIF; obrazová data se nečtou.

   :param buf: Bajty souboru.
   :param ctx: Stav průchodu.
   :raises GpsStripError: Pokud je struktura boxů porušená.

.. py:function:: _detect(data)

   Rozpozná formát podle začátku souboru.

   :param data: Obsah souboru.
   :return: ``"jpeg"``, ``"png"``, ``"tiff"`` nebo ``"heif"``.
   :raises GpsStripError: Pokud formát není podporován.

.. py:function:: _scan(buf, kind, ctx)

   Spustí průchod odpovídající formátu.

   :param buf: Bajty souboru.
   :param kind: Formát vrácený :func:`_detect`.
   :param ctx: Stav průchodu.

.. py:function:: remove_gps_lossless(data)

   Odstraní GPS metadata z JPEG, PNG, TIFF nebo HEIF/HEIC/AVIF bez dekódování a překódování obrazu.

   Nejprve se soubor jen prohledá; bez GPS se vrátí beze změny a bez kopie. Při nálezu se pořídí
   jedna kopie, GPS se v ní přepíše na místě (délka souboru se nemění) a výsledek se znovu prohledá.

   :param data: Obsah souboru.
   :return: Dvojice ``(obsah, změněno)``; obsah je bez GPS, ``změněno`` je ``False`` u souboru bez GPS.
   :raises GpsStripError: Pokud soubor nelze rozebrat, nebo po úpravě v něm GPS zůstalo.

.. py:function:: _rationals(endian, field)

   Rozloží pole typu RATIONAL na seznam desetinných čísel.

   :param endian: Pořadí bajtů (``"<"`` nebo ``">"``).
   :param field: Trojice ``(typ pole, počet hodnot, bajty)`` z GPS IFD.
   :return: Seznam hodnot, nebo ``None`` při jiném typu, nulovém jmenovateli či zkráceném poli.

.. py:function:: _ascii(field)

   Vrátí text pole typu ASCII bez koncové nuly.

   :param field: Trojice ``(typ pole, počet hodnot, bajty)``, nebo ``None``.
   :return: Text, nebo ``None``, pokud pole chybí či není ASCII.

.. py:function:: _degrees(endian, values, tag, ref_tag, positive, negative, limit)

   Převede souřadnici ve stupních, minutách a vteřinách na desetinné stupně.

   :param endian: Pořadí bajtů.
   :param values: Záznamy GPS IFD.
   :param tag: Tag souřadnice (šířka ``2``, délka ``4``).
   :param ref_tag: Tag světové strany (``1`` resp. ``3``).
   :param positive: Označení kladné strany (``N`` resp. ``E``).
   :param negative: Označení záporné strany (``S`` resp. ``W``).
   :param limit: Nejvyšší povolená absolutní hodnota ve stupních.
   :return: Desetinné stupně, nebo ``None``, pokud je údaj neúplný nebo mimo rozsah.

.. py:function:: _position_from_ifd(endian, values)

   Sestaví polohu z jednoho GPS IFD.

   Položka se zahodí, pokud ``GPSStatus`` hlásí neplatné měření (``V``) nebo pokud je poloha přesně
   ``0, 0`` (typická hodnota fotoaparátu, který nezískal signál).

   :param endian: Pořadí bajtů.
   :param values: Záznamy GPS IFD.
   :return: Poloha, nebo ``None``, pokud IFD použitelnou polohu nenese.

.. py:function:: read_gps_position(data)

   Přečte polohu z GPS metadat fotografie (EXIF v JPEG, PNG, TIFF a HEIF/HEIC/AVIF), aniž by cokoli měnila.

   Obraz se nedekóduje. Funkce je určena k vytěžení polohy PŘED odstraněním GPS
   (:func:`remove_gps_lossless`); pro ověření, že soubor GPS neobsahuje, slouží jen ta druhá.
   Vrací první použitelnou polohu v pořadí, v jakém jsou GPS IFD v souboru. GPS uložené jen v XMP se nečte.

   :param data: Obsah souboru.
   :return: Poloha, nebo ``None``, pokud soubor polohu nenese, je neplatná či ji nelze spolehlivě přečíst
       (nepodporovaný nebo poškozený soubor). Funkce nikdy nevyvolá :class:`GpsStripError`.

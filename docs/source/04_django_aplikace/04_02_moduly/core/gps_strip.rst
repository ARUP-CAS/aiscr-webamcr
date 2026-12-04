CORE gps_strip
==============

Modul gps_strip.

Přehled modulu
--------------

Bezeztrátové odstranění GPS metadat z fotografií na úrovni bajtů (issue #4229).

Obrazová data se nikdy nedekódují ani nekódují. Všechny úpravy se dělají přímo v bajtech souboru
a zachovávají jeho délku, takže pixely, kvantizační tabulky, podvzorkování, komprese, barevný profil
i ostatní metadata zůstanou shodná s originálem. Odstraňuje se jen:

* ukazatel na GPS IFD (tag ``0x8825``) a obsah GPS IFD včetně jeho hodnot uložených mimo záznam,
* XMP, které obsahuje řetězec ``GPS`` (JPEG APP1, PNG ``iTXt``, TIFF tag ``0x02BC``).

Podporované formáty: JPEG (včetně obrázků připojených za koncem hlavního obrazu a miniatury v EXIF),
PNG, TIFF (všechny snímky řetězu IFD) a HEIF/HEIC/AVIF (položky EXIF a XMP v boxu ``meta``). Cokoli, co nelze spolehlivě rozebrat, vyvolá
:class:`GpsStripError`; funkce nikdy nevrací soubor, o němž by nebylo prokázáno, že GPS neobsahuje.

Před odstraněním GPS lze polohu vytěžit funkcí :func:`read_gps_position` (např. pro předvyplnění polohy nálezu,
issue #4301); čtení je best-effort, nic nemění a nikdy nevyvolá výjimku.

Třídy
------

.. py:class:: GpsStripError

   Soubor nelze spolehlivě zbavit GPS metadat, nebo jej nelze rozebrat.


.. py:class:: _Context

   Stav jednoho průchodu souborem.

   :param edit: Zda se nalezená GPS data i přepisují, nebo se jen počítají.
   :param collect: Zda se obsah nalezených GPS IFD navíc ukládá do ``gps_ifds`` (čtení polohy).

   **Metody:**

   .. py:method:: __init__()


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

   .. py:method:: _inline_value()

      Vrátí hodnotu pole uloženou přímo v záznamu (typ SHORT je zarovnán na začátek pole).

      :param entry: Absolutní pozice 12bajtového záznamu IFD.
      :param type_id: Typ pole TIFF.
      :return: Celočíselná hodnota.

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

      :param offset: Offset IFD od začátku TIFF bloku.
      :param queue: Fronta IFD k projití; doplní se do ní vnořené SubIFD.
      :return: Offset dalšího IFD v řetězu (0 na konci).

   .. py:method:: _process_thumbnail()

      Projde JPEG miniaturu uloženou v EXIF, která může mít vlastní EXIF s GPS.

      :param offset: Offset miniatury od začátku TIFF bloku.
      :param length: Délka miniatury v bajtech.

   .. py:method:: _read_gps_ifd()

      Přečte záznamy GPS IFD bez jakékoli úpravy.

      :param offset: Offset GPS IFD od začátku TIFF bloku.
      :return: Slovník ``{tag: (typ pole, počet hodnot, bajty hodnoty)}``.
      :raises GpsStripError: Pokud IFD nebo jeho hodnoty vybočují z bloku.

   .. py:method:: _wipe_gps_ifd()

      Vynuluje GPS IFD i hodnoty, na které odkazuje.

      :param offset: Offset GPS IFD od začátku TIFF bloku.

   .. py:method:: _remove_entry()

      Vyjme záznam z IFD posunem následujících záznamů; ostatní offsety zůstanou platné.

      Uvolněných 12 bajtů na konci IFD (za ukazatelem na další IFD, pokud existuje) se vynuluje. Čtečky tolerují mezeru,
      protože IFD i jeho data se dohledávají podle absolutních offsetů.

      :param base: Absolutní pozice počtu záznamů IFD.
      :param index: Pořadí odstraňovaného záznamu.
      :param count: Dosavadní počet záznamů IFD.


.. py:class:: GpsPosition

   Poloha přečtená z GPS metadat fotografie.

   :param latitude: Zeměpisná šířka ve stupních, kladná na sever (-90 až 90).
   :param longitude: Zeměpisná délka ve stupních, kladná na východ (-180 až 180).
   :param altitude: Nadmořská výška v metrech (záporná pod hladinou moře), pokud je v souboru.
   :param datum: Geodetický systém z tagu ``GPSMapDatum`` (obvykle ``WGS-84``), pokud je v souboru.


Funkce
------

.. py:function:: _xmp_has_gps(data)

   Zjistí, zda XMP obsahuje řetězec GPS v kterémkoli z kódování povolených pro XMP.

   XMP smí být kromě UTF-8 i UTF-16 a UTF-32; v nich se text ``GPS`` neobjeví jako sousední bajty ASCII.

   :param data: Bajty XMP paketu (``bytes`` nebo ``bytearray``).
   :return: ``True``, pokud paket řetězec GPS nese.

.. py:function:: _scan_jpeg(buf, start, end, ctx)

   Projde markery jednoho JPEG a zpracuje segmenty APP1 s EXIF a XMP.

   :param buf: Bajty souboru.
   :param start: Pozice SOI markeru.
   :param end: Horní mez prohledávání.
   :param ctx: Stav průchodu.
   :return: Pozice těsně za EOI, nebo ``end`` u souboru bez EOI.
   :raises GpsStripError: Pokud je struktura segmentů porušená.

.. py:function:: _process_app1(buf, marker_pos, payload, payload_end, ctx)

   Zpracuje segment APP1 podle jeho identifikátoru.

   XMP s GPS se neodstraňuje vyjmutím (změnila by se délka souboru a offsety MPF), ale přetypuje na
   nepoužívaný segment APP15 a vynuluje; délka souboru zůstane stejná.

   :param buf: Bajty souboru.
   :param marker_pos: Pozice bajtu ``FF`` markeru.
   :param payload: Pozice začátku dat segmentu.
   :param payload_end: Pozice konce segmentu.
   :param ctx: Stav průchodu.

.. py:function:: _process_jpeg(buf, ctx)

   Zpracuje hlavní JPEG a obrazy připojené za jeho EOI (MPF, náhledy, gain mapy).

   Připojená data, která se jako JPEG nedají rozebrat (například video u „motion photo"), se přeskočí, pokud
   za neplatným kandidátem neleží EXIF nebo XMP. Počet pokusů je omezen (``_MAX_TRAILING_CANDIDATES``).

   :param buf: Bajty souboru.
   :param ctx: Stav průchodu.

.. py:function:: _inflate_limited(data, ctx)

   Rozbalí zlib data s omezením výstupu na jeden chunk i na celý průchod souborem.

   :param data: Komprimovaná data.
   :param ctx: Stav průchodu; započítává se do něj souhrn rozbalených bajtů.
   :return: Rozbalená data.
   :raises GpsStripError: Pokud výstup přesáhne rozpočet, nebo jsou data neplatná či neúplná.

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

.. py:function:: _trailer_may_carry_gps(trailer)

   Zjistí, zda data za koncem PNG (IEND) vypadají jako metadata s možným GPS.

   Dekodéry data za IEND ignorují, ale jiné nástroje je čtou. Pokud se zbytek nedá rozebrat po chuncích
   a obsahuje EXIF nebo text GPS, nelze o souboru prohlásit, že GPS neobsahuje.

   :param trailer: Bajty za posledním rozebraným chunkem.
   :return: ``True``, pokud zbytek nese chunk ``eXIf``, signaturu Exif nebo text GPS.

.. py:function:: _process_png(buf, ctx)

   Projde chunky PNG; po úpravě chunku přepočítá jeho CRC.

   :param buf: Bajty souboru.
   :param ctx: Stav průchodu.
   :raises GpsStripError: Pokud je struktura chunků porušená.

.. py:function:: iter_boxes(buf, start, end)

   Vypíše boxy ISO BMFF v daném rozsahu.

   :param buf: Bajty souboru.
   :param start: Pozice prvního boxu.
   :param end: Konec rozsahu.
   :return: Seznam trojic ``(typ, začátek dat, konec boxu)``.
   :raises GpsStripError: Pokud je velikost boxu neplatná.

.. py:function:: _read_uint(buf, pos, size)

   Přečte big-endian celé číslo dané šířky (0 bajtů = 0).

   :param buf: Bajty souboru.
   :param pos: Pozice čtení.
   :param size: Šířka v bajtech.
   :return: Načtená hodnota.
   :raises GpsStripError: Pokud čtení vybočuje ze souboru.

.. py:function:: _heif_items(buf, meta_start, meta_end)

   Najde v boxu ``meta`` položky EXIF a XMP a jejich umístění v souboru.

   :param buf: Bajty souboru.
   :param meta_start: Začátek dat boxu ``meta`` (za hlavičkou boxu).
   :param meta_end: Konec boxu ``meta``.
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

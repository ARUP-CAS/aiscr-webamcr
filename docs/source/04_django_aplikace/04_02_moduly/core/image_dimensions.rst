CORE image_dimensions
=====================

Modul image_dimensions.

.. py:currentmodule:: core.image_dimensions

Přehled modulu
--------------

Zjištění rozměrů obrázku z hlavičky souboru bez dekódování obrazu (issue #4229).

Rozměr se čte přímo z bajtů (JPEG ``SOFn``, PNG ``IHDR``, TIFF tagy 256/257, HEIF ``ispe``), takže ani
velmi velký obrázek nezabere paměť ani čas a nenarazí na ochranu Pillow před dekompresními bombami.

Funkce
------

.. py:function:: _jpeg_size(data)

   Najde první rámec JPEG (``SOFn``) a vrátí jeho rozměr.

   :param data: Bajty souboru.
   :return: Dvojice ``(šířka, výška)``, nebo ``None``.

.. py:function:: _png_size(data)

   Vrátí rozměr PNG z chunku ``IHDR``.

   :param data: Bajty souboru.
   :return: Dvojice ``(šířka, výška)``, nebo ``None``.

.. py:function:: _tiff_size(data)

   Vrátí největší rozměr ze všech snímků TIFF (řetěz IFD i podsnímky ``SubIFDs``).

   :param data: Bajty souboru.
   :return: Dvojice ``(šířka, výška)`` s největší šířkou a největší výškou, nebo ``None``.

.. py:function:: _heif_size(data, limit)

   Vrátí největší rozměr z boxů ``ispe`` (rozměry obrazových položek HEIF).

   :param data: Bajty souboru.
   :param limit: Nejdelší povolená strana; při chybě rozboru se přečtený rozměr vrátí, jen pokud ji překračuje.
   :return: Dvojice ``(šířka, výška)`` (jedna strana smí být nulová, rozhoduje delší), nebo ``None``, pokud hlavička
       žádný nenulový ``ispe`` nenese.
   :raises GpsStripBudgetError: Pokud se vyčerpal rozpočet práce dřív, než se prokázalo překročení ``limit``.
   :raises GpsStripError: Pokud je struktura boxů porušená a dosud přečtený rozměr ``limit`` nepřekračuje;
       :func:`image_dimensions` tuto chybu převede na ``None``.

.. py:function:: image_dimensions(data, limit)

   Zjistí rozměr obrázku JPEG, PNG, TIFF nebo HEIF z hlavičky, aniž by se obraz dekódoval.

   :param data: Obsah souboru (``bytes``, ``bytearray`` nebo ``memoryview``).
   :param limit: Limit strany, proti kterému se u HEIF posuzuje nedočtená hlavička (viz :func:`exceeds_max_side`).
   :return: Dvojice ``(šířka, výška)`` v pixelech; ``None``, pokud formát není rozpoznán nebo hlavičku
       nelze přečíst (poškozený soubor, jiný typ souboru).
   :raises GpsStripBudgetError: Pokud se u HEIF vyčerpal rozpočet práce dřív, než se prokázalo překročení ``limit``.

.. py:function:: exceeds_max_side(data, limit)

   Zjistí, zda je některá strana obrázku delší než limit.

   :param data: Obsah souboru.
   :param limit: Nejdelší povolená strana v pixelech.
   :return: ``True`` při prokázaném překročení a také tehdy, když hlavičku HEIF nelze v rozpočtu práce přečíst
       (obrovský počet boxů) a už přečtený rozměr ``limit`` nepřekračuje; u jinak nerozpoznaného rozměru ``False``.

.. py:function:: _jpeg_scan_count(data, limit)

   Spočítá skeny (segmenty ``SOS``) hlavního obrazu JPEG; miniatury uvnitř segmentů se nezapočítávají.

   :param data: Bajty JPEG.
   :param limit: Při dosažení tohoto počtu se počítání zastaví.
   :return: Počet skenů (nejvýše ``limit``).

.. py:function:: _check_jpeg_pixels(opened, data)

   Ověří počet pixelů JPEG proti stropům pro náhled (obecnému a pro progresivní kódování).

   :param opened: Otevřený, dosud nedekódovaný JPEG.
   :param data: Bajty JPEG; slouží k rozpoznání víceskenového (nikoli progresivního) kódování u velkých obrazů.
   :raises Image.DecompressionBombError: Pokud JPEG strop překračuje.

.. py:function:: open_for_thumbnail(image)

   Otevře obrázek pro generování náhledu; JPEG i nad limitem Pillow, aby šel zmenšit přes ``Image.draft``.

   Pillow kontroluje ``Image.MAX_IMAGE_PIXELS`` už v ``Image.open`` (nad dvojnásobkem limitu vyvolá
   ``DecompressionBombError`` a obraz nevrátí, takže nejde zavolat ``draft``). U JPEG se proto při této chybě
   soubor otevře přímo přes ``JpegImageFile``, který kontrolu nedělá, a uplatní se vlastní strop
   ``THUMB_JPEG_MAX_PIXELS``. JPEG se dekóduje až při ``Image.thumbnail`` (``draft`` jej čte rovnou
   v měřítku 1/8), takže baseline JPEG stojí desítky MB i u stovek Mpx. U progresivního JPEG to neplatí
   (dekodér drží koeficienty celého obrazu), proto pro něj platí nižší strop
   ``THUMB_PROGRESSIVE_JPEG_MAX_PIXELS``. Stejný strop platí pro víceskenový baseline JPEG (Pillow ho neoznačí jako
   progresivní, proto se u velkých obrazů spočítají segmenty ``SOS``).

   Ostatní formáty se dekódují celé, proto se u nich po otevření (jen hlavička) hlídá práh
   ``MAX_THUMBNAIL_PIXELS``. Platí i pro formáty, jejichž rozměr známe jen z Pillow (např. BMP).

   :param image: Binární obsah obrázku (``BytesIO``).
   :return: Otevřený, dosud nedekódovaný obrázek.
   :raises Image.DecompressionBombError: Pokud obrázek překročí příslušný limit pixelů.

.. py:function:: draft_for_thumbnail(opened, edge)

   Zmenší JPEG při dekódování stejně jako ``Image.thumbnail`` a ověří, kolik pixelů se po zmenšení opravdu načte.

   ``Image.thumbnail`` volá ``draft`` s dvojnásobkem cílové hrany (výchozí ``reducing_gap=2.0``) a Pillow volí
   měřítko podle kratší strany. U obrazu s extrémním poměrem stran (např. 65535 × 3199) tak měřítko zůstane 1
   a dekódoval by se celý obraz. Po zmenšení proto platí stejný strop ``MAX_THUMBNAIL_PIXELS`` jako u ostatních
   formátů. Následné ``Image.thumbnail`` už ``draft`` znovu nemění. Jiné formáty než JPEG se nemění.

   :param opened: Obrázek z :func:`open_for_thumbnail` (dosud nedekódovaný).
   :param edge: Nejdelší hrana náhledu v pixelech (stejná, jakou dostane ``Image.thumbnail``).
   :return: Týž obrázek, u JPEG nastavený na dekódování ve zmenšeném měřítku.
   :raises Image.DecompressionBombError: Pokud by se ani po zmenšení nevešel pod ``MAX_THUMBNAIL_PIXELS``.

CORE image_dimensions
=====================

Modul image_dimensions.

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

   Vrátí největší rozměr ze všech snímků TIFF (řetěz IFD).

   :param data: Bajty souboru.
   :return: Dvojice ``(šířka, výška)`` s největší šířkou a největší výškou, nebo ``None``.

.. py:function:: _heif_size(data)

   Vrátí největší rozměr z boxů ``ispe`` (rozměry obrazových položek HEIF).

   :param data: Bajty souboru.
   :return: Dvojice ``(šířka, výška)``, nebo ``None``.

.. py:function:: image_dimensions(data)

   Zjistí rozměr obrázku JPEG, PNG, TIFF nebo HEIF z hlavičky, aniž by se obraz dekódoval.

   :param data: Obsah souboru (``bytes``, ``bytearray`` nebo ``memoryview``).
   :return: Dvojice ``(šířka, výška)`` v pixelech; ``None``, pokud formát není rozpoznán nebo hlavičku
       nelze přečíst (poškozený soubor, jiný typ souboru).

.. py:function:: exceeds_max_side(data, limit)

   Zjistí, zda je některá strana obrázku delší než limit.

   :param data: Obsah souboru.
   :param limit: Nejdelší povolená strana v pixelech.
   :return: ``True`` jen při prokázaném překročení; u nerozpoznaného rozměru ``False``.

.. py:function:: exceeds_max_pixels(data, limit)

   Zjistí, zda má obrázek více pixelů než limit (šířka krát výška).

   :param data: Obsah souboru.
   :param limit: Nejvyšší povolený počet pixelů.
   :return: ``True`` jen při prokázaném překročení; u nerozpoznaného rozměru ``False``.

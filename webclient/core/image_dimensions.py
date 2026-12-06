"""
Zjištění rozměrů obrázku z hlavičky souboru bez dekódování obrazu (issue #4229).

Rozměr se čte přímo z bajtů (JPEG ``SOFn``, PNG ``IHDR``, TIFF tagy 256/257, HEIF ``ispe``), takže ani
velmi velký obrázek nezabere paměť ani čas a nenarazí na ochranu Pillow před dekompresními bombami.
"""

import struct

from core.gps_strip import GpsStripError, iter_boxes
from PIL import Image, JpegImagePlugin

#: Nejdelší povolená strana obrázku v pixelech u fotografií PAS (pravidlo pro uživatele).
PAS_MAX_IMAGE_SIDE_PX = 20000
#: Nejvyšší počet pixelů obrázku, u něhož se ještě generuje náhled (ochrana paměti); větší obrázek dostane ikonu.
MAX_THUMBNAIL_PIXELS = 200_000_000
#: Strop počtu pixelů JPEG, u něhož se ještě generuje náhled (dekóduje se zmenšeně přes ``Image.draft``).
THUMB_JPEG_MAX_PIXELS = 1_000_000_000
#: Strop počtu pixelů progresivního JPEG, u něhož se ještě generuje náhled. Progresivní JPEG má více skenů, takže
#: dekodér drží v paměti koeficienty celého obrazu a ``Image.draft`` paměť neušetří (zhruba 3 B/px u 4:2:0, 6 B/px
#: u 4:4:4; naměřeno +310 MB při 100 Mpx proti +11 MB u baseline JPEG).
THUMB_PROGRESSIVE_JPEG_MAX_PIXELS = 100_000_000

_MAX_TIFF_IFDS = 1000
#: Souhrnný počet záznamů IFD přes všechny snímky TIFF (brání práci s překrývajícími se poli záznamů).
_MAX_TIFF_TOTAL_ENTRIES = 1_000_000
_TIFF_TAG_SUB_IFDS = 0x014A
_MAX_TIFF_SUB_IFDS = 1000
_JPEG_SIGNATURE = b"\xff\xd8\xff"
#: Markery ``SOFn``; ``C4`` (DHT), ``C8`` (JPG) a ``CC`` (DAC) mezi nimi nejsou.
_JPEG_SOF = frozenset(set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC})
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _jpeg_size(data):
    """Najde první rámec JPEG (``SOFn``) a vrátí jeho rozměr.

    :param data: Bajty souboru.
    :return: Dvojice ``(šířka, výška)``, nebo ``None``.
    """
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker == 0xFF:
            pos += 1
        elif marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            pos += 2
        elif marker in _JPEG_SOF:
            if pos + 9 > len(data):
                return None
            height, width = struct.unpack(">HH", bytes(data[pos + 5 : pos + 9]))
            return width, height
        elif marker == 0xDA:
            return None
        else:
            pos += 2 + struct.unpack(">H", bytes(data[pos + 2 : pos + 4]))[0]
    return None


def _png_size(data):
    """Vrátí rozměr PNG z chunku ``IHDR``.

    :param data: Bajty souboru.
    :return: Dvojice ``(šířka, výška)``, nebo ``None``.
    """
    if bytes(data[12:16]) != b"IHDR" or len(data) < 24:
        return None
    return struct.unpack(">II", bytes(data[16:24]))


def _tiff_size(data):
    """Vrátí největší rozměr ze všech snímků TIFF (řetěz IFD i podsnímky ``SubIFDs``).

    :param data: Bajty souboru.
    :return: Dvojice ``(šířka, výška)`` s největší šířkou a největší výškou, nebo ``None``.
    """
    e = "<" if bytes(data[:2]) == b"II" else ">"
    queue = [struct.unpack(e + "I", bytes(data[4:8]))[0]]
    width = height = 0
    total_entries = 0
    seen = set()
    while queue and len(seen) < _MAX_TIFF_IFDS:
        offset = queue.pop()
        if not offset or offset in seen or offset + 2 > len(data):
            continue
        seen.add(offset)
        count = struct.unpack(e + "H", bytes(data[offset : offset + 2]))[0]
        total_entries += count
        if total_entries > _MAX_TIFF_TOTAL_ENTRIES:
            return None
        entries_end = offset + 2 + 12 * count
        if entries_end > len(data):
            continue
        for index in range(count):
            entry = offset + 2 + 12 * index
            tag, type_id, n = struct.unpack(e + "HHI", bytes(data[entry : entry + 8]))
            if tag == _TIFF_TAG_SUB_IFDS and type_id == 4 and 0 < n <= _MAX_TIFF_SUB_IFDS:
                total_entries += n
                if total_entries > _MAX_TIFF_TOTAL_ENTRIES:
                    return None
                if n == 1:
                    queue.append(struct.unpack(e + "I", bytes(data[entry + 8 : entry + 12]))[0])
                else:
                    pointer = struct.unpack(e + "I", bytes(data[entry + 8 : entry + 12]))[0]
                    if pointer + 4 * n <= len(data):
                        queue.extend(struct.unpack(e + "%dI" % n, bytes(data[pointer : pointer + 4 * n])))
                continue
            if tag not in (256, 257) or n != 1 or type_id not in (3, 4):
                continue
            if type_id == 3:
                value = struct.unpack(e + "H", bytes(data[entry + 8 : entry + 10]))[0]
            else:
                value = struct.unpack(e + "I", bytes(data[entry + 8 : entry + 12]))[0]
            if tag == 256:
                width = max(width, value)
            else:
                height = max(height, value)
        if entries_end + 4 <= len(data):
            queue.append(struct.unpack(e + "I", bytes(data[entries_end : entries_end + 4]))[0])
    return (width, height) if width and height else None


def _heif_size(data):
    """Vrátí největší rozměr z boxů ``ispe`` (rozměry obrazových položek HEIF).

    :param data: Bajty souboru.
    :return: Dvojice ``(šířka, výška)``, nebo ``None``.
    """
    width = height = 0
    for box_type, begin, finish in iter_boxes(data, 0, len(data)):
        if box_type != b"meta":
            continue
        for inner_type, inner_begin, inner_end in iter_boxes(data, begin + 4, finish):
            if inner_type != b"iprp":
                continue
            for prop_type, prop_begin, prop_end in iter_boxes(data, inner_begin, inner_end):
                if prop_type != b"ipco":
                    continue
                for leaf_type, leaf_begin, leaf_end in iter_boxes(data, prop_begin, prop_end):
                    if leaf_type == b"ispe" and leaf_end - leaf_begin >= 12:
                        w, h = struct.unpack(">II", bytes(data[leaf_begin + 4 : leaf_begin + 12]))
                        width, height = max(width, w), max(height, h)
    return (width, height) if width and height else None


def image_dimensions(data):
    """Zjistí rozměr obrázku JPEG, PNG, TIFF nebo HEIF z hlavičky, aniž by se obraz dekódoval.

    :param data: Obsah souboru (``bytes``, ``bytearray`` nebo ``memoryview``).
    :return: Dvojice ``(šířka, výška)`` v pixelech; ``None``, pokud formát není rozpoznán nebo hlavičku
        nelze přečíst (poškozený soubor, jiný typ souboru).
    """
    try:
        head = bytes(data[:12])
        if head.startswith(b"\xff\xd8\xff"):
            return _jpeg_size(data)
        if head.startswith(_PNG_SIGNATURE):
            return _png_size(data)
        if head[:4] in (b"II*\x00", b"MM\x00*"):
            return _tiff_size(data)
        if head[4:8] == b"ftyp":
            return _heif_size(data)
    except (struct.error, IndexError, GpsStripError):
        return None
    return None


def exceeds_max_side(data, limit=PAS_MAX_IMAGE_SIDE_PX):
    """Zjistí, zda je některá strana obrázku delší než limit.

    :param data: Obsah souboru.
    :param limit: Nejdelší povolená strana v pixelech.
    :return: ``True`` jen při prokázaném překročení; u nerozpoznaného rozměru ``False``.
    """
    size = image_dimensions(data)
    return size is not None and max(size) > limit


def _check_jpeg_pixels(opened):
    """Ověří počet pixelů JPEG proti stropům pro náhled (obecnému a pro progresivní kódování).

    :param opened: Otevřený, dosud nedekódovaný JPEG.
    :raises Image.DecompressionBombError: Pokud JPEG strop překračuje.
    """
    pixels = opened.width * opened.height
    if pixels > THUMB_JPEG_MAX_PIXELS:
        raise Image.DecompressionBombError(
            f"JPEG ({pixels} pixelů) překračuje limit náhledu {THUMB_JPEG_MAX_PIXELS} pixelů."
        )
    if opened.info.get("progressive") and pixels > THUMB_PROGRESSIVE_JPEG_MAX_PIXELS:
        raise Image.DecompressionBombError(
            f"Progresivní JPEG ({pixels} pixelů) překračuje limit náhledu "
            f"{THUMB_PROGRESSIVE_JPEG_MAX_PIXELS} pixelů."
        )


def open_for_thumbnail(image):
    """Otevře obrázek pro generování náhledu; JPEG i nad limitem Pillow, aby šel zmenšit přes ``Image.draft``.

    Pillow kontroluje ``Image.MAX_IMAGE_PIXELS`` už v ``Image.open`` (nad dvojnásobkem limitu vyvolá
    ``DecompressionBombError`` a obraz nevrátí, takže nejde zavolat ``draft``). U JPEG se proto při této chybě
    soubor otevře přímo přes ``JpegImageFile``, který kontrolu nedělá, a uplatní se vlastní strop
    ``THUMB_JPEG_MAX_PIXELS``. JPEG se dekóduje až při ``Image.thumbnail`` (``draft`` jej čte rovnou
    v měřítku 1/8), takže baseline JPEG stojí desítky MB i u stovek Mpx. U progresivního JPEG to neplatí
    (dekodér drží koeficienty celého obrazu), proto pro něj platí nižší strop
    ``THUMB_PROGRESSIVE_JPEG_MAX_PIXELS``. Víceskenový baseline JPEG, který Pillow neoznačí, se tím nezachytí.

    Ostatní formáty se dekódují celé, proto se u nich po otevření (jen hlavička) hlídá práh
    ``MAX_THUMBNAIL_PIXELS``. Platí i pro formáty, jejichž rozměr známe jen z Pillow (např. BMP).

    :param image: Binární obsah obrázku (``BytesIO``).
    :return: Otevřený, dosud nedekódovaný obrázek.
    :raises Image.DecompressionBombError: Pokud obrázek překročí příslušný limit pixelů.
    """
    try:
        opened = Image.open(image)
    except Image.DecompressionBombError:
        image.seek(0)
        if bytes(image.read(len(_JPEG_SIGNATURE))) != _JPEG_SIGNATURE:
            raise
        image.seek(0)
        opened = JpegImagePlugin.JpegImageFile(image)
        _check_jpeg_pixels(opened)
        return opened
    if opened.format == "JPEG":
        _check_jpeg_pixels(opened)
    elif opened.width * opened.height > MAX_THUMBNAIL_PIXELS:
        raise Image.DecompressionBombError(
            f"Obrázek ({opened.width * opened.height} pixelů) překračuje limit náhledu {MAX_THUMBNAIL_PIXELS} pixelů."
        )
    return opened

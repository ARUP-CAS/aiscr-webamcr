"""
Zjištění rozměrů obrázku z hlavičky souboru bez dekódování obrazu (issue #4229).

Rozměr se čte přímo z bajtů (JPEG ``SOFn``, PNG ``IHDR``, TIFF tagy 256/257, HEIF ``ispe``), takže ani
velmi velký obrázek nezabere paměť ani čas a nenarazí na ochranu Pillow před dekompresními bombami.
"""

import struct

from core.gps_strip import _JPEG_MARKER_RE as _JPEG_MARKER_AFTER_FF
from core.gps_strip import _JPEG_SOI as _JPEG_SIGNATURE
from core.gps_strip import _MAX_SUB_IFDS as _MAX_TIFF_SUB_IFDS
from core.gps_strip import _MAX_TOTAL_ENTRIES as _MAX_TIFF_TOTAL_ENTRIES
from core.gps_strip import (
    _PNG_SIGNATURE,
    MAX_IFDS,
    TAG_SUB_IFDS,
    GpsStripBudgetError,
    GpsStripError,
    iter_boxes,
    new_budget,
)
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

#: Nejvyšší počet segmentů JPEG, které čtečka rozměru projde (stejný řád jako rozpočet práce ``gps_strip``).
_MAX_JPEG_SEGMENTS = 500_000
#: Markery ``SOFn``; ``C4`` (DHT), ``C8`` (JPG) a ``CC`` (DAC) mezi nimi nejsou.
_JPEG_SOF = frozenset(set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC})


def _jpeg_size(data):
    """Najde první rámec JPEG (``SOFn``) a vrátí jeho rozměr.

    :param data: Bajty souboru.
    :return: Dvojice ``(šířka, výška)``, nebo ``None``.
    """
    pos = 2
    segments = 0
    while pos + 4 <= len(data):
        segments += 1
        if segments > _MAX_JPEG_SEGMENTS:
            return None
        if data[pos] != 0xFF:
            # Bajty mezi segmenty, které nejsou markerem, Pillow i ``gps_strip`` přeskočí; jinak by jeden takový bajt
            # skryl rámec a obešel limit strany.
            found = _JPEG_MARKER_AFTER_FF.search(data, pos)
            if found is None:
                return None
            pos = found.start()
            continue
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
        elif marker == 0xD9:
            pos += 2  # EOI před prvním rámcem Pillow přeskočí a čte dál, proto i tady
        elif marker == 0xDA:
            return None  # začátek dat bez rámce: za ním už rámec nehledáme
        elif marker == 0x00:
            pos += 2  # vyplněný bajt mimo entropická data není segment s délkou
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
    size = len(data)
    # Každá hodnota offsetu se posoudí jen jednou (``known``): do fronty jdou jen nové platné offsety a už viděné
    # nebo neplatné hodnoty se z dalších polí SubIFD odfiltrují množinovou operací bez smyčky v Pythonu. Fronta ani
    # ``known`` tak nikdy nemají víc prvků, než kolik různých hodnot soubor nese, a stejné pole se čte jen jednou.
    queue = []
    known = set()
    arrays = set()

    def enqueue(offsets):
        fresh = set(offsets)
        fresh.difference_update(known)
        known.update(fresh)
        queue.extend(candidate for candidate in fresh if candidate and candidate + 2 <= size)

    enqueue(struct.unpack(e + "I", bytes(data[4:8])))
    width = height = 0
    total_entries = 0
    visited = 0
    while queue and visited < MAX_IFDS:
        offset = queue.pop()
        visited += 1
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
            if tag == TAG_SUB_IFDS and type_id in (4, 13) and 0 < n <= _MAX_TIFF_SUB_IFDS:
                total_entries += n
                if total_entries > _MAX_TIFF_TOTAL_ENTRIES:
                    return None
                if n == 1:
                    enqueue(struct.unpack(e + "I", bytes(data[entry + 8 : entry + 12])))
                else:
                    pointer = struct.unpack(e + "I", bytes(data[entry + 8 : entry + 12]))[0]
                    if pointer + 4 * n <= size and (pointer, n) not in arrays:
                        # Celé pole jedním voláním; do fronty se dostanou jen nové platné offsety.
                        arrays.add((pointer, n))
                        enqueue(struct.unpack(e + "%dI" % n, bytes(data[pointer : pointer + 4 * n])))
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
        if entries_end + 4 <= size:
            enqueue(struct.unpack(e + "I", bytes(data[entries_end : entries_end + 4])))
    return (width, height) if width and height else None


def _heif_size(data, limit=PAS_MAX_IMAGE_SIDE_PX):
    """Vrátí největší rozměr z boxů ``ispe`` (rozměry obrazových položek HEIF).

    :param data: Bajty souboru.
    :param limit: Nejdelší povolená strana; při chybě rozboru se přečtený rozměr vrátí, jen pokud ji překračuje.
    :return: Dvojice ``(šířka, výška)`` (jedna strana smí být nulová, rozhoduje delší), nebo ``None``, pokud hlavička
        žádný nenulový ``ispe`` nenese.
    :raises GpsStripBudgetError: Pokud se vyčerpal rozpočet práce dřív, než se prokázalo překročení ``limit``.
    :raises GpsStripError: Pokud je struktura boxů porušená a dosud přečtený rozměr ``limit`` nepřekračuje;
        :func:`image_dimensions` tuto chybu převede na ``None``.
    """
    sizes = []
    budget = new_budget()  # jeden rozpočet práce pro všechny úrovně vnoření
    try:
        for box_type, begin, finish in iter_boxes(data, 0, len(data), budget):
            if box_type != b"meta":
                continue
            for inner_type, inner_begin, inner_end in iter_boxes(data, begin + 4, finish, budget):
                if inner_type != b"iprp":
                    continue
                for prop_type, prop_begin, prop_end in iter_boxes(data, inner_begin, inner_end, budget):
                    if prop_type != b"ipco":
                        continue
                    for leaf_type, leaf_begin, leaf_end in iter_boxes(data, prop_begin, prop_end, budget):
                        if leaf_type == b"ispe" and leaf_end - leaf_begin >= 12:
                            sizes.append(struct.unpack(">II", bytes(data[leaf_begin + 4 : leaf_begin + 12])))
    except GpsStripError:
        # Vyčerpaný rozpočet ani vadný box za ``ispe`` nesmí smazat už prokázané překročení limitu. Jinak se hlavička
        # nedočetla: vyčerpání rozpočtu volající odmítne, strukturální chybu převede na ``None``.
        if not any(max(size) > limit for size in sizes):
            raise
    width = max((w for w, _ in sizes), default=0)
    height = max((h for _, h in sizes), default=0)
    # Nulová strana nesmí skrýt druhou, která limit překračuje.
    return (width, height) if width or height else None


def image_dimensions(data, limit=PAS_MAX_IMAGE_SIDE_PX):
    """Zjistí rozměr obrázku JPEG, PNG, TIFF nebo HEIF z hlavičky, aniž by se obraz dekódoval.

    :param data: Obsah souboru (``bytes``, ``bytearray`` nebo ``memoryview``).
    :param limit: Limit strany, proti kterému se u HEIF posuzuje nedočtená hlavička (viz :func:`exceeds_max_side`).
    :return: Dvojice ``(šířka, výška)`` v pixelech; ``None``, pokud formát není rozpoznán nebo hlavičku
        nelze přečíst (poškozený soubor, jiný typ souboru).
    :raises GpsStripBudgetError: Pokud se u HEIF vyčerpal rozpočet práce dřív, než se prokázalo překročení ``limit``.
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
            return _heif_size(data, limit)
    except GpsStripBudgetError:
        raise
    except (struct.error, IndexError, GpsStripError):
        return None
    return None


def exceeds_max_side(data, limit=PAS_MAX_IMAGE_SIDE_PX):
    """Zjistí, zda je některá strana obrázku delší než limit.

    :param data: Obsah souboru.
    :param limit: Nejdelší povolená strana v pixelech.
    :return: ``True`` při prokázaném překročení a také tehdy, když hlavičku HEIF nelze v rozpočtu práce přečíst
        (obrovský počet boxů) a už přečtený rozměr ``limit`` nepřekračuje; u jinak nerozpoznaného rozměru ``False``.
    """
    try:
        size = image_dimensions(data, limit)
    except GpsStripBudgetError:
        return True
    return size is not None and max(size) > limit


def _jpeg_scan_count(data, limit=2):
    """Spočítá skeny (segmenty ``SOS``) hlavního obrazu JPEG; miniatury uvnitř segmentů se nezapočítávají.

    :param data: Bajty JPEG.
    :param limit: Při dosažení tohoto počtu se počítání zastaví.
    :return: Počet skenů (nejvýše ``limit``).
    """
    pos = 2
    scans = 0
    steps = 0
    while scans < limit:
        steps += 1
        if steps > _MAX_JPEG_SEGMENTS:
            return limit  # příliš mnoho markerů: konzervativně se bere jako progresivní kódování
        marker = _JPEG_MARKER_AFTER_FF.search(data, pos)
        if marker is None:
            break
        code = data[marker.start() + 1]
        if code == 0xD9:
            if scans == 0:
                pos = marker.end()  # EOI před prvním skenem Pillow přeskočí (viz ``_jpeg_size``)
                continue
            break
        if code in (0x01, 0xD8):
            pos = marker.end()
            continue
        if marker.end() + 2 > len(data):
            break
        length = struct.unpack(">H", bytes(data[marker.end() : marker.end() + 2]))[0]
        if code == 0xDA:
            scans += 1
        pos = marker.end() + max(length, 2)
    return scans


def _check_jpeg_pixels(opened, data=None):
    """Ověří počet pixelů JPEG proti stropům pro náhled (obecnému a pro progresivní kódování).

    :param opened: Otevřený, dosud nedekódovaný JPEG.
    :param data: Bajty JPEG; slouží k rozpoznání víceskenového (nikoli progresivního) kódování u velkých obrazů.
    :raises Image.DecompressionBombError: Pokud JPEG strop překračuje.
    """
    pixels = opened.width * opened.height
    if pixels > THUMB_JPEG_MAX_PIXELS:
        raise Image.DecompressionBombError(
            f"JPEG ({pixels} pixelů) překračuje limit náhledu {THUMB_JPEG_MAX_PIXELS} pixelů."
        )
    multi_scan = (
        data is not None and pixels > THUMB_PROGRESSIVE_JPEG_MAX_PIXELS and _jpeg_scan_count(data) > 1
    )  # víceskenový baseline JPEG drží koeficienty celého obrazu stejně jako progresivní
    if (opened.info.get("progressive") or multi_scan) and pixels > THUMB_PROGRESSIVE_JPEG_MAX_PIXELS:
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
    ``THUMB_PROGRESSIVE_JPEG_MAX_PIXELS``. Stejný strop platí pro víceskenový baseline JPEG (Pillow ho neoznačí jako
    progresivní, proto se u velkých obrazů spočítají segmenty ``SOS``).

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
        _check_jpeg_pixels(opened, image.getvalue())
        return opened
    if opened.format == "JPEG":
        _check_jpeg_pixels(
            opened,
            (image.getvalue() if opened.width * opened.height > THUMB_PROGRESSIVE_JPEG_MAX_PIXELS else None),
        )
    elif opened.width * opened.height > MAX_THUMBNAIL_PIXELS:
        raise Image.DecompressionBombError(
            f"Obrázek ({opened.width * opened.height} pixelů) překračuje limit náhledu {MAX_THUMBNAIL_PIXELS} pixelů."
        )
    return opened


def draft_for_thumbnail(opened, edge):
    """Zmenší JPEG při dekódování stejně jako ``Image.thumbnail`` a ověří, kolik pixelů se po zmenšení opravdu načte.

    ``Image.thumbnail`` volá ``draft`` s dvojnásobkem cílové hrany (výchozí ``reducing_gap=2.0``) a Pillow volí
    měřítko podle kratší strany. U obrazu s extrémním poměrem stran (např. 65535 × 3199) tak měřítko zůstane 1
    a dekódoval by se celý obraz. Po zmenšení proto platí stejný strop ``MAX_THUMBNAIL_PIXELS`` jako u ostatních
    formátů. Následné ``Image.thumbnail`` už ``draft`` znovu nemění. Jiné formáty než JPEG se nemění.

    :param opened: Obrázek z :func:`open_for_thumbnail` (dosud nedekódovaný).
    :param edge: Nejdelší hrana náhledu v pixelech (stejná, jakou dostane ``Image.thumbnail``).
    :return: Týž obrázek, u JPEG nastavený na dekódování ve zmenšeném měřítku.
    :raises Image.DecompressionBombError: Pokud by se ani po zmenšení nevešel pod ``MAX_THUMBNAIL_PIXELS``.
    """
    if opened.format != "JPEG":
        return opened
    opened.draft(None, (2 * edge, 2 * edge))
    if opened.width * opened.height > MAX_THUMBNAIL_PIXELS:
        raise Image.DecompressionBombError(
            f"JPEG ({opened.width * opened.height} pixelů po zmenšení) překračuje limit náhledu "
            f"{MAX_THUMBNAIL_PIXELS} pixelů."
        )
    return opened

"""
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
"""

import bisect
import logging
import re
import struct
import zlib
from dataclasses import dataclass

logger = logging.getLogger(__name__)

TAG_GPS_IFD = 0x8825
TAG_XMP = 0x02BC
TAG_SUB_IFDS = 0x014A
TAG_EXIF_IFD = 0x8769
TAG_INTEROP_IFD = 0xA005
TAG_THUMB_OFFSET = 0x0201
#: Dvojice tagů (offsety, velikosti) pruhů a dlaždic s obrazovými daty; zabírají bajty, do kterých metadata nesmějí zasahovat.
_IMAGE_DATA_TAG_PAIRS = ((273, 279), (324, 325))
_MAX_IMAGE_DATA_CHUNKS = 100_000
TAG_THUMB_LENGTH = 0x0202

#: Velikost jedné hodnoty v bajtech podle typu pole TIFF.
_TYPE_SIZES = {
    1: 1,
    2: 1,
    3: 2,
    4: 4,
    5: 8,
    6: 1,
    7: 1,
    8: 2,
    9: 4,
    10: 8,
    11: 4,
    12: 8,
    13: 4,
}

_JPEG_SOI = b"\xff\xd8\xff"
_JPEG_EOI = bytes([0xFF, 0xD9])
_JPEG_EXIF_PREFIX = b"Exif\x00\x00"
#: Signatura základního XMP; ve spojení s textem GPS za koncem JPEG znemožňuje prohlásit soubor za čistý.
_TRAILING_XMP_SIGNATURE = b"http://ns.adobe.com/xap/1.0/"
#: Signatura rozšířeného XMP; za koncem JPEG znemožňuje prohlásit soubor za čistý i bez souvislého textu GPS.
_TRAILING_XMP_EXTENSION_SIGNATURE = b"http://ns.adobe.com/xmp/extension/"
#: Začátky paketu XMP uloženého v profilu APP1 textového chunku PNG (se jmenným prostorem JPEG APP1 i bez něj).
_RAW_PROFILE_XMP_PREFIXES = (_TRAILING_XMP_SIGNATURE, b"<?xpacket", b"<x:xmpmeta")
_JPEG_XMP_PREFIXES = (b"http://ns.adobe.com/xap/1.0/\x00",)
#: Rozšířené XMP (extended XMP) se skládá z více segmentů APP1; text GPS může ležet na hranici dvou z nich, a proto
#: se segmenty se stejným GUID skládají a kontrolují jako celek (viz :func:`_finish_extended_xmp`).
_JPEG_XMP_EXTENSION_PREFIX = b"http://ns.adobe.com/xmp/extension/\x00"
_XMP_EXTENSION_GUID_SIZE = 32
_XMP_EXTENSION_HEADER_SIZE = len(_JPEG_XMP_EXTENSION_PREFIX) + _XMP_EXTENSION_GUID_SIZE + 8
_MAX_XMP_EXTENSION_GUIDS = 16
#: Další marker JPEG; přeskakuje vyplňovací ``FF``, vložené ``FF 00`` i restart markery uvnitř entropických dat.
_JPEG_MARKER_RE = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: Značky ``ftyp``, podle kterých se soubor považuje za HEIF/HEIC/AVIF (společná struktura boxů).
_HEIF_BRANDS = {
    b"heic",
    b"heix",
    b"hevc",
    b"hevx",
    b"heim",
    b"heis",
    b"hevm",
    b"hevs",
    b"mif1",
    b"msf1",
    b"avif",
    b"avis",
}

MAX_IFDS = 100000
#: Souhrnný počet záznamů IFD za celý průchod souborem (brání práci s překrývajícími se poli záznamů).
_MAX_TOTAL_ENTRIES = 1_000_000
#: Nejvyšší velikost jednoho rozbaleného textového chunku PNG a souhrn všech rozbalených chunků v jednom průchodu.
#: Tagy, které se ve zkráceném IFD v řetězu nesmějí objevit: nesou GPS, XMP, ukazatele na další IFD, miniaturu
#: nebo obrazová data, jež by zůstala neprohlédnutá nebo bez ochrany.
_UNSCANNABLE_TRUNCATED_TAGS = frozenset(
    {
        TAG_GPS_IFD,
        TAG_XMP,
        TAG_EXIF_IFD,
        TAG_INTEROP_IFD,
        TAG_SUB_IFDS,
        TAG_THUMB_OFFSET,
        TAG_THUMB_LENGTH,
    }
    | {tag for pair in _IMAGE_DATA_TAG_PAIRS for tag in pair}
)
_MAX_PNG_TEXT_BYTES = 16 * 1024 * 1024
_MAX_PNG_INFLATED_TOTAL = 64 * 1024 * 1024
#: Řetězec GPS v kódování, v němž může být uložen XMP (UTF-8 a ASCII, UTF-16 a UTF-32 v obou pořadích bajtů).
_GPS_NEEDLES = tuple(
    "GPS".encode(encoding) for encoding in ("ascii", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be")
)
_MAX_THUMB_DEPTH = 3
#: Souhrn bajtů XMP, které se za jeden průchod smějí prohledat na text GPS (každý odlišný rozsah se prohledá jednou).
_MAX_XMP_SCAN_BYTES = 64 * 1024 * 1024
#: Souhrn bajtů miniatur, které se za celý průchod smějí prohledat (každá odlišná miniatura se prohledá jednou).
_MAX_THUMB_SCAN_BYTES = 8 * 1024 * 1024
#: Nejvyšší počet pokusů o rozbor JPEG za koncem hlavního obrazu (brání opakovanému prohledávání zbytku souboru).
_MAX_TRAILING_CANDIDATES = 64
_MAX_SUB_IFDS = 1000
#: Souhrnný rozpočet „práce“ mimo záznamy IFD (boxy HEIF, položky a extenty ``iloc``) za jeden průchod souborem.
_MAX_WORK = 500_000
#: Typy textových chunků PNG.
_PNG_TEXT_CHUNKS = (b"tEXt", b"zTXt", b"iTXt")
#: Nejvíc bajtů klíče textového chunku PNG, které se čtou (specifikace povoluje klíč dlouhý nejvýš 79 bajtů).
_PNG_KEY_PROBE = 80
#: Počet bajtů, jejichž prohledání se započítá jako jedna jednotka práce (``bytes.find`` přes zbytek souboru).
_SCAN_BYTES_PER_UNIT = 16384
#: Nejkratší rozsah, jehož pozice signatur se ukládají do mezipaměti; kratší rozsah se prohledá znovu levněji, než by
#: stálo držet záznam pro každou z mnoha drobných miniatur.
_SIGNATURE_CACHE_MIN_SPAN = 64 * 1024
#: Nejvyšší počet záznamů mezipaměti signatur za průchod (pojistka; dlouhých rozsahů s různým koncem je v souboru málo).
_SIGNATURE_CACHE_MAX_ENTRIES = 256
#: Velikost okna, v němž se prohledává XMP; delší rozsah (např. zbytek za koncem PNG) se nekopíruje celý.
_XMP_SCAN_WINDOW = 4 * 1024 * 1024
#: Překrytí oken, aby text GPS na hranici nebyl přehlédnut (nejdelší jehla je v UTF-32 pod 32 bajtů).
_XMP_SCAN_OVERLAP = 64
#: Jednotky práce za každý odlišný rozsah XMP; drobné rozsahy by jinak obešly rozpočet prohledaných bajtů.
_XMP_RANGE_WORK = 8
#: Nejvyšší počet boxů jednoho kontejneru ISO BMFF, který ``iter_boxes`` vypíše.
_MAX_BOXES = 100_000
#: Nejvyšší velikost boxu ``ftyp`` (skutečný ``ftyp`` má desítky bajtů); větší se nepovažuje za HEIF.
_FTYP_MAX_SIZE = 1024


class GpsStripError(ValueError):
    """Soubor nelze spolehlivě zbavit GPS metadat, nebo jej nelze rozebrat."""


class GpsStripBudgetError(GpsStripError):
    """Rozbor souboru vyčerpal souhrnný rozpočet práce nebo počet boxů; soubor nemusí být poškozený."""


def _merge_intervals(intervals) -> tuple:
    """Sloučí rozsahy do seřazených nepřekrývajících se intervalů.

    :param intervals: Iterovatelné dvojice ``(začátek, konec)``.
    :return: Dvojice seznamů ``(začátky, konce)``.
    """
    merged = []
    for begin, end in sorted(intervals):
        if merged and begin <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([begin, end])
    return [m[0] for m in merged], [m[1] for m in merged]


def _intervals_overlap(starts: list, ends: list, begin: int, end: int) -> bool:
    """Zjistí, zda rozsah zasahuje do některého ze sloučených intervalů (půlením, ne porovnáním se všemi).

    :param starts: Začátky sloučených intervalů (vzestupně).
    :param ends: Konce sloučených intervalů.
    :param begin: Začátek zkoumaného rozsahu.
    :param end: Konec zkoumaného rozsahu.
    :return: ``True``, pokud se rozsahy překrývají.
    """
    if end <= begin:
        return False
    index = bisect.bisect_left(starts, end) - 1
    return index >= 0 and ends[index] > begin


def new_budget() -> "_Context":
    """Vytvoří stav průchodu jen pro čtení, jehož rozpočet práce lze sdílet mezi čtečkami struktury souboru.

    :return: Nový stav průchodu (bez úprav a sběru GPS).
    """
    return _Context(edit=False)


#: Dlouhý souvislý úsek znaků base64 (binární data vložená do XMP, např. mapa hloubky nebo zvuk z Google Camera).
_BASE64_RUN_RE = re.compile(rb"[A-Za-z0-9+/=\r\n]{128,}")


def _xmp_has_gps(data) -> bool:
    """Zjistí, zda XMP obsahuje řetězec GPS v kterémkoli z kódování povolených pro XMP.

    XMP smí být kromě UTF-8 i UTF-16 a UTF-32; v nich se text ``GPS`` neobjeví jako sousední bajty ASCII.
    Dlouhé úseky base64 (binární data vložená do XMP) se u ASCII hledání přeskakují: tři náhodná písmena ``GPS``
    se v nich vyskytují běžně, nejde o vlastnost XMP a falešný nález by smazal mapu hloubky nebo zvuk. Názvy
    vlastností (``exif:GPSLatitude``) obsahují dvojtečku a uvozovky, takže dlouhý úsek base64 nevytvoří.

    :param data: Bajty XMP paketu (``bytes`` nebo ``bytearray``).
    :return: ``True``, pokud paket řetězec GPS nese.
    """
    raw = bytes(data)
    text = _BASE64_RUN_RE.sub(b"", raw)
    if _GPS_NEEDLES[0] in text:
        return True
    return any(needle in raw for needle in _GPS_NEEDLES[1:])


class _Context:
    """Stav jednoho průchodu souborem.

    :param edit: Zda se nalezená GPS data i přepisují, nebo se jen počítají.
    :param collect: Zda se obsah nalezených GPS IFD navíc ukládá do ``gps_ifds`` (čtení polohy).
    """

    def __init__(self, edit: bool, collect: bool = False):
        self.edit = edit
        self.collect = collect
        self.found = 0
        self.depth = 0
        #: Souhrn záznamů IFD a rozbalených bajtů PNG textu za celý průchod (rozpočty proti zneužití).
        self.entries = 0
        self.inflated = 0
        #: Souhrn „práce“ mimo záznamy IFD (boxy HEIF, položky a extenty ``iloc``).
        self.work = 0
        #: Poslední výskyty signatur metadat podle horní meze: ``{konec: (nejnižší začátek, {signatura: pozice})}``.
        self.signature_cache = {}
        #: Výsledky kontroly XMP podle rozsahu ``(začátek, konec)`` a souhrn prohledaných bajtů.
        self.xmp_cache = {}
        self.xmp_scanned = 0
        #: Segmenty rozšířeného XMP podle GUID: ``{guid: (celková délka, [(offset, začátek dat, konec, pozice FF)])}``.
        self.xmp_extension = {}
        #: Již prohledané miniatury ``(začátek, délka)`` a souhrn jejich bajtů (sdílená miniatura se neprochází znovu).
        self.thumbs = set()
        self.thumb_bytes = 0
        #: Nalezené GPS IFD jako dvojice ``(pořadí bajtů, {tag: (typ, počet, bajty hodnoty)})``.
        self.gps_ifds = []

    def xmp_has_gps_at(self, buf, begin: int, end: int) -> bool:
        """Zjistí, zda XMP v rozsahu nese text GPS; každý odlišný rozsah se prohledá jednou a má rozpočet.

        Odlišný rozsah stojí pevný počet jednotek práce a jeho bajty se počítají do rozpočtu prohledaných bajtů.
        Dlouhý rozsah se prohledává po oknech s překrytím, takže se nikdy nekopíruje celý.

        :param buf: Bajty souboru.
        :param begin: Začátek XMP.
        :param end: Konec XMP.
        :return: ``True``, pokud rozsah text GPS obsahuje.
        :raises GpsStripError: Pokud souhrn prohledaných bajtů nebo práce překročí rozpočet.
        """
        key = (begin, end)
        if key not in self.xmp_cache:
            self.charge(_XMP_RANGE_WORK)
            self.xmp_scanned += end - begin
            if self.xmp_scanned > _MAX_XMP_SCAN_BYTES:
                raise GpsStripError("XMP je dohromady příliš velké")
            self.xmp_cache[key] = any(
                _xmp_has_gps(buf[start : min(end, start + _XMP_SCAN_WINDOW + _XMP_SCAN_OVERLAP)])
                for start in range(begin, max(end, begin + 1), _XMP_SCAN_WINDOW)
            )
        return self.xmp_cache[key]

    def charge(self, units: int = 1) -> None:
        """Započítá práci do souhrnného rozpočtu průchodu.

        :param units: Počet započítávaných jednotek práce.
        :raises GpsStripError: Pokud je rozpočet vyčerpán.
        """
        self.work += units
        if self.work > _MAX_WORK:
            raise GpsStripBudgetError("Soubor vyžaduje příliš mnoho práce k rozboru")


class _Tiff:
    """Průchod blokem ve struktuře TIFF (EXIF v JPEG a PNG, samotný soubor TIFF).

    :param buf: Bajty souboru; při ``ctx.edit`` musí jít o ``bytearray``.
    :param start: Absolutní pozice začátku TIFF hlavičky; offsety v IFD se počítají od ní.
    :param end: Absolutní pozice konce bloku; odkazy za něj jsou chyba.
    :param ctx: Stav průchodu.
    """

    def __init__(self, buf, start: int, end: int, ctx: _Context):
        self.buf = buf
        self.start = start
        self.end = end
        self.ctx = ctx
        header = bytes(buf[start : start + 8])
        if len(header) < 8:
            raise GpsStripError("Hlavička TIFF je zkrácená")
        if header[:2] == b"II":
            self.e = "<"
        elif header[:2] == b"MM":
            self.e = ">"
        else:
            raise GpsStripError("Neznámé pořadí bajtů v TIFF hlavičce")
        magic = struct.unpack(self.e + "H", header[2:4])[0]
        if magic == 43:
            raise GpsStripError("BigTIFF není podporován")
        if magic != 42:
            raise GpsStripError("Neplatná TIFF hlavička")
        self.first_ifd = struct.unpack(self.e + "I", header[4:8])[0]
        #: Offsety GPS IFD čekající na vynulování a rozsahy obsazené jinými strukturami (pole záznamů, hodnoty).
        self.pending_wipes = []
        self.claimed = []
        self.seen_ifds = set()
        #: Rozsahy hodnot XMP s GPS (mimo záznam) čekající na vynulování a již ověřené zkrácené IFD v řetězech.
        self.pending_zero = []
        self.truncated_checked = set()

    def _need(self, absolute: int, length: int) -> None:
        """Ověří, že rozsah leží uvnitř bloku.

        :param absolute: Absolutní pozice začátku rozsahu.
        :param length: Délka rozsahu v bajtech.
        :raises GpsStripError: Pokud rozsah vybočuje z bloku.
        """
        if length < 0 or absolute < self.start or absolute + length > self.end:
            raise GpsStripError("EXIF odkazuje mimo svůj blok")

    def process(self) -> None:
        """Projde všechny IFD dosažitelné z hlavičky a nalezená GPS data započítá, případně přepíše."""
        queue = [self.first_ifd]
        seen = self.seen_ifds
        while queue:
            offset = queue.pop()
            if offset == 0 or offset in seen:
                continue
            if len(seen) >= MAX_IFDS:
                raise GpsStripError("Příliš mnoho IFD")
            seen.add(offset)
            following = self._process_ifd(offset, queue)
            state = self._ifd_state(following)
            if state == "ok":
                queue.append(following)
            elif state == "truncated" and following not in self.truncated_checked:
                self.truncated_checked.add(following)
                self._check_truncated_prefix(following)
        if self.ctx.edit and (self.pending_wipes or self.pending_zero):
            self._wipe_pending()

    def _check_truncated_prefix(self, offset: int) -> None:
        """Ověří záznamy zkráceného IFD, které se do bloku ještě vejdou.

        Zkrácený IFD v řetězu se bere jako konec řetězu (čtečky ho nepřečtou), ale úplné záznamy před zkrácením
        nesmějí nést GPS, XMP ani ukazatele na další IFD, protože ty by zůstaly neprohlédnuté.

        :param offset: Offset zkráceného IFD od začátku TIFF bloku.
        :raises GpsStripError: Pokud některý úplný záznam nese GPS, XMP nebo ukazatel na další IFD.
        """
        base = self.start + offset
        fitting = min(max(0, (self.end - (base + 2)) // 12), 65535)
        self.ctx.entries += fitting
        if self.ctx.entries > _MAX_TOTAL_ENTRIES:
            raise GpsStripError("Příliš mnoho záznamů IFD")
        for index in range(fitting):
            entry = base + 2 + 12 * index
            tag = struct.unpack(self.e + "H", bytes(self.buf[entry : entry + 2]))[0]
            if tag in _UNSCANNABLE_TRUNCATED_TAGS:
                raise GpsStripError("Zkrácený IFD v řetězu obsahuje záznam, který nelze prohlédnout")

    def _ifd_state(self, offset: int) -> str:
        """Určí, zda se na offsetu nachází IFD, který lze projít.

        Odkaz celý mimo blok (u reálných souborů bývá nesmyslný) čtečky ignorují. IFD, který začíná v bloku,
        ale jeho záznamy z bloku vybíhají, projít nelze; u řetězu IFD se to bere jako konec řetězu, u ukazatelů
        na Exif a Interoperability IFD jako chyba (nelze prokázat, že neobsahuje GPS). Chybějící koncový odkaz
        na další IFD (4 bajty) nevadí.

        :param offset: Offset IFD od začátku TIFF bloku (0 = žádný IFD).
        :return: ``"absent"`` (žádný nebo celý mimo blok), ``"truncated"`` (záznamy vybíhají z bloku)
            nebo ``"ok"``.
        """
        if offset == 0:
            return "absent"
        base = self.start + offset
        if base + 2 > self.end:
            return "absent"
        count = struct.unpack(self.e + "H", bytes(self.buf[base : base + 2]))[0]
        return "ok" if base + 2 + 12 * count <= self.end else "truncated"

    def _link_size(self, base: int, count: int) -> int:
        """Vrátí velikost koncového odkazu na další IFD (4 bajty), nebo 0, pokud IFD končí hranicí bloku.

        :param base: Absolutní pozice počtu záznamů IFD.
        :param count: Počet záznamů IFD.
        :return: ``4`` nebo ``0``.
        """
        return 4 if base + 2 + 12 * count + 4 <= self.end else 0

    def _claim(self, begin: int, end: int) -> None:
        """Zaznamená rozsah bajtů, který patří jiné struktuře než GPS IFD (pole záznamů IFD, hodnoty tagů).

        :param begin: Absolutní začátek rozsahu.
        :param end: Absolutní konec rozsahu.
        """
        if end > begin:
            self.claimed.append((begin, end))

    def _claim_value(self, entry: int, type_id: int, count: int, value: int) -> None:
        """Zaznamená hodnotu uloženou mimo záznam, pokud je rozumně čitelná (jinak se mlčky přeskočí).

        :param entry: Absolutní pozice záznamu IFD.
        :param type_id: Typ pole TIFF.
        :param count: Počet hodnot v poli.
        :param value: Obsah čtyřbajtového pole hodnoty/offsetu.
        """
        size = _TYPE_SIZES.get(type_id)
        if size is None or count == 0 or size * count <= 4:
            return
        begin = self.start + value
        if begin >= self.start and begin + size * count <= self.end:
            self._claim(begin, begin + size * count)

    def _read_int_array(self, entry: int, type_id: int, count: int, value: int):
        """Přečte pole celých čísel (SHORT nebo LONG) z hodnoty tagu, nebo vrátí ``None``, pokud ho nelze bezpečně číst.

        :param entry: Absolutní pozice záznamu IFD.
        :param type_id: Typ pole TIFF.
        :param count: Počet hodnot.
        :param value: Obsah čtyřbajtového pole hodnoty/offsetu.
        :return: Seznam čísel, nebo ``None``.
        """
        if type_id not in (3, 4) or not 0 < count <= _MAX_IMAGE_DATA_CHUNKS:
            return None
        size = 2 if type_id == 3 else 4
        try:
            begin, finish = self._value_range(entry, type_id, count, value)
        except GpsStripError:
            return None
        self.ctx.entries += count
        if self.ctx.entries > _MAX_TOTAL_ENTRIES:
            raise GpsStripError("Příliš mnoho záznamů IFD")
        return list(
            struct.unpack(
                self.e + "%d%s" % (count, "H" if size == 2 else "I"),
                bytes(self.buf[begin:finish]),
            )
        )

    def _claim_image_data(self, image_tags: dict) -> None:
        """Zaznamená bajty obrazových dat (pruhy a dlaždice) tohoto IFD, aby do nich metadata nezasahovala.

        :param image_tags: Záznamy tagů pruhů a dlaždic ``{tag: (záznam, typ, počet, hodnota)}``.
        """
        for offsets_tag, sizes_tag in _IMAGE_DATA_TAG_PAIRS:
            if (offsets_tag in image_tags) != (sizes_tag in image_tags):
                # Pruh nebo dlaždice bez protějšku nejde zařadit mezi chráněná obrazová data.
                raise GpsStripError("Pruhy nebo dlaždice obrazu nemají protějšek s velikostmi nebo offsety")
            if offsets_tag not in image_tags:
                continue
            offsets = self._read_int_array(*image_tags[offsets_tag])
            sizes = self._read_int_array(*image_tags[sizes_tag])
            if offsets is None or sizes is None or len(offsets) != len(sizes):
                # Nepřečtená nebo nespárovaná pole by nechala část obrazových dat mimo ochranu před nulováním.
                raise GpsStripError("Pruhy nebo dlaždice obrazu nelze spárovat s jejich velikostmi")
            for offset, size in zip(offsets, sizes):
                begin = self.start + offset
                if size and begin >= self.start and begin + size <= self.end:
                    self._claim(begin, begin + size)

    def _merged_claims(self) -> tuple:
        """Sloučí zaznamenané rozsahy do nepřekrývajících se seřazených intervalů.

        :return: Dvojice seznamů ``(začátky, konce)``.
        """
        return _merge_intervals(self.claimed)

    @staticmethod
    def _overlaps(starts: list, ends: list, begin: int, end: int) -> bool:
        """Zjistí, zda rozsah zasahuje do některého ze sloučených intervalů.

        :param starts: Začátky sloučených intervalů (vzestupně).
        :param ends: Konce sloučených intervalů.
        :param begin: Začátek zkoumaného rozsahu.
        :param end: Konec zkoumaného rozsahu.
        :return: ``True``, pokud se rozsahy překrývají.
        """
        return _intervals_overlap(starts, ends, begin, end)

    def _inline_value(self, entry: int, type_id: int) -> int:
        """Vrátí hodnotu pole uloženou přímo v záznamu (typ SHORT je zarovnán na začátek pole).

        :param entry: Absolutní pozice 12bajtového záznamu IFD.
        :param type_id: Typ pole TIFF.
        :return: Celočíselná hodnota.
        """
        if type_id == 3:
            return struct.unpack(self.e + "H", bytes(self.buf[entry + 8 : entry + 10]))[0]
        return struct.unpack(self.e + "I", bytes(self.buf[entry + 8 : entry + 12]))[0]

    def _pointer_value(self, entry: int, type_id: int, count: int) -> int:
        """Vrátí offset IFD z ukazatele (GPS, Exif, Interoperability); jiný typ než LONG/IFD nebo počet než 1 odmítne.

        Čtečky u takového ukazatele nemusí vzít stejný offset jako tento modul, a proto by se mohl odstranit nebo
        vynulovat jiný rozsah, než na který ukazatel míří.

        :param entry: Absolutní pozice záznamu IFD.
        :param type_id: Typ pole TIFF.
        :param count: Počet hodnot.
        :return: Offset IFD od začátku TIFF bloku.
        :raises GpsStripError: Pokud má ukazatel nepřípustný typ nebo počet.
        """
        if type_id not in (4, 13) or count != 1:
            raise GpsStripError("Ukazatel na IFD má nepřípustný typ nebo počet hodnot")
        return self._inline_value(entry, type_id)

    def _value_range(self, entry: int, type_id: int, count: int, value: int) -> tuple:
        """Vrátí absolutní rozsah dat pole, ať jsou v záznamu, nebo mimo něj.

        :param entry: Absolutní pozice záznamu IFD.
        :param type_id: Typ pole TIFF.
        :param count: Počet hodnot v poli.
        :param value: Obsah čtyřbajtového pole hodnoty/offsetu.
        :return: Dvojice ``(začátek, konec)`` v absolutních pozicích.
        :raises GpsStripError: Pokud je typ neznámý nebo rozsah mimo blok.
        """
        if count == 0:
            return entry + 8, entry + 8
        size = _TYPE_SIZES.get(type_id)
        if size is None:
            raise GpsStripError("Neznámý typ pole TIFF")
        total = size * count
        if total <= 4:
            return entry + 8, entry + 8 + total
        begin = self.start + value
        self._need(begin, total)
        return begin, begin + total

    def _process_ifd(self, offset: int, queue: list) -> int:
        """Zpracuje jeden IFD.

        Záznamy s GPS a XMP s GPS se při úpravě jen označí a po průchodu všemi záznamy se IFD jednou přestaví
        (:meth:`_compact`); odstraňování posunem zbytku IFD po jednom záznamu by bylo kvadratické.

        :param offset: Offset IFD od začátku TIFF bloku.
        :param queue: Fronta IFD k projití; doplní se do ní vnořené SubIFD.
        :return: Offset dalšího IFD v řetězu (0 na konci).
        """
        buf, e, ctx = self.buf, self.e, self.ctx
        base = self.start + offset
        self._need(base, 2)
        count = struct.unpack(e + "H", bytes(buf[base : base + 2]))[0]
        self._need(base, 2 + 12 * count)
        ctx.entries += count
        if ctx.entries > _MAX_TOTAL_ENTRIES:
            raise GpsStripError("Příliš mnoho záznamů IFD")
        link = self._link_size(base, count)
        self._claim(base, base + 2 + 12 * count + link)
        thumb_offset = thumb_length = None
        removed = []
        image_tags = {}
        for index in range(count):
            entry = base + 2 + 12 * index
            tag, type_id, n, value = struct.unpack(e + "HHII", bytes(buf[entry : entry + 12]))
            if tag == TAG_GPS_IFD:
                ctx.found += 1
                target = self._pointer_value(entry, type_id, n)
                state = self._ifd_state(target)
                if ctx.collect and state == "ok":
                    ctx.gps_ifds.append((e, self._read_gps_ifd(target)))
                if ctx.edit:
                    if state != "absent":
                        self.pending_wipes.append(target)
                    removed.append(index)  # ukazatel na neexistující GPS IFD (nulový nebo mimo blok) se jen odstraní
                continue
            if tag == TAG_XMP:
                begin, finish = self._value_range(entry, type_id, n, value)
                if ctx.xmp_has_gps_at(buf, begin, finish):
                    ctx.found += 1
                    if ctx.edit:
                        if begin >= entry + 8 and finish <= entry + 12:
                            buf[begin:finish] = bytes(finish - begin)  # hodnota přímo v záznamu patří záznamu
                        else:
                            self.pending_zero.append((begin, finish))
                        removed.append(index)
                    continue
            elif tag in (TAG_EXIF_IFD, TAG_INTEROP_IFD):
                # GPS IFD smí ležet i uvnitř Exif IFD; odkaz celý mimo blok čtečky ignorují, takže i tady.
                target = self._pointer_value(entry, type_id, n)
                state = self._ifd_state(target)
                if state == "truncated":
                    raise GpsStripError("Exif IFD vybíhá z bloku")
                if state == "ok":
                    queue.append(target)
            elif tag == TAG_SUB_IFDS:
                begin, finish = self._value_range(entry, type_id, n, value)
                if n > _MAX_SUB_IFDS:
                    raise GpsStripError("Příliš mnoho SubIFD")
                ctx.entries += n  # každý zařazený offset se započítává do souhrnného rozpočtu záznamů
                if ctx.entries > _MAX_TOTAL_ENTRIES:
                    raise GpsStripError("Příliš mnoho záznamů IFD")
                queue.extend(struct.unpack(e + "%dI" % n, bytes(buf[begin:finish])))
            elif tag == TAG_THUMB_OFFSET:
                if thumb_offset is not None:
                    # Druhý pár by přepsal první a jeho miniatura by se neprohledala.
                    raise GpsStripError("Opakovaný tag miniatury")
                thumb_offset = self._inline_value(entry, type_id)
            elif tag == TAG_THUMB_LENGTH:
                if thumb_length is not None:
                    raise GpsStripError("Opakovaný tag miniatury")
                thumb_length = self._inline_value(entry, type_id)
            self._claim_value(entry, type_id, n, value)
            if any(tag in pair for pair in _IMAGE_DATA_TAG_PAIRS):
                if tag in image_tags:
                    # Druhý záznam by přepsal první a jeho rozsah by se neuznal za data obrazu.
                    raise GpsStripError("Opakovaný tag pruhů nebo dlaždic")
                image_tags[tag] = (entry, type_id, n, value)
        self._claim_image_data(image_tags)
        next_at = base + 2 + 12 * count
        next_ifd = struct.unpack(e + "I", bytes(buf[next_at : next_at + 4]))[0] if link else 0
        if thumb_offset and thumb_length:
            self._process_thumbnail(thumb_offset, thumb_length)
        if removed:
            self._compact(base, count, removed)
        return next_ifd

    def _process_thumbnail(self, offset: int, length: int) -> None:
        """Projde JPEG miniaturu uloženou v EXIF, která může mít vlastní EXIF s GPS.

        Prohledá se celý deklarovaný rozsah miniatury, tedy i obrazy, které by za ní v rozsahu následovaly.

        :param offset: Offset miniatury od začátku TIFF bloku.
        :param length: Délka miniatury v bajtech.
        """
        begin = self.start + offset
        if begin < self.start or begin + 3 > self.end:
            return
        # Deklarovaná délka miniatury bývá u reálných souborů delší než blok; prohledá se jen to, co v bloku je.
        length = min(length, self.end - begin)
        self._claim(begin, begin + length)  # i miniatura jiného formátu je chráněná před nulováním cizími rozsahy
        if bytes(self.buf[begin : begin + 3]) != _JPEG_SOI:
            return
        if (begin, length) in self.ctx.thumbs:
            return
        self.ctx.thumbs.add((begin, length))
        self.ctx.thumb_bytes += length
        if self.ctx.thumb_bytes > _MAX_THUMB_SCAN_BYTES:
            raise GpsStripError("Miniatury v EXIF jsou dohromady příliš velké")
        if self.ctx.depth >= _MAX_THUMB_DEPTH:
            raise GpsStripError("Příliš hluboké vnoření miniatur")
        self.ctx.depth += 1
        outer_extension, self.ctx.xmp_extension = (
            self.ctx.xmp_extension,
            {},
        )  # rozšířené XMP miniatury je samostatné
        try:
            _scan_jpeg_run(self.buf, begin, begin + length, self.ctx)
            _finish_extended_xmp(self.buf, self.ctx)
        finally:
            self.ctx.depth -= 1
            self.ctx.xmp_extension = outer_extension

    def _read_gps_ifd(self, offset: int) -> dict:
        """Přečte záznamy GPS IFD bez jakékoli úpravy.

        :param offset: Offset GPS IFD od začátku TIFF bloku.
        :return: Slovník ``{tag: (typ pole, počet hodnot, bajty hodnoty)}``.
        :raises GpsStripError: Pokud IFD nebo jeho hodnoty vybočují z bloku.
        """
        buf, e = self.buf, self.e
        base = self.start + offset
        self._need(base, 2)
        count = struct.unpack(e + "H", bytes(buf[base : base + 2]))[0]
        self._need(base, 2 + 12 * count)  # koncový odkaz na další IFD je volitelný, jako u odstranění
        self.ctx.entries += count
        if self.ctx.entries > _MAX_TOTAL_ENTRIES:
            raise GpsStripError("Příliš mnoho záznamů IFD")
        values = {}
        for index in range(count):
            entry = base + 2 + 12 * index
            tag, type_id, n, value = struct.unpack(e + "HHII", bytes(buf[entry : entry + 12]))
            begin, finish = self._value_range(entry, type_id, n, value)
            values[tag] = (type_id, n, bytes(buf[begin:finish]))
        return values

    def _wipe_pending(self) -> None:
        """Vynuluje všechny GPS IFD označené při průchodu a ověří, že nesahají do cizích dat.

        Rozsahy všech GPS IFD (pole záznamů i hodnoty) se nejdřív ověří a sloučí; každý bajt se nuluje nejvýš
        jednou, takže sdílený rozsah hodnot odkazovaný tisíci záznamy nezpůsobí opakované nulování.

        :raises GpsStripError: Pokud GPS IFD nebo jeho hodnoty zasahují do rozsahů jiných struktur (pole záznamů
            jiných IFD, hodnoty jiných tagů, obrazová data, miniatury).
        """
        starts, ends = self._merged_claims()
        ranges = []
        for begin, finish in dict.fromkeys(self.pending_zero):
            if self._overlaps(starts, ends, begin, finish):
                raise GpsStripError("Hodnota XMP zasahuje do jiných dat")
            ranges.append((begin, finish))
        for offset in dict.fromkeys(self.pending_wipes):
            if offset in self.seen_ifds:
                # Ukazatel na GPS IFD míří na IFD, který už se prošel jako běžný (chyba některých zapisovačů).
                # Nejde o GPS data; ukazatel se odstranil, obsah IFD se nesmí vynulovat.
                continue
            ranges.extend(self._gps_ifd_ranges(offset, starts, ends))
        zero_starts, zero_ends = _merge_intervals(ranges)
        for begin, finish in zip(zero_starts, zero_ends):
            self.buf[begin:finish] = bytes(finish - begin)

    def _gps_ifd_ranges(self, offset: int, starts: list, ends: list) -> list:
        """Ověří GPS IFD a vrátí rozsahy bajtů, které se mají vynulovat (pole záznamů a hodnoty mimo záznam).

        :param offset: Offset GPS IFD od začátku TIFF bloku.
        :param starts: Začátky sloučených rozsahů obsazených jinými strukturami.
        :param ends: Konce těchto rozsahů.
        :return: Seznam dvojic ``(začátek, konec)``.
        :raises GpsStripError: Pokud IFD nebo hodnota zasahuje do cizích dat nebo je záznamů příliš mnoho.
        """
        buf, e = self.buf, self.e
        base = self.start + offset
        self._need(base, 2)
        count = struct.unpack(e + "H", bytes(buf[base : base + 2]))[0]
        self._need(base, 2 + 12 * count)
        self.ctx.entries += count
        if self.ctx.entries > _MAX_TOTAL_ENTRIES:
            raise GpsStripError("Příliš mnoho záznamů IFD")
        link = self._link_size(base, count)
        structure = (base, base + 2 + 12 * count + link)
        if self._overlaps(starts, ends, *structure):
            raise GpsStripError("GPS IFD zasahuje do jiných metadat")
        ranges = [structure]
        for index in range(count):
            entry = base + 2 + 12 * index
            _tag, type_id, n, value = struct.unpack(e + "HHII", bytes(buf[entry : entry + 12]))
            begin, finish = self._value_range(entry, type_id, n, value)
            if begin >= entry + 8 and finish <= entry + 12:
                continue  # hodnota uložená přímo v záznamu patří GPS IFD a smaže se spolu s ním
            if self._overlaps(starts, ends, begin, finish):
                raise GpsStripError("Hodnota GPS zasahuje do jiných metadat")
            ranges.append((begin, finish))
        return ranges

    def _compact(self, base: int, count: int, removed: list) -> None:
        """Přestaví IFD bez odstraněných záznamů jedním průchodem; ostatní offsety zůstanou platné.

        Uvolněné bajty na konci IFD (za ukazatelem na další IFD, pokud existuje) se vynulují. Čtečky tolerují
        mezeru, protože IFD i jeho data se dohledávají podle absolutních offsetů.

        :param base: Absolutní pozice počtu záznamů IFD.
        :param count: Dosavadní počet záznamů IFD.
        :param removed: Pořadí odstraňovaných záznamů.
        """
        buf = self.buf
        removed_set = set(removed)
        kept = bytearray()
        for index in range(count):
            if index not in removed_set:
                start = base + 2 + 12 * index
                kept += buf[start : start + 12]
        link = self._link_size(base, count)
        old_end = base + 2 + 12 * count + link
        rebuilt = bytes(kept) + bytes(buf[base + 2 + 12 * count : old_end])
        buf[base + 2 : base + 2 + len(rebuilt)] = rebuilt
        buf[base + 2 + len(rebuilt) : old_end] = bytes(old_end - (base + 2 + len(rebuilt)))
        buf[base : base + 2] = struct.pack(self.e + "H", count - len(removed_set))


def _scan_jpeg(buf, start: int, end: int, ctx: _Context) -> int:
    """Projde markery jednoho JPEG a zpracuje segmenty APP1 s EXIF a XMP.

    :param buf: Bajty souboru.
    :param start: Pozice SOI markeru.
    :param end: Horní mez prohledávání.
    :param ctx: Stav průchodu.
    :return: Pozice těsně za EOI, nebo ``end`` u souboru bez EOI.
    :raises GpsStripError: Pokud je struktura segmentů porušená nebo za posledním segmentem zůstal EXIF, XMP s GPS
        či předpona rozšířeného XMP (``xmp/extension``, ta stačí sama, protože text GPS může ležet na hranici segmentů).
    """
    if bytes(buf[start : start + 2]) != b"\xff\xd8":
        raise GpsStripError("Chybí JPEG SOI")
    pos = start + 2
    while True:
        marker = _JPEG_MARKER_RE.search(buf, pos, end)
        if marker is None:
            if _has_metadata_signature(buf, pos, end, ctx):
                # Zbytek bez dalšího markeru se nerozebral; ukrýt v něm EXIF nebo XMP s GPS by šlo bez EOI.
                raise GpsStripError("Za posledním segmentem JPEG zůstala nerozebraná data s EXIF nebo XMP")
            return end
        ctx.charge(1)  # každý segment JPEG se započítává do společného rozpočtu práce
        code = buf[marker.start() + 1]
        if code == 0xD9:
            return marker.end()
        if code in (0xD8, 0x01):
            pos = marker.end()
            continue
        if marker.end() + 2 > end:
            raise GpsStripError("Zkrácený segment JPEG")
        length = struct.unpack(">H", bytes(buf[marker.end() : marker.end() + 2]))[0]
        seg_end = marker.end() + length
        if length < 2 or seg_end > end:
            raise GpsStripError("Neplatná délka segmentu JPEG")
        if code == 0xE1:
            _process_app1(buf, marker.start(), marker.end() + 2, seg_end, ctx)
        pos = seg_end


def _process_app1(buf, marker_pos: int, payload: int, payload_end: int, ctx: _Context) -> None:
    """Zpracuje segment APP1 podle jeho identifikátoru.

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
    """
    head = bytes(buf[payload : payload + 40])
    if head.startswith(_JPEG_EXIF_PREFIX):
        _Tiff(buf, payload + 6, payload_end, ctx).process()
    elif head.startswith(_JPEG_XMP_EXTENSION_PREFIX):
        _collect_extended_xmp(buf, marker_pos, payload, payload_end, ctx)
    elif head.startswith(_JPEG_XMP_PREFIXES):
        if ctx.xmp_has_gps_at(buf, payload, payload_end):
            ctx.found += 1
            if ctx.edit:
                buf[marker_pos + 1] = 0xEF
                buf[payload:payload_end] = bytes(payload_end - payload)


def _collect_extended_xmp(buf, marker_pos: int, payload: int, payload_end: int, ctx: _Context) -> None:
    """Zaznamená segment rozšířeného XMP (GUID, celková délka, offset a umístění dat) pro pozdější složení.

    :param buf: Bajty souboru.
    :param marker_pos: Pozice bajtu ``FF`` markeru segmentu.
    :param payload: Pozice začátku dat segmentu (předpona ``xmp/extension``).
    :param payload_end: Pozice konce segmentu.
    :param ctx: Stav průchodu.
    :raises GpsStripError: Pokud je hlavička segmentu zkrácená nebo je různých GUID příliš mnoho.
    """
    if payload_end - payload < _XMP_EXTENSION_HEADER_SIZE:
        raise GpsStripError("Segment rozšířeného XMP má zkrácenou hlavičku")
    guid_at = payload + len(_JPEG_XMP_EXTENSION_PREFIX)
    guid = bytes(buf[guid_at : guid_at + _XMP_EXTENSION_GUID_SIZE])
    total, offset = struct.unpack(
        ">II",
        bytes(buf[guid_at + _XMP_EXTENSION_GUID_SIZE : guid_at + _XMP_EXTENSION_GUID_SIZE + 8]),
    )
    if guid not in ctx.xmp_extension and len(ctx.xmp_extension) >= _MAX_XMP_EXTENSION_GUIDS:
        raise GpsStripError("Příliš mnoho různých rozšířených XMP")
    ctx.charge(1)
    entry = ctx.xmp_extension.setdefault(guid, (total, []))
    if entry[0] != total:
        raise GpsStripError("Segmenty rozšířeného XMP se stejným GUID mají různou celkovou délku")
    entry[1].append((offset, payload + _XMP_EXTENSION_HEADER_SIZE, payload_end, marker_pos))


def _finish_extended_xmp(buf, ctx: _Context) -> None:
    """Složí segmenty rozšířeného XMP podle GUID a offsetu, zkontroluje je jako celek a při GPS je neutralizuje.

    Text GPS rozdělený na hranici dvou segmentů se tak najde. Soubor s neúplným nebo nesouvislým rozšířeným XMP
    (mezera, překryv, jiná celková délka, než udává hlavička) nelze prohlédnout, a proto se odmítne.

    :param buf: Bajty souboru.
    :param ctx: Stav průchodu; po úpravě (``ctx.edit``) se segmenty s GPS přetypují na APP15 a vynulují.
    :raises GpsStripError: Pokud je rozšířené XMP neúplné nebo nesouvislé, nebo se nevejde do rozpočtu.
    """
    for _guid, (total, chunks) in ctx.xmp_extension.items():
        chunks = sorted(chunks)
        expected = 0
        for offset, begin, end, _marker in chunks:
            if offset != expected:
                raise GpsStripError("Rozšířené XMP má mezeru nebo překryv mezi segmenty")
            expected += end - begin
        if expected != total:
            raise GpsStripError("Rozšířené XMP je neúplné nebo má jinou délku, než udává hlavička")
        ctx.xmp_scanned += total
        if ctx.xmp_scanned > _MAX_XMP_SCAN_BYTES:
            raise GpsStripError("XMP je dohromady příliš velké")
        assembled = b"".join(bytes(buf[begin:end]) for _offset, begin, end, _marker in chunks)
        if _xmp_has_gps(assembled):
            ctx.found += 1
            if ctx.edit:
                for _offset, begin, end, marker_pos in chunks:
                    buf[marker_pos + 1] = 0xEF
                    seg_start = begin - _XMP_EXTENSION_HEADER_SIZE
                    buf[seg_start:end] = bytes(end - seg_start)


def _last_signature_positions(buf, start: int, end: int, ctx: _Context) -> dict:
    """Vrátí pozice posledních výskytů signatur metadat v rozsahu; rozsah se prochází jednou na horní mez.

    Signatura leží v ``[začátek, konec)`` právě tehdy, když její poslední výskyt v ``[nejnižší začátek, konec)``
    začíná na nebo za ``začátek``. Opakované dotazy na kratší zbytek (odmítnutí kandidáti na další JPEG) proto nestojí
    další průchod celým zbytkem souboru. Průchod se započítává do rozpočtu práce (jednotka na
    ``_SCAN_BYTES_PER_UNIT`` bajtů a signaturu) a při dotazu s nižším začátkem než dosud se provede znovu. Ukládají se
    jen rozsahy dlouhé aspoň ``_SIGNATURE_CACHE_MIN_SPAN`` a nejvýše ``_SIGNATURE_CACHE_MAX_ENTRIES`` záznamů, takže
    mnoho drobných miniatur paměť nezvětší.

    :param buf: Bajty souboru.
    :param start: Začátek rozsahu dotazu.
    :param end: Horní mez rozsahu.
    :param ctx: Stav průchodu (rozpočet práce a mezipaměť).
    :return: Slovník ``{signatura: pozice posledního výskytu}``; ``-1`` znamená, že se v rozsahu nevyskytuje.
        Texty GPS se do něj doplní až po nálezu základního XMP.
    :raises GpsStripError: Pokud je rozpočet práce vyčerpán.
    """
    cached = ctx.signature_cache.get(end)
    if cached is not None and cached[0] <= start:
        return cached[1]
    positions = {}
    if end - start >= _SIGNATURE_CACHE_MIN_SPAN and (
        end in ctx.signature_cache or len(ctx.signature_cache) < _SIGNATURE_CACHE_MAX_ENTRIES
    ):
        ctx.signature_cache[end] = (start, positions)
    pass_cost = 1 + (end - start) // _SCAN_BYTES_PER_UNIT
    for signature in (_JPEG_EXIF_PREFIX, _TRAILING_XMP_EXTENSION_SIGNATURE, _TRAILING_XMP_SIGNATURE):
        ctx.charge(pass_cost)
        positions[signature] = buf.rfind(signature, start, end)
    if positions[_TRAILING_XMP_SIGNATURE] != -1:
        for needle in _GPS_NEEDLES:
            ctx.charge(pass_cost)
            positions[needle] = buf.rfind(needle, start, end)
    return positions


def _has_metadata_signature(buf, start: int, end: int, ctx: _Context) -> bool:
    """Zjistí, zda rozsah může nést metadata s GPS, která by zůstala neprohlédnutá.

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
    """
    if start >= end:
        return False
    ctx.charge(1)
    positions = _last_signature_positions(buf, start, end, ctx)
    if positions[_JPEG_EXIF_PREFIX] >= start or positions[_TRAILING_XMP_EXTENSION_SIGNATURE] >= start:
        return True
    if positions[_TRAILING_XMP_SIGNATURE] < start:
        return False
    return any(positions[needle] >= start for needle in _GPS_NEEDLES)


def _scan_jpeg_run(buf, start: int, end: int, ctx: _Context) -> None:
    """Projde JPEG na ``start`` a všechny obrazy, které za ním v rozsahu následují (MPF, náhledy, gain mapy).

    Připojená data, která se jako JPEG nedají rozebrat (například video u „motion photo"), se přeskočí, pokud
    za nimi neleží EXIF ani XMP. Zbytek za posledním obrazem se prohledá na signatury EXIF a XMP, protože i bez
    JPEG hlavičky (SOI) může nést metadata. Počet pokusů je omezen (``_MAX_TRAILING_CANDIDATES``).

    :param buf: Bajty souboru.
    :param start: Pozice SOI prvního obrazu.
    :param end: Horní mez prohledávání.
    :param ctx: Stav průchodu.
    :raises GpsStripError: Pokud je struktura porušená nebo zbytek může nést neprohlédnutelná metadata.
    """
    pos = _scan_jpeg(buf, start, end, ctx)
    attempts = 0
    while True:
        candidate = buf.find(_JPEG_SOI, pos, end)
        if candidate == -1:
            break
        attempts += 1
        if attempts > _MAX_TRAILING_CANDIDATES:
            raise GpsStripError("Za koncem JPEG je příliš mnoho kandidátů na další obraz")
        found_before = ctx.found
        extension_before = {guid: (total, list(chunks)) for guid, (total, chunks) in ctx.xmp_extension.items()}
        try:
            pos = _scan_jpeg(buf, candidate, end, ctx)
            if (
                pos >= end
                and bytes(buf[end - 2 : end]) != _JPEG_EOI
                and _has_metadata_signature(buf, candidate, end, ctx)
            ):
                # Falešné SOI, které „pohltilo“ zbytek bez EOI: nelze říct, kam obraz sahá, a za ním může ležet EXIF.
                raise GpsStripError("Za falešným JPEG zůstala data, která mohou nést EXIF nebo XMP")
        except GpsStripError:
            # Neplatný kandidát se přeskočí, ale pokud za ním leží EXIF nebo XMP, nelze prohlásit, že je soubor čistý.
            if _has_metadata_signature(buf, candidate, end, ctx):
                raise
            # Přeskočený kandidát nesmí v kontextu nechat nález ani neúplné rozšířené XMP.
            ctx.found = found_before
            ctx.xmp_extension = extension_before
            logger.debug("core.gps_strip.trailing_candidate_skipped", extra={"offset": candidate})
            pos = candidate + 3
    if _has_metadata_signature(buf, pos, end, ctx):
        raise GpsStripError("Za koncem JPEG zůstala data, která mohou nést EXIF nebo XMP a nelze je rozebrat")


def _process_jpeg(buf, ctx: _Context) -> None:
    """Zpracuje hlavní JPEG a obrazy připojené za jeho EOI.

    :param buf: Bajty souboru.
    :param ctx: Stav průchodu.
    """
    _scan_jpeg_run(buf, 0, len(buf), ctx)
    _finish_extended_xmp(buf, ctx)


def _inflate_limited(data: bytes, ctx: "_Context") -> bytes:
    """Rozbalí zlib data s omezením výstupu na jeden chunk i na celý průchod souborem.

    :param data: Komprimovaná data.
    :param ctx: Stav průchodu; započítává se do něj souhrn rozbalených bajtů.
    :return: Rozbalená data.
    :raises GpsStripError: Pokud výstup přesáhne rozpočet, nebo jsou data neplatná či neúplná.
    """
    decompressor = zlib.decompressobj()
    out = decompressor.decompress(data, _MAX_PNG_TEXT_BYTES)
    if decompressor.unconsumed_tail or not decompressor.eof:
        raise GpsStripError("Textový chunk PNG je po rozbalení příliš velký nebo neúplný")
    ctx.inflated += len(out)
    if ctx.inflated > _MAX_PNG_INFLATED_TOTAL:
        raise GpsStripError("Textové chunky PNG jsou po rozbalení dohromady příliš velké")
    return out


def _is_inspected_png_text(key: bytes) -> bool:
    """Zjistí, zda se text PNG s tímto klíčem hledá na GPS (XMP a raw profily).

    :param key: Klíč textového chunku.
    :return: ``True`` u XMP a profilů „Raw profile type“.
    """
    return key == b"XML:com.adobe.xmp" or key.startswith(b"Raw profile type")


def _is_ignorable_png_text(buf, chunk_type: bytes, data_start: int, data_end: int) -> bool:
    """Zjistí, zda je nekomprimovaný textový chunk PNG takový, že se nečte (klíč není XMP ani raw profil).

    Klíč se čte přímo z bufferu a obsah se nekopíruje, takže velký chunk typu ``Comment`` nezabere paměť navíc.
    Komprimované chunky a chunky bez klíče se vždy rozeberou (:func:`_png_text`), aby se vadná struktura odmítla.

    :param buf: Bajty souboru.
    :param chunk_type: Typ chunku (``tEXt``, ``zTXt`` nebo ``iTXt``).
    :param data_start: Začátek dat chunku.
    :param data_end: Konec dat chunku.
    :return: ``True``, pokud lze chunk přeskočit bez kopie.
    """
    if chunk_type == b"zTXt":
        return False
    sep = buf.find(b"\x00", data_start, data_end)
    if sep == -1:
        return False
    if chunk_type == b"iTXt" and (sep + 1 >= data_end or buf[sep + 1] != 0):
        return False
    key = bytes(buf[data_start : min(sep, data_start + _PNG_KEY_PROBE)])
    return not _is_inspected_png_text(key)


def _charge_plain_text(key: bytes, text: bytes, ctx: "_Context") -> bytes:
    """Započítá nekomprimovaný text PNG do stejného rozpočtu jako rozbalený text, ale jen u textů, které se čtou.

    :param key: Klíč textového chunku.
    :param text: Nekomprimovaný text.
    :param ctx: Stav průchodu.
    :return: Nezměněný text.
    :raises GpsStripError: Pokud je čtený text delší než limit jednoho chunku nebo rozpočet celku.
    """
    if _is_inspected_png_text(key):
        if len(text) > _MAX_PNG_TEXT_BYTES:
            raise GpsStripError("Textový chunk PNG je příliš velký")
        ctx.inflated += len(text)
        if ctx.inflated > _MAX_PNG_INFLATED_TOTAL:
            raise GpsStripError("Textové chunky PNG jsou dohromady příliš velké")
    return text


def _png_text(chunk_type: bytes, data: bytes, ctx: "_Context"):
    """Rozebere textový chunk PNG.

    :param chunk_type: Typ chunku (``tEXt``, ``zTXt`` nebo ``iTXt``).
    :param data: Data chunku.
    :param ctx: Stav průchodu (rozpočet rozbalených bajtů).
    :return: Dvojice ``(klíč, text)``; text je u komprimovaných chunků rozbalený.
    :raises GpsStripError: Pokud chunk nelze rozebrat nebo se po rozbalení nevejde do rozpočtu.
    """
    key, sep, rest = data.partition(b"\x00")
    if not sep:
        raise GpsStripError("Chunk PNG bez klíče")
    try:
        if chunk_type == b"tEXt":
            return key, _charge_plain_text(key, rest, ctx)
        if chunk_type == b"zTXt":
            return key, _inflate_limited(rest[1:], ctx)
        compressed = rest[0]
        rest = rest[2:]
        rest = rest.split(b"\x00", 1)[1].split(b"\x00", 1)[1]
        return key, (_inflate_limited(rest, ctx) if compressed else _charge_plain_text(key, rest, ctx))
    except (IndexError, zlib.error) as err:
        raise GpsStripError("Chunk PNG nelze rozbalit") from err


def _raw_profile_has_gps(text: bytes, key: bytes, ctx: "_Context | None" = None) -> bool:
    """Zjistí, zda profil „Raw profile type" (hexadecimální EXIF nebo XMP z ImageMagick) nese GPS.

    :param text: Text chunku.
    :param key: Klíč chunku (obsahuje typ profilu).
    :param ctx: Stav průchodu; při čtení polohy se do něj přenesou nalezená GPS IFD.
    :return: Zda profil GPS obsahuje.
    """
    try:
        lines = text.strip().split(b"\n")
        blob = bytes.fromhex(b"".join(lines[2:]).decode("ascii"))
    except ValueError as err:
        raise GpsStripError("Neplatný profil PNG") from err
    if ctx is not None:
        ctx.inflated += len(blob)  # dekódovaný profil se počítá do téhož rozpočtu jako rozbalený text
        if ctx.inflated > _MAX_PNG_INFLATED_TOTAL:
            raise GpsStripError("Textové chunky PNG jsou dohromady příliš velké")
    kind = key.lower()
    if b"xmp" in kind or (b"app1" in kind and blob.startswith(_RAW_PROFILE_XMP_PREFIXES)):
        # Profil APP1 smí nést i paket XMP (ImageMagick ukládá APP1 JPEG beze změny); nesmí se číst jako TIFF.
        if ctx is not None:
            ctx.xmp_scanned += len(blob)
            if ctx.xmp_scanned > _MAX_XMP_SCAN_BYTES:
                raise GpsStripError("XMP je dohromady příliš velké")
        return _xmp_has_gps(blob)
    if b"exif" not in kind and b"app1" not in kind:
        # IPTC, ICC a další profily nejsou struktura TIFF a GPS v nich není.
        return False
    if blob.startswith(_JPEG_EXIF_PREFIX):
        blob = blob[6:]
    probe = _Context(edit=False, collect=ctx is not None and ctx.collect)
    if ctx is not None:
        # Rozpočty jsou společné pro celý soubor, ne pro každý chunk zvlášť.
        probe.entries, probe.work, probe.xmp_scanned = (
            ctx.entries,
            ctx.work,
            ctx.xmp_scanned,
        )
    _Tiff(bytearray(blob), 0, len(blob), probe).process()
    if ctx is not None:
        ctx.entries, ctx.work, ctx.xmp_scanned = (
            probe.entries,
            probe.work,
            probe.xmp_scanned,
        )
        ctx.gps_ifds.extend(probe.gps_ifds)
    return probe.found > 0


def _trailer_may_carry_gps(buf, begin: int, ctx: _Context) -> bool:
    """Zjistí, zda data za koncem PNG (IEND) vypadají jako metadata s možným GPS.

    Dekodéry data za IEND ignorují, ale jiné nástroje je čtou. Pokud se zbytek nedá rozebrat po chuncích
    a obsahuje EXIF nebo text GPS, nelze o souboru prohlásit, že GPS neobsahuje. Prohledání se započítává do
    rozpočtu práce a prohledaných bajtů XMP; zbytek se kopíruje jen po oknech omezené velikosti.

    :param buf: Bajty souboru.
    :param begin: Začátek bajtů za posledním rozebraným chunkem.
    :param ctx: Stav průchodu (rozpočet práce a prohledaných bajtů).
    :return: ``True``, pokud zbytek nese chunk ``eXIf``, signaturu Exif nebo text GPS.
    :raises GpsStripError: Pokud je rozpočet práce nebo prohledaných bajtů vyčerpán.
    """
    end = len(buf)
    ctx.charge(1 + (end - begin) // _SCAN_BYTES_PER_UNIT)
    return buf.find(b"eXIf", begin) != -1 or buf.find(b"Exif", begin) != -1 or ctx.xmp_has_gps_at(buf, begin, end)


def _process_png(buf, ctx: _Context) -> None:
    """Projde chunky PNG; po úpravě chunku přepočítá jeho CRC.

    :param buf: Bajty souboru.
    :param ctx: Stav průchodu.
    :raises GpsStripError: Pokud je struktura chunků porušená.
    """
    pos = 8
    after_iend = False
    while pos + 12 <= len(buf):
        ctx.charge(1)  # každý chunk se započítává do společného rozpočtu práce
        length = struct.unpack(">I", bytes(buf[pos : pos + 4]))[0]
        chunk_type = bytes(buf[pos + 4 : pos + 8])
        data_start, data_end = pos + 8, pos + 8 + length
        if data_end + 4 > len(buf):
            if after_iend:
                head = bytes(buf[data_start : data_start + _PNG_KEY_PROBE])
                if chunk_type in _PNG_TEXT_CHUNKS and _is_inspected_png_text(head.partition(b"\x00")[0]):
                    raise GpsStripError("Za koncem PNG je zkrácený textový chunk s XMP nebo profilem")
                if not _trailer_may_carry_gps(buf, pos, ctx):
                    return
            raise GpsStripError("Zkrácený chunk PNG")
        before = ctx.found
        neutralize = False
        if chunk_type == b"eXIf":
            _Tiff(buf, data_start, data_end, ctx).process()
        elif chunk_type in _PNG_TEXT_CHUNKS and not _is_ignorable_png_text(buf, chunk_type, data_start, data_end):
            if length > _MAX_PNG_TEXT_BYTES + _PNG_KEY_PROBE + 8:
                # Čtený chunk delší než limit (i komprimovaný, deflate data nezmenšuje o víc než hlavičku) se nekopíruje.
                raise GpsStripError("Textový chunk PNG je příliš velký")
            key, text = _png_text(chunk_type, bytes(buf[data_start:data_end]), ctx)
            if key == b"XML:com.adobe.xmp":
                neutralize = _xmp_has_gps(text)
            elif key.startswith(b"Raw profile type"):
                neutralize = _raw_profile_has_gps(text, key, ctx)
            if neutralize:
                ctx.found += 1
        if ctx.edit and ctx.found != before:
            if neutralize:
                buf[pos + 4 : pos + 8] = b"prVt"
                buf[data_start:data_end] = bytes(length)
            struct.pack_into(">I", buf, data_end, zlib.crc32(bytes(buf[pos + 4 : data_end])))
        pos = data_end + 4
        if chunk_type == b"IEND":
            after_iend = True
    if after_iend and pos < len(buf) and _trailer_may_carry_gps(buf, pos, ctx):
        raise GpsStripError("Za koncem PNG zůstala data, která mohou nést GPS a nelze je rozebrat")


def iter_boxes(buf, start: int, end: int, ctx: "_Context | None" = None):
    """Postupně vypisuje boxy ISO BMFF v daném rozsahu (generátor, nic se nematerializuje).

    Počet boxů jednoho kontejneru je omezen (``_MAX_BOXES``); je-li předán stav průchodu, každý box se navíc
    započítá do souhrnného rozpočtu práce.

    :param buf: Bajty souboru.
    :param start: Pozice prvního boxu.
    :param end: Konec rozsahu.
    :param ctx: Stav průchodu, do jehož rozpočtu se boxy započítávají (nepovinné).
    :return: Generátor trojic ``(typ, začátek dat, konec boxu)``.
    :raises GpsStripError: Pokud je velikost boxu neplatná nebo je boxů příliš mnoho.
    """
    pos = start
    count = 0
    while pos + 8 <= end:
        count += 1
        if count > _MAX_BOXES:
            raise GpsStripBudgetError("Příliš mnoho boxů HEIF")
        if ctx is not None:
            ctx.charge(1)
        size, box_type = struct.unpack(">I4s", bytes(buf[pos : pos + 8]))
        header = 8
        if size == 1:
            if pos + 16 > end:
                raise GpsStripError("Zkrácený box HEIF")
            size = struct.unpack(">Q", bytes(buf[pos + 8 : pos + 16]))[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            raise GpsStripError("Neplatná velikost boxu HEIF")
        yield box_type, pos + header, pos + size
        pos += size


def _read_uint(buf, pos: int, size: int) -> int:
    """Přečte big-endian celé číslo dané šířky (0 bajtů = 0).

    :param buf: Bajty souboru.
    :param pos: Pozice čtení.
    :param size: Šířka v bajtech.
    :return: Načtená hodnota.
    :raises GpsStripError: Pokud čtení vybočuje ze souboru.
    """
    if pos + size > len(buf):
        raise GpsStripError("Zkrácený box HEIF")
    return int.from_bytes(bytes(buf[pos : pos + size]), "big")


def _heif_items(buf, meta_start: int, meta_end: int, ctx: _Context) -> dict:
    """Najde v boxu ``meta`` položky EXIF a XMP a jejich umístění v souboru.

    :param buf: Bajty souboru.
    :param meta_start: Začátek dat boxu ``meta`` (za hlavičkou boxu).
    :param meta_end: Konec boxu ``meta``.
    :param ctx: Stav průchodu (rozpočet práce).
    :return: Slovník ``{id položky: (druh, začátek, konec)}``; druh je ``"exif"`` nebo ``"xmp"``.
    :raises GpsStripError: Pokud je umístění takové položky nepodporované nebo porušené.
    """
    children = iter_boxes(buf, meta_start + 4, meta_end, ctx)  # box meta je „full box" (verze a příznaky)
    kinds = {}
    declared = set()
    iloc = idat = None
    for box_type, begin, finish in children:
        if box_type == b"iinf":
            version = buf[begin]
            pos = begin + 4 + (2 if version == 0 else 4)
            for inner_type, inner_begin, inner_end in iter_boxes(buf, pos, finish, ctx):
                if inner_type != b"infe":
                    continue
                infe_version = buf[inner_begin]
                if infe_version < 2:
                    # Položky ve verzích 0 a 1 nenesou typ ``Exif``/``mime`` stejným způsobem; nelze říct, co obsahují.
                    raise GpsStripError("Položka infe ve verzi 0 nebo 1 nelze rozebrat")
                id_size = 2 if infe_version == 2 else 4
                item_id = _read_uint(buf, inner_begin + 4, id_size)
                item_type = bytes(buf[inner_begin + 4 + id_size + 2 : inner_begin + 4 + id_size + 6])
                tail = bytes(buf[inner_begin + 4 + id_size + 6 : inner_end])
                if item_id in declared:
                    # Druhá deklarace téže položky by přepsala její druh a EXIF by se prohledal jako XMP (nebo naopak).
                    raise GpsStripError("Opakovaná položka infe v HEIF")
                declared.add(item_id)
                if item_type == b"Exif":
                    kinds[item_id] = "exif"
                elif item_type == b"mime":
                    # Za názvem položky následuje content_type a nepovinný content_encoding (řetězce ukončené nulou).
                    fields = tail.split(b"\x00", 3)
                    content_type = fields[1] if len(fields) > 1 else b""
                    content_encoding = fields[2] if len(fields) > 2 else b""
                    if content_type.lower().startswith(b"application/rdf+xml"):
                        if content_encoding:
                            # Komprimované XMP (např. deflate) nelze prohledat ani upravit na místě.
                            raise GpsStripError("XMP v HEIF je uložené s kódováním obsahu")
                        kinds[item_id] = "xmp"
        elif box_type == b"iloc":
            if iloc is not None:
                # Druhý box by přepsal první a extenty z prvního by se neprohledaly.
                raise GpsStripError("Opakovaný box iloc v HEIF")
            iloc = (begin, finish)
        elif box_type == b"idat":
            if idat is not None:
                # Druhý box by přepsal první a položky uložené v prvním by se neprohledaly.
                raise GpsStripError("Opakovaný box idat v HEIF")
            idat = (begin, finish)
    if not kinds:
        return {}
    if iloc is None:
        raise GpsStripError("HEIF nemá box iloc")
    begin, finish = iloc
    version = buf[begin]
    sizes = _read_uint(buf, begin + 4, 2)
    offset_size, length_size, base_size = (
        sizes >> 12,
        (sizes >> 8) & 0xF,
        (sizes >> 4) & 0xF,
    )
    index_size = sizes & 0xF if version in (1, 2) else 0
    if offset_size + length_size + index_size == 0:
        raise GpsStripError("Neplatná velikost polí v boxu iloc")
    pos = begin + 6
    count_size = 2 if version < 2 else 4
    count = _read_uint(buf, pos, count_size)
    pos += count_size
    items = {}
    others = []  # extenty ostatních položek (obrazová data), do kterých EXIF/XMP zasahovat nesmí
    for _ in range(count):
        ctx.charge(1)
        if pos > finish:
            raise GpsStripError("Porušený box iloc")
        item_id = _read_uint(buf, pos, count_size)
        pos += count_size
        method = 0
        if version in (1, 2):
            method = _read_uint(buf, pos, 2) & 0xF
            pos += 2
        data_reference = _read_uint(buf, pos, 2)
        pos += 2
        base = _read_uint(buf, pos, base_size)
        pos += base_size
        extents = _read_uint(buf, pos, 2)
        pos += 2
        found = []
        for _ in range(extents):
            ctx.charge(1)
            if pos > finish:
                raise GpsStripError("Porušený box iloc")
            pos += index_size
            offset = _read_uint(buf, pos, offset_size)
            length = _read_uint(buf, pos + offset_size, length_size)
            pos += offset_size + length_size
            found.append((offset, length))
        if pos > finish:
            raise GpsStripError("Porušený box iloc")
        if item_id not in kinds:
            if data_reference == 0 and method in (0, 1):
                origin = 0
                if method == 1 and idat is not None:
                    origin = idat[0]  # extenty v ``idat`` se převedou na pozice v souboru
                if method == 0 or idat is not None:
                    others.extend(
                        (origin + base + offset, origin + base + offset + length) for offset, length in found if length
                    )
            continue
        if data_reference != 0:
            raise GpsStripError("EXIF/XMP v HEIF je uložen v externím zdroji dat")
        if len(found) != 1 or found[0][1] == 0:
            raise GpsStripError("Nepodporované umístění EXIF/XMP v HEIF")
        low, high = 0, len(buf)
        if method == 0:
            absolute = base + found[0][0]
        elif method == 1 and idat is not None:
            low, high = idat
            absolute = low + base + found[0][0]
        else:
            raise GpsStripError("Nepodporované umístění EXIF/XMP v HEIF")
        if absolute < low or absolute + found[0][1] > high:
            raise GpsStripError("EXIF/XMP v HEIF leží mimo svůj box nebo soubor")
        if item_id in items:
            # Druhý záznam téže položky by přepsal první a jeho EXIF/XMP by se neprohledal.
            raise GpsStripError("Opakovaná položka EXIF/XMP v boxu iloc")
        items[item_id] = (kinds[item_id], absolute, absolute + found[0][1])
    targets = sorted((b, e) for _kind, b, e in items.values())
    other_starts, other_ends = _merge_intervals(others)
    if any(_intervals_overlap(other_starts, other_ends, t_begin, t_end) for t_begin, t_end in targets) or any(
        targets[i][1] > targets[i + 1][0] for i in range(len(targets) - 1)
    ):
        raise GpsStripError("EXIF/XMP v HEIF zasahuje do jiných položek")
    if set(items) != set(kinds):
        raise GpsStripError("EXIF/XMP položka HEIF nemá umístění")
    return items


def _process_heif(buf, ctx: _Context) -> None:
    """Zpracuje položky EXIF a XMP souboru HEIF/HEIC/AVIF; obrazová data se nečtou.

    :param buf: Bajty souboru.
    :param ctx: Stav průchodu.
    :raises GpsStripError: Pokud je struktura boxů porušená.
    """
    zeroed = set()
    for box_type, begin, finish in iter_boxes(buf, 0, len(buf), ctx):
        if box_type != b"meta":
            continue
        for kind, start, end in _heif_items(buf, begin, finish, ctx).values():
            if kind == "xmp":
                if ctx.xmp_has_gps_at(buf, start, end):
                    ctx.found += 1
                    if ctx.edit and (start, end) not in zeroed:
                        zeroed.add((start, end))
                        buf[start:end] = bytes(end - start)
                continue
            if end - start < 8:
                raise GpsStripError("Položka EXIF v HEIF je zkrácená")
            tiff = start + 4 + struct.unpack(">I", bytes(buf[start : start + 4]))[0]
            _Tiff(buf, tiff, end, ctx).process()


def _detect(data: bytes) -> str:
    """Rozpozná formát podle začátku souboru.

    :param data: Obsah souboru.
    :return: ``"jpeg"``, ``"png"``, ``"tiff"`` nebo ``"heif"``.
    :raises GpsStripError: Pokud formát není podporován.
    """
    if data.startswith(_JPEG_SOI):
        return "jpeg"
    if data.startswith(_PNG_SIGNATURE):
        return "png"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if data[4:8] == b"ftyp" and len(data) >= 16:
        size = struct.unpack(">I", data[:4])[0]
        if 16 <= size <= min(_FTYP_MAX_SIZE, len(data)):
            brands = {data[8:12]} | {data[i : i + 4] for i in range(16, size - 3, 4)}
            if brands & _HEIF_BRANDS:
                return "heif"
    raise GpsStripError("Nepodporovaný formát souboru")


def _scan(buf, kind: str, ctx: _Context) -> None:
    """Spustí průchod odpovídající formátu.

    :param buf: Bajty souboru.
    :param kind: Formát vrácený :func:`_detect`.
    :param ctx: Stav průchodu.
    """
    if kind == "jpeg":
        _process_jpeg(buf, ctx)
    elif kind == "png":
        _process_png(buf, ctx)
    elif kind == "heif":
        _process_heif(buf, ctx)
    else:
        _Tiff(buf, 0, len(buf), ctx).process()


def remove_gps_lossless(data: bytes) -> tuple:
    """Odstraní GPS metadata z JPEG, PNG, TIFF nebo HEIF/HEIC/AVIF bez dekódování a překódování obrazu.

    Nejprve se soubor jen prohledá; bez GPS se vrátí beze změny a bez kopie. Při nálezu se pořídí
    jedna kopie, GPS se v ní přepíše na místě (délka souboru se nemění) a výsledek se znovu prohledá.

    :param data: Obsah souboru.
    :return: Dvojice ``(obsah, změněno)``; obsah je bez GPS, ``změněno`` je ``False`` u souboru bez GPS.
    :raises GpsStripError: Pokud soubor nelze rozebrat, nebo po úpravě v něm GPS zůstalo.
    """
    kind = _detect(data)
    try:
        probe = _Context(edit=False)
        _scan(data, kind, probe)
        if probe.found == 0:
            return data, False
        buf = bytearray(data)
        _scan(buf, kind, _Context(edit=True))
        check = _Context(edit=False)
        _scan(buf, kind, check)
    except (struct.error, IndexError) as err:
        raise GpsStripError("Soubor má porušenou strukturu") from err
    if check.found:
        logger.error(
            "core.gps_strip.verification_failed",
            extra={"kind": kind, "remaining": check.found},
        )
        raise GpsStripError("Po úpravě v souboru zůstala GPS data")
    logger.debug("core.gps_strip.removed", extra={"kind": kind, "found": probe.found})
    return bytes(buf), True


@dataclass(frozen=True)
class GpsPosition:
    """Poloha přečtená z GPS metadat fotografie.

    :param latitude: Zeměpisná šířka ve stupních, kladná na sever (-90 až 90).
    :param longitude: Zeměpisná délka ve stupních, kladná na východ (-180 až 180).
    :param altitude: Nadmořská výška v metrech (záporná pod hladinou moře), pokud je v souboru.
    :param datum: Geodetický systém z tagu ``GPSMapDatum`` (obvykle ``WGS-84``), pokud je v souboru.
    """

    latitude: float
    longitude: float
    altitude: float | None = None
    datum: str | None = None


_GPS_TAG_LAT_REF, _GPS_TAG_LAT, _GPS_TAG_LON_REF, _GPS_TAG_LON = 1, 2, 3, 4
_GPS_TAG_ALT_REF, _GPS_TAG_ALT, _GPS_TAG_STATUS, _GPS_TAG_DATUM = 5, 6, 9, 18
_TYPE_ASCII, _TYPE_RATIONAL, _TYPE_SRATIONAL = 2, 5, 10


def _rationals(endian: str, field: tuple) -> list | None:
    """Rozloží pole typu RATIONAL na seznam desetinných čísel.

    :param endian: Pořadí bajtů (``"<"`` nebo ``">"``).
    :param field: Trojice ``(typ pole, počet hodnot, bajty)`` z GPS IFD.
    :return: Seznam hodnot, nebo ``None`` při jiném typu, nulovém jmenovateli či zkráceném poli.
    """
    type_id, count, raw = field
    if type_id not in (_TYPE_RATIONAL, _TYPE_SRATIONAL) or count < 1 or len(raw) < 8 * count:
        return None
    # Některé fotoaparáty (např. Nokia) zapisují souřadnice nestandardně jako SRATIONAL (typ 10).
    code = "I" if type_id == _TYPE_RATIONAL else "i"
    numbers = struct.unpack(endian + "%d%s" % (2 * count, code), raw[: 8 * count])
    if any(denominator == 0 for denominator in numbers[1::2]):
        return None
    return [numbers[i] / numbers[i + 1] for i in range(0, 2 * count, 2)]


def _ascii(field: tuple | None) -> str | None:
    """Vrátí text pole typu ASCII bez koncové nuly.

    :param field: Trojice ``(typ pole, počet hodnot, bajty)``, nebo ``None``.
    :return: Text, nebo ``None``, pokud pole chybí či není ASCII.
    """
    if field is None or field[0] != _TYPE_ASCII:
        return None
    return field[2].split(b"\x00", 1)[0].decode("ascii", "replace").strip() or None


def _degrees(
    endian: str,
    values: dict,
    tag: int,
    ref_tag: int,
    positive: str,
    negative: str,
    limit: float,
):
    """Převede souřadnici ve stupních, minutách a vteřinách na desetinné stupně.

    :param endian: Pořadí bajtů.
    :param values: Záznamy GPS IFD.
    :param tag: Tag souřadnice (šířka ``2``, délka ``4``).
    :param ref_tag: Tag světové strany (``1`` resp. ``3``).
    :param positive: Označení kladné strany (``N`` resp. ``E``).
    :param negative: Označení záporné strany (``S`` resp. ``W``).
    :param limit: Nejvyšší povolená absolutní hodnota ve stupních.
    :return: Desetinné stupně, nebo ``None``, pokud je údaj neúplný nebo mimo rozsah.
    """
    parts = _rationals(endian, values[tag]) if tag in values else None
    ref = (_ascii(values.get(ref_tag)) or "").upper()
    if not parts or len(parts) not in (2, 3) or ref not in (positive, negative):
        return None
    degrees = parts[0] + parts[1] / 60 + (parts[2] / 3600 if len(parts) == 3 else 0)
    if not 0 <= degrees <= limit:
        return None
    return degrees if ref == positive else -degrees


def _position_from_ifd(endian: str, values: dict) -> GpsPosition | None:
    """Sestaví polohu z jednoho GPS IFD.

    Položka se zahodí, pokud ``GPSStatus`` hlásí neplatné měření (``V``) nebo pokud je poloha přesně
    ``0, 0`` (typická hodnota fotoaparátu, který nezískal signál).

    :param endian: Pořadí bajtů.
    :param values: Záznamy GPS IFD.
    :return: Poloha, nebo ``None``, pokud IFD použitelnou polohu nenese.
    """
    status = _ascii(values.get(_GPS_TAG_STATUS))
    if status and status.upper().startswith("V"):
        return None
    latitude = _degrees(endian, values, _GPS_TAG_LAT, _GPS_TAG_LAT_REF, "N", "S", 90)
    longitude = _degrees(endian, values, _GPS_TAG_LON, _GPS_TAG_LON_REF, "E", "W", 180)
    if latitude is None or longitude is None or (latitude == 0 and longitude == 0):
        return None
    altitude = None
    parts = _rationals(endian, values[_GPS_TAG_ALT]) if _GPS_TAG_ALT in values else None
    if parts and len(parts) == 1:
        altitude = parts[0]
        reference = values.get(_GPS_TAG_ALT_REF)
        if reference and reference[2][:1] == b"\x01":
            altitude = -altitude
    return GpsPosition(latitude, longitude, altitude, _ascii(values.get(_GPS_TAG_DATUM)))


def read_gps_position(data: bytes) -> GpsPosition | None:
    """Přečte polohu z GPS metadat fotografie (EXIF v JPEG, PNG, TIFF a HEIF/HEIC/AVIF), aniž by cokoli měnila.

    Obraz se nedekóduje. Funkce je určena k vytěžení polohy PŘED odstraněním GPS
    (:func:`remove_gps_lossless`); pro ověření, že soubor GPS neobsahuje, slouží jen ta druhá.
    Vrací první použitelnou polohu v pořadí, v jakém jsou GPS IFD v souboru. GPS uložené jen v XMP se nečte.

    :param data: Obsah souboru.
    :return: Poloha, nebo ``None``, pokud soubor polohu nenese, je neplatná či ji nelze spolehlivě přečíst
        (nepodporovaný nebo poškozený soubor). Funkce nikdy nevyvolá :class:`GpsStripError`.
    """
    try:
        kind = _detect(data)
        ctx = _Context(edit=False, collect=True)
        _scan(data, kind, ctx)
    except (GpsStripError, struct.error, IndexError):
        return None
    for endian, values in ctx.gps_ifds:
        position = _position_from_ifd(endian, values)
        if position is not None:
            return position
    return None

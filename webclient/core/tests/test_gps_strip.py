"""
Testy bezeztrátového odstranění GPS metadat (``core.gps_strip``, issue #4229).

Klíčová vlastnost: obrazová data, délka souboru ani ostatní metadata se nesmí změnit; mizí jen GPS.
EXIF se v testech skládá ručně, aby šlo ověřit obě pořadí bajtů a odkazy mimo záznam.
"""

import inspect
import io
import struct
import time
import tracemalloc
import zlib
from unittest import mock

import numpy as np
from core.gps_strip import (
    _GPS_NEEDLES,
    _JPEG_EXIF_PREFIX,
    _TRAILING_XMP_EXTENSION_SIGNATURE,
    _TRAILING_XMP_SIGNATURE,
    TAG_SUB_IFDS,
    GpsStripBudgetError,
    GpsStripError,
    _Context,
    _has_metadata_signature,
    _intervals_overlap,
    _merge_intervals,
    iter_boxes,
    read_gps_position,
    remove_gps_lossless,
)
from core.image_dimensions import exceeds_max_side, image_dimensions
from django.test import SimpleTestCase
from PIL import ExifTags, Image, ImageCms
from PIL.JpegImagePlugin import get_sampling


def build_exif_block(endian="<", with_gps=True, make=b"TestCam\x00", thumbnail=None):
    """Složí TIFF blok EXIF: IFD0 (Make, GPS ukazatel), GPS IFD a hodnoty mimo záznam.

    :param endian: ``"<"`` nebo ``">"``.
    :param with_gps: Zda IFD0 nese ukazatel na GPS IFD.
    :param make: Hodnota tagu Make.
    :param thumbnail: JPEG miniatura pro IFD1, nebo ``None``.
    :return: Bajty TIFF bloku.
    """
    e = endian
    header = (b"II*\x00" if e == "<" else b"MM\x00*") + struct.pack(e + "I", 8)
    n0 = 2 if with_gps else 1
    ifd0_size = 2 + 12 * n0 + 4
    make_off = 8 + ifd0_size
    gps_off = make_off + len(make)
    gps_size = 2 + 12 * 2 + 4
    lat_off = gps_off + gps_size
    lat = struct.pack(e + "6I", 50, 1, 5, 1, 12, 1)
    ifd1_off = lat_off + len(lat) if thumbnail else 0
    ifd0 = struct.pack(e + "H", n0)
    ifd0 += struct.pack(e + "HHII", 0x010F, 2, len(make), make_off)
    if with_gps:
        ifd0 += struct.pack(e + "HHII", 0x8825, 4, 1, gps_off)
    ifd0 += struct.pack(e + "I", ifd1_off)
    gps = struct.pack(e + "H", 2)
    gps += struct.pack(e + "HHI", 1, 2, 2) + b"N\x00\x00\x00"
    gps += struct.pack(e + "HHII", 2, 5, 3, lat_off)
    gps += struct.pack(e + "I", 0)
    block = header + ifd0 + make
    if with_gps:
        block += gps + lat
    if thumbnail:
        t_off = ifd1_off + 2 + 12 * 2 + 4
        ifd1 = struct.pack(e + "H", 2)
        ifd1 += struct.pack(e + "HHII", 0x0201, 4, 1, t_off)
        ifd1 += struct.pack(e + "HHII", 0x0202, 4, 1, len(thumbnail))
        ifd1 += struct.pack(e + "I", 0)
        block += ifd1 + thumbnail
    return block


def plain_jpeg(size=(96, 64), quality=95):
    """Vyrobí JPEG s ICC profilem a dpi, ale bez EXIF.

    :param size: Rozměr obrazu.
    :param quality: Kvalita JPEG.
    :return: Bajty JPEG.
    """
    rng = np.random.default_rng(7)
    image = Image.fromarray((rng.random((size[1], size[0], 3)) * 255).astype("uint8"))
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality, subsampling=0, icc_profile=icc, dpi=(300, 300))
    return out.getvalue()


def app1(payload):
    """Zabalí data do segmentu APP1.

    :param payload: Data segmentu.
    :return: Bajty segmentu včetně markeru a délky.
    """
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def with_segments(jpeg, *segments):
    """Vloží segmenty bezprostředně za SOI.

    :param jpeg: Bajty JPEG.
    :param segments: Hotové segmenty.
    :return: Bajty JPEG s vloženými segmenty.
    """
    return jpeg[:2] + b"".join(segments) + jpeg[2:]


def pixels(data):
    """Dekóduje obraz do pole.

    :param data: Bajty obrazu.
    :return: Pole pixelů.
    """
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))


class JpegGpsStripTests(SimpleTestCase):
    """Bezeztrátové odstranění GPS z JPEG."""

    def check_lossless(self, original, result):
        """Ověří, že se pixely, ICC, dpi, podvzorkování a délka nezměnily a GPS zmizelo.

        :param original: Bajty před úpravou.
        :param result: Bajty po úpravě.
        """
        self.assertEqual(len(original), len(result))
        np.testing.assert_array_equal(pixels(original), pixels(result))
        before, after = Image.open(io.BytesIO(original)), Image.open(io.BytesIO(result))
        self.assertEqual(before.info["icc_profile"], after.info["icc_profile"])
        self.assertEqual(before.info["dpi"], after.info["dpi"])
        self.assertEqual(get_sampling(before), get_sampling(after))
        exif = after.getexif()
        self.assertNotIn(ExifTags.IFD.GPSInfo, exif)
        self.assertEqual(exif.get_ifd(ExifTags.IFD.GPSInfo), {})

    def test_both_endians_strip_gps_and_keep_everything_else(self):
        """GPS zmizí v obou endianitách a ostatní EXIF zůstane."""
        for endian in ("<", ">"):
            with self.subTest(endian=endian):
                original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block(endian)))
                result, changed = remove_gps_lossless(original)
                self.assertTrue(changed)
                self.check_lossless(original, result)
                exif = Image.open(io.BytesIO(result)).getexif()
                self.assertEqual(exif[0x010F], "TestCam")
                # Hodnoty GPS IFD (včetně těch uložených mimo záznam) jsou vynulované.
                self.assertNotIn(struct.pack(endian + "6I", 50, 1, 5, 1, 12, 1), result)
                # Vynulovaný je i samotný GPS IFD (záznam GPSLatitudeRef), nejen jeho hodnoty.
                self.assertNotIn(struct.pack(endian + "HHI", 1, 2, 2) + b"N\x00\x00\x00", result)

    def test_without_gps_returns_same_object(self):
        """JPEG bez GPS se vrací jako tentýž objekt."""
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block(with_gps=False)))
        result, changed = remove_gps_lossless(original)
        self.assertFalse(changed)
        self.assertIs(result, original)

    def test_file_without_exif_is_unchanged(self):
        """JPEG bez EXIF se nemění."""
        original = plain_jpeg()
        self.assertEqual(remove_gps_lossless(original), (original, False))

    def test_entropy_data_is_byte_identical(self):
        """Obrazová data za SOS zůstanou bajtově shodná."""
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block()))
        result, _ = remove_gps_lossless(original)
        sos = original.rindex(b"\xff\xda")
        self.assertEqual(original[sos:], result[sos:])

    def test_xmp_with_gps_is_neutralized_in_place(self):
        """XMP s GPS se vynuluje beze změny délky souboru."""
        xmp = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta><exif:GPSLatitude>50,5N</exif:GPSLatitude></x:xmpmeta>"
        original = with_segments(plain_jpeg(), app1(xmp))
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertEqual(len(original), len(result))
        self.assertNotIn(b"GPSLatitude", result)
        np.testing.assert_array_equal(pixels(original), pixels(result))

    def test_xmp_without_gps_is_kept(self):
        """XMP bez GPS zůstane."""
        xmp = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta><dc:title>Nalez</dc:title></x:xmpmeta>"
        original = with_segments(plain_jpeg(), app1(xmp))
        self.assertEqual(remove_gps_lossless(original), (original, False))

    def test_gps_in_appended_second_image_is_removed(self):
        """GPS v druhém obrazu připojeném za EOI se odstraní."""
        first = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block()))
        second = with_segments(plain_jpeg((32, 32)), app1(b"Exif\x00\x00" + build_exif_block(">")))
        original = first + second
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertEqual(len(original), len(result))
        self.assertNotIn(struct.pack("<6I", 50, 1, 5, 1, 12, 1), result)
        self.assertNotIn(struct.pack(">6I", 50, 1, 5, 1, 12, 1), result)

    def test_gps_in_exif_thumbnail_is_removed(self):
        """GPS v miniatuře uvnitř EXIF se odstraní."""
        thumb = with_segments(plain_jpeg((16, 16)), app1(b"Exif\x00\x00" + build_exif_block(">")))
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block("<", thumbnail=thumb)))
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertNotIn(struct.pack(">6I", 50, 1, 5, 1, 12, 1), result)
        self.assertNotIn(struct.pack("<6I", 50, 1, 5, 1, 12, 1), result)

    def test_trailing_non_jpeg_data_is_ignored(self):
        """Neobrazová data za koncem souboru se přeskočí."""
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block())) + b"\xff\xd8\xff\x00junk"
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertEqual(len(original), len(result))

    def test_gps_pointer_outside_block_is_removed_without_error(self):
        """Ukazatel GPS celý mimo blok EXIF neodkazuje na žádná data: ukazatel se odstraní, soubor se neodmítne."""
        block = bytearray(build_exif_block())
        struct.pack_into("<I", block, 8 + 2 + 12 + 8, 0x7FFFFFF0)  # GPS ukazatel mimo blok
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + bytes(block)))
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertEqual(len(result), len(original))
        self.assertIsNone(read_gps_position(result))

    def test_gps_ifd_truncated_inside_block_fails_closed(self):
        """GPS IFD, který začíná v bloku, ale jeho záznamy z bloku vybíhají, se odmítne (hodnoty nelze vynulovat)."""
        block = bytearray(build_exif_block())
        gps_off = struct.unpack_from("<I", block, 8 + 2 + 12 + 8)[0]
        struct.pack_into("<H", block, gps_off, 5000)  # IFD slibuje víc záznamů, než se do bloku vejde
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + bytes(block)))
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(original)

    def test_truncated_segment_fails_closed(self):
        """Zkrácený segment skončí chybou."""
        original = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block()))
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(original[:40])

    def test_unsupported_format_fails_closed(self):
        """Nepodporovaný formát skončí chybou."""
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(b"GIF89a....")

    def test_real_pillow_exif_with_gps(self):
        """EXIF zapsaný Pillow se zpracuje a GPS zmizí."""
        image = Image.fromarray(np.zeros((40, 40, 3), "uint8"))
        exif = Image.Exif()
        exif[0x010F] = "Pillow"
        exif.get_ifd(ExifTags.IFD.GPSInfo).update({1: "N", 2: (50.0, 5.0, 12.0), 3: "E", 4: (14.0, 25.0, 0.0)})
        out = io.BytesIO()
        image.save(out, "JPEG", quality=90, exif=exif)
        original = out.getvalue()
        self.assertTrue(Image.open(io.BytesIO(original)).getexif().get_ifd(ExifTags.IFD.GPSInfo))
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        after = Image.open(io.BytesIO(result)).getexif()
        self.assertEqual(after[0x010F], "Pillow")
        self.assertEqual(after.get_ifd(ExifTags.IFD.GPSInfo), {})
        np.testing.assert_array_equal(pixels(original), pixels(result))


class PngGpsStripTests(SimpleTestCase):
    """Bezeztrátové odstranění GPS z PNG."""

    def png_with_exif(self):
        """Vytvoří PNG s EXIF včetně GPS."""
        image = Image.fromarray((np.arange(48 * 48 * 3) % 251).astype("uint8").reshape(48, 48, 3))
        exif = Image.Exif()
        exif[0x010F] = "PngCam"
        exif.get_ifd(ExifTags.IFD.GPSInfo).update({1: "N", 2: (50.0, 5.0, 12.0)})
        out = io.BytesIO()
        image.save(out, "PNG", exif=exif, dpi=(300, 300))
        return out.getvalue()

    def test_exif_chunk_gps_removed_crc_valid_pixels_equal(self):
        """GPS v eXIf zmizí, CRC platí a pixely jsou shodné."""
        original = self.png_with_exif()
        self.assertTrue(Image.open(io.BytesIO(original)).getexif().get_ifd(ExifTags.IFD.GPSInfo))
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertEqual(len(original), len(result))
        opened = Image.open(io.BytesIO(result))
        opened.load()  # Pillow ověřuje CRC chunků
        self.assertEqual(opened.getexif()[0x010F], "PngCam")
        self.assertEqual(opened.getexif().get_ifd(ExifTags.IFD.GPSInfo), {})
        self.assertEqual(opened.info["dpi"][0], Image.open(io.BytesIO(original)).info["dpi"][0])
        np.testing.assert_array_equal(pixels(original), pixels(result))

    def test_xmp_chunk_with_gps_neutralized(self):
        """XMP chunk s GPS se neutralizuje."""
        original = self.png_with_exif()
        text = b"XML:com.adobe.xmp\x00\x00\x00\x00\x00<x><exif:GPSLatitude>1</exif:GPSLatitude></x>"
        chunk = struct.pack(">I", len(text)) + b"iTXt" + text + struct.pack(">I", zlib.crc32(b"iTXt" + text))
        iend = original.rindex(b"IEND") - 4
        original = original[:iend] + chunk + original[iend:]
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertNotIn(b"GPSLatitude", result)
        Image.open(io.BytesIO(result)).load()

    def test_iptc_raw_profile_is_not_parsed_as_tiff(self):
        """Profil IPTC se nečte jako TIFF."""
        original = self.png_with_exif()
        hex_profile = b"\n" + b"iptc\n       4\n" + b"1c0200001c"
        text = b"Raw profile type iptc\x00\x00" + zlib.compress(hex_profile)
        chunk = struct.pack(">I", len(text)) + b"zTXt" + text + struct.pack(">I", zlib.crc32(b"zTXt" + text))
        iend = original.rindex(b"IEND") - 4
        data = original[:iend] + chunk + original[iend:]
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)  # GPS z eXIf se odstraní, profil IPTC chybu nevyvolá
        Image.open(io.BytesIO(result)).load()

    def test_png_without_gps_unchanged(self):
        """PNG bez GPS se nemění."""
        image = Image.fromarray(np.zeros((8, 8, 3), "uint8"))
        out = io.BytesIO()
        image.save(out, "PNG")
        data = out.getvalue()
        self.assertEqual(remove_gps_lossless(data), (data, False))


def build_tiff(endian="<", width=4, height=3):
    """Složí minimální nekomprimovaný RGB TIFF s GPS IFD (Pillow GPS do TIFF zapsat neumí).

    :param endian: ``"<"`` nebo ``">"``.
    :param width: Šířka obrazu.
    :param height: Výška obrazu.
    :return: Dvojice ``(bajty TIFF, pixelová data)``.
    """
    e = endian
    pixel_data = bytes((i * 7) % 256 for i in range(width * height * 3))
    n = 11
    ifd_size = 2 + 12 * n + 4
    bits_off = 8 + ifd_size
    make = b"TiffCam\x00"
    make_off = bits_off + 6
    gps_off = make_off + len(make)
    lat_off = gps_off + 2 + 24 + 4
    pix_off = lat_off + 24

    def entry(tag, type_id, count, value):
        if type_id == 3 and count == 1:
            return struct.pack(e + "HHI", tag, type_id, count) + struct.pack(e + "H", value) + b"\x00\x00"
        return struct.pack(e + "HHII", tag, type_id, count, value)

    ifd = struct.pack(e + "H", n)
    ifd += entry(256, 4, 1, width) + entry(257, 4, 1, height) + entry(258, 3, 3, bits_off)
    ifd += entry(259, 3, 1, 1) + entry(262, 3, 1, 2) + entry(0x010F, 2, len(make), make_off)
    ifd += entry(273, 4, 1, pix_off) + entry(277, 3, 1, 3) + entry(278, 4, 1, height)
    ifd += entry(279, 4, 1, len(pixel_data)) + entry(0x8825, 4, 1, gps_off)
    ifd += struct.pack(e + "I", 0)
    gps = struct.pack(e + "H", 2) + struct.pack(e + "HHI", 1, 2, 2) + b"N\x00\x00\x00"
    gps += struct.pack(e + "HHII", 2, 5, 3, lat_off) + struct.pack(e + "I", 0)
    data = (b"II*\x00" if e == "<" else b"MM\x00*") + struct.pack(e + "I", 8) + ifd
    data += struct.pack(e + "3H", 8, 8, 8) + make + gps + struct.pack(e + "6I", 50, 1, 5, 1, 12, 1) + pixel_data
    return data, pixel_data


class TiffGpsStripTests(SimpleTestCase):
    """Bezeztrátové odstranění GPS z TIFF."""

    def test_both_endians_pixels_and_length_unchanged(self):
        """GPS zmizí v obou endianitách; pixely i délka zůstanou."""
        for endian in ("<", ">"):
            with self.subTest(endian=endian):
                original, pixel_data = build_tiff(endian)
                result, changed = remove_gps_lossless(original)
                self.assertTrue(changed)
                self.assertEqual(len(original), len(result))
                self.assertTrue(result.endswith(pixel_data))
                opened = Image.open(io.BytesIO(result))
                self.assertNotIn(ExifTags.IFD.GPSInfo, opened.tag_v2)
                self.assertEqual(opened.getexif()[0x010F], "TiffCam")
                self.assertEqual(opened.tobytes(), pixel_data)
                self.assertNotIn(struct.pack(endian + "6I", 50, 1, 5, 1, 12, 1), result)

    def test_tiff_without_gps_unchanged(self):
        """TIFF bez GPS se nemění."""
        original, _ = build_tiff()
        index = original.index(struct.pack("<HHI", 0x8825, 4, 1))
        # Tag GPS přepíšeme na nepoužitý tag, takže soubor GPS nenese.
        patched = original[:index] + struct.pack("<H", 0xC000) + original[index + 2 :]
        self.assertEqual(remove_gps_lossless(patched), (patched, False))

    def test_nonsense_next_ifd_link_is_treated_as_end_of_chain(self):
        """Nesmyslný odkaz na další IFD se bere jako konec řetězu."""
        original, pixel_data = build_tiff("<")
        link = 8 + 2 + 12 * 11  # pozice odkazu na další IFD v prvním IFD
        patched = original[:link] + struct.pack("<I", len(original) + 100) + original[link + 4 :]
        result, changed = remove_gps_lossless(patched)
        self.assertTrue(changed)
        self.assertTrue(result.endswith(pixel_data))

    def test_unsupported_tiff_variant_fails_closed(self):
        """Nepodporovaná varianta TIFF skončí chybou."""
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(b"II+\x00" + b"\x00" * 16)


def box(box_type, payload):
    """Složí box ISO BMFF.

    :param box_type: Čtyřznakový typ boxu.
    :param payload: Obsah boxu.
    :return: Bajty boxu.
    """
    return struct.pack(">I", 8 + len(payload)) + box_type + payload


def build_heif(
    with_gps=True,
    xmp=None,
    exif=None,
    duplicate_exif=None,
    extra_infe=None,
    duplicate_iloc=False,
    xmp_encoding=b"",
    idat_boxes=0,
):
    """Složí minimální HEIF s položkou Exif (a volitelně XMP) uloženou v ``mdat``.

    :param with_gps: Zda EXIF nese GPS.
    :param xmp: Obsah XMP, nebo ``None``.
    :param exif: Hotový TIFF blok EXIF, který nahradí výchozí (``with_gps`` se pak ignoruje).
    :param duplicate_exif: TIFF blok, který se do ``iloc`` zapíše podruhé pod stejným ``item_id`` jako Exif.
    :param extra_infe: Další deklarace ``(item_id, typ, content type)`` přidaná do ``iinf`` za ostatní.
    :param duplicate_iloc: Zda se box ``iloc`` v ``meta`` zopakuje.
    :param xmp_encoding: Hodnota ``content_encoding`` položky XMP (prázdná znamená bez kódování).
    :param idat_boxes: Počet prázdných boxů ``idat`` přidaných do ``meta``.
    :return: Dvojice ``(bajty souboru, fiktivní obrazová data)``.
    """
    image = bytes(range(200))
    exif = struct.pack(">I", 0) + (exif if exif is not None else build_exif_block("<", with_gps))
    items = [(1, b"Exif", exif, b"")]
    if xmp is not None:
        ctype = b"application/rdf+xml\x00" + (xmp_encoding + b"\x00" if xmp_encoding else b"")
        items.append((2, b"mime", xmp, ctype))
    infes = b"".join(
        box(
            b"infe",
            struct.pack(">BBBBHH", 2, 0, 0, 0, item_id, 0) + item_type + b"x\x00" + ctype,
        )
        for item_id, item_type, ctype in [(i, t, c) for i, t, _d, c in items] + list(extra_infe or [])
    )
    declared = len(items) + len(extra_infe or [])
    iinf = box(b"iinf", struct.pack(">BBBBH", 0, 0, 0, 0, declared) + infes)
    ftyp = box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic")

    stored = list(items)
    if duplicate_exif is not None:
        stored.append((1, b"Exif", struct.pack(">I", 0) + duplicate_exif, b""))

    def iloc(base):
        body = struct.pack(">BBBBBBH", 1, 0, 0, 0, 0x44, 0x00, len(stored))
        position = base
        for item_id, _type, data, _ctype in stored:
            body += struct.pack(">HHHHII", item_id, 0, 0, 1, position, len(data))
            position += len(data)
        return box(b"iloc", body)

    copies = 2 if duplicate_iloc else 1
    idats = box(b"idat", b"") * idat_boxes
    meta_size = 8 + 4 + len(iinf) + copies * len(iloc(0)) + len(idats)
    data_start = len(ftyp) + meta_size + 8
    meta = box(b"meta", b"\x00\x00\x00\x00" + iinf + iloc(data_start) * copies + idats)
    payload = b"".join(data for _i, _t, data, _c in stored) + image
    return ftyp + meta + box(b"mdat", payload), image


class HeifGpsStripTests(SimpleTestCase):
    """Bezeztrátové odstranění GPS z HEIF."""

    def test_exif_item_gps_removed_length_and_image_unchanged(self):
        """GPS v položce Exif zmizí; délka i obraz zůstanou."""
        original, image = build_heif()
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertEqual(len(original), len(result))
        self.assertTrue(result.endswith(image))
        self.assertNotIn(struct.pack("<6I", 50, 1, 5, 1, 12, 1), result)
        self.assertIn(b"TestCam", result)

    def test_xmp_item_with_gps_neutralized(self):
        """Položka XMP s GPS se neutralizuje."""
        xmp = b"<x><exif:GPSLatitude>1</exif:GPSLatitude></x>"
        original, _ = build_heif(with_gps=False, xmp=xmp)
        result, changed = remove_gps_lossless(original)
        self.assertTrue(changed)
        self.assertNotIn(b"GPSLatitude", result)
        self.assertEqual(len(original), len(result))

    def test_heif_without_gps_unchanged(self):
        """HEIF bez GPS se nemění."""
        original, _ = build_heif(with_gps=False)
        self.assertEqual(remove_gps_lossless(original), (original, False))

    def test_exif_location_outside_file_fails_closed(self):
        """Umístění EXIF mimo soubor skončí chybou."""
        original, _ = build_heif()
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(original[:-300])

    def test_non_image_isobmff_is_unsupported(self):
        """Jiný soubor ISO BMFF než obrázek se nepřijme."""
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(box(b"ftyp", b"isom\x00\x00\x00\x00isomiso2") + b"\x00" * 16)


def gps_ifd_exif(endian="<", entries=()):
    """Složí TIFF blok EXIF, jehož GPS IFD nese zadané záznamy.

    :param endian: ``"<"`` nebo ``">"``.
    :param entries: Seznam ``(tag, typ pole, počet, bajty hodnoty)``; hodnoty delší než 4 bajty se uloží mimo záznam.
    :return: Bajty TIFF bloku.
    """
    e = endian
    header = (b"II*\x00" if e == "<" else b"MM\x00*") + struct.pack(e + "I", 8)
    ifd0_size = 2 + 12 + 4
    gps_off = 8 + ifd0_size
    gps_size = 2 + 12 * len(entries) + 4
    data_off = gps_off + gps_size
    ifd0 = struct.pack(e + "H", 1) + struct.pack(e + "HHII", 0x8825, 4, 1, gps_off) + struct.pack(e + "I", 0)
    gps = struct.pack(e + "H", len(entries))
    extra = b""
    for tag, type_id, count, raw in entries:
        if len(raw) <= 4:
            gps += struct.pack(e + "HHI", tag, type_id, count) + raw.ljust(4, b"\x00")
        else:
            gps += struct.pack(e + "HHII", tag, type_id, count, data_off + len(extra))
            extra += raw
    gps += struct.pack(e + "I", 0)
    return header + ifd0 + gps + extra


def gps_entries(
    e,
    lat=(50, 5, 12),
    lat_ref=b"N",
    lon=(14, 25, 30),
    lon_ref=b"E",
    alt=None,
    alt_ref=0,
    status=None,
    datum=None,
):
    """Připraví záznamy GPS IFD pro :func:`gps_ifd_exif`.

    :param e: Pořadí bajtů.
    :param lat: Stupně, minuty, vteřiny šířky.
    :param lat_ref: Světová strana šířky.
    :param lon: Stupně, minuty, vteřiny délky.
    :param lon_ref: Světová strana délky.
    :param alt: Dvojice ``(čitatel, jmenovatel)`` nadmořské výšky, nebo ``None``.
    :param alt_ref: ``0`` nad, ``1`` pod hladinou moře.
    :param status: Hodnota ``GPSStatus`` (``b"A"``/``b"V"``), nebo ``None``.
    :param datum: Hodnota ``GPSMapDatum``, nebo ``None``.
    :return: Seznam záznamů.
    """

    def dms(values):
        return b"".join(struct.pack(e + "II", int(v * 100), 100) for v in values)

    entries = [
        (1, 2, 2, lat_ref + b"\x00"),
        (2, 5, 3, dms(lat)),
        (3, 2, 2, lon_ref + b"\x00"),
        (4, 5, 3, dms(lon)),
    ]
    if alt is not None:
        entries += [(5, 1, 1, bytes([alt_ref])), (6, 5, 1, struct.pack(e + "II", *alt))]
    if status is not None:
        entries.append((9, 2, 2, status + b"\x00"))
    if datum is not None:
        entries.append((18, 2, len(datum) + 1, datum + b"\x00"))
    return sorted(entries)


class GpsPositionTests(SimpleTestCase):
    """Čtení polohy z GPS metadat."""

    def jpeg_with(self, exif_block):
        """Vloží blok EXIF do JPEG.

        :param exif_block: Bajty TIFF bloku EXIF.
        :return: Bajty JPEG.
        """
        return with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + exif_block))

    def test_position_read_from_both_endians(self):
        """Poloha ve stupních, minutách a vteřinách se převede na desetinné stupně."""
        for endian in ("<", ">"):
            with self.subTest(endian=endian):
                block = gps_ifd_exif(endian, gps_entries(endian, alt=(2305, 10), datum=b"WGS-84"))
                position = read_gps_position(self.jpeg_with(block))
                self.assertAlmostEqual(position.latitude, 50 + 5 / 60 + 12 / 3600)
                self.assertAlmostEqual(position.longitude, 14 + 25 / 60 + 30 / 3600)
                self.assertAlmostEqual(position.altitude, 230.5)
                self.assertEqual(position.datum, "WGS-84")

    def test_south_west_and_below_sea_level_are_negative(self):
        """Jižní šířka, západní délka a výška pod mořem mají záporné znaménko."""
        block = gps_ifd_exif("<", gps_entries("<", lat_ref=b"S", lon_ref=b"W", alt=(30, 1), alt_ref=1))
        position = read_gps_position(self.jpeg_with(block))
        self.assertLess(position.latitude, 0)
        self.assertLess(position.longitude, 0)
        self.assertEqual(position.altitude, -30)

    def test_unusable_positions_return_none(self):
        """Neplatné měření, poloha 0/0, mimo rozsah, bez světové strany i bez délky se nevrací."""
        cases = {
            "status V": gps_entries("<", status=b"V"),
            "null island": gps_entries("<", lat=(0, 0, 0), lon=(0, 0, 0)),
            "latitude out of range": gps_entries("<", lat=(91, 0, 0)),
            "bad reference": gps_entries("<", lat_ref=b"X"),
            "longitude missing": [entry for entry in gps_entries("<") if entry[0] not in (3, 4)],
        }
        for label, entries in cases.items():
            with self.subTest(label):
                self.assertIsNone(read_gps_position(self.jpeg_with(gps_ifd_exif("<", entries))))

    def test_zero_denominator_returns_none(self):
        """Nulový jmenovatel nevyrobí NaN, ale ``None``."""
        entries = gps_entries("<")
        entries[1] = (2, 5, 3, struct.pack("<6I", 50, 0, 5, 1, 12, 1))
        self.assertIsNone(read_gps_position(self.jpeg_with(gps_ifd_exif("<", entries))))

    def test_signed_rationals_from_nonstandard_cameras(self):
        """SRATIONAL (typ 10), jak ho zapisují některé telefony, se přečte stejně."""
        entries = [
            (1, 2, 2, b"N\x00"),
            (2, 10, 3, struct.pack("<6i", 60, 1, 8, 1, 4814, 100)),
            (3, 2, 2, b"E\x00"),
            (4, 10, 3, struct.pack("<6i", 24, 1, 54, 1, 2438, 100)),
        ]
        position = read_gps_position(self.jpeg_with(gps_ifd_exif("<", entries)))
        self.assertAlmostEqual(position.latitude, 60 + 8 / 60 + 48.14 / 3600)

    def test_reading_does_not_modify_data_and_strip_removes_position(self):
        """Čtení polohy nic nemění; po odstranění GPS už poloha v souboru není."""
        jpeg = self.jpeg_with(gps_ifd_exif("<", gps_entries("<")))
        snapshot = bytes(jpeg)
        self.assertIsNotNone(read_gps_position(jpeg))
        self.assertEqual(jpeg, snapshot)
        stripped, changed = remove_gps_lossless(jpeg)
        self.assertTrue(changed)
        self.assertIsNone(read_gps_position(stripped))

    def test_real_pillow_exif_in_jpeg_and_png(self):
        """Poloha zapsaná Pillow se přečte z JPEG i PNG."""
        exif = Image.Exif()
        exif[0x010F] = "PillowCam"  # PNG s prázdným IFD0 Pillow nezapíše
        exif.get_ifd(ExifTags.IFD.GPSInfo).update({1: "N", 2: (50.0, 5.0, 12.0), 3: "E", 4: (14.0, 25.0, 30.0)})
        image = Image.fromarray(np.zeros((8, 8, 3), "uint8"))
        for fmt in ("JPEG", "PNG"):
            with self.subTest(fmt=fmt):
                out = io.BytesIO()
                image.save(out, fmt, exif=exif)
                position = read_gps_position(out.getvalue())
                self.assertAlmostEqual(position.latitude, 50 + 5 / 60 + 12 / 3600)
                self.assertAlmostEqual(position.longitude, 14 + 25 / 60 + 30 / 3600)

    def test_heif_and_tiff_positions(self):
        """Poloha se čte i z položky Exif v HEIF a z TIFF."""
        block = gps_ifd_exif("<", gps_entries("<"))
        heif, _ = build_heif(exif=block)
        self.assertAlmostEqual(read_gps_position(heif).latitude, 50 + 5 / 60 + 12 / 3600)
        tiff = bytearray(gps_ifd_exif(">", gps_entries(">")))
        self.assertAlmostEqual(read_gps_position(bytes(tiff)).longitude, 14 + 25 / 60 + 30 / 3600)

    def test_unsupported_or_broken_data_returns_none_without_raising(self):
        """Čtení polohy je best-effort: nepodporovaný nebo poškozený soubor vrátí ``None``."""
        self.assertIsNone(read_gps_position(b"not an image"))
        self.assertIsNone(read_gps_position(b"II+\x00" + b"\x00" * 16))
        self.assertIsNone(read_gps_position(self.jpeg_with(gps_ifd_exif("<", gps_entries("<")))[:40]))
        self.assertIsNone(read_gps_position(plain_jpeg()))


def nested_gps_exif(endian="<", interop=False):
    """Složí TIFF blok EXIF, v němž je GPS IFD uložen uvnitř Exif IFD (IFD0 → Exif IFD → GPS IFD).

    :param endian: ``"<"`` nebo ``">"``.
    :param interop: Zda se GPS IFD ukryje ještě o úroveň hlouběji, do Interoperability IFD uvnitř Exif IFD.
    :return: Bajty TIFF bloku.
    """
    e = endian
    header = (b"II*\x00" if e == "<" else b"MM\x00*") + struct.pack(e + "I", 8)
    ifd0_off, exif_off = 8, 8 + 2 + 12 + 4
    exif_size = 2 + 12 + 4
    inner_off = exif_off + exif_size
    gps_off = inner_off + (2 + 12 + 4 if interop else 0)
    lat = struct.pack(e + "6I", 50, 1, 5, 1, 12, 1)
    lon = struct.pack(e + "6I", 14, 1, 25, 1, 30, 1)
    lat_off = gps_off + 2 + 12 * 4 + 4
    ifd0 = struct.pack(e + "H", 1) + struct.pack(e + "HHII", 0x8769, 4, 1, exif_off) + struct.pack(e + "I", 0)
    exif_tag = 0xA005 if interop else 0x8825
    exif_target = inner_off if interop else gps_off
    exif = struct.pack(e + "H", 1) + struct.pack(e + "HHII", exif_tag, 4, 1, exif_target) + struct.pack(e + "I", 0)
    inner = b""
    if interop:
        inner = struct.pack(e + "H", 1) + struct.pack(e + "HHII", 0x8825, 4, 1, gps_off) + struct.pack(e + "I", 0)
    gps = struct.pack(e + "H", 4)
    gps += struct.pack(e + "HHI", 1, 2, 2) + b"N\x00\x00\x00"
    gps += struct.pack(e + "HHII", 2, 5, 3, lat_off)
    gps += struct.pack(e + "HHI", 3, 2, 2) + b"E\x00\x00\x00"
    gps += struct.pack(e + "HHII", 4, 5, 3, lat_off + len(lat))
    gps += struct.pack(e + "I", 0)
    assert ifd0_off == 8
    return header + ifd0 + exif + inner + gps + lat + lon


class NestedGpsTests(SimpleTestCase):
    """GPS IFD uložený uvnitř Exif IFD nebo Interoperability IFD se odstraní i přečte."""

    def jpeg_with(self, exif_block):
        """Vloží blok EXIF do JPEG.

        :param exif_block: Bajty TIFF bloku EXIF.
        :return: Bajty JPEG.
        """
        return with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + exif_block))

    def test_nested_gps_is_removed_and_position_read_before(self):
        """GPS vnořený pod Exif IFD (i pod Interop IFD) zmizí a před tím jde přečíst."""
        for endian in ("<", ">"):
            for interop in (False, True):
                with self.subTest(endian=endian, interop=interop):
                    jpeg = self.jpeg_with(nested_gps_exif(endian, interop))
                    self.assertAlmostEqual(read_gps_position(jpeg).latitude, 50 + 5 / 60 + 12 / 3600)
                    result, changed = remove_gps_lossless(jpeg)
                    self.assertTrue(changed)
                    self.assertEqual(len(result), len(jpeg))
                    self.assertNotIn(struct.pack(endian + "6I", 50, 1, 5, 1, 12, 1), result)
                    self.assertIsNone(read_gps_position(result))

    def test_exif_ifd_link_outside_block_is_ignored(self):
        """Nesmyslný odkaz na Exif IFD se bere jako neexistující, soubor se nezamítne."""
        block = bytearray(build_exif_block("<", with_gps=False))
        patched = (
            bytes(block[:8]) + struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 99999) + struct.pack("<I", 0)
        )
        data = self.jpeg_with(patched)
        self.assertEqual(remove_gps_lossless(data), (data, False))


def png_chunk(chunk_type, data):
    """Složí chunk PNG se správným CRC.

    :param chunk_type: Čtyřznakový typ chunku.
    :param data: Data chunku.
    :return: Bajty chunku.
    """
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", zlib.crc32(chunk_type + data))


def plain_png():
    """Vytvoří malý PNG bez metadat.

    :return: Bajty PNG.
    """
    out = io.BytesIO()
    Image.fromarray(np.zeros((4, 4, 3), "uint8")).save(out, "PNG")
    return out.getvalue()


def build_heif_idat(extra=0, with_gps=True):
    """Složí HEIF, jehož položka Exif leží v boxu ``idat`` (construction_method 1).

    :param extra: Počet bajtů, o které extent přesahuje konec ``idat``.
    :param with_gps: Zda EXIF nese GPS.
    :return: Bajty souboru.
    """
    exif = struct.pack(">I", 0) + build_exif_block("<", with_gps)
    infe = box(b"infe", struct.pack(">BBBBHH", 2, 0, 0, 0, 1, 0) + b"Exif" + b"x\x00")
    iinf = box(b"iinf", struct.pack(">BBBBH", 0, 0, 0, 0, 1) + infe)
    iloc = box(
        b"iloc",
        struct.pack(">BBBBBBH", 1, 0, 0, 0, 0x44, 0x00, 1) + struct.pack(">HHHHII", 1, 1, 0, 1, 0, len(exif) + extra),
    )
    meta = box(b"meta", b"\x00\x00\x00\x00" + iinf + iloc + box(b"idat", exif))
    return box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic") + meta + box(b"mdat", b"\xaa" * 40)


class HardeningTests(SimpleTestCase):
    """Odolnost proti záměrně upraveným souborům (připomínky review PR #4603)."""

    def test_utf16_xmp_with_gps_is_neutralized_in_heif_and_jpeg(self):
        """XMP v UTF-16 nese GPS jako ``G\\0P\\0S\\0``; odstraní se stejně jako UTF-8."""
        xmp = "<x:xmpmeta><rdf:Description exif:GPSLatitude='50,5N' exif:GPSLongitude='14,25E'/></x:xmpmeta>"
        for encoding in ("utf-16", "utf-16-be", "utf-32"):
            with self.subTest(encoding=encoding):
                payload = xmp.encode(encoding)
                heif, _ = build_heif(with_gps=False, xmp=payload)
                result, changed = remove_gps_lossless(heif)
                self.assertTrue(changed)
                self.assertEqual(len(result), len(heif))
                self.assertNotIn(payload, result)
                jpeg = with_segments(plain_jpeg(), app1(b"http://ns.adobe.com/xap/1.0/\x00" + payload))
                result, changed = remove_gps_lossless(jpeg)
                self.assertTrue(changed)
                self.assertNotIn(payload, result)

    def test_utf16_xmp_without_gps_is_kept(self):
        """UTF-16 XMP bez GPS se nemění."""
        heif, _ = build_heif(with_gps=False, xmp="<x:xmpmeta>autor</x:xmpmeta>".encode("utf-16"))
        self.assertEqual(remove_gps_lossless(heif), (heif, False))

    def test_exif_chunk_after_png_iend_is_cleaned(self):
        """GPS v chunku ``eXIf`` za ``IEND`` se odstraní (za koncem PNG se pokračuje po chuncích)."""
        exif = build_exif_block("<")
        data = plain_png() + png_chunk(b"eXIf", exif)
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertEqual(len(result), len(data))
        self.assertNotIn(struct.pack("<6I", 50, 1, 5, 1, 12, 1), result)

    def test_unparsable_trailer_with_exif_after_iend_fails_closed(self):
        """Za ``IEND`` zbytek, který nejde rozebrat a nese EXIF, se odmítne; neutrální zbytek projde."""
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(plain_png() + b"\x00\x00\xff\xffExif\x00\x00" + b"x" * 40)
        harmless = plain_png() + b"trailing bytes"
        self.assertEqual(remove_gps_lossless(harmless), (harmless, False))

    def test_png_text_decompression_is_bounded(self):
        """Textový chunk, který se rozbalí nad rozpočet, skončí chybou; běžný text projde."""
        bomb = png_chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(b"\x00" * (17 * 1024 * 1024)))
        data = plain_png()
        iend = data.rindex(b"IEND") - 4
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data[:iend] + bomb + data[iend:])
        small = png_chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(b"hello"))
        ok = data[:iend] + small + data[iend:]
        self.assertEqual(remove_gps_lossless(ok), (ok, False))

    def test_total_ifd_entry_budget(self):
        """Souhrnný počet záznamů IFD je omezen; překročení se odmítne a neovlivní běžné soubory."""
        jpeg = with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + build_exif_block("<")))
        with mock.patch("core.gps_strip._MAX_TOTAL_ENTRIES", 1):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(jpeg)
        self.assertTrue(remove_gps_lossless(jpeg)[1])
        tiff, _ = build_tiff("<")
        self.assertIsNotNone(image_dimensions(tiff))
        with mock.patch("core.image_dimensions._MAX_TIFF_TOTAL_ENTRIES", 1):
            self.assertIsNone(image_dimensions(tiff))

    def test_heif_external_data_reference_fails_closed(self):
        """Položka, jejíž data leží v externím zdroji (nenulový ``data_reference_index``), se odmítne."""
        data, _ = build_heif()
        position = data.index(b"iloc") + 16
        self.assertEqual(data[position : position + 2], b"\x00\x00")
        patched = data[:position] + b"\x00\x01" + data[position + 2 :]
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(patched)

    def test_heif_idat_extent_must_stay_inside_idat(self):
        """Extent položky v ``idat`` nesmí přesáhnout box ``idat`` (jinak by se upravila cizí data)."""
        result, changed = remove_gps_lossless(build_heif_idat())
        self.assertTrue(changed)
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(build_heif_idat(extra=12))


def exif_with_exif_ifd_at_block_end(endian="<", with_link=True, truncated=False):
    """Složí TIFF blok EXIF, v němž je GPS IFD ukryt v Exif IFD, který končí přesně hranicí bloku.

    :param endian: ``"<"`` nebo ``">"``.
    :param with_link: Zda Exif IFD nese koncový odkaz na další IFD (4 bajty); bez něj IFD hranicí bloku končí.
    :param truncated: Zda Exif IFD slibuje víc záznamů, než se do bloku vejde.
    :return: Bajty TIFF bloku.
    """
    e = endian
    header = (b"II*\x00" if e == "<" else b"MM\x00*") + struct.pack(e + "I", 8)
    gps_off = 8 + 2 + 12 + 4
    lat_off = gps_off + 2 + 12 * 4 + 4
    exif_off = lat_off + 48
    ifd0 = struct.pack(e + "H", 1) + struct.pack(e + "HHII", 0x8769, 4, 1, exif_off) + struct.pack(e + "I", 0)
    gps = struct.pack(e + "H", 4)
    gps += struct.pack(e + "HHI", 1, 2, 2) + b"N\x00\x00\x00"
    gps += struct.pack(e + "HHII", 2, 5, 3, lat_off)
    gps += struct.pack(e + "HHI", 3, 2, 2) + b"E\x00\x00\x00"
    gps += struct.pack(e + "HHII", 4, 5, 3, lat_off + 24)
    gps += struct.pack(e + "I", 0)
    values = struct.pack(e + "6I", 50, 1, 5, 1, 12, 1) + struct.pack(e + "6I", 14, 1, 25, 1, 30, 1)
    if truncated:
        exif = struct.pack(e + "H", 100) + b"\x00" * 12
    else:
        exif = struct.pack(e + "H", 1) + struct.pack(e + "HHII", 0x8825, 4, 1, gps_off)
        exif += struct.pack(e + "I", 0) if with_link else b""
    return header + ifd0 + gps + values + exif


class IfdBoundaryAndTrailerTests(SimpleTestCase):
    """Chybějící odkaz na další IFD, zkrácený Exif IFD a neplatné obrazy za koncem JPEG (review PR #4603)."""

    def jpeg_with(self, exif_block):
        """Vloží blok EXIF do JPEG.

        :param exif_block: Bajty TIFF bloku EXIF.
        :return: Bajty JPEG.
        """
        return with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + exif_block))

    def test_exif_ifd_without_trailing_link_is_traversed(self):
        """Exif IFD bez koncového 4B odkazu (končí hranicí bloku) se projde a GPS v něm se odstraní."""
        for endian in ("<", ">"):
            for with_link in (True, False):
                with self.subTest(endian=endian, with_link=with_link):
                    jpeg = self.jpeg_with(exif_with_exif_ifd_at_block_end(endian, with_link))
                    self.assertIsNotNone(read_gps_position(jpeg))
                    result, changed = remove_gps_lossless(jpeg)
                    self.assertTrue(changed)
                    self.assertEqual(len(result), len(jpeg))
                    self.assertNotIn(struct.pack(endian + "6I", 50, 1, 5, 1, 12, 1), result)
                    self.assertIsNone(read_gps_position(result))

    def test_truncated_exif_ifd_fails_closed(self):
        """Exif IFD, který začíná v bloku, ale jeho záznamy z bloku vybíhají, se odmítne."""
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(self.jpeg_with(exif_with_exif_ifd_at_block_end("<", truncated=True)))

    def test_too_many_trailing_candidates_fail_closed(self):
        """Nepřiměřeně mnoho neplatných kandidátů na JPEG za koncem souboru se odmítne (brání kvadratickému průchodu)."""
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(plain_jpeg() + b"\xff\xd8\xff\xe1\x00\x01" * 200)

    def test_malformed_trailing_candidate_followed_by_exif_fails_closed(self):
        """Zlomený kandidát, za nímž leží EXIF, se neignoruje (GPS by mohlo zůstat v zahozeném zbytku)."""
        trailer = b"\xff\xd8\xff\xe1\x00\x01" + app1(b"Exif\x00\x00" + build_exif_block("<"))
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(plain_jpeg() + trailer)

    def test_malformed_trailing_candidate_without_metadata_is_ignored(self):
        """Neplatný kandidát bez EXIF a XMP (např. video) se přeskočí a soubor se nemění."""
        data = plain_jpeg() + b"\xff\xd8\xff\xe1\x00\x01" + b"video payload"
        self.assertEqual(remove_gps_lossless(data), (data, False))


def tiff_with_thumbnails(thumbnails, shared=False):
    """Složí TIFF s řetězem IFD, z nichž každý odkazuje na JPEG miniaturu (tagy 0x0201/0x0202).

    :param thumbnails: Seznam miniatur; i-tý IFD odkazuje na i-tou (nebo vždy na první, je-li ``shared``).
    :param shared: Zda všechny IFD sdílejí první miniaturu.
    :return: Bajty TIFF.
    """
    e = "<"
    ifd_size = 2 + 2 * 12 + 4
    count = len(thumbnails)
    data_start = 8 + count * ifd_size
    offsets, blob = [], b""
    for thumb in thumbnails:
        offsets.append(data_start + len(blob))
        blob += thumb
    body = b""
    for i in range(count):
        index = 0 if shared else i
        nxt = 8 + (i + 1) * ifd_size if i + 1 < count else 0
        body += struct.pack(e + "H", 2)
        body += struct.pack(e + "HHII", 0x0201, 4, 1, offsets[index])
        body += struct.pack(e + "HHII", 0x0202, 4, 1, len(thumbnails[index]))
        body += struct.pack(e + "I", nxt)
    return b"II*\x00" + struct.pack(e + "I", 8) + body + blob


class ThumbnailBudgetTests(SimpleTestCase):
    """Miniatury v EXIF se prohledávají jednou a mají souhrnný rozpočet (review PR #4603)."""

    def many_segments_jpeg(self, segments=2000):
        """Vytvoří JPEG z mnoha prázdných segmentů COM (jeho průchod je drahý).

        :param segments: Počet segmentů.
        :return: Bajty JPEG.
        """
        return b"\xff\xd8" + b"\xff\xfe\x00\x02" * segments + b"\xff\xd9"

    def test_shared_thumbnail_is_scanned_once(self):
        """Stovky IFD sdílejících jednu miniaturu ji prohledají jen jednou, ne pro každý IFD."""
        data = tiff_with_thumbnails([self.many_segments_jpeg()] * 300, shared=True)
        import core.gps_strip as module

        with mock.patch.object(module, "_scan_jpeg", wraps=module._scan_jpeg) as scan:
            self.assertEqual(remove_gps_lossless(data), (data, False))
        self.assertEqual(scan.call_count, 1)

    def test_total_thumbnail_bytes_are_budgeted(self):
        """Souhrn bajtů odlišných miniatur je omezen; překročení se odmítne."""
        thumbs = [self.many_segments_jpeg(500 + i) for i in range(5)]
        data = tiff_with_thumbnails(thumbs)
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_THUMB_SCAN_BYTES", 4000):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)


def tiff_blob(entries_by_ifd, extra=b"", endian="<"):
    """Složí TIFF ze seznamu IFD; hodnoty a odkazy si volající počítá sám (offsety od začátku souboru).

    :param entries_by_ifd: Seznam hotových bajtů IFD v pořadí, v jakém leží v souboru za hlavičkou.
    :param extra: Bajty umístěné za posledním IFD (hodnoty).
    :param endian: ``"<"`` nebo ``">"``.
    :return: Bajty TIFF.
    """
    header = (b"II*\x00" if endian == "<" else b"MM\x00*") + struct.pack(endian + "I", 8)
    return header + b"".join(entries_by_ifd) + extra


def ifd_bytes(entries, link=0, with_link=True, endian="<"):
    """Složí IFD ze záznamů ``(tag, typ, počet, hodnota)``.

    :param entries: Seznam záznamů (hodnota je celé číslo uložené do čtyřbajtového pole).
    :param link: Offset dalšího IFD.
    :param with_link: Zda se připojí koncový odkaz na další IFD.
    :param endian: ``"<"`` nebo ``">"``.
    :return: Bajty IFD.
    """
    out = struct.pack(endian + "H", len(entries))
    for tag, type_id, count, value in entries:
        out += struct.pack(endian + "HHII", tag, type_id, count, value)
    return out + (struct.pack(endian + "I", link) if with_link else b"")


class ParserBudgetTests(SimpleTestCase):
    """Rozpočty práce parseru: HEIF boxy a ``iloc``, SubIFD, odstraňování záznamů (review PR #4603, kolo 3)."""

    def test_huge_ftyp_is_not_scanned_for_brands(self):
        """Obří deklarovaná velikost ``ftyp`` se nečte (žádná množina brandů přes celý soubor)."""
        words = b"".join(struct.pack(">I", i) for i in range(500_000))
        data = struct.pack(">I", 16 + len(words)) + b"ftyp" + b"heic" + bytes(4) + words
        tracemalloc.start()
        try:
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1_000_000)

    def test_heif_boxes_are_iterated_lazily_and_budgeted(self):
        """``iter_boxes`` je generátor a počet boxů jednoho kontejneru je omezen."""
        self.assertTrue(inspect.isgeneratorfunction(iter_boxes))
        many = box(b"free", b"") * 200
        meta = box(b"meta", bytes(4) + many)
        data = box(b"ftyp", b"heic" + bytes(4) + b"mif1heic") + meta
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_BOXES", 50):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_iloc_with_zero_width_fields_is_rejected(self):
        """Pole ``iloc`` o nulové šířce (extent bez posunu) se odmítne."""
        data, _ = build_heif()
        position = data.index(b"iloc") + 8
        self.assertEqual(data[position : position + 2], b"\x44\x00")
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data[:position] + b"\x00\x00" + data[position + 2 :])

    def test_iloc_work_is_budgeted(self):
        """Počet položek a extentů ``iloc`` se započítává do rozpočtu práce."""
        data, _ = build_heif()
        with mock.patch("core.gps_strip._MAX_WORK", 3):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_subifd_offsets_are_charged_before_queueing(self):
        """Offsety SubIFD se započítají do rozpočtu záznamů dřív, než se zařadí do fronty."""
        value_offset = 8 + 2 + 12 + 4
        data = tiff_blob([ifd_bytes([(0x014A, 4, 200, value_offset)])], extra=bytes(4 * 200))
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_TOTAL_ENTRIES", 100):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_many_gps_entries_are_removed_in_one_compaction(self):
        """Tisíce GPS záznamů v jednom IFD se odstraní jednou přestavbou IFD, ne posunem zbytku po každém."""
        count = 3000
        gps_off = 8 + 2 + 12 * count + 4
        entries = [(0x8825, 4, 1, gps_off)] * (count - 1) + [(0x0112, 3, 1, 1)]
        gps_ifd = ifd_bytes([(1, 2, 2, 78)])
        data = tiff_blob([ifd_bytes(entries), gps_ifd])
        import core.gps_strip as module

        with mock.patch.object(module._Tiff, "_compact", autospec=True, side_effect=module._Tiff._compact) as compact:
            result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertEqual(compact.call_count, 1)
        self.assertEqual(struct.unpack("<H", result[8:10])[0], 1)  # zůstal jediný záznam (Orientation)
        self.assertEqual(struct.unpack("<HHII", result[10:22]), (0x0112, 3, 1, 1))
        self.assertEqual(len(result), len(data))


class LeakGapTests(SimpleTestCase):
    """Díry v pokrytí: zbytek za EOI, rozsah miniatury, zkrácený chain, cizí hodnoty GPS, SubIFD, GPS IFD u hranice."""

    def jpeg_with(self, exif_block):
        """Vloží blok EXIF do JPEG.

        :param exif_block: Bajty TIFF bloku EXIF.
        :return: Bajty JPEG.
        """
        return with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + exif_block))

    def test_raw_exif_after_eoi_without_soi_is_rejected(self):
        """Syrový APP1 s EXIF za koncem JPEG (bez SOI) se odmítne, protože jej nelze prohlédnout."""
        gps = gps_ifd_exif("<", gps_entries("<"))
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(plain_jpeg() + app1(b"Exif\x00\x00" + gps))

    def test_trailing_xmp_namespace_alone_is_harmless_but_with_gps_is_rejected(self):
        """Jmenný prostor XMP za EOI neškodí; spolu s textem GPS (i rozšířené XMP) se odmítne."""
        harmless = plain_jpeg() + b"<x:xmpmeta xmlns:xap='http://ns.adobe.com/xap/1.0/'>autor</x:xmpmeta>"
        self.assertEqual(remove_gps_lossless(harmless), (harmless, False))
        for prefix in (
            b"http://ns.adobe.com/xap/1.0/",
            b"http://ns.adobe.com/xmp/extension/",
        ):
            with self.subTest(prefix=prefix):
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(plain_jpeg() + prefix + b" exif:GPSLatitude='50,5N'")

    def test_second_jpeg_inside_thumbnail_extent_is_scanned(self):
        """Druhý JPEG s GPS v deklarovaném rozsahu miniatury se prohledá a očistí."""
        e = "<"
        gps = gps_ifd_exif(e, gps_entries(e))
        thumb = plain_jpeg() + with_segments(plain_jpeg(), app1(b"Exif\x00\x00" + gps))
        exif_off, ifd1_off = 8 + 18, 8 + 18 + 18
        thumb_off = ifd1_off + 2 + 24 + 4
        block = tiff_blob(
            [
                ifd_bytes([(0x8769, 4, 1, exif_off)], link=ifd1_off),
                ifd_bytes([(0xA005, 4, 1, 0)]),
                ifd_bytes([(0x0201, 4, 1, thumb_off), (0x0202, 4, 1, len(thumb))]),
            ],
            extra=thumb,
        )
        data = block if len(block) > 60000 else self.jpeg_with(block)
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertNotIn(struct.pack(e + "6I", 50, 1, 5, 1, 12, 1), result)

    def test_truncated_chain_link_with_gps_pointer_is_rejected(self):
        """Zkrácený IFD v řetězu, jehož úplný záznam je ukazatel na GPS, se odmítne; zkrácený bez záznamů projde."""
        first = ifd_bytes([(0x0112, 3, 1, 1)], link=8 + 2 + 12 + 4)
        truncated_gps = struct.pack("<H", 100) + struct.pack("<HHII", 0x8825, 4, 1, 0)  # 1 úplný záznam, slibuje 100
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(tiff_blob([first, truncated_gps]))
        garbage = struct.pack("<H", 65535)  # jen počet, žádný úplný záznam
        data = tiff_blob([first, garbage])
        self.assertEqual(remove_gps_lossless(data), (data, False))

    def test_gps_value_overlapping_foreign_metadata_is_rejected(self):
        """GPS záznam, jehož hodnota leží na cizích datech (Make v IFD0), se odmítne, místo aby je přepsal."""
        make = b"TestCam" + bytes(1)
        gps_off = 8 + 2 + 24 + 4
        make_off = gps_off + 2 + 12 + 4
        ifd0 = ifd_bytes([(0x010F, 2, len(make), make_off), (0x8825, 4, 1, gps_off)])
        gps = ifd_bytes([(2, 5, 3, make_off)])
        data = tiff_blob([ifd0, gps], extra=make + bytes(24))
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)

    def test_gps_pointer_to_regular_ifd_removes_pointer_but_keeps_ifd(self):
        """Ukazatel GPS na IFD, který už se prošel jako běžný, se odstraní; obsah toho IFD se nenuluje."""
        exif_off = 8 + 2 + 24 + 4
        ifd0 = ifd_bytes([(0x8769, 4, 1, exif_off), (0x8825, 4, 1, exif_off)])
        exif = ifd_bytes([(0x829A, 3, 1, 7), (0x9003, 3, 1, 9)])
        data = tiff_blob([ifd0, exif])
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertEqual(struct.unpack("<H", result[8:10])[0], 1)  # zůstal jen ukazatel na Exif IFD
        self.assertEqual(result[exif_off : exif_off + len(exif)], exif)

    def test_tiff_subifd_dimensions_count_for_pas_limit(self):
        """Rozměr podsnímku (SubIFD) se započítá do kontroly rozměru."""
        sub_off = 8 + 2 + 3 * 12 + 4
        ifd0 = ifd_bytes([(256, 4, 1, 100), (257, 4, 1, 100), (0x014A, 4, 1, sub_off)])
        sub = ifd_bytes([(256, 4, 1, 25000), (257, 4, 1, 25000)])
        data = tiff_blob([ifd0, sub])
        self.assertEqual(image_dimensions(data), (25000, 25000))
        self.assertTrue(exceeds_max_side(data))

    def test_position_read_from_gps_ifd_at_block_boundary(self):
        """GPS IFD bez koncového odkazu na hranici bloku se čte stejně jako se maže."""
        e = "<"
        values = struct.pack(e + "6I", 50, 1, 5, 1, 12, 1) + struct.pack(e + "6I", 14, 1, 25, 1, 30, 1)
        ifd0_size = 2 + 12 + 4
        values_off = 8 + ifd0_size
        gps_off = values_off + len(values)
        ifd0 = ifd_bytes([(0x8825, 4, 1, gps_off)])
        gps = ifd_bytes(
            [
                (1, 2, 2, struct.unpack(e + "I", b"N\x00\x00\x00")[0]),
                (2, 5, 3, values_off),
                (3, 2, 2, struct.unpack(e + "I", b"E\x00\x00\x00")[0]),
                (4, 5, 3, values_off + 24),
            ],
            with_link=False,
        )
        data = tiff_blob([ifd0], extra=values + gps)
        self.assertIsNotNone(read_gps_position(data))
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertIsNone(read_gps_position(result))


def build_heif_with_image_item(xmp, overlap):
    """Složí HEIF s položkou XMP a obrazovou položkou; XMP extent může zasahovat do obrazových dat.

    :param xmp: Obsah XMP.
    :param overlap: Zda se extent XMP posune do obrazových dat (neplatný soubor).
    :return: Bajty souboru.
    """
    image = bytes(range(200))
    infe_xmp = box(
        b"infe",
        struct.pack(">BBBBHH", 2, 0, 0, 0, 1, 0) + b"mime" + b"x\x00" + b"application/rdf+xml\x00",
    )
    infe_img = box(b"infe", struct.pack(">BBBBHH", 2, 0, 0, 0, 2, 0) + b"hvc1" + b"y\x00")
    iinf = box(b"iinf", struct.pack(">BBBBH", 0, 0, 0, 0, 2) + infe_xmp + infe_img)
    ftyp = box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic")

    def iloc(base):
        xmp_start = base + len(image) - 10 if overlap else base + len(image)
        body = struct.pack(">BBBBBBH", 1, 0, 0, 0, 0x44, 0x00, 2)
        body += struct.pack(">HHHHII", 1, 0, 0, 1, xmp_start, len(xmp))
        body += struct.pack(">HHHHII", 2, 0, 0, 1, base, len(image))
        return box(b"iloc", body)

    data_start = len(ftyp) + 8 + 4 + len(iinf) + len(iloc(0)) + 8
    meta = box(b"meta", b"\x00\x00\x00\x00" + iinf + iloc(data_start))
    return ftyp + meta + box(b"mdat", image + xmp)


class OwnershipAndBudgetTests(SimpleTestCase):
    """Vlastnictví dat, rozpočty a okrajové případy z posledního kola review PR #4603."""

    def test_truncated_chain_target_shared_by_many_roots_is_checked_once(self):
        """Zkrácený IFD, na který míří odkazy mnoha kořenů (SubIFD), se prověří jednou, ne pro každý kořen."""
        import core.gps_strip as module

        roots = 6
        ifd0_size = 2 + 12 + 4
        sub_array_off = 8 + ifd0_size
        roots_off = sub_array_off + 4 * roots
        empty_size = 2 + 4
        truncated_off = roots_off + roots * empty_size
        ifd0 = ifd_bytes([(0x014A, 4, roots, sub_array_off)])
        sub_array = b"".join(struct.pack("<I", roots_off + i * empty_size) for i in range(roots))
        empties = b"".join(struct.pack("<HI", 0, truncated_off) for _ in range(roots))
        truncated = struct.pack("<H", 65000) + struct.pack("<HHII", 0x0112, 3, 1, 1)
        data = tiff_blob([ifd0], extra=sub_array + empties + truncated)
        with mock.patch.object(
            module._Tiff,
            "_check_truncated_prefix",
            autospec=True,
            side_effect=module._Tiff._check_truncated_prefix,
        ) as check:
            self.assertEqual(remove_gps_lossless(data), (data, False))
        self.assertEqual(check.call_count, 1)

    def test_zero_gps_pointer_is_removed_without_error(self):
        """Nulový ukazatel GPS (žádný IFD) se odstraní a soubor se neodmítne."""
        data = tiff_blob([ifd_bytes([(0x0112, 3, 1, 1), (0x8825, 4, 1, 0)])])
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertEqual(struct.unpack("<H", result[8:10])[0], 1)

    def test_tiff_xmp_value_overlapping_image_strip_is_rejected(self):
        """XMP s GPS, jehož hodnota leží na obrazových datech (pruh), se odmítne, místo aby obraz poškodilo."""
        ifd_size = 2 + 3 * 12 + 4
        strip_off = 8 + ifd_size
        pixels = b"xxGPSxxx" + bytes(24)
        ifd0 = ifd_bytes(
            [
                (273, 4, 1, strip_off),
                (279, 4, 1, len(pixels)),
                (0x02BC, 1, 8, strip_off),
            ]
        )
        data = tiff_blob([ifd0], extra=pixels)
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)

    def test_tiff_xmp_with_gps_in_own_area_is_still_cleaned(self):
        """XMP s GPS na vlastním místě (mimo obrazová data) se odstraní jako dřív."""
        ifd_size = 2 + 3 * 12 + 4
        xmp_off = 8 + ifd_size
        xmp = b"<GPS12345>"
        strip_off = xmp_off + len(xmp)
        ifd0 = ifd_bytes([(273, 4, 1, strip_off), (279, 4, 1, 8), (0x02BC, 1, len(xmp), xmp_off)])
        data = tiff_blob([ifd0], extra=xmp + bytes(8))
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertNotIn(b"GPS", result)

    def test_heif_xmp_extent_overlapping_image_item_is_rejected(self):
        """Extent XMP, který zasahuje do obrazové položky HEIF, se odmítne; samostatný projde."""
        xmp = b"<x:xmpmeta exif:GPSLatitude='50,5N'/>"
        result, changed = remove_gps_lossless(build_heif_with_image_item(xmp, overlap=False))
        self.assertTrue(changed)
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(build_heif_with_image_item(xmp, overlap=True))

    def test_false_soi_before_trailing_exif_is_rejected(self):
        """Falešné SOI, které pohltí zbytek bez EOI, nesmí skrýt EXIF s GPS za sebou."""
        gps = gps_ifd_exif("<", gps_entries("<"))
        data = plain_jpeg() + bytes([0xFF, 0xD8, 0xFF, 0x00]) + b"Exif" + bytes(2) + gps
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)
        harmless = plain_jpeg() + bytes([0xFF, 0xD8, 0xFF, 0x00]) + b"junk without metadata"
        self.assertEqual(remove_gps_lossless(harmless), (harmless, False))

    def test_heif_size_reader_shares_one_work_budget(self):
        """Čtečka rozměru HEIF používá jeden rozpočet práce pro všechny úrovně vnoření."""
        data = heif_like_nested(boxes=60)
        self.assertIsNotNone(image_dimensions(data))
        with mock.patch("core.gps_strip._MAX_WORK", 2):
            with self.assertRaises(GpsStripBudgetError):
                image_dimensions(data)
            self.assertTrue(exceeds_max_side(data))  # nedočtená hlavička selže zavřeně

    def test_tiff_subifd_of_ifd_type_counts_for_dimensions(self):
        """SubIFD typu IFD (13) se při zjišťování rozměru prochází stejně jako typ LONG."""
        sub_off = 8 + 2 + 12 + 4
        ifd0 = ifd_bytes([(0x014A, 13, 1, sub_off)])
        sub = ifd_bytes([(256, 4, 1, 25000), (257, 4, 1, 25000)])
        data = tiff_blob([ifd0, sub])
        self.assertEqual(image_dimensions(data), (25000, 25000))
        self.assertTrue(exceeds_max_side(data))


def heif_like_nested(boxes):
    """Složí HEIF s mnoha vnořenými boxy ``ispe`` v ``ipco`` (čtečka rozměru je projde všechny).

    :param boxes: Počet boxů ``ispe`` v ``ipco``.
    :return: Bajty souboru.
    """
    ispe = box(b"ispe", struct.pack(">BBBBII", 0, 0, 0, 0, 320, 240))
    meta = box(b"meta", bytes(4) + box(b"iprp", box(b"ipco", ispe * boxes)))
    return box(b"ftyp", b"heic" + bytes(4) + b"mif1heic") + meta


def build_heif_exif_and_idat_image(overlap):
    """Složí HEIF s položkou Exif (metoda 0) a obrazovou položkou uloženou v ``idat`` (metoda 1).

    :param overlap: Zda extent Exif zasahuje do obrazových dat v ``idat`` (neplatný soubor).
    :return: Bajty souboru.
    """
    exif = struct.pack(">I", 0) + build_exif_block("<", False)
    image = bytes(range(200))
    infe_exif = box(b"infe", struct.pack(">BBBBHH", 2, 0, 0, 0, 1, 0) + b"Exif" + b"x\x00")
    infe_img = box(b"infe", struct.pack(">BBBBHH", 2, 0, 0, 0, 2, 0) + b"hvc1" + b"y\x00")
    iinf = box(b"iinf", struct.pack(">BBBBH", 0, 0, 0, 0, 2) + infe_exif + infe_img)
    ftyp = box(b"ftyp", b"heic" + bytes(4) + b"mif1heic")

    def iloc(exif_at):
        body = struct.pack(">BBBBBBH", 1, 0, 0, 0, 0x44, 0x00, 2)
        body += struct.pack(">HHHHII", 1, 0, 0, 1, exif_at, len(exif))
        body += struct.pack(">HHHHII", 2, 1, 0, 1, 0, len(image))  # metoda 1: offset 0 uvnitř idat
        return box(b"iloc", body)

    idat = box(b"idat", image)
    meta_size = 8 + 4 + len(iinf) + len(iloc(0)) + len(idat)
    idat_payload_at = len(ftyp) + 8 + 4 + len(iinf) + len(iloc(0)) + 8
    exif_at = idat_payload_at if overlap else len(ftyp) + meta_size + 8
    meta = box(b"meta", bytes(4) + iinf + iloc(exif_at) + idat)
    return ftyp + meta + box(b"mdat", exif)


class SharedRangeAndIntervalTests(SimpleTestCase):
    """Sdílený rozsah hodnot GPS se nuluje jednou; intervalové pomocné funkce a vlastnictví extentů v ``idat``."""

    def test_shared_gps_value_range_is_zeroed_once(self):
        """Tisíce GPS záznamů sdílejících jeden velký rozsah hodnot nezpůsobí opakované nulování."""
        count = 20000
        shared_size = 1_600_000
        ifd0_size = 2 + 12 + 4
        gps_off = 8 + ifd0_size
        gps_size = 2 + 12 * count + 4
        shared_off = gps_off + gps_size
        entries = [(0x1000 + (i % 1000), 1, shared_size, shared_off) for i in range(count)]
        data = tiff_blob(
            [ifd_bytes([(0x8825, 4, 1, gps_off)]), ifd_bytes(entries)],
            extra=b"G" * shared_size,
        )
        started = time.perf_counter()
        result, changed = remove_gps_lossless(data)
        elapsed = time.perf_counter() - started
        self.assertTrue(changed)
        self.assertEqual(result[shared_off : shared_off + shared_size], bytes(shared_size))
        self.assertLess(elapsed, 3.0)  # opakované nulování by znamenalo desítky GB

    def test_interval_helpers(self):
        """Sloučení a půlení intervalů dává stejný výsledek jako úplné porovnání."""
        starts, ends = _merge_intervals([(10, 20), (15, 30), (50, 60), (60, 70)])
        self.assertEqual((starts, ends), ([10, 50], [30, 70]))
        self.assertTrue(_intervals_overlap(starts, ends, 25, 40))
        self.assertTrue(_intervals_overlap(starts, ends, 5, 11))
        self.assertFalse(_intervals_overlap(starts, ends, 30, 50))
        self.assertFalse(_intervals_overlap(starts, ends, 70, 80))
        self.assertFalse(_intervals_overlap(starts, ends, 20, 20))

    def test_heif_exif_overlapping_image_item_in_idat_is_rejected(self):
        """Exif, jehož extent zasahuje do obrazové položky uložené v ``idat`` (metoda 1), se odmítne."""
        result, changed = remove_gps_lossless(build_heif_exif_and_idat_image(overlap=False))
        self.assertFalse(changed)
        with self.assertRaisesRegex(GpsStripError, "jiných položek"):
            remove_gps_lossless(build_heif_exif_and_idat_image(overlap=True))


class XmpBudgetAndDimensionCapTests(SimpleTestCase):
    """Sdílený rozsah XMP, rozpočet segmentů JPEG a shodný strop IFD čtečky rozměru a odstraňování GPS."""

    def test_shared_xmp_value_range_is_scanned_and_zeroed_once(self):
        """Tisíce záznamů XMP sdílejících jeden velký rozsah se prohledají na GPS a nulují jednou."""
        import core.gps_strip as module

        count = 20000
        shared_size = 1_600_000
        ifd0_size = 2 + 12 * count + 4
        shared_off = 8 + ifd0_size
        entries = [(0x02BC, 1, shared_size, shared_off)] * count
        data = tiff_blob([ifd_bytes(entries)], extra=b"<GPS>" + b"x" * (shared_size - 5))
        with mock.patch.object(module, "_xmp_has_gps", wraps=module._xmp_has_gps) as scan:
            started = time.perf_counter()
            result, changed = remove_gps_lossless(data)
            elapsed = time.perf_counter() - started
        self.assertTrue(changed)
        self.assertLessEqual(scan.call_count, 3)  # po jednom na průchod (prohledání, úprava, ověření)
        self.assertEqual(result[shared_off : shared_off + shared_size], bytes(shared_size))
        self.assertLess(elapsed, 3.0)

    def test_distinct_xmp_ranges_are_budgeted(self):
        """Souhrn bajtů odlišných rozsahů XMP je omezen."""
        xmp = b"<GPS>" + b"x" * 95
        data = tiff_blob(
            [
                ifd_bytes(
                    [
                        (0x02BC, 1, 100, 8 + 2 + 24 + 4),
                        (0x02BC, 1, 100, 8 + 2 + 24 + 4 + 100),
                    ]
                )
            ],
            extra=xmp * 2,
        )
        self.assertTrue(remove_gps_lossless(data)[1])
        with mock.patch("core.gps_strip._MAX_XMP_SCAN_BYTES", 150):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_tiff_dimension_reader_walks_as_many_ifds_as_the_stripper(self):
        """Čtečka rozměru projde stejný počet IFD jako odstranění GPS, takže velký snímek za 1000. IFD neunikne."""
        frames = 1100
        ifd_size = 2 + 2 * 12 + 4
        ifds = []
        for i in range(frames):
            width = 25000 if i == frames - 1 else 100
            link = 8 + (i + 1) * ifd_size if i + 1 < frames else 0
            ifds.append(ifd_bytes([(256, 4, 1, width), (257, 4, 1, width)], link=link))
        data = tiff_blob(ifds)
        self.assertEqual(image_dimensions(data), (25000, 25000))
        self.assertTrue(exceeds_max_side(data))

    def test_jpeg_segments_are_budgeted(self):
        """Počet segmentů JPEG se započítává do rozpočtu práce; čtečka rozměru má vlastní strop."""
        jpeg = plain_jpeg()
        many = jpeg[:2] + bytes([0xFF, 0xFE, 0x00, 0x02]) * 300 + jpeg[2:]
        self.assertEqual(remove_gps_lossless(many), (many, False))
        with mock.patch("core.gps_strip._MAX_WORK", 100):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(many)
        with mock.patch("core.image_dimensions._MAX_JPEG_SEGMENTS", 100):
            self.assertIsNone(image_dimensions(many))
        self.assertIsNotNone(image_dimensions(many))


class ExtendedXmpTests(SimpleTestCase):
    """Rozšířené XMP v JPEG se skládá podle GUID a offsetu; text GPS na hranici segmentů se najde."""

    GUID = b"0123456789ABCDEF0123456789ABCDEF"

    def extension_segment(self, data, offset, total, guid=None):
        """Složí segment APP1 rozšířeného XMP.

        :param data: Část dat rozšířeného XMP v segmentu.
        :param offset: Offset části v celém rozšířeném XMP.
        :param total: Celková délka rozšířeného XMP.
        :param guid: GUID (32 znaků); výchozí je ``GUID`` třídy.
        :return: Bajty segmentu APP1.
        """
        header = b"http://ns.adobe.com/xmp/extension/\x00" + (guid or self.GUID) + struct.pack(">II", total, offset)
        return app1(header + data)

    def split_jpeg(self, first, second):
        """Vytvoří JPEG s rozšířeným XMP rozděleným do dvou segmentů.

        :param first: Data prvního segmentu.
        :param second: Data druhého segmentu.
        :return: Bajty JPEG.
        """
        total = len(first) + len(second)
        return with_segments(
            plain_jpeg(),
            self.extension_segment(first, 0, total),
            self.extension_segment(second, len(first), total),
        )

    def test_gps_text_split_across_segments_is_found_and_neutralized(self):
        """Text GPS rozdělený na hranici dvou segmentů se najde a oba segmenty se neutralizují, délka souboru zůstane."""
        data = self.split_jpeg(b"<x exif:GP", b"SLatitude='50,5N'/>")
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertEqual(len(result), len(data))
        self.assertNotIn(b"SLatitude", result)
        self.assertNotIn(b"xmp/extension", result)
        self.assertEqual(remove_gps_lossless(result), (result, False))

    def test_extended_xmp_in_unscanned_tail_is_rejected(self):
        """Rozšířené XMP za koncem JPEG, které se nerozebralo (bez SOI nebo v odmítnutém kandidátovi), se odmítne.

        Text GPS rozdělený mezi segmenty tam nejde najít jako souvislý řetězec, takže signatura rozšířeného XMP stačí.
        """
        total = 24
        first = self.extension_segment(b"<x exif:GP", 0, total)
        second = self.extension_segment(b"SLatitude='50,5N'/>", 10, total)
        main = plain_jpeg()
        for name, tail in (
            ("bez SOI", first + second),
            ("kandidát s vadným segmentem", b"\xff\xd8" + first + second + b"\xff\xe0\x00\x01"),
        ):
            with self.subTest(tail=name):
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(main + tail)

    def test_extended_xmp_without_gps_is_kept(self):
        """Rozšířené XMP bez GPS (např. mapa hloubky) se nemění."""
        data = self.split_jpeg(b"<x><depth>AAAA", b"BBBB</depth></x>")
        self.assertEqual(remove_gps_lossless(data), (data, False))

    def test_other_guid_is_assembled_separately(self):
        """Segmenty s různým GUID se skládají zvlášť; GPS jen v jednom z nich neutralizuje druhé."""
        other = b"FEDCBA9876543210FEDCBA9876543210"
        data = with_segments(
            plain_jpeg(),
            self.extension_segment(b"<x>autor</x>", 0, 12, guid=other),
            self.extension_segment(b"<x exif:GPSLatitude='1'/>", 0, 25),
        )
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertIn(b"autor", result)
        self.assertNotIn(b"GPSLatitude", result)

    def test_incomplete_or_discontinuous_extended_xmp_is_rejected(self):
        """Mezera, překryv nebo jiná celková délka znamenají, že rozšířené XMP nelze prohlédnout: soubor se odmítne."""
        gap = with_segments(
            plain_jpeg(),
            self.extension_segment(b"<x>", 0, 20),
            self.extension_segment(b"</x>", 10, 20),
        )
        short = with_segments(plain_jpeg(), self.extension_segment(b"<x>", 0, 100))
        truncated_header = with_segments(plain_jpeg(), app1(b"http://ns.adobe.com/xmp/extension/\x00" + b"0" * 10))
        for label, data in (
            ("mezera", gap),
            ("kratsi", short),
            ("hlavicka", truncated_header),
        ):
            with self.subTest(label):
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(data)

    def test_standard_xmp_is_still_handled(self):
        """Běžné XMP (do 64 kB) se zpracovává jako dřív: bez GPS beze změny, s GPS se neutralizuje."""
        clean = with_segments(plain_jpeg(), app1(b"http://ns.adobe.com/xap/1.0/\x00<x>autor</x>"))
        self.assertEqual(remove_gps_lossless(clean), (clean, False))
        with_gps = with_segments(
            plain_jpeg(),
            app1(b"http://ns.adobe.com/xap/1.0/\x00<x exif:GPSLatitude='50'/>"),
        )
        result, changed = remove_gps_lossless(with_gps)
        self.assertTrue(changed)
        self.assertNotIn(b"GPSLatitude", result)


class Base64InXmpTests(SimpleTestCase):
    """Náhodné ``GPS`` v dlouhém úseku base64 (mapa hloubky, zvuk) není vlastnost XMP a data se nesmí smazat."""

    BLOB = b"A" * 60 + b"GPS" + b"Zm9v" * 40  # dlouhý úsek base64 s náhodným GPS uprostřed

    def test_gps_letters_inside_base64_blob_do_not_trigger_removal(self):
        """XMP s dlouhým úsekem base64 obsahujícím GPS se nemění (běžné XMP i rozšířené XMP)."""
        standard = with_segments(
            plain_jpeg(),
            app1(b"http://ns.adobe.com/xap/1.0/\x00<x><d>" + self.BLOB + b"</d></x>"),
        )
        self.assertEqual(remove_gps_lossless(standard), (standard, False))
        payload = self.BLOB
        header = b"http://ns.adobe.com/xmp/extension/\x00" + b"0" * 32 + struct.pack(">II", len(payload), 0)
        extended = with_segments(plain_jpeg(), app1(header + payload))
        self.assertEqual(remove_gps_lossless(extended), (extended, False))

    def test_real_gps_property_next_to_base64_blob_is_still_found(self):
        """Skutečná vlastnost ``exif:GPSLatitude`` vedle base64 se dál najde a odstraní."""
        data = with_segments(
            plain_jpeg(),
            app1(b"http://ns.adobe.com/xap/1.0/\x00<x exif:GPSLatitude='50'><d>" + self.BLOB + b"</d></x>"),
        )
        result, changed = remove_gps_lossless(data)
        self.assertTrue(changed)
        self.assertNotIn(b"GPSLatitude", result)


def png_with_chunks(*chunks):
    """Vloží chunky těsně před IEND malého PNG.

    :param chunks: Hotové chunky (bajty včetně délky a CRC).
    :return: Bajty PNG.
    """
    png = plain_png()
    return png[:-12] + b"".join(chunks) + png[-12:]


class ReviewRound7Tests(SimpleTestCase):
    """Regrese nálezů z posledního kola review: ukazatele IFD, obrazová data, miniatury, PNG a rozpočty."""

    def test_ifd_pointer_with_wrong_type_or_count_is_rejected(self):
        """Ukazatel na GPS IFD jiného typu než LONG/IFD nebo s počtem jiným než 1 se odmítne (fail-closed)."""
        gps_off = 8 + 2 + 12 + 4
        for type_id, count in ((3, 1), (4, 2), (4, 0)):
            with self.subTest(type_id=type_id, count=count):
                data = tiff_blob(
                    [
                        ifd_bytes([(0x8825, type_id, count, gps_off)]),
                        ifd_bytes([(1, 2, 2, 0x4E)]),
                    ]
                )
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(data)

    def test_unpaired_strip_arrays_are_rejected(self):
        """Pruhy obrazu, jejichž pole offsetů a velikostí mají různý počet, se odmítnou, místo aby zůstaly nechráněné."""
        extra = struct.pack("<II", 100, 200)
        ifd0 = ifd_bytes([(273, 4, 2, 8 + 2 + 24 + 4), (279, 4, 1, 10)])
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(tiff_blob([ifd0], extra=extra))

    def test_truncated_ifd_with_thumbnail_or_image_data_tags_is_rejected(self):
        """Zkrácený IFD v řetězu s ukazatelem na miniaturu nebo obrazová data se odmítne, protože zůstane neprohlédnutý."""
        first = ifd_bytes([(0x0112, 3, 1, 1)], link=8 + 2 + 12 + 4)
        for tag in (0x0201, 0x0202, 273, 279, 324, 325):
            with self.subTest(tag=tag):
                truncated = struct.pack("<H", 100) + struct.pack("<HHII", tag, 4, 1, 0)
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(tiff_blob([first, truncated]))

    def test_non_jpeg_thumbnail_is_protected_from_gps_wipe(self):
        """GPS hodnota ležící v miniatuře jiného formátu než JPEG se neprepíše, soubor se odmítne."""
        gps_off = 8 + 2 + 36 + 4
        thumb_off = gps_off + 2 + 12 + 4
        ifd0 = ifd_bytes([(0x8825, 4, 1, gps_off), (0x0201, 4, 1, thumb_off), (0x0202, 4, 1, 32)])
        gps = ifd_bytes([(2, 5, 3, thumb_off)])
        data = tiff_blob([ifd0, gps], extra=b"NOTJPEG!" + bytes(24))
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)

    def test_uncompressed_png_text_is_limited_before_decoding(self):
        """Nekomprimovaný text PNG, který se čte (XMP, raw profil), má limit; ostatní texty se neomezují."""
        big = b"x" * 200
        with mock.patch("core.gps_strip._MAX_PNG_TEXT_BYTES", 100):
            for key in (b"XML:com.adobe.xmp", b"Raw profile type exif"):
                with self.subTest(key=key):
                    data = png_with_chunks(png_chunk(b"tEXt", key + b"\x00" + big))
                    with self.assertRaises(GpsStripError):
                        remove_gps_lossless(data)
            harmless = png_with_chunks(png_chunk(b"tEXt", b"Comment\x00" + big))
            self.assertEqual(remove_gps_lossless(harmless), (harmless, False))

    def test_png_chunks_are_budgeted(self):
        """Počet chunků PNG se započítává do rozpočtu práce."""
        data = png_with_chunks(*[png_chunk(b"tEXt", b"Comment\x00x")] * 50)
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_WORK", 20):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_jpeg_size_treats_eoi_before_frame_like_pillow(self):
        """EOI je značka bez délky: nečte se jako segment a rámec za ním se najde stejně jako v Pillow.

        Bajty ``00 02`` za EOI by při čtení EOI jako segmentu s délkou posunuly čtení jinam; Pillow EOI před prvním
        rámcem přeskočí, a kdyby ho čtečka rozměru brala jako konec, obešel by takový soubor limit strany.
        """
        fake = b"\xff\xd8\xff\xd9\x00\x02\xff\xc0\x00\x0b\x08\x00\x10\x00\x10\x01\x01\x11\x00"
        self.assertEqual(image_dimensions(fake), Image.open(io.BytesIO(fake)).size)

    def test_jpeg_scan_count_is_budgeted(self):
        """Počítání skenů JPEG má strop kroků; při jeho překročení se bere konzervativně jako více skenů."""
        from core.image_dimensions import _jpeg_scan_count

        data = b"\xff\xd8" + b"\xff\xd8" * 50
        self.assertEqual(_jpeg_scan_count(data), 0)
        with mock.patch("core.image_dimensions._MAX_JPEG_SEGMENTS", 10):
            self.assertEqual(_jpeg_scan_count(data), 2)


class ReviewRound8Tests(SimpleTestCase):
    """Regrese nálezů z dalšího kola review: protějšky pruhů, konce JPEG, HEIF infe, PNG texty a rozpočty prohledávání."""

    def test_strip_or_tile_array_without_counterpart_is_rejected(self):
        """Pruhy nebo dlaždice bez tagu s velikostmi (a naopak) se odmítnou, aby jejich data nezůstala nechráněná."""
        for tag in (273, 279, 324, 325):
            with self.subTest(tag=tag):
                data = tiff_blob([ifd_bytes([(tag, 4, 1, 100)])], extra=bytes(200))
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(data)

    def test_jpeg_without_eoi_rejects_unparsed_tail_with_exif(self):
        """Za posledním segmentem bez dalšího markeru se nesmí skrýt Exif; bez signatury zůstane soubor beze změny."""
        head = b"\xff\xd8\xff\xfe\x00\x02"
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(head + b"Exif\x00\x00" + b"II*\x00\x08\x00\x00\x00")
        clean = head + b"no metadata here"
        self.assertEqual(remove_gps_lossless(clean), (clean, False))

    def test_heif_infe_version_below_two_is_rejected(self):
        """Položka ``infe`` ve verzi 0 nebo 1 se nedá spolehlivě rozebrat, a soubor se proto odmítne."""
        data, _image = build_heif(with_gps=False)
        for version in (0, 1):
            with self.subTest(version=version):
                patched = bytearray(data)
                patched[patched.index(b"infe") + 4] = version
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(bytes(patched))

    def test_scanning_rejected_trailing_candidates_is_charged_to_work_budget(self):
        """Prohledání zbytku za JPEG se započítává do rozpočtu práce podle délky, ne jen podle počtu kandidátů."""
        data = plain_jpeg() + b"\xff\xd8\xff\x00" + bytes(300)
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._SCAN_BYTES_PER_UNIT", 1), mock.patch("core.gps_strip._MAX_WORK", 100):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_standard_jpeg_xmp_is_charged_to_xmp_budget(self):
        """Standardní XMP v APP1 se prohledává přes společnou cache a rozpočet prohledaných bajtů."""
        xmp = b"http://ns.adobe.com/xap/1.0/\x00" + b"<x:xmpmeta>" + b" " * 300 + b"</x:xmpmeta>"
        data = with_segments(plain_jpeg(), app1(xmp))
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_XMP_SCAN_BYTES", 100):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_png_trailer_after_iend_is_charged_to_xmp_budget(self):
        """Zbytek za IEND se prohledává v rozpočtu prohledaných bajtů a nekopíruje se celý."""
        data = plain_png() + b"junk!"
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_XMP_SCAN_BYTES", 2):
            with self.assertRaises(GpsStripError):
                remove_gps_lossless(data)

    def test_truncated_text_chunk_with_xmp_key_after_iend_is_rejected(self):
        """Zkrácený chunk s klíčem XMP nebo raw profilu za IEND nese případné GPS jen v komprimované podobě."""
        for key in (b"XML:com.adobe.xmp", b"Raw profile type exif"):
            with self.subTest(key=key):
                payload = key + b"\x00\x00" + zlib.compress(b"<x>GPS</x>")
                chunk = struct.pack(">I", len(payload) + 50) + b"zTXt" + payload
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(plain_png() + chunk)
        harmless = plain_png() + struct.pack(">I", 99) + b"tEXt" + b"Comment\x00short"
        self.assertEqual(remove_gps_lossless(harmless), (harmless, False))

    def test_uninspected_png_text_is_not_copied(self):
        """Velký text s klíčem, který se nečte (například ``Comment``), se nekopíruje; čtený klíč se rozebere."""
        import core.gps_strip as module

        harmless = png_with_chunks(png_chunk(b"tEXt", b"Comment\x00" + b"x" * 200))
        with mock.patch.object(module, "_png_text", wraps=module._png_text) as parse:
            self.assertEqual(remove_gps_lossless(harmless), (harmless, False))
            parse.assert_not_called()
            inspected = png_with_chunks(png_chunk(b"tEXt", b"XML:com.adobe.xmp\x00<x/>"))
            remove_gps_lossless(inspected)
            parse.assert_called_once()

    def test_heif_size_survives_exhausted_box_budget(self):
        """Už přečtený ``ispe`` se po vyčerpání rozpočtu boxů neztratí, takže limit 20 000 px se vynutí i tak."""
        ispe = box(b"ispe", struct.pack(">BBBBII", 0, 0, 0, 0, 30000, 100))
        ipco = box(b"ipco", ispe + box(b"free", b"") * 10)
        heif = box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic") + box(b"meta", b"\x00\x00\x00\x00" + box(b"iprp", ipco))
        with mock.patch("core.gps_strip._MAX_BOXES", 4):
            self.assertEqual(image_dimensions(heif), (30000, 100))
            self.assertTrue(exceeds_max_side(heif))


def heif_with_ipco(*children):
    """Složí HEIF, jehož ``ipco`` nese dané boxy.

    :param children: Hotové boxy vložené do ``ipco``.
    :return: Bajty HEIF.
    """
    ipco = box(b"ipco", b"".join(children))
    return box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic") + box(b"meta", b"\x00\x00\x00\x00" + box(b"iprp", ipco))


def ispe_box(width, height):
    """Složí box ``ispe`` s rozměry obrazové položky.

    :param width: Šířka v pixelech.
    :param height: Výška v pixelech.
    :return: Bajty boxu.
    """
    return box(b"ispe", struct.pack(">BBBBII", 0, 0, 0, 0, width, height))


class ReviewRound9Tests(SimpleTestCase):
    """Regrese nálezů z dalšího kola review: duplicitní tagy pruhů, HEIF rozměry, kopie PNG a rozpočet rozsahů XMP."""

    def test_duplicate_strip_tag_is_rejected(self):
        """Druhý záznam tagu pruhů by přepsal první; GPS IFD uvnitř jeho dat by pak vynuloval obraz, proto se odmítne."""
        gps_ifd = ifd_bytes([(1, 2, 2, 0x4E)])
        entries = [(273, 4, 1, 100), (273, 4, 1, 200), (279, 4, 1, len(gps_ifd)), (0x8825, 4, 1, 100)]
        data = bytearray(tiff_blob([ifd_bytes(entries)], extra=bytes(300)))
        data[100 : 100 + len(gps_ifd)] = gps_ifd
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(bytes(data))

    def test_heif_structural_error_after_ispe_does_not_return_partial_size(self):
        """Vadný box za ``ispe`` není vyčerpaný rozpočet: rozměr se nevrací a hlavička se považuje za nečitelnou."""
        data = heif_with_ipco(ispe_box(300, 200), struct.pack(">I4s", 5000, b"free"))
        self.assertIsNone(image_dimensions(data))
        self.assertFalse(exceeds_max_side(data))

    def test_heif_budget_exhausted_without_oversized_ispe_is_rejected_as_too_large(self):
        """Bez prokázaného rozměru po vyčerpání rozpočtu boxů se hlavička HEIF nedá ověřit, a proto limit selže zavřeně."""
        for children in (
            [box(b"free", b"")] * 10 + [ispe_box(30000, 100)],
            [ispe_box(100, 100)] * 10 + [ispe_box(30000, 100)],
        ):
            with self.subTest(children=len(children)):
                data = heif_with_ipco(*children)
                with mock.patch("core.gps_strip._MAX_BOXES", 4):
                    self.assertTrue(exceeds_max_side(data))
        small = heif_with_ipco(ispe_box(100, 100))
        with mock.patch("core.gps_strip._MAX_BOXES", 4):
            self.assertFalse(exceeds_max_side(small))

    def test_oversized_png_text_chunk_is_rejected_before_copying(self):
        """Čtený textový chunk delší než limit se odmítne dřív, než se jeho data zkopírují."""
        payload = b"XML:com.adobe.xmp\x00" + bytes(300)
        data = png_with_chunks(png_chunk(b"tEXt", payload))
        self.assertEqual(remove_gps_lossless(data), (data, False))
        with mock.patch("core.gps_strip._MAX_PNG_TEXT_BYTES", 16):
            with mock.patch("core.gps_strip._png_text") as png_text:
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(data)
        png_text.assert_not_called()

    def test_xmp_search_in_long_range_uses_windows_and_finds_gps_on_window_edge(self):
        """Dlouhý rozsah XMP se prohledává po oknech s překrytím, takže se nekopíruje celý a GPS na hranici okna se najde."""
        needle = b"GPSLatitude"
        window = 256
        for offset in (0, window - 5, window - 1, window, 3 * window - 2):
            with self.subTest(offset=offset):
                buf = bytearray(b"-" * (4 * window))
                buf[offset : offset + len(needle)] = needle
                with mock.patch("core.gps_strip._XMP_SCAN_WINDOW", window):
                    self.assertTrue(_Context(edit=False).xmp_has_gps_at(bytes(buf), 0, len(buf)))
        with mock.patch("core.gps_strip._XMP_SCAN_WINDOW", window):
            self.assertFalse(_Context(edit=False).xmp_has_gps_at(b"-" * (4 * window), 0, 4 * window))
            self.assertFalse(_Context(edit=False).xmp_has_gps_at(b"", 0, 0))

    def test_png_trailer_scan_does_not_copy_the_whole_trailer(self):
        """Zbytek za IEND se kopíruje po oknech, takže špička paměti nenarůstá s délkou zbytku."""
        data = plain_png() + b"-" * (3 * 1024 * 1024)
        with mock.patch("core.gps_strip._XMP_SCAN_WINDOW", 256 * 1024):
            tracemalloc.start()
            try:
                self.assertEqual(remove_gps_lossless(data), (data, False))
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertLess(peak, 2 * 1024 * 1024)

    def test_each_distinct_xmp_range_costs_work_units(self):
        """Drobné odlišné rozsahy XMP se počítají do rozpočtu práce, takže jich nelze uložit neomezeně mnoho."""
        ctx = _Context(edit=False)
        buf = b"x" * 64
        with mock.patch("core.gps_strip._MAX_WORK", 8 * 3):
            for begin in range(3):
                ctx.xmp_has_gps_at(buf, begin, begin + 1)
            ctx.xmp_has_gps_at(buf, 0, 1)  # stejný rozsah se bere z cache a nic nestojí
            with self.assertRaises(GpsStripError):
                ctx.xmp_has_gps_at(buf, 10, 11)


def naive_metadata_signature(buf, start, end):
    """Referenční (pomalá) podoba kontroly signatur metadat: samostatné hledání v každém rozsahu.

    :param buf: Bajty souboru.
    :param start: Začátek rozsahu.
    :param end: Konec rozsahu.
    :return: Zda rozsah nese Exif, rozšířené XMP nebo základní XMP s textem GPS.
    """
    if start >= end:
        return False
    if any(buf.find(sig, start, end) != -1 for sig in (_JPEG_EXIF_PREFIX, _TRAILING_XMP_EXTENSION_SIGNATURE)):
        return True
    if buf.find(_TRAILING_XMP_SIGNATURE, start, end) == -1:
        return False
    return any(buf.find(n, start, end) != -1 for n in _GPS_NEEDLES)


class TrailingSignatureScanTests(SimpleTestCase):
    """Kontrola signatur metadat za JPEG: stejný výsledek jako samostatné hledání, ale s omezenou prací."""

    def test_signature_check_matches_naive_search_for_many_ranges(self):
        """Mezipaměť posledních výskytů dává pro každý začátek stejnou odpověď jako hledání v daném rozsahu."""
        exif, ext, xmp = b"Exif\x00\x00", b"http://ns.adobe.com/xmp/extension/", b"http://ns.adobe.com/xap/1.0/"
        gps16 = "GPS".encode("utf-16-le")
        layouts = (
            [(10, exif)],
            [(10, ext)],
            [(10, xmp)],
            [(10, xmp), (60, b"GPS")],
            [(60, b"GPS"), (90, xmp)],
            [(10, xmp), (70, gps16)],
            [(10, xmp), (70, "GPS".encode("utf-32-be"))],
            [(10, xmp), (30, b"GPS"), (200, exif)],
            [],
        )
        for layout in layouts:
            buf = bytearray(b"-" * 256)
            for offset, text in layout:
                buf[offset : offset + len(text)] = text
            buf = bytes(buf)
            for end in (len(buf), 120, 40):
                ctx = _Context(edit=False)
                # Začátky ve vzestupném i sestupném pořadí: při nižším začátku než dosud se průchod zopakuje.
                for start in list(range(0, end, 7)) + list(range(end, -1, -11)):
                    with self.subTest(layout=layout, end=end, start=start):
                        self.assertEqual(
                            _has_metadata_signature(buf, start, end, ctx), naive_metadata_signature(buf, start, end)
                        )

    def test_many_rejected_trailing_candidates_scan_the_tail_only_once(self):
        """Práce za konec JPEG nenaroste s počtem odmítnutých kandidátů, protože se zbytek prochází jen jednou."""
        # Kandidát se zkrácenou délkou segmentu selže hned, takže další kandidát začíná těsně za ním.
        candidate = b"\xff\xd8\xff\xe1\x00\x00" + bytes(1018)
        data = plain_jpeg() + candidate * 60 + b"http://ns.adobe.com/xap/1.0/"
        with mock.patch("core.gps_strip._SCAN_BYTES_PER_UNIT", 1024):
            with mock.patch("core.gps_strip._MAX_WORK", 1500):
                self.assertEqual(remove_gps_lossless(data), (data, False))
            with mock.patch("core.gps_strip._MAX_WORK", 100):
                with self.assertRaises(GpsStripBudgetError):
                    remove_gps_lossless(data)


class ReviewRound10Tests(SimpleTestCase):
    """Regrese nálezů F9, F10 a F13: duplicitní miniatury a položky iloc, XMP v profilu APP1 textu PNG."""

    def test_duplicate_thumbnail_tags_are_rejected(self):
        """Druhý pár tagů miniatury by přepsal první, a miniatura s GPS by se tak neprohledala; soubor se odmítne."""
        jpeg = plain_jpeg((16, 16))
        for name, entries in {
            "dva páry": [(0x0201, 4, 1, 100), (0x0202, 4, 1, 10), (0x0201, 4, 1, 120), (0x0202, 4, 1, 10)],
            "dvě délky": [(0x0201, 4, 1, 100), (0x0202, 4, 1, 10), (0x0202, 4, 1, 20)],
            "dva offsety": [(0x0201, 4, 1, 100), (0x0201, 4, 1, 120), (0x0202, 4, 1, 10)],
        }.items():
            with self.subTest(name=name):
                data = tiff_blob([ifd_bytes(entries)], extra=bytes(60) + jpeg + jpeg)
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(data)

    def test_duplicate_heif_exif_item_is_rejected_in_either_order(self):
        """Dva záznamy ``iloc`` pro jednu položku Exif se odmítnou, ať je GPS v prvním, nebo ve druhém."""
        gps, clean = build_exif_block("<", True), build_exif_block("<", False)
        for first, second in ((gps, clean), (clean, gps)):
            with self.subTest(gps_first=first is gps):
                data, _image = build_heif(exif=first, duplicate_exif=second)
                with self.assertRaises(GpsStripError):
                    remove_gps_lossless(data)
        data, _image = build_heif(with_gps=True)  # jediný záznam se čistí jako dřív
        self.assertTrue(remove_gps_lossless(data)[1])

    def test_png_raw_profile_app1_with_xmp_is_read_as_xmp(self):
        """Profil APP1 s paketem XMP se nečte jako TIFF: bez GPS projde beze změny, s GPS se vyčistí."""
        clean = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'><rdf:RDF/></x:xmpmeta>"
        with_gps = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'><rdf:Description exif:GPSLatitude='50'/></x:xmpmeta>"
        for prefix in (b"", b"http://ns.adobe.com/xap/1.0/\x00", b"<?xpacket begin='x'?>"):
            for payload, has_gps in ((clean, False), (with_gps, True)):
                with self.subTest(prefix=prefix, gps=has_gps):
                    blob = prefix + payload
                    profile = b"\nAPP1\n%8d\n" % len(blob) + blob.hex().encode()
                    data = png_with_chunks(png_chunk(b"tEXt", b"Raw profile type APP1\x00" + profile))
                    result, changed = remove_gps_lossless(data)
                    self.assertEqual(changed, has_gps)
                    if has_gps:
                        self.assertNotIn(b"GPSLatitude".hex().encode(), result)
                    else:
                        self.assertEqual(result, data)


class ReviewRound11Tests(SimpleTestCase):
    """Regrese nálezů F14 a F21 až F23: limit HEIF, mezipaměť signatur, duplicitní ``infe`` a ``iloc``."""

    def test_signature_cache_evicts_oldest_entry_at_cap(self):
        """Mezipaměť drží nejvýše strop záznamů; nový konec vyřadí nejstarší, rozsah libovolné délky se uloží."""
        buf = b"-" * 64
        ctx = _Context(edit=False)
        with mock.patch("core.gps_strip._SIGNATURE_CACHE_MAX_ENTRIES", 5):
            for end in range(10, 60):
                self.assertEqual(_has_metadata_signature(buf, 0, end, ctx), naive_metadata_signature(buf, 0, end))
        self.assertEqual(list(ctx.signature_cache), list(range(55, 60)))

    def test_duplicate_heif_infe_is_rejected(self):
        """Druhá deklarace téže položky (Exif, pak XMP) by GPS v EXIF schovala; soubor se odmítne."""
        data, _image = build_heif(with_gps=True, extra_infe=[(1, b"mime", b"application/rdf+xml\x00")])
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)

    def test_second_iloc_box_is_rejected(self):
        """Druhý box ``iloc`` v ``meta`` by přepsal první a jeho extenty by se neprohledaly; soubor se odmítne."""
        data, _image = build_heif(with_gps=True, duplicate_iloc=True)
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)
        single, _image = build_heif(with_gps=True)
        self.assertTrue(remove_gps_lossless(single)[1])

    def test_heif_budget_exhaustion_fails_closed_for_custom_limit(self):
        """Při vyčerpání rozpočtu se přečtený rozměr porovná s předaným limitem; jinak se soubor bere jako příliš velký."""
        data = heif_with_ipco(ispe_box(25000, 100), *[box(b"free", b"")] * 10)
        with mock.patch("core.gps_strip._MAX_BOXES", 4):
            for limit in (10000, 20000, 30000, 100000):
                with self.subTest(limit=limit):
                    self.assertTrue(exceeds_max_side(data, limit=limit))
        complete = heif_with_ipco(ispe_box(25000, 100))
        self.assertFalse(exceeds_max_side(complete, limit=30000))
        self.assertTrue(exceeds_max_side(complete, limit=20000))

    def test_second_idat_box_is_rejected(self):
        """Druhý box ``idat`` by přepsal první a EXIF uložený v prvním by se neprohledal; soubor se odmítne."""
        data, _image = build_heif(with_gps=True, idat_boxes=2)
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)
        single, _image = build_heif(with_gps=True, idat_boxes=1)
        self.assertTrue(remove_gps_lossless(single)[1])

    def test_heif_xmp_with_content_encoding_is_rejected(self):
        """XMP s kódováním obsahu (deflate) nelze prohledat na místě; bez kódování se zpracuje jako dřív."""
        xmp = b"<x:xmpmeta><rdf:Description exif:GPSLatitude='50'/></x:xmpmeta>"
        data, _image = build_heif(with_gps=False, xmp=zlib.compress(xmp), xmp_encoding=b"deflate")
        with self.assertRaises(GpsStripError):
            remove_gps_lossless(data)
        plain, _image = build_heif(with_gps=False, xmp=xmp)
        self.assertTrue(remove_gps_lossless(plain)[1])


def tiff_with_shared_subifd_array(ifds, offsets):
    """Složí TIFF s řetězem IFD, z nichž každý odkazuje na totéž pole SubIFD offsetů.

    :param ifds: Počet IFD v řetězu.
    :param offsets: Offsety uložené ve sdíleném poli (jejich počet je délka pole).
    :return: Bajty TIFF.
    """
    array = struct.pack("<%dI" % len(offsets), *offsets)
    first = 8 + len(array)
    body = b""
    for index in range(ifds):
        link = first + (index + 1) * 18 if index + 1 < ifds else 0
        body += ifd_bytes([(TAG_SUB_IFDS, 4, len(offsets), 8)], link=link)
    return b"II*\x00" + struct.pack("<I", first) + array + body


class ReviewRound12Tests(SimpleTestCase):
    """Regrese nálezů F28, F29, F31, F34 a F35: rozměr HEIF a JPEG, mezipaměť signatur, pole SubIFD."""

    def test_heif_structural_error_keeps_proven_oversize(self):
        """Vadný box za ``ispe``, který limit překračuje, nesmí překročení smazat; menší rozměr se dál nevrací."""
        data = heif_with_ipco(ispe_box(30000, 100), struct.pack(">I4s", 5000, b"free"))
        self.assertEqual(image_dimensions(data), (30000, 100))
        self.assertTrue(exceeds_max_side(data))
        small = heif_with_ipco(ispe_box(300, 200), struct.pack(">I4s", 5000, b"free"))
        self.assertIsNone(image_dimensions(small))

    def test_heif_zero_side_does_not_hide_oversized_side(self):
        """``ispe`` s jednou nulovou stranou se posuzuje podle druhé, i při vyčerpání rozpočtu boxů."""
        self.assertTrue(exceeds_max_side(heif_with_ipco(ispe_box(25000, 0))))
        self.assertFalse(exceeds_max_side(heif_with_ipco(ispe_box(300, 0))))
        exhausted = heif_with_ipco(ispe_box(25000, 0), *[box(b"free", b"")] * 10)
        with mock.patch("core.gps_strip._MAX_BOXES", 4):
            for limit in (10000, 20000, 30000):
                with self.subTest(limit=limit):
                    self.assertTrue(exceeds_max_side(exhausted, limit=limit))

    def test_jpeg_junk_byte_between_segments_does_not_hide_frame(self):
        """Bajt, který není markerem, mezi segmenty JPEG nesmí skrýt rámec a obejít limit strany."""
        data = bytearray(plain_jpeg((64, 64)))
        sof = data.index(b"\xff\xc0")
        data[sof + 5 : sof + 9] = struct.pack(">HH", 30000, 30000)
        app0_end = 4 + struct.unpack(">H", bytes(data[4:6]))[0]
        junky = bytes(data[:app0_end]) + b"X" + bytes(data[app0_end:])
        self.assertEqual(image_dimensions(junky), (30000, 30000))
        self.assertTrue(exceeds_max_side(junky))

    def test_signature_cache_works_just_under_former_threshold(self):
        """Rozsah kratší než 64 KiB se také prochází jen jednou: opakované dotazy stojí jednotku práce."""
        end = 65535
        buf = b"-" * (end - 40) + b"http://ns.adobe.com/xap/1.0/" + b"-" * 12
        ctx = _Context(edit=False)
        for start in range(0, 60000, 1000):
            self.assertEqual(_has_metadata_signature(buf, start, end, ctx), naive_metadata_signature(buf, start, end))
        self.assertIn(end, ctx.signature_cache)
        self.assertLess(ctx.work, 200)

    def test_shared_subifd_array_is_not_expanded_per_ifd(self):
        """Sdílené pole SubIFD se nerozbaluje pro každé IFD znovu, takže malý TIFF nenafoukne paměť."""
        data = tiff_with_shared_subifd_array(999, [0xFFFFFF00] * 1000)
        tracemalloc.start()
        try:
            self.assertIsNone(image_dimensions(data))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 2 * 1024 * 1024)

    def test_subifd_array_frames_are_still_measured(self):
        """Snímky z pole SubIFD (více offsetů) se do rozměru dál započítávají."""
        sub_a = 8 + 2 + 12 + 4 + 8
        sub_b = sub_a + 2 + 2 * 12 + 4
        array_at = 8 + 2 + 12 + 4
        ifd0 = ifd_bytes([(TAG_SUB_IFDS, 4, 2, array_at)])
        array = struct.pack("<II", sub_a, sub_b)
        frame_a = ifd_bytes([(256, 4, 1, 100), (257, 4, 1, 100)])
        frame_b = ifd_bytes([(256, 4, 1, 25000), (257, 4, 1, 100)])
        data = tiff_blob([ifd0], extra=array + frame_a + frame_b)
        self.assertEqual(image_dimensions(data), (25000, 100))
        self.assertTrue(exceeds_max_side(data))


def tiff_with_shifted_subifd_arrays(ifds, length):
    """Složí TIFF, jehož IFD odkazují na pole SubIFD posunutá vždy o 4 B (různá pole, překrývající se hodnoty).

    :param ifds: Počet IFD v řetězu.
    :param length: Počet offsetů v každém poli.
    :return: Bajty TIFF.
    """
    values = [0xFFFFFF00 - index for index in range(length + ifds)]
    region = struct.pack("<%dI" % len(values), *values)
    first = 8 + len(region)
    body = b""
    for index in range(ifds):
        link = first + (index + 1) * 18 if index + 1 < ifds else 0
        body += ifd_bytes([(TAG_SUB_IFDS, 4, length, 8 + 4 * index)], link=link)
    return b"II*\x00" + struct.pack("<I", first) + region + body


class ReviewRound13Tests(SimpleTestCase):
    """Regrese připomínek k F35 a F31: posunutá pole SubIFD a EOI před prvním rámcem JPEG."""

    def test_shifted_subifd_arrays_are_read_with_one_unpack_per_array(self):
        """Pole posunutá o 4 B obejdou deduplikaci polí; každá hodnota se přesto posoudí jen jednou.

        Rozbalení pole po jednom offsetu by stálo jedno ``struct.unpack`` na offset (téměř milion volání).
        """
        data = tiff_with_shifted_subifd_arrays(999, 1000)
        original = struct.unpack
        with mock.patch("core.image_dimensions.struct.unpack", side_effect=original) as unpack:
            self.assertIsNone(image_dimensions(data))
        self.assertLess(unpack.call_count, 20000)

    def test_eoi_before_first_frame_does_not_hide_jpeg_size(self):
        """EOI před prvním rámcem Pillow přeskočí a čte dál; čtečka rozměru proto také, jinak by obešla limit strany."""
        data = bytearray(plain_jpeg((64, 64)))
        sof = data.index(b"\xff\xc0")
        data[sof + 5 : sof + 9] = struct.pack(">HH", 8, 21000)
        leading_eoi = b"\xff\xd8\xff\xd9" + bytes(data)
        self.assertEqual(image_dimensions(leading_eoi), (21000, 8))
        self.assertTrue(exceeds_max_side(leading_eoi))
        self.assertEqual(Image.open(io.BytesIO(leading_eoi)).size, (21000, 8))

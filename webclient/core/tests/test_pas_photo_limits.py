"""
Testy limitu rozměru fotografií PAS, přeskočení náhledu velkých obrázků a bezeztrátové úpravy GPS (issue #4229, #4300).
"""

import io
import struct
import zlib
from unittest import mock

from core.exceptions import GpsDataRemovalError, PasImageRejectedError, PasImageTooLargeError
from core.image_dimensions import (
    MAX_THUMBNAIL_PIXELS,
    PAS_MAX_IMAGE_SIDE_PX,
    exceeds_max_pixels,
    exceeds_max_side,
    image_dimensions,
)
from core.models import Soubor
from core.repository_connector import FedoraRepositoryConnector
from core.tests.test_gps_strip import app1, box, build_exif_block, build_tiff, with_segments
from django.test import SimpleTestCase
from PIL import Image


def encoded(size, fmt, **kwargs):
    """Vytvoří malý soubor s požadovaným rozměrem (obraz o jednom řádku/sloupci má jen pár stovek bajtů).

    :param size: Rozměr ``(šířka, výška)``.
    :param fmt: Formát Pillow.
    :param kwargs: Další parametry uložení Pillow.
    :return: Bajty souboru.
    """
    out = io.BytesIO()
    Image.new("L", size).save(out, fmt, **kwargs)
    return out.getvalue()


def png_header_only(width, height):
    """Složí PNG, z něhož jde přečíst jen rozměr (bez obrazových dat), aby šel vyrobit i obrovský obrázek.

    :param width: Šířka v pixelech.
    :param height: Výška v pixelech.
    :return: Bajty souboru; dekódovat se nedá, hlavička je ale platná.
    """
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return b"\x89PNG\r\n\x1a\n" + chunk


def heif_with_ispe(*sizes):
    """Složí HEIF skeleton s boxy ``ispe`` (jen metadata, bez obrazových dat).

    :param sizes: Rozměry ``(šířka, výška)`` jednotlivých obrazových položek.
    :return: Bajty souboru.
    """
    ispes = b"".join(box(b"ispe", struct.pack(">BBBBII", 0, 0, 0, 0, w, h)) for w, h in sizes)
    meta = box(b"meta", b"\x00\x00\x00\x00" + box(b"iprp", box(b"ipco", ispes)))
    return box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic") + meta


class ImageDimensionsTests(SimpleTestCase):
    """Rozměr obrázku se čte z hlavičky bez dekódování."""

    def test_jpeg_png_tiff_sizes_without_decoding(self):
        """Rozměr JPEG, PNG a TIFF se přečte i u obrázku přesahujícího limit."""
        for fmt, data in (
            ("JPEG", encoded((13000, 3), "JPEG")),
            ("PNG", encoded((13000, 3), "PNG")),
            ("TIFF", encoded((13000, 3), "TIFF")),
        ):
            with self.subTest(fmt=fmt):
                self.assertEqual(image_dimensions(data), (13000, 3))

    def test_heif_uses_largest_ispe(self):
        """U HEIF se použije největší rozměr z boxů ``ispe``."""
        self.assertEqual(image_dimensions(heif_with_ispe((320, 240), (4000, 3000), (160, 120))), (4000, 3000))

    def test_unknown_or_broken_data_returns_none(self):
        """Nerozpoznaná nebo useknutá data vrátí ``None``."""
        self.assertIsNone(image_dimensions(b"not an image"))
        self.assertIsNone(image_dimensions(encoded((10, 10), "PNG")[:20]))
        self.assertIsNone(image_dimensions(encoded((10, 10), "JPEG")[:12]))

    def test_limit_applies_to_each_side(self):
        """Limit platí pro každou stranu zvlášť; čtverec přesně na limitu projde."""
        self.assertFalse(exceeds_max_side(png_header_only(PAS_MAX_IMAGE_SIDE_PX, PAS_MAX_IMAGE_SIDE_PX)))
        self.assertTrue(exceeds_max_side(encoded((PAS_MAX_IMAGE_SIDE_PX + 1, 1), "PNG")))
        self.assertTrue(exceeds_max_side(encoded((1, PAS_MAX_IMAGE_SIDE_PX + 1), "JPEG")))
        self.assertTrue(exceeds_max_side(heif_with_ispe((PAS_MAX_IMAGE_SIDE_PX + 1, 10))))


class PillowLimitTests(SimpleTestCase):
    """Limit dekompresní bomby Pillow je sjednocený s prahem pro náhledy."""

    def test_max_image_pixels_matches_thumbnail_threshold(self):
        """Po startu aplikace je ``Image.MAX_IMAGE_PIXELS`` rovno ``MAX_THUMBNAIL_PIXELS``."""
        self.assertEqual(Image.MAX_IMAGE_PIXELS, MAX_THUMBNAIL_PIXELS)


class PixelLimitTests(SimpleTestCase):
    """Práh počtu pixelů pro generování náhledu."""

    def test_pixel_threshold(self):
        """Přesně na prahu se náhled generuje, o pixel výš ne."""
        at_limit = png_header_only(20000, MAX_THUMBNAIL_PIXELS // 20000)
        self.assertFalse(exceeds_max_pixels(at_limit))
        self.assertTrue(exceeds_max_pixels(png_header_only(20000, MAX_THUMBNAIL_PIXELS // 20000 + 1)))
        self.assertFalse(exceeds_max_pixels(b"neznamy soubor"))


class ProcessPasPhotoTests(SimpleTestCase):
    """Kontrola a úprava fotografie PAS před archivací."""

    def test_too_large_image_rejected_before_gps_processing(self):
        """Příliš velký obrázek se odmítne dřív, než se zpracuje GPS."""
        data = encoded((PAS_MAX_IMAGE_SIDE_PX + 1, 1), "PNG")
        with mock.patch.object(Soubor, "remove_gps_data") as remove:
            with self.assertRaises(PasImageTooLargeError) as raised:
                Soubor.process_pas_photo(io.BytesIO(data))
        remove.assert_not_called()
        self.assertEqual(raised.exception.http_status, 422)
        self.assertIsInstance(raised.exception, PasImageRejectedError)

    def test_gps_removed_losslessly_from_allowed_image(self):
        """GPS se odstraní beze změny délky souboru."""
        jpeg = with_segments(encoded((16, 16), "JPEG"), app1(b"Exif\x00\x00" + build_exif_block()))
        result = Soubor.process_pas_photo(io.BytesIO(jpeg))
        self.assertEqual(len(result.getvalue()), len(jpeg))
        self.assertNotIn(struct.pack("<6I", 50, 1, 5, 1, 12, 1), result.getvalue())

    def test_image_without_gps_returns_same_object(self):
        """Soubor bez GPS se vrací jako tentýž objekt."""
        source = io.BytesIO(encoded((16, 16), "PNG"))
        self.assertIs(Soubor.process_pas_photo(source), source)

    def test_unparsable_photo_is_rejected_not_passed_through(self):
        """Nerozebratelný soubor se odmítne, nevrací se původní."""
        original, _pixels = build_tiff("<")
        broken = b"II+\x00" + original[4:]  # BigTIFF hlavička, kterou modul bezpečně odmítne
        with self.assertRaises(GpsDataRemovalError) as raised:
            Soubor.process_pas_photo(io.BytesIO(broken))
        self.assertEqual(raised.exception.http_status, 500)

    def test_remove_gps_data_is_fail_closed(self):
        """``remove_gps_data`` při chybě vyvolá výjimku místo vrácení originálu."""
        with self.assertRaises(GpsDataRemovalError):
            Soubor.remove_gps_data(io.BytesIO(b"II+\x00" + b"\x00" * 16))


class ThumbnailSkipTests(SimpleTestCase):
    """Přeskočení generování náhledu u příliš velkých obrázků."""

    generate = staticmethod(FedoraRepositoryConnector._FedoraRepositoryConnector__generate_thumb)

    def test_large_image_gets_icon_without_decoding_it(self):
        """Velký obrázek dostane ikonu a sám se nedekóduje."""
        big = io.BytesIO(png_header_only(15000, 15000))  # 225 Mpx
        icon = io.BytesIO(encoded((64, 64), "PNG"))
        opened = []
        real_open = Image.open

        def tracking_open(fp, *args, **kwargs):
            opened.append(fp)
            return real_open(fp, *args, **kwargs)

        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(icon, "image/png")), mock.patch(
            "core.repository_connector.Image.open", side_effect=tracking_open
        ):
            result = self.generate("velka.png", big, False)
        self.assertIsNotNone(result)
        self.assertEqual(Image.open(result).size, (64, 64))
        self.assertNotIn(big, opened)

    def test_large_image_without_icon_gives_no_thumbnail(self):
        """Bez ikony se náhled velkého obrázku nevytvoří."""
        big = io.BytesIO(png_header_only(15000, 15000))  # 225 Mpx
        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/png")):
            self.assertIsNone(self.generate("velka.png", big, True))

    def test_image_above_pas_side_limit_but_below_pixel_limit_still_gets_thumbnail(self):
        """Obrázek s dlouhou stranou, ale malým počtem pixelů se dekóduje jako dříve."""
        wide = io.BytesIO(encoded((PAS_MAX_IMAGE_SIDE_PX + 1, 2), "PNG"))
        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/png")):
            result = self.generate("siroka.png", wide, False)
        self.assertEqual(Image.open(result).size, (100, 0 + 1))

    def test_normal_image_is_still_decoded(self):
        """Obrázek v limitu se zmenšuje jako dříve."""
        small = io.BytesIO(encoded((200, 100), "PNG"))
        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/png")):
            result = self.generate("mala.png", small, False)
        self.assertEqual(Image.open(result).size, (100, 50))

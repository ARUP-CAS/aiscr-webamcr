"""
Testy limitu rozměru fotografií PAS, přeskočení náhledu velkých obrázků a bezeztrátové úpravy GPS (issue #4229, #4300).
"""

import io
import struct
import tracemalloc
import warnings
import zlib
from unittest import mock

from core.exceptions import GpsDataRemovalError, PasImageRejectedError, PasImageTooLargeError
from core.image_dimensions import (
    MAX_THUMBNAIL_PIXELS,
    PAS_MAX_IMAGE_SIDE_PX,
    draft_for_thumbnail,
    exceeds_max_side,
    image_dimensions,
    open_for_thumbnail,
)
from core.models import Soubor
from core.repository_connector import (
    FedoraRepositoryConnector,
    FedoraTransactionStatus,
    rollback_fedora_transaction_safely,
)
from core.tests.test_gps_strip import app1, box, build_exif_block, build_tiff, plain_jpeg, with_segments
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


class ProcessPasPhotoTests(SimpleTestCase):
    """Kontrola a úprava fotografie PAS před archivací."""

    def test_too_large_image_rejected_before_gps_processing(self):
        """Příliš velký obrázek se odmítne dřív, než se zpracuje GPS."""
        data = encoded((PAS_MAX_IMAGE_SIDE_PX + 1, 1), "PNG")
        with mock.patch.object(Soubor, "remove_gps_data") as remove:
            with self.assertRaises(PasImageTooLargeError) as raised:
                Soubor.process_pas_photo(io.BytesIO(data))
        remove.assert_not_called()
        self.assertEqual(raised.exception.http_status, 413)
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
        self.assertEqual(raised.exception.http_status, 422)

    def test_remove_gps_data_is_fail_closed(self):
        """``remove_gps_data`` při chybě vyvolá výjimku místo vrácení originálu."""
        with self.assertRaises(GpsDataRemovalError):
            Soubor.remove_gps_data(io.BytesIO(b"II+\x00" + b"\x00" * 16))


def jpeg_with_declared_size(width, height):
    """Vyrobí malý platný JPEG, v jehož hlavičce (``SOF0``) je jiný rozměr, aby šel simulovat obrovský obrázek.

    :param width: Rozměr zapsaný do hlavičky.
    :param height: Rozměr zapsaný do hlavičky.
    :return: Bajty JPEG; dekódovat se nedá, otevřít a zmenšit přes ``draft`` ano.
    """
    out = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 80, 40)).save(out, "JPEG")
    data = bytearray(out.getvalue())
    sof = data.index(b"\xff\xc0")
    data[sof + 5 : sof + 9] = struct.pack(">HH", height, width)
    return bytes(data)


def bmp_header_only(width, height):
    """Složí BMP jen s hlavičkou (54 bajtů) a deklarovaným rozměrem; Pillow z ní přečte velikost bez dekódování.

    :param width: Šířka v pixelech.
    :param height: Výška v pixelech.
    :return: Bajty souboru.
    """
    file_header = b"BM" + struct.pack("<IHHI", 54, 0, 0, 54)
    dib = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, 0, 2835, 2835, 0, 0)
    return file_header + dib


class OpenForThumbnailTests(SimpleTestCase):
    """Otevření obrázku pro náhled: JPEG i nad limitem Pillow přes ``draft``, ostatní formáty s prahem pixelů."""

    def test_jpeg_below_pillow_limit_opens_normally(self):
        """Běžný JPEG se otevře a jde zmenšit přes ``draft``."""
        data = jpeg_with_declared_size(7000, 7000)
        opened = open_for_thumbnail(io.BytesIO(data))
        opened.draft("RGB", (100, 100))
        self.assertEqual(opened.size, (875, 875))

    def test_jpeg_above_twice_pillow_limit_opens_directly_and_draft_works(self):
        """JPEG nad 2× ``MAX_IMAGE_PIXELS`` (kde ``Image.open`` selže) se otevře přímo a ``draft`` funguje."""
        data = jpeg_with_declared_size(21000, 21000)  # 441 Mpx
        with self.assertRaises(Image.DecompressionBombError):
            Image.open(io.BytesIO(data))
        opened = open_for_thumbnail(io.BytesIO(data))
        self.assertEqual(opened.size, (21000, 21000))
        opened.draft("RGB", (100, 100))
        self.assertEqual(opened.size, (2625, 2625))

    def test_jpeg_above_thumbnail_ceiling_is_rejected(self):
        """JPEG nad ``THUMB_JPEG_MAX_PIXELS`` se odmítne (náhled bude ikona)."""
        data = jpeg_with_declared_size(40000, 30000)  # 1,2 Gpx
        with self.assertRaises(Image.DecompressionBombError):
            open_for_thumbnail(io.BytesIO(data))

    def test_non_jpeg_above_threshold_is_rejected_even_when_pillow_allows_it(self):
        """BMP s 210 Mpx Pillow otevře (jen varování); práh ``MAX_THUMBNAIL_PIXELS`` ho před dekódováním odmítne."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with self.assertRaises(Image.DecompressionBombError):
                open_for_thumbnail(io.BytesIO(bmp_header_only(15000, 14000)))

    def test_non_jpeg_above_twice_pillow_limit_is_rejected_by_pillow(self):
        """BMP nad 2× limitu odmítne už Pillow a chyba se předá dál (jiný formát než JPEG)."""
        with self.assertRaises(Image.DecompressionBombError):
            open_for_thumbnail(io.BytesIO(bmp_header_only(20000, 21000)))

    def test_non_jpeg_below_threshold_opens(self):
        """Obrázek pod prahem se otevře."""
        opened = open_for_thumbnail(io.BytesIO(encoded((200, 100), "PNG")))
        self.assertEqual(opened.size, (200, 100))


class ThumbnailGenerationTests(SimpleTestCase):
    """Generování náhledu: velké obrázky dostanou náhled (JPEG) nebo ikonu (ostatní formáty nad prahem)."""

    generate = staticmethod(FedoraRepositoryConnector._FedoraRepositoryConnector__generate_thumb)

    def test_wide_jpeg_gets_real_thumbnail_via_draft(self):
        """Široký JPEG (40 Mpx) dostane skutečný náhled, ne ikonu."""
        big = io.BytesIO(encoded((20000, 2000), "JPEG"))
        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/jpeg")):
            result = self.generate("siroka.jpg", big, False)
        self.assertEqual(Image.open(result).size, (100, 10))

    def test_exif_orientation_applied_after_thumbnail(self):
        """Otočení podle EXIF se uplatní i po přesunu ``exif_transpose`` za ``thumbnail``."""
        exif = Image.Exif()
        exif[0x0112] = 6  # otočit o 90° ve směru hodinových ručiček
        out = io.BytesIO()
        Image.new("RGB", (200, 100)).save(out, "JPEG", exif=exif)
        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/jpeg")):
            result = self.generate("otocena.jpg", io.BytesIO(out.getvalue()), False)
        self.assertEqual(Image.open(result).size, (50, 100))

    def test_non_jpeg_above_threshold_gets_icon_without_decoding(self):
        """Obrázek jiného formátu nad prahem pixelů dostane ikonu a nedekóduje se."""
        icon = io.BytesIO(encoded((64, 64), "PNG"))
        big = io.BytesIO(bmp_header_only(15000, 14000))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with mock.patch.object(Soubor, "get_thumb_icon", return_value=(icon, "image/bmp")):
                result = self.generate("velka.bmp", big, False)
        self.assertEqual(Image.open(result).size, (64, 64))

    def test_large_image_without_icon_gives_no_thumbnail(self):
        """Bez ikony se náhled obrázku nad prahem nevytvoří."""
        big = io.BytesIO(bmp_header_only(15000, 14000))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/bmp")):
                self.assertIsNone(self.generate("velka.bmp", big, True))

    def test_normal_image_is_still_decoded(self):
        """Obrázek v limitu se zmenšuje jako dříve."""
        small = io.BytesIO(encoded((200, 100), "PNG"))
        with mock.patch.object(Soubor, "get_thumb_icon", return_value=(None, "image/png")):
            result = self.generate("mala.png", small, False)
        self.assertEqual(Image.open(result).size, (100, 50))

    def test_skewed_jpeg_that_draft_cannot_shrink_gets_icon(self):
        """JPEG s extrémním poměrem stran ``draft`` pro velký náhled nezmenší (měřítko podle kratší strany).

        Malý náhled ho zmenšit umí (8192 × 400), velký ne; místo dekódování 210 Mpx se použije ikona.
        """
        small = draft_for_thumbnail(open_for_thumbnail(io.BytesIO(jpeg_with_declared_size(65535, 3199))), 100)
        self.assertEqual(small.size, (8192, 400))
        with self.assertRaises(Image.DecompressionBombError):
            draft_for_thumbnail(open_for_thumbnail(io.BytesIO(jpeg_with_declared_size(65535, 3199))), 800)
        icon = io.BytesIO(encoded((64, 64), "PNG"))
        original = Image.Image.thumbnail
        with (
            mock.patch.object(Soubor, "get_thumb_icon", return_value=(icon, "image/jpeg")),
            mock.patch.object(Image.Image, "thumbnail", autospec=True, side_effect=original) as thumbnail,
        ):
            result = self.generate("sikma.jpg", io.BytesIO(jpeg_with_declared_size(65535, 3199)), True)
        self.assertEqual(Image.open(result).size, (64, 64))
        # ``thumbnail`` (a tím dekódování) proběhl jen u ikony, ne u šikmého JPEG.
        self.assertEqual([call.args[0].format for call in thumbnail.call_args_list], ["PNG"])

    def test_square_jpeg_is_drafted_to_eighth_before_decoding(self):
        """Velký JPEG běžného tvaru se po ``draft`` dekóduje v měřítku 1/8 a limit náhledu nepřekročí."""
        opened = draft_for_thumbnail(open_for_thumbnail(io.BytesIO(jpeg_with_declared_size(20000, 20000))), 800)
        self.assertEqual(opened.size, (2500, 2500))
        png = Image.open(io.BytesIO(encoded((64, 64), "PNG")))
        self.assertIs(draft_for_thumbnail(png, 800), png)  # jiný formát se nemění


def progressive_jpeg_with_declared_size(width, height):
    """Vyrobí malý progresivní JPEG, v jehož hlavičce (``SOF2``) je jiný rozměr (simulace obrovského obrázku).

    :param width: Rozměr zapsaný do hlavičky.
    :param height: Rozměr zapsaný do hlavičky.
    :return: Bajty JPEG; dekódovat se nedá, otevřít ano.
    """
    out = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 80, 40)).save(out, "JPEG", progressive=True)
    data = bytearray(out.getvalue())
    sof = data.index(b"\xff\xc2")
    data[sof + 5 : sof + 9] = struct.pack(">HH", height, width)
    return bytes(data)


class ProgressiveJpegThumbnailTests(SimpleTestCase):
    """Progresivní JPEG drží v paměti koeficienty celého obrazu, ``draft`` ji neušetří, proto má nižší strop."""

    def test_progressive_jpeg_above_its_ceiling_is_rejected(self):
        """Progresivní JPEG nad ``THUMB_PROGRESSIVE_JPEG_MAX_PIXELS`` se odmítne (náhled bude ikona)."""
        data = progressive_jpeg_with_declared_size(12000, 12000)  # 144 Mpx
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with self.assertRaises(Image.DecompressionBombError):
                open_for_thumbnail(io.BytesIO(data))

    def test_progressive_jpeg_above_pillow_hard_limit_is_rejected(self):
        """Stejně se odmítne i progresivní JPEG nad 2× ``MAX_IMAGE_PIXELS`` (otevírá se přímo)."""
        with self.assertRaises(Image.DecompressionBombError):
            open_for_thumbnail(io.BytesIO(progressive_jpeg_with_declared_size(21000, 21000)))

    def test_progressive_jpeg_below_ceiling_opens(self):
        """Progresivní JPEG pod stropem se otevře."""
        opened = open_for_thumbnail(io.BytesIO(progressive_jpeg_with_declared_size(9000, 9000)))
        self.assertEqual(opened.size, (9000, 9000))

    def test_baseline_jpeg_with_same_size_still_opens(self):
        """Baseline JPEG stejné velikosti se otevře (``draft`` u něj paměť šetří)."""
        opened = open_for_thumbnail(io.BytesIO(jpeg_with_declared_size(12000, 12000)))
        self.assertEqual(opened.size, (12000, 12000))


def multi_scan_baseline_jpeg_with_declared_size(width, height):
    """Vyrobí baseline JPEG se dvěma skeny (druhý ``SOS`` zkopírovaný před ``EOI``) a deklarovaným rozměrem.

    :param width: Rozměr zapsaný do hlavičky.
    :param height: Rozměr zapsaný do hlavičky.
    :return: Bajty JPEG; dekódovat se nedá, otevřít ano.
    """
    data = bytearray(jpeg_with_declared_size(width, height))
    sos = data.index(b"\xff\xda")
    sos_header = bytes(data[sos : sos + 2 + struct.unpack(">H", bytes(data[sos + 2 : sos + 4]))[0]])
    eoi = data.rindex(b"\xff\xd9")
    return bytes(data[:eoi]) + sos_header + b"\x00\x00" + bytes(data[eoi:])


class MultiScanJpegAndMemoryTests(SimpleTestCase):
    """Víceskenový baseline JPEG a špička paměti úpravy fotografie PAS (review PR #4603, kolo 4)."""

    def test_multi_scan_baseline_jpeg_above_ceiling_is_rejected(self):
        """Baseline JPEG s více skeny nad stropem pro progresivní JPEG se odmítne stejně jako progresivní."""
        data = multi_scan_baseline_jpeg_with_declared_size(12000, 12000)  # 144 Mpx
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with self.assertRaises(Image.DecompressionBombError):
                open_for_thumbnail(io.BytesIO(data))

    def test_multi_scan_jpeg_after_leading_eoi_is_rejected(self):
        """EOI před prvním skenem Pillow přeskočí, proto se víceskenový JPEG za ním počítá stejně jako bez něj."""
        data = b"\xff\xd8\xff\xd9" + multi_scan_baseline_jpeg_with_declared_size(12000, 12000)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with self.assertRaises(Image.DecompressionBombError):
                open_for_thumbnail(io.BytesIO(data))

    def test_single_scan_baseline_jpeg_of_same_size_opens(self):
        """Jednoskenový baseline JPEG stejné velikosti se otevře."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            opened = open_for_thumbnail(io.BytesIO(jpeg_with_declared_size(12000, 12000)))
        self.assertEqual(opened.size, (12000, 12000))

    def test_changed_photo_peak_memory_is_at_most_twice_the_file(self):
        """Úprava fotografie s GPS vyžaduje nad zdrojem nejvýš dvě kopie souboru (bytearray a výsledek)."""
        base = plain_jpeg()
        size = 4 * 1024 * 1024
        data = base[:2] + app1(b"Exif\x00\x00" + build_exif_block()) + base[2:] + bytes(size)
        source = io.BytesIO(data)
        del data
        tracemalloc.start()
        try:
            result = Soubor.process_pas_photo(source)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertIsNot(result, source)
        self.assertLess(peak, 2.3 * size)


class RollbackSafelyTests(SimpleTestCase):
    """Zrušení Fedora transakce v obslužných větvích odmítnutí fotografie nesmí vyvolat další výjimku."""

    def test_none_and_inactive_transactions_are_ignored(self):
        """Chybějící nebo neaktivní transakce se nezrušuje."""
        rollback_fedora_transaction_safely(None)
        inactive = mock.Mock(status=FedoraTransactionStatus.COMMITTED)
        rollback_fedora_transaction_safely(inactive)
        inactive.rollback_transaction.assert_not_called()

    def test_active_transaction_is_rolled_back_and_failure_is_swallowed(self):
        """Aktivní transakce se zruší; selhání rollbacku se jen zaloguje."""
        active = mock.Mock(status=FedoraTransactionStatus.ACTIVE)
        rollback_fedora_transaction_safely(active)
        active.rollback_transaction.assert_called_once()
        failing = mock.Mock(status=FedoraTransactionStatus.ACTIVE)
        failing.rollback_transaction.side_effect = RuntimeError("timeout")
        rollback_fedora_transaction_safely(failing)
        failing.rollback_transaction.assert_called_once()

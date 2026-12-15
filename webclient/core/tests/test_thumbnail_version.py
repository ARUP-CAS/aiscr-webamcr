"""
Testy verzování URL malého náhledu (issue #4578).

URL malého náhledu nese ``?v=<sha_512[:8]>``, takže se po nahrazení souboru změní a prohlížeč nepoužije
12h cache staré verze. Testy nepotřebují databázi ani Fedoru – pracují s nepersistovanou instancí ``Soubor``.
"""

from decimal import Decimal

from core.models import Soubor
from django.template import Context, Template
from django.test import SimpleTestCase
from django.urls import reverse

SHA_A = "a" * 8 + "1" * 120
SHA_B = "b" * 8 + "2" * 120


def _soubor(sha_512, pk=7):
    """Vytvoří nepersistovaný ``Soubor`` s daným hashem.

    :param sha_512: Hash obsahu souboru nebo ``None``/prázdný řetězec.
    :param pk: Primární klíč souboru.
    :return: Instance ``Soubor``.
    """
    return Soubor(pk=pk, nazev="foto.jpg", mimetype="image/jpeg", size_mb=Decimal("1.5"), sha_512=sha_512)


class ThumbnailVersionTest(SimpleTestCase):
    """Testy ``Soubor.thumbnail_version`` a ``Soubor.thumbnail_url``."""

    def test_url_has_version_from_sha(self):
        """URL malého náhledu nese prvních 8 znaků ``sha_512`` jako ``?v=``."""
        base = reverse("core:download_thumbnail", args=("pas", "X-1", 7))
        self.assertEqual(_soubor(SHA_A).thumbnail_url("pas", "X-1"), f"{base}?v=aaaaaaaa")

    def test_version_changes_after_replacement(self):
        """Po změně ``sha_512`` (nahrazení souboru) se URL náhledu změní."""
        soubor = _soubor(SHA_A)
        before = soubor.thumbnail_url("pas", "X-1")
        soubor.sha_512 = SHA_B
        self.assertNotEqual(before, soubor.thumbnail_url("pas", "X-1"))

    def test_empty_sha_falls_back_to_pk(self):
        """Při prázdném ``sha_512`` je token ``pk`` souboru."""
        for empty in (None, ""):
            with self.subTest(sha_512=empty):
                self.assertTrue(_soubor(empty, pk=42).thumbnail_url("pas", "X-1").endswith("?v=42"))

    def test_dz_endpoint_is_versioned(self):
        """URL náhledu pro DropZone je verzovaná stejně jako malý náhled."""
        url = _soubor(SHA_A).thumbnail_url("dokument", "C-1", endpoint="core:download_thumbnail_DZ")
        self.assertEqual(url, reverse("core:download_thumbnail_DZ", args=("dokument", "C-1", 7)) + "?v=aaaaaaaa")

    def test_mock_carries_version_for_dropzone(self):
        """``getMock`` předává ``thumbnail_version`` pro ``dz.js``."""
        self.assertEqual(_soubor(SHA_A).getMock()["thumbnail_version"], "aaaaaaaa")

    def test_template_tag(self):
        """Template tag ``soubor_nahled_url`` vrací stejnou URL jako ``thumbnail_url``."""
        soubor = _soubor(SHA_A)
        rendered = Template("{% load template_tags %}{% soubor_nahled_url soubor 'pas' 'X-1' %}").render(
            Context({"soubor": soubor})
        )
        self.assertEqual(rendered, soubor.thumbnail_url("pas", "X-1"))

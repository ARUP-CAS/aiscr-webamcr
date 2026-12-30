"""
Testy náhledových endpointů ``DownloadThumbnailSmall`` a ``DownloadThumbnailLarge`` (issue #4687).

Routy náhledů chrání řádky oprávnění ``soubor_nahled_*``, které jsou u malého náhledu širší než řádky
pro stažení souboru. Když miniatura chybí, nesmí proto náhledový endpoint vrátit originál, distribuci
ani paradata, ale skončit chybou 404. Testy nepotřebují databázi ani běžící Fedoru – využívají mock
``Soubor`` a ``RequestFactory``.
"""

from unittest import mock

from core.views import DownloadThumbnailLarge, DownloadThumbnailSmall
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve, reverse

TYP_VAZBY = "dokument"
IDENT_CELY = "C-DL-202500001"
SOUBOR_PK = 5

#: Pohled, název URL a atribut miniatury pro malý a velký náhled.
NAHLEDY = (
    (DownloadThumbnailSmall, "core:download_thumbnail", "small_thumbnail"),
    (DownloadThumbnailLarge, "core:download_thumbnail_large", "large_thumbnail"),
)


class DownloadThumbnailViewTest(SimpleTestCase):
    """Náhledové endpointy vracejí jen miniaturu, nikdy originál souboru."""

    def _soubor(self, small=None, large=None, repository_uuid="uuid-1"):
        """
        Vytvoří mock ``Soubor`` s volitelnými miniaturami a dostupným originálem, distribucí i paradaty.

        :param small: Odpověď malé miniatury, nebo ``None`` pokud chybí.
        :param large: Odpověď velké miniatury, nebo ``None`` pokud chybí.
        :param repository_uuid: UUID souboru ve Fedoře; ``None`` znamená soubor mimo repozitář.
        :return: Mock nahrazující ``Soubor``.
        """
        soubor = mock.Mock()
        soubor.repository_uuid = repository_uuid
        soubor.small_thumbnail = small
        soubor.large_thumbnail = large
        soubor.content_file_response = mock.sentinel.original_content
        soubor.available_distributions.return_value = ["orig", "ocr"]
        soubor.get_distribution_response.return_value = mock.sentinel.distribution_content
        soubor.get_paradata_response.return_value = mock.sentinel.paradata_content
        return soubor

    def _call_view(self, view_cls, url_name, soubor, query=None):
        """
        Zavolá ``get`` náhledového pohledu s mocknutým souborem a vazbou.

        :param view_cls: Třída náhledového pohledu.
        :param url_name: Název URL náhledu, ze kterého se sestaví cesta požadavku.
        :param soubor: Mock ``Soubor`` vracený z ``get_object_or_404``.
        :param query: GET parametry požadavku (např. ``distribution``, ``paradata``).
        :return: Odpověď pohledu.
        """
        path = reverse(url_name, kwargs={"typ_vazby": TYP_VAZBY, "ident_cely": IDENT_CELY, "pk": SOUBOR_PK})
        request = RequestFactory().get(path, query or {})
        request.user = mock.Mock(is_authenticated=True, pk=1)
        with mock.patch("core.views.get_object_or_404", return_value=soubor), mock.patch(
            "core.views.check_soubor_vazba"
        ):
            return view_cls().get(request, TYP_VAZBY, IDENT_CELY, SOUBOR_PK)

    def _assert_bez_obsahu_souboru(self, soubor):
        """Ověří, že se pohled nedotázal na distribuci ani paradata souboru."""
        soubor.get_distribution_response.assert_not_called()
        soubor.get_paradata_response.assert_not_called()
        soubor.available_distributions.assert_not_called()

    def test_routy_nahledu_vedou_na_nahledove_pohledy(self):
        """Náhledové URL se resolvují na testované pohledy, ne na běžné stažení souboru."""
        for view_cls, url_name, _ in NAHLEDY:
            with self.subTest(url_name=url_name):
                path = reverse(url_name, kwargs={"typ_vazby": TYP_VAZBY, "ident_cely": IDENT_CELY, "pk": SOUBOR_PK})
                self.assertIs(resolve(path).func.view_class, view_cls)

    def test_existujici_miniatura_se_vrati(self):
        """Existující miniatura se vrátí beze změny."""
        for view_cls, url_name, atribut in NAHLEDY:
            with self.subTest(view=view_cls.__name__):
                soubor = self._soubor(**{atribut.split("_")[0]: mock.sentinel.thumbnail})
                self.assertIs(self._call_view(view_cls, url_name, soubor), mock.sentinel.thumbnail)

    def test_chybejici_miniatura_vraci_404_misto_originalu(self):
        """Bez požadované miniatury skončí náhled chybou 404 a originál se nevrátí."""
        for view_cls, url_name, _ in NAHLEDY:
            with self.subTest(view=view_cls.__name__):
                soubor = self._soubor()
                with self.assertRaises(Http404):
                    self._call_view(view_cls, url_name, soubor)
                self._assert_bez_obsahu_souboru(soubor)

    def test_miniatura_jine_velikosti_se_nepouzije(self):
        """Malý náhled nevrací velkou miniaturu a naopak; chybějící požadovaná velikost znamená 404."""
        soubor = self._soubor(large=mock.sentinel.large)
        with self.assertRaises(Http404):
            self._call_view(DownloadThumbnailSmall, "core:download_thumbnail", soubor)
        soubor = self._soubor(small=mock.sentinel.small)
        with self.assertRaises(Http404):
            self._call_view(DownloadThumbnailLarge, "core:download_thumbnail_large", soubor)

    def test_distribution_a_paradata_nevedou_k_obsahu_souboru(self):
        """Parametry ``distribution`` a ``paradata`` na náhledové routě nevrátí distribuci ani paradata."""
        for view_cls, url_name, _ in NAHLEDY:
            for query in ({"distribution": "ocr"}, {"paradata": "1"}, {"paradata": "1", "distribution": "ocr"}):
                with self.subTest(view=view_cls.__name__, query=query):
                    soubor = self._soubor()
                    with self.assertRaises(Http404):
                        self._call_view(view_cls, url_name, soubor, query)
                    self._assert_bez_obsahu_souboru(soubor)

    def test_parametry_neprebiji_existujici_miniaturu(self):
        """S parametry ``distribution`` či ``paradata`` se při existující miniatuře vrátí stále jen miniatura."""
        for view_cls, url_name, atribut in NAHLEDY:
            with self.subTest(view=view_cls.__name__):
                soubor = self._soubor(**{atribut.split("_")[0]: mock.sentinel.thumbnail})
                response = self._call_view(view_cls, url_name, soubor, {"distribution": "ocr", "paradata": "1"})
                self.assertIs(response, mock.sentinel.thumbnail)
                self._assert_bez_obsahu_souboru(soubor)

    def test_soubor_mimo_repozitar_vraci_404(self):
        """Soubor bez ``repository_uuid`` nemá miniaturu, náhled vrátí 404 a na miniaturu se nesahá."""
        for view_cls, url_name, _ in NAHLEDY:
            with self.subTest(view=view_cls.__name__):
                soubor = self._soubor(small=mock.sentinel.small, large=mock.sentinel.large, repository_uuid=None)
                with self.assertRaises(Http404):
                    self._call_view(view_cls, url_name, soubor)

"""
Testy importu překladového katalogu v Rosettě.

Pokrývají kontrolu přihlášení a oprávnění (issue #4542), odmítnutí zálohy jako cíle importu
a úklid dočasného souboru při vyhledávání katalogů (``find_pos_with_backup``).
"""

import os
import tempfile
from pathlib import Path
from unittest import mock

from core.utils import find_pos_with_backup
from core.views import TranslationImportView
from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.views.generic import View

URL = "/rosetta/files/import/project/cs/0/"
KWARGS = {"po_filter": "project", "lang_id": "cs", "idx": 0}
ACCESS = "rosetta.access.get_access_control_function"


class TranslationImportViewAccessTest(SimpleTestCase):
    """Pohled importu musí procházet dekorátory Rosetty dřív, než se zpracuje nahraný soubor."""

    def setUp(self):
        """Připraví ``RequestFactory`` pro sestavení požadavků."""
        self.factory = RequestFactory()

    def _request(self, method, user):
        if method == "post":
            request = self.factory.post(URL, {"file": SimpleUploadedFile("cs.po", b'msgid ""\nmsgstr ""\n' * 100)})
        else:
            request = self.factory.get(URL)
        request.user = user
        return request

    def test_dispatch_neni_djangovo_view_dispatch(self):
        """Dispatch musí pocházet z mixinu Rosetty, ne přímo z ``View``."""
        self.assertIsNot(TranslationImportView.dispatch, View.dispatch)

    @mock.patch("core.views.import_translation_catalog")
    def test_anonym_je_presmerovan_na_prihlaseni(self, import_mock):
        """Nepřihlášený uživatel (GET i POST) skončí na přihlášení a katalog se neimportuje.

        :param import_mock: Mock funkce ``import_translation_catalog`` v ``core.views``.
        """
        for method in ("get", "post"):
            with self.subTest(method=method):
                response = TranslationImportView.as_view()(self._request(method, AnonymousUser()), **KWARGS)
                self.assertEqual(response.status_code, 302)
                self.assertIn("login", response["Location"])
        import_mock.assert_not_called()

    @mock.patch("core.views.import_translation_catalog")
    def test_uzivatel_bez_prava_je_odmitnut_pred_parsovanim(self, import_mock):
        """Přihlášený uživatel bez práva překládat je odmítnut a katalog se neimportuje.

        :param import_mock: Mock funkce ``import_translation_catalog`` v ``core.views``.
        """
        user = mock.Mock(is_authenticated=True)
        with mock.patch(ACCESS, return_value=lambda u: False):
            for method in ("get", "post"):
                with self.subTest(method=method):
                    response = TranslationImportView.as_view()(self._request(method, user), **KWARGS)
                    self.assertEqual(response.status_code, 302)
        import_mock.assert_not_called()

    @mock.patch("core.views.import_translation_catalog")
    def test_jazyk_bez_prava_nacte_soubor_az_po_kontrole_jazyka(self, import_mock):
        """Překladatel bez práva na daný jazyk dostane 404 dřív, než se nahraný soubor předá importu.

        :param import_mock: Mock funkce ``import_translation_catalog`` v ``core.views``.
        """
        user = mock.Mock(is_authenticated=True)
        with (
            mock.patch(ACCESS, return_value=lambda u: True),
            mock.patch("rosetta.views.can_translate_language", return_value=False) as can_translate_language_mock,
            mock.patch("core.views.find_pos_with_backup", return_value=[]) as find_pos_mock,
        ):
            with self.assertRaises(Http404):
                TranslationImportView.as_view()(self._request("post", user), **KWARGS)
        can_translate_language_mock.assert_called_once_with(user, KWARGS["lang_id"])
        find_pos_mock.assert_not_called()
        import_mock.assert_not_called()

    def test_prekladatel_projde_a_odpoved_ma_no_cache_hlavicky(self):
        """Překladatel dostane formulář a odpověď zakazuje cache."""
        user = mock.Mock(is_authenticated=True)
        # Katalog se dodá z dočasného adresáře, aby test nezávisel na lokálním svazku s překlady.
        with tempfile.TemporaryDirectory() as tmpdir:
            po_path = Path(tmpdir, "locale", "cs", "LC_MESSAGES", "django.po")
            po_path.parent.mkdir(parents=True)
            po_path.write_text('msgid ""\nmsgstr ""\n', encoding="utf-8")
            with (
                mock.patch(ACCESS, return_value=lambda u: True),
                mock.patch("core.views.find_pos_with_backup", return_value=[str(po_path)]),
            ):
                response = TranslationImportView.as_view()(self._request("get", user), **KWARGS)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-cache", response["Cache-Control"])

    @mock.patch("core.views.import_translation_catalog")
    def test_zaloha_neni_cilem_importu(self, import_mock):
        """Index z URL ukazující na zálohu ``django_backup_*.po`` vrátí 404 pro GET i POST a nic se neimportuje.

        :param import_mock: Mock funkce ``import_translation_catalog`` v ``core.views``.
        """
        user = mock.Mock(is_authenticated=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            backup_path = Path(tmpdir, "locale", "cs", "LC_MESSAGES", "django_backup_28112026143050123456.po")
            backup_path.parent.mkdir(parents=True)
            backup_path.write_text('msgid ""\nmsgstr ""\n', encoding="utf-8")
            with (
                mock.patch(ACCESS, return_value=lambda u: True),
                mock.patch("core.views.find_pos_with_backup", return_value=[str(backup_path)]),
            ):
                for method in ("get", "post"):
                    with self.subTest(method=method), self.assertRaises(Http404):
                        TranslationImportView.as_view()(self._request(method, user), **KWARGS)
            self.assertTrue(backup_path.exists())
        import_mock.assert_not_called()


class FindPosWithBackupTemporaryFileTest(SimpleTestCase):
    """Vyhledání katalogů pro pohledy Rosetty nesmí po sobě nechat otevřený deskriptor ani dočasný soubor."""

    def test_docasny_soubor_pro_test_velikosti_pismen_se_uklidi(self):
        """Dočasný soubor pro test velikosti písmen se po vyhledání zavře i smaže."""
        created = []
        real_mkstemp = tempfile.mkstemp

        def recording_mkstemp(*args, **kwargs):
            """
            Vytvoří dočasný soubor skutečnou funkcí ``mkstemp`` a zapamatuje si deskriptor a cestu.

            :param args: Poziční argumenty předané funkci ``tempfile.mkstemp``.
            :param kwargs: Pojmenované argumenty předané funkci ``tempfile.mkstemp``.
            :return: Dvojice ``(deskriptor, cesta)`` vrácená funkcí ``tempfile.mkstemp``.
            """
            handle, path = real_mkstemp(*args, **kwargs)
            created.append((handle, path))
            return handle, path

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            override_settings(LOCALE_PATHS=[tmpdir]),
            mock.patch("core.utils.tempfile.mkstemp", side_effect=recording_mkstemp),
        ):
            find_pos_with_backup("cs", project_apps=False, django_apps=False, third_party_apps=False)
            self.assertEqual(len(created), 1)
            handle, path = created[0]
            self.assertFalse(os.path.exists(path))
            with self.assertRaises(OSError):
                os.fstat(handle)

"""
Testy importu překladového katalogu v Rosettě.

Pokrývají kontrolu přihlášení a oprávnění (issue #4542), odmítnutí zálohy jako cíle importu
a úklid dočasného souboru při vyhledávání katalogů (``find_pos_with_backup``).
"""

import gettext
import os
import re
import tempfile
from pathlib import Path
from unittest import mock

import polib
from core.constants import MAX_TRANSLATION_CATALOG_FILE_SIZE_BYTES
from core.forms import TranslationImportForm
from core.message_constants import (
    TRANSLATION_CATALOG_REVISION_ERROR,
    TRANSLATION_EDIT_TARGET_CHANGED,
    TRANSLATION_UPLOAD_SUCCESS,
)
from core.translation import CATALOG_REVISION_FILENAME, import_translation_catalog, publish_catalog_revision
from core.utils import find_pos_with_backup
from core.views import TranslationFormWithBackupView, TranslationImportView
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import NON_FIELD_ERRORS
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404, HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.views.generic import View

URL = "/rosetta/files/import/project/cs/0/"
EDIT_URL = "/rosetta/files/project/cs/0/"
KWARGS = {"po_filter": "project", "lang_id": "cs", "idx": 0}
ACCESS = "rosetta.access.get_access_control_function"
CATALOG_TEXT = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "key"\nmsgstr "Původní"\n'


class TranslationImportViewAccessTest(SimpleTestCase):
    """Pohled importu musí procházet dekorátory Rosetty dřív, než se zpracuje nahraný soubor."""

    def setUp(self):
        """Připraví požadavky a izolovaný adresář pro jednoznačný výběr runtime katalogu."""
        self.factory = RequestFactory()
        self.catalog_root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.locale = self.catalog_root / "b" / "locale"
        self.po_path = self._write_catalog(self.locale)
        publish_catalog_revision(self.locale)
        self.revision_path = self.locale / CATALOG_REVISION_FILENAME
        self.original_revision = self.revision_path.read_bytes()
        self.enterContext(
            override_settings(
                LOCALE_PATHS=[self.locale],
                STORAGES={
                    **settings.STORAGES,
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                },
            )
        )

    def _write_catalog(self, locale, filename="django.po"):
        path = locale / "cs" / "LC_MESSAGES" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(CATALOG_TEXT, encoding="utf-8")
        return path

    def _request(self, method, user, token=None, content=None):
        if method == "post":
            if content is None:
                content = ("# " + "a" * 1000 + "\n" + CATALOG_TEXT.replace("Původní", "Importovaný")).encode("utf-8")
            data = {"file": SimpleUploadedFile("cs.po", content)}
            if token is not None:
                data["target_token"] = token
            request = self.factory.post(URL, data)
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
        with mock.patch(ACCESS, return_value=lambda u: True):
            response = TranslationImportView.as_view()(self._request("get", user), **KWARGS)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-cache", response["Cache-Control"])

    def test_import_stejneho_katalogu_z_formulare(self):
        """Odeslání formuláře s aktuálním identifikátorem nahradí PO i MO a zachová původní obsah v záloze."""
        user = mock.Mock(is_authenticated=True)
        view = TranslationImportView.as_view()
        with (
            mock.patch(ACCESS, return_value=lambda u: True),
            mock.patch("core.views.messages.add_message"),
        ):
            edit_request = self.factory.get(EDIT_URL)
            edit_request.user = user
            edit_page = TranslationFormWithBackupView.as_view()(edit_request, **KWARGS)
            self.assertContains(edit_page, f'href="{URL}"')

            response = view(self._request("get", user), **KWARGS)
            token = response.context_data["form"]["target_token"].value()
            self.assertContains(response, f'<input type="hidden" name="target_token" value="{token}"', html=False)
            response = view(self._request("post", user, token), **KWARGS)

        self.assertEqual(response.status_code, 302)
        self.assertIn('msgstr "Importovaný"', self.po_path.read_text(encoding="utf-8"))
        with self.po_path.with_suffix(".mo").open("rb") as catalog:
            self.assertEqual(gettext.GNUTranslations(catalog).gettext("key"), "Importovaný")
        (backup,) = self.po_path.parent.glob("django_backup_*.po")
        self.assertEqual(backup.read_text(encoding="utf-8"), CATALOG_TEXT)

    def test_import_reports_revision_failure_and_reimport_publishes_saved_catalog(self):
        """Rozliší chybu zveřejnění po importu a ověří zveřejnění při opakovaném importu uloženého katalogu."""
        user = mock.Mock(is_authenticated=True)
        view = TranslationImportView.as_view()
        with (
            mock.patch(ACCESS, return_value=lambda u: True),
            mock.patch("core.views.messages.add_message") as add_message,
        ):
            page = view(self._request("get", user), **KWARGS)
            token = page.context_data["form"]["target_token"].value()
            request = self._request("post", user, token)
            with (
                mock.patch("core.translation.publish_catalog_revision", side_effect=PermissionError("revision failed")),
                self.assertLogs("core.views", level="ERROR"),
            ):
                response = view(request, **KWARGS)

            self.assertRedirects(response, "/rosetta/files/project/", fetch_redirect_response=False)
            add_message.assert_called_once_with(request, messages.ERROR, TRANSLATION_CATALOG_REVISION_ERROR)
            self.assertEqual(self.revision_path.read_bytes(), self.original_revision)
            (backup,) = self.po_path.parent.glob("django_backup_*.po")
            self.assertEqual(backup.read_text(encoding="utf-8"), CATALOG_TEXT)
            saved = self.po_path.read_bytes()
            self.assertIn('msgstr "Importovaný"', saved.decode("utf-8"))
            binary = self.po_path.with_suffix(".mo")
            with binary.open("rb") as catalog:
                self.assertEqual(gettext.GNUTranslations(catalog).gettext("key"), "Importovaný")
            saved_binary = binary.read_bytes()

            add_message.reset_mock()
            request = self._request("post", user, token, content=saved)
            response = view(request, **KWARGS)

        self.assertRedirects(response, "/rosetta/files/project/", fetch_redirect_response=False)
        add_message.assert_called_once_with(request, messages.SUCCESS, TRANSLATION_UPLOAD_SUCCESS)
        self.assertNotEqual(self.revision_path.read_bytes(), self.original_revision)
        self.assertEqual(self.po_path.read_bytes(), saved)
        self.assertEqual(binary.read_bytes(), saved_binary)

    @mock.patch("core.views.import_translation_catalog")
    def test_presun_indexu_odmitne_stary_formular(self, import_mock):
        """
        Nový runtime katalog přesune index a původní identifikátor nepovolí změnu žádného katalogu.

        :param import_mock: Mock zápisu katalogu pro ověření, že se nespustí.
        """
        earlier_locale = self.catalog_root / "a" / "locale"
        user = mock.Mock(is_authenticated=True)
        view = TranslationImportView.as_view()
        with (
            override_settings(LOCALE_PATHS=[earlier_locale, self.locale]),
            mock.patch(ACCESS, return_value=lambda u: True),
        ):
            response = view(self._request("get", user), **KWARGS)
            token = response.context_data["form"]["target_token"].value()
            earlier_catalog = self._write_catalog(earlier_locale)

            for submitted_token in (token, None):
                with self.subTest(submitted_token=submitted_token):
                    response = view(self._request("post", user, submitted_token), **KWARGS)
                    form = response.context_data["form"]
                    self.assertNotEqual(form.initial["target_token"], token)
                    self.assertTrue(form.has_error(NON_FIELD_ERRORS, "target_changed"))

        import_mock.assert_not_called()
        for catalog in (self.po_path, earlier_catalog):
            self.assertEqual(list(catalog.parent.iterdir()), [catalog])
            self.assertEqual(catalog.read_text(encoding="utf-8"), CATALOG_TEXT)

    @mock.patch("core.views.import_translation_catalog")
    def test_zaloha_neni_cilem_importu(self, import_mock):
        """Index z URL ukazující na zálohu ``django_backup_*.po`` vrátí 404 pro GET i POST a nic se neimportuje.

        :param import_mock: Mock funkce ``import_translation_catalog`` v ``core.views``.
        """
        user = mock.Mock(is_authenticated=True)
        backup_path = self._write_catalog(self.locale, "django_backup_28112026143050123456.po")
        with mock.patch(ACCESS, return_value=lambda u: True):
            for method in ("get", "post"):
                with self.subTest(method=method), self.assertRaises(Http404):
                    TranslationImportView.as_view()(self._request(method, user), **{**KWARGS, "idx": 1})
        self.assertEqual(backup_path.read_text(encoding="utf-8"), CATALOG_TEXT)
        import_mock.assert_not_called()

    @mock.patch("core.views.import_translation_catalog")
    def test_import_odmitne_jiny_nez_hlavni_runtime_katalog(self, import_mock):
        """
        Aplikační katalog mimo LOCALE_PATHS a runtime djangojs.po nepřijímají import.

        :param import_mock: Mock zápisu katalogu pro ověření, že se nespustí.
        """
        app_catalog = self._write_catalog(self.catalog_root / "app" / "locale")
        javascript_catalog = self._write_catalog(self.locale, "djangojs.po")
        user = mock.Mock(is_authenticated=True)
        with mock.patch(ACCESS, return_value=lambda u: True):
            for catalog in (app_catalog, javascript_catalog):
                with (
                    self.subTest(catalog=catalog),
                    mock.patch("core.views.find_pos_with_backup", return_value=[str(catalog)]),
                ):
                    for method in ("get", "post"):
                        with self.subTest(method=method), self.assertRaises(Http404):
                            TranslationImportView.as_view()(self._request(method, user), **KWARGS)
                    request = self.factory.get(EDIT_URL)
                    request.user = user
                    response = TranslationFormWithBackupView.as_view()(request, **KWARGS)
                    self.assertTrue(response.context_data["rosetta_i18n_write"])
                    self.assertNotContains(response, f'href="{URL}"')

        import_mock.assert_not_called()
        for catalog in (app_catalog, javascript_catalog):
            self.assertEqual(catalog.read_text(encoding="utf-8"), CATALOG_TEXT)
            self.assertFalse(catalog.with_suffix(".mo").exists())

    def test_import_odmitne_odkaz_mimo_runtime_adresar(self):
        """Katalog odkazující mimo svůj runtime adresář se odmítne po rozlišení cesty."""
        app_catalog = self._write_catalog(self.catalog_root / "app" / "locale")
        linked_locale = self.catalog_root / "linked" / "locale"
        linked_catalog = linked_locale / "cs" / "LC_MESSAGES" / "django.po"
        linked_catalog.parent.mkdir(parents=True)
        try:
            linked_catalog.symlink_to(app_catalog)
        except (NotImplementedError, OSError):
            self.skipTest("Prostředí nepovoluje vytváření symbolických odkazů.")

        user = mock.Mock(is_authenticated=True)
        with override_settings(LOCALE_PATHS=[linked_locale]), mock.patch(ACCESS, return_value=lambda u: True):
            with self.assertRaises(Http404):
                TranslationImportView.as_view()(self._request("get", user), **KWARGS)

    def test_zaloha_je_jen_pro_cteni(self):
        """Záloha se zobrazí bez odkazu na import a úpravy se nepředají ukládacímu pohledu Rosetty."""
        backup_path = self._write_catalog(self.locale, "django_backup_28112026143050123456.po")
        user = mock.Mock(is_authenticated=True)
        view = TranslationFormWithBackupView.as_view()
        with (
            mock.patch(ACCESS, return_value=lambda u: True),
            mock.patch("rosetta.views.TranslationFormView.post", return_value=HttpResponse(status=204)) as save,
        ):
            request = self.factory.get(EDIT_URL)
            request.user = user
            response = view(request, **{**KWARGS, "idx": 1})
            self.assertFalse(response.context_data["rosetta_i18n_write"])
            self.assertFalse(response.context_data["rosetta_i18n_import"])

            request = self.factory.post(EDIT_URL, {"target_token": response.context_data["target_token"]})
            request.user = user
            with self.assertRaises(Http404):
                view(request, **{**KWARGS, "idx": 1})
            save.assert_not_called()

            request = self.factory.get(EDIT_URL)
            request.user = user
            response = view(request, **KWARGS)
            request = self.factory.post(EDIT_URL, {"target_token": response.context_data["target_token"]})
            request.user = user
            self.assertEqual(view(request, **KWARGS).status_code, 204)
            save.assert_called_once()

        self.assertEqual(backup_path.read_text(encoding="utf-8"), CATALOG_TEXT)
        self.assertFalse(backup_path.with_suffix(".mo").exists())
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)

    def test_uprava_odmitne_stary_formular_po_presunu_indexu(self):
        """Přesun indexu při úpravě katalogu vrátí uživatele na seznam a katalogy zůstanou beze změny."""
        earlier_locale = self.catalog_root / "a" / "locale"
        user = mock.Mock(is_authenticated=True)
        view = TranslationFormWithBackupView.as_view()
        with (
            override_settings(LOCALE_PATHS=[earlier_locale, self.locale]),
            mock.patch(ACCESS, return_value=lambda u: True),
            mock.patch("rosetta.views.TranslationFormView.post", return_value=HttpResponse(status=204)) as save,
            mock.patch("core.views.messages.error") as error,
        ):
            request = self.factory.get(EDIT_URL)
            request.user = user
            response = view(request, **KWARGS)
            token = response.context_data["target_token"]
            self.assertContains(response, f'<input type="hidden" name="target_token" value="{token}">')
            earlier_catalog = self._write_catalog(earlier_locale)
            self.assertNotEqual(view(request, **KWARGS).context_data["target_token"], token)

            for data in ({"target_token": token}, {}):
                with self.subTest(data=data):
                    request = self.factory.post(EDIT_URL, data)
                    request.user = user
                    response = view(request, **KWARGS)
                    self.assertRedirects(response, "/rosetta/files/project/", fetch_redirect_response=False)
                    error.assert_called_with(request, TRANSLATION_EDIT_TARGET_CHANGED)

            save.assert_not_called()
        for catalog in (self.po_path, earlier_catalog):
            self.assertEqual(list(catalog.parent.iterdir()), [catalog])
            self.assertEqual(catalog.read_text(encoding="utf-8"), CATALOG_TEXT)
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)
        self.assertFalse((earlier_locale / CATALOG_REVISION_FILENAME).exists())

    def _compile_catalog(self):
        """Přeloží výchozí katalog, aby Rosetta upravovala již používaný překlad."""
        binary = self.po_path.with_suffix(".mo")
        polib.pofile(str(self.po_path)).save_as_mofile(binary)
        return binary

    def _submit_edit(self, *translations, fuzzy=False):
        """
        Odešle úpravu přes stejná pole, která Rosetta zobrazí překladateli.

        :param translations: Texty jediného hesla, v pořadí jeho tvarů.
        :param fuzzy: Označit heslo k revizi.
        :return: Dvojice požadavku a odpovědi na odeslaný formulář.
        """
        user = mock.Mock(is_authenticated=True, first_name="Test", last_name="Translator", email="test@example.test")
        view = TranslationFormWithBackupView.as_view()
        with mock.patch(ACCESS, return_value=lambda u: True):
            request = self.factory.get(EDIT_URL)
            request.user = user
            page = view(request, **KWARGS)
            fields = re.findall(r'name="(m_[0-9a-f]{32}(?:_[0-9]+)?)"', page.render().content.decode())
            self.assertEqual(len(fields), len(translations))

            data = {"target_token": page.context_data["target_token"], **dict(zip(fields, translations, strict=True))}
            if fuzzy:
                data[f"f_{fields[0].split('_')[1]}"] = "on"
            request = self.factory.post(EDIT_URL, data)
            request.user = user
            return request, view(request, **KWARGS)

    def test_edit_publishes_revision_after_compiling_catalog(self):
        """Uložení skutečným formulářem Rosetty zveřejní revizi nového binárního katalogu."""
        binary = self._compile_catalog()
        _request, response = self._submit_edit("Upravený")

        self.assertEqual(response.status_code, 302)
        with binary.open("rb") as catalog:
            self.assertEqual(gettext.GNUTranslations(catalog).gettext("key"), "Upravený")
        self.assertNotEqual(self.revision_path.read_bytes(), self.original_revision)

    @override_settings(ROSETTA_MESSAGES_PER_PAGE=1)
    def test_save_unchanged_translations_and_advance_keeps_current_revision(self):
        """Přechod na další blok zachová revizi i při přepsání záhlaví binárního katalogu."""
        self.po_path.write_text(CATALOG_TEXT + '\nmsgid "next"\nmsgstr "Další"\n', encoding="utf-8")
        binary = self._compile_catalog()
        original_binary = binary.read_bytes()

        _request, response = self._submit_edit("Původní")

        self.assertEqual(response.status_code, 302)
        self.assertIn("page=2", response.url)
        self.assertNotEqual(binary.read_bytes(), original_binary)
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)

    def test_edit_publishes_when_previous_compiled_catalog_is_unavailable(self):
        """Překompilování chybějícího nebo nečitelného binárního katalogu zveřejní revizi."""
        binary = self.po_path.with_suffix(".mo")
        for invalid_content in (None, b"bad"):
            with self.subTest(invalid_content=invalid_content):
                if invalid_content is None:
                    binary.unlink(missing_ok=True)
                else:
                    binary.write_bytes(invalid_content)
                previous_revision = self.revision_path.read_bytes()

                _request, response = self._submit_edit("Původní")

                self.assertEqual(response.status_code, 302)
                with binary.open("rb") as catalog:
                    self.assertEqual(gettext.GNUTranslations(catalog).gettext("key"), "Původní")
                self.assertNotEqual(self.revision_path.read_bytes(), previous_revision)

    def test_unchanged_edit_republishes_after_overlapping_import(self):
        """Rozpracované uložení oznámí svůj výsledný katalog, pokud mezitím proběhl import."""
        binary = self._compile_catalog()
        original_save = polib.POFile.save
        revisions = []

        def save_after_import(catalog, *args, **kwargs):
            """Oznámí import ve chvíli, kdy už Rosetta drží svůj katalog v paměti."""
            self.assertEqual(catalog.find("key").msgstr, "Původní")
            uploaded = SimpleUploadedFile("cs.po", CATALOG_TEXT.replace("Původní", "Importovaný").encode("utf-8"))
            import_translation_catalog(self.po_path, uploaded)
            revisions.append(self.revision_path.read_bytes())
            with binary.open("rb") as source:
                self.assertEqual(gettext.GNUTranslations(source).gettext("key"), "Importovaný")
            return original_save(catalog, *args, **kwargs)

        with mock.patch.object(polib.POFile, "save", save_after_import):
            _request, response = self._submit_edit("Původní")

        self.assertEqual(response.status_code, 302)
        (imported_revision,) = revisions
        self.assertNotEqual(imported_revision, self.original_revision)
        self.assertNotEqual(self.revision_path.read_bytes(), imported_revision)
        with binary.open("rb") as source:
            self.assertEqual(gettext.GNUTranslations(source).gettext("key"), "Původní")

    def test_unchanged_edit_publishes_when_revision_is_unknown(self):
        """I u shodných překladů zveřejní revizi, pokud předchozí záznam není dostupný."""
        self._compile_catalog()
        self.revision_path.unlink()
        _request, response = self._submit_edit("Původní")
        self.assertEqual(response.status_code, 302)
        previous_revision = self.revision_path.read_bytes()
        self.assertNotEqual(previous_revision, self.original_revision)

        with mock.patch("core.translation._read_catalog_revision", side_effect=PermissionError):
            _request, response = self._submit_edit("Původní")

        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(self.revision_path.read_bytes(), previous_revision)

    def test_plural_and_fuzzy_edits_publish_changed_compiled_lookups(self):
        """Změna množného čísla nebo označení hesla k revizi se projeví v binárním katalogu."""
        self.po_path.write_text(
            'msgid ""\nmsgstr ""\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
            'msgctxt "menu"\nmsgid "File"\nmsgid_plural "Files"\n'
            'msgstr[0] "Soubor"\nmsgstr[1] "Soubory"\n',
            encoding="utf-8",
        )
        binary = self._compile_catalog()

        _request, response = self._submit_edit("Soubor", "Přílohy")

        self.assertEqual(response.status_code, 302)
        with binary.open("rb") as catalog:
            self.assertEqual(gettext.GNUTranslations(catalog).npgettext("menu", "File", "Files", 2), "Přílohy")
        plural_revision = self.revision_path.read_bytes()
        self.assertNotEqual(plural_revision, self.original_revision)

        _request, response = self._submit_edit("Soubor", "Přílohy", fuzzy=True)

        self.assertEqual(response.status_code, 302)
        with binary.open("rb") as catalog:
            self.assertEqual(gettext.GNUTranslations(catalog).npgettext("menu", "File", "Files", 2), "Files")
        self.assertNotEqual(self.revision_path.read_bytes(), plural_revision)

    def test_edit_compilation_failure_leaves_previous_revision(self):
        """Rosetta při chybě kompilace neoznámí novou revizi."""
        with (
            mock.patch("polib.POFile.save_as_mofile", side_effect=OSError("compilation failed")),
            mock.patch("core.views.messages.error") as error,
        ):
            _request, response = self._submit_edit("Upravený")

        self.assertEqual(response.status_code, 302)
        error.assert_called_once()
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)

    def test_edit_reports_publication_failure_with_translated_message(self):
        """Uložené katalogy zůstanou na disku, problém zveřejnění dostane vlastní chybové hlášení."""
        with (
            mock.patch("core.views.publish_catalog_revision", side_effect=OSError("revision failed")),
            mock.patch("core.views.messages.error") as error,
            self.assertLogs("core.views", level="ERROR"),
        ):
            request, response = self._submit_edit("Upravený")

        self.assertEqual(response.status_code, 302)
        error.assert_called_once_with(request, TRANSLATION_CATALOG_REVISION_ERROR)
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)
        with self.po_path.with_suffix(".mo").open("rb") as catalog:
            self.assertEqual(gettext.GNUTranslations(catalog).gettext("key"), "Upravený")


class TranslationImportFormTest(SimpleTestCase):
    """Validace velikosti importovaného katalogu."""

    def test_velikost_na_limitu_a_bajt_nad_limitem(self):
        """Formulář přijme přesně 10 MiB a odmítne o bajt větší soubor."""
        data = {"target_token": "catalog"}
        limit = MAX_TRANSLATION_CATALOG_FILE_SIZE_BYTES
        form = TranslationImportForm(data, {"file": SimpleUploadedFile("cs.po", b"a" * limit)}, initial=data)
        self.assertTrue(form.is_valid())

        form = TranslationImportForm(data, {"file": SimpleUploadedFile("cs.po", b"a" * (limit + 1))}, initial=data)
        self.assertTrue(form.has_error("file", "file_too_large"))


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

import gettext as gettext_module
import os
import re
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, PropertyMock, patch

import polib
from celery.signals import task_prerun
from core import translation as catalog_reload
from core.translation import (
    CATALOG_REVISION_FILENAME,
    connect_translation_catalog_signals,
    import_translation_catalog,
    publish_catalog_revision,
    reload_translation_catalogs_if_changed,
)
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import path
from django.utils import translation
from django.utils.translation import trans_real

TEST_KEY = "core.tests.translationReload.key"
FOOTER_AUTOMATIC = "templates.emailFooter.automatic"
FOOTER_SENT_FROM = "templates.emailFooter.sentFrom"


@transaction.non_atomic_requests
def catalog_probe(request):
    """
    Vrátí aktuální překlad z pohledu bez závislosti na databázi.

    :param request: HTTP požadavek s jazykem zvoleným v middleware.
    :return: Odpověď s překladem testovacího hesla.
    """
    return HttpResponse(translation.gettext(TEST_KEY))


urlpatterns = [path("catalog-probe/", catalog_probe)]


class RuntimeCatalogTestMixin:
    """
    Společná příprava testů: dočasné runtime katalogy v ``LOCALE_PATHS`` a čistý stav kontroly.

    Každý test dostane vlastní adresář s katalogy ``cs`` a ``en``, nastavení
    ``TRANSLATION_CATALOG_CHECK_INTERVAL = 0`` a vynulovaný stav kontroly v modulu
    ``core.translation``; po testu se stav i aktivní jazyk vrátí do výchozího stavu.
    """

    check_interval = 0

    def setUp(self):
        """Vytvoří dočasný adresář katalogů a přepíše nastavení překladů pro test."""
        super().setUp()
        self.locale_dir = tempfile.mkdtemp(prefix="amcr-locale-")
        self.addCleanup(shutil.rmtree, self.locale_dir, ignore_errors=True)
        settings_override = override_settings(
            LOCALE_PATHS=[self.locale_dir],
            LANGUAGE_CODE="cs",
            LANGUAGES=[("cs", "Czech"), ("en", "English")],
            TRANSLATION_CATALOG_CHECK_INTERVAL=self.check_interval,
        )
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self._reset_check_state()
        self.addCleanup(self._reset_check_state)
        self.addCleanup(translation.deactivate)

    @staticmethod
    def _reset_check_state():
        """Vynuluje uložené revize a časy kontroly v ``core.translation``."""
        catalog_reload._catalog_state["revision_metadata"] = {}
        catalog_reload._catalog_state["failed_revision_metadata"] = None
        catalog_reload._catalog_state["last_check"] = None
        catalog_reload._catalog_state["failed_at"] = None

    def mo_path(self, language_code):
        """
        Vrátí cestu k testovacímu katalogu ``django.mo`` daného jazyka.

        :param language_code: Kód jazyka (``cs``, ``en``).
        :return: Cesta k souboru v dočasném adresáři.
        """
        return os.path.join(self.locale_dir, language_code, "LC_MESSAGES", "django.mo")

    def build_mo(self, entries, path):
        """
        Zkompiluje katalog s danými hesly do souboru ``path``.

        :param entries: Slovník ``msgid -> msgstr``.
        :param path: Cílová cesta souboru ``.mo``.
        """
        po = polib.POFile()
        po.metadata = {"Content-Type": "text/plain; charset=UTF-8", "Language": "cs"}
        for msgid, msgstr in entries.items():
            po.append(polib.POEntry(msgid=msgid, msgstr=msgstr))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        po.save_as_mofile(path)

    def write_catalog(self, language_code, entries, *, publish=True):
        """
        Přepíše runtime katalog jazyka na místě a posune čas změny souboru.

        Posun času zajišťuje odlišný otisk i na souborových systémech s hrubým rozlišením času.

        :param language_code: Kód jazyka.
        :param entries: Slovník ``msgid -> msgstr``.
        :param publish: Po zápisu katalogu zveřejní novou revizi.
        """
        path = self.mo_path(language_code)
        previous_mtime = os.stat(path).st_mtime_ns if os.path.exists(path) else 0
        self.build_mo(entries, path)
        bumped = max(os.stat(path).st_mtime_ns, previous_mtime + 1_000_000_000)
        os.utime(path, ns=(bumped, bumped))
        if publish:
            publish_catalog_revision(self.locale_dir)

    def write_catalogs(self, cs_entries, en_entries):
        """
        Přepíše runtime katalogy obou jazyků.

        :param cs_entries: Hesla českého katalogu.
        :param en_entries: Hesla anglického katalogu.
        """
        self.write_catalog("cs", cs_entries, publish=False)
        self.write_catalog("en", en_entries, publish=False)
        publish_catalog_revision(self.locale_dir)

    @staticmethod
    def translated(language_code, message_id=TEST_KEY):
        """
        Přeloží ``message_id`` v daném jazyce.

        :param language_code: Kód jazyka.
        :param message_id: Překladové ID.
        :return: Přeložený text.
        """
        with translation.override(language_code):
            return translation.gettext(message_id)

    @staticmethod
    def translation_state():
        """
        Uloží přesné objekty mezipamětí, výchozí překlad a přítomnost aktivního jazyka.

        :return: Pětice stavových hodnot pro kontrolu obnovy po chybě.
        """
        return (
            gettext_module._translations,
            trans_real._translations,
            trans_real._default,
            hasattr(trans_real._active, "value"),
            getattr(trans_real._active, "value", None),
        )

    def assert_translation_state(self, previous):
        """
        Ověří totožnost původních objektů i původní přítomnost aktivního jazyka.

        :param previous: Stav vrácený ``translation_state`` před neúspěšnou kontrolou.
        """
        current = self.translation_state()
        for index in (0, 1, 2, 4):
            self.assertIs(current[index], previous[index])
        self.assertEqual(current[3], previous[3])


class CatalogRevisionPublicationTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Testy zápisu revize na sdílený svazek."""

    def test_publication_atomically_replaces_revision_with_a_fresh_value(self):
        """Nová revize je před nahrazením připravená vedle stále čitelné staré revize."""
        record = Path(self.locale_dir) / CATALOG_REVISION_FILENAME
        publish_catalog_revision(self.locale_dir)
        original = record.read_bytes()
        replace = os.replace

        def verify_replace(source, destination):
            """Ověří umístění a úplnost souborů při změně revize."""
            self.assertEqual(Path(source).parent, record.parent)
            self.assertEqual(destination, record)
            self.assertEqual(record.read_bytes(), original)
            self.assertNotEqual(Path(source).read_bytes(), original)
            replace(source, destination)

        with patch.object(catalog_reload.os, "replace", side_effect=verify_replace) as replace_mock:
            publish_catalog_revision(self.locale_dir)

        replace_mock.assert_called_once()
        self.assertRegex(record.read_bytes(), rb"^[0-9a-f]{32}\n$")
        self.assertNotEqual(record.read_bytes(), original)
        self.assertEqual(list(record.parent.iterdir()), [record])

    def test_failed_publication_leaves_prior_revision_readable(self):
        """Chyba nahrazení zachová původní revizi a odstraní rozpracovaný soubor."""
        record = Path(self.locale_dir) / CATALOG_REVISION_FILENAME
        publish_catalog_revision(self.locale_dir)
        original = record.read_bytes()

        with patch.object(catalog_reload.os, "replace", side_effect=PermissionError("revision")):
            with self.assertRaises(PermissionError):
                publish_catalog_revision(self.locale_dir)

        self.assertEqual(record.read_bytes(), original)
        self.assertEqual(list(record.parent.iterdir()), [record])


class CatalogChangeDetectionTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Testy detekce změn runtime katalogů a omezení četnosti kontrol."""

    def setUp(self):
        """Připraví výchozí katalogy obou jazyků."""
        super().setUp()
        self.write_catalogs({TEST_KEY: "Původní"}, {TEST_KEY: "Original"})

    def test_first_check_in_process_reloads(self):
        """První kontrola v procesu načítá vždy, i když proces katalogy už načetl dříve."""
        self.assertEqual(self.translated("cs"), "Původní")
        self.assertTrue(reload_translation_catalogs_if_changed())

    def test_unchanged_catalogs_are_not_reloaded(self):
        """Beze změny souborů se katalogy znovu nenačítají."""
        self.assertTrue(reload_translation_catalogs_if_changed())
        with patch.object(catalog_reload, "_reload_translation_catalogs") as reload_mock:
            self.assertFalse(reload_translation_catalogs_if_changed())
            self.assertFalse(reload_translation_catalogs_if_changed())
        reload_mock.assert_not_called()

    def test_legacy_volume_loads_lazily_until_first_publication(self):
        """Svazek bez záznamu používá běžné načtení, dokud zapisovatel nezveřejní revizi."""
        (Path(self.locale_dir) / CATALOG_REVISION_FILENAME).unlink()
        with patch.object(catalog_reload, "_catalog_fingerprint") as fingerprint_mock:
            self.assertFalse(reload_translation_catalogs_if_changed())
        fingerprint_mock.assert_not_called()
        self.assertEqual(self.translated("cs"), "Původní")
        self.write_catalog("cs", {TEST_KEY: "Zveřejněný překlad"})
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Zveřejněný překlad")

    def test_multiple_publications_between_checks_load_latest_catalogs(self):
        """Proces po několika publikacích při nejbližším volání převezme poslední katalog."""
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.write_catalog("cs", {TEST_KEY: "První změna"})
        self.write_catalog("cs", {TEST_KEY: "Druhá změna"})
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Druhá změna")

    def test_unannounced_replacement_keeps_adopted_translations(self):
        """Samotný zápis binárního katalogu nespustí načtení za běhu."""
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.write_catalog("cs", {TEST_KEY: "Ruční změna"}, publish=False)
        self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Původní")

    @override_settings(TRANSLATION_CATALOG_CHECK_INTERVAL=60)
    def test_checks_are_throttled(self):
        """Uvnitř intervalu se soubory nekontrolují; po jeho uplynutí se změna převezme."""
        with patch.object(catalog_reload.time, "monotonic", side_effect=[100.0, 110.0, 200.0]):
            self.assertTrue(reload_translation_catalogs_if_changed())
            self.write_catalogs({TEST_KEY: "Nový text"}, {TEST_KEY: "New text"})
            with patch.object(catalog_reload, "_catalog_revision_metadata") as revision_mock:
                self.assertFalse(reload_translation_catalogs_if_changed())
            revision_mock.assert_not_called()
            self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Nový text")

    @override_settings(TRANSLATION_CATALOG_CHECK_INTERVAL=None)
    def test_disabled_check_never_reloads(self):
        """Hodnota ``None`` vypne kontrolu a zachová již načtený katalog."""
        self.assertEqual(self.translated("cs"), "Původní")
        self.write_catalogs({TEST_KEY: "Nový text"}, {TEST_KEY: "New text"})
        with patch.object(catalog_reload, "_catalog_revision_metadata") as revision_mock:
            self.assertFalse(reload_translation_catalogs_if_changed())
        revision_mock.assert_not_called()
        self.assertEqual(self.translated("cs"), "Původní")


class CatalogReloadTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Testy načtení změněných katalogů, odolnosti vůči poškozeným souborům a zachování jazyka."""

    def setUp(self):
        """Připraví výchozí katalogy a proběhne první kontrola, jako by proces už běžel."""
        super().setUp()
        self.write_catalogs({TEST_KEY: "Původní"}, {TEST_KEY: "Original"})
        reload_translation_catalogs_if_changed()
        self.assertEqual(self.translated("cs"), "Původní")

    def test_changed_msgstr_is_adopted_without_restart(self):
        """Úprava hesla na serveru se po kontrole projeví bez restartu procesu."""
        self.write_catalog("cs", {TEST_KEY: "Opravený překlad"})
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Opravený překlad")
        self.assertEqual(self.translated("en"), "Original")

    def test_atomically_replaced_catalog_is_adopted(self):
        """Katalog nahrazený přejmenováním (nasazení, import) se převezme."""
        replacement = self.mo_path("cs") + ".tmp"
        self.build_mo({TEST_KEY: "Nasazený překlad"}, replacement)
        os.replace(replacement, self.mo_path("cs"))
        publish_catalog_revision(self.locale_dir)
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Nasazený překlad")

    def test_truncated_catalog_keeps_previous_catalogs(self):
        """Rozepsaný (zkrácený) katalog nerozbije překlad; platný katalog se převezme později."""
        complete = self.mo_path("cs") + ".complete"
        self.build_mo({TEST_KEY: "Nový text po opravě"}, complete)
        with open(complete, "rb") as source:
            truncated_content = source.read()[:40]
        with open(self.mo_path("cs"), "wb") as target:
            target.write(truncated_content)
        publish_catalog_revision(self.locale_dir)

        with self.assertLogs("core.translation", level="WARNING") as captured:
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertIn("core.translation.reload_catalogs.failed", captured.output[0])
        self.assertEqual(self.translated("cs"), "Původní")
        self.assertEqual(self.translated("en"), "Original")

        os.replace(complete, self.mo_path("cs"))
        publish_catalog_revision(self.locale_dir)
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Nový text po opravě")

    def test_missing_catalog_keeps_previous_catalogs(self):
        """Chybějící katalog nevrátí surové klíče; proces ponechá dříve načtené katalogy."""
        os.remove(self.mo_path("cs"))
        publish_catalog_revision(self.locale_dir)
        with self.assertLogs("core.translation", level="WARNING") as captured:
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertIn("core.translation.reload_catalogs.missing", captured.output[0])
        self.assertEqual(self.translated("cs"), "Původní")
        self.assertEqual(self.translated("en"), "Original")

    def test_missing_english_catalog_keeps_application_translations(self):
        """Chybějící anglický katalog nepřepne proces na katalogy bez aplikačních překladů."""
        os.remove(self.mo_path("en"))
        publish_catalog_revision(self.locale_dir)
        with self.assertLogs("core.translation", level="WARNING"):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("en"), "Original")
        self.assertEqual(self.translated("cs"), "Původní")

    def test_english_catalog_disappearing_during_build_is_rejected(self):
        """Zmizení anglického katalogu až při sestavení odmítne fallback a zachová původní překlady."""
        self.write_catalog("cs", {TEST_KEY: "Nový překlad"})
        previous = self.translation_state()
        adopted = catalog_reload._catalog_state["revision_metadata"]
        original_translation = trans_real.translation

        def remove_english_catalog(language_code):
            """
            Odebere očekávaný anglický soubor před jeho načtením knihovnou Django.

            :param language_code: Kód jazyka právě sestavovaného katalogu.
            :return: Překladový objekt vytvořený knihovnou Django.
            """
            if language_code == "en":
                os.remove(self.mo_path("en"))
            return original_translation(language_code)

        with (
            patch.object(trans_real, "translation", side_effect=remove_english_catalog),
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assert_translation_state(previous)
        self.assertEqual(catalog_reload._catalog_state["revision_metadata"], adopted)
        self.assertEqual(self.translated("en"), "Original")
        self.write_catalog("en", {TEST_KEY: "Restored translation"})
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("en"), "Restored translation")

    def test_catalog_changed_during_build_is_retried_when_stable(self):
        """Změněný kandidát se odmítne a stabilní verze se převezme při následující kontrole."""
        self.write_catalog("cs", {TEST_KEY: "První změna"})
        previous = self.translation_state()
        before_build = catalog_reload._catalog_revision_metadata()
        original_translation = trans_real.translation

        def rewrite_after_loading(language_code):
            """
            Změní český soubor až po sestavení jeho překladového objektu.

            :param language_code: Kód právě sestavovaného jazyka.
            :return: Překladový objekt načtený před změnou souboru.
            """
            result = original_translation(language_code)
            if language_code == "cs":
                self.write_catalog("cs", {TEST_KEY: "Stabilní překlad"})
            return result

        with (
            patch.object(trans_real, "translation", side_effect=rewrite_after_loading),
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assert_translation_state(previous)
        self.assertEqual(catalog_reload._catalog_state["failed_revision_metadata"], before_build)
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Stabilní překlad")

    def test_revision_changed_during_build_is_rejected(self):
        """I změna samotné revize během sestavení ponechá původní překlady do další kontroly."""
        self.write_catalog("cs", {TEST_KEY: "Nový překlad"})
        previous = self.translation_state()
        original_translation = trans_real.translation

        def reannounce_after_loading(language_code):
            """Při načítání zveřejní další revizi stejných katalogů."""
            result = original_translation(language_code)
            if language_code == "cs":
                publish_catalog_revision(self.locale_dir)
            return result

        with (
            patch.object(trans_real, "translation", side_effect=reannounce_after_loading),
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assert_translation_state(previous)
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Nový překlad")

    def test_missing_revision_after_adoption_keeps_previous_catalogs(self):
        """Chybějící záznam po úspěšném převzetí zachová poslední platné katalogy."""
        (Path(self.locale_dir) / CATALOG_REVISION_FILENAME).unlink()
        with self.assertLogs("core.translation", level="WARNING") as captured:
            self.assertFalse(reload_translation_catalogs_if_changed())
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(len(captured.records), 1)
        self.assertEqual(self.translated("cs"), "Původní")

    def test_restored_catalog_is_adopted_after_missing(self):
        """Katalog obnovený po výpadku se při další kontrole převezme."""
        os.remove(self.mo_path("cs"))
        publish_catalog_revision(self.locale_dir)
        with self.assertLogs("core.translation", level="WARNING"):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.write_catalog("cs", {TEST_KEY: "Obnovený překlad"})
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Obnovený překlad")

    def test_persistent_corrupt_catalog_is_not_retried_immediately(self):
        """Nezměněný poškozený katalog se před uplynutím prodlevy znovu nesestavuje ani neloguje."""
        with open(self.mo_path("cs"), "wb") as target:
            target.write(b"\x00" * 10)
        publish_catalog_revision(self.locale_dir)
        with (
            patch.object(
                catalog_reload, "_reload_translation_catalogs", wraps=catalog_reload._reload_translation_catalogs
            ) as reload_spy,
            self.assertLogs("core.translation", level="WARNING") as captured,
        ):
            for _attempt in range(3):
                self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(reload_spy.call_count, 1)
        self.assertEqual(len(captured.records), 1)
        self.assertEqual(self.translated("cs"), "Původní")

    def test_persistent_missing_catalog_is_not_retried_immediately(self):
        """Chybějící katalog před uplynutím prodlevy nespouští sestavení ani opakované varování."""
        os.remove(self.mo_path("cs"))
        publish_catalog_revision(self.locale_dir)
        with (
            patch.object(
                catalog_reload, "_reload_translation_catalogs", wraps=catalog_reload._reload_translation_catalogs
            ) as reload_spy,
            self.assertLogs("core.translation", level="WARNING") as captured,
        ):
            for _attempt in range(3):
                self.assertFalse(reload_translation_catalogs_if_changed())
        reload_spy.assert_not_called()
        self.assertEqual(len(captured.records), 1)

    def test_active_language_is_preserved_across_reload(self):
        """Aktivní angličtina zůstane aktivní a ukazuje na nově načtený katalog."""
        self.write_catalogs({TEST_KEY: "Opravený překlad"}, {TEST_KEY: "Corrected translation"})
        translation.activate("en")
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(translation.get_language(), "en")
        self.assertEqual(translation.gettext(TEST_KEY), "Corrected translation")

    def test_unexpected_fingerprint_error_keeps_state_and_warns_once(self):
        """Neočekávaná chyba kontroly neunikne volajícímu, nemění překlady a opakovaně nevaruje."""
        previous = self.translation_state()
        adopted = catalog_reload._catalog_state["revision_metadata"]
        with (
            patch.object(catalog_reload, "_catalog_revision_metadata", side_effect=ValueError("revision check failed")),
            self.assertLogs("core.translation", level="WARNING") as captured,
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(len(captured.records), 1)
        self.assert_translation_state(previous)
        self.assertEqual(catalog_reload._catalog_state["revision_metadata"], adopted)

    def test_failed_reactivation_restores_caches_default_and_active_object(self):
        """Chyba po změně aktivního objektu obnoví přesně oba cache, výchozí katalog i původní jazyk."""
        translation.activate("en")
        translation.gettext(TEST_KEY)
        previous = self.translation_state()
        adopted = catalog_reload._catalog_state["revision_metadata"]
        self.write_catalogs({TEST_KEY: "Nový překlad"}, {TEST_KEY: "New translation"})

        def failing_activate(language_code):
            """
            Změní aktivní překlad na nový objekt a pak vyvolá chybu dokončení.

            :param language_code: Jazyk aktivovaný při novém načtení.
            """
            trans_real._active.value = trans_real._translations[language_code]
            raise RuntimeError("activation failed")

        with (
            patch.object(catalog_reload.django_translation, "activate", side_effect=failing_activate) as activate_mock,
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        activate_mock.assert_called_once_with("en")
        self.assert_translation_state(previous)
        self.assertEqual(catalog_reload._catalog_state["revision_metadata"], adopted)
        self.assertEqual(translation.gettext(TEST_KEY), "Original")

    def test_finishing_failure_restores_absent_active_language(self):
        """Chyba při dokončení obnoví i původní nepřítomnost aktivního jazyka a výchozí katalog."""
        translation.deactivate()
        previous = self.translation_state()
        self.assertFalse(previous[3])
        self.write_catalog("cs", {TEST_KEY: "Nový překlad"})
        with (
            patch.object(catalog_reload.logger, "info", side_effect=RuntimeError("finishing failed")),
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.assert_translation_state(previous)


class CatalogFailureRetryTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Testy pevné prodlevy neúspěšných stavů pomocí monotónního času bez čekání."""

    def setUp(self):
        """Načte platné katalogy s podvrženým monotónním časem 100 sekund."""
        super().setUp()
        clock_patch = patch.object(catalog_reload.time, "monotonic", return_value=100.0)
        self.clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.write_catalogs({TEST_KEY: "Původní"}, {TEST_KEY: "Original"})
        self.assertTrue(reload_translation_catalogs_if_changed())

    def test_transient_read_failure_recovers_with_unchanged_metadata(self):
        """Přechodná chyba čtení se opraví bez dalšího zápisu po pevné prodlevě 300 sekund."""
        self.write_catalog("cs", {TEST_KEY: "Obnovený překlad"})
        fingerprint = catalog_reload._catalog_fingerprint()
        with (
            patch.object(trans_real, "translation", side_effect=OSError("temporary read failure")),
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.clock.return_value = 399.0
        self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Původní")
        self.clock.return_value = 400.0
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(catalog_reload._catalog_fingerprint(), fingerprint)
        self.assertEqual(self.translated("cs"), "Obnovený překlad")
        self.assertIsNone(catalog_reload._catalog_state["failed_revision_metadata"])
        self.assertIsNone(catalog_reload._catalog_state["failed_at"])

    def test_persistent_corruption_retries_quietly_once_per_cooldown(self):
        """Trvale chybný katalog se zkouší po 300 sekundách a varuje jen při prvním selhání."""
        with open(self.mo_path("cs"), "wb") as target:
            target.write(b"\x00" * 10)
        publish_catalog_revision(self.locale_dir)
        with (
            patch.object(
                catalog_reload, "_reload_translation_catalogs", wraps=catalog_reload._reload_translation_catalogs
            ) as reload_spy,
            patch.object(catalog_reload.logger, "warning") as warning_mock,
        ):
            for now in (100.0, 101.0, 399.0, 400.0, 401.0, 699.0, 700.0):
                self.clock.return_value = now
                self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(reload_spy.call_count, 3)
        warning_mock.assert_called_once()
        self.assertEqual(catalog_reload._catalog_state["failed_at"], 700.0)
        self.assertEqual(self.translated("cs"), "Původní")

    def test_changed_revision_bypasses_cooldown(self):
        """Nová revize opraví předchozí selhání při další kontrole bez čekání na prodlevu."""
        with open(self.mo_path("cs"), "wb") as target:
            target.write(b"\x00" * 10)
        publish_catalog_revision(self.locale_dir)
        with self.assertLogs("core.translation", level="WARNING"):
            self.assertFalse(reload_translation_catalogs_if_changed())
        self.write_catalog("cs", {TEST_KEY: "Opravený překlad"})
        self.clock.return_value = 101.0
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Opravený překlad")
        self.assertIsNone(catalog_reload._catalog_state["failed_revision_metadata"])
        self.assertIsNone(catalog_reload._catalog_state["failed_at"])

    def test_failed_catalog_metadata_read_uses_same_quiet_cooldown(self):
        """Chyba čtení metadat katalogů má pevnou prodlevu i potlačení opakovaných varování."""
        publish_catalog_revision(self.locale_dir)
        with (
            patch.object(
                catalog_reload, "_catalog_fingerprint", side_effect=ValueError("fingerprint failed")
            ) as fp_mock,
            patch.object(catalog_reload.logger, "warning") as warning_mock,
        ):
            for now in (100.0, 101.0, 399.0, 400.0):
                self.clock.return_value = now
                self.assertFalse(reload_translation_catalogs_if_changed())
        self.assertEqual(fp_mock.call_count, 2)
        warning_mock.assert_called_once()
        self.write_catalog("cs", {TEST_KEY: "Obnovený překlad"})
        self.clock.return_value = 700.0
        self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Obnovený překlad")

    @override_settings(TRANSLATION_CATALOG_CHECK_INTERVAL=60)
    def test_revision_record_metadata_error_keeps_new_revision_eligible(self):
        """Při nečitelné revizi ponechá překlady a novou revizi převezme hned po obnovení čtení."""
        self.write_catalog("cs", {TEST_KEY: "Opravený překlad"})
        with (
            patch.object(catalog_reload, "_catalog_revision_metadata", side_effect=PermissionError) as metadata,
            patch.object(catalog_reload, "_catalog_fingerprint") as fingerprint,
            patch.object(catalog_reload.logger, "warning") as warning,
        ):
            for now in (100.0, 160.0):
                self.clock.return_value = now
                self.assertFalse(reload_translation_catalogs_if_changed(throttle=False))
                self.assertEqual(self.translated("cs"), "Původní")
            self.assertEqual(metadata.call_count, 2)
            fingerprint.assert_not_called()
            warning.assert_called_once()

        self.clock.return_value = 161.0
        self.assertTrue(reload_translation_catalogs_if_changed(throttle=False))
        self.assertEqual(self.translated("cs"), "Opravený překlad")

    @override_settings(TRANSLATION_CATALOG_CHECK_INTERVAL=60)
    def test_normal_check_interval_can_delay_retry_after_cooldown(self):
        """I způsobilý opakovaný pokus v Celery čeká na běžný interval kontroly před úlohou."""
        self.clock.return_value = 160.0
        self.write_catalog("cs", {TEST_KEY: "Obnovený překlad"})
        with (
            patch.object(trans_real, "translation", side_effect=OSError("temporary read failure")),
            self.assertLogs("core.translation", level="WARNING"),
        ):
            self.assertFalse(reload_translation_catalogs_if_changed())
        with patch.object(
            catalog_reload, "_reload_translation_catalogs", wraps=catalog_reload._reload_translation_catalogs
        ) as reload_spy:
            for now in (459.0, 460.0):
                self.clock.return_value = now
                self.assertFalse(reload_translation_catalogs_if_changed())
            reload_spy.assert_not_called()
            self.clock.return_value = 519.0
            self.assertTrue(reload_translation_catalogs_if_changed())
        self.assertEqual(self.translated("cs"), "Obnovený překlad")

    def test_missing_catalog_is_rechecked_quietly_after_cooldown(self):
        """Chybějící soubor se po prodlevě znovu ověří bez sestavení a opakovaného varování."""
        os.remove(self.mo_path("en"))
        publish_catalog_revision(self.locale_dir)
        with (
            patch.object(catalog_reload, "_reload_translation_catalogs") as reload_mock,
            patch.object(catalog_reload.logger, "warning") as warning_mock,
        ):
            for now in (100.0, 399.0, 400.0):
                self.clock.return_value = now
                self.assertFalse(reload_translation_catalogs_if_changed())
        reload_mock.assert_not_called()
        warning_mock.assert_called_once()
        self.assertEqual(catalog_reload._catalog_state["failed_at"], 400.0)
        self.assertEqual(self.translated("en"), "Original")

    def test_unchanged_successful_catalog_is_not_periodically_reloaded(self):
        """Prodleva opakovaných pokusů nikdy nespouští načtení nezměněného úspěšného katalogu."""
        with patch.object(catalog_reload, "_reload_translation_catalogs") as reload_mock:
            for now in (100.0, 400.0, 1000.0):
                self.clock.return_value = now
                self.assertFalse(reload_translation_catalogs_if_changed())
        reload_mock.assert_not_called()


class DjangoTranslationInternalsTest(SimpleTestCase):
    """Hlídá interní mezipaměti Djanga a Pythonu, které ``core.translation`` při načtení vyměňuje."""

    def test_internals_used_for_reload_exist(self):
        """Při upgradu Djanga nebo Pythonu selže tento test dřív než produkce."""
        self.assertIsInstance(trans_real._translations, dict)
        self.assertTrue(hasattr(trans_real, "_default"))
        self.assertTrue(hasattr(trans_real, "_active"))
        self.assertTrue(callable(trans_real.translation))
        self.assertTrue(callable(trans_real.to_locale))
        self.assertIsInstance(gettext_module._translations, dict)


@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"])
class WebCatalogRequestTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Ověří, že webový požadavek používá aktuálně načtené katalogy."""

    def test_requests_keep_selected_language_without_checking_a_new_revision(self):
        """Volba jazyka z cookie nevolá kontrolu nové revize, ani když čeká na převzetí."""
        self.write_catalogs({TEST_KEY: "Původní"}, {TEST_KEY: "Original"})
        self.assertTrue(reload_translation_catalogs_if_changed(throttle=False))
        self.write_catalogs({TEST_KEY: "Opravený překlad"}, {TEST_KEY: "Corrected translation"})

        with (
            patch("core.middleware.RedisConnector.get_connection_decode"),
            patch("core.log_middleware._get_anonymous", return_value="anonymous"),
            patch.object(catalog_reload, "reload_translation_catalogs_if_changed") as reload_spy,
            patch.object(catalog_reload, "_catalog_revision_metadata") as metadata_spy,
            patch.object(catalog_reload, "_catalog_lock") as lock_spy,
        ):
            for language_code, text in (("cs", "Původní"), ("en", "Original")):
                with self.subTest(language=language_code):
                    self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = language_code
                    response = self.client.get("/catalog-probe/", secure=True)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["Content-Language"], language_code)
                    self.assertEqual(response.content.decode(), text)

        reload_spy.assert_not_called()
        metadata_spy.assert_not_called()
        self.assertEqual(lock_spy.mock_calls, [])


class CeleryTaskPrerunReloadTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Testy kontroly katalogů před spuštěním úlohy Celery."""

    def test_receiver_is_connected_on_startup(self):
        """``CoreConfig.ready()`` připojí kontrolu katalogů na signál ``task_prerun``."""
        dispatch_uid = "core.translation.reload_translation_catalogs_on_task_prerun"
        self.assertTrue(any(lookup_key[0] == dispatch_uid for lookup_key, _receiver in task_prerun.receivers))

    def test_task_prerun_adopts_changed_catalog(self):
        """Úloha spuštěná po úpravě katalogu překládá podle nového katalogu."""
        connect_translation_catalog_signals()
        self.write_catalogs({TEST_KEY: "Původní"}, {TEST_KEY: "Original"})
        task_prerun.send(sender=None, task_id="test", task=None, args=(), kwargs={})
        self.assertEqual(self.translated("cs"), "Původní")

        self.write_catalog("cs", {TEST_KEY: "Opravený překlad"})
        task_prerun.send(sender=None, task_id="test", task=None, args=(), kwargs={})
        self.assertEqual(self.translated("cs"), "Opravený překlad")


@override_settings(SITE_URL="https://amcr.example.test")
class NotificationEmailFooterReloadTest(RuntimeCatalogTestMixin, SimpleTestCase):
    """Regresní test ARUP-CAS/aiscr-webamcr#4362: patička e-mailu po změně katalogu v běžícím procesu."""

    context = {"ident_cely": "C-202304651", "katastr": "Krásná Hora nad Vltavou", "title": "AMČR"}

    def render_email(self):
        """
        Vykreslí notifikační e-mail E-NZ-01.

        :return: HTML e-mailu.
        """
        return render_to_string("emails/E-NZ-01.html", self.context)

    def test_both_footers_translated_after_catalog_change(self):
        """
        Katalog načtený před změnou (stav po nasazení) neponechá v patičce surové klíče.

        Proces nejdřív vykreslí e-mail se starými katalogy bez hesel patičky, pak se katalogy
        změní (nasazení nebo úprava na serveru) a další e-mail po kontrole musí mít obě
        patičky přeložené.
        """
        self.write_catalogs({TEST_KEY: "Původní"}, {TEST_KEY: "Original"})
        task_prerun.send(sender=None, task_id="test", task=None, args=(), kwargs={})
        self.assertIn(FOOTER_AUTOMATIC, self.render_email())

        self.write_catalogs(
            {FOOTER_AUTOMATIC: "Automatická zpráva AMČR.", FOOTER_SENT_FROM: "Odesláno z"},
            {FOOTER_AUTOMATIC: "Automatic AMCR message.", FOOTER_SENT_FROM: "Sent from"},
        )
        task_prerun.send(sender=None, task_id="test", task=None, args=(), kwargs={})
        html = self.render_email()

        self.assertNotIn(FOOTER_AUTOMATIC, html)
        self.assertNotIn(FOOTER_SENT_FROM, html)
        self.assertIn("Automatická zpráva AMČR.", html)
        self.assertIn("Odesláno z:", html)
        self.assertIn("Automatic AMCR message.", html)
        self.assertIn("Sent from:", html)


class CatalogImportTestMixin:
    """Společné katalogy a kontroly pro oddělené testy importní funkce a pohledu."""

    OLD_PO = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\n"\n\nmsgid "{key}"\nmsgstr "Původní"\n'
    NEW_PO = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\n"\n\nmsgid "{key}"\nmsgstr "Importovaný"\n'

    def setUp(self):
        """Vytvoří dočasný adresář ``cs/LC_MESSAGES`` s původním ``django.po`` a ``django.mo``."""
        super().setUp()
        locale_dir = tempfile.mkdtemp(prefix="amcr-import-")
        self.addCleanup(shutil.rmtree, locale_dir, ignore_errors=True)
        self.locale_dir = locale_dir
        self.catalog_dir = os.path.join(locale_dir, "cs", "LC_MESSAGES")
        os.makedirs(self.catalog_dir)
        self.po_path = os.path.join(self.catalog_dir, "django.po")
        self.mo_path = os.path.join(self.catalog_dir, "django.mo")
        old_po = self.OLD_PO.format(key=TEST_KEY)
        with open(self.po_path, "w", encoding="utf-8") as target:
            target.write(old_po)
        polib.pofile(old_po).save_as_mofile(self.mo_path)
        self.new_po = self.NEW_PO.format(key=TEST_KEY)

    def uploaded(self):
        """
        Vrátí nahraný soubor s novým katalogem.

        :return: ``SimpleUploadedFile`` s obsahem ``NEW_PO``.
        """
        return SimpleUploadedFile("django.po", self.new_po.encode("utf-8"))

    def temporary_files(self):
        """
        Vrátí dočasné soubory, které po náhradě nesmí v adresáři katalogu zůstat.

        :return: Seznam názvů souborů začínajících tečkou nebo končících ``.tmp``.
        """
        return [name for name in os.listdir(self.catalog_dir) if name.startswith(".") or name.endswith(".tmp")]

    def mo_text(self):
        """
        Přeloží ``TEST_KEY`` přímo z aktuálního ``django.mo``.

        :return: Přeložený text.
        """
        with open(self.mo_path, "rb") as source:
            return gettext_module.GNUTranslations(source).gettext(TEST_KEY)

    def backup_files(self):
        """
        Vrátí zálohy katalogu v adresáři katalogu.

        :return: Seznam názvů souborů odpovídajících ``django_backup_<čas>.po``.
        """
        return [name for name in os.listdir(self.catalog_dir) if re.fullmatch(r"django_backup_\d{20}\.po", name)]

    def assert_catalog_unchanged(self):
        """Ověří, že ``.po`` i ``.mo`` drží původní obsah, nevznikla záloha a nezůstal dočasný soubor."""
        with open(self.po_path, encoding="utf-8") as source:
            self.assertIn('msgstr "Původní"', source.read())
        self.assertEqual(self.mo_text(), "Původní")
        self.assertEqual(self.backup_files(), [])
        self.assertEqual(self.temporary_files(), [])


class AtomicCatalogImportTest(CatalogImportTestMixin, SimpleTestCase):
    """Testy produkční importní funkce bez dědění testovacích metod do testů pohledu."""

    def setUp(self):
        """Připraví původní revizi pro porovnání po úspěchu nebo chybě importu."""
        super().setUp()
        self.revision_path = Path(self.locale_dir) / CATALOG_REVISION_FILENAME
        publish_catalog_revision(self.locale_dir)
        self.original_revision = self.revision_path.read_bytes()

    def test_import_replaces_po_and_mo_and_keeps_backup(self):
        """Import nahradí ``.po`` i ``.mo``, původní ``.po`` uloží do zálohy a nenechá dočasné soubory."""
        original_mode = os.stat(self.mo_path).st_mode
        backup_path = import_translation_catalog(self.po_path, self.uploaded())

        with open(self.po_path, encoding="utf-8") as source:
            self.assertEqual(source.read(), self.new_po)
        self.assertEqual(self.mo_text(), "Importovaný")
        self.assertRegex(os.path.basename(backup_path), r"^django_backup_\d{20}\.po$")
        with open(backup_path, encoding="utf-8") as source:
            self.assertIn('msgstr "Původní"', source.read())
        self.assertEqual(self.temporary_files(), [])
        self.assertEqual(os.stat(self.mo_path).st_mode, original_mode)
        self.assertNotEqual(self.revision_path.read_bytes(), self.original_revision)

    def test_importing_a_backup_publishes_a_new_revision(self):
        """Import uložené zálohy obnoví původní překlad a zveřejní další revizi."""
        backup = Path(import_translation_catalog(self.po_path, self.uploaded()))
        imported_revision = self.revision_path.read_bytes()

        import_translation_catalog(self.po_path, SimpleUploadedFile(backup.name, backup.read_bytes()))

        self.assertEqual(self.mo_text(), "Původní")
        self.assertNotEqual(self.revision_path.read_bytes(), imported_revision)

    def test_imports_in_same_second_keep_both_backups(self):
        """Dva importy v téže sekundě vytvoří dvě různé zálohy; druhá nepřepíše tu dřívější."""
        instants = [datetime(2026, 11, 28, 14, 30, 50, 123456), datetime(2026, 11, 28, 14, 30, 50, 654321)]
        second_po = self.new_po.replace("Importovaný", "Druhý import")
        with patch.object(catalog_reload, "datetime") as datetime_mock:
            datetime_mock.now.side_effect = instants
            first_backup = import_translation_catalog(self.po_path, self.uploaded())
            second_backup = import_translation_catalog(
                self.po_path, SimpleUploadedFile("django.po", second_po.encode("utf-8"))
            )

        self.assertNotEqual(first_backup, second_backup)
        self.assertEqual(
            sorted(self.backup_files()), sorted([os.path.basename(first_backup), os.path.basename(second_backup)])
        )
        with open(first_backup, encoding="utf-8") as source:
            self.assertIn('msgstr "Původní"', source.read())
        with open(second_backup, encoding="utf-8") as source:
            self.assertEqual(source.read(), self.new_po)
        self.assertEqual(self.mo_text(), "Druhý import")

    def test_backup_mtime_reflects_import_not_source_age(self):
        """Záloha starého katalogu dostane aktuální čas a při startu se neposoudí jako stará."""
        now = time.time()
        old_time = now - 400 * 24 * 60 * 60
        os.utime(self.po_path, (old_time, old_time))

        backup_path = import_translation_catalog(self.po_path, self.uploaded())

        self.assertGreater(os.path.getmtime(backup_path), now - 60)
        with open(backup_path, encoding="utf-8") as source:
            self.assertIn('msgstr "Původní"', source.read())

    def test_upload_is_written_once(self):
        """Nahraný soubor se při importu čte a zapisuje jen jednou."""
        uploaded = self.uploaded()
        with patch.object(uploaded, "chunks", wraps=uploaded.chunks) as chunks_spy:
            import_translation_catalog(self.po_path, uploaded)
        self.assertEqual(chunks_spy.call_count, 1)
        self.assertEqual(self.mo_text(), "Importovaný")

    def test_unparsable_upload_leaves_catalog_unchanged(self):
        """Soubor, který polib nenačte, katalog ani seznam záloh nezmění a nenechá dočasné soubory."""
        broken = SimpleUploadedFile("django.po", b'msgid "x"\nthis is not a po line\n' + b"#" * 1000)
        with self.assertRaises(Exception):
            import_translation_catalog(self.po_path, broken)
        self.assert_catalog_unchanged()

    def test_failed_mo_compilation_leaves_catalog_unchanged(self):
        """Selhání kompilace ``.mo`` ponechá ``.po``, ``.mo`` i seznam záloh beze změny."""
        with (
            patch.object(polib.POFile, "save_as_mofile", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            import_translation_catalog(self.po_path, self.uploaded())
        self.assert_catalog_unchanged()
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)

    def test_failed_write_keeps_target_and_removes_temporary_file(self):
        """Výpadek uploadu po první části ponechá katalogy i zálohy beze změny a smaže dočasný soubor."""

        def failing_chunks():
            """
            Poskytne část uploadu a vyvolá chybu při čtení další části.

            :return: Iterátor částí nahraného souboru.
            """
            yield b"partial upload"
            raise OSError("upload interrupted")

        uploaded = self.uploaded()
        with patch.object(uploaded, "chunks", side_effect=failing_chunks), self.assertRaises(OSError):
            import_translation_catalog(self.po_path, uploaded)
        self.assert_catalog_unchanged()

    def assert_failed_replacement(self, failed_step):
        """
        Ověří obsah obou katalogů, zálohy a úklid po selhání vybraného přejmenování.

        :param failed_step: Pořadí selhání: ``1`` = záloha, ``2`` = ``.po``, ``3`` = ``.mo``.
        """
        with open(self.po_path, "rb") as source:
            old_po = source.read()
        with open(self.mo_path, "rb") as source:
            old_mo = source.read()
        original_replace = os.replace
        attempts = 0

        def failing_replace(source, target):
            """
            Provede předchozí přejmenování a na zvoleném kroku vyvolá chybu.

            :param source: Dočasný zdrojový soubor.
            :param target: Cílová cesta katalogu nebo zálohy.
            """
            nonlocal attempts
            attempts += 1
            if attempts == failed_step:
                raise OSError("replacement failed")
            original_replace(source, target)

        with patch.object(catalog_reload.os, "replace", side_effect=failing_replace), self.assertRaises(OSError):
            import_translation_catalog(self.po_path, self.uploaded())

        self.assertEqual(attempts, failed_step)
        with open(self.po_path, "rb") as source:
            self.assertEqual(source.read(), self.new_po.encode("utf-8") if failed_step == 3 else old_po)
        with open(self.mo_path, "rb") as source:
            self.assertEqual(source.read(), old_mo)
        backups = self.backup_files()
        self.assertEqual(len(backups), int(failed_step > 1))
        if backups:
            with open(os.path.join(self.catalog_dir, backups[0]), "rb") as source:
                self.assertEqual(source.read(), old_po)
        self.assertEqual(self.temporary_files(), [])
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)

    def test_failed_backup_replacement_keeps_all_targets_unchanged(self):
        """Selhání publikace zálohy ponechá katalogy i seznam záloh beze změny."""
        self.assert_failed_replacement(1)

    def test_failed_po_replacement_keeps_published_backup(self):
        """Selhání náhrady ``.po`` ponechá původní katalogy a již publikovanou zálohu."""
        self.assert_failed_replacement(2)

    def test_failed_mo_replacement_leaves_new_po_and_old_mo(self):
        """Selhání poslední náhrady ponechá nové ``.po``, původní ``.mo`` a zálohu původního ``.po``."""
        self.assert_failed_replacement(3)

    def test_revision_failure_occurs_after_catalog_replacement(self):
        """Chyba zveřejnění revize se předá volajícímu po nahrazení katalogů."""
        with (
            patch.object(catalog_reload, "publish_catalog_revision", side_effect=OSError("revision failed")),
            self.assertRaisesRegex(catalog_reload.CatalogRevisionPublicationError, "revision failed"),
        ):
            import_translation_catalog(self.po_path, self.uploaded())
        self.assertEqual(self.mo_text(), "Importovaný")
        self.assertEqual(self.revision_path.read_bytes(), self.original_revision)


class TranslationImportViewTest(CatalogImportTestMixin, SimpleTestCase):
    """Test pohledu ``TranslationImportView``: atomický import a zachování seznamu záloh."""

    def setUp(self):
        """Pro přímé volání pohledu nastaví runtime adresář a povolený jazyk."""
        from core.views import TranslationImportView

        super().setUp()
        self.enterContext(override_settings(LOCALE_PATHS=[self.locale_dir]))
        self.enterContext(
            patch.object(TranslationImportView, "language_id", new_callable=PropertyMock, return_value="cs")
        )

    def test_view_import_keeps_backup_listed(self):
        """Po importu přes pohled drží soubory nový obsah a záloha je v seznamu katalogů se zálohami."""
        from core.utils import find_pos_with_backup
        from core.views import TranslationImportView

        view = TranslationImportView()
        view.request = RequestFactory().post("/")
        view.kwargs = {"po_filter": "project", "lang_id": "cs", "idx": "0"}
        form = MagicMock(cleaned_data={"file": self.uploaded()})
        with (
            patch.object(TranslationImportView, "po_file_path", new_callable=PropertyMock, return_value=self.po_path),
            patch("core.views.messages") as messages_mock,
            patch("core.views.reverse", return_value="/translations/"),
        ):
            response = view.form_valid(form)

        self.assertEqual(response.status_code, 302)
        messages_mock.add_message.assert_called_once()
        with open(self.po_path, encoding="utf-8") as source:
            self.assertEqual(source.read(), self.new_po)
        self.assertEqual(self.mo_text(), "Importovaný")
        self.assertEqual(self.temporary_files(), [])
        with override_settings(LOCALE_PATHS=[self.locale_dir]):
            listed = find_pos_with_backup("cs", project_apps=False, django_apps=False, third_party_apps=False)
        backups = [path for path in listed if re.search(r"django_backup_\d{20}\.po$", path)]
        self.assertEqual(len(backups), 1)

    def call_view(self, uploaded, po_file_path_mock):
        """
        Zavolá ``TranslationImportView.form_valid`` s nahraným souborem a podvrženou cestou katalogu.

        :param uploaded: Nahraný soubor předaný ve ``cleaned_data``.
        :param po_file_path_mock: ``PropertyMock`` nahrazující vlastnost ``po_file_path``.
        :return: Dvojice ``(odpověď, mock modulu messages)``.
        """
        from core.views import TranslationImportView

        view = TranslationImportView()
        view.request = RequestFactory().post("/")
        view.kwargs = {"po_filter": "project", "lang_id": "cs", "idx": "0"}
        form = MagicMock(cleaned_data={"file": uploaded})
        with (
            patch.object(TranslationImportView, "po_file_path", po_file_path_mock),
            patch("core.views.messages") as messages_mock,
            patch("core.views.reverse", return_value="/translations/"),
        ):
            return view.form_valid(form), messages_mock

    def test_view_writes_upload_once(self):
        """Pohled už nevytváří vlastní ověřovací kopii; nahraný soubor se zapíše jen jednou."""
        uploaded = self.uploaded()
        with patch.object(uploaded, "chunks", wraps=uploaded.chunks) as chunks_spy:
            response, _messages = self.call_view(uploaded, PropertyMock(return_value=self.po_path))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(chunks_spy.call_count, 1)

    def test_view_reports_failed_import_as_error_message(self):
        """Neúspěšný import vrátí přesměrování s chybovou hláškou místo výjimky (HTTP 500)."""
        broken = SimpleUploadedFile("django.po", b'msgid "x"\nthis is not a po line\n' + b"#" * 1000)
        response, messages_mock = self.call_view(broken, PropertyMock(return_value=self.po_path))
        self.assertEqual(response.status_code, 302)
        messages_mock.add_message.assert_called_once()
        self.assertIs(messages_mock.add_message.call_args.args[1], messages_mock.ERROR)
        self.assert_catalog_unchanged()

    def test_view_error_is_translated_without_exception_paths(self):
        """Česká i anglická hláška použije skutečný překlad; cesty z výjimky zůstanou pouze v logu."""
        message_id = "core.message_constants.translationUploadError.text"
        message_locale = tempfile.mkdtemp(prefix="amcr-import-message-")
        self.addCleanup(shutil.rmtree, message_locale, ignore_errors=True)
        source_locale = Path(settings.BASE_DIR).parent / "locale"
        if not source_locale.is_dir():
            source_locale = Path("/default_locale")
        translations = {}
        for language_code in ("cs", "en"):
            source_path = source_locale / language_code / "LC_MESSAGES" / "django.po"
            source_catalog = polib.pofile(str(source_path))
            entry = source_catalog.find(message_id)
            self.assertIsNotNone(entry)
            self.assertFalse(entry.fuzzy)
            self.assertTrue(entry.msgstr)
            translations[language_code] = entry.msgstr
            catalog = polib.POFile()
            catalog.metadata = source_catalog.metadata
            catalog.append(entry)
            target = Path(message_locale) / language_code / "LC_MESSAGES" / "django.mo"
            target.parent.mkdir(parents=True)
            catalog.save_as_mofile(str(target))

        catalog_path = "/vol/web/locale/cs/LC_MESSAGES/django.po"
        temporary_path = "/vol/web/locale/cs/LC_MESSAGES/.django.mo.example.tmp"
        error_text = f"cannot replace {temporary_path} with {catalog_path}"
        with override_settings(LOCALE_PATHS=[message_locale, self.locale_dir]):
            for language_code, expected_message in translations.items():
                with (
                    self.subTest(language=language_code),
                    translation.override(language_code),
                    patch("core.views.import_translation_catalog", side_effect=OSError(error_text)),
                    self.assertLogs("core.views", level="ERROR") as captured,
                ):
                    response, messages_mock = self.call_view(self.uploaded(), PropertyMock(return_value=self.po_path))
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response.url, "/translations/")
                    messages_mock.add_message.assert_called_once()
                    self.assertIs(messages_mock.add_message.call_args.args[1], messages_mock.ERROR)
                    user_message = str(messages_mock.add_message.call_args.args[2])
                    self.assertEqual(user_message, expected_message)
                    self.assertNotEqual(user_message, message_id)
                    self.assertNotIn(catalog_path, user_message)
                    self.assertNotIn(temporary_path, user_message)
                    self.assertNotIn(error_text, user_message)
                    self.assertEqual(captured.records[0].error, error_text)
        self.assert_catalog_unchanged()

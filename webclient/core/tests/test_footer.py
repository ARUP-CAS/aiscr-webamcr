"""Testy patičky aplikace: verze a rok v patičce a stránky, které patičku vykreslují."""

import re

from core.context_processors import app_version, app_version_url
from django.conf import settings
from django.template import Context
from django.template.loader import get_template, render_to_string
from django.template.loader_tags import BlockNode, ExtendsNode, IncludeNode
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.utils import timezone

REPOSITORY_URL = "https://github.com/ARUP-CAS/aiscr-webamcr"
FOOTER_TEMPLATE = "footer.html"

# Šablony stránek, které patičku vykreslují: přihlášená část, přihlášení, registrace,
# aktivace a obnova hesla a veřejné stránky Oznámení.
PAGES_WITH_FOOTER = (
    "core/index.html",
    "registration/login.html",
    "django_registration/activation_complete.html",
    "django_registration/activation_failed.html",
    "django_registration/activation_form.html",
    "django_registration/registration_complete.html",
    "django_registration/registration_form.html",
    "registration/password_reset_complete.html",
    "registration/password_reset_confirm.html",
    "registration/password_reset_done.html",
    "registration/password_reset_form.html",
    "oznameni/index.html",
    "oznameni/index_2.html",
    "oznameni/success.html",
)

# Šablony, které patičku vykreslovat nemají: základní šablona, výpisy a chybová stránka Fedory.
PAGES_WITHOUT_FOOTER = (
    "base.html",
    "vypis/vypis.html",
    "vypis/vypis_list.html",
    "fedora_error.html",
)

PLAIN_STATIC_STORAGE = {
    **settings.STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def effective_footer_block(template_name):
    """
    Najde blok ``footer``, který šablona po vyhodnocení dědičnosti skutečně vykreslí.

    Prochází řetězec ``{% extends %}`` od zadané šablony k základní a vrátí první definici bloku,
    stránku přitom nevykresluje.

    :param template_name: Název šablony stránky.

        :return: Uzel bloku ``footer``, nebo ``None``, pokud ho žádná šablona v řetězci nedefinuje.
    """
    template = get_template(template_name).template
    while True:
        extends_nodes = template.nodelist.get_nodes_by_type(ExtendsNode)
        if not extends_nodes:
            blocks = {block.name: block for block in template.nodelist.get_nodes_by_type(BlockNode)}
            return blocks.get("footer")
        extends = extends_nodes[0]
        if "footer" in extends.blocks:
            return extends.blocks["footer"]
        template = get_template(extends.parent_name.resolve(Context())).template


def footer_includes(template_name):
    """
    Spočítá vložení šablony patičky v bloku ``footer``, který stránka vykreslí.

    :param template_name: Název šablony stránky.

        :return: Počet ``{% include %}`` šablony ``footer.html`` v efektivním bloku ``footer``.
    """
    block = effective_footer_block(template_name)
    if block is None:
        return 0
    includes = block.nodelist.get_nodes_by_type(IncludeNode)
    return sum(1 for node in includes if node.template.resolve(Context()) == FOOTER_TEMPLATE)


class AppVersionUrlTest(SimpleTestCase):
    """Odkaz verze v patičce podle tvaru verze nasazeného obrazu."""

    def test_verze_vydani_odkazuje_na_tag_vydani(self):
        """Verze ve tvaru vydání odkazuje na tag ``v<verze>``."""
        for version in ("2.0.0", "2.0.0-alpha.3"):
            with self.subTest(version=version):
                self.assertEqual(app_version_url(version), f"{REPOSITORY_URL}/releases/tag/v{version}")

    def test_verze_s_hashem_commitu_odkazuje_na_commit(self):
        """Lokální sestavení i sestavení z ``dev_deploy.sh`` odkazují na commit za posledním ``_``."""
        for version in (
            "v2.0.0-alpha.3_41adfee5",
            "v2.0.0-alpha.3-5-g41adfee5_41adfee5_with_uncommitted",
            "41adfee5",
        ):
            with self.subTest(version=version):
                self.assertEqual(app_version_url(version), f"{REPOSITORY_URL}/commit/41adfee5")

    def test_verze_jineho_tvaru_nema_odkaz(self):
        """Verze, která není vydáním ani hashem commitu, se zobrazí bez odkazu."""
        for version in ("local_build", "v2.0.0", "2.0"):
            with self.subTest(version=version):
                self.assertIsNone(app_version_url(version))

    def test_prazdna_verze_nema_odkaz(self):
        """Neznámá verze nemá odkaz."""
        self.assertIsNone(app_version_url(""))


class AppVersionContextProcessorTest(SimpleTestCase):
    """Context processor ``app_version`` předává šablonám verzi ze settings."""

    def test_processor_je_registrovan(self):
        """Processor je registrovaný, takže verzi dostane každá šablona vykreslená s požadavkem."""
        self.assertIn("core.context_processors.app_version", settings.TEMPLATES[0]["OPTIONS"]["context_processors"])

    @override_settings(APP_VERSION="2.0.0-alpha.3")
    def test_verze_a_odkaz_ze_settings(self):
        """Processor vrátí verzi ze settings a její odkaz."""
        self.assertEqual(
            app_version(RequestFactory().get("/")),
            {"app_version": "2.0.0-alpha.3", "app_version_url": f"{REPOSITORY_URL}/releases/tag/v2.0.0-alpha.3"},
        )

    def test_prazdna_verze(self):
        """Prázdná verze nebo verze jen z mezer se předá jako neznámá."""
        for value in ("", "   "):
            with self.subTest(value=value), override_settings(APP_VERSION=value):
                self.assertEqual(app_version(RequestFactory().get("/")), {"app_version": "", "app_version_url": None})


@override_settings(STORAGES=PLAIN_STATIC_STORAGE)
class FooterRenderTest(SimpleTestCase):
    """Obsah vykreslené šablony patičky."""

    def render_footer(self, version):
        """
        Vykreslí šablonu patičky s danou verzí nasazeného obrazu.

        :param version: Hodnota settings ``APP_VERSION``.

            :return: HTML patičky.
        """
        with override_settings(APP_VERSION=version):
            return render_to_string(FOOTER_TEMPLATE, request=RequestFactory().get("/accounts/login/"))

    def test_rok_je_aktualni_rok(self):
        """Rok vedle copyrightu je aktuální rok, zástupná hodnota se nevykreslí."""
        html = self.render_footer("2.0.0")
        self.assertRegex(html, rf'<small class="app-footer-info-item">[^<]*\s{timezone.localdate().year}</small>')
        self.assertNotIn("YYYY", html)

    def test_verze_vydani_s_odkazem_na_tag(self):
        """Verze vydání se zobrazí s odkazem na tag vydání."""
        html = self.render_footer("2.0.0-alpha.3")
        self.assertIn(f'href="{REPOSITORY_URL}/releases/tag/v2.0.0-alpha.3"', html)
        self.assertIn(": 2.0.0-alpha.3</a>", html)
        self.assertNotIn("1.0.0", html)

    def test_vyvojova_verze_s_odkazem_na_commit(self):
        """Verze sestavení z ``dev_deploy.sh`` se zobrazí celá s odkazem na commit."""
        html = self.render_footer("v2.0.0-alpha.3_41adfee5_with_uncommitted")
        self.assertIn(f'href="{REPOSITORY_URL}/commit/41adfee5"', html)
        self.assertIn(": v2.0.0-alpha.3_41adfee5_with_uncommitted</a>", html)

    def test_verze_jineho_tvaru_bez_odkazu(self):
        """Verze jiného tvaru se zobrazí jako text bez odkazu do repozitáře."""
        html = self.render_footer("local_build")
        self.assertIn(": local_build", html)
        self.assertNotIn(REPOSITORY_URL, html)

    def test_prazdna_verze_bez_polozky_verze(self):
        """Bez známé verze patička položku verze nevykreslí."""
        html = self.render_footer("")
        self.assertNotIn("app-footer-version", html)
        self.assertNotIn("1.0.0", html)

    def test_dialogy_kontakt_a_licence(self):
        """Patička obsahuje tlačítka i dialogy Kontakt a Licence."""
        html = self.render_footer("2.0.0")
        for dialog_id in ("footerKontakt", "footerLicence"):
            with self.subTest(dialog=dialog_id):
                self.assertIn(f'data-bs-target="#{dialog_id}"', html)
                self.assertIn(f'id="{dialog_id}"', html)

    def test_skript_pro_sbalovani_log(self):
        """Patička jednou načte skript pro sbalování log a předá mu oba popisky přepínače."""
        html = self.render_footer("2.0.0")
        self.assertEqual(html.count("js/footer_logos.js"), 1)
        for attribute in ("data-show-label", "data-hide-label"):
            with self.subTest(attribute=attribute):
                self.assertRegex(html, rf'{attribute}="[^"]+"')
        show_label = re.search(r'data-show-label="([^"]+)"', html).group(1)
        self.assertIn(f'<span id="app-footer-logos-toggle-text">{show_label}</span>', html)


class FooterPagesTest(SimpleTestCase):
    """Které stránky patičku vykreslují, zjištěno z dědičnosti šablon bez vykreslení stránky."""

    def test_stranky_s_patickou(self):
        """Přihlášená část, přihlášení, registrace, obnova hesla a Oznámení vloží patičku právě jednou."""
        for template_name in PAGES_WITH_FOOTER:
            with self.subTest(template=template_name):
                self.assertEqual(footer_includes(template_name), 1)

    def test_stranky_bez_paticky(self):
        """Základní šablona, výpisy a chybová stránka Fedory patičku nevloží."""
        for template_name in PAGES_WITHOUT_FOOTER:
            with self.subTest(template=template_name):
                self.assertEqual(footer_includes(template_name), 0)

    def test_prihlasene_rozlozeni_nema_vlastni_paticku(self):
        """Přihlášené rozložení nemá vlastní kopii patičky ani skriptu pro sbalování log."""
        source = get_template("base_logged_in.html").template.source
        self.assertNotIn("<footer", source)
        self.assertNotIn("app-footer-logos-wrapper", source)

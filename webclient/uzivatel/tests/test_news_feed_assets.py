"""Kontroly zdrojových stylů a skriptů pro responzivní obrázky v novinkách."""

from pathlib import Path

from django.test import SimpleTestCase


class NewsFeedResponsiveAssetsTest(SimpleTestCase):
    """Ověří omezení rozměrů obrázků a přepočet výšky novinek po jejich načtení."""

    @classmethod
    def setUpClass(cls):
        """Načte šablonu a styly používané při testech obrázků."""
        super().setUpClass()
        app_root = Path(__file__).resolve().parents[2]
        cls.scss = (app_root / "static" / "scss" / "_app-login.scss").read_text(encoding="utf-8")
        cls.template = (app_root / "templates" / "registration" / "login.html").read_text(encoding="utf-8")

    def test_embedded_images_are_constrained_without_changing_thumbnail_rules(self):
        """Ověří omezení vložených obrázků a zachování stylu náhledů."""
        detail_rule = self.scss.split(".news-item-detail", 1)[1].split("> :last-child", 1)[0]
        embedded_rule = detail_rule.split("img {", 1)[1].split("}", 1)[0]
        self.assertIn("max-width: 100%", embedded_rule)
        self.assertIn("height: auto", embedded_rule)
        self.assertIn("max-height: 80px", self.scss)

    def test_loaded_and_cached_images_recalculate_expanded_height(self):
        """Ověří přepočet výšky po načtení vložených obrázků i náhledů, včetně obrázků z mezipaměti."""
        self.assertIn('querySelectorAll(".news-item-detail img, .news-item-image-img")', self.template)
        self.assertIn('image.addEventListener("load", recalculateAfterImageLoad)', self.template)
        self.assertIn("image.complete && image.naturalWidth > 0", self.template)
        self.assertIn("updateCollapsedHeight();", self.template)

    def test_expanded_item_is_not_covered_by_fade_and_block_collapse_resets_items(self):
        """Ověří, že přechod nepřekrývá rozbalenou novinku a skrytí starších novinek sbalí všechny položky."""
        self.assertIn('getComputedStyle(newsContent, "::after").height', self.template)
        self.assertIn("itemBottom > collapsedHeight - fadeHeight", self.template)
        self.assertIn("setItemExpanded(item, false);", self.template)
        hide_branch = self.template.split("setItemExpanded(item, false);", 1)[1].split("window.addEventListener", 1)[0]
        self.assertIn("setCollapsedState();", hide_branch)
        self.assertIn("updateToggleVisibility();", hide_branch.split("setCollapsedState();", 1)[1])

    def test_block_showing_all_content_hides_load_older_toggle(self):
        """Ověří, že prodloužení bloku na celý obsah skryje tlačítko načtení starších novinek i přechod."""
        collapsed_height = self.template.split("const updateCollapsedHeight = function () {", 1)[1].split("};", 1)[0]
        neutral_branch = collapsed_height.split("if (maxHeight >= newsContent.scrollHeight) {", 1)[1].split("}", 1)[0]
        self.assertIn("setNeutralState();", neutral_branch)
        self.assertIn("return;", neutral_branch)
        neutral_state = self.template.split("const setNeutralState = function () {", 1)[1].split("};", 1)[0]
        self.assertIn('newsToggle.classList.add("d-none");', neutral_state)
        self.assertIn('newsContent.classList.remove("is-collapsed", "is-expanded");', neutral_state)
        self.assertNotIn("has-expanded-overflow", self.template + self.scss)

    def test_item_pruning_runs_before_first_height_calculation(self):
        """Ověří, že nadbytečná tlačítka a detaily se odstraní před prvním výpočtem výšky bloku."""
        pruning = self.template.index('const newsItems = document.querySelectorAll(".news-item");')
        first_calculation = self.template.index("\n      updateToggleVisibility();\n")
        self.assertLess(pruning, first_calculation)
        self.assertNotIn("data-has-html", self.template)

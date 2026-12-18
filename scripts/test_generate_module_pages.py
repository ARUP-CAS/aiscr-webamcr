"""Regrese formátování docstringů a údržby stránek, které generátor dokumentace zapisuje."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))
import generate_module_docs as generator  # noqa: E402  # pylint: disable=wrong-import-position


class DocstringFormatTests(unittest.TestCase):
    """Ověří, že formátovač docstringů zachová doslovné bloky, direktivy a hranice sekcí."""

    def test_literal_block_passes_through_unchanged(self):
        """Řádky za ``::`` se předají beze změny, ani ``Notes:`` uvnitř ukázky se nečte jako sekce."""
        lines = [
            "Popis.",
            "",
            "Ukázka::",
            "",
            "    def funkce():",
            '        """Shrnutí.',
            "",
            "        Notes:",
            "            poznámka",
            '        """',
            "",
            "Konec.",
        ]
        self.assertEqual(
            generator.format_docstring_for_rst("\n".join(lines), "   "),
            [f"   {line}" if line else "" for line in lines],
        )

    def test_directive_content_passes_through_unchanged(self):
        """Volby a obsah direktivy ``.. list-table::`` si ponechají své odsazení."""
        lines = [
            "Přehled stavů.",
            "",
            ".. list-table::",
            "   :header-rows: 1",
            "",
            "   * - Stav",
            "     - Význam",
            "",
            "Konec.",
        ]
        self.assertEqual(generator.format_docstring_for_rst("\n".join(lines)), lines)

    def test_literal_block_after_a_section_is_kept(self):
        """Prázdný řádek ukončí sekci, takže následující doslovný blok se zachová celý."""
        sections = {
            "Args": ["Args:", "    request: Požadavek."],
            "Returns": ["Returns:", "    dict: Výsledek."],
            "Response Status Codes": ["Response Status Codes:", "    200: V pořádku."],
            "Process Description": ["Process Description:", "    1. Načte data."],
            "vlastní sekce": ["Rozdíly oproti předchozí verzi:", "    - Nová položka."],
        }
        example = ["", "Příklad::", "", "    volani(request)"]
        for name, section in sections.items():
            with self.subTest(section=name):
                result = generator.format_docstring_for_rst("\n".join(["Popis.", ""] + section + example))
                self.assertEqual(result[-len(example) :], example)

    def test_blank_line_between_arguments_keeps_the_section(self):
        """Prázdný řádek, za kterým pokračuje odsazený argument, sekci Args neukončí."""
        docstring = "\n".join(["Args:", "    prvni: První.", "", "    druhy: Druhý."])
        self.assertEqual(
            generator.format_docstring_for_rst(docstring),
            [":param prvni: První.", ":param druhy: Druhý."],
        )

    def test_blank_line_ends_a_returns_like_section(self):
        """Odsazený text za prázdným řádkem v sekci Returns, Raises či Yields není další položka sekce."""
        sections = {
            "Returns": (["Returns:", "    dict: Výsledek."], [":return: Výsledek.", ":rtype: dict"]),
            "Raises": (["Raises:", "    ValueError: Chyba."], [":raises ValueError: Chyba."]),
            "Yields": (["Yields:", "    str: Řádek."], [":yields: *str*: Řádek."]),
        }
        continuations = {
            "odstavec": ["", "    Podrobnější popis."],
            "doslovný blok": ["", "    Příklad::", "", "        {'stav': 'ok'}"],
        }
        for name, (section, fields) in sections.items():
            for kind, continuation in continuations.items():
                with self.subTest(section=name, continuation=kind):
                    self.assertEqual(
                        generator.format_docstring_for_rst("\n".join(section + continuation)),
                        fields + continuation,
                    )


class ModulePageTests(unittest.TestCase):
    """Ověří obsah, který generátor vypisuje o třídách na stránce modulu."""

    SOURCE = (
        '"""Ukázkový modul."""\n\n\n'
        "class Vzorek:\n"
        '    """Vzorek."""\n\n'
        "    @property\n"
        "    def hodnota(self):\n"
        '        """Hodnota vzorku."""\n'
        "        return 1\n\n"
        "    @hodnota.setter\n"
        "    def hodnota(self, value):\n"
        '        """Nastaví hodnotu."""\n\n'
        "    @hodnota.deleter\n"
        "    def hodnota(self):\n"
        '        """Smaže hodnotu."""\n\n'
        "    def obnov(self):\n"
        '        """Obnoví vzorek."""\n\n\n'
        "class Potomek(Vzorek):\n"
        '    """Potomek vzorku."""\n\n'
        "    @Vzorek.hodnota.setter\n"
        "    def hodnota(self, value):\n"
        '        """Nastaví hodnotu potomka."""\n\n'
        "    @Vzorek.hodnota.deleter\n"
        "    def hodnota(self):\n"
        '        """Smaže hodnotu potomka."""\n\n'
        "    def vycisti(self):\n"
        '        """Vyčistí potomka."""\n'
    )

    def setUp(self):
        """Zapíše ukázkový modul do dočasného adresáře."""
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT")))
        self.path = Path(directory) / "vzorek.py"
        self.path.write_text(self.SOURCE, encoding="utf-8")

    def test_property_setter_and_deleter_are_not_listed(self):
        """Vlastnost se vypíše jednou, s docstringem getteru; setter a deleter se vynechají."""
        _, classes, _ = generator.extract_docstrings(self.path)
        self.assertEqual(
            [(method["name"], method["docstring"]) for method in classes[0]["methods"]],
            [("hodnota", "Hodnota vzorku."), ("obnov", "Obnoví vzorek.")],
        )

    def test_setter_of_an_inherited_property_is_not_listed(self):
        """Setter a deleter vlastnosti předka (``@Vzorek.hodnota.setter``) se vynechají také."""
        _, classes, _ = generator.extract_docstrings(self.path)
        self.assertEqual([method["name"] for method in classes[1]["methods"]], ["vycisti"])

    def test_page_places_its_objects_into_the_module(self):
        """Stránka nastaví modul direktivou ``py:currentmodule`` před první třídou."""
        lines = generator.generate_rst_explicit(self.path, "balik.vzorek", "Vzorek", "Popis.").split("\n")
        self.assertLess(lines.index(".. py:currentmodule:: balik.vzorek"), lines.index(".. py:class:: Vzorek"))


class StalePageTests(unittest.TestCase):
    """Ověří, že generátor smaže stránky, jejichž zdroj zmizel, a ostatní ponechá."""

    def setUp(self):
        """Připraví dočasný kořen a utiší výpis generátoru."""
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT"))))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(generator, "changes_detected", False))

    def write(self, path, text="x = 1\n"):
        """Zapíše soubor a vytvoří jeho adresář.

        :param path: Cesta relativní k dočasnému kořeni.
        :param text: Obsah souboru.
        :return: Absolutní cesta k zapsanému souboru.
        """
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def remaining(self, directory):
        """Vrátí názvy stránek RST, které v adresáři zůstaly.

        :param directory: Cesta relativní k dočasnému kořeni.
        :return: Seřazené názvy souborů ``*.rst``.
        """
        return sorted(page.name for page in (self.root / directory).glob("*.rst"))

    def toctree(self, directory):
        """Vrátí položky všech toctree z ``index.rst`` v adresáři.

        :param directory: Cesta relativní k dočasnému kořeni.
        :return: Položky toctree v pořadí, v jakém je index uvádí.
        """
        index = (self.root / directory / "index.rst").read_text(encoding="utf-8")
        entries = []
        for block in index.split(".. toctree::")[1:]:
            lines = block.splitlines()
            entries += [line.strip() for line in lines if line.startswith("   ") and not line.strip().startswith(":")]
        return entries

    def use_module_dirs(self):
        """Přesměruje zdroje modulů do ``webclient/`` a jejich stránky do ``out/`` v dočasném kořeni."""
        self.enterContext(patch.object(generator, "webclient_dir", self.root / "webclient"))
        self.enterContext(patch.object(generator, "output_base_dir", self.root / "out"))

    def test_module_page_without_source_is_removed(self):
        """Stránka smazaného modulu zmizí, stránka existujícího modulu a ``index.rst`` zůstanou."""
        self.write("webclient/aplikace/models.py")
        for page in ("models.rst", "smazany.rst", "index.rst"):
            self.write(f"out/aplikace/{page}", "Stránka\n")
        self.use_module_dirs()

        generator.process_module("aplikace", "explicit")

        self.assertEqual(self.remaining("out/aplikace"), ["index.rst", "models.rst"])

    def test_page_of_a_source_that_failed_to_generate_is_kept(self):
        """Selže-li generování stránky, její dosavadní verze zůstane; smaže se jen stránka bez zdroje."""
        self.write("webclient/aplikace/models.py")
        for page in ("models.rst", "smazany.rst", "index.rst"):
            self.write(f"out/aplikace/{page}", "Stránka\n")
        self.use_module_dirs()
        self.enterContext(patch.object(generator, "generate_rst_for_file", return_value=False))

        generator.process_module("aplikace", "explicit")

        self.assertEqual(self.remaining("out/aplikace"), ["index.rst", "models.rst"])
        self.assertTrue(generator.changes_detected)

    def test_index_lists_the_pages_that_remain(self):
        """Index uvede ponechanou stránku zdroje, jehož generování selhalo, ale ne stránku, která nevznikla."""
        for source in ("models.py", "forms.py", "views.py"):
            self.write(f"webclient/aplikace/{source}")
        for page in ("models.rst", "index.rst"):
            self.write(f"out/aplikace/{page}", "Stránka\n")
        self.use_module_dirs()
        generate_page = generator.generate_rst_for_file
        failing = {"models", "forms"}
        self.enterContext(
            patch.object(
                generator,
                "generate_rst_for_file",
                side_effect=lambda source, *args: source.stem not in failing and generate_page(source, *args),
            )
        )

        self.assertTrue(generator.process_module("aplikace", "explicit"))
        self.assertEqual(self.toctree("out/aplikace"), ["models", "views"])

    def test_page_of_an_unparseable_source_is_kept(self):
        """Zdroj, který nejde naparsovat, si ponechá svou stránku i položku v indexu."""
        self.write("webclient/aplikace/models.py", "def rozbita(:\n")
        self.write("webclient/aplikace/views.py")
        for page in ("models.rst", "index.rst"):
            self.write(f"out/aplikace/{page}", "Stránka\n")
        self.use_module_dirs()
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

        generator.process_module("aplikace", "explicit")

        self.assertEqual((self.root / "out/aplikace/models.rst").read_text(encoding="utf-8"), "Stránka\n")
        self.assertEqual(self.toctree("out/aplikace"), ["models", "views"])

    def test_module_without_documented_sources_loses_its_index(self):
        """Nezbude-li modulu žádná stránka, smaže se i jeho ``index.rst`` a modul se nehlásí jako zpracovaný."""
        self.write("webclient/aplikace/__init__.py")
        self.write("webclient/aplikace/prazdny.py", "# Jen komentář.\n")
        for page in ("models.rst", "index.rst"):
            self.write(f"out/aplikace/{page}", "Stránka\n")
        self.use_module_dirs()

        self.assertFalse(generator.process_module("aplikace", "explicit"))
        self.assertEqual(self.remaining("out/aplikace"), [])

    def test_subpackage_pages_are_kept_and_listed(self):
        """Stránka modulu podbalíčku z ``DOCUMENTED_PACKAGES`` zůstane a index ji uvede."""
        self.write("webclient/aplikace/models.py")
        self.write("webclient/aplikace/balik/__init__.py")
        self.write("webclient/aplikace/balik/uloha.py")
        self.use_module_dirs()
        self.enterContext(patch.object(generator, "DOCUMENTED_PACKAGES", {"aplikace": ("balik",)}))

        generator.process_module("aplikace", "explicit")

        self.assertEqual(self.remaining("out/aplikace"), ["balik.uloha.rst", "index.rst", "models.rst"])
        self.assertEqual(self.toctree("out/aplikace"), ["models", "balik.uloha"])

    def test_module_run_drops_a_module_without_pages_from_the_top_level_index(self):
        """Běh pro jeden modul, kterému nezbyla žádná stránka, ho vyřadí i z nadřazeného indexu."""
        self.write("webclient/aplikace/models.py")
        self.write("webclient/prazdna/models.py")
        self.use_module_dirs()
        generator.generate_all_modules("explicit")
        self.write("webclient/prazdna/models.py", "# Jen komentář.\n")

        generator.generate_all_modules("explicit", "prazdna")

        self.assertEqual(self.remaining("out/prazdna"), [])
        self.assertEqual(self.toctree("out"), ["aplikace/index"])

    def test_module_run_lists_a_new_module_beside_the_others(self):
        """Běh pro nový modul ho uvede v nadřazeném indexu a ostatní moduly v něm ponechá."""
        self.write("webclient/aplikace/models.py")
        self.use_module_dirs()
        generator.generate_all_modules("explicit")
        self.write("webclient/nova/models.py")

        generator.generate_all_modules("explicit", "nova")

        self.assertEqual(self.toctree("out"), ["aplikace/index", "nova/index"])

    def test_pages_of_a_removed_module_are_removed(self):
        """Plný běh smaže stránky i adresář aplikace, která ze zdrojů zmizela, a nadřazený index ji neuvede."""
        self.write("webclient/aplikace/models.py")
        for page in ("models.rst", "index.rst"):
            self.write(f"out/smazana/{page}", "Stránka\n")
        self.use_module_dirs()

        generator.generate_all_modules("explicit")

        self.assertFalse((self.root / "out/smazana").exists())
        self.assertEqual(self.toctree("out"), ["aplikace/index"])

    def test_docs_script_page_without_source_is_removed(self):
        """Stránka smazaného skriptu z ``docs/`` zmizí i z indexu."""
        self.write("docs/generator.py")
        for page in ("generator.rst", "smazany.rst", "index.rst"):
            self.write(f"out/{page}", "Stránka\n")
        self.enterContext(patch.object(generator, "docs_dir", self.root / "docs"))
        self.enterContext(patch.object(generator, "docs_scripts_output_dir", self.root / "out"))

        generator.generate_docs_scripts_docs("explicit")

        self.assertEqual(self.remaining("out"), ["generator.rst", "index.rst"])
        self.assertEqual(self.toctree("out"), ["generator"])

    def test_project_script_page_without_source_is_removed(self):
        """Stránka smazaného souboru ze ``scripts/`` zmizí, stránky ostatních souborů zůstanou."""
        self.write("scripts/nastroj.py")
        self.write("scripts/spust.sh", "echo ok\n")
        for page in ("nastroj_py.rst", "spust_sh.rst", "smazany_py.rst", "index.rst"):
            self.write(f"out/{page}", "Stránka\n")
        self.enterContext(patch.object(generator, "project_scripts_dir", self.root / "scripts"))
        self.enterContext(patch.object(generator, "project_scripts_output_dir", self.root / "out"))

        generator.generate_project_scripts_docs()

        self.assertEqual(self.remaining("out"), ["index.rst", "nastroj_py.rst", "spust_sh.rst"])
        self.assertEqual(self.toctree("out"), ["nastroj_py", "spust_sh"])


if __name__ == "__main__":
    unittest.main()

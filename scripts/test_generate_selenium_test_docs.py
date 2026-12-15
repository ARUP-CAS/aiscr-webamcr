"""Regrese společného seznamu a číslování Selenium testů."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "docs"), str(ROOT / "webclient")]
import generate_selenium_test_docs as generator  # noqa: E402
import run_tests as runner  # noqa: E402


class SeleniumCatalogTests(unittest.TestCase):
    """Ověří, že katalog a runner používají stejné moduly a tatáž čísla."""

    def setUp(self):
        """Připraví dočasné zdroje testů a soubor s generovaným blokem."""
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT")))).resolve()
        self.source = self.root / "webclient"
        self.catalog = self.root / "docs/source/09_testovani/selenium_testy.rst"
        self.catalog.parent.mkdir(parents=True)
        self.catalog.write_text(
            f"Selenium testy\n==============\n\nAutorský úvod.\n\n{generator.START_MARKER}\n\n{generator.END_MARKER}\n",
            encoding="utf-8",
        )
        self.enterContext(patch.object(generator, "_repo_root_from_script", return_value=self.root))
        self.enterContext(patch.object(runner, "__file__", str(self.source / "run_tests.py")))

    def write_module(self, module, methods):
        """Zapíše zdrojový modul s dokumentovanými testy.

        :param module: Tečkovaný název modulu.
        :param methods: Dvojice názvů metod a prvních řádků docstringů.
        :return: Cesta k souboru relativní ke kořenu aplikace.
        """
        relative = Path(*module.split(".")).with_suffix(".py")
        source = self.source / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        lines = ["class Example:\n"]
        for name, summary in methods:
            lines.append(
                f'    def {name}(self):\n        """{summary}\n\n'
                "        Steps:\n"
                "            Spusťte test.\n\n"
                "        Expected:\n"
                "            Test projde.\n"
                '        """\n\n'
            )
        source.write_text("".join(lines), encoding="utf-8")
        return relative.as_posix()

    def run_hook(self, modules, tracked):
        """Spustí generátor s dočasným seznamem modulů a odpovědí Gitu.

        :param modules: Moduly zařazené do DEV sady.
        :param tracked: Relativní cesty sledovaných souborů nebo ``None`` pro export bez Gitu.
        :return: Návratový kód a výstup generátoru.
        """
        if tracked is None:
            git_result = subprocess.CompletedProcess(["git"], 128, stdout="")
        else:
            git_result = subprocess.CompletedProcess(["git"], 0, stdout="\0".join(tracked) + "\0")
        with patch.object(generator, "DEFAULT_TESTS", modules), patch.object(
            generator.subprocess, "run", return_value=git_result
        ), redirect_stdout(io.StringIO()) as output:
            status = generator.main()
        return status, output.getvalue()

    def test_new_tracked_module_must_be_registered_and_runs_test_1000(self):
        """Po zařazení modulu katalog i runner rozpoznají čtyřmístné číslo."""
        base = "sample.tests.test_selenium"
        added = "sample.tests.test_selenium_example"
        base_path = self.write_module(base, [("test_001_existing", "Test 001 Existující test")])
        added_path = self.write_module(added, [("test_1000_example", "Test 1000 Čtyřmístné číslo")])

        status, output = self.run_hook((base,), [base_path])
        self.assertEqual(status, 1, output)
        original = self.catalog.read_text(encoding="utf-8")
        self.assertIn("test_001_existing", original)
        self.assertNotIn("test_1000_example", original)

        tracked = [base_path, added_path]
        status, output = self.run_hook((base,), tracked)
        self.assertEqual(status, 1, output)
        self.assertIn(f"webclient/{added_path}: chybí v seznamu", output)
        self.assertEqual(self.catalog.read_text(encoding="utf-8"), original)

        modules = (base, added)
        status, output = self.run_hook(modules, tracked)
        self.assertEqual(status, 1, output)
        catalog = self.catalog.read_text(encoding="utf-8")
        label = f"{added}.Example.test_1000_example"
        self.assertIn("   * - 1000\n", catalog)
        self.assertIn(f"``webclient.{label}``", catalog)
        with patch.object(runner, "DEFAULT_TESTS", modules):
            self.assertEqual(runner.select_tests("konkretni", "1000", self.root / "results.xlsx"), [label])
        status, output = self.run_hook(modules, tracked)
        self.assertEqual(status, 0, output)
        self.assertEqual(self.catalog.read_text(encoding="utf-8"), catalog)

    def test_catalog_rejects_duplicate_numbers_with_different_padding(self):
        """Čísla 001 a 1 označují stejný testovací identifikátor."""
        module = "sample.tests.test_selenium"
        path = self.write_module(module, [("test_001_one", "Test 001 První"), ("test_1_two", "Test 1 Druhý")])
        before = self.catalog.read_bytes()
        status, output = self.run_hook((module,), [path])
        self.assertEqual(status, 1, output)
        self.assertIn("Duplicita čísla testu 001", output)
        self.assertEqual(self.catalog.read_bytes(), before)

    def test_catalog_rejects_invalid_method_numbers_and_mismatched_summaries(self):
        """Neplatné číslo metody a odlišné číslo v docstringu vyvolají chybu."""
        module = "sample.tests.test_selenium"
        before = self.catalog.read_bytes()
        for name, summary, error in (
            ("test_bad", "Test 001 Příklad", "název metody musí mít tvar"),
            ("test_000_example", "Test 000 Příklad", "název metody musí mít tvar"),
            ("test_1000_example", "Test 100 Příklad", "nesouhlasí s číslem testu (1000)"),
        ):
            with self.subTest(method=name):
                path = self.write_module(module, [(name, summary)])
                status, output = self.run_hook((module,), [path])
                self.assertEqual(status, 1, output)
                self.assertIn(f"Example.{name}", output)
                self.assertIn(error, output)
                self.assertEqual(self.catalog.read_bytes(), before)

    def test_catalog_reports_a_missing_source_for_a_listed_module(self):
        """Chybějící zdroj uvedený v seznamu zastaví generování."""
        path = "sample/tests/test_selenium.py"
        before = self.catalog.read_bytes()
        status, output = self.run_hook(("sample.tests.test_selenium",), [path])
        self.assertEqual(status, 1, output)
        self.assertIn(f"webclient/{path}: zdroj modulu", output)
        self.assertEqual(self.catalog.read_bytes(), before)

    def test_source_export_checks_files_against_the_same_module_list(self):
        """V exportu bez Gitu se zdroje kontrolují přímo na disku."""
        module = "sample.tests.test_selenium"
        self.write_module(module, [("test_001_example", "Test 001 Příklad")])
        added_path = self.write_module("sample.tests.test_selenium_example", [("test_002_new", "Test 002 Nový")])
        before = self.catalog.read_bytes()
        status, output = self.run_hook((module,), None)
        self.assertEqual(status, 1, output)
        self.assertIn(f"webclient/{added_path}: chybí v seznamu", output)
        self.assertEqual(self.catalog.read_bytes(), before)

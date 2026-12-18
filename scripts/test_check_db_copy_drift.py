"""
Testy pre-commit hooku ``check_db_copy_drift``: na kopiích definic v dočasném adresáři ověřují, že
kontrola souladu exportních dotazů kopie DB s importem projde na repozitáři a selže na každém
záměrně rozbitém případu. Spuštění bez Djanga a bez databáze:
``python -m unittest discover -s scripts -p test_check_db_copy_drift.py``.
"""

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "check_db_copy_drift.py"
_spec = importlib.util.spec_from_file_location("check_db_copy_drift", HOOK)
_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hook)
drift = _hook.load_drift_module()

REPO_DB_COPY = drift.PACKAGE_DIR


class _DriftFixture(unittest.TestCase):
    """Kopie ``sql/``, ``views/`` a ``manifest.toml`` v dočasném adresáři a pomocné metody nad ní."""

    def setUp(self):
        """Zkopíruje definice kopie DB do dočasného adresáře, který jednotlivé testy upravují."""
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        shutil.copytree(REPO_DB_COPY / "sql", self.tmp / "sql")
        if (REPO_DB_COPY / "views").is_dir():
            shutil.copytree(REPO_DB_COPY / "views", self.tmp / "views")
        shutil.copy(REPO_DB_COPY / "manifest.toml", self.tmp / "manifest.toml")

    def errors(self):
        """Spustí kontrolu nad dočasnou kopií definic a skutečnými mappery."""
        return drift.collect_errors(
            sql_dir=self.tmp / "sql",
            views_dir=self.tmp / "views",
            manifest_path=self.tmp / "manifest.toml",
            mappers_path=drift.DEFAULT_MAPPERS,
        )

    def edit(self, relative, old, new):
        """Nahradí v souboru dočasné kopie text ``old`` textem ``new``; selže, pokud ``old`` chybí."""
        path = self.tmp / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture text not found in {relative}")
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def assertErrorMentions(self, errors, *fragments):
        """Ověří, že některá chyba obsahuje všechny zadané fragmenty."""
        self.assertTrue(
            any(all(fragment in error for fragment in fragments) for error in errors),
            f"no error mentions {fragments}: {errors}",
        )


class DriftCheckTest(_DriftFixture):
    """Kontrola driftu exportních dotazů a manifestu."""

    def test_repository_definitions_pass(self):
        """Definice v repozitáři jsou v souladu s importem i manifestem."""
        self.assertEqual(self.errors(), [])

    def test_missing_column_fails_with_class_and_column(self):
        """Chybějící sloupec exportu selže s názvem třídy i sloupce."""
        self.edit("sql/az_akce.sql", "    a.lokalizace_okolnosti,\n", "")
        self.assertErrorMentions(self.errors(), "az_akce", "ArcheologickyZaznamAkceMapper", "lokalizace_okolnosti")

    def test_undeclared_extra_column_fails(self):
        """Sloupec navíc, který import nepřijímá a manifest nedeklaruje, selže."""
        self.edit("sql/heslar.sql", "    h.razeni\n", "    h.razeni,\n    h.id as interni_id\n")
        self.assertErrorMentions(self.errors(), "heslar", "HeslarMapper", "interni_id")

    def test_unmatched_definition_fails(self):
        """Dotaz bez importní třídy, který není referenční tabulkou, selže."""
        source = (self.tmp / "sql" / "heslar_dokument_typ_material.sql").read_text(encoding="utf-8")
        (self.tmp / "sql" / "heslar_dokument_typ_material_rada.sql").write_text(source, encoding="utf-8")
        self.assertErrorMentions(self.errors(), "heslar_dokument_typ_material_rada", "no import class")

    def test_soubory_extras_need_declaration(self):
        """Vypočtené sloupce ``soubory`` projdou jen díky deklaraci v manifestu."""
        self.assertNotIn("soubory", " ".join(self.errors()))
        self.edit(
            "manifest.toml",
            'extra_columns = ["path", "mimetype", "rozsah", "size_mb", "sha_512"]\n',
            "",
        )
        self.assertErrorMentions(self.errors(), "soubory", "sha_512")

    def test_classes_without_model_are_declared_exceptions(self):
        """``distribution`` a ``paradata`` nemají export a projdou jen díky deklaraci."""
        self.edit("manifest.toml", 'no_db_model = ["distribution", "paradata"]', "no_db_model = []")
        errors = self.errors()
        self.assertErrorMentions(errors, "distribution", "no export query")
        self.assertErrorMentions(errors, "paradata", "no export query")

    def test_foreign_key_to_undeclared_table_fails(self):
        """Cizí klíč na nedeklarovanou tabulku selže."""
        self.edit(
            "manifest.toml", 'table = "klady_sm5", references = ["mapno"]', 'table = "klady_xx", references = ["mapno"]'
        )
        self.assertErrorMentions(self.errors(), "az_adb", "klady_xx", "not declared")

    def test_foreign_key_on_unexported_column_fails(self):
        """Cizí klíč na sloupec, který export neobsahuje, selže."""
        self.edit("manifest.toml", '{ columns = ["sm5"], table', '{ columns = ["sm6"], table')
        self.assertErrorMentions(self.errors(), "az_adb", "sm6", "not exported")

    def test_foreign_key_must_reference_target_primary_key(self):
        """Cizí klíč musí mířit na primární klíč cílové tabulky."""
        self.edit(
            "manifest.toml", 'table = "klady_sm5", references = ["mapno"]', 'table = "osoby", references = ["vypis"]'
        )
        self.assertErrorMentions(self.errors(), "az_adb", "not the primary key of osoby")

    def test_primary_key_must_match_import(self):
        """Primární klíč importní tabulky se musí shodovat s mapperem."""
        self.edit(
            "manifest.toml",
            '[tables.osoby]\nkind = "import"\nprimary_key = ["ident_cely"]',
            '[tables.osoby]\nkind = "import"\nprimary_key = ["vypis"]',
        )
        self.assertErrorMentions(self.errors(), "osoby", "primary key", "ident_cely")


class ViewCheckTest(_DriftFixture):
    """Kontrola pohledů rozšířené varianty."""

    def test_view_missing_base_column_fails(self):
        """Pohled, který vynechá sloupec základní tabulky, selže."""
        self.edit("views/az_akce.sql", "    t.lokalizace_okolnosti,\n", "")
        self.assertErrorMentions(self.errors(), "view az_akce", "lokalizace_okolnosti")

    def test_view_label_without_base_column_fails(self):
        """Popisek ``*_pom`` bez odpovídajícího sloupce základní tabulky selže."""
        self.edit("views/az_akce.sql", "AS hlavni_typ_pom", "AS neexistujici_pom")
        self.assertErrorMentions(self.errors(), "view az_akce", "neexistujici_pom")


class SqlOutputColumnsTest(unittest.TestCase):
    """Čtení výstupních sloupců nejvnějšího ``SELECT``."""

    def test_cte_and_aliases(self):
        """CTE se přeskočí, alias má přednost a bez aliasu se bere poslední identifikátor."""
        text = "WITH pom AS (SELECT a.id, b.x FROM a JOIN b ON b.id = a.id)\nSELECT t.ident_cely, (SELECT 1) AS jedna, 'p-' || t.id as id FROM t"
        self.assertEqual(drift.sql_output_columns(text), ["ident_cely", "jedna", "id"])


if __name__ == "__main__":
    unittest.main()

"""
Testy kontroly souladu exportních dotazů kopie DB s hromadným importem.

Pre-commit hook ``scripts/check_db_copy_drift.py`` odvozuje sloupce importu staticky ze zdrojového
kódu, protože v pre-commit prostředí není Django. Tento test ověřuje, že statické odvození odpovídá
tomu, co import za běhu skutečně vyžaduje (``ImportModelMapper.expected_column_set``).
"""

from core.db_copy import drift
from core.import_data_mappers import ImportModelMapper
from django.test import SimpleTestCase


class DbCopyDriftDerivationTest(SimpleTestCase):
    """Statické odvození sloupců importu v ``core.db_copy.drift`` proti importu za běhu."""

    def setUp(self):
        """Načte statické odvození a registr importních tříd."""
        self.static = drift.mapper_insert_columns(drift.DEFAULT_MAPPERS.read_text(encoding="utf-8"))
        self.registry = ImportModelMapper.get_import_data_mapper_dict()

    def test_same_registered_classes(self):
        """Statické odvození najde právě registrované importní třídy."""
        self.assertEqual(set(self.static), set(self.registry))

    def test_columns_match_runtime(self):
        """Pro každou registrovanou třídu se statické sloupce shodují s ``expected_column_set``."""
        for key, mapper_class in self.registry.items():
            with self.subTest(key=key):
                self.assertEqual(self.static[key].columns, mapper_class.expected_column_set())

    def test_primary_keys_match_runtime(self):
        """Pro každou registrovanou třídu se statický primární klíč shoduje s mapperem."""
        for key, mapper_class in self.registry.items():
            primary_key = mapper_class.primary_key
            expected = (primary_key,) if isinstance(primary_key, str) else tuple(primary_key)
            with self.subTest(key=key):
                self.assertEqual(self.static[key].primary_key, expected)

    def test_repository_definitions_pass(self):
        """Exportní dotazy, pohledy a manifest v repozitáři jsou v souladu s importem."""
        self.assertEqual(drift.collect_errors(), [])

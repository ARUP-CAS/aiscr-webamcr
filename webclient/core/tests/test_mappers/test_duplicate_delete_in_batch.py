"""
Testy odhalení opakovaného DELETE téhož záznamu v jedné importní dávce (issue #4637).

Duplicita se porovnává podle rozparsovaného primárního klíče, nikoli podle textu, takže
``vedo-13253`` a ``vedo-013253`` jsou tentýž záznam. Testy procházejí všechny registrované
mappery s prefixovaným primárním klíčem, aby nový prefixovaný mapper nezůstal bez pokrytí.
Existence záznamů v DB je v testech mapperů s bázovou validací nahrazena mockem.
"""

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from core.forms import ImportDataAdminForm
from core.import_data_mappers import (
    ArcheologickyZaznamAkceMapper,
    DistribuceImportIntegrityError,
    DistribuceMapper,
    ImportDataDuplicateInBatchError,
    ImportModelMapper,
    UzivatelNotifikaceProjektMapper,
)
from core.repository_connector import FedoraRepositoryConnector
from core.tests.test_mappers.fixtures import create_dokument_fixture, create_soubor_fixture
from django.test import SimpleTestCase, TestCase
from heslar.models import RuianKatastr

INSERT = ImportDataAdminForm.PERFORMED_ACTION_INSERT
UPDATE = ImportDataAdminForm.PERFORMED_ACTION_UPDATE
DELETE = ImportDataAdminForm.PERFORMED_ACTION_DELETE

USER_ID = 1


def _prefixes(mapper_class) -> tuple:
    """Vrátí prefixy primárního klíče mapperu jako n-tici sladěnou s ``primary_key``."""
    if isinstance(mapper_class.primary_key, str):
        return (mapper_class.primary_key_prefix,)
    return tuple(mapper_class.primary_key_prefix or (None,) * len(mapper_class.primary_key))


def _primary_key_columns(mapper_class) -> tuple:
    """Vrátí sloupce primárního klíče mapperu jako n-tici."""
    if isinstance(mapper_class.primary_key, str):
        return (mapper_class.primary_key,)
    return tuple(mapper_class.primary_key)


def _prefixed_mappers() -> list:
    """Vrátí všechny registrované mappery, jejichž primární klíč má alespoň jeden prefix."""
    return [
        mapper_class
        for _, mapper_class in sorted(ImportModelMapper.get_import_data_mapper_dict().items())
        if any(_prefixes(mapper_class))
    ]


def _row(mapper_class, number: str) -> dict:
    """
    Sestaví řádek obsahující jen primární klíč mapperu.

    Prefixované části dostanou ``<prefix>-<number>``, neprefixované pevný ``ident_cely``.

    :param mapper_class: Testovaný mapper.
    :param number: Číselná část prefixovaného klíče včetně případných úvodních nul.
    """
    return {
        column: f"{prefix}-{number}" if prefix else "C-TX-DUP-000001"
        for column, prefix in zip(_primary_key_columns(mapper_class), _prefixes(mapper_class))
    }


def _uses_base_validation(mapper_class) -> bool:
    """Určí, zda mapper pro DELETE používá bázovou ``ImportModelMapper.import_validation``."""
    return mapper_class is not DistribuceMapper


class PrefixedMapperInventoryTest(SimpleTestCase):
    """Hlídá, že testy níže pokrývají očekávanou množinu prefixovaných mapperů."""

    def test_all_prefixed_mappers_are_discovered(self):
        """Seznam prefixovaných mapperů odpovídá registraci; nový mapper vyžaduje vědomé rozšíření."""
        self.assertEqual(
            {mapper_class.__name__ for mapper_class in _prefixed_mappers()},
            {
                "AkceVedouciMapper",
                "ArcheologickyZaznamKatastrMapper",
                "DistribuceMapper",
                "ExterniOdkazMapper",
                "HeslarDokumentTypMaterialMapper",
                "HeslarHierarchieMapper",
                "HeslarOdkazMapper",
                "HistorieMapper",
                "NalezObjektMapper",
                "NalezPredmetMapper",
                "ProjektKatastrMapper",
                "SouborMapper",
                "TvarMapper",
                "UzivatelNotifikaceProjektMapper",
                "UzivatelSpolupraceMapper",
            },
        )


class PrefixedMapperDuplicateDeleteTest(TestCase):
    """Opakovaný DELETE téhož záznamu se odmítne u všech prefixovaných mapperů s bázovou validací."""

    def _validate(self, mapper_class, number: str, performed_action=DELETE, seen_in_batch=None):
        """Zvaliduje řádek mapperu proti DB, ve které záznam existuje."""
        objects = MagicMock()
        objects.filter.return_value.exists.return_value = True
        with ExitStack() as stack:
            stack.enter_context(patch.object(mapper_class.model_class, "objects", objects))
            if mapper_class is UzivatelNotifikaceProjektMapper:
                # The primary key resolves ``ruian-<kod>`` to a RUIAN object; each kod maps to its own katastr.
                ruian_objects = MagicMock()
                ruian_objects.get.side_effect = lambda kod: RuianKatastr(pk=kod, kod=kod)
                stack.enter_context(patch.object(RuianKatastr, "objects", ruian_objects))
            return mapper_class(_row(mapper_class, number)).import_validation(
                performed_action, USER_ID, seen_in_batch=seen_in_batch
            )

    def _mappers(self) -> list:
        """Vrátí prefixované mappery používající bázovou validaci DELETE."""
        mappers = [mapper_class for mapper_class in _prefixed_mappers() if _uses_base_validation(mapper_class)]
        self.assertTrue(mappers)
        return mappers

    def test_same_key_with_leading_zero_is_rejected(self):
        """``<prefix>-13253`` a ``<prefix>-013253`` jsou tentýž záznam; druhý DELETE se odmítne."""
        for mapper_class in self._mappers():
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, "13253", seen_in_batch=seen)

                with self.assertRaises(ImportDataDuplicateInBatchError) as ctx:
                    self._validate(mapper_class, "013253", seen_in_batch=seen)
                self.assertEqual(ctx.exception.performed_action, DELETE)
                self.assertEqual(ctx.exception.model_name, mapper_class.model_class.__name__)

    def test_identical_key_is_rejected(self):
        """Tentýž zápis klíče dvakrát v dávce se odmítne."""
        for mapper_class in self._mappers():
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, "13253", seen_in_batch=seen)

                with self.assertRaises(ImportDataDuplicateInBatchError):
                    self._validate(mapper_class, "13253", seen_in_batch=seen)

    def test_different_keys_pass(self):
        """Různé záznamy v jedné dávce projdou a oba se zapamatují."""
        for mapper_class in self._mappers():
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, "13253", seen_in_batch=seen)
                self._validate(mapper_class, "13247", seen_in_batch=seen)

                self.assertEqual(len(seen), 2)

    def test_without_batch_state_duplicates_are_not_tracked(self):
        """Bez ``seen_in_batch`` (validace jednoho řádku) se duplicita nekontroluje."""
        for mapper_class in self._mappers():
            with self.subTest(mapper=mapper_class.__name__):
                self._validate(mapper_class, "13253")
                self._validate(mapper_class, "013253")

    def test_update_of_same_key_is_not_rejected(self):
        """Kontrola se týká jen DELETE; opakovaný UPDATE téhož záznamu projde."""
        for mapper_class in self._mappers():
            if not mapper_class.allow_update:
                continue
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, "13253", performed_action=UPDATE, seen_in_batch=seen)
                self._validate(mapper_class, "013253", performed_action=UPDATE, seen_in_batch=seen)


class DistribuceMapperDuplicateDeleteTest(TestCase):
    """``DistribuceMapper`` má vlastní validaci; i ta musí odmítnout duplicitní DELETE s nulami v klíči."""

    @classmethod
    def setUpTestData(cls):
        """Vytvoří dokument a soubor s cestou do Fedory."""
        cls.dokument = create_dokument_fixture(ident_cely="C-TX-DUP-DIST-001")
        cls.soubor = create_soubor_fixture(cls.dokument)

    def setUp(self):
        """Nahradí dotazy do Fedory: distribuce existuje a cesta nekoliduje."""
        for name, value in (("distribution_exists", True), ("find_distribution_path_conflict", None)):
            patcher = patch.object(FedoraRepositoryConnector, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _validate(self, id_value: str, seen: set):
        """Zvaliduje DELETE distribuce ``ocr/alto-xml`` souboru zadaného ``id_value``."""
        row = {"id": id_value, "distribution": "ocr/alto-xml"}
        return DistribuceMapper(row).import_validation(DELETE, USER_ID, seen_in_batch=seen)

    def test_same_key_with_leading_zero_is_rejected(self):
        """``soub-N`` a ``soub-0N`` jsou tentýž soubor; druhý DELETE téže distribuce se odmítne."""
        seen: set = set()
        self._validate(f"soub-{self.soubor.pk}", seen)

        with self.assertRaises(DistribuceImportIntegrityError):
            self._validate(f"soub-0{self.soubor.pk}", seen)


class MultipleClassMapperDuplicateDeleteTest(SimpleTestCase):
    """Více-modelové mappery (bez prefixu) obcházejí bázovou validaci; duplicitní DELETE musí odmítnout také."""

    def _validate(self, ident_cely: str, seen: set):
        """Zvaliduje DELETE akce proti DB, ve které záznam i jeho akce existují."""
        mapper_class = ArcheologickyZaznamAkceMapper
        class_1_model = mapper_class.classes[1][1]
        objects = MagicMock()
        objects.filter.return_value.exists.return_value = True
        with (
            patch.object(mapper_class.model_class, "objects", objects),
            patch.object(class_1_model, "objects", objects),
        ):
            return mapper_class({"ident_cely": ident_cely}).import_validation(DELETE, USER_ID, seen_in_batch=seen)

    def test_same_ident_is_rejected(self):
        """Druhý DELETE téhož ``ident_cely`` v dávce se odmítne."""
        seen: set = set()
        self._validate("C-9000001A", seen)

        with self.assertRaises(ImportDataDuplicateInBatchError):
            self._validate("C-9000001A", seen)

    def test_different_idents_pass(self):
        """Různé záznamy v jedné dávce projdou."""
        seen: set = set()
        self._validate("C-9000001A", seen)
        self._validate("C-9000002A", seen)

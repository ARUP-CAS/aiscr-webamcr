"""
Testy odhalení opakovaného INSERT téhož klíče v jedné importní dávce (issue #4638).

U modelů s přirozeným primárním klíčem (např. ``HeslarDatace.obdobi``) by druhý INSERT téhož
klíče při importu tiše přepsal první záznam, protože ``save()`` s existujícím pk provede UPDATE.
Validace proto musí opakovaný klíč v dávce odmítnout. Testy procházejí všechny registrované
mappery, které INSERT validují bázovou ``ImportModelMapper.import_validation``; existence
záznamů v DB je nahrazena mockem.
"""

import math
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from core.forms import ImportDataAdminForm
from core.import_data_mappers import (
    ImportDataDuplicateInBatchError,
    ImportModelMapper,
    MultipleClassImportModelMapper,
    UzivatelNotifikaceProjektMapper,
)
from django.test import TestCase
from heslar.models import RuianKatastr

INSERT = ImportDataAdminForm.PERFORMED_ACTION_INSERT
UPDATE = ImportDataAdminForm.PERFORMED_ACTION_UPDATE

USER_ID = 1

# Mappers with their own INSERT validation and their own duplicate handling (or none needed).
OWN_INSERT_VALIDATION = {
    "DistribuceMapper",
    "ParadataMapper",
    "SouborMapper",
    "UzivatelNotifikaceMapper",
    "UzivatelOpravneniMapper",
}


def _columns(mapper_class) -> tuple:
    """Vrátí sloupce primárního klíče mapperu jako n-tici."""
    if isinstance(mapper_class.primary_key, str):
        return (mapper_class.primary_key,)
    return tuple(mapper_class.primary_key)


def _prefixes(mapper_class) -> tuple:
    """Vrátí prefixy primárního klíče mapperu sladěné se sloupci klíče."""
    if isinstance(mapper_class.primary_key, str):
        return (mapper_class.primary_key_prefix,)
    return tuple(mapper_class.primary_key_prefix or (None,) * len(mapper_class.primary_key))


def _row(mapper_class, number: str) -> dict:
    """
    Sestaví řádek obsahující jen primární klíč mapperu.

    Prefixované části dostanou ``<prefix>-<number>``. Neprefixované části nesou ``number`` jen
    u klíče bez prefixu (aby se klíče lišily); u složeného klíče s prefixem zůstávají pevné,
    takže ``13253`` a ``013253`` ukazují na tentýž záznam.
    """
    prefixes = _prefixes(mapper_class)
    plain_value = "C-TX-000001" if any(prefixes) else f"C-TX-{number}"
    return {
        column: f"{prefix}-{number}" if prefix else plain_value
        for column, prefix in zip(_columns(mapper_class), prefixes)
    }


def _base_validated_mappers() -> list:
    """Vrátí registrované mappery, jejichž INSERT prochází bázovou validací primárního klíče."""
    return [
        mapper_class
        for _, mapper_class in sorted(ImportModelMapper.get_import_data_mapper_dict().items())
        if mapper_class.__name__ not in OWN_INSERT_VALIDATION
        and not issubclass(mapper_class, MultipleClassImportModelMapper)
    ]


def _multiple_class_mappers() -> list:
    """Vrátí registrované více-modelové mappery."""
    return [
        mapper_class
        for _, mapper_class in sorted(ImportModelMapper.get_import_data_mapper_dict().items())
        if issubclass(mapper_class, MultipleClassImportModelMapper)
    ]


class DuplicateInsertInventoryTest(TestCase):
    """Hlídá, že každý registrovaný mapper je v testech níže pokryt nebo vědomě vynechán."""

    def test_every_mapper_is_covered_or_excluded(self):
        """Mappery mimo bázovou validaci jsou jen ty s vlastní validací INSERT nebo více-modelové."""
        registered = {cls.__name__ for cls in ImportModelMapper.get_import_data_mapper_dict().values()}
        covered = {cls.__name__ for cls in _base_validated_mappers() + _multiple_class_mappers()}
        self.assertEqual(registered - covered, OWN_INSERT_VALIDATION)


class BaseValidatedMapperDuplicateInsertTest(TestCase):
    """Opakovaný INSERT téhož klíče se odmítne u všech mapperů s bázovou validací."""

    def _validate(self, mapper_class, row: dict, performed_action=INSERT, seen_in_batch=None):
        """Zvaliduje řádek mapperu proti DB, ve které záznam (ne)existuje podle akce."""
        objects = MagicMock()
        objects.filter.return_value.exists.return_value = performed_action != INSERT
        with ExitStack() as stack:
            stack.enter_context(patch.object(mapper_class.model_class, "objects", objects))
            if mapper_class is UzivatelNotifikaceProjektMapper:
                # The key resolves ``ruian-<kod>`` to a RUIAN object; each kod maps to its own katastr.
                ruian_objects = MagicMock()
                ruian_objects.get.side_effect = lambda kod: RuianKatastr(pk=kod, kod=kod)
                stack.enter_context(patch.object(RuianKatastr, "objects", ruian_objects))
            return mapper_class(row).import_validation(performed_action, USER_ID, seen_in_batch=seen_in_batch)

    def test_same_key_is_rejected(self):
        """Druhý INSERT téhož klíče v dávce vyvolá ``ImportDataDuplicateInBatchError``."""
        for mapper_class in _base_validated_mappers():
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, _row(mapper_class, "13253"), seen_in_batch=seen)

                with self.assertRaises(ImportDataDuplicateInBatchError) as ctx:
                    self._validate(mapper_class, _row(mapper_class, "13253"), seen_in_batch=seen)
                self.assertEqual(ctx.exception.performed_action, INSERT)
                self.assertEqual(ctx.exception.model_name, mapper_class.model_class.__name__)

    def test_same_prefixed_key_with_leading_zero_is_rejected(self):
        """U prefixovaných klíčů jsou ``<prefix>-13253`` a ``<prefix>-013253`` tentýž záznam."""
        prefixed = [mapper_class for mapper_class in _base_validated_mappers() if any(_prefixes(mapper_class))]
        self.assertTrue(prefixed)
        for mapper_class in prefixed:
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, _row(mapper_class, "13253"), seen_in_batch=seen)

                with self.assertRaises(ImportDataDuplicateInBatchError):
                    self._validate(mapper_class, _row(mapper_class, "013253"), seen_in_batch=seen)

    def test_different_keys_pass(self):
        """Různé klíče v jedné dávce projdou."""
        for mapper_class in _base_validated_mappers():
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, _row(mapper_class, "13253"), seen_in_batch=seen)
                self._validate(mapper_class, _row(mapper_class, "13247"), seen_in_batch=seen)

                self.assertEqual(len(seen), 2)

    def test_without_batch_state_duplicates_are_not_tracked(self):
        """Bez ``seen_in_batch`` (validace jednoho řádku) se duplicita nekontroluje."""
        for mapper_class in _base_validated_mappers():
            with self.subTest(mapper=mapper_class.__name__):
                self._validate(mapper_class, _row(mapper_class, "13253"))
                self._validate(mapper_class, _row(mapper_class, "13253"))

    def test_update_of_same_key_is_not_rejected(self):
        """Kontrola se týká jen INSERT; opakovaný UPDATE téhož záznamu projde."""
        for mapper_class in _base_validated_mappers():
            if not mapper_class.allow_update:
                continue
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, _row(mapper_class, "13253"), UPDATE, seen_in_batch=seen)
                self._validate(mapper_class, _row(mapper_class, "13253"), UPDATE, seen_in_batch=seen)

    def test_empty_key_is_not_tracked(self):
        """Řádky s prázdným klíčem (NaN z CSV) se jako duplicity neoznačí."""
        single_key = [
            mapper_class
            for mapper_class in _base_validated_mappers()
            if isinstance(mapper_class.primary_key, str) and not mapper_class.require_primary_key_value
        ]
        self.assertTrue(single_key)
        for mapper_class in single_key:
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                row = {mapper_class.primary_key: math.nan}
                self._validate(mapper_class, row.copy(), seen_in_batch=seen)
                self._validate(mapper_class, row.copy(), seen_in_batch=seen)

                self.assertEqual(seen, set())


class MultipleClassMapperDuplicateInsertTest(TestCase):
    """Více-modelové mappery obcházejí bázovou validaci; opakovaný ``ident_cely`` musí odmítnout také."""

    def _validate(self, mapper_class, ident_cely: str, seen: set):
        """Zvaliduje INSERT proti DB, ve které záznam neexistuje."""
        objects = MagicMock()
        objects.filter.return_value.exists.return_value = False
        with patch.object(mapper_class.model_class, "objects", objects):
            return mapper_class({"ident_cely": ident_cely}).import_validation(INSERT, USER_ID, seen_in_batch=seen)

    def test_same_ident_is_rejected(self):
        """Druhý INSERT téhož ``ident_cely`` v dávce se odmítne."""
        mappers = _multiple_class_mappers()
        self.assertTrue(mappers)
        for mapper_class in mappers:
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, "C-9000001A", seen)

                with self.assertRaises(ImportDataDuplicateInBatchError):
                    self._validate(mapper_class, "C-9000001A", seen)

    def test_different_idents_pass(self):
        """Různé ``ident_cely`` v jedné dávce projdou."""
        for mapper_class in _multiple_class_mappers():
            with self.subTest(mapper=mapper_class.__name__):
                seen: set = set()
                self._validate(mapper_class, "C-9000001A", seen)
                self._validate(mapper_class, "C-9000002A", seen)

                self.assertEqual(len(seen), 2)

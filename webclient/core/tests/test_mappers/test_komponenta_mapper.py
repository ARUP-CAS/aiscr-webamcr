from core.constants import DOKUMENT_CAST_RELATION_TYPE
from core.forms import ImportDataAdminForm
from core.import_data_mappers import (
    ImportDataError,
    ImportDataIncorrectStructureError,
    ImportDataMissingReferencedValueError,
    KomponentaMapper,
    LookupImportField,
)
from core.tests.test_mappers.fixtures import create_dokument_fixture
from dj.models import DokumentacniJednotka
from django.test import TestCase
from dokument.models import DokumentCast
from komponenta.models import Komponenta, KomponentaVazby

INSERT = ImportDataAdminForm.PERFORMED_ACTION_INSERT
UPDATE = ImportDataAdminForm.PERFORMED_ACTION_UPDATE

VALID_ROW = {
    "ident_cely": "C-AZ-999999999-D01-K001",
    "jistota": "true",
    "presna_datace": "středověk",
    "poznamka": "test",
    "vazba": "C-AZ-999999999-D01",
    "obdobi": "HES-OBDOBI-001",
    "areal": "HES-AREAL-001",
}

MAP_SAFE_ROW = {
    "ident_cely": "C-AZ-999999999-D01-K001",
    "jistota": "true",
    "presna_datace": "středověk",
    "poznamka": "test",
    "vazba": None,
    "obdobi": None,
    "areal": None,
}


class KomponentaMapperInvalidStructureTest(TestCase):
    """Testy pro KomponentaMapper — neplatná struktura dat."""

    def test_unknown_column_raises_error(self):
        """map() vyvolá ImportDataIncorrectStructureError při neznámém sloupci."""
        row = VALID_ROW.copy()
        row["neznamy_sloupec"] = "hodnota"
        mapper = KomponentaMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureError):
            mapper.map(INSERT, serialize=True, include_primary_key=True)

    def test_missing_ident_cely_raises_error(self):
        """map() vyvolá ImportDataIncorrectStructureError při chybějícím sloupci ident_cely."""
        row = VALID_ROW.copy()
        del row["ident_cely"]
        mapper = KomponentaMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureError):
            mapper.map(INSERT, serialize=True, include_primary_key=True)

    def test_missing_vazba_raises_error(self):
        """map() vyvolá ImportDataIncorrectStructureError při chybějícím sloupci vazba."""
        row = VALID_ROW.copy()
        del row["vazba"]
        mapper = KomponentaMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureError):
            mapper.map(INSERT, serialize=True, include_primary_key=True)

    def test_empty_dict_raises_error(self):
        """map() vyvolá ImportDataIncorrectStructureError pro prázdný slovník."""
        mapper = KomponentaMapper({})
        with self.assertRaises(ImportDataIncorrectStructureError):
            mapper.map(INSERT, serialize=True, include_primary_key=True)

    def test_unknown_column_in_update_raises_error(self):
        """_check_column_structure() UPDATE vyvolá ImportDataIncorrectStructureError při neznámém sloupci."""
        row = VALID_ROW.copy()
        row["neznamy_sloupec"] = "hodnota"
        mapper = KomponentaMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureError):
            mapper._check_column_structure(UPDATE, include_primary_key=True)


class KomponentaMapperCheckRequiredFieldsTest(TestCase):
    """Testy pro KomponentaMapper.check_required_fields — bez DB."""

    def test_ident_cely_none_raises_error(self):
        """check_required_fields() vyvolá ImportDataError, pokud je ident_cely None (not null)."""
        row = VALID_ROW.copy()
        row["ident_cely"] = None
        mapper = KomponentaMapper(row)
        with self.assertRaises(ImportDataError):
            mapper.check_required_fields(INSERT)

    def test_poznamka_none_passes(self):
        """check_required_fields() projde bez výjimky, pokud je poznamka None (nullable pole)."""
        row = VALID_ROW.copy()
        row["poznamka"] = None
        mapper = KomponentaMapper(row)
        mapper.check_required_fields(INSERT)

    def test_obdobi_none_passes(self):
        """check_required_fields() projde bez výjimky, pokud je obdobi None (nullable FK)."""
        row = VALID_ROW.copy()
        row["obdobi"] = None
        mapper = KomponentaMapper(row)
        mapper.check_required_fields(INSERT)


class KomponentaMapperMapValidTest(TestCase):
    """Testy pro KomponentaMapper — platný dataset pro map()."""

    def test_map_returns_dict(self):
        """map() vrátí slovník pro platný řádek."""
        mapper = KomponentaMapper(MAP_SAFE_ROW.copy())
        result = mapper.map(INSERT, serialize=True, include_primary_key=True)
        self.assertIsInstance(result, dict)

    def test_map_includes_all_expected_keys(self):
        """map() vrátí všechny očekávané klíče."""
        mapper = KomponentaMapper(MAP_SAFE_ROW.copy())
        result = mapper.map(INSERT, serialize=True, include_primary_key=True)
        expected_keys = {"ident_cely", "jistota", "presna_datace", "poznamka", "vazba", "obdobi", "areal"}
        self.assertEqual(set(result.keys()), expected_keys)


class KomponentaMapperVazbaTest(TestCase):
    """Testy vazby komponenty na část dokumentu (issue #4656, případ 1b)."""

    def setUp(self):
        """Vytvoří dokument s jednou částí."""
        dokument = create_dokument_fixture("C-TX-000000001")
        self.dokument_cast = DokumentCast(
            ident_cely=f"{dokument.ident_cely}-D001",
            dokument=dokument,
            komponenty=KomponentaVazby.objects.create(typ_vazby=DOKUMENT_CAST_RELATION_TYPE),
        )
        self.dokument_cast.suppress_signal = True
        self.dokument_cast.save()

    def _map_vazba(self, vazba):
        """Namapuje řádek UPDATE jen s klíčem a vazbou a vrátí instanci vazby."""
        mapper = KomponentaMapper({"ident_cely": "C-TX-000000001-K001", "vazba": vazba})
        return mapper.map(UPDATE, instance_values=True, include_primary_key=True)["vazba"]

    def test_existing_dokument_cast_is_resolved(self):
        """Existující část dokumentu se převede na její vazbu komponent."""
        self.assertEqual(self._map_vazba(self.dokument_cast.ident_cely), self.dokument_cast.komponenty)

    def test_missing_reference_is_reported_as_row_error(self):
        """Neexistující odkaz vyvolá chybu řádku, ne ``DoesNotExist`` nebo ``AttributeError``."""
        cases = {
            "neexistující část dokumentu": "C-TX-000000001-D009",
            "komponenta místo části dokumentu": "C-TX-000000001-K001",
            "neexistující dokument": "C-TX-000000002-D001",
            "neexistující dokumentační jednotka": "C-202400001A-D01",
            "neznámý tvar identifikátoru": "nesmysl",
        }
        for label, vazba in cases.items():
            with self.subTest(label):
                with self.assertRaises(ImportDataMissingReferencedValueError):
                    self._map_vazba(vazba)

    def test_owner_from_earlier_row_of_batch_is_accepted(self):
        """Odkaz na záznam vkládaný dřívějším řádkem dávky projde a zastoupí ho neuložená vazba komponent."""
        pending = [
            DokumentCast(ident_cely="C-TX-000000001-D002", dokument=self.dokument_cast.dokument),
            DokumentCast(ident_cely="C-TX-000000002-D001"),
            DokumentacniJednotka(ident_cely="C-202400001A-D01"),
        ]
        LookupImportField.clear_cache()
        LookupImportField.set_records(pending)
        self.addCleanup(LookupImportField.clear_cache)
        self.addCleanup(LookupImportField.clear_records)

        for record in pending:
            with self.subTest(record.ident_cely):
                vazba = self._map_vazba(record.ident_cely)
                self.assertIsInstance(vazba, KomponentaVazby)
                self.assertIsNone(vazba.pk)

    def test_komponenta_from_earlier_row_is_not_accepted_as_owner(self):
        """Komponenta z téže dávky nemůže být vlastníkem jiné komponenty."""
        LookupImportField.clear_cache()
        LookupImportField.set_records([Komponenta(ident_cely="C-TX-000000001-K002")])
        self.addCleanup(LookupImportField.clear_cache)
        self.addCleanup(LookupImportField.clear_records)

        with self.assertRaises(ImportDataMissingReferencedValueError):
            self._map_vazba("C-TX-000000001-K002")

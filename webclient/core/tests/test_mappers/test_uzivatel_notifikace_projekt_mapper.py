from unittest.mock import patch

from core.constants import ROLE_BADATEL_ID
from core.forms import ImportDataAdminForm
from core.import_data_mappers import (
    ImportDataError,
    ImportDataIncorrectStructureContentObjectError,
    UzivatelNotifikaceProjektMapper,
)
from cron.tests._import_test_fixtures import create_heslar_fixtures, create_organizace, create_ruian_with_pian
from django.contrib.auth.models import Group
from django.test import TestCase
from uzivatel.models import User

INSERT = ImportDataAdminForm.PERFORMED_ACTION_INSERT
DELETE = ImportDataAdminForm.PERFORMED_ACTION_DELETE

VALID_ROW_IMPORT = {
    "uzivatel": "U-000001",
    "ruian": "123456",
}

VALID_ROW_JOB = {
    "uzivatel": "U-000001",
    "content_type": "ruian.ruiankatastr",
    "object_id": "123456",
}


class UzivatelNotifikaceProjektMapperInvalidStructureTest(TestCase):
    """Testy pro UzivatelNotifikaceProjektMapper — neplatná struktura dat."""

    def test_unknown_column_raises_error(self):
        """_check_column_structure() vyvolá ImportDataIncorrectStructureContentObjectError při neznámém sloupci."""
        row = VALID_ROW_IMPORT.copy()
        row["neznamy_sloupec"] = "hodnota"
        mapper = UzivatelNotifikaceProjektMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureContentObjectError):
            mapper._check_column_structure(INSERT)

    def test_missing_uzivatel_raises_error(self):
        """_check_column_structure() vyvolá ImportDataIncorrectStructureContentObjectError při chybějícím uzivatel."""
        row = {"ruian": "123456"}
        mapper = UzivatelNotifikaceProjektMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureContentObjectError):
            mapper._check_column_structure(INSERT)

    def test_missing_ruian_raises_error(self):
        """_check_column_structure() vyvolá ImportDataIncorrectStructureContentObjectError při chybějícím ruian."""
        row = {"uzivatel": "U-000001"}
        mapper = UzivatelNotifikaceProjektMapper(row)
        with self.assertRaises(ImportDataIncorrectStructureContentObjectError):
            mapper._check_column_structure(INSERT)

    def test_empty_dict_raises_error(self):
        """_check_column_structure() vyvolá ImportDataIncorrectStructureContentObjectError pro prázdný slovník."""
        mapper = UzivatelNotifikaceProjektMapper({})
        with self.assertRaises(ImportDataIncorrectStructureContentObjectError):
            mapper._check_column_structure(INSERT)

    def test_valid_import_row_passes(self):
        """_check_column_structure() projde bez výjimky pro platný import formát (uzivatel + ruian)."""
        mapper = UzivatelNotifikaceProjektMapper(VALID_ROW_IMPORT.copy())
        mapper._check_column_structure(INSERT)

    def test_valid_job_row_passes(self):
        """_check_column_structure() projde bez výjimky pro platný job formát (uzivatel + content_type + object_id)."""
        mapper = UzivatelNotifikaceProjektMapper(VALID_ROW_JOB.copy())
        mapper._check_column_structure(INSERT)


class UzivatelNotifikaceProjektMapperContentTypeTest(TestCase):
    """Testy pro UzivatelNotifikaceProjektMapper.map — kontrola zadaného ``content_type``."""

    @classmethod
    def setUpTestData(cls):
        """Vytvoří katastr a uživatele pro mapování řádku v job formátu."""
        with patch(
            "core.repository_connector.FedoraRepositoryConnector.check_container_deleted_or_not_exists",
            return_value=True,
        ), patch("xml_generator.models.ModelWithMetadata.save_metadata", lambda *a, **kw: None):
            Group.objects.get_or_create(id=ROLE_BADATEL_ID, defaults={"name": "badatel"})
            heslars = create_heslar_fixtures("o7")
            cls.katastr, _ = create_ruian_with_pian("o7", "P-0001-907001", heslars)
            cls.user = User.objects.create_user(  # type: ignore[attr-defined]
                email="notifikace-o7@example.cz",
                password="pass",
                organizace=create_organizace("o7", heslars),
                ident_cely="U-O7-001",
            )

    def _job_row(self, content_type):
        """
        Vrátí řádek v job formátu pro katastr z fixtures.

        :param content_type: Hodnota sloupce ``content_type``.
        :return: Slovník řádku.
        """
        return {"uzivatel": self.user.ident_cely, "content_type": content_type, "object_id": str(self.katastr.kod)}

    def test_mismatching_content_type_is_rejected(self):
        """map() odmítne řádek, jehož ``content_type`` neodpovídá typu objektu podle kódu RÚIAN."""
        with self.assertRaises(ImportDataError):
            UzivatelNotifikaceProjektMapper(self._job_row("auth.group")).map(INSERT)

    def test_matching_content_type_passes(self):
        """map() přijme řádek se shodným ``content_type`` (opětovný import exportu)."""
        result = UzivatelNotifikaceProjektMapper(self._job_row("heslar.ruiankatastr")).map(INSERT)

        self.assertEqual(result["content_type"], "heslar.ruiankatastr")

from core.import_data_mappers import FileNameImportField, ImportDataError
from django.test import SimpleTestCase


class FileNameImportFieldTest(SimpleTestCase):
    """Testy sdíleného pravidla názvu souboru v ``FileNameImportField`` (import souborů)."""

    def test_unsafe_filename_rejected(self):
        """Uvozovky a konce řádků se u souboru odmítnou stejně jako cesta a úvodní tečka."""
        for nazev in ("sub/file.pdf", "a\\b.pdf", ".hidden.pdf", "..", 'a"b.pdf', "a\r\nb.pdf"):
            with self.subTest(nazev=nazev):
                with self.assertRaises(ImportDataError):
                    FileNameImportField().value = nazev

    def test_plain_filename_accepted(self):
        """Prostý název projde beze změny."""
        field = FileNameImportField()
        field.value = "nalez 01.pdf"
        self.assertEqual(field.value, "nalez 01.pdf")

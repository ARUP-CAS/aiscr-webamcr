"""Testy sdíleného parsování prefixovaného primárního klíče ``<prefix>-<číslo>``."""

from core.import_data_mappers import (
    HeslarDokumentTypMaterialMapper,
    ImportDataIncorrectPrimaryKeyFormatError,
    ImportModelMapper,
    PrefixedPrimaryKeyImportField,
    parse_prefixed_primary_key,
)
from django.test import SimpleTestCase

PREFIX = "hdtm"


class ParsePrefixedPrimaryKeyTest(SimpleTestCase):
    """Pole importu i validační parsery čtou klíč stejnou funkcí, takže stejná buňka dopadne všude stejně."""

    def parsers(self):
        """Vrátí všechna tři místa, která čtou prefixovaný klíč, jako dvojice ``(název, funkce)``."""
        field = PrefixedPrimaryKeyImportField(PREFIX)
        return (
            ("helper", lambda value: parse_prefixed_primary_key(value, PREFIX)),
            ("field", field._process_value),
            ("parse_primary_key", HeslarDokumentTypMaterialMapper._parse_primary_key),
            (
                "parse_primary_key_custom_prefix",
                lambda value: ImportModelMapper._parse_primary_key_custom_prefix(value, PREFIX),
            ),
        )

    def test_key_with_surrounding_whitespace_is_accepted_everywhere(self):
        """Mezery před nebo za klíčem se ignorují ve všech parserech, ne jen v importním poli."""
        for value in ("hdtm-769", " hdtm-769", "hdtm-769 ", "  hdtm-769\t"):
            for name, parse in self.parsers():
                with self.subTest(value=value, parser=name):
                    self.assertEqual(parse(value), 769)

    def test_malformed_key_raises_typed_error_everywhere(self):
        """Neplatný tvar vyvolá ve všech parserech ``ImportDataIncorrectPrimaryKeyFormatError``, ne ``ValueError``."""
        for value in ("hdtm-", "hdtm-7x", "hdtm-1.5", "other-769", "hdtm769", ""):
            for name, parse in self.parsers():
                with self.subTest(value=value, parser=name):
                    with self.assertRaises(ImportDataIncorrectPrimaryKeyFormatError):
                        parse(value)

    def test_prefix_is_matched_literally(self):
        """Prefix s regulárním znakem se bere doslovně, ne jako vzor."""
        self.assertEqual(parse_prefixed_primary_key("a.b-5", "a.b"), 5)
        with self.assertRaises(ImportDataIncorrectPrimaryKeyFormatError):
            parse_prefixed_primary_key("axb-5", "a.b")

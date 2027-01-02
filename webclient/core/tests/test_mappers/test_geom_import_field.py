from adb.models import VyskovyBod
from core.import_data_mappers import GeomImportField, ImportDataError, ImportModelMapper
from django.contrib.gis.geos import GEOSGeometry
from django.test import SimpleTestCase
from dokument.models import DokumentExtraData
from pas.models import SamostatnyNalez
from pian.models import Pian
from projekt.models import Projekt


class GeomImportFieldTest(SimpleTestCase):
    """Testy převodu textové hodnoty na geometrii v ``GeomImportField``."""

    def test_malformed_value_raises_import_data_error(self):
        """Text, který GEOS ani GDAL nepřečte, vyvolá chybu řádku místo pádu validace."""
        for value in ("NOT A GEOMETRY", "POINT(1 2", '{"type":1}'):
            with self.subTest(value=value):
                field = GeomImportField(4326)
                with self.assertRaises(ImportDataError):
                    field.value = value

    def test_valid_wkt_returns_geometry(self):
        """Platné WKT se převede na geometrii se SRID pole."""
        field = GeomImportField(4326)
        field.value = "SRID=4326;POINT(14.5 50.0)"
        self.assertIsInstance(field.value, GEOSGeometry)
        self.assertEqual(field.value.srid, 4326)

    def test_only_vyskovy_bod_accepts_3d_geometry(self):
        """3D geometrii přijme jen výškový bod, ostatní modely ji odmítnou už ve validaci (issue #4656, případ 1c)."""
        cases = [(VyskovyBod, "geom", 3)] + [
            (model, field_name, 2)
            for model in (DokumentExtraData, Pian, Projekt, SamostatnyNalez)
            for field_name in ("geom", "geom_sjtsk")
        ]
        values = {2: "POINT (14.787219 50.148305)", 3: "POINT Z (14.787219 50.148305 251.5)"}
        for model, field_name, expected in cases:
            for dimension, value in values.items():
                with self.subTest(model=model.__name__, field=field_name, dimension=dimension):
                    field = ImportModelMapper._import_field_for_model_field(model, field_name)
                    if dimension == expected:
                        field.value = value
                        self.assertEqual(field.value.hasz, expected == 3)
                    else:
                        with self.assertRaises(ImportDataError) as caught:
                            field.value = value
                        self.assertEqual(
                            caught.exception.message_id, "core_admin.GeomImportField.message.invalid_dimension"
                        )

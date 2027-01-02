from unittest.mock import patch

from arch_z.models import Akce, ExterniOdkaz
from core.constants import DOKUMENT_RELATION_TYPE, SN_ZAPSANY
from core.forms import ImportDataAdminForm
from core.import_data_mappers import (
    DistribuceMapper,
    DokumentacniJednotkaMapper,
    DokumentMapper,
    ImportDataCascadeDeletedInBatchError,
    ImportDataError,
    ImportModelMapper,
    KomponentaMapper,
    NalezPredmetMapper,
    SouborMapper,
    UzivatelNotifikaceMapper,
    UzivatelOpravneniMapper,
)
from core.models import Soubor, SouborVazby
from cron.tests._import_test_fixtures import create_akce, create_specifikace_data
from cron.tests._run_data_import_mapper_base import RunDataImportMapperTestBase
from django.db import models
from dokument.models import Dokument, DokumentCast, DokumentExtraData
from heslar.hesla import HESLAR_LOKALITA_DRUH, HESLAR_LOKALITA_TYP
from heslar.models import Heslar
from historie.models import Historie, HistorieVazby
from komponenta.models import Komponenta, KomponentaVazby
from lokalita.models import Lokalita
from nalez.models import NalezPredmet
from pas.models import SamostatnyNalez
from projekt.models import Projekt
from uzivatel.models import Organizace, Osoba, User
from xml_generator.models import ModelWithMetadata

UPDATE = ImportDataAdminForm.PERFORMED_ACTION_UPDATE
DELETE = ImportDataAdminForm.PERFORMED_ACTION_DELETE
# Skutečná metoda uložená dřív, než ji základ testů nahradí patchem.
RECORD_DELETION = ModelWithMetadata.record_deletion


class ValidateRecordFieldsTest(RunDataImportMapperTestBase):
    """Validace polí nastavených řádkem proti pravidlům modelu (``ImportModelMapper._validate_record_fields``)."""

    def assert_rejected(self, record, row_fields, batch_unique_keys=None):
        """
        Ověří, že validace polí záznam odmítne.

        :param record: Validovaná instance modelu.
        :param row_fields: Pole, která nastavuje importovaný řádek.
        :param batch_unique_keys: Klíče unikátních hodnot z dřívějších řádků dávky.
        """
        with self.assertRaises(ImportDataError):
            ImportModelMapper._validate_record_fields(record, row_fields, batch_unique_keys or {})

    def test_validator_without_db_constraint_rejects_value(self):
        """Rok vzniku mimo 1900–2050 hlídá jen validátor modelu, bez kontroly by se uložil."""
        self.dokument.rok_vzniku = 1800
        self.assert_rejected(self.dokument, {"rok_vzniku"})

    def test_check_constraint_rejects_value(self):
        """Hodnota porušující check constraint se odmítne už ve validaci."""
        self.assert_rejected(DokumentExtraData(dokument=self.dokument, duveryhodnost=150), {"duveryhodnost"})

    def test_required_field_rejects_none(self):
        """Povinné pole nastavené řádkem na prázdnou hodnotu se odmítne."""
        self.dokument.stav = None
        self.assert_rejected(self.dokument, {"stav"})

    def test_unique_value_existing_in_database_is_rejected(self):
        """Unikátní hodnota, kterou už má jiný záznam v DB, se odmítne."""
        self.assert_rejected(User(email=self.user.email, ident_cely="U-VAL-001"), {"email"})

    def test_unique_value_repeated_in_batch_is_rejected(self):
        """Druhý záznam dávky se stejnou unikátní hodnotou se odmítne, i když v DB ještě není."""
        batch_unique_keys = {}
        first = User(email="novy@example.cz", ident_cely="U-VAL-002")
        ImportModelMapper._validate_record_fields(first, {"email"}, batch_unique_keys)
        self.assert_rejected(User(email="novy@example.cz", ident_cely="U-VAL-003"), {"email"}, batch_unique_keys)

    def test_same_record_repeating_unique_value_in_batch_passes(self):
        """Dva řádky aktualizující tentýž záznam na stejnou unikátní hodnotu se neodmítnou jako duplicita."""
        batch_unique_keys = {}
        self.user.email = "zmeneny@example.cz"
        ImportModelMapper._validate_record_fields(self.user, {"email"}, batch_unique_keys)
        ImportModelMapper._validate_record_fields(self.user, {"email"}, batch_unique_keys)

    def _move_user_email(self, new_email, batch_unique_keys, batch_written_keys):
        """
        Zvaliduje dřívější řádek dávky, který změní e-mail ``self.user``.

        :param new_email: Nový e-mail uživatele.
        :param batch_unique_keys: Klíče unikátních hodnot dávky.
        :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dávkou.
        """
        moved_user = User.objects.get(pk=self.user.pk)
        moved_user.email = new_email
        ImportModelMapper._validate_record_fields(moved_user, {"email"}, batch_unique_keys, batch_written_keys)

    def test_unique_value_released_by_earlier_row_passes(self):
        """E-mail, který dřívější řádek dávky uvolnil změnou svého držitele, může převzít jiný uživatel."""
        batch_unique_keys, batch_written_keys = {}, {}
        released_email = self.user.email
        self._move_user_email("presunuty@example.cz", batch_unique_keys, batch_written_keys)
        self.other_user.email = released_email
        ImportModelMapper._validate_record_fields(self.other_user, {"email"}, batch_unique_keys, batch_written_keys)

    def test_unique_value_moved_back_by_earlier_row_is_rejected(self):
        """E-mail, který držitel v dávce změnil a pak zase vrátil, zůstává obsazený."""
        batch_unique_keys, batch_written_keys = {}, {}
        original_email = self.user.email
        self._move_user_email("docasny@example.cz", batch_unique_keys, batch_written_keys)
        self._move_user_email(original_email, batch_unique_keys, batch_written_keys)
        self.other_user.email = original_email
        with self.assertRaises(ImportDataError):
            ImportModelMapper._validate_record_fields(self.other_user, {"email"}, batch_unique_keys, batch_written_keys)

    def test_released_unique_value_taken_twice_is_rejected(self):
        """Uvolněný e-mail smí v dávce převzít jen jeden záznam, druhý se odmítne jako duplicita."""
        batch_unique_keys, batch_written_keys = {}, {}
        released_email = self.user.email
        self._move_user_email("presunuty@example.cz", batch_unique_keys, batch_written_keys)
        self.other_user.email = released_email
        ImportModelMapper._validate_record_fields(self.other_user, {"email"}, batch_unique_keys, batch_written_keys)
        with self.assertRaises(ImportDataError):
            ImportModelMapper._validate_record_fields(
                User(email=released_email, ident_cely="U-VAL-004"), {"email"}, batch_unique_keys, batch_written_keys
            )

    def _rename_osoba(self, pk, jmeno, prijmeni, batch_unique_keys, batch_written_keys):
        """
        Zvaliduje řádek dávky, který změní jméno a příjmení existující osoby (``UniqueConstraint`` ``jmeno, prijmeni``).

        :param pk: Primární klíč měněné osoby.
        :param jmeno: Nové jméno.
        :param prijmeni: Nové příjmení.
        :param batch_unique_keys: Klíče unikátních hodnot dávky.
        :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dávkou.
        """
        osoba = Osoba.objects.get(pk=pk)
        osoba.jmeno, osoba.prijmeni = jmeno, prijmeni
        ImportModelMapper._validate_record_fields(osoba, {"jmeno", "prijmeni"}, batch_unique_keys, batch_written_keys)

    def _create_other_osoba(self):
        """
        Vytvoří druhou osobu, která může převzít jméno první.

        :return: Nová osoba.
        """
        osoba = Osoba(
            ident_cely="OS-991002", jmeno="Jina", prijmeni="Osoba", vypis="Osoba J.", vypis_cely="Osoba, Jina"
        )
        osoba.suppress_signal = True
        osoba.save()
        return osoba

    def test_unique_constraint_released_by_earlier_row_passes(self):
        """Dvojici jméno a příjmení (``UniqueConstraint``), kterou dřívější řádek uvolnil, může převzít jiná osoba."""
        other = self._create_other_osoba()
        batch_unique_keys, batch_written_keys = {}, {}
        self._rename_osoba(self.osoba.pk, "Presunuta", "Osoba", batch_unique_keys, batch_written_keys)
        self._rename_osoba(other.pk, self.osoba.jmeno, self.osoba.prijmeni, batch_unique_keys, batch_written_keys)

    def test_unique_constraint_not_released_is_rejected(self):
        """Dvojice jméno a příjmení, kterou drží jiná osoba a žádný řádek ji neuvolnil, se odmítne."""
        other = self._create_other_osoba()
        with self.assertRaises(ImportDataError):
            self._rename_osoba(other.pk, self.osoba.jmeno, self.osoba.prijmeni, {}, {})

    def test_unique_constraint_moved_back_by_earlier_row_is_rejected(self):
        """Dvojice, kterou držitel v dávce změnil a pak vrátil, zůstává obsazená."""
        other = self._create_other_osoba()
        batch_unique_keys, batch_written_keys = {}, {}
        self._rename_osoba(self.osoba.pk, "Docasna", "Osoba", batch_unique_keys, batch_written_keys)
        self._rename_osoba(self.osoba.pk, self.osoba.jmeno, self.osoba.prijmeni, batch_unique_keys, batch_written_keys)
        with self.assertRaises(ImportDataError):
            self._rename_osoba(other.pk, self.osoba.jmeno, self.osoba.prijmeni, batch_unique_keys, batch_written_keys)

    def test_check_constraint_is_not_exempted_by_released_values(self):
        """Porušený check constraint se odmítne, i když řádek zároveň přebírá uvolněnou unikátní hodnotu."""
        batch_unique_keys, batch_written_keys = {}, {}
        released_email = self.user.email
        self._move_user_email("presunuty@example.cz", batch_unique_keys, batch_written_keys)
        self.other_user.email = released_email
        with patch.object(
            User,
            "get_constraints",
            lambda user: [
                (User, [models.CheckConstraint(condition=models.Q(email__isnull=True), name="tmp_email_is_null")])
            ],
        ):
            with self.assertRaises(ImportDataError):
                ImportModelMapper._validate_record_fields(
                    self.other_user, {"email"}, batch_unique_keys, batch_written_keys
                )

    def test_choices_are_not_checked(self):
        """Kód mimo choices modelu projde, protože ho uložená data i aplikace používají (typ_zmeny IMP)."""
        ImportModelMapper._validate_record_fields(Historie(typ_zmeny="IMP"), {"typ_zmeny"}, {})

    def test_empty_string_in_required_field_passes(self):
        """Prázdný řetězec projde: ``blank`` je omezení formulářů, DB ho přijme (např. typ_vazby '')."""
        ImportModelMapper._validate_record_fields(KomponentaVazby(typ_vazby=""), {"typ_vazby"}, {})

    def test_constraint_over_reference_to_unsaved_batch_record_passes(self):
        """Projektová akce s projektem z téže dávky (ještě bez primárního klíče) projde ``akce_typ_check``."""
        akce = Akce(typ=Akce.TYP_AKCE_PROJEKTOVA, projekt=Projekt(ident_cely="C-202499999"))
        ImportModelMapper._validate_record_fields(akce, {"typ", "projekt"}, {})

    def test_constraint_over_empty_reference_is_rejected(self):
        """Projektová akce bez projektu dál porušuje ``akce_typ_check``."""
        self.assert_rejected(Akce(typ=Akce.TYP_AKCE_PROJEKTOVA, projekt=None), {"typ", "projekt"})

    def test_partial_update_violating_check_constraint_is_rejected(self):
        """Projekt přidaný části dokumentu, která už má AZ, poruší ``dokument_cast_vazba_check`` (#4656, 3b)."""
        self.dokument_cast.refresh_from_db()
        self.dokument_cast.projekt = self.projekt
        self.assert_rejected(self.dokument_cast, {"projekt"})

        DokumentCast.objects.filter(pk=self.dokument_cast.pk).update(archeologicky_zaznam=None)
        self.dokument_cast.refresh_from_db()
        self.dokument_cast.projekt = self.projekt
        ImportModelMapper._validate_record_fields(self.dokument_cast, {"projekt"}, {})

    def test_partial_update_violating_unique_together_is_rejected(self):
        """Změna samotného hesla na hodnotu z téhož hesláře poruší ``unique_together`` (#4656, 3a)."""
        taken = self.extra_heslars["obdobi"]
        heslar = Heslar(ident_cely="HES-VAL-3A", heslo="volné", heslo_en="free", zkratka="3A")
        heslar.nazev_heslare = taken.nazev_heslare
        Heslar.objects.bulk_create([heslar])
        heslar = Heslar.objects.get(ident_cely="HES-VAL-3A")
        heslar.heslo = taken.heslo
        self.assert_rejected(heslar, {"heslo"})

        heslar.heslo = "jiné volné"
        ImportModelMapper._validate_record_fields(heslar, {"heslo"}, {})

    def test_partial_update_may_take_pair_released_by_earlier_row(self):
        """Dvojici uvolněnou změnou samotného příjmení může převzít řádek, který také mění jen příjmení."""
        other = self._create_other_osoba()
        Osoba.objects.filter(pk=other.pk).update(jmeno=self.osoba.jmeno)
        batch_unique_keys, batch_written_keys = {}, {}
        for pk, prijmeni in ((self.osoba.pk, "Uvolnene"), (other.pk, self.osoba.prijmeni)):
            osoba = Osoba.objects.get(pk=pk)
            osoba.prijmeni = prijmeni
            ImportModelMapper._validate_record_fields(osoba, {"prijmeni"}, batch_unique_keys, batch_written_keys)

    def test_fields_not_set_by_row_are_not_checked(self):
        """Neplatná hodnota v poli, které řádek nenastavuje, řádek neodmítne."""
        self.dokument.rok_vzniku = 1800
        ImportModelMapper._validate_record_fields(self.dokument, {"popis"}, {})


class ValidateRecordDeletionTest(RunDataImportMapperTestBase):
    """Kontrola odkazů ``RESTRICT``/``PROTECT`` u DELETE (``ImportModelMapper._validate_record_deletion``)."""

    def _organizace_referenced_by_dokument(self, suffix: str, dokument_ident: str):
        """
        Vytvoří organizaci, na kterou odkazuje (RESTRICT) jediný dokument.

        Organizace se ukládá bez signálu, aby test nezapisoval do Fedory.

        :param suffix: Přípona identifikátoru organizace.
        :param dokument_ident: Identifikátor odkazujícího dokumentu.
        :return: Dvojice ``(organizace, dokument)``.
        """
        organizace = Organizace(
            ident_cely=f"ORG-VAL-{suffix}-001",
            nazev=f"Org {suffix}",
            nazev_zkraceny=f"ORGVAL{suffix}",
            typ_organizace=self.base_heslars["typ_org"],
            zverejneni_pristupnost=self.base_heslars["pristupnost"],
            licence=self.base_heslars["licence"],
        )
        organizace.suppress_signal = True
        organizace.save()
        dokument = self._create_dokument(dokument_ident)
        Dokument.objects.filter(pk=dokument.pk).update(organizace=organizace)
        return organizace, dokument

    def test_restricted_reference_rejects_delete(self):
        """Organizaci, na kterou odkazuje dokument (RESTRICT), nelze smazat."""
        organizace, _dokument = self._organizace_referenced_by_dokument("val1", "C-FD-991000077")
        with self.assertRaises(ImportDataError):
            ImportModelMapper._validate_record_deletion(organizace, set())

    def test_reference_deleted_by_earlier_row_allows_delete(self):
        """Odkazující dokument smazaný dřívějším řádkem dávky smazání organizace nebrání."""
        organizace, dokument = self._organizace_referenced_by_dokument("val2", "C-FD-991000078")
        batch_deleted = {(Dokument, dokument.pk)}
        ImportModelMapper._validate_record_deletion(organizace, batch_deleted)
        self.assertIn((organizace.__class__, organizace.pk), batch_deleted)

    def test_delete_records_cascaded_objects_for_later_rows(self):
        """Záznamy smazané kaskádou se zapíšou do stavu dávky pro další řádky."""
        extra_data = DokumentExtraData.objects.create(dokument=self.dokument, geom_system="4326")
        batch_deleted = set()
        DokumentMapper({"ident_cely": self.dokument.ident_cely}).validate_model_records(
            [self.dokument], DELETE, {"unique_keys": {}, "deleted": batch_deleted}
        )
        self.assertIn((DokumentExtraData, extra_data.pk), batch_deleted)

    def _validate_deletion(self, mapper_class, value_dict, batch_state):
        """
        Zvaliduje DELETE řádek dávky stejně jako validační úloha.

        :param mapper_class: Mapper souboru, ze kterého řádek pochází.
        :param value_dict: Hodnoty řádku.
        :param batch_state: Stav sdílený řádky dávky.
        """
        mapper = mapper_class(value_dict)
        mapper.validate_model_records(mapper.create_records(DELETE), DELETE, batch_state)

    def _create_predmet(self, komponenta):
        """
        Vytvoří předmět komponenty bez volání signálů.

        :param komponenta: Komponenta, ke které předmět patří.
        :return: Uložený předmět.
        """
        heslar = self.extra_heslars["obdobi"]
        return NalezPredmet.objects.bulk_create(
            [NalezPredmet(komponenta=komponenta, druh=heslar, specifikace=heslar, pocet="1")]
        )[0]

    def test_child_deleted_with_parent_by_earlier_row_is_rejected(self):
        """Předmět smazaný kaskádou komponenty se odmítne, předmět jiné komponenty projde (#4656, 3c)."""
        other = self._create_predmet(self._create_komponenta("C-202399001A-K009"))
        cascaded = self._create_predmet(self.komponenta)
        batch_state = {"unique_keys": {}, "deleted": set()}
        self._validate_deletion(KomponentaMapper, {"ident_cely": self.komponenta.ident_cely}, batch_state)
        with self.assertRaises(ImportDataCascadeDeletedInBatchError):
            self._validate_deletion(NalezPredmetMapper, {"id": f"nalp-{cascaded.pk}"}, batch_state)
        self._validate_deletion(NalezPredmetMapper, {"id": f"nalp-{other.pk}"}, batch_state)

    def test_child_listed_before_parent_passes(self):
        """Potomek smazaný dřívějším řádkem než rodič projde, oba řádky import zpracuje."""
        predmet = self._create_predmet(self.komponenta)
        batch_state = {"unique_keys": {}, "deleted": set()}
        self._validate_deletion(NalezPredmetMapper, {"id": f"nalp-{predmet.pk}"}, batch_state)
        self._validate_deletion(KomponentaMapper, {"ident_cely": self.komponenta.ident_cely}, batch_state)

    def test_komponenta_deleted_by_signal_of_dokumentacni_jednotka_is_rejected(self):
        """Komponentu smaže signál dokumentační jednotky, ne kaskáda; validace i skutečný import se musí shodnout."""
        predmet = self._create_predmet(self.komponenta)
        batch_state = {"unique_keys": {}, "deleted": set()}
        self._validate_deletion(DokumentacniJednotkaMapper, {"ident_cely": self.dj.ident_cely}, batch_state)
        with self.assertRaises(ImportDataCascadeDeletedInBatchError):
            self._validate_deletion(KomponentaMapper, {"ident_cely": self.komponenta.ident_cely}, batch_state)
        with self.assertRaises(ImportDataCascadeDeletedInBatchError):
            self._validate_deletion(NalezPredmetMapper, {"id": f"nalp-{predmet.pk}"}, batch_state)

        fake_redis, _ = self.run_import("az_dokumentacni_jednotky", {"ident_cely": self.dj.ident_cely}, DELETE)
        self.assert_import_success(fake_redis)
        self.assertFalse(Komponenta.objects.filter(pk=self.komponenta.pk).exists())
        self.assertFalse(NalezPredmet.objects.filter(pk=predmet.pk).exists())

    def test_soubor_is_deleted_by_dokument_but_not_by_distribution_row(self):
        """DELETE distribuce soubor nemaže, takže další řádky téhož souboru projdou; DELETE dokumentu ho smaže."""
        vazba = SouborVazby.objects.create(typ_vazby=DOKUMENT_RELATION_TYPE)
        Dokument.objects.filter(pk=self.dokument.pk).update(soubory=vazba)
        soubor = Soubor.objects.bulk_create(
            [Soubor(vazba=vazba, nazev="test.pdf", mimetype="application/pdf", size_mb=1)]
        )[0]
        batch_state = {"unique_keys": {}, "deleted": set()}
        for distribution in ("thumb", "jina"):
            self._validate_deletion(
                DistribuceMapper, {"id": f"soub-{soubor.pk}", "distribution": distribution}, batch_state
            )
        self._validate_deletion(SouborMapper, {"id": f"soub-{soubor.pk}"}, batch_state)

        batch_state = {"unique_keys": {}, "deleted": set()}
        self._validate_deletion(DokumentMapper, {"ident_cely": self.dokument.ident_cely}, batch_state)
        with self.assertRaises(ImportDataCascadeDeletedInBatchError):
            self._validate_deletion(SouborMapper, {"id": f"soub-{soubor.pk}"}, batch_state)

    def _create_soubor(self, vazba):
        """
        Vytvoří soubor s vazbou na historii bez volání signálů.

        :param vazba: Vazba souborů nadřazeného záznamu.
        :return: Uložený soubor.
        """
        historie = HistorieVazby.objects.create(typ_vazby="soubor")
        return Soubor.objects.bulk_create(
            [Soubor(vazba=vazba, nazev="test.png", mimetype="image/png", size_mb=1, historie=historie)]
        )[0]

    def _assert_import_deletes_predicted(self, file_key, parent, expected, extra_patches=None):
        """
        Ověří, že validace předpoví záznamy smazané signály rodiče a skutečný import je opravdu smaže.

        :param file_key: Klíč importního souboru s rodičem.
        :param parent: Mazaný rodič.
        :param expected: Záznamy, které mají zmizet spolu s rodičem.
        :param extra_patches: Další patche pro běh importu.
        """
        keys = {(record.__class__, record.pk) for record in expected}
        mapper_class = ImportModelMapper.get_import_data_mapper_dict()[file_key]
        batch_state = {"unique_keys": {}, "deleted": set()}
        self._validate_deletion(mapper_class, {"ident_cely": parent.ident_cely}, batch_state)
        self.assertLessEqual(keys, batch_state["cascaded"])

        fake_redis, _ = self.run_import(
            file_key, {"ident_cely": parent.ident_cely}, DELETE, extra_patches=extra_patches
        )
        self.assert_import_success(fake_redis)
        for model_class, pk in keys:
            self.assertFalse(model_class.objects.filter(pk=pk).exists(), model_class.__name__)

    def test_import_of_deleted_archeologicky_zaznam_matches_validation(self):
        """Smazání akce smaže i komponenty a předměty jejích dokumentačních jednotek."""
        create_akce(self.az, specifikace_data=create_specifikace_data("rem"))
        predmet = self._create_predmet(self.komponenta)
        self._assert_import_deletes_predicted("az_akce", self.az, [self.dj, self.komponenta, predmet])

    def test_import_of_deleted_lokalita_deletes_dokumentacni_jednotky(self):
        """Smazání lokality smaže její dokumentační jednotky i s komponentami stejně jako u akce."""
        # bulk_create nevolá signály, takže se nezapisuje do Fedory.
        lokalita = Lokalita.objects.bulk_create(
            [
                Lokalita(
                    archeologicky_zaznam=self.az,
                    nazev="Mazaná lokalita",
                    druh=self._create_heslar(HESLAR_LOKALITA_DRUH, "LDR"),
                    typ_lokality=self._create_heslar(HESLAR_LOKALITA_TYP, "LTY"),
                )
            ]
        )[0]
        self._assert_import_deletes_predicted("az_lokality", self.az, [lokalita, self.dj, self.komponenta])

    def test_import_of_archeologicky_zaznam_with_externi_odkaz_deletes_link(self):
        """Smazání akce smaže její externí odkaz, jehož signál potřebuje transakci importu, zdroj zůstane."""
        create_akce(self.az, specifikace_data=create_specifikace_data("rem"))
        odkaz = ExterniOdkaz.objects.bulk_create(
            [ExterniOdkaz(externi_zdroj=self.externi_zdroj, archeologicky_zaznam=self.az, paginace="5")]
        )[0]
        self._assert_import_deletes_predicted("az_akce", self.az, [odkaz])
        self.assertTrue(type(self.externi_zdroj).objects.filter(pk=self.externi_zdroj.pk).exists())

    def test_import_of_deleted_archeologicky_zaznam_deletes_dokument_cast(self):
        """Smazání akce smaže navázanou část dokumentu stejně jako aplikace, dokument zůstane."""
        create_akce(self.az, specifikace_data=create_specifikace_data("rem"))
        self._assert_import_deletes_predicted("az_akce", self.az, [self.dokument_cast])
        self.assertTrue(Dokument.objects.filter(pk=self.dokument.pk).exists())

    def test_import_of_deleted_dokument_matches_validation(self):
        """Smazání dokumentu smaže komponenty jeho částí, soubory i jejich historii."""
        komponenta = Komponenta(
            ident_cely=f"{self.dokument.ident_cely}-K001", komponenta_vazby=self.dokument_cast.komponenty
        )
        komponenta.suppress_signal = True
        komponenta.save()
        soubor = self._create_soubor(self.dokument.soubory)
        # Soubory dokumentu maže ``record_deletion``, které základ testů nahrazuje; zde běží skutečné, bez Fedory.
        patches = [
            patch("xml_generator.models.ModelWithMetadata.record_deletion", RECORD_DELETION),
            patch("xml_generator.models.ModelWithMetadata._get_fedora_transaction", lambda record, value=None: value),
            patch("core.repository_connector.FedoraRepositoryConnector"),
        ]
        self._assert_import_deletes_predicted(
            "dokumenty", self.dokument, [self.dokument_cast, komponenta, soubor, soubor.historie], patches
        )

    def test_import_of_deleted_samostatny_nalez_matches_validation(self):
        """Smazání samostatného nálezu smaže jeho soubory a historii nálezu i souborů."""
        nalez = SamostatnyNalez(
            ident_cely="C-202399001-N00009",
            stav=SN_ZAPSANY,
            projekt=self.projekt,
            pristupnost=self.base_heslars["pristupnost"],
            katastr=self.katastr,
            nalezce=self.osoba,
        )
        nalez.suppress_signal = True
        nalez.save()
        nalez.refresh_from_db()
        soubor = self._create_soubor(nalez.soubory)
        self._assert_import_deletes_predicted("samostatne_nalezy", nalez, [nalez.historie, soubor, soubor.historie])

    def test_user_relation_delete_does_not_validate_user_deletion(self):
        """DELETE vazby uživatele maže jen M2M řádek: historie uživatele (RESTRICT) ho neodmítne."""
        Historie.objects.create(typ_zmeny="IMP", uzivatel=self.user, vazba=self.dokument.historie)
        batch_deleted = set()
        for mapper_class, relation_field in (
            (UzivatelOpravneniMapper, "skupina"),
            (UzivatelNotifikaceMapper, "notifikace"),
        ):
            mapper_class({"uzivatel": self.user.ident_cely, relation_field: "x"}).validate_model_records(
                [self.user], DELETE, {"unique_keys": {}, "deleted": batch_deleted}
            )
        self.assertNotIn((User, self.user.pk), batch_deleted)

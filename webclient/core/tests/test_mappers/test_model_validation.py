from unittest.mock import patch

from arch_z.models import Akce
from core.forms import ImportDataAdminForm
from core.import_data_mappers import (
    DokumentMapper,
    ImportDataError,
    ImportModelMapper,
    UzivatelNotifikaceMapper,
    UzivatelOpravneniMapper,
)
from cron.tests._run_data_import_mapper_base import RunDataImportMapperTestBase
from django.db import models
from dokument.models import Dokument, DokumentCast, DokumentExtraData
from heslar.models import Heslar
from historie.models import Historie
from komponenta.models import KomponentaVazby
from projekt.models import Projekt
from uzivatel.models import Organizace, Osoba, User

UPDATE = ImportDataAdminForm.PERFORMED_ACTION_UPDATE
DELETE = ImportDataAdminForm.PERFORMED_ACTION_DELETE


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

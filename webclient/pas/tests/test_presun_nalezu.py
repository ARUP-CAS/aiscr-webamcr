from unittest.mock import MagicMock, patch

from core.constants import ZAPSANI_SN
from django.test import SimpleTestCase
from pas.models import SamostatnyNalez, _ignore_predano_organizace, check_presun_permission
from projekt.models import Projekt


def _set_cached(nalez, **fields):
    """Uloží hodnoty relací přímo do cache modelu, aby šlo použít mocky bez přístupu do databáze."""
    for name, value in fields.items():
        nalez._state.fields_cache[name] = value


class PresunNalezuPermissionTest(SimpleTestCase):
    """Testy oprávnění k přesunu nálezu do jiného projektu."""

    def _nalez(self):
        """Vytvoří nález s projektem a organizací ``predano_organizace`` bez přístupu do databáze."""
        nalez = SamostatnyNalez()
        nalez.ident_cely = "C-202100001-N00001"
        _set_cached(nalez, projekt=MagicMock(organizace="org_projektu"), predano_organizace="org_muzea")
        return nalez

    def test_get_create_org_zahrnuje_predano_organizaci(self):
        """Mimo kontrolu přesunu ``get_create_org`` zahrnuje i ``predano_organizace``."""
        self.assertEqual(self._nalez().get_create_org(), ("org_projektu", "org_muzea"))

    def test_get_create_org_pri_kontrole_presunu_ignoruje_predano_organizaci(self):
        """Při kontrole oprávnění k přesunu se ``predano_organizace`` ignoruje a po kontrole se příznak vrátí."""
        nalez = self._nalez()
        seen = {}

        def fake_check_permissions(action, user, ident):
            seen["orgs"] = nalez.get_create_org()
            return True

        with patch("pas.models.check_permissions", side_effect=fake_check_permissions) as mocked:
            self.assertTrue(check_presun_permission(MagicMock(), nalez))
        self.assertEqual(seen["orgs"], ("org_projektu",))
        self.assertEqual(mocked.call_args.args[0], "pas_edit")
        # Po kontrole se příznak vrací do výchozího stavu.
        self.assertFalse(_ignore_predano_organizace.get())
        self.assertEqual(nalez.get_create_org(), ("org_projektu", "org_muzea"))

    def test_check_presun_permission_vraci_vysledek_pas_edit(self):
        """Výsledek kontroly přesunu odpovídá výsledku oprávnění ``pas_edit``."""
        with patch("pas.models.check_permissions", return_value=False):
            self.assertFalse(check_presun_permission(MagicMock(), self._nalez()))

    def test_priznak_se_vrati_i_pri_vyjimce(self):
        """Příznak ignorování ``predano_organizace`` se vrátí i při výjimce v kontrole oprávnění."""
        with patch("pas.models.check_permissions", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                check_presun_permission(MagicMock(), self._nalez())
        self.assertFalse(_ignore_predano_organizace.get())


class PresunNalezuDoProjektuTest(SimpleTestCase):
    """Testy logiky ``SamostatnyNalez.presun_do_projektu``."""

    def setUp(self):
        """Připraví nález ve starém projektu s IGSN, historií a mocknutou Fedora transakcí."""
        self.old_projekt = Projekt()
        self.new_projekt = Projekt()
        self.nalez = SamostatnyNalez()
        self.nalez.ident_cely = "C-202100001-N00001"
        self.nalez.projekt = self.old_projekt
        self.nalez.igsn = "10.1234/C-202100001-N00001"
        self.zapsani = MagicMock(poznamka="")
        self.historie = MagicMock()
        self.historie.historie_set.filter.return_value.order_by.return_value.first.return_value = self.zapsani
        _set_cached(self.nalez, historie=self.historie)
        self.fedora_transaction = MagicMock()

    def _presun(self, igsn_delete=None, record_ident_change=None, projekt_save=None):
        """Provede přesun s mocknutými zápisy a vrátí seznam mocků v pořadí, v jakém byly vytvořeny."""
        igsn_delete_patch = (
            patch.object(SamostatnyNalez, "igsn_delete", new=igsn_delete)
            if igsn_delete
            else patch.object(SamostatnyNalez, "igsn_delete")
        )
        patches = (
            patch("core.ident_cely.get_sn_ident", return_value="C-202200002-N00005"),
            patch.object(SamostatnyNalez, "save"),
            patch.object(SamostatnyNalez, "record_ident_change", side_effect=record_ident_change),
            igsn_delete_patch,
            patch.object(Projekt, "set_pristupnost"),
            patch.object(Projekt, "save", side_effect=projekt_save),
            patch.object(Projekt, "save_metadata"),
            patch("pas.models.Projekt"),
            patch.object(SamostatnyNalez, "refresh_from_db"),
            patch.object(SamostatnyNalez, "objects"),
        )
        mocks = [p.start() for p in patches]
        self.addCleanup(lambda: [p.stop() for p in patches])
        self.nalez.presun_do_projektu(self.new_projekt, MagicMock(), self.fedora_transaction)
        return mocks

    def test_zamkne_oba_projekty_ve_stalem_poradi(self):
        """Oba projekty se zamknou jedním dotazem seřazeným podle pk (ochrana proti deadlocku tam a zpět)."""
        projekt_model = self._presun()[7]
        qs = projekt_model.objects.select_for_update.return_value
        qs.filter.assert_called_once_with(pk__in={self.old_projekt.pk, self.new_projekt.pk})
        qs.filter.return_value.order_by.assert_called_once_with("pk")

    def test_zamkne_a_znovu_nacte_presouvany_nalez(self):
        """Přesouvaný nález se zamkne a znovu načte z DB před úpravou, aby se neuložila zastaralá data."""
        mocks = self._presun()
        mocks[9].select_for_update.assert_called_once_with()
        mocks[8].assert_called_once_with()

    def test_skryti_igsn_se_po_commitu_zaradi_jako_uloha_s_puvodnim_identem(self):
        """Skrytí IGSN se jen zaregistruje do ``on_commit`` a po commitu zařadí úlohu s původním identem a IGSN."""
        callbacks = []
        with patch("pas.models.transaction.on_commit", side_effect=callbacks.append):
            self._presun()
        self.assertEqual(len(callbacks), 1)
        with patch("pas.tasks.skryt_igsn_po_presunu.delay") as delay:
            callbacks[0]()
        delay.assert_called_once_with("C-202200002-N00005", "C-202100001-N00001", "10.1234/C-202100001-N00001")
        self.assertIsNone(self.nalez.igsn)

    def test_chyba_zarazeni_ulohy_se_jen_zaloguje(self):
        """Selhání zařazení úlohy (broker) po commitu nevyvolá výjimku z ``on_commit`` callbacku."""
        callbacks = []
        with patch("pas.models.transaction.on_commit", side_effect=callbacks.append):
            self._presun()
        with patch("pas.tasks.skryt_igsn_po_presunu.delay", side_effect=RuntimeError("broker")):
            with self.assertLogs("pas.models", level="ERROR"):
                callbacks[0]()

    def test_bez_igsn_se_zadna_uloha_nezarazuje(self):
        """Nález bez IGSN nezařadí žádnou úlohu."""
        self.nalez.igsn = None
        with patch("pas.models.transaction.on_commit") as on_commit:
            self._presun()
        on_commit.assert_not_called()

    def test_vyprazdni_igsn_a_nemaze_ho_v_datacite_primo(self):
        """IGSN v nálezu se vyprázdní a v DataCite se v rámci transakce nic nemění."""
        igsn_delete = self._presun()[3]
        self.assertIsNone(self.nalez.igsn)
        igsn_delete.assert_not_called()

    def test_zmeni_projekt_a_ident(self):
        """Nález dostane cílový projekt a nový ident."""
        self._presun()
        self.assertEqual(self.nalez.projekt, self.new_projekt)
        self.assertEqual(self.nalez.ident_cely, "C-202200002-N00005")

    def test_zachova_kontejner_jako_smazany_a_preda_puvodni_ident(self):
        """Změna identu ve Fedoře dostane původní ident a nemaže původní kontejner."""
        record_ident_change = self._presun()[2]
        record_ident_change.assert_called_once_with(
            "C-202100001-N00001", self.fedora_transaction, delete_container=False
        )

    def test_doplni_zmenu_identu_do_poznamky_sn01(self):
        """Změna ``starý -> nový`` se zapíše do poznámky záznamu SN01."""
        self._presun()
        self.historie.historie_set.filter.assert_called_with(typ_zmeny=ZAPSANI_SN)
        self.assertEqual(self.zapsani.poznamka, "C-202100001-N00001 -> C-202200002-N00005")
        self.zapsani.save.assert_called_once()

    def test_navazuje_na_existujici_poznamku_sn01(self):
        """Existující poznámka záznamu SN01 se zachová a změna identu se připojí na nový řádek."""
        self.zapsani.poznamka = "Původní poznámka"
        self._presun()
        self.assertEqual(self.zapsani.poznamka, "Původní poznámka\nC-202100001-N00001 -> C-202200002-N00005")

    def test_transakci_zavira_az_posledni_save(self):
        """Zavření Fedora transakce zajišťuje až poslední uložení nálezu."""
        save = self._presun()[1]
        self.assertEqual(save.call_count, 2)
        self.assertTrue(self.nalez.close_active_transaction_when_finished)

    def test_aktualizuje_oba_projekty(self):
        """Přepočte se přístupnost a uloží oba projekty; metadata se zapisují jen přes ``save`` (signál)."""
        mocks = self._presun()
        set_pristupnost, projekt_save, save_metadata = mocks[4:7]
        self.assertEqual(set_pristupnost.call_count, 2)
        self.assertEqual(projekt_save.call_count, 2)
        for projekt in (self.old_projekt, self.new_projekt):
            self.assertEqual(projekt.active_transaction, self.fedora_transaction)
        save_metadata.assert_not_called()

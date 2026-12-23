"""
Testy kontejnerů ve Fedoře označených jako smazané (přesun samostatného nálezu, smazání záznamu).

Původní kontejner po změně identu dostane ``dcterms:type "deleted"`` a nesmí být zároveň ``restored``. Při obnově
kontejneru se soubory zbylé po předchozím záznamu smažou (původní obsah zůstane v dřívějších verzích záznamu).
"""

from unittest import mock

from core.repository_connector import FedoraError, FedoraRepositoryConnector, FedoraRequestType
from django.test import SimpleTestCase


class RecordIdentChangeMarksOldContainerTest(SimpleTestCase):
    """Testy označení původního kontejneru po změně identu bez jeho smazání."""

    def test_puvodni_kontejner_dostane_deleted_a_ztrati_restored(self):
        """Dotaz odstraní značku ``restored`` a nastaví ``deleted``, aby kontejner nebyl obojí současně."""
        record = mock.Mock(ident_cely="C-202611825-N00001")
        connector = FedoraRepositoryConnector(record, transaction=None)
        with mock.patch.object(connector, "_send_request") as send, mock.patch.object(connector, "_delete_link"):
            connector.record_ident_change("C-202611823-N00001", delete_container=False)
        calls = [c for c in send.call_args_list if c.args[1] == FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_6]
        self.assertEqual(len(calls), 1)
        data = calls[0].kwargs["data"]
        self.assertIn("DELETE WHERE {<> <http://purl.org/dc/terms/type> 'restored'}", data)
        self.assertIn("INSERT DATA {<> <http://purl.org/dc/terms/type> 'deleted'}", data)
        self.assertLess(data.index("DELETE WHERE"), data.index("INSERT DATA"))


class ConnectDeletedContainerReplacesTest(SimpleTestCase):
    """Test odstranění zděděného ``dcterms:replaces`` při obnově smazaného kontejneru."""

    def test_obnova_odstrani_zdedene_replaces_a_nastavi_restored(self):
        """Nový záznam na uvolněném identu nezdědí ``dcterms:replaces`` předchozího (přesunutého) záznamu."""
        record = mock.Mock(ident_cely="C-202611823-N00001")
        connector = FedoraRepositoryConnector(record, transaction=None)
        with mock.patch.object(connector, "_send_request") as send:
            connector._connect_deleted_container()
        calls = [c for c in send.call_args_list if c.args[1] == FedoraRequestType.CONNECT_DELETED_RECORD_2]
        self.assertEqual(len(calls), 1)
        data = calls[0].kwargs["data"]
        self.assertIn("DELETE WHERE {<> <http://purl.org/dc/terms/replaces> ?replaced}", data)
        self.assertIn("INSERT DATA {<> <http://purl.org/dc/terms/type> 'restored'}", data)
        self.assertLess(data.index("DELETE WHERE"), data.index("INSERT DATA"))


class DeleteStaleFilesAfterRestoreTest(SimpleTestCase):
    """Testy smazání starých souborů po obnovení kontejneru označeného jako smazaný."""

    BASE = "http://fcrepo:8080/rest/AMCR/record/C-202611823-N00001/file/"

    def _connector(self):
        """Vytvoří konektor nad mockovaným záznamem bez transakce."""
        record = mock.Mock(ident_cely="C-202611823-N00001")
        return FedoraRepositoryConnector(record, transaction=None)

    def _requests(self, connector, status, children=()):
        """Provede ``_delete_stale_files`` a vrátí všechna volání ``_send_request``."""
        parent = self.BASE.rstrip("/")
        text = "".join(f"<{parent}> <http://www.w3.org/ns/ldp#contains> <{self.BASE}{c}> .\n" for c in children)
        response = mock.Mock(status_code=status, text=text)
        with mock.patch.object(connector, "_send_request", return_value=response) as send:
            connector._delete_stale_files()
        return send.call_args_list

    def test_stare_soubory_se_smazou_jednotlive(self):
        """Každý starý soubor se smaže samostatným DELETE; podkontejner ``file`` zůstává."""
        calls = self._requests(self._connector(), 200, ("uuid-1", "uuid-2"))
        types = [c.args[1] for c in calls]
        self.assertEqual(
            types,
            [
                FedoraRequestType.GET_BINARY_FILE_CONTAINER,
                FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY,
                FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY,
            ],
        )
        self.assertEqual(
            [c.args[0].rsplit("/record/", 1)[-1] for c in calls[1:]],
            ["C-202611823-N00001/file/uuid-1", "C-202611823-N00001/file/uuid-2"],
        )

    def test_chybejici_nebo_prazdny_podkontejner_se_preskoci(self):
        """Bez podkontejneru ``file`` (404, 410) ani bez souborů se nic nemaže."""
        for status, children in ((404, ()), (410, ()), (200, ())):
            with self.subTest(status=status):
                calls = self._requests(self._connector(), status, children)
                self.assertEqual([c.args[1] for c in calls], [FedoraRequestType.GET_BINARY_FILE_CONTAINER])

    def test_vypis_se_pta_na_n_triples(self):
        """Potomci se čtou z ``application/n-triples`` stejně jako u ostatních průchodů kontejneru."""
        calls = self._requests(self._connector(), 200, ("uuid-1",))
        self.assertEqual(calls[0].kwargs["headers"], {"Accept": "application/n-triples"})

    def test_selhani_vypisu_vyvola_fedora_error(self):
        """Jiný výsledek než 2xx, 404 a 410 (i žádná odpověď) nesmí tiše nechat staré soubory na místě."""
        for status in (None, 403, 429, 500):
            with self.subTest(status=status):
                connector = self._connector()
                response = None if status is None else mock.Mock(status_code=status, text="")
                with mock.patch.object(connector, "_send_request", return_value=response) as send:
                    with self.assertRaises(FedoraError):
                        connector._delete_stale_files()
                self.assertEqual(
                    [c.args[1] for c in send.call_args_list], [FedoraRequestType.GET_BINARY_FILE_CONTAINER]
                )

    def test_obnova_kontejneru_smaze_stare_soubory_po_obnoveni(self):
        """``_check_container`` po obnově kontejneru označeného jako smazaný smaže staré soubory."""
        connector = self._connector()
        connector.link_exists = mock.Mock(return_value=True)
        response = mock.Mock(status_code=200, text='dcterms:type "deleted" ;')
        order = []
        with mock.patch.object(connector, "_send_request", return_value=response), mock.patch.object(
            connector, "_connect_deleted_container", side_effect=lambda: order.append("restore")
        ), mock.patch.object(connector, "_delete_stale_files", side_effect=lambda: order.append("purge")):
            connector._check_container()
        self.assertEqual(order, ["restore", "purge"])
        self.assertTrue(connector.restored_container)

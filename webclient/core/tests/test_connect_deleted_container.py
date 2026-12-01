"""
Testy obnovy kontejneru ve Fedoře, který je označen jako smazaný (``dcterms:type "deleted"``).

Po přesunu samostatného nálezu do jiného projektu zůstane původní kontejner jen s touto značkou, bez záznamu
v ``/model/deleted/member/``. Když se ident znovu použije, obnova nesmí na chybějícím záznamu skončit chybou.
"""

from unittest import mock

from core.repository_connector import (
    FedoraError,
    FedoraRepositoryConnector,
    FedoraRequestType,
    FedoraTransaction,
)
from django.test import SimpleTestCase
from uzivatel.models import User

URL = "http://fcrepo:8080/rest/AMCR/model/deleted/member/C-202611823-N00001"


class ConnectDeletedRecordMissingMarkerTest(SimpleTestCase):
    """Testy chování ``_send_request`` při mazání značky smazaného záznamu."""

    def _send(self, request_type, status_code):
        record = mock.Mock(ident_cely="C-202611823-N00001")
        transaction = FedoraTransaction(
            main_record=record, transaction_user=User(ident_cely="U-000001"), uid="fake-txn-uid"
        )
        connector = FedoraRepositoryConnector(record, transaction=transaction)
        session = mock.Mock(**{"delete.return_value.status_code": status_code, "delete.return_value.text": ""})
        with mock.patch.object(connector, "_get_session", return_value=session), mock.patch.object(
            FedoraTransaction, "rollback_transaction"
        ) as rollback:
            return connector._send_request(URL, request_type), rollback

    def test_chybejici_znacka_smazaneho_zaznamu_neni_chyba(self):
        """404 při mazání značky neukončí obnovu kontejneru ani neodroluje transakci."""
        response, rollback = self._send(FedoraRequestType.CONNECT_DELETED_RECORD_3, 404)
        self.assertEqual(response.status_code, 404)
        rollback.assert_not_called()

    def test_jina_chyba_pri_mazani_znacky_zustava_chybou(self):
        """Jiné než 404 (např. 500) se dál převede na ``FedoraError``."""
        with self.assertRaises(FedoraError):
            self._send(FedoraRequestType.CONNECT_DELETED_RECORD_3, 500)

    def test_404_u_jineho_pozadavku_zustava_chybou(self):
        """Tolerance platí jen pro mazání značky, ne pro ostatní DELETE požadavky."""
        with self.assertRaises(FedoraError):
            self._send(FedoraRequestType.DELETE_CONTAINER, 404)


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

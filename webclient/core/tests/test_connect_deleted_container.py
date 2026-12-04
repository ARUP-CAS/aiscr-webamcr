"""
Testy označení původního kontejneru ve Fedoře po změně identu bez jeho smazání (přesun samostatného nálezu).

Původní kontejner dostane ``dcterms:type "deleted"`` a nesmí zůstat zároveň označen jako ``restored``.
"""

from unittest import mock

from core.repository_connector import FedoraRepositoryConnector, FedoraRequestType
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

"""
Testy odloženého založení linku ``/model/{model}/member`` ve ``FedoraRepositoryConnector``.

Import zapisuje záznamy souběžně. Kdyby jedna transakce zapsala kontejner do ``/record`` (nebo obnovu do
``/model/deleted/member``) a zároveň link do ``/model/{model}/member``, dvě souběžné transakce by se mohly
zamknout navzájem (FCREPO-4109). Při ``defer_fedora_link`` proto connector link v transakci záznamu
nezakládá, jen nastaví ``fedora_link_missing``.
"""

from unittest import mock

from core.repository_connector import FedoraRepositoryConnector, FedoraRequestType
from django.test import SimpleTestCase

DELETED_CONTAINER = '<> dcterms:type "deleted" ;'


class DeferredFedoraLinkTests(SimpleTestCase):
    """Ověřuje požadavky ``_check_container`` s odloženým linkem i bez něj."""

    def _check(self, *, defer, container_status=200, container_text="", link_status=200):
        """
        Spustí ``_check_container`` nad náhradou Fedory.

        :param defer: Hodnota ``defer_fedora_link`` záznamu.
        :param container_status: Status odpovědi na GET kontejneru.
        :param container_text: Tělo odpovědi na GET kontejneru.
        :param link_status: Status odpovědi na GET linku.
        :return: Dvojice ``(záznam, seznam typů odeslaných požadavků)``.
        """
        record = mock.Mock(ident_cely="C-202500001", defer_fedora_link=defer, fedora_link_missing=False)
        connector = FedoraRepositoryConnector(record)
        sent = []

        def send_request(url, request_type, **kwargs):
            sent.append(request_type)
            if request_type == FedoraRequestType.GET_CONTAINER:
                return mock.Mock(status_code=container_status, text=container_text)
            if request_type == FedoraRequestType.GET_LINK:
                # Po založení linku v téže transakci ho GET už najde.
                created = FedoraRequestType.CREATE_LINK in sent
                return mock.Mock(status_code=200 if created else link_status)
            return mock.Mock(status_code=201, text="")

        with (
            mock.patch.object(connector, "_get_request_url", return_value="http://fcrepo/rest"),
            mock.patch.object(connector, "_send_request", side_effect=send_request),
        ):
            connector._check_container()
        return record, sent

    def test_new_container_defers_link(self):
        """Nový kontejner se založí bez linku a chybějící link se poznačí."""
        record, sent = self._check(defer=True, container_status=404, link_status=404)

        self.assertIn(FedoraRequestType.CREATE_CONTAINER, sent)
        self.assertNotIn(FedoraRequestType.CREATE_LINK, sent)
        self.assertTrue(record.fedora_link_missing)

    def test_existing_container_with_link_needs_nothing(self):
        """Existující kontejner s linkem nic nezakládá a nic neodkládá."""
        record, sent = self._check(defer=True)

        self.assertNotIn(FedoraRequestType.CREATE_CONTAINER, sent)
        self.assertNotIn(FedoraRequestType.CREATE_LINK, sent)
        self.assertFalse(record.fedora_link_missing)

    def test_existing_container_without_link_defers_link(self):
        """Existující kontejner bez linku link nezakládá, jen ho poznačí."""
        record, sent = self._check(defer=True, link_status=404)

        self.assertNotIn(FedoraRequestType.CREATE_LINK, sent)
        self.assertTrue(record.fedora_link_missing)

    def test_restored_container_defers_link(self):
        """Obnova smazaného kontejneru proběhne, link se odloží."""
        record, sent = self._check(defer=True, container_text=DELETED_CONTAINER, link_status=404)

        self.assertIn(FedoraRequestType.CONNECT_DELETED_RECORD_1, sent)
        self.assertNotIn(FedoraRequestType.CREATE_LINK, sent)
        self.assertTrue(record.fedora_link_missing)

    def test_without_defer_new_container_creates_link(self):
        """Bez odložení se link založí v téže transakci jako dřív."""
        record, sent = self._check(defer=False, container_status=404, link_status=404)

        self.assertEqual(sent.count(FedoraRequestType.CREATE_LINK), 1)
        self.assertFalse(record.fedora_link_missing)

    def test_without_defer_missing_link_is_created(self):
        """Bez odložení se chybějící link existujícího kontejneru založí."""
        record, sent = self._check(defer=False, link_status=404)

        self.assertIn(FedoraRequestType.CREATE_LINK, sent)
        self.assertFalse(record.fedora_link_missing)

"""
Testy založení linku ``/model/{model}/member`` ve ``FedoraRepositoryConnector``.

Link se zakládá ve stejné transakci jako kontejner a metadata záznamu, a to i při hromadném importu.
"""

from unittest import mock

from core.repository_connector import FedoraRepositoryConnector, FedoraRequestType
from django.test import SimpleTestCase


class CheckContainerLinkTests(SimpleTestCase):
    """Ověřuje požadavky ``_check_container`` na založení linku."""

    def _check(self, *, container_status=200, link_status=200):
        """
        Spustí ``_check_container`` nad náhradou Fedory.

        :param container_status: Status odpovědi na GET kontejneru.
        :param link_status: Status odpovědi na GET linku.
        :return: Seznam typů odeslaných požadavků.
        """
        record = mock.Mock(ident_cely="C-202500001")
        connector = FedoraRepositoryConnector(record)
        sent = []

        def send_request(url, request_type, **kwargs):
            sent.append(request_type)
            if request_type == FedoraRequestType.GET_CONTAINER:
                return mock.Mock(status_code=container_status, text="")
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
        return sent

    def test_existing_container_with_link_needs_nothing(self):
        """Existující kontejner s linkem nic nezakládá."""
        sent = self._check()

        self.assertNotIn(FedoraRequestType.CREATE_CONTAINER, sent)
        self.assertNotIn(FedoraRequestType.CREATE_LINK, sent)

    def test_new_container_creates_link(self):
        """Nový kontejner se založí společně s linkem."""
        sent = self._check(container_status=404, link_status=404)

        self.assertIn(FedoraRequestType.CREATE_CONTAINER, sent)
        self.assertEqual(sent.count(FedoraRequestType.CREATE_LINK), 1)

    def test_missing_link_of_existing_container_is_created(self):
        """Chybějící link existujícího kontejneru se založí."""
        sent = self._check(link_status=404)

        self.assertNotIn(FedoraRequestType.CREATE_CONTAINER, sent)
        self.assertEqual(sent.count(FedoraRequestType.CREATE_LINK), 1)

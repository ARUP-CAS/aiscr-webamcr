"""Testy odložené aktualizace DigiArchivu (``core.repository_connector.defer_digiarchiv_update``)."""

from unittest.mock import patch

from core.repository_connector import FedoraTransaction, defer_digiarchiv_update
from django.test import SimpleTestCase, override_settings


@override_settings(DIGIARCHIV_UPDATE="https://digiarchiv.example/api/fedora/index_update")
class DeferDigiarchivUpdateTest(SimpleTestCase):
    """Commit Fedora transakce se změnou spouští aktualizaci DigiArchivu hned, nebo až po bloku."""

    def setUp(self):
        """Nahradí síťová volání commitu a aktualizace DigiArchivu mocky."""
        for name in ("_send_transaction_request", "_perform_post_commit_tasks"):
            patcher = patch.object(FedoraTransaction, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(FedoraTransaction, "call_digiarchiv_update")
        self.call_digiarchiv_update = patcher.start()
        self.addCleanup(patcher.stop)

    def commit(self, changes_count):
        """
        Uzavře Fedora transakci s daným počtem změn.

        :param changes_count: Počet změn provedených v transakci.
        """
        fedora_transaction = FedoraTransaction(uid="test-uid")
        fedora_transaction.changes_count = changes_count
        fedora_transaction.mark_transaction_as_closed()

    def test_commit_outside_block_triggers_update_immediately(self):
        """Mimo blok spustí commit se změnou aktualizaci hned."""
        self.commit(1)

        self.call_digiarchiv_update.assert_called_once_with()

    def test_commits_inside_block_trigger_update_once_after_block(self):
        """V bloku se aktualizace nespouští při commitech, ale jednou po bloku."""
        with defer_digiarchiv_update():
            for _ in range(3):
                self.commit(1)
            self.call_digiarchiv_update.assert_not_called()

        self.call_digiarchiv_update.assert_called_once_with()

    def test_block_without_changes_does_not_trigger_update(self):
        """Blok, ve kterém žádný commit nic nezměnil, aktualizaci nespustí."""
        with defer_digiarchiv_update():
            self.commit(0)

        self.call_digiarchiv_update.assert_not_called()

    def test_dispatch_failure_after_block_is_logged_not_raised(self):
        """Selhání spuštění aktualizace po bloku se zaloguje a z bloku nevyletí."""
        self.call_digiarchiv_update.side_effect = RuntimeError("broker down")

        with self.assertLogs("core.repository_connector", level="ERROR") as logs:
            with defer_digiarchiv_update():
                self.commit(1)

        self.call_digiarchiv_update.assert_called_once_with()
        self.assertIn("core_repository_connector.defer_digiarchiv_update.dispatch_failed", logs.output[0])

    def test_dispatch_failure_does_not_replace_block_exception(self):
        """Chyba bloku se propaguje, i když po ní selže spuštění aktualizace."""
        self.call_digiarchiv_update.side_effect = RuntimeError("broker down")

        with self.assertLogs("core.repository_connector", level="ERROR"):
            with self.assertRaises(ValueError):
                with defer_digiarchiv_update():
                    self.commit(1)
                    raise ValueError("block failed")

        self.call_digiarchiv_update.assert_called_once_with()

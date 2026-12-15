"""
Testy zápisu historie náhledů v příkazu ``remove_gps_data`` (issue #3527).

Odstranění GPS dat nahraje novou verzi souboru přes ``update_binary_file``, který náhledy
přegeneruje. Přepsané náhledy se proto musí zapsat do historie souboru (``DIST11``) stejně
jako při ostatních cestách, které náhledy zapisují. Testy nepotřebují databázi ani Fedoru.
"""

import io
from unittest import mock

import pandas as pd
from core.management.commands.remove_gps_data import Command
from django.test import SimpleTestCase

COMMAND_MODULE = "core.management.commands.remove_gps_data"


class RemoveGpsDataThumbHistoryTest(SimpleTestCase):
    """Testy, že ``remove_gps_data`` zapíše do historie přegenerované náhledy."""

    def _run(self, gps_removed=True, close_error=None):
        """Spustí příkaz nad jedním souborem s mocknutou databází i Fedorou.

        :param gps_removed: Zda ``Soubor.remove_gps_data`` vrátí změněný obsah (GPS data byla nalezena).
        :param close_error: Výjimka, kterou vyvolá ``mark_transaction_as_closed`` (uzavření Fedora transakce selže).
        :return: Dvojice (mock zpracovaného ``Soubor``, mock ``RepositoryBinaryFile`` z ``update_binary_file``).
        """
        original_content = io.BytesIO(b"jpeg-with-gps")
        record = mock.Mock(nazev="foto.jpg", mimetype="image/jpeg", repository_uuid="uuid-1", pk=1)
        connector = mock.Mock()
        connector.get_binary_file.return_value = mock.Mock(content=original_content)
        updated_file = mock.Mock(size_mb=0.1, sha_512="sha", thumb_writes=[("thumb-large", True), ("thumb", True)])
        connector.update_binary_file.return_value = updated_file
        new_content = io.BytesIO(b"jpeg-without-gps") if gps_removed else original_content
        with (
            mock.patch("uzivatel.models.User.objects.get", return_value=mock.Mock()),
            mock.patch(COMMAND_MODULE + ".pd.read_csv", return_value=pd.DataFrame({"record": ["record/path"]})),
            mock.patch("core.models.Soubor.objects") as soubor_objects,
            mock.patch("core.models.Soubor.remove_gps_data", return_value=new_content),
            mock.patch(COMMAND_MODULE + ".FedoraRepositoryConnector", return_value=connector),
            mock.patch(COMMAND_MODULE + ".FedoraTransaction") as transaction_class,
            mock.patch(COMMAND_MODULE + ".db_transaction") as db_transaction,
        ):
            soubor_objects.get.return_value = record
            transaction_class.return_value.mark_transaction_as_closed.side_effect = close_error
            Command(stdout=io.StringIO()).handle(csv_file="ignored.csv")
        self.db_transaction = db_transaction
        self.fedora_transaction = transaction_class.return_value
        return record, updated_file

    def test_regenerated_thumbnails_are_recorded(self):
        """Náhledy přegenerované při nahrání verze bez GPS dat se zapíší do historie souboru."""
        record, updated_file = self._run()

        record.zaznamenej_distribuce.assert_called_once_with(updated_file.thumb_writes)

    def test_nothing_is_recorded_when_file_is_unchanged(self):
        """Pokud soubor GPS data neobsahoval, nová verze ani náhledy nevznikají, historie se nemění."""
        record, _ = self._run(gps_removed=False)

        record.zaznamenej_distribuce.assert_not_called()

    def test_failed_close_rolls_back_the_database_row_and_fedora(self):
        """Selže-li uzavření Fedora transakce, běží zápis řádku i historie ještě v DB transakci, která se vrátí zpět."""
        with mock.patch(COMMAND_MODULE + ".rollback_fedora_transaction_safely") as rollback:
            self._run(close_error=RuntimeError("commit selhal"))
        self.db_transaction.atomic.return_value.__exit__.assert_called_once()
        self.assertIs(self.db_transaction.atomic.return_value.__exit__.call_args[0][0], RuntimeError)
        rollback.assert_called_once_with(self.fedora_transaction)

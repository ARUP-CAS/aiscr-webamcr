"""
Testy úlohy ``pas.tasks.skryt_igsn_po_presunu`` (skrytí původního IGSN v DataCite po přesunu nálezu).
"""

from unittest.mock import MagicMock, patch

from celery.exceptions import Retry
from django.test import SimpleTestCase
from pas.tasks import IGSN_SKRYTI_MAX_OPAKOVANI, skryt_igsn_po_presunu

ARGS = (42, "C-1-N00001", "10.1234/C-1-N00001")


class SkrytIgsnPoPresunuTest(SimpleTestCase):
    """Testy volání DataCite a opakování úlohy."""

    def setUp(self):
        """Připraví mock nálezu vraceného z DB."""
        self.nalez = MagicMock()
        self.objects = MagicMock()
        self.objects.filter.return_value.first.return_value = self.nalez
        self.objects.filter.return_value.exists.return_value = False
        patcher = patch("pas.tasks.SamostatnyNalez.objects", self.objects)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_skryje_zaznam_pod_puvodnim_identem_a_igsn(self):
        """Nález se pro DataCite přepíše na původní ident a IGSN a nikdy se neukládá."""
        skryt_igsn_po_presunu.run(*ARGS)
        self.assertEqual(self.nalez.ident_cely, "C-1-N00001")
        self.assertEqual(self.nalez.igsn, "10.1234/C-1-N00001")
        self.nalez.igsn_delete.assert_called_once_with()
        self.nalez.save.assert_not_called()

    def test_chyba_se_opakuje_s_prodlevou(self):
        """Chyba DataCite vede k opakování s rostoucí prodlevou."""
        self.nalez.igsn_delete.side_effect = RuntimeError("datacite")
        with patch.object(skryt_igsn_po_presunu, "retry", side_effect=Retry()) as retry:
            with self.assertRaises(Retry):
                skryt_igsn_po_presunu.run(*ARGS)
        self.assertEqual(retry.call_args.kwargs["countdown"], 60)

    def test_po_vycerpani_pokusu_loguje_chybu_a_selze(self):
        """Po vyčerpání opakování se zaloguje chyba s původním identem a IGSN a výjimka se propaguje."""
        self.nalez.igsn_delete.side_effect = RuntimeError("datacite")
        skryt_igsn_po_presunu.push_request(retries=IGSN_SKRYTI_MAX_OPAKOVANI)
        self.addCleanup(skryt_igsn_po_presunu.pop_request)
        with self.assertLogs("pas.tasks", level="ERROR"), self.assertRaises(RuntimeError):
            skryt_igsn_po_presunu.run(*ARGS)

    def test_nalez_se_nacita_podle_pk(self):
        """Nález se hledá podle primárního klíče, takže úloha funguje i po dalším přesunu (jiný ident)."""
        skryt_igsn_po_presunu.run(*ARGS)
        self.objects.filter.assert_any_call(pk=42)

    def test_znovu_pouzity_puvodni_ident_se_nemaze(self):
        """Když původní ident už patří jinému nálezu, DataCite se nemění a zaloguje se chyba pro ruční úklid."""
        self.objects.filter.return_value.exists.return_value = True
        with self.assertLogs("pas.tasks", level="ERROR"):
            skryt_igsn_po_presunu.run(*ARGS)
        self.nalez.igsn_delete.assert_not_called()

    def test_neexistujici_nalez_se_neopakuje(self):
        """Nález, který už neexistuje, se neopakuje donekonečna: zaloguje se chyba a úloha končí."""
        self.objects.filter.return_value.first.return_value = None
        with self.assertLogs("pas.tasks", level="ERROR"):
            skryt_igsn_po_presunu.run(*ARGS)

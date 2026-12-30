"""
Testy stránky kopie DB v administraci a zprávy na stránce hromadného importu.

Volají se přímo metody ``AmcrCustomAdminSite`` přes ``RequestFactory`` s odlehčeným uživatelem
a ``FakeRedis`` (styl ``core.tests.test_admin_sites_import_data``); nastavení kopie, stav cílové DB
a zařazení Celery úloh jsou nahrazené, takže testy nepotřebují cílový server.
"""

import re
from types import SimpleNamespace
from unittest.mock import patch

from core.admin_sites import AmcrCustomAdminSite
from core.connectors import RedisConnector
from core.db_copy import config, jobs
from core.tests.fake_redis import FakeRedis
from core.tests.stub_user import _StubUser
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase, override_settings


class _RenderUser(_StubUser):
    """Odlehčený uživatel s atributy, které čte vykreslení šablon administrace."""

    is_anonymous = False
    is_archiver_or_more = True
    is_archeolog_or_more = True
    hlavni_role = SimpleNamespace(id=0, __str__=lambda self: "")
    organizace = ""
    username = "spravce"
    first_name = ""
    last_name = ""
    email = ""

    def get_username(self):
        """Vrátí uživatelské jméno pro hlavičku administrace."""
        return self.username

    def get_full_name(self):
        """Vrátí celé jméno (prázdné)."""
        return ""

    def get_short_name(self):
        """Vrátí krátké jméno pro hlavičku administrace."""
        return self.username

    def has_usable_password(self):
        """Odkaz na změnu hesla se v hlavičce může zobrazit."""
        return True

    def has_perm(self, perm, obj=None):
        """Superuživatelský stub má všechna oprávnění."""
        return self.is_superuser

    def has_perms(self, perms, obj=None):
        """Superuživatelský stub má všechna oprávnění."""
        return self.is_superuser

    def has_module_perms(self, app_label):
        """Superuživatelský stub má přístup ke všem aplikacím."""
        return self.is_superuser


SECRET = "TajneHesloZapisovatele-4550"
SETTINGS = config.CopySettings(
    host="copy.internal.example",
    port=5432,
    name="amcr_kopie",
    user="amcr_kopie_writer",
    reader_role="amcr_kopie_read",
    refresh_time=(2, 30),
)
OVERVIEW = {
    "rolling": None,
    "snapshots": [
        {
            "name": "pred_importem",
            "size_bytes": 3 * 1_048_576,
            "snapshot_at": None,
            "finished_at": None,
            "duration_seconds": 1.0,
        }
    ],
    "leftovers": [],
    "error": None,
}


@override_settings(DB_COPY_PASS=SECRET)
class DbCopyAdminPageTest(SimpleTestCase):
    """Stránka kopie DB: oprávnění, nenastavený stav, akce a skrytí hesla."""

    def setUp(self):
        """Připraví ``RequestFactory``, ``FakeRedis`` a náhrady admin menu, nastavení a stavu cílové DB."""
        self.factory = RequestFactory()
        self.redis = FakeRedis(decode_responses=True)
        for patcher in (
            patch.object(AmcrCustomAdminSite, "get_app_list", return_value=[]),
            patch.object(AmcrCustomAdminSite, "each_context", return_value={}),
            patch.object(AmcrCustomAdminSite, "redis_connector", self.redis),
            patch("core.db_copy.jobs.target_overview", return_value=OVERVIEW),
            patch("core.db_copy.jobs.snapshot_name_taken", side_effect=lambda name: name == "pred_importem"),
        ):
            self.enterContext(patcher)
        self.settings_patch = self.enterContext(patch("core.db_copy.config.load_settings", return_value=SETTINGS))
        self.refresh_task = self.enterContext(patch("cron.tasks.db_copy_refresh.delay"))
        self.snapshot_task = self.enterContext(patch("cron.tasks.db_copy_snapshot.delay"))

    def call(self, method="get", data=None, superuser=True):
        """
        Zavolá stránku kopie DB a vrátí vykreslenou odpověď.

        :param method: HTTP metoda požadavku (``get`` nebo ``post``).
        :param data: Data formuláře požadavku.
        :param superuser: Zda je přihlášený uživatel superuživatel.
        :return: Vykreslená ``TemplateResponse``.
        """
        request = getattr(self.factory, method)("/admin/db-copy/", data or {})
        request.user = _RenderUser(1, is_superuser=superuser)
        request._dont_enforce_csrf_checks = True
        response = AmcrCustomAdminSite().db_copy(request)
        response.render()
        return response

    def test_non_superuser_denied(self):
        """Uživatel, který není superadmin, nedostane stránku ani akci a nic se nespustí."""
        for method, data in (("get", None), ("post", {"action": "refresh"})):
            with self.subTest(method=method), self.assertRaises(PermissionDenied):
                self.call(method, data, superuser=False)
        self.refresh_task.assert_not_called()

    def test_not_configured_shows_notice_without_actions(self):
        """Bez nastavení stránka řekne, že kopie není nastavená, a nenabídne žádnou akci."""
        self.settings_patch.return_value = None
        content = self.call().content.decode()
        self.assertIn('id="db-copy-not-configured"', content)
        self.assertNotIn('name="action"', content)

    def test_page_shows_target_and_snapshots_without_password(self):
        """Stránka ukáže cíl, čas obnovy a snapshoty, ale nikdy heslo zapisujícího účtu."""
        content = self.call().content.decode()
        self.assertIn("copy.internal.example:5432 / amcr_kopie", content)
        self.assertIn("amcr_kopie_writer", content)
        self.assertIn("02:30", content)
        self.assertIn("pred_importem", content)
        self.assertNotIn(SECRET, content)

    def test_refresh_now_enqueues_task(self):
        """„Obnovit nyní“ zařadí úlohu obnovy."""
        response = self.call("post", {"action": "refresh"})
        self.refresh_task.assert_called_once_with("manual")
        self.assertEqual(response.context_data["notice"], "core.templates.admin.db_copy.queued.refresh")
        self.assertFalse(response.context_data["notice_is_error"])

    def test_snapshot_enqueues_task_for_valid_name(self):
        """Platný volný název zařadí vytvoření snapshotu."""
        self.call("post", {"action": "snapshot", "name": "po_importu"})
        self.snapshot_task.assert_called_once_with("po_importu")

    def test_snapshot_rejects_invalid_and_taken_names(self):
        """Neplatný nebo obsazený název je odmítnut s důvodem a nic se nezařadí."""
        for name, reason in (
            ("Spatne Jmeno", "core.db_copy.snapshot.invalid_name"),
            ("pred_importem", "core.db_copy.snapshot.name_taken"),
        ):
            with self.subTest(name=name):
                response = self.call("post", {"action": "snapshot", "name": name})
                self.assertEqual(response.context_data["notice"], reason)
                self.assertTrue(response.context_data["notice_is_error"])
        self.snapshot_task.assert_not_called()

    def test_delete_runs_and_reports(self):
        """Smazání snapshotu proběhne hned a stránka ohlásí výsledek."""
        with patch(
            "core.db_copy.jobs.delete_snapshot", return_value=jobs.JobOutcome(started=True, succeeded=True)
        ) as delete:
            response = self.call("post", {"action": "delete", "name": "pred_importem"})
        delete.assert_called_once_with("pred_importem")
        self.assertEqual(response.context_data["notice"], "core.templates.admin.db_copy.deleted")

    def test_busy_import_refuses_actions(self):
        """Když běží hromadný import, akce nezačne a stránka uvede důvod."""
        self.redis.set(RedisConnector.IMPORT_DATA_LOCK_KEY, "import-token")
        response = self.call("post", {"action": "refresh"})
        self.refresh_task.assert_not_called()
        self.assertEqual(response.context_data["notice"], "core.db_copy.busy.import")
        self.assertIn('id="db-copy-import-running"', response.content.decode())

    def test_busy_copy_refuses_actions(self):
        """Když běží jiná úloha kopie, akce nezačne a stránka uvede důvod."""
        self.redis.set(RedisConnector.IMPORT_DATA_LOCK_KEY, f"{jobs.LOCK_TOKEN_PREFIX}refresh:x")
        response = self.call("post", {"action": "snapshot", "name": "novy"})
        self.snapshot_task.assert_not_called()
        self.assertEqual(response.context_data["notice"], "core.db_copy.busy.copy")

    def test_copy_lock_without_status_shows_running(self):
        """Drží-li zámek úloha kopie bez uloženého stavu (vypršel), stránka ji ukáže jako běžící a akce vypne."""
        self.redis.set(RedisConnector.IMPORT_DATA_LOCK_KEY, f"{jobs.LOCK_TOKEN_PREFIX}refresh:x")
        response = self.call()
        content = response.content.decode()
        self.assertIn('id="db-copy-running"', content)
        self.assertNotIn("None", content[content.index('id="db-copy-running"') :].split("</p>")[0])
        self.assertIn('value="core.templates.admin.db_copy.refresh_now" disabled', content)
        self.assertIn('value="core.templates.admin.db_copy.create_snapshot" disabled', content)

    def test_stale_running_status_without_copy_lock_is_ignored(self):
        """Uložený stav běžící úlohy bez zámku úlohy kopie se jako běžící úloha neukáže."""
        self.redis.set(jobs.STATUS_RUNNING_KEY, '{"job": "refresh", "name": null, "started_at": "x", "token": "t"}')
        response = self.call()
        self.assertIsNone(response.context_data["running"])
        self.assertNotIn('id="db-copy-running"', response.content.decode())

    def test_snapshot_name_never_reaches_javascript(self):
        """Název snapshotu s uvozovkami je v potvrzení smazání jen escapovaný v atributu ``data-confirm``."""
        name = 'x\');alert("pwn");//'
        overview = {**OVERVIEW, "snapshots": [{**OVERVIEW["snapshots"][0], "name": name}]}
        with patch("core.db_copy.jobs.target_overview", return_value=overview):
            content = self.call().content.decode()
        escaped = "x&#x27;);alert(&quot;pwn&quot;);//"
        self.assertIn(f'data-confirm="core.templates.admin.db_copy.delete_confirm {escaped}"', content)
        self.assertNotIn(name, content)
        self.assertNotIn("onsubmit", content)
        handlers = re.findall(r"\son[a-z]+=\"[^\"]*\"", content)
        self.assertFalse([handler for handler in handlers if "pwn" in handler], handlers)
        script = content[content.index("<script>") : content.index("</script>")]
        self.assertNotIn("pwn", script)

    def test_leftover_schemas_are_listed_with_size_and_status_without_actions(self):
        """Schémata čekající na smazání se vypíšou escapovaná, s velikostí a stavem a bez formuláře."""
        name = '_retired_<b>"x"'
        leftovers = [
            {"name": name, "kind": jobs.LEFTOVER_RETIRED, "size_bytes": 5 * 1_048_576, "held": True},
            {"name": "_staging_aktualni_1", "kind": jobs.LEFTOVER_STAGING, "size_bytes": None, "held": True},
            {"name": "_retired_volne", "kind": jobs.LEFTOVER_RETIRED, "size_bytes": 1_048_576, "held": False},
        ]
        status = "core.templates.admin.db_copy.leftover.status."
        for running, staging_status in ((False, "held"), (True, "running_job")):
            with self.subTest(running=running):
                if running:
                    self.redis.set(RedisConnector.IMPORT_DATA_LOCK_KEY, f"{jobs.LOCK_TOKEN_PREFIX}refresh:x")
                overview = {**OVERVIEW, "leftovers": [dict(item) for item in leftovers]}
                with patch("core.db_copy.jobs.target_overview", return_value=overview):
                    response = self.call()
                shown = response.context_data["leftovers"]
                self.assertEqual([item["size_mb"] for item in shown], [5.0, None, 1.0])
                self.assertEqual(
                    [item["status_label"] for item in shown],
                    [f"{status}held", f"{status}{staging_status}", f"{status}next_job"],
                )
                content = response.content.decode()
                start = content.index('id="db-copy-leftovers"')
                table = content[start : content.index("</table>", start)]
                self.assertIn("_retired_&lt;b&gt;&quot;x&quot;", table)
                self.assertNotIn(name, content)
                self.assertIn("<td>–</td>", table)
                self.assertNotIn("<form", table)

    def test_no_leftover_table_without_leftovers(self):
        """Bez schémat čekajících na smazání stránka tabulku nevypíše."""
        self.assertNotIn('id="db-copy-leftovers"', self.call().content.decode())

    def test_target_error_reason_is_translated_and_escaped(self):
        """
        Důvod, proč databázi kopie nelze přečíst, se ukáže přeložený a escapovaný.

        Testy nemají přeložený katalog, takže ``translate_status_value`` dostane texty s parametry přímo.
        Důvod nastavení ani spojení neukáže název třídy výjimky.
        """
        texts = {
            "core.db_copy.failure.configuration": "Chyba nastavení: {detail}",
            "core.db_copy.failure.connection": "Spojení selhalo: {detail}",
            "core.db_copy.failure.unexpected": "Neočekávaná chyba ({error})",
        }
        secret_detail = "The server secret has no DB_COPY_PASS key for the copy writer account."
        connection_detail = 'connection to server at "copy.internal.example", port 5432 failed: database "<x>" missing'
        cases = (
            ("core.db_copy.failure.configuration", {"detail": secret_detail}, f"Chyba nastavení: {secret_detail}"),
            (
                "core.db_copy.failure.connection",
                {"detail": connection_detail},
                "Spojení selhalo: connection to server at &quot;copy.internal.example&quot;, port 5432 failed: "
                "database &quot;&lt;x&gt;&quot; missing",
            ),
            (
                "core.db_copy.failure.unexpected",
                {"error": "InvalidTextRepresentation"},
                "Neočekávaná chyba (InvalidTextRepresentation)",
            ),
        )
        for reason_id, params, shown in cases:
            with self.subTest(reason=reason_id):
                overview = {**OVERVIEW, "snapshots": [], "error": {"id": reason_id, "params": params}}
                with (
                    patch("core.db_copy.jobs.target_overview", return_value=overview),
                    patch("core.utils._", side_effect=lambda text: texts.get(text, text)),
                ):
                    content = self.call().content.decode()
                start = content.index('id="db-copy-target-error"')
                notice = content[start : content.index("</p>", start)]
                self.assertIn(f"core.templates.admin.db_copy.target_unavailable ({shown})", notice)
                self.assertNotIn('"<x>"', content)
                self.assertNotIn("CopyConfigurationError", notice)
                self.assertNotIn("OperationalError", notice)

    def test_last_failure_and_warnings_are_translated(self):
        """Poslední selhání a upozornění se zobrazí přeložené přes ``translate_status_value``."""
        self.redis.set(
            jobs.STATUS_FAILURE_KEY,
            '{"job": "refresh", "name": null, "at": "2026-12-02T02:31:00", "reason": {"id": "core.db_copy.failure.insufficient_resources", "params": {}}}',
        )
        self.redis.set(
            jobs.STATUS_WARNINGS_KEY, '[{"id": "core.db_copy.warning.missing_account", "params": {"account": "x"}}]'
        )
        response = self.call()
        self.assertEqual(response.context_data["last_failure"]["text"], "core.db_copy.failure.insufficient_resources")
        self.assertEqual(response.context_data["warnings"], ["core.db_copy.warning.missing_account"])
        content = response.content.decode()
        self.assertIn('id="db-copy-last-failure"', content)
        self.assertIn('id="db-copy-warnings"', content)


class ImportPageCopyLockTest(SimpleTestCase):
    """Stránka hromadného importu rozliší zámek držený úlohou kopie DB."""

    def render_import_page(self, lock_token):
        """
        Vykreslí GET stránky importu se zadaným tokenem zámku.

        :param lock_token: Hodnota zámku importu v Redis.
        :return: HTML obsah stránky.
        """
        fake = FakeRedis(initial={RedisConnector.IMPORT_DATA_LOCK_KEY: lock_token}, decode_responses=True)
        request = RequestFactory().get("/admin/import-data/")
        request.user = _RenderUser(1)
        with (
            patch.object(AmcrCustomAdminSite, "get_app_list", return_value=[]),
            patch.object(AmcrCustomAdminSite, "each_context", return_value={}),
            patch.object(AmcrCustomAdminSite, "redis_connector", fake),
            patch("core.admin_sites.is_maintenance_in_progress", return_value=True),
            patch(
                "core.admin_sites.check_import_report_directory",
                return_value=("/tmp/fake-import-dir", "/tmp/fake-import-dir/reports", None),
            ),
        ):
            response = AmcrCustomAdminSite().import_data(request)
            response.render()
        return response.content.decode()

    def test_copy_job_message(self):
        """Drží-li zámek úloha kopie, stránka importu to řekne zvlášť."""
        content = self.render_import_page(f"{jobs.LOCK_TOKEN_PREFIX}refresh:abc")
        self.assertIn("core.templates.admin.import_data.db_copy_is_running", content)
        self.assertNotIn("core.templates.admin.import_data.import_is_running", content)

    def test_import_lock_keeps_import_message(self):
        """Drží-li zámek import, zůstane původní zpráva."""
        content = self.render_import_page("import-token")
        self.assertIn("core.templates.admin.import_data.import_is_running", content)
        self.assertNotIn("core.templates.admin.import_data.db_copy_is_running", content)

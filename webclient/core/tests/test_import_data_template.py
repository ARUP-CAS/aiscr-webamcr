"""Test pro ``admin/import_data/import_data.html`` — pořadí větví ``job_id``/``import_data_running``
vůči ``maintenance``.

Ověřuje přímo vykreslením šablony (bez ``AmcrCustomAdminSite.import_data``/``change_list.html``
scaffoldingu), že polling UI běžící úlohy a lock-busy reset zůstávají dosažitelné i po skončení
odstávky (``{% if not maintenance %}`` dřív blokoval obě větve, zatímco polling ``<script>``
byl vázaný jen na ``job_id`` a padal na chybějících
DOM elementech).
"""

from django.template.loader import get_template
from django.test import SimpleTestCase
from django.utils import translation

TEMPLATE_NAME = "admin/import_data/import_data.html"

BASE_CONTEXT = {
    "app_list": [],
    "is_popup": False,
    "has_permission": True,
    "site_url": "/",
    "available_apps": [],
}


class ImportDataTemplateBranchOrderTest(SimpleTestCase):
    """Ověřuje, že šablona řadí ``job_id``/``import_data_running`` před ``not maintenance``."""

    def _render(self, **context_overrides):
        """Vykreslí šablonu s ``BASE_CONTEXT`` doplněným o zadané klíče.

        :param context_overrides: Klíče kontextu specifické pro daný scénář (``maintenance``,
            ``import_data_running``, ``job_id`` …).
        :return: Vykreslený HTML výstup jako řetězec.
        """
        template = get_template(TEMPLATE_NAME)
        return template.render(dict(BASE_CONTEXT, **context_overrides))

    def test_own_job_polling_ui_renders_after_maintenance_ends(self):
        """Vlastní běžící úloha musí vykreslit polling shell i skript, i když ``maintenance`` skončila.

        Jobs mají TTL až 48 h, takže admin může úlohu znovu otevřít poté, co odstávka skončí.
        """
        html = self._render(
            maintenance=False,
            import_data_running=True,
            job_id="job-123",
            url="/progress/",
            url_stop="/stop/",
            url_start="/start/",
            url_cancel="/cancel/",
            url_reset="/reset/",
            performed_action_label="Insert",
        )
        self.assertIn('id="progressBarBoxData"', html)
        self.assertIn('id="processCurrentStatus"', html)
        # The polling <script> must accompany the polling markup, not render on its own.
        self.assertIn("const requestUrl", html)
        self.assertNotIn("core.templates.admin.import_data.not_maintenance", html)

    def test_lock_busy_reset_renders_after_maintenance_ends(self):
        """Lock jiného admina musí zůstat viditelný s dostupným resetem i mimo odstávku."""
        html = self._render(
            maintenance=False,
            import_data_running=True,
            url_reset="/reset-active/",
        )
        self.assertIn('id="resetImportBusy"', html)
        self.assertIn("core.templates.admin.import_data.import_is_running", html)
        self.assertNotIn("core.templates.admin.import_data.not_maintenance", html)
        # No job_id in this context, so the polling shell/script must not render.
        self.assertNotIn('id="progressBarBoxData"', html)
        self.assertNotIn("const requestUrl", html)

    def test_idle_state_still_shows_not_maintenance_message(self):
        """Bez běžící úlohy a bez cizího locku musí mimo odstávku zůstat původní chování."""
        html = self._render(maintenance=False, import_data_running=False)
        self.assertIn("core.templates.admin.import_data.not_maintenance", html)
        self.assertNotIn('id="id_data_file"', html)
        self.assertNotIn('id="progressBarBoxData"', html)

    def test_upload_form_renders_during_maintenance_when_idle(self):
        """Beze změny: v odstávce bez běžící úlohy se pořád nabízí upload formulář."""
        html = self._render(maintenance=True, import_data_running=False)
        self.assertIn('id="id_data_file"', html)
        self.assertNotIn("core.templates.admin.import_data.not_maintenance", html)

    def test_polling_ui_shows_continue_on_error_choice(self):
        """Stránka běžící úlohy ukáže, zda admin zvolil pokračování importu po chybě."""
        polling_context = {"maintenance": True, "job_id": "job-123", "url": "/progress/", "url_reset": "/reset/"}
        with translation.override("en"):
            continued = self._render(continue_on_error=True, **polling_context)
            stopped = self._render(continue_on_error=False, **polling_context)
            yes_label = translation.gettext("core.template_filters.true_false.true.label")
            no_label = translation.gettext("core.template_filters.true_false.false.label")
        self.assertIn(f'<span id="continueOnError">{yes_label}</span>', continued)
        self.assertIn(f'<span id="continueOnError">{no_label}</span>', stopped)

    def test_polling_ui_shows_null_values_choice(self):
        """Stránka běžící úlohy ukáže hodnoty pro prázdnou buňku, nebo že prázdná je jen prázdná buňka."""
        polling_context = {"maintenance": True, "job_id": "job-123", "url": "/progress/", "url_reset": "/reset/"}
        with translation.override("en"):
            with_values = self._render(null_values=["NA", "null"], **polling_context)
            without_values = self._render(null_values=[], **polling_context)
        self.assertIn('<span id="nullValues"><code>NA</code>, <code>null</code></span>', with_values)
        self.assertIn('<span id="nullValues">', without_values)
        self.assertNotIn('<span id="nullValues"><code>', without_values)

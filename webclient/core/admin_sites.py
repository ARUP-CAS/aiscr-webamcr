import json
import logging
import os
import random
import secrets
import string

import pandas as pd
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.translation import gettext as _
from rosetta.templatetags.rosetta import can_translate as rosetta_can_translate

from .connectors import RedisConnector
from .forms import ImportDataAdminForm
from .import_data_mappers import ImportDataMissingFileError
from .import_maintenance import acquire_import_lock_during_maintenance
from .setting_models import CustomAdminSettings
from .utils import (
    ImportReportIndexError,
    check_import_report_directory,
    check_import_report_index_files_exist,
    is_maintenance_in_progress,
    read_import_report_index,
)

logger = logging.getLogger(__name__)


class AmcrCustomAdminSite(admin.AdminSite):
    """Vlastní admin site AMČR s reorganizovanou strukturou menu a správou dat."""

    def get_app_list(self, request, app_label=None):
        """
        Reorganizuje seznam aplikací v admin rozhraní do požadované struktury menu.

        :param request: HTTP požadavek.
        :param app_label: Volitelný label aplikace pro filtrování.
        :return: Vrací reorganizovaný seznam aplikací.
        """
        if app_label:
            return super().get_app_list(request, app_label)

        original_app_list = super().get_app_list(request)

        model_lookup = {}
        for app in original_app_list:
            for model in app.get("models", []):
                key = (app["app_label"], model["object_name"])
                model_lookup[key] = model

        def find_model(al, object_name):
            """Vrací model ze lookup slovníku podle aplikace a názvu objektu."""
            return model_lookup.get((al, object_name))

        def custom_link(name, url=None):
            """Vytvoří strukturu pro vlastní odkaz v admin menu."""
            return {
                "name": name,
                "object_name": name,
                "perms": {"add": False, "change": False, "delete": False, "view": True},
                "admin_url": url,
                "add_url": None,
                "view_only": True,
            }

        def make_section(name, app_label_key, models):
            """Vytvoří sekci admin menu s filtrovanými modely."""
            filtered = [m for m in models if m is not None]
            if not filtered:
                return None
            return {
                "name": name,
                "app_label": app_label_key,
                "app_url": "",
                "has_module_perms": True,
                "models": filtered,
            }

        new_app_list = []

        # 1. Systémová nastavení
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.systemova_nastaveni"),
            "systemova_nastaveni",
            [
                find_model("core", "CustomAdminSettings"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 2. Správa DB a repozitáře
        if request.user.is_superuser:
            section = make_section(
                _("core.admin_site.AmcrCustomAdminSite.sprava_db"),
                "sprava_db",
                [
                    custom_link(
                        _("core.admin_site.AmcrCustomAdminSite.aktualizovat_metadata"), reverse("admin:update_metadata")
                    ),
                    custom_link(
                        _("core.admin_site.AmcrCustomAdminSite.aktualizovat_katastry"),
                        reverse("admin:update_katastry"),
                    ),
                    custom_link(_("core.admin_site.AmcrCustomAdminSite.hromadny_import"), reverse("admin:import_data")),
                    custom_link(
                        _("core.admin_site.AmcrCustomAdminSite.hromadny_import_reporty"),
                        reverse("admin:import_reports"),
                    ),
                    custom_link(
                        _("core.admin_site.AmcrCustomAdminSite.spravovat_doi_igsn"), reverse("admin:update_doi")
                    ),
                    custom_link(_("core.admin_site.AmcrCustomAdminSite.kopie_db"), reverse("admin:db_copy")),
                ],
            )
            if section:
                new_app_list.append(section)

        # 3. Správa heslářů
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.sprava_heslaru"),
            "sprava_heslaru",
            [
                find_model("heslar", "Heslar"),
                find_model("heslar", "HeslarDatace"),
                find_model("heslar", "HeslarDokumentTypMaterial"),
                find_model("heslar", "HeslarHierarchie"),
                find_model("heslar", "HeslarNazev"),
                find_model("heslar", "HeslarOdkaz"),
                find_model("uzivatel", "Organizace"),
                find_model("uzivatel", "Osoba"),
                find_model("heslar", "RuianKatastr"),
                find_model("heslar", "RuianKraj"),
                find_model("heslar", "RuianOkres"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 4. Správa letů
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.sprava_letu"),
            "sprava_letu",
            [
                find_model("dokument", "Let"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 5. Správa odstávek
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.sprava_odstavek"),
            "sprava_odstavek",
            [
                find_model("core", "OdstavkaSystemu"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 6. Správa oprávnění
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.sprava_opravneni"),
            "sprava_opravneni",
            [
                find_model("core", "Permissions"),
                find_model("auth", "Group"),
                find_model("authtoken", "TokenProxy"),
                find_model("core", "PermissionsSkip"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 7. Správa překladů
        if rosetta_can_translate(request.user):
            section = make_section(
                _("core.admin_site.AmcrCustomAdminSite.sprava_prekladu"),
                "sprava_prekladu",
                [
                    custom_link("Rosetta", reverse("rosetta-file-list", kwargs={"po_filter": "project"})),
                ],
            )
            if section:
                new_app_list.append(section)

        # 8. Správa periodických úloh
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.sprava_uloh"),
            "sprava_uloh",
            [
                find_model("django_celery_beat", "ClockedSchedule"),
                find_model("django_celery_beat", "CrontabSchedule"),
                find_model("django_celery_beat", "IntervalSchedule"),
                find_model("django_celery_beat", "PeriodicTask"),
                find_model("django_celery_beat", "SolarSchedule"),
                find_model("django_celery_results", "GroupResult"),
                find_model("django_celery_results", "TaskResult"),
                find_model("heslar", "RuianSyncRun"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 9. Správa uživatelů
        section = make_section(
            _("core.admin_site.AmcrCustomAdminSite.sprava_uzivatelu"),
            "sprava_uzivatelu",
            [
                find_model("uzivatel", "User"),
                find_model("uzivatel", "NotificationsLog"),
            ],
        )
        if section:
            new_app_list.append(section)

        # 10. Logy API
        section = make_section(
            _("api.admin_site.AmcrCustomAdminSite.logy_api"),
            "logy_api",
            [
                find_model("api", "ApiRequestLog"),
            ],
        )
        if section:
            new_app_list.append(section)

        return new_app_list

    redis_connector = RedisConnector().get_connection_decode()

    @staticmethod
    def _read_file(uploaded_file, context):
        """
        Načte CSV/XLSX soubor se seznamem identifikátorů a převede jej na DataFrame.

        :param uploaded_file: Nahraný soubor z formuláře; podle ``content_type`` se načte jako CSV nebo Excel.
        :param context: Slovník kontextu pro šablonu; při chybě čtení nebo neplatném formátu se do něj uloží klíč ``error``.
        :return: DataFrame s jedním sloupcem ``ident_cely`` indexovaným touto hodnotou, nebo ``None`` při chybě.
        """
        sheet = None
        if uploaded_file.content_type == "text/csv":
            try:
                sheet = pd.read_csv(uploaded_file, sep=",", dtype=str)
            except Exception as err:
                logger.debug(
                    "core.admin_sites.AmcrCustomAdminSite.update_metadata_file_upload" ".cannot_read_file",
                    extra={"error": err},
                )
                context["error"] = _("fedora_management.admin.YourCustomAdminSite.cannot_read_file")
        else:
            try:
                sheet = pd.read_excel(uploaded_file)
            except Exception as err:
                logger.debug(
                    "core.admin_sites.AmcrCustomAdminSite.update_metadata_file_upload" ".cannot_read_file",
                    extra={"error": err},
                )
                context["error"] = _("fedora_management.admin.YourCustomAdminSite.cannot_read_file")
        if sheet is None:
            return None
        if sheet.shape[1] != 1:
            context["error"] = _("fedora_management.admin.YourCustomAdminSite.too_many_columns")
            sheet = None
        if isinstance(sheet, pd.DataFrame):
            sheet.columns = [
                "ident_cely",
            ]
            sheet["ident_cely"] = sheet["ident_cely"].str.strip()
            sheet = sheet.set_index("ident_cely")
        return sheet

    def update_doi(self, request):
        """
        Zpracuje hromadnou aktualizaci DOI/IGSN podle nahraného seznamu identifikátorů.

        :param request: HTTP požadavek; u ``POST`` od superuživatele validuje formulář, připraví job v Redis a vrátí stránku průběhu.
        :return: Odpověď ``TemplateResponse`` s formulářem nebo stránkou spuštěného jobu.
        """
        from pid.forms import UpdateDocumentObjectIdentifierFileForm

        context = {
            "app_list": self.get_app_list(request),
            **self.each_context(request),
        }
        if request.method == "POST" and request.user.is_superuser:
            form = UpdateDocumentObjectIdentifierFileForm(request.POST, request.FILES)
            context["form"] = form
            if form.is_valid():
                uploaded_file = form.cleaned_data["ident_list_file"]
                sheet = self._read_file(uploaded_file, context)
                if isinstance(sheet, pd.DataFrame):
                    job_id = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(20))
                    job_id = f"update_pid_{job_id}"
                    self.redis_connector.set(job_id, "0;" + ";".join(sheet.index.unique().tolist()))
                    performed_action = form.cleaned_data["performed_action"]
                    context["url"] = reverse("pid:continue-processing", args=[job_id, performed_action])
            return TemplateResponse(request, "admin/update_running_job.html", context)
        else:
            context["form"] = UpdateDocumentObjectIdentifierFileForm()
        return TemplateResponse(request, "admin/doi_management/update_doi.html", context)

    def update_metadata_file_upload(self, request):
        """
        Zpracuje hromadnou aktualizaci metadat ve Fedora repozitáři.

        :param request: HTTP požadavek; u ``POST`` od superuživatele validuje formulář, připraví job v Redis a vrátí stránku průběhu.
        :return: Odpověď ``TemplateResponse`` s formulářem nebo stránkou spuštěného jobu.
        """
        from fedora_management.forms import UpdateMetadataFileForm

        context = {
            "app_list": self.get_app_list(request),
            **self.each_context(request),
        }
        if request.method == "POST" and request.user.is_superuser:
            form = UpdateMetadataFileForm(request.POST, request.FILES)
            if form.is_valid():
                uploaded_file = form.cleaned_data["ident_list_file"]
                sheet = self._read_file(uploaded_file, context)
                if isinstance(sheet, pd.DataFrame):
                    job_id = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(20))
                    job_id = f"update_metadata_{job_id}"
                    self.redis_connector.set(job_id, "0;" + ";".join(sheet.index.unique().tolist()))
                    context["url"] = reverse("fedora:continue-processing", args=[job_id])
            return TemplateResponse(request, "admin/update_running_job.html", context)
        else:
            context["form"] = UpdateMetadataFileForm()
        return TemplateResponse(request, "admin/fedora_management/update_metadata.html", context)

    def update_katastry_file_upload(self, request):
        """
        Zpracuje hromadný přepočet katastrů u záznamů Projekt/AZ/SN.

        Přijímá CSV/XLSX se sloupcem ``ident_cely`` (jeden záznam na řádek),
        založí job v Redis pod prefixem ``update_katastry_`` a deleguje vlastní
        zpracování na :class:`heslar.views.ContinueKatastrProcessing` (polovaný
        z JS na stránce průběhu).

        :param request: HTTP požadavek; ``POST`` od superuživatele validuje formulář a připraví job.
        :return: Odpověď ``TemplateResponse`` s formulářem nebo stránkou průběhu.
        """
        from heslar.forms import UpdateKatastryFileForm
        from heslar.views import UPDATE_KATASTRY_PREFIX, UPDATE_KATASTRY_REDIS_EXPIRATION

        context = {
            "app_list": self.get_app_list(request),
            **self.each_context(request),
        }
        if request.method == "POST" and request.user.is_superuser:
            form = UpdateKatastryFileForm(request.POST, request.FILES)
            context["form"] = form
            if form.is_valid():
                uploaded_file = form.cleaned_data["ident_list_file"]
                sheet = self._read_file(uploaded_file, context)
                if isinstance(sheet, pd.DataFrame):
                    # ``secrets`` místo ``random``: ``random`` je předvídatelný
                    # generátor, a kdo klíč uhodne, může cizí job přepsat.
                    # Expirace brání tomu, aby nedokončené joby zůstaly
                    # v Redis natrvalo – stejně jako u ``import_data_*``.
                    job_id = f"{UPDATE_KATASTRY_PREFIX}{secrets.token_urlsafe(24)}"
                    self.redis_connector.set(
                        job_id,
                        "0;" + ";".join(sheet.index.unique().tolist()),
                        ex=UPDATE_KATASTRY_REDIS_EXPIRATION,
                    )
                    context["url"] = reverse("heslar:continue-processing-katastry", args=[job_id])
            return TemplateResponse(request, "admin/update_running_job.html", context)
        else:
            context["form"] = UpdateKatastryFileForm()
        return TemplateResponse(request, "admin/heslar/update_katastry.html", context)

    IMPORT_ZIP_MAX_UNCOMPRESSED_SIZE = 1024 * 1024 * 1024  # 1024 MB
    # Velikost chunku komprimovaného ZIPu ve stagingu do Redis. Zdrojová konstanta,
    # neladí se za běhu; drží každý SET/GET v řádu desítek ms a hodnotu pod proto-max-bulk-len.
    IMPORT_DATA_REDIS_CHUNK_SIZE = 64 * 1024 * 1024  # 64 MiB

    def _import_performed_action_labels(self):
        """
        Vrátí mapu kódů akcí importu na jejich lidsky čitelné popisky.

        :return: Slovník ``{kód akce: přeložený popisek}`` pro zobrazení ve stavu importu.
        """
        return {
            ImportDataAdminForm.PERFORMED_ACTION_INSERT: _("core.forms.ImportDataAdminForm.insert"),
            ImportDataAdminForm.PERFORMED_ACTION_UPDATE: _("core.forms.ImportDataAdminForm.update"),
            ImportDataAdminForm.PERFORMED_ACTION_DELETE: _("core.forms.ImportDataAdminForm.delete"),
        }

    @staticmethod
    def _import_directory_settings():
        """
        Načte nastavení importu z ``CustomAdminSettings`` (``import_directory_settings``).

        :return: Slovník nastavení; prázdný, pokud nastavení chybí nebo není platný JSON.
        """
        try:
            import_directory_settings_obj = CustomAdminSettings.objects.get(item_id="import_directory_settings")
            return json.loads(import_directory_settings_obj.value)
        except (CustomAdminSettings.DoesNotExist, json.JSONDecodeError, ValueError):
            return {}

    def _import_directory_configured(self):
        """
        Zjistí, zda je nakonfigurovaný a dostupný adresář pro import binárních souborů.

        :return: ``True``, pokud je ``DIRECTORY_PATH`` nastavený a ukazuje na existující adresář.
        """
        import_directory_path = self._import_directory_settings().get("DIRECTORY_PATH")
        return bool(import_directory_path and os.path.isdir(import_directory_path))

    def _import_data_form(self):
        """
        Vytvoří prázdný formulář importu s výchozími hodnotami pro prázdné buňky z nastavení importu.

        Výchozí hodnoty jsou v klíči ``NULL_VALUES`` v ``import_directory_settings`` jako text oddělený
        čárkou (např. ``"NA, null"``); prázdný text znamená, že prázdná je jen buňka bez textu. Bez klíče
        pole předvyplní výchozí hodnoty samotného pole formuláře (``ImportDataAdminForm.null_values``).

        :return: Instance ``ImportDataAdminForm``.
        """
        null_values = self._import_directory_settings().get("NULL_VALUES")
        return ImportDataAdminForm(initial={} if null_values is None else {"null_values": null_values})

    def _render_lock_busy(self, request, context):
        """
        Vykreslí stránku s hláškou ``import_is_running`` — globální lock drží jiný admin.

        Symetrický protějšek k ``_render_import_polling_ui`` pro větev „jiný admin má lock“.
        Kontext se nedotýká dat importu ani validace.

        :param request: HTTP požadavek.
        :param context: Základní kontext šablony (``app_list``, ``maintenance`` …).
        :return: ``TemplateResponse`` s hláškou o běžícím importu jiného admina.
        """
        context = dict(context)
        context["import_data_running"] = True
        # No-arg reset: the blocked admin does not know the running job's id, so the endpoint
        # resolves it from IMPORT_DATA_ACTIVE_JOB_KEY.
        context["url_reset"] = reverse("core:data-import-reset-active")
        return TemplateResponse(request, "admin/import_data/import_data.html", context)

    def _render_import_polling_ui(self, request, context, job_id):
        """
        Vykreslí polling UI navázané na běžící nebo terminální importní úlohu ``job_id``.

        Do kontextu vkládá pouze ne-datové položky (URL, popisek akce, volbu pokračování po chybě,
        hodnotu pro prázdné buňky, konfigurace adresáře);
        veškerá importní a validační data si stránka tahá z progress endpointu.

        :param request: HTTP požadavek.
        :param context: Základní kontext šablony (``app_list``, ``maintenance`` …).
        :param job_id: Identifikátor importní úlohy, na kterou se stránka naváže.
        :return: ``TemplateResponse`` s polling UI bez validačních dat v kontextu.
        """
        performed_action = self.redis_connector.get(f"import_performed_action_{job_id}") or None
        context = dict(context)
        context["job_id"] = job_id
        context["url"] = reverse("core:data-import-progress", args=[job_id])
        context["url_stop"] = reverse("core:data-import-stop", args=[job_id])
        context["url_start"] = reverse("core:data-import-start", args=[job_id])
        context["url_cancel"] = reverse("core:data-import-cancel", args=[job_id])
        context["url_reset"] = reverse("core:data-import-reset", args=[job_id])
        context["performed_action"] = performed_action
        context["performed_action_label"] = self._import_performed_action_labels().get(
            performed_action, performed_action
        )
        # Volba z formuláře, aby admin viděl, zda import po chybě pokračuje; bez klíče import končí.
        context["continue_on_error"] = self.redis_connector.get(f"import_stop_when_error_{job_id}") == "0"
        context["null_values"] = json.loads(self.redis_connector.get(f"import_null_values_{job_id}") or "[]")
        context["import_directory_configured"] = self._import_directory_configured()
        return TemplateResponse(request, "admin/import_data/import_data.html", context)

    def import_data(self, request):
        """
        Přijme nahraný ZIP hromadného importu a zařadí jeho validaci do fronty (accept-and-enqueue).

        Validace ani import už neběží v HTTP požadavku: POST komprimovaný ZIP nastageuje
        do Redis po chuncích, získá globální importní lock, nastaví fázi ``validating`` a dispatchne
        ``cron.tasks.run_data_import_validation``. Stránka pak jen polluje progress endpoint —
        žádná importní ani validační data se nevykreslují z kontextu POSTu.

        Znovuotevření stránky (GET) se naváže na běžící úlohu daného uživatele přes
        ``import_data_current_job_{user_id}``.

        Paměťová charakteristika: ``data_file.read()`` načte celý komprimovaný upload
        (~200-330 MB pro max. úlohu) najednou do RAM web workeru a slicing chunků drží druhou
        referenci — přechodný špičkový nárůst ~250-500 MB na jeden upload. Globální lock serializuje
        uploady, takže špičkuje jen jeden uWSGI worker; buffery se uvolní návratem požadavku.

        :param request: HTTP požadavek; při ``POST`` od superuživatele zvaliduje formulář a zařadí
            validaci do fronty.
        :return: ``TemplateResponse`` s polling UI, upload formulářem nebo chybovou hláškou.
        :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.
        """
        if not request.user.is_superuser:
            raise PermissionDenied

        from cron import tasks

        maintenance = is_maintenance_in_progress()
        # Missing Redis key returns None, so bool(get(...)) is False when no import lock is held.
        import_data_running = bool(self.redis_connector.get(RedisConnector.IMPORT_DATA_LOCK_KEY))
        from core.db_copy.jobs import lock_holder as db_copy_lock_holder

        context = {
            "app_list": self.get_app_list(request),
            "maintenance": maintenance,
            "import_data_running": import_data_running,
            # Zámek importu drží úloha kopie DB: stránka to řekne zvlášť.
            "db_copy_running": db_copy_lock_holder(self.redis_connector) == "copy",
            **self.each_context(request),
        }

        # Own-job gate (GET branch): if the requesting admin already has a non-terminal
        # job, always bind the page to it and never accept a new upload. This gate is advisory and not
        # atomic — the real serialization is the global lock acquire below.
        current_job_id = self.redis_connector.get(f"import_data_current_job_{request.user.id}") or None
        if current_job_id:
            phase = self.redis_connector.get(f"import_data_phase_{current_job_id}")
            if phase in (
                tasks.IMPORT_PHASE_VALIDATING,
                tasks.IMPORT_PHASE_AWAITING_APPROVAL,
                tasks.IMPORT_PHASE_IMPORTING,
            ):
                return self._render_import_polling_ui(request, context, current_job_id)

        # Global-lock-busy gate (maintenance-independent): another admin's pipeline holds the
        # lock. Checked before the maintenance gate so the reset affordance stays reachable even
        # after maintenance ends while that job is still running (jobs carry up to a 48h TTL and
        # there is no reaper — manual reset is the only recovery).
        if import_data_running:
            return self._render_lock_busy(request, context)

        # Maintenance gate: reject uploads outside maintenance mode.
        if not maintenance:
            context["form"] = self._import_data_form()
            return TemplateResponse(request, "admin/import_data/import_data.html", context)

        # Report-directory gate: the XLSX report is the durable record of every run (customer
        # decision) — an import that cannot save its report must not be allowed to start at all,
        # so this is checked before the form is even shown, not just before file-import work
        # later in cron.tasks.
        _import_directory_path, _reports_directory_path, report_dir_error = check_import_report_directory()
        if report_dir_error:
            logger.error(
                "core.admin_sites.AmcrCustomAdminSite.import_data.report_directory_not_configured",
                extra={"error": report_dir_error},
            )
            context["error_message"] = _("core.admin.import_data.error.import_error")
            context["error_message_details"] = _("cron.tasks.run_data_import.import_directory_not_configured")
            return TemplateResponse(request, "admin/import_data/import_data.html", context)

        if request.method == "POST":
            form = ImportDataAdminForm(request.POST, request.FILES)
            if not form.is_valid():
                context["form"] = form
                return TemplateResponse(request, "admin/import_data/import_data.html", context)
            context["form"] = form
            performed_action = form.cleaned_data["performed_action"]
            stop_when_error = not form.cleaned_data["continue_on_error"]
            null_values = form.cleaned_data["null_values"]
            data_file = form.cleaned_data.get("data_file")
            if not data_file:
                context["error_message"] = _("core.admin.import_data.error.import_error")
                context["error_message_details"] = str(ImportDataMissingFileError())
                return TemplateResponse(request, "admin/import_data/import_data.html", context)

            job_id = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(20))
            lock_token = secrets.token_hex(16)

            # Atomic acquire is the real serialization guarantee; on a TOCTOU race with
            # another upload, fall back to the import_is_running page.
            acquired = acquire_import_lock_during_maintenance(
                self.redis_connector, lock_token, tasks.IMPORT_DATA_RUNNING_TTL_SECONDS
            )
            if acquired is None:
                context["maintenance"] = False
                return TemplateResponse(request, "admin/import_data/import_data.html", context)
            if not acquired:
                return self._render_lock_busy(request, context)

            ttl = tasks.IMPORT_DATA_RUNNING_TTL_SECONDS
            # Publish routing/recovery metadata BEFORE the risky data_file.read()/chunk pipeline
            # below — if the web worker is OOM-killed mid-read, the no-arg reset must still be able
            # to resolve the orphaned lock via IMPORT_DATA_ACTIVE_JOB_KEY.
            self.redis_connector.set(f"import_data_current_job_{request.user.id}", job_id, ex=ttl)
            # Lock → job back-reference so a superuser can manually reset this job from anywhere.
            self.redis_connector.set(RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, job_id, ex=ttl)
            self.redis_connector.set(f"import_data_phase_{job_id}", tasks.IMPORT_PHASE_VALIDATING, ex=ttl)
            self.redis_connector.set(f"import_data_lock_token_{job_id}", lock_token, ex=ttl)
            self.redis_connector.set(f"import_data_user_{job_id}", request.user.id, ex=ttl)
            self.redis_connector.set(
                f"import_data_status_message_tr_{job_id}",
                tasks.translation_value("cron.tasks.run_data_import.validating"),
                ex=ttl,
            )
            self.redis_connector.set(f"import_performed_action_{job_id}", performed_action, ex=ttl)
            self.redis_connector.set(f"import_stop_when_error_{job_id}", int(stop_when_error), ex=ttl)
            self.redis_connector.set(f"import_null_values_{job_id}", json.dumps(null_values), ex=ttl)

            chunk_count = 0
            try:
                # Stage the compressed ZIP in Redis, chunked. Binary chunks are
                # written through the bytes connection so they are not utf-8 mangled.
                file_bytes = data_file.read()
                chunk_size = self.IMPORT_DATA_REDIS_CHUNK_SIZE
                chunk_count = (len(file_bytes) + chunk_size - 1) // chunk_size
                bytes_connector = RedisConnector.get_connection()
                pipe = bytes_connector.pipeline()
                for i in range(chunk_count):
                    pipe.set(
                        f"import_data_file_{job_id}_{i}",
                        file_bytes[i * chunk_size : (i + 1) * chunk_size],
                        ex=tasks.IMPORT_DATA_RUNNING_TTL_SECONDS,
                    )
                pipe.execute()

                self.redis_connector.set(f"import_data_file_chunks_{job_id}", chunk_count, ex=ttl)
                self.redis_connector.set(f"import_data_validation_total_{job_id}", 0, ex=ttl)
                self.redis_connector.set(f"import_data_validation_progress_{job_id}", 0, ex=ttl)
                self.redis_connector.set(f"import_data_valid_{job_id}", "0", ex=ttl)

                tasks.run_data_import_validation.delay(job_id, request.user.id, lock_token, performed_action)
            except Exception as err:
                logger.exception(
                    "core.admin_sites.AmcrCustomAdminSite.import_data.dispatch_failed", extra={"error": err}
                )
                # On dispatch failure release the lock and delete every staged chunk key plus the
                # count and the per-user pointer.
                RedisConnector.release_import_lock(self.redis_connector, lock_token)
                stray_keys = [f"import_data_file_{job_id}_{i}" for i in range(chunk_count)]
                stray_keys.append(f"import_data_file_chunks_{job_id}")
                self.redis_connector.delete(*stray_keys)
                # Compare-then-delete: after the lock release above, a racing upload may already own
                # these pointers, so only remove them if they still point at this job.
                RedisConnector.delete_if_value_matches(
                    self.redis_connector, f"import_data_current_job_{request.user.id}", job_id
                )
                RedisConnector.delete_if_value_matches(
                    self.redis_connector, RedisConnector.IMPORT_DATA_ACTIVE_JOB_KEY, job_id
                )
                context["error_message"] = _("core.admin.import_data.error.import_error")
                context["error_message_details"] = _("core.admin.import_data.error.unexpected_error")
                return TemplateResponse(request, "admin/import_data/import_data.html", context)

            logger.debug(
                "core.admin_sites.AmcrCustomAdminSite.import_data.enqueued",
                extra={"job_id": job_id, "count": chunk_count},
            )
            return self._render_import_polling_ui(request, context, job_id)

        context["form"] = self._import_data_form()
        return TemplateResponse(request, "admin/import_data/import_data.html", context)

    def import_reports(self, request):
        """
        Zobrazí index uložených XLSX reportů hromadného importu (zákaznický požadavek).

        Report je jediný trvalý záznam importu (bez nového DB modelu — zákaznické rozhodnutí),
        takže tato stránka dělá historii reportů dohledatelnou i po expiraci Redis klíčů a po
        uzavření polling UI dané úlohy.

        :param request: HTTP požadavek; přístup mají pouze superuživatelé.
        :return: ``TemplateResponse`` se seznamem reportů a odkazy ke stažení.
        :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.
        """
        if not request.user.is_superuser:
            raise PermissionDenied

        from cron import tasks

        context = {
            "app_list": self.get_app_list(request),
            **self.each_context(request),
        }

        _import_directory_path, reports_directory_path, dir_error = check_import_report_directory(check_writable=False)
        if dir_error:
            logger.error(
                "core.admin_sites.AmcrCustomAdminSite.import_reports.report_directory_not_configured",
                extra={"error": dir_error},
            )
            context["error_message"] = _("core.templates.admin.import_reports.directory_not_configured")
            context["entries"] = []
            return TemplateResponse(request, "admin/import_data/import_reports.html", context)

        stage_labels = {
            tasks.IMPORT_PHASE_VALIDATING: _("core.templates.admin.import_reports.stage_validating"),
            tasks.IMPORT_PHASE_AWAITING_APPROVAL: _("core.templates.admin.import_reports.stage_awaiting_approval"),
            tasks.IMPORT_PHASE_IMPORTING: _("core.templates.admin.import_reports.stage_importing"),
            tasks.IMPORT_PHASE_FINISHED: _("core.templates.admin.import_reports.stage_finished"),
            tasks.IMPORT_PHASE_STOPPED: _("core.templates.admin.import_reports.stage_stopped"),
            tasks.IMPORT_PHASE_CANCELED: _("core.templates.admin.import_reports.stage_canceled"),
            tasks.IMPORT_PHASE_FAILED: _("core.templates.admin.import_reports.stage_failed"),
        }

        entries = read_import_report_index(reports_directory_path)
        try:
            check_import_report_index_files_exist(entries, reports_directory_path)
        except ImportReportIndexError:
            # Entries are mutated in place before the raise, so the "exists" flag is already set on
            # every entry — the page still renders the full list, just flagged (customer requirement:
            # an index/disk mismatch must never be silently hidden).
            context["error_message"] = _("core.templates.admin.import_reports.missing_files_error")

        for entry in entries:
            entry["stage_label"] = stage_labels.get(entry.get("stage"), entry.get("stage") or "")

        context["entries"] = entries
        return TemplateResponse(request, "admin/import_data/import_reports.html", context)

    def db_copy(self, request):
        """
        Stránka kopie DB: stav průběžné kopie, poslední selhání, snapshoty, schémata čekající na smazání a akce.

        Schémata čekající na smazání (pracovní a vyřazená) mají velikost a stav: pracovní schéma běžící
        úlohy, schéma držené jiným spojením, nebo schéma, které smaže příští úloha; smazat je ze stránky
        nelze. Akce ``refresh`` a ``snapshot`` zařadí Celery úlohu, ``delete`` smaže snapshot hned. Žádná akce
        nezačne, když zámek importu drží hromadný import nebo jiná úloha kopie; heslo zapisujícího účtu
        se nikde nezobrazuje.

        :param request: HTTP požadavek; ``POST`` s polem ``action`` provede akci.
        :return: ``TemplateResponse`` stránky kopie DB.
        :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.
        """
        if not request.user.is_superuser:
            raise PermissionDenied
        from core.db_copy import config as db_copy_config
        from core.db_copy import jobs as db_copy_jobs
        from core.utils import translate_status_value

        def translate(reason):
            return translate_status_value(json.dumps(reason)) if reason else None

        copy_settings = db_copy_config.load_settings()
        context = {
            "app_list": self.get_app_list(request),
            "page_name": _("core.admin_site.AmcrCustomAdminSite.kopie_db"),
            "configured": copy_settings is not None,
            **self.each_context(request),
        }
        if copy_settings is None:
            return TemplateResponse(request, "admin/db_copy/db_copy.html", context)

        if request.method == "POST":
            notice, notice_is_error = self._db_copy_action(request, db_copy_jobs)
            context.update(notice=translate(notice), notice_is_error=notice_is_error)

        state = db_copy_jobs.status(self.redis_connector)
        overview = db_copy_jobs.target_overview(copy_settings)
        job_labels = {
            db_copy_jobs.JOB_REFRESH: _("core.db_copy.job.refresh"),
            db_copy_jobs.JOB_SNAPSHOT: _("core.db_copy.job.snapshot"),
            db_copy_jobs.JOB_DELETE_SNAPSHOT: _("core.db_copy.job.delete_snapshot"),
        }
        running = state["running"]
        if running and running.get("job"):
            running["label"] = job_labels.get(running["job"], running["job"])
        failure = state["last_failure"]
        if failure:
            failure["label"] = job_labels.get(failure.get("job"), failure.get("job"))
            failure["text"] = translate(failure.get("reason"))
        for snapshot in overview["snapshots"]:
            snapshot["size_mb"] = round(snapshot["size_bytes"] / 1_048_576, 1)
        leftover_kinds = {
            db_copy_jobs.LEFTOVER_STAGING: _("core.templates.admin.db_copy.leftover.kind.staging"),
            db_copy_jobs.LEFTOVER_RETIRED: _("core.templates.admin.db_copy.leftover.kind.retired"),
        }
        for leftover in overview["leftovers"]:
            size = leftover["size_bytes"]
            leftover["size_mb"] = None if size is None else round(size / 1_048_576, 1)
            leftover["kind_label"] = leftover_kinds[leftover["kind"]]
            if running and leftover["kind"] == db_copy_jobs.LEFTOVER_STAGING:
                leftover["status_label"] = _("core.templates.admin.db_copy.leftover.status.running_job")
            elif leftover["held"]:
                leftover["status_label"] = _("core.templates.admin.db_copy.leftover.status.held")
            else:
                leftover["status_label"] = _("core.templates.admin.db_copy.leftover.status.next_job")
        refresh_time = copy_settings.refresh_time
        context.update(
            target=copy_settings.public_summary(),
            reader_role=copy_settings.reader_role,
            refresh_time=f"{refresh_time[0]:02d}:{refresh_time[1]:02d}" if refresh_time else None,
            parallel_connections=copy_settings.parallel_connections,
            running=running,
            import_running=state["lock_holder"] == "import",
            last_failure=failure,
            warnings=[translate(item) for item in state["warnings"]],
            rolling=overview["rolling"],
            snapshots=overview["snapshots"],
            leftovers=overview["leftovers"],
            target_error=translate(overview["error"]),
        )
        return TemplateResponse(request, "admin/db_copy/db_copy.html", context)

    def _db_copy_action(self, request, db_copy_jobs):
        """
        Provede akci stránky kopie DB.

        :param request: ``POST`` požadavek s polem ``action`` (``refresh``, ``snapshot``, ``delete``)
            a u snapshotu polem ``name``.
        :param db_copy_jobs: Modul ``core.db_copy.jobs``.
        :return: Dvojice ``(důvod {"id", "params"}, je_chyba)`` pro zprávu na stránce.
        """
        from core.db_copy import pipeline as db_copy_pipeline
        from cron import tasks

        holder = db_copy_jobs.lock_holder(self.redis_connector)
        if holder is not None:
            busy = "core.db_copy.busy.copy" if holder == "copy" else "core.db_copy.busy.import"
            return {"id": busy, "params": {}}, True
        action = request.POST.get("action")
        name = (request.POST.get("name") or "").strip()
        if action == "refresh":
            tasks.db_copy_refresh.delay("manual")
            return {"id": "core.templates.admin.db_copy.queued.refresh", "params": {}}, False
        if action == "snapshot":
            try:
                db_copy_pipeline.validate_snapshot_name(name)
            except db_copy_pipeline.CopyJobError as error:
                return {"id": error.reason_id, "params": error.params}, True
            if db_copy_jobs.snapshot_name_taken(name):
                return {"id": "core.db_copy.snapshot.name_taken", "params": {"name": name}}, True
            tasks.db_copy_snapshot.delay(name)
            return {"id": "core.templates.admin.db_copy.queued.snapshot", "params": {"name": name}}, False
        if action == "delete":
            outcome = db_copy_jobs.delete_snapshot(name)
            if outcome.succeeded:
                return {"id": "core.templates.admin.db_copy.deleted", "params": {"name": name}}, False
            return outcome.reason, True
        return {"id": "core.templates.admin.db_copy.unknown_action", "params": {}}, True

    def get_urls(
        self,
    ):
        """
        Vrátí vlastní URL cesty admin site pro hromadné operace.

        :return: Seznam URL vzorů rozšířený o cesty pro aktualizaci metadat,
            aktualizaci DOI/IGSN, hromadný import dat a index jeho uložených reportů.
        """
        return [
            path(
                "update-metadata/",
                self.admin_view(self.update_metadata_file_upload),
                name="update_metadata",
            ),
            path(
                "update-katastry/",
                self.admin_view(self.update_katastry_file_upload),
                name="update_katastry",
            ),
            path(
                "update-doi/",
                self.admin_view(self.update_doi),
                name="update_doi",
            ),
            path(
                "import-data/",
                transaction.non_atomic_requests(self.admin_view(self.import_data)),
                name="import_data",
            ),
            path(
                "import-data-reports/",
                self.admin_view(self.import_reports),
                name="import_reports",
            ),
            path(
                "db-copy/",
                self.admin_view(self.db_copy),
                name="db_copy",
            ),
        ] + super().get_urls()

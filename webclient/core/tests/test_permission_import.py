"""Testy atomického importu úplné matice oprávnění."""

import io
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from unittest import mock

import pandas as pd
from core.admin import PermissionAdmin, PermissionSkipAdmin
from core.constants import PERMISSIONS_ADMIN_MAX_DISPLAYED_ISSUES
from core.models import Permissions, PermissionsSkip
from core.permission_validation import POLICY_COLUMNS, PermissionPolicyError, PolicyIssue
from core.services import PermissionService
from django.contrib import messages
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.translation import gettext
from openpyxl import Workbook

SOURCE = Path(__file__).resolve().parents[1] / "resources" / "uzivatelska_prava.csv"


def _source():
    """Vrátí nový soubor s verzovanou maticí."""
    return SimpleUploadedFile(SOURCE.name, SOURCE.read_bytes())


def _invalid_frame(kind):
    """Připraví matici s vybranou chybou ve zdrojových datech."""
    frame = pd.read_csv(SOURCE)
    if kind == "action":
        frame.loc[0, "action"] = "unknown-action"
    elif kind == "address":
        frame.loc[0, "URL"] = "missing-route/"
    elif kind == "role":
        frame.loc[0, "Základní_B"] = "invalid"
    elif kind == "condition":
        frame.loc[0, "Stav_B"] = "invalid"
    return frame


def _invalid_csv(kind="action"):
    """Vrátí neplatný CSV soubor s vybranou kategorií chyby."""
    frame = _invalid_frame(kind)
    if kind == "header":
        frame = frame.rename(columns={"app": "wrong-header"})
    return frame.to_csv(index=False).encode()


def _snapshot():
    """Zachytí hodnoty oprávnění bez pořadí a generovaných ID."""
    return Counter(
        Permissions.objects.values_list(
            "address_in_app", "action", "main_role_id", "base", "status", "ownership", "accessibility"
        )
    )


def _xlsx_source(frame=None, invalid_header=False):
    """Převede verzovanou CSV matici do importního listu XLSX."""
    frame = pd.read_csv(SOURCE) if frame is None else frame
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "URLs"
    sheet.append(
        [
            "app",
            "URL",
            "action",
            "Základní",
            None,
            None,
            None,
            None,
            "Stav",
            None,
            None,
            None,
            "Vlastnictví",
            None,
            None,
            None,
            "Přístupnost",
            None,
            None,
            None,
        ]
    )
    if invalid_header:
        sheet.cell(1, 4, "wrong-header")
    sheet.append(["app", "URL", "action", "A", *list("BCDE") * 4])
    for values in frame.iloc[:, : len(POLICY_COLUMNS)].itertuples(index=False, name=None):
        sheet.append([None if pd.isna(value) else value for value in values])
    result = io.BytesIO()
    workbook.save(result)
    return SimpleUploadedFile("permissions.xlsx", result.getvalue())


class PermissionImportTest(TestCase):
    """Používá skutečné záznamy matice v izolované testovací databázi."""

    @classmethod
    def setUpTestData(cls):
        """Založí standardní role a rozpoznatelné předchozí oprávnění."""
        cls.groups = {
            pk: Group.objects.get_or_create(pk=pk, defaults={"name": name})[0]
            for pk, name in ((1, "Badatel"), (2, "Archeolog"), (3, "Archivář"), (4, "Admin"))
        }
        Permissions.objects.all().delete()
        Permissions.objects.create(address_in_app="previous/", main_role=cls.groups[1], action="dok_edit", base=False)

    def test_invalid_rows_leave_previous_policy_untouched(self):
        """Chybná akce, adresa i buňka role se vypíšou před smazáním."""
        frame = pd.read_csv(SOURCE)
        frame.loc[0, "action"] = "unknown-action"
        frame.loc[1, "URL"] = "missing-route/"
        frame.loc[2, "Základní_B"] = "invalid"
        source = SimpleUploadedFile("invalid.csv", frame.to_csv(index=False).encode())
        before = _snapshot()
        with self.assertRaises(PermissionPolicyError) as caught:
            PermissionService().run(source)
        self.assertEqual(_snapshot(), before)
        self.assertIn("unknown-action", str(caught.exception))
        self.assertIn("missing-route/", str(caught.exception))
        self.assertIn("Základní_B", str(caught.exception))

    def test_missing_standard_group_leaves_previous_policy_untouched(self):
        """Chybějící standardní skupina přeruší import bez náhrady matice."""
        before = _snapshot()
        with mock.patch("core.services.Group.objects.in_bulk", return_value={1: self.groups[1]}):
            with self.assertRaises(PermissionPolicyError) as caught:
                PermissionService().run(_source())
        self.assertIn("2, 3, 4", str(caught.exception))
        self.assertEqual(_snapshot(), before)

    def test_late_write_failure_rolls_back_delete_and_creates(self):
        """Chyba po několika zápisech vrátí databázi do původního stavu."""
        before = _snapshot()
        create = Permissions.objects.create
        count = 0

        def fail_after_writes(**kwargs):
            nonlocal count
            count += 1
            if count == 8:
                raise RuntimeError("injected write failure")
            return create(**kwargs)

        with mock.patch.object(Permissions.objects, "create", side_effect=fail_after_writes):
            with self.assertRaises(PermissionPolicyError):
                PermissionService().run(_source())
        self.assertEqual(count, 8)
        self.assertEqual(_snapshot(), before)

    def test_repeated_csv_and_xlsx_import_are_equivalent(self):
        """Opakované importy a oba vstupní formáty vytvoří stejnou politiku."""
        summary = PermissionService().run(_source())
        first = _snapshot()
        self.assertEqual(len(summary), len(pd.read_csv(SOURCE)))
        self.assertEqual(list(summary.columns), ["app", "URL", "action"])
        PermissionService().run(_source())
        self.assertEqual(_snapshot(), first)
        PermissionService().run(_xlsx_source())
        self.assertEqual(_snapshot(), first)

    def test_cli_invalid_policy_raises_command_error_and_keeps_previous(self):
        """CLI předá chybu jako nenulový výsledek a původní matice zůstane."""
        before = _snapshot()
        for kind in ("header", "role", "condition", "address", "action"):
            with self.subTest(kind=kind):
                with mock.patch(
                    "core.management.commands.import_permissions.open",
                    mock.mock_open(read_data=_invalid_csv(kind)),
                    create=True,
                ):
                    with self.assertRaises(CommandError) as caught:
                        call_command("import_permissions", stdout=io.StringIO())
                self.assertTrue(str(caught.exception))
                self.assertEqual(_snapshot(), before)

    def test_admin_upload_reports_invalid_csv_and_xlsx(self):
        """Administrace oznámí chybu obou formátů bez zprávy o úspěchu."""
        admin = PermissionAdmin(Permissions, AdminSite())
        before = _snapshot()
        for kind in ("header", "role", "condition", "address", "action"):
            files = (
                SimpleUploadedFile("invalid.csv", _invalid_csv(kind)),
                _xlsx_source(_invalid_frame(kind), invalid_header=kind == "header"),
            )
            for source in files:
                with self.subTest(kind=kind, filename=source.name):
                    request = RequestFactory().post("/", {"file": source})
                    request.user = mock.Mock()
                    request.user.has_perm.return_value = True
                    with mock.patch.object(admin, "message_user") as message:
                        response = admin.import_file(request)
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(message.call_args.args[2], 40)
                    self.assertTrue(message.call_args.args[1])
                    self.assertEqual(_snapshot(), before)

    def test_admin_upload_without_a_file_shows_the_form_error(self):
        """Prázdné odeslání zobrazí chybu formuláře bez změny oprávnění."""
        admin = PermissionAdmin(Permissions, AdminSite())
        request = RequestFactory().post("/")
        request.user = mock.Mock()
        request.user.has_perm.return_value = True
        before = _snapshot()
        with mock.patch.object(admin.admin_site, "each_context", return_value={}):
            response = admin.import_file(request)
        self.assertEqual(response.status_code, 200)
        self.assertIn("file", response.context_data["form"].errors)
        self.assertEqual(_snapshot(), before)

    def test_admin_reload_reports_invalid_tracked_policy(self):
        """Selhání opětovného načtení nevypíše úspěch ani nepřepíše záznamy."""
        admin = PermissionAdmin(Permissions, AdminSite())
        request = RequestFactory().post("/")
        request.user = mock.Mock()
        request.user.has_perm.return_value = True
        before = _snapshot()
        for kind in ("header", "role", "condition", "address", "action"):
            with self.subTest(kind=kind):
                with mock.patch("core.admin.open", mock.mock_open(read_data=_invalid_csv(kind)), create=True):
                    with mock.patch.object(admin, "message_user") as message:
                        response = admin.reload_permissions(request)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(message.call_args.args[1])
                self.assertEqual(message.call_args.args[2], 40)
                self.assertEqual(_snapshot(), before)

    def test_admin_import_and_reload_require_change_permission_and_post(self):
        """Změny matice vyžadují oprávnění a opětovné načtení používá POST."""
        admin = PermissionAdmin(Permissions, AdminSite())
        request = RequestFactory().get("/")
        request.user = mock.Mock(is_active=True, is_staff=True)
        request.user.has_perm.return_value = False
        for view in (admin.import_file, admin.reload_permissions, admin.import_success):
            with self.subTest(view=view.__name__), self.assertRaises(PermissionDenied):
                view(request)
        request.user.has_perm.return_value = True
        self.assertEqual(admin.reload_permissions(request).status_code, 405)
        post = RequestFactory().post("/")
        post.user = request.user
        self.assertEqual(admin.admin_site.admin_view(admin.reload_permissions)(post).status_code, 403)

    def test_admin_can_upload_and_reload_valid_policy(self):
        """Povolený administrátor může nahrát i znovu načíst úplnou matici."""
        admin = PermissionAdmin(Permissions, AdminSite())
        user = mock.Mock(is_active=True, is_staff=True)
        user.has_perm.return_value = True
        upload = RequestFactory().post("/", {"file": _source()})
        upload.user = user
        self.assertEqual(admin.import_file(upload).status_code, 302)
        reload_request = RequestFactory().post("/")
        reload_request.user = user
        with mock.patch.object(admin.admin_site, "each_context", return_value={}), mock.patch.object(
            admin, "message_user"
        ):
            self.assertEqual(admin.reload_permissions(reload_request).status_code, 200)
        self.assertTrue(Permissions.objects.exists())


class PermissionAdminIssueReportTest(SimpleTestCase):
    """Ověří čitelný a omezený výpis chyb matice v administraci."""

    limit = PERMISSIONS_ADMIN_MAX_DISPLAYED_ISSUES

    def _error(self, count):
        """Vytvoří výjimku s daným počtem očíslovaných chyb matice."""
        return PermissionPolicyError([PolicyIssue(f"Chyba {index}.", index + 2, "URL") for index in range(count)])

    def _submit(self, view, error):
        """Spustí view administrace, jehož import selže s danou výjimkou, a vrátí odpověď a odeslané zprávy."""
        admin = PermissionAdmin(Permissions, AdminSite())
        request = RequestFactory().post("/", {"file": _source()})
        request.user = mock.Mock()
        request.user.has_perm.return_value = True
        with mock.patch("core.admin.open", mock.mock_open(read_data=b""), create=True), mock.patch(
            "core.admin.PermissionService.run", side_effect=error
        ), mock.patch.object(admin, "message_user") as message:
            response = getattr(admin, view)(request)
        return response, [call.args[1:] for call in message.call_args_list]

    def test_many_issues_are_separate_messages_with_summary_and_full_log(self):
        """Nad limitem se zobrazí jen první chyby po jedné a zbytek zůstane v logu."""
        for view in ("import_file", "reload_permissions"):
            total = self.limit + 5
            error = self._error(total)
            with self.subTest(view=view), self.assertLogs("core.admin", level="ERROR") as logs:
                response, sent = self._submit(view, error)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(len(sent), self.limit + 1)
                shown = [str(issue) for issue in error.issues[: self.limit]]
                self.assertEqual([text for text, _level in sent[:-1]], shown)
                summary = gettext("core.admin.permissionAdmin.invalidPolicy.truncated") % {
                    "shown": self.limit,
                    "total": total,
                }
                self.assertEqual(sent[-1][0], summary)
                self.assertTrue(all(level == messages.ERROR for _text, level in sent))
                self.assertFalse(any("\n" in text for text, _level in sent))
                self.assertEqual(len(logs.records), 1)
                self.assertEqual(logs.records[0].error, str(error))
                self.assertIn(str(error.issues[-1]), logs.records[0].error)
                self.assertIn(str(error.issues[-1]), logs.records[0].getMessage())

    def test_issues_within_limit_have_no_summary(self):
        """Nejvýše limitní počet chyb se vypíše celý bez souhrnné zprávy."""
        for count in (1, self.limit):
            error = self._error(count)
            with self.subTest(count=count), self.assertLogs("core.admin", level="ERROR"):
                response, sent = self._submit("import_file", error)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(sent, [(str(issue), messages.ERROR) for issue in error.issues])


class PermissionSkipAdminTest(SimpleTestCase):
    """Ověří přístup k nahrání výjimek oprávnění a návrat z jeho výsledku."""

    def setUp(self):
        """Připraví administraci výjimek a uživatele administrace bez oprávnění."""
        self.admin = PermissionSkipAdmin(PermissionsSkip, AdminSite())
        self.user = mock.Mock(is_active=True, is_staff=True)
        self.user.has_perm.return_value = False

    def test_skip_import_requires_change_permission(self):
        """Bez oprávnění se seznam nesmaže ani se nezobrazí výsledek nahrání."""
        upload = RequestFactory().post("/", {"file": SimpleUploadedFile("skips.csv", b"IDENT_CELY;IDENT_LIST\n")})
        upload.user = self.user
        for view in (self.admin.import_skip_file, self.admin.import_skip_success):
            with self.subTest(view=view.__name__), mock.patch("core.admin.PermissionsSkip.objects.all") as rows:
                with self.assertRaises(PermissionDenied):
                    view(upload)
                rows.assert_not_called()
        self.user.has_perm.assert_called_with("core.change_permissionsskip")

    def test_missing_skip_result_returns_to_list(self):
        """Bez výsledku v cache vede přehled nahrání zpět na seznam výjimek."""
        self.user.has_perm.return_value = True
        request = RequestFactory().get("/")
        request.user = self.user
        with mock.patch("core.admin.cache") as cache:
            cache.get.return_value = None
            response = self.admin.import_skip_success(request)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("admin:core_permissionsskip_changelist"))

    def test_import_link_follows_change_permission(self):
        """Odkaz na nahrání se v seznamu nabídne jen uživateli s oprávněním."""
        request = RequestFactory().get("/")
        request.user = self.user
        for allowed in (False, True):
            self.user.has_perm.return_value = allowed
            with self.subTest(allowed=allowed), mock.patch("django.contrib.admin.ModelAdmin.changelist_view") as view:
                self.admin.changelist_view(request)
            self.assertEqual(view.call_args.args[1], {"import_skip_list": allowed})


class PermissionStartupHarnessTest(SimpleTestCase):
    """Ověří fail-fast část entrypointu bez spuštění produkčního skriptu."""

    def test_failed_import_stops_startup_continuation(self):
        """Skutečná část entrypointu nesmí po chybném importu pokračovat."""
        entrypoint = Path(__file__).resolve().parents[3] / "scripts/entrypoint.sh"
        lines = entrypoint.read_text(encoding="utf-8").splitlines()
        self.assertIn("set -e", lines)
        start = lines.index("python3 manage.py migrate")
        end = lines.index("python3 manage.py import_permissions")
        self.assertLess(end, lines.index("sudo uwsgi /scripts/uwsgi_site.ini"))
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            command = temp / "python3"
            command.write_text(
                '#!/bin/sh\nif [ "$2" = import_permissions ]; then exit "${IMPORT_RESULT}"; fi\n',
                encoding="utf-8",
            )
            command.chmod(0o755)
            (temp / "data_management.py").write_text("", encoding="utf-8")
            marker = temp / "continued"
            script = "\n".join(["set -e", *lines[start : end + 1], f"printf yes > {marker}"])
            env = {**os.environ, "PATH": f"{directory}:{os.environ.get('PATH', '')}"}
            for status in ("1", "0"):
                with self.subTest(status=status):
                    result = subprocess.run(
                        ["bash", "-c", script], cwd=temp, env={**env, "IMPORT_RESULT": status}, check=False
                    )
                    self.assertEqual(result.returncode, int(status))
                    self.assertEqual(marker.exists(), status == "0")

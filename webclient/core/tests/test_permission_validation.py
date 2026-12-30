"""Testy nedestruktivní validace zdrojové matice oprávnění."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

import pandas as pd
import xlwt
from core.admin_sites import AmcrCustomAdminSite
from core.permission_validation import (
    POLICY_COLUMNS,
    POLICY_SOURCE,
    PermissionPolicyError,
    _route_details,
    load_permission_sheet,
    validate_permission_file,
    validate_permission_sheet,
)
from core.tests.permission_fixtures import policy_source_upload, policy_workbook
from django.contrib import admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import SimpleTestCase
from django.urls import get_resolver, include, path, re_path
from django.urls.resolvers import RegexPattern, URLResolver
from openpyxl import Workbook


def _row(url="example/", action=""):
    """Sestaví platný řádek zdrojové matice."""
    row = {column: "*" for column in POLICY_COLUMNS}
    row.update({"app": "core", "URL": url, "action": action, "Základní_A": "X"})
    return row


def _details(*routes):
    """Sestaví dvojice ve tvaru ``_route_details`` pro routy, které vyžadují řádek matice."""
    return [(route, False) for route in routes]


def _sheet(*rows):
    """Převede řádky na DataFrame se stejnými sloupci jako skutečná matice."""
    return pd.DataFrame(rows, columns=POLICY_COLUMNS)


def _xlsx(row):
    """Sestaví importní list se dvěma úrovněmi hlavičky a jedním řádkem matice."""
    return policy_workbook([[row[column] for column in POLICY_COLUMNS]])


class PermissionSheetValidationTest(SimpleTestCase):
    """Kontrola formátu, podmínek a pokrytí bez databáze."""

    def _validate(self, *rows, routes=None, actions=None):
        """Ověří připravené řádky vůči malé sadě rout a akcí."""
        return validate_permission_sheet(
            _sheet(*rows),
            route_details=_details(*({"example/"} if routes is None else routes)),
            declared_actions=set() if actions is None else actions,
        )

    def test_valid_csv_and_xlsx_are_prepared_equivalently(self):
        """CSV a XLSX vytvoří stejný vstup pro validaci bez zápisu oprávnění."""
        row = _row()
        csv_file = SimpleUploadedFile("policy.csv", _sheet(row).to_csv(index=False).encode())
        csv_sheet, csv_start = load_permission_sheet(csv_file)
        excel_sheet, excel_start = load_permission_sheet(_xlsx(row))
        self.assertEqual((csv_start, excel_start), (2, 3))
        for sheet in (csv_sheet, excel_sheet):
            records, issues = validate_permission_sheet(
                sheet, route_details=_details("example/"), declared_actions=set()
            )
            self.assertFalse(issues)
            self.assertEqual(len(records), 4)
            self.assertTrue(all(record.action is None and record.base for record in records))

    def test_invalid_or_short_headers_are_reported(self):
        """Chybné hlavičky CSV a XLSX vedou ke srozumitelné chybě."""
        with self.assertRaises(PermissionPolicyError):
            load_permission_sheet(SimpleUploadedFile("policy.csv", b"app,URL\ncore,example/\n"))
        workbook = Workbook()
        workbook.active.title = "URLs"
        workbook.active.append(["app", "URL"])
        output = io.BytesIO()
        workbook.save(output)
        with self.assertRaises(PermissionPolicyError):
            load_permission_sheet(SimpleUploadedFile("policy.xlsx", output.getvalue()))

    def test_legacy_xls_is_rejected(self):
        """Starý formát XLS se odmítne, protože jeho chybové buňky by se načetly jako prázdné."""
        workbook = xlwt.Workbook()
        workbook.add_sheet("URLs").write(0, 0, "app")
        output = io.BytesIO()
        workbook.save(output)
        with self.assertRaises(PermissionPolicyError) as caught:
            load_permission_sheet(SimpleUploadedFile("policy.xls", output.getvalue()))
        self.assertEqual(
            [str(issue) for issue in caught.exception.issues], ["Soubor musí být ve formátu CSV nebo XLSX."]
        )

    def test_oversized_xlsx_is_rejected_before_the_sheet_is_read(self):
        """XLSX nad limitem velikosti po rozbalení se odmítne dřív, než se začne číst list."""
        size = 20 * 1024 * 1024
        output = io.BytesIO(_xlsx(_row()).read())
        with zipfile.ZipFile(output, "a", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("xl/padding.xml", b" " * size)
        self.assertLess(len(output.getvalue()), 1024 * 1024)
        with mock.patch("core.permission_validation.load_workbook") as load_mock:
            with self.assertRaises(PermissionPolicyError) as caught:
                load_permission_sheet(SimpleUploadedFile("policy.xlsx", output.getvalue()))
        load_mock.assert_not_called()
        self.assertEqual(
            [str(issue) for issue in caught.exception.issues], ["Soubor XLSX je po rozbalení větší než 20 MB."]
        )

    def test_row_limit_applies_to_csv_and_xlsx(self):
        """Matice s počtem řádků na limitu se načte a o řádek delší se odmítne v obou formátech."""
        for count, accepted in ((3, True), (4, False)):
            sheet = _sheet(*[_row()] * count)
            files = (
                SimpleUploadedFile("policy.csv", sheet.to_csv(index=False).encode()),
                policy_workbook(sheet.values.tolist()),
            )
            for docfile in files:
                with self.subTest(name=docfile.name, count=count), mock.patch(
                    "core.permission_validation.PERMISSIONS_MAX_ROWS", 3
                ):
                    if accepted:
                        self.assertEqual(len(load_permission_sheet(docfile)[0]), count)
                        continue
                    with self.assertRaises(PermissionPolicyError) as caught:
                        load_permission_sheet(docfile)
                    self.assertEqual(
                        [str(issue) for issue in caught.exception.issues], ["Matice má více než 3 datových řádků."]
                    )

    def test_xlsx_row_gap_is_rejected_despite_false_dimensions(self):
        """Malý XLSX s buňkou na vzdáleném řádku se odmítne před čtením v pandas, i když uvádí malé rozměry."""
        output = io.BytesIO()
        with zipfile.ZipFile(_xlsx(_row())) as source, zipfile.ZipFile(output, "w") as target:
            for name in source.namelist():
                content = source.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    content, dimensions = re.subn(rb'<dimension ref="[^"]*"', b'<dimension ref="A1:T3"', content)
                    self.assertEqual(dimensions, 1)
                    far_row = b'<row r="1000000"><c r="A1000000"><v>1</v></c></row></sheetData>'
                    content = content.replace(b"</sheetData>", far_row)
                    self.assertIn(far_row, content)
                target.writestr(name, content)
        with mock.patch("core.permission_validation.pd.read_excel") as read_mock:
            with self.assertRaises(PermissionPolicyError) as caught:
                load_permission_sheet(SimpleUploadedFile("policy.xlsx", output.getvalue()))
        read_mock.assert_not_called()
        self.assertEqual([str(issue) for issue in caught.exception.issues], ["Matice má více než 5000 datových řádků."])

    def test_empty_rows_are_skipped_without_renumbering(self):
        """Řádek jen z oddělovačů neodmítne soubor a čísla dalších řádků zůstanou zachována."""
        empty = {column: "" for column in POLICY_COLUMNS}
        records, issues = self._validate(empty, _row(), empty)
        self.assertFalse(issues)
        self.assertEqual(len(records), 4)
        invalid = _row()
        invalid["Základní_B"] = "?"
        _, issues = self._validate(empty, invalid)
        self.assertEqual({issue.row for issue in issues if issue.row}, {3})

    def test_blank_csv_line_keeps_file_line_numbers(self):
        """Prázdný řádek CSV neposune číslo hlášeného řádku."""
        invalid = _row()
        invalid["Základní_B"] = "?"
        header, valid_line, invalid_line = _sheet(_row(), invalid).to_csv(index=False).splitlines()
        content = f"{header}\n{valid_line}\n\n{invalid_line}\n"
        sheet, first_row = load_permission_sheet(SimpleUploadedFile("policy.csv", content.encode()))
        _, issues = validate_permission_sheet(
            sheet, first_row=first_row, route_details=_details("example/"), declared_actions=set()
        )
        self.assertEqual([(issue.row, issue.field) for issue in issues], [(4, "Základní_B")])

    def test_role_and_split_errors_identify_row_and_column(self):
        """Vadné role a nesouměrné alternativy vypíší konkrétní sloupce."""
        row = _row()
        row.update({"Základní_B": "?", "Stav_C": "P1 | P2", "Vlastnictví_C": "P.my | * | P.ours"})
        _, issues = self._validate(row)
        fields = {issue.field for issue in issues}
        self.assertIn("Základní_B", fields)
        self.assertIn("Vlastnictví_C", fields)
        self.assertTrue(all(issue.row == 2 for issue in issues if issue.field))

    def test_invalid_conditions_and_empty_split_are_rejected(self):
        """Chybné stavy, vlastnictví a přístupnost se nezmění v granty."""
        row = _row()
        row.update({"Stav_B": "P1 |", "Vlastnictví_C": "unknown", "Přístupnost_D": "invalid"})
        _, issues = self._validate(row)
        self.assertTrue({"Stav_B", "Vlastnictví_C", "Přístupnost_D"}.issubset({issue.field for issue in issues}))

    def test_nonblank_na_action_is_rejected_in_csv_and_xlsx(self):
        """Hodnoty jako NULL se nesmějí změnit na prázdnou akci."""
        row = _row(action="NULL")
        files = (
            SimpleUploadedFile("policy.csv", _sheet(row).to_csv(index=False).encode()),
            _xlsx(row),
        )
        for source in files:
            with self.subTest(filename=source.name):
                sheet, first_row = load_permission_sheet(source)
                _, issues = validate_permission_sheet(
                    sheet,
                    first_row=first_row,
                    route_details=_details("example/"),
                    declared_actions=set(),
                )
                self.assertTrue(any(issue.field == "action" and "NULL" in str(issue) for issue in issues))

    def test_xlsx_error_and_uncached_formula_cannot_become_blank_actions(self):
        """Chyba a nevyhodnocený vzorec se nesmějí změnit v prázdnou akci."""
        for value in ("#VALUE!", "=1+2"):
            for name in ("policy.xlsx", "policy.xls"):
                with self.subTest(value=value, name=name):
                    source = _xlsx(_row(action=value))
                    source.name = name
                    with self.assertRaises(PermissionPolicyError) as caught:
                        load_permission_sheet(source)
                    self.assertEqual(caught.exception.issues[0].row, 3)
                    self.assertEqual(caught.exception.issues[0].field, "action")

    def test_xlsx_formula_with_cached_value_remains_supported(self):
        """Vzorec s uloženým výsledkem zachová dosavadní import XLSX."""
        source = _xlsx(_row(action="=1+2"))
        output = io.BytesIO()
        with zipfile.ZipFile(source) as original, zipfile.ZipFile(output, "w") as updated:
            for entry in original.infolist():
                data = original.read(entry.filename)
                if entry.filename == "xl/worksheets/sheet1.xml":
                    data = data.replace(b"<f>1+2</f><v></v>", b"<f>1+2</f><v>3</v>")
                updated.writestr(entry, data)
        sheet, _ = load_permission_sheet(SimpleUploadedFile("policy.xlsx", output.getvalue()))
        self.assertEqual(sheet.iloc[0]["action"], 3)

    def test_invalid_condition_prefixes_are_rejected(self):
        """Podmínky vyžadují známý typ záznamu i úplný tvar."""
        row = _row()
        row.update({"Vlastnictví_B": "unknown.my", "Přístupnost_C": "invalid (ours)"})
        _, issues = self._validate(row)
        self.assertTrue({"Vlastnictví_B", "Přístupnost_C"}.issubset({issue.field for issue in issues}))

    def test_address_length_matches_database_limit(self):
        """I existující routa se musí vejít do databázového pole."""
        for length in (150, 151):
            route = "x" * (length - 1) + "/"
            _, issues = self._validate(_row(route), routes={route})
            self.assertEqual(bool(issues), length == 151)

    def test_status_range_requires_letter_prefixes(self):
        """Rozsah stavu nesmí obsahovat znaky, které vyhodnocení neumí převést."""
        row = _row()
        row["Stav_B"] = "!1-!2"
        _, issues = self._validate(row)
        self.assertTrue(any(issue.field == "Stav_B" for issue in issues))

    def test_valid_split_reuses_single_conditions(self):
        """Jedna podmínka vlastnictví platí pro obě alternativy stavu."""
        row = _row()
        row.update({"Stav_B": "P1 | P2", "Vlastnictví_B": "P.my"})
        records, issues = self._validate(row)
        self.assertFalse(issues)
        selected = [record for record in records if record.role_id == 1]
        self.assertEqual([(record.status, record.ownership) for record in selected], [("P1", "my"), ("P2", "my")])

    def test_blank_and_repeated_actions_and_new_action_coverage(self):
        """Prázdná akce a opakované akce jsou platné; deklarovaná akce nesmí chybět."""
        rows = (_row("example/", "read"), _row("second/", "read"), _row("blank/"))
        routes = {"example/", "second/", "blank/"}
        _, issues = self._validate(*rows, routes=routes, actions={"read"})
        self.assertFalse(issues)
        _, issues = self._validate(*rows, routes=routes, actions={"read", "new"})
        self.assertTrue(any("'new'" in str(issue) for issue in issues))
        _, issues = self._validate(*rows, _row("new/", "new"), routes=routes | {"new/"}, actions={"read", "new"})
        self.assertFalse(issues)
        _, issues = self._validate(*rows, routes=routes, actions={"new"})
        self.assertTrue(any(issue.field == "action" and "'read'" in str(issue) for issue in issues))

    def test_missing_and_stale_addresses_are_reported(self):
        """Chybějící i zastaralé adresy selžou."""
        _, issues = self._validate(_row("stale/"))
        messages = "\n".join(map(str, issues))
        self.assertIn("stale/", messages)
        self.assertIn("example/", messages)

    def test_comma_only_rows_do_not_change_the_imported_policy(self):
        """Prázdné řádky z exportu tabulky se nedostanou do pravidel ani do přehledu importu."""
        content = POLICY_SOURCE.read_bytes()
        empty = b"," * (len(POLICY_COLUMNS) - 1) + b"\n"
        sheet, records = validate_permission_file(policy_source_upload())
        padded_sheet, padded_records = validate_permission_file(
            SimpleUploadedFile(POLICY_SOURCE.name, content.rstrip(b"\r\n") + b"\n" + empty * 2)
        )
        self.assertEqual(padded_records, records)
        self.assertEqual(len(padded_sheet), len(sheet))

    def test_tracked_policy_is_valid_without_db_or_network(self):
        """Verzovaná matice projde kontrolou bez síťového připojení a zápisu do DB."""
        with mock.patch("socket.socket.connect", side_effect=AssertionError("network")):
            sheet, records = validate_permission_file(policy_source_upload())
        self.assertGreater(len(sheet), 0)
        self.assertGreater(len(records), len(sheet))


class PermissionRoutePatternTest(SimpleTestCase):
    """Ověří klíče vnořených, parametrických a regulárních rout."""

    def test_patterns_match_real_resolver_keys(self):
        """Kořen, lomítka, převodníky a regexy odpovídají výsledku resolveru."""

        def view(request, **kwargs):
            return HttpResponse("ok")

        patterns = [
            path("", view),
            path("nested/", include(([path("<int:item>/", view)], "nested"))),
            re_path(r"^regex/(?P<item>\d+)/$", view),
            path("without-slash", view),
        ]
        resolver = URLResolver(RegexPattern(r"^/"), patterns)
        actual = {route for route, _ in _route_details(resolver)}
        for example in ("/", "/nested/42/", "/regex/42/", "/without-slash"):
            with self.subTest(example=example):
                self.assertIn(resolver.resolve(example).route, actual)
        self.assertEqual(actual, {"", "nested/<int:item>/", r"^regex/(?P<item>\d+)/$", "without-slash"})

    def test_unrelated_route_under_admin_prefix_requires_policy(self):
        """Samotný prefix nepovažuje běžný pohled za chráněnou administraci."""
        resolver = URLResolver(RegexPattern(r"^/"), [path("admin/unprotected/", lambda request: HttpResponse())])
        with mock.patch("core.permission_validation.get_resolver", return_value=resolver):
            _, issues = validate_permission_sheet(_sheet(), declared_actions=set())
        self.assertTrue(any("admin/unprotected/" in str(issue) for issue in issues))

    def test_admin_tree_exempts_only_guarded_views(self):
        """Vlastní pohled uvnitř admin URL musí mít skutečnou admin ochranu."""
        site = admin.site._wrapped
        existing = site.get_urls()

        def view(request):
            return HttpResponse("ok")

        patterns = [path("unprotected/", view), path("protected/", site.admin_view(view)), *existing]
        with mock.patch.object(site, "get_urls", return_value=patterns):
            resolver = URLResolver(RegexPattern(r"^/"), [path("admin/", admin.site.urls)])
            details = dict(_route_details(resolver))
        self.assertFalse(details["admin/unprotected/"])
        self.assertTrue(details["admin/protected/"])
        self.assertTrue(details["admin/login/"])
        _, issues = validate_permission_sheet(_sheet(), route_details=details.items(), declared_actions=set())
        self.assertEqual([str(issue) for issue in issues], ["Routa 'admin/unprotected/' nemá platný řádek matice."])

    def test_real_admin_routes_are_all_recognised(self):
        """Skutečná administrace nevyžaduje žádný řádek matice; selhání ukazuje na změnu značení pohledů."""
        details = _route_details(get_resolver())
        routes = {route for route, _ in details}
        for route in ("admin/", "admin/login/", "admin/core/permissions/", "admin/core/permissions/import_file/"):
            self.assertIn(route, routes)
        unrecognised = [route for route, independent in details if route.startswith("admin/") and not independent]
        self.assertEqual(unrecognised, [], "Zkontrolujte AmcrCustomAdminSite.admin_view a obálky adminu v Djangu.")

    def test_view_guarded_by_another_admin_site_is_not_exempt(self):
        """Ochrana jiným admin site nevyjímá pohled uvnitř admin URL z matice."""
        site = admin.site._wrapped
        other = AmcrCustomAdminSite(name="other")
        view = other.admin_view(lambda request: HttpResponse("ok"))
        patterns = [path("other-site/", view), *site.get_urls()]
        with mock.patch.object(site, "get_urls", return_value=patterns):
            resolver = URLResolver(RegexPattern(r"^/"), [path("admin/", admin.site.urls)])
            details = dict(_route_details(resolver))
        self.assertFalse(details["admin/other-site/"])

    def test_translation_routes_require_their_matrix_rows(self):
        """Bez řádku přesměrování nebo překladového endpointu skutečná matice neprojde."""
        sheet, first_row = load_permission_sheet(policy_source_upload())
        for url, route in (("/", "rosetta/"), ("files/", "rosetta/files/"), ("translate/", "rosetta/translate/")):
            with self.subTest(route=route):
                kept = sheet[~((sheet["app"] == "rosetta") & (sheet["URL"] == url))]
                self.assertEqual(len(kept), len(sheet) - 1)
                _, issues = validate_permission_sheet(kept, first_row=first_row)
                self.assertEqual([str(issue) for issue in issues], [f"Routa {route!r} nemá platný řádek matice."])

    def test_removed_package_rows_are_rejected_as_stale(self):
        """Starší kopie matice se zrušenými řádky balíčku neprojde a chyba řádek pojmenuje."""
        for url in (
            "files/<po_filter>/",
            "files/<po_filter>/<lang_id>/<idx>/",
            "files/<po_filter>/<lang_id>/<idx>/download/",
        ):
            with self.subTest(url=url):
                row = {**_row(url), "app": "rosetta"}
                _, issues = validate_permission_sheet(_sheet(row), declared_actions=set())
                self.assertIn(
                    f"řádek 2, URL: Adresa 'rosetta/{url}' neodpovídá žádné routě.",
                    [str(issue) for issue in issues],
                )


class PermissionCheckCommandTest(SimpleTestCase):
    """Ověří skutečný příkaz v samostatném procesu bez externích služeb."""

    def test_checker_and_deployment_url_trees_match(self):
        """Izolované nastavení zachová produkční URL strom včetně Rosetty."""
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            (tmp / "policy_production_tree.py").write_text(
                "from webclient.settings.base import *\n"
                "DEBUG = False\n"
                "DATABASES = {name: {**config, 'ENGINE': 'webclient.permission_check_db'} "
                "for name, config in DATABASES.items()}\n"
                "CACHEOPS_ENABLED = False\n"
                "CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}\n",
                encoding="utf-8",
            )
            code = (
                "import json, logging, django; logging.disable(logging.CRITICAL); django.setup(); "
                "from django.urls import get_resolver; from core.permission_validation import _route_details; "
                "print(json.dumps(sorted({route for route, _ in _route_details(get_resolver())})))"
            )
            results = []
            for module in ("webclient.settings.permissions_check", "policy_production_tree"):
                env = {
                    **os.environ,
                    "DJANGO_SETTINGS_MODULE": module,
                    "PYTHONPATH": directory,
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONWARNINGS": "ignore",
                }
                result = subprocess.run(
                    [sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=60
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                results.append(json.loads(result.stdout))
            self.assertEqual(results[0], results[1])
            self.assertIn("rosetta/translate/", results[0])

    def test_uncovered_route_fails_and_valid_matrix_entry_passes(self):
        """Příkaz odmítne novou routu a přijme ji po doplnění matice."""
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            marker = tmp / "network-attempt.txt"
            (tmp / "sitecustomize.py").write_text(
                "import socket\n"
                "import psycopg2\n"
                f"marker = {str(marker)!r}\n"
                "def blocked(*args, **kwargs):\n"
                "    open(marker, 'a').write('connection\\n')\n"
                "    raise RuntimeError('network disabled')\n"
                "socket.socket.connect = blocked\n"
                "socket.socket.connect_ex = blocked\n"
                "psycopg2.connect = blocked\n",
                encoding="utf-8",
            )
            (tmp / "policy_check_settings.py").write_text(
                "from webclient.settings.permissions_check import *\nROOT_URLCONF = 'policy_check_urls'\n",
                encoding="utf-8",
            )
            (tmp / "policy_check_urls.py").write_text(
                "from django.http import HttpResponse\n"
                "from django.urls import path\n"
                "from webclient.urls import urlpatterns as original\n"
                "urlpatterns = [*original, path('permission-gate-probe/', lambda request: HttpResponse())]\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env.update({"PYTHONPATH": directory, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONWARNINGS": "ignore"})
            command = [sys.executable, "manage.py", "check_permission_policy", "--settings=policy_check_settings"]
            failed = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
            self.assertIn("permission-gate-probe/", failed.stderr)

            frame = pd.read_csv(POLICY_SOURCE)
            row = _row("permission-gate-probe/")
            for column in frame.columns:
                if column not in row:
                    row[column] = ""
            frame = pd.concat([frame, pd.DataFrame([row], columns=frame.columns)], ignore_index=True)
            updated = tmp / "permissions.csv"
            frame.to_csv(updated, index=False)
            passed = subprocess.run(
                command + ["--file", str(updated)], cwd=root, env=env, capture_output=True, text=True, timeout=60
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
            self.assertFalse(marker.exists(), "The checker attempted a network or database connection")

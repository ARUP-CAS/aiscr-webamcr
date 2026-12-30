"""Nedestruktivní kontrola zdrojové matice uživatelských oprávnění."""

import re
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile, is_zipfile

import pandas as pd
from core.constants import (
    PERMISSIONS_IMPORT_SHEET,
    PERMISSIONS_MAX_ROWS,
    PERMISSIONS_SHEET_ACTION_NAME,
    PERMISSIONS_SHEET_APP_NAME,
    PERMISSIONS_SHEET_PRISTUPNOST_NAME,
    PERMISSIONS_SHEET_STAV_NAME,
    PERMISSIONS_SHEET_URL_NAME,
    PERMISSIONS_SHEET_VLASTNICTVI_NAME,
    PERMISSIONS_SHEET_ZAKLADNI_NAME,
    PERMISSIONS_XLSX_MAX_UNCOMPRESSED_SIZE,
    ROLE_ADMIN_ID,
    ROLE_ARCHEOLOG_ID,
    ROLE_ARCHIVAR_ID,
    ROLE_BADATEL_ID,
)
from core.models import Permissions
from django.conf import settings
from django.contrib import admin
from django.urls import URLPattern, URLResolver, get_resolver
from openpyxl import load_workbook

POLICY_SOURCE = Path(settings.BASE_DIR) / "core/resources/uzivatelska_prava.csv"
POLICY_COLUMNS = [
    "app",
    "URL",
    "action",
    "Základní_A",
    *[f"Základní_{role}" for role in "BCDE"],
    *[f"Stav_{role}" for role in "BCDE"],
    *[f"Vlastnictví_{role}" for role in "BCDE"],
    *[f"Přístupnost_{role}" for role in "BCDE"],
]
MATRIX_ROLE_IDS = (ROLE_BADATEL_ID, ROLE_ARCHEOLOG_ID, ROLE_ARCHIVAR_ID, ROLE_ADMIN_ID)


STATUS_PATTERN = re.compile(r"(?:<|>)?[A-Z]{1,2}\d|[A-Z]{1,2}\d-[A-Z]{1,2}\d")
OWNERSHIP_PATTERN = re.compile(r"(?:AZ|D|EZ|P|PI|SN|U|US)\.(?:my|ours)")
ACCESSIBILITY_PATTERN = re.compile(r"(?:AZ|D|P|PI|SN)\s*\((?:my|ours)\)")


@dataclass(frozen=True)
class PolicyIssue:
    """Jedna chyba zdrojové matice nebo pokrytí routy.

    Texty chyb se záměrně nepřekládají: matici importují jen čeští správci.
    """

    message: str
    row: int | None = None
    field: str | None = None

    def __str__(self):
        """Vrátí chybu s číslem řádku a názvem sloupce, pokud jsou známé."""
        location = ", ".join(part for part in (f"řádek {self.row}" if self.row else "", self.field or "") if part)
        return f"{location}: {self.message}" if location else self.message


class PermissionPolicyError(Exception):
    """Souhrn chyb zabraňujících importu matice oprávnění."""

    def __init__(self, issues):
        """Uloží všechny chyby pro příkaz i administrační rozhraní."""
        self.issues = list(issues)
        super().__init__("\n".join(str(issue) for issue in self.issues))


@dataclass(frozen=True)
class PermissionRecord:
    """Připravené oprávnění, které dosud nebylo zapsáno do databáze."""

    address: str
    action: str | None
    role_id: int
    base: bool
    status: str | None = None
    ownership: str | None = None
    accessibility: str | None = None


def _text(value):
    """Převede prázdnou buňku na prázdný řetězec a ostatní buňky ořízne."""
    return "" if pd.isna(value) else str(value).strip()


def _check_row_count(count):
    """Odmítne matici s více datovými řádky, než dovoluje ``PERMISSIONS_MAX_ROWS``.

    :param count: Počet dosud načtených datových řádků včetně prázdných.
    :raises PermissionPolicyError: Pokud počet řádků překračuje limit.
    """
    if count > PERMISSIONS_MAX_ROWS:
        raise PermissionPolicyError([PolicyIssue(f"Matice má více než {PERMISSIONS_MAX_ROWS} datových řádků.")])


def load_permission_sheet(docfile):
    """Načte a normalizuje hlavičky CSV nebo listu XLSX bez změny databáze.

    Soubor s příponou ``.csv`` se čte jako CSV, jiný soubor musí mít obsah XLSX. Starší formát XLS se odmítne,
    protože jeho chybové buňky nelze odhalit a načetly by se jako prázdné. XLSX, jehož obsah po rozbalení překračuje
    ``PERMISSIONS_XLSX_MAX_UNCOMPRESSED_SIZE``, se odmítne ještě před čtením listu.
    Čtení obou formátů skončí chybou, jakmile počet datových řádků včetně prázdných překročí ``PERMISSIONS_MAX_ROWS``.

    :param docfile: Otevřený soubor s atributem ``name``.
    :return: Dvojice normalizovaného DataFrame a čísla prvního datového řádku.
    :raises PermissionPolicyError: Pokud formát, soubor nebo jeho hlavička nejsou platné.
    """
    name = getattr(docfile, "name", "") or ""
    try:
        if name.lower().endswith(".csv"):
            # Prázdné řádky zůstávají v tabulce, aby čísla řádků v chybách odpovídala souboru.
            sheet = pd.read_csv(docfile, keep_default_na=False, skip_blank_lines=False, nrows=PERMISSIONS_MAX_ROWS + 1)
            actual = [_text(column) for column in sheet.columns[: len(POLICY_COLUMNS)]]
            if actual != POLICY_COLUMNS:
                raise PermissionPolicyError(
                    [PolicyIssue("CSV musí obsahovat očekávané sloupce matice v daném pořadí.")]
                )
            _check_row_count(len(sheet))
            first_row = 2
        else:
            issues, formula_cells = [], []
            is_xlsx, uncompressed_size = False, 0
            if is_zipfile(docfile):
                with ZipFile(docfile) as archive:
                    is_xlsx = "xl/workbook.xml" in archive.namelist()
                    uncompressed_size = sum(info.file_size for info in archive.infolist())
            if not is_xlsx:
                raise PermissionPolicyError([PolicyIssue("Soubor musí být ve formátu CSV nebo XLSX.")])
            if uncompressed_size > PERMISSIONS_XLSX_MAX_UNCOMPRESSED_SIZE:
                limit = PERMISSIONS_XLSX_MAX_UNCOMPRESSED_SIZE // (1024 * 1024)
                raise PermissionPolicyError([PolicyIssue(f"Soubor XLSX je po rozbalení větší než {limit} MB.")])
            docfile.seek(0)
            workbook = load_workbook(docfile, read_only=True, data_only=False)
            try:
                worksheet = workbook[PERMISSIONS_IMPORT_SHEET]
                # Rozměry uvedené v souboru nemusí platit a pandas je ignoruje; bez nich se projdou stejné řádky.
                worksheet.reset_dimensions()
                for row_number, cells in enumerate(worksheet.iter_rows(max_col=20), 1):
                    _check_row_count(row_number - 2)  # první dva řádky tvoří hlavička
                    for column_number, cell in enumerate(cells, 1):
                        field = POLICY_COLUMNS[column_number - 1]
                        if cell.data_type == "e":
                            issues.append(PolicyIssue("Buňka XLSX obsahuje chybu.", row_number, field))
                        elif cell.data_type == "f":
                            formula_cells.append((row_number, column_number, field))
            finally:
                workbook.close()
            docfile.seek(0)
            sheet = pd.read_excel(docfile, PERMISSIONS_IMPORT_SHEET, keep_default_na=False)
            for row_number, column_number, field in formula_cells:
                if row_number == 1:
                    value = sheet.columns[column_number - 1] if column_number <= len(sheet.columns) else ""
                    missing = str(value).startswith("Unnamed:")
                elif row_number - 2 < len(sheet) and column_number <= len(sheet.columns):
                    missing = not _text(sheet.iloc[row_number - 2, column_number - 1])
                else:
                    missing = True
                if missing:
                    issues.append(PolicyIssue("Vzorec XLSX nemá uloženou hodnotu.", row_number, field))
            if issues:
                raise PermissionPolicyError(issues)
            if len(sheet.columns) < len(POLICY_COLUMNS) or sheet.empty:
                raise PermissionPolicyError([PolicyIssue("List XLSX nemá úplnou dvouřádkovou hlavičku matice.")])
            categories = [_text(sheet.columns[index]) for index in (3, 8, 12, 16)]
            headings = [_text(value) for value in sheet.iloc[0, : len(POLICY_COLUMNS)]]
            expected = [
                PERMISSIONS_SHEET_APP_NAME,
                PERMISSIONS_SHEET_URL_NAME,
                PERMISSIONS_SHEET_ACTION_NAME,
                "A",
                *list("BCDE") * 4,
            ]
            expected_categories = [
                PERMISSIONS_SHEET_ZAKLADNI_NAME,
                PERMISSIONS_SHEET_STAV_NAME,
                PERMISSIONS_SHEET_VLASTNICTVI_NAME,
                PERMISSIONS_SHEET_PRISTUPNOST_NAME,
            ]
            if categories != expected_categories or headings != expected:
                raise PermissionPolicyError([PolicyIssue("List XLSX musí obsahovat očekávanou hlavičku matice.")])
            sheet = sheet.iloc[1:].reset_index(drop=True)
            first_row = 3
        sheet = sheet.iloc[:, : len(POLICY_COLUMNS)].copy()
        sheet.columns = POLICY_COLUMNS
        return sheet, first_row
    except PermissionPolicyError:
        raise
    except Exception as error:
        raise PermissionPolicyError([PolicyIssue(f"Soubor matice nelze načíst: {error}")]) from error


def _is_guarded_admin_view(view):
    """Určí, zda pohled chrání hlavní admin site, nebo jde o jeho veřejné přihlášení.

    Django označuje své obálky atributem ``admin_site`` (``AdminSite.get_urls``) nebo ``model_admin``
    (``ModelAdmin.get_urls``). Pohledy obalené přes ``admin_view`` označuje ``AmcrCustomAdminSite.admin_view``.

    :param view: Pohled vzoru uvnitř administrační části URL.
    :return: ``True``, pokud pohled nevyžaduje řádek matice oprávnění.
    """
    model_admin = getattr(view, "model_admin", None)
    owner = getattr(view, "admin_site", None) or getattr(model_admin, "admin_site", None)
    return owner == admin.site or view == admin.site.login


def _route_details(resolver):
    """Vrátí všechny vzory pod resolverem a informaci, zda vyžadují řádek matice.

    :param resolver: Kořenový resolver URL.
    :return: Dvojice ``(routa, nezávisle chráněná)``; routa má stejný tvar jako ``resolver_match.route``
        a nezávisle chráněné jsou pohledy skutečného adminu a debug toolbaru.
    """

    def visit(current, prefix="", admin_tree=False, debug_tree=False):
        for pattern in current.url_patterns:
            part = str(pattern.pattern)
            route = prefix + part.removeprefix("^") if prefix else part
            if isinstance(pattern, URLResolver):
                is_admin = (
                    not prefix
                    and route == "admin/"
                    and pattern.app_name == "admin"
                    and pattern.namespace == admin.site.name
                )
                is_debug = (
                    not prefix
                    and route == "__debug__/"
                    and getattr(pattern.urlconf_name, "__name__", "") == "debug_toolbar.urls"
                )
                yield from visit(pattern, route, admin_tree or is_admin, debug_tree or is_debug)
            elif isinstance(pattern, URLPattern):
                is_admin_view = admin_tree and _is_guarded_admin_view(pattern.callback)
                yield route, is_admin_view or debug_tree

    return list(visit(resolver))


def _is_blank(row):
    """Určí, zda jsou všechny buňky řádku matice prázdné.

    :param row: Řádek matice.
    :return: ``True`` pro řádek, který v souboru zůstal jen z oddělovačů.
    """
    return not any(_text(value) for value in row)


def _address(row):
    """Sestaví adresu stejně jako existující import, včetně kořenové cesty.

    :param row: Řádek matice obsahující sloupce aplikace a URL.
    :return: Adresa uložená v oprávnění.
    """
    app, url = _text(row.iloc[0]), _text(row.iloc[1])
    if url == "/":
        url = ""
    return url if app == "core" else f"{app}/{url}"


def _parts(value):
    """Rozdělí podmínku do alternativ při zachování prázdných položek.

    :param value: Hodnota buňky matice.
    :return: Seznam alternativ podmínky.
    """
    return [_text(part) for part in _text(value).split("|")]


def _parse_role(row, row_number, role, address, action):
    """Připraví všechny alternativy jedné role nebo vrátí jejich chyby.

    :param row: Řádek zdrojové matice.
    :param row_number: Číslo řádku ve zdrojovém souboru.
    :param role: Označení role B–E.
    :param address: Adresa uložená v oprávnění.
    :param action: Pojmenovaná akce nebo ``None``.
    :return: Připravené záznamy a chyby zpracování dané role.
    """
    issues = []
    role_id = MATRIX_ROLE_IDS["BCDE".index(role)]
    base = _text(row[f"Základní_{role}"])
    if base not in ("X", "*"):
        return [], [PolicyIssue("Očekává se X nebo *.", row_number, f"Základní_{role}")]
    if base == "X":
        for name in ("Stav", "Vlastnictví", "Přístupnost"):
            if _text(row[f"{name}_{role}"]) not in ("X", "*"):
                issues.append(PolicyIssue("Pro zakázanou roli se očekává X nebo *.", row_number, f"{name}_{role}"))
        return [PermissionRecord(address, action, role_id, False)], issues

    statuses = _parts(row[f"Stav_{role}"])
    ownerships = _parts(row[f"Vlastnictví_{role}"])
    accessibilities = _parts(row[f"Přístupnost_{role}"])
    for field, parts in (("Vlastnictví", ownerships), ("Přístupnost", accessibilities)):
        if len(parts) not in (1, len(statuses)):
            issues.append(
                PolicyIssue("Počet alternativ musí být 1 nebo stejný jako u stavu.", row_number, f"{field}_{role}")
            )
    for value in statuses:
        if value != "*" and not STATUS_PATTERN.fullmatch(value):
            issues.append(PolicyIssue(f"Neplatná stavová podmínka {value!r}.", row_number, f"Stav_{role}"))
    for value in ownerships:
        if value != "*" and not OWNERSHIP_PATTERN.fullmatch(value):
            issues.append(PolicyIssue(f"Neplatná podmínka vlastnictví {value!r}.", row_number, f"Vlastnictví_{role}"))
    for value in accessibilities:
        if value != "*" and not ACCESSIBILITY_PATTERN.fullmatch(value):
            issues.append(PolicyIssue(f"Neplatná podmínka přístupnosti {value!r}.", row_number, f"Přístupnost_{role}"))
    if issues:
        return [], issues

    def ownership_value(value):
        return (
            None
            if value == "*"
            else (
                Permissions.ownershipChoices.my if value.endswith((".my", "(my)")) else Permissions.ownershipChoices.our
            )
        )

    records = []
    for index, status in enumerate(statuses):
        ownership = ownerships[0] if len(ownerships) == 1 else ownerships[index]
        accessibility = accessibilities[0] if len(accessibilities) == 1 else accessibilities[index]
        records.append(
            PermissionRecord(
                address,
                action,
                role_id,
                True,
                None if status == "*" else status,
                ownership_value(ownership),
                ownership_value(accessibility),
            )
        )
    return records, []


def validate_permission_sheet(sheet, first_row=2, route_details=None, declared_actions=None):
    """Zkontroluje zdrojovou matici a připraví záznamy bez zápisu do databáze.

    :param sheet: DataFrame s normalizovanými sloupci ``POLICY_COLUMNS``.
    :param first_row: Číslo prvního datového řádku ve zdrojovém souboru.
    :param route_details: Volitelné dvojice ve tvaru ``_route_details``; výchozí jsou skutečné routy.
    :param declared_actions: Volitelná množina deklarovaných akcí.
    :return: Dvojice připravených záznamů a všech nalezených chyb.
    """
    routes, required_routes = set(), set()
    for route, independent in _route_details(get_resolver()) if route_details is None else route_details:
        routes.add(route)
        if not independent:
            required_routes.add(route)
    declared = set(Permissions.actionChoices.values if declared_actions is None else declared_actions)
    issues, records, valid_routes, valid_actions = [], [], set(), set()

    for index, (_, row) in enumerate(sheet.iterrows(), start=first_row):
        if _is_blank(row):
            continue
        row_issues, row_records = [], []
        app, url, action = _text(row.iloc[0]), _text(row.iloc[1]), _text(row.iloc[2])
        address = _address(row)
        if (
            not app
            or not url
            or app.startswith("/")
            or app.endswith("/")
            or "//" in app
            or (url.startswith("/") and url != "/")
        ):
            row_issues.append(PolicyIssue("Vyplňte app a URL bez úvodního lomítka; kořen se zapisuje /.", index, "URL"))
        elif len(address) > Permissions._meta.get_field("address_in_app").max_length:
            row_issues.append(PolicyIssue("Adresa překračuje maximální délku oprávnění.", index, "URL"))
        elif address not in routes:
            row_issues.append(PolicyIssue(f"Adresa {address!r} neodpovídá žádné routě.", index, "URL"))
        if action and action not in declared:
            row_issues.append(PolicyIssue(f"Neznámá akce {action!r}.", index, "action"))
        if _text(row.iloc[3]) not in ("X", "*"):
            row_issues.append(PolicyIssue("Očekává se X nebo *.", index, "Základní_A"))
        for role in "BCDE":
            prepared, role_issues = _parse_role(row, index, role, address, action or None)
            row_records.extend(prepared)
            row_issues.extend(role_issues)
        issues.extend(row_issues)
        if not row_issues:
            records.extend(row_records)
            valid_routes.add(address)
            if action:
                valid_actions.add(action)

    for route in sorted(required_routes - valid_routes):
        issues.append(PolicyIssue(f"Routa {route!r} nemá platný řádek matice."))
    for action in sorted(declared - valid_actions):
        issues.append(PolicyIssue(f"Deklarovaná akce {action!r} nemá platný řádek matice."))
    return records, issues


def validate_permission_file(docfile):
    """Načte a zkontroluje soubor vůči skutečným routám a deklarovaným akcím.

    :param docfile: Otevřený CSV nebo XLSX soubor matice.
    :return: Normalizovaná tabulka bez prázdných řádků a připravené záznamy oprávnění.
    :raises PermissionPolicyError: Pokud soubor nebo jeho pravidla nejsou platné.
    """
    sheet, first_row = load_permission_sheet(docfile)
    records, issues = validate_permission_sheet(sheet, first_row=first_row)
    if issues:
        raise PermissionPolicyError(issues)
    return sheet.loc[[not _is_blank(row) for _, row in sheet.iterrows()]], records

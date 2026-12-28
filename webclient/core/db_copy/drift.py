"""
Kontrola souladu exportních dotazů kopie DB s hromadným importem.

Modul nepotřebuje Django ani připojení k databázi, aby ho mohl spouštět pre-commit hook
``scripts/check_db_copy_drift.py`` při každém pull requestu. Výstupní sloupce exportních dotazů čte
pomocí ``sqlparse`` z nejvnějšího ``SELECT``; sloupce, které import dané třídy vyžaduje při INSERT,
odvozuje staticky ze zdrojového kódu ``core/import_data_mappers.py`` pomocí ``ast``. Statické
odvození proti skutečnému chování importu ověřuje test ``core.tests.test_db_copy_drift``.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import sqlparse
from sqlparse import sql as sql_nodes
from sqlparse import tokens as sql_tokens

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_SQL_DIR = PACKAGE_DIR / "sql"
DEFAULT_VIEWS_DIR = PACKAGE_DIR / "views"
DEFAULT_MANIFEST = PACKAGE_DIR / "manifest.toml"
DEFAULT_MAPPERS = PACKAGE_DIR.parent / "import_data_mappers.py"

#: Přípona sloupců s čitelným popisem v rozšířené variantě.
LABEL_SUFFIX = "_pom"
#: Výchozí primární klíč mapperu (``ImportModelMapper.primary_key``).
DEFAULT_PRIMARY_KEY = ("ident_cely",)

_ALIAS = re.compile(r"\bas\s+\"?(\w+)\"?\s*$", re.IGNORECASE)
_TRAILING_NAME = re.compile(r"(\w+)\"?\s*$")


@dataclass
class MapperColumns:
    """Sloupce, které import třídy registrované pod klíčem vyžaduje při INSERT.

    :ivar key: Klíč importní třídy (název CSV souboru bez přípony).
    :ivar class_name: Název třídy mapperu.
    :ivar columns: Množina názvů sloupců očekávaných importem.
    :ivar primary_key: Sloupce primárního klíče v pořadí, v jakém je mapper deklaruje.
    """

    key: str
    class_name: str
    columns: set[str]
    primary_key: tuple[str, ...]


@dataclass
class _ClassInfo:
    """Literálové atributy jedné třídy mapperu získané z AST."""

    bases: list[str] = field(default_factory=list)
    fields: tuple | None = None
    primary_key: str | tuple | None = None
    lookup_keys: list[str] | None = None
    constants: dict[str, str] = field(default_factory=dict)
    mapping_keys: list[str] = field(default_factory=list)
    mapping_attribute_keys: list[str] = field(default_factory=list)
    popped_keys: list[str] = field(default_factory=list)
    defines_get_mapping: bool = False
    calls_super_get_mapping: bool = False


def read_sql(path: Path) -> str:
    """
    Načte exportní dotaz ze souboru bez koncového středníku.

    :param path: Cesta k souboru ``.sql``.
    :return: Text dotazu připravený k vložení do ``COPY (...)`` nebo ``CREATE VIEW``.
    """
    return path.read_text(encoding="utf-8").strip().rstrip(";").strip()


def sql_output_columns(text: str) -> list[str]:
    """
    Vrátí názvy výstupních sloupců nejvnějšího ``SELECT`` dotazu.

    Úvodní ``WITH`` se přeskočí; u každé položky výběru se použije alias, jinak poslední
    identifikátor výrazu (``adb.ident_cely`` → ``ident_cely``).

    :param text: Text jednoho dotazu ``SELECT``.
    :return: Názvy sloupců v pořadí výběru.
    :raises ValueError: Pokud dotaz nemá nejvnější ``SELECT`` se seznamem sloupců před ``FROM``.
    """
    statements = [statement for statement in sqlparse.parse(text) if str(statement).strip()]
    if len(statements) != 1:
        raise ValueError("expected exactly one SQL statement")
    tokens = [token for token in statements[0].tokens if not token.is_whitespace]
    select_positions = [
        index
        for index, token in enumerate(tokens)
        if token.ttype is sql_tokens.Keyword.DML and token.normalized == "SELECT"
    ]
    if not select_positions:
        raise ValueError("no top-level SELECT")
    items: list = []
    for token in tokens[select_positions[-1] + 1 :]:
        if token.ttype is sql_tokens.Keyword and token.normalized == "FROM":
            break
        if token.ttype in sql_tokens.Comment or isinstance(token, sql_nodes.Comment):
            continue
        items.append(token)
    else:
        raise ValueError("no FROM after the top-level SELECT")
    columns: list[str] = []
    for item in items:
        parts = item.get_identifiers() if isinstance(item, sql_nodes.IdentifierList) else [item]
        for part in parts:
            if part.ttype is sql_tokens.Punctuation:
                continue
            columns.append(_column_name(part))
    if not columns:
        raise ValueError("empty select list")
    return columns


def _column_name(token) -> str:
    """Vrátí název výstupního sloupce jedné položky výběru."""
    if isinstance(token, sql_nodes.Identifier):
        alias = token.get_alias()
        if alias:
            return alias
    text = " ".join(str(token).split())
    match = _ALIAS.search(text)
    if match:
        return match.group(1)
    match = _TRAILING_NAME.search(text)
    if not match:
        raise ValueError(f"cannot name select item: {text[:80]}")
    return match.group(1)


def _literal(node):
    """Vrátí hodnotu literálu z AST, nebo ``None`` pro jiný výraz."""
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def _class_info(node: ast.ClassDef) -> _ClassInfo:
    """Posbírá z těla třídy literálové atributy a klíče přiřazované v ``get_mapping``."""
    info = _ClassInfo(bases=[base.id for base in node.bases if isinstance(base, ast.Name)])
    for statement in node.body:
        target, value = None, None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        if isinstance(target, ast.Name):
            if target.id == "fields":
                info.fields = _literal(value)
            elif target.id == "primary_key":
                info.primary_key = _literal(value)
            elif target.id == "lookup_fields_mapping" and isinstance(value, ast.Dict):
                info.lookup_keys = [key for key in (_literal(item) for item in value.keys) if isinstance(key, str)]
            elif isinstance(_literal(value), str):
                info.constants[target.id] = _literal(value)
        if isinstance(statement, ast.FunctionDef) and statement.name == "get_mapping":
            info.defines_get_mapping = True
            for inner in ast.walk(statement):
                if isinstance(inner, ast.Return) and isinstance(inner.value, ast.Dict):
                    for key_node in inner.value.keys:
                        key = _literal(key_node) if key_node is not None else None
                        if isinstance(key, str):
                            info.mapping_keys.append(key)
                        elif (
                            isinstance(key_node, ast.Attribute)
                            and isinstance(key_node.value, ast.Name)
                            and key_node.value.id in ("cls", "self")
                        ):
                            info.mapping_attribute_keys.append(key_node.attr)
                if isinstance(inner, ast.Assign):
                    for assigned in inner.targets:
                        if (
                            isinstance(assigned, ast.Subscript)
                            and isinstance(assigned.value, ast.Name)
                            and assigned.value.id == "field_mapping"
                        ):
                            key = _literal(assigned.slice)
                            if isinstance(key, str):
                                info.mapping_keys.append(key)
                if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute):
                    owner = inner.func.value
                    if inner.func.attr == "pop" and isinstance(owner, ast.Name) and owner.id == "field_mapping":
                        key = _literal(inner.args[0]) if inner.args else None
                        if isinstance(key, str):
                            info.popped_keys.append(key)
                    if (
                        inner.func.attr == "get_mapping"
                        and isinstance(owner, ast.Call)
                        and isinstance(owner.func, ast.Name)
                        and owner.func.id == "super"
                    ):
                        info.calls_super_get_mapping = True
    return info


def mapper_insert_columns(source: str) -> dict[str, MapperColumns]:
    """
    Odvodí staticky sloupce, které import vyžaduje při INSERT, pro každou registrovanou třídu.

    Odpovídá množině z ``ImportModelMapper.expected_column_set``: klíče ``get_mapping`` (pole z ``fields``,
    u víceúčelových mapperů druhý prvek dvojice, klíče ``lookup_fields_mapping`` a literálové klíče
    přiřazené v ``get_mapping`` včetně předků volaných přes ``super()``) sjednocené s primárním klíčem.

    :param source: Zdrojový kód modulu ``core/import_data_mappers.py``.
    :return: Slovník klíč importní třídy → sloupce a primární klíč.
    """
    tree = ast.parse(source)
    classes: dict[str, _ClassInfo] = {}
    registry: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        classes[node.name] = _class_info(node)
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "register"
                and decorator.args
            ):
                key = _literal(decorator.args[0])
                if isinstance(key, str):
                    registry[key] = node.name

    def resolve(name: str, attribute: str):
        info = classes.get(name)
        if info is None:
            return None
        value = getattr(info, attribute)
        if value is not None:
            return value
        for base in info.bases:
            inherited = resolve(base, attribute)
            if inherited is not None:
                return inherited
        return None

    def resolve_constant(name: str, attribute: str) -> str | None:
        info = classes.get(name)
        if info is None:
            return None
        if attribute in info.constants:
            return info.constants[attribute]
        for base in info.bases:
            inherited = resolve_constant(base, attribute)
            if inherited is not None:
                return inherited
        return None

    def mapping_keys(name: str) -> tuple[list[str], list[str], list[str]]:
        info = classes.get(name)
        if info is None:
            return [], [], []
        if not info.defines_get_mapping:
            # Zděděná implementace: jako by ji třída definovala sama.
            for base in info.bases:
                base_keys, base_attributes, base_popped = mapping_keys(base)
                if base_keys or base_attributes or base_popped or _defines_get_mapping(base):
                    return base_keys, base_attributes, base_popped
            return [], [], []
        keys, attributes, popped = list(info.mapping_keys), list(info.mapping_attribute_keys), list(info.popped_keys)
        if info.calls_super_get_mapping:
            for base in info.bases:
                base_keys, base_attributes, base_popped = mapping_keys(base)
                keys, attributes, popped = base_keys + keys, base_attributes + attributes, base_popped + popped
        return keys, attributes, popped

    def _defines_get_mapping(name: str) -> bool:
        info = classes.get(name)
        if info is None:
            return False
        return info.defines_get_mapping or any(_defines_get_mapping(base) for base in info.bases)

    result: dict[str, MapperColumns] = {}
    for key, class_name in registry.items():
        columns: list[str] = []
        for entry in resolve(class_name, "fields") or ():
            columns.append(entry[-1] if isinstance(entry, tuple) else entry)
        columns.extend(resolve(class_name, "lookup_keys") or [])
        keys, attributes, popped = mapping_keys(class_name)
        columns.extend(keys)
        columns.extend(value for value in (resolve_constant(class_name, name) for name in attributes) if value)
        primary_key = resolve(class_name, "primary_key") or DEFAULT_PRIMARY_KEY
        primary_key = (primary_key,) if isinstance(primary_key, str) else tuple(primary_key)
        column_set = (set(columns) - set(popped)) | set(primary_key)
        result[key] = MapperColumns(key, class_name, column_set, primary_key)
    return result


def load_manifest(path: Path = DEFAULT_MANIFEST) -> dict:
    """
    Načte manifest tabulek kopie DB.

    :param path: Cesta k ``manifest.toml``.
    :return: Slovník s klíči ``tables`` a ``no_db_model``.
    """
    with path.open("rb") as handle:
        manifest = tomllib.load(handle)
    manifest.setdefault("tables", {})
    manifest.setdefault("no_db_model", [])
    return manifest


def _sql_files(directory: Path) -> dict[str, Path]:
    """Vrátí soubory ``*.sql`` adresáře podle klíče (názvu bez přípony)."""
    if not directory.is_dir():
        return {}
    return {path.stem: path for path in sorted(directory.glob("*.sql"))}


def collect_errors(
    sql_dir: Path = DEFAULT_SQL_DIR,
    views_dir: Path = DEFAULT_VIEWS_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
    mappers_path: Path = DEFAULT_MAPPERS,
) -> list[str]:
    """
    Porovná exportní dotazy, pohledy a manifest s importními mappery.

    :param sql_dir: Adresář se základními exportními dotazy.
    :param views_dir: Adresář s pohledy rozšířené varianty.
    :param manifest_path: Cesta k manifestu tabulek.
    :param mappers_path: Cesta ke zdrojovému kódu importních mapperů.
    :return: Seznam popisů nalezených rozporů; prázdný seznam znamená soulad.
    """
    errors: list[str] = []
    manifest = load_manifest(manifest_path)
    tables: dict = manifest["tables"]
    no_db_model = set(manifest["no_db_model"])
    mappers = mapper_insert_columns(mappers_path.read_text(encoding="utf-8"))
    queries = _sql_files(sql_dir)

    columns: dict[str, list[str]] = {}
    for key, path in queries.items():
        try:
            columns[key] = sql_output_columns(read_sql(path))
        except ValueError as error:
            errors.append(f"{path.name}: cannot read the select list ({error})")
            continue
        duplicates = sorted({name for name in columns[key] if columns[key].count(name) > 1})
        if duplicates:
            errors.append(f"{path.name}: duplicate output columns {duplicates}")

    for key, produced in columns.items():
        declared = tables.get(key)
        if key in mappers:
            expected = mappers[key].columns
            extra_allowed = set((declared or {}).get("extra_columns", []))
            missing = sorted(expected - set(produced))
            extra = sorted(set(produced) - expected - extra_allowed)
            if missing:
                errors.append(f"{key}: export lacks columns the import of {mappers[key].class_name} expects: {missing}")
            if extra:
                errors.append(
                    f"{key}: export has columns the import of {mappers[key].class_name} does not accept "
                    f"and the manifest does not declare: {extra}"
                )
        elif not declared or declared.get("kind") != "reference":
            errors.append(f"{key}: export matches no import class and is not declared a reference table")

    for key, mapper in sorted(mappers.items()):
        if key not in queries and key not in no_db_model:
            errors.append(
                f"{key}: import class {mapper.class_name} has no export query and is not declared without a model"
            )

    errors.extend(_manifest_errors(tables, columns, mappers, no_db_model))
    errors.extend(_view_errors(views_dir, columns))
    return errors


def _manifest_errors(tables: dict, columns: dict[str, list[str]], mappers: dict, no_db_model: set) -> list[str]:
    """Ověří, že manifest popisuje právě exportované tabulky a že jeho klíče sedí na jejich sloupce."""
    errors: list[str] = []
    for key in sorted(set(columns) - set(tables)):
        errors.append(f"{key}: export query is missing from the manifest")
    for key in sorted(no_db_model - set(mappers)):
        errors.append(f"manifest no_db_model names {key}, which is not a registered import class")
    for key, table in sorted(tables.items()):
        if key not in columns:
            errors.append(f"manifest table {key} has no export query")
            continue
        kind = table.get("kind")
        if kind == "import" and key not in mappers:
            errors.append(f"manifest table {key} is declared import but no import class is registered under it")
        if kind == "reference" and key in mappers:
            errors.append(f"manifest table {key} is declared reference but an import class is registered under it")
        if kind not in ("import", "reference"):
            errors.append(f"manifest table {key} has unknown kind {kind!r}")
        primary_key = tuple(table.get("primary_key", ()))
        if kind == "import" and key in mappers and primary_key != mappers[key].primary_key:
            errors.append(
                f"manifest table {key} declares primary key {list(primary_key)}, "
                f"the import uses {list(mappers[key].primary_key)}"
            )
        unknown = [name for name in primary_key if name not in columns[key]]
        if unknown:
            errors.append(f"manifest table {key}: primary key columns {unknown} are not exported")
        for extra in table.get("extra_columns", []):
            if extra not in columns[key]:
                errors.append(f"manifest table {key}: declared extra column {extra} is not exported")
        for foreign_key in table.get("foreign_keys", []):
            errors.extend(_foreign_key_errors(key, foreign_key, tables, columns))
    return errors


def _foreign_key_errors(key: str, foreign_key: dict, tables: dict, columns: dict[str, list[str]]) -> list[str]:
    """Ověří jeden cizí klíč manifestu proti sloupcům a primárnímu klíči cílové tabulky."""
    errors: list[str] = []
    own = list(foreign_key.get("columns", []))
    target = foreign_key.get("table")
    referenced = list(foreign_key.get("references", []))
    label = f"manifest table {key}: foreign key {own} -> {target}{referenced}"
    if not own or len(own) != len(referenced):
        errors.append(f"{label} has mismatched column lists")
    missing = [name for name in own if name not in columns.get(key, [])]
    if missing:
        errors.append(f"{label}: columns {missing} are not exported")
    if target not in tables or target not in columns:
        errors.append(f"{label}: target table is not declared")
    elif referenced != list(tables[target].get("primary_key", [])):
        errors.append(f"{label}: target columns are not the primary key of {target}")
    return errors


def _view_errors(views_dir: Path, columns: dict[str, list[str]]) -> list[str]:
    """Ověří, že každý pohled rozšířené varianty vybírá všechny sloupce své základní tabulky."""
    errors: list[str] = []
    for key, path in _sql_files(views_dir).items():
        if key not in columns:
            errors.append(f"view {key}: no basic export of that name")
            continue
        try:
            view_columns = sql_output_columns(read_sql(path))
        except ValueError as error:
            errors.append(f"view {key}: cannot read the select list ({error})")
            continue
        missing = [name for name in columns[key] if name not in view_columns]
        if missing:
            errors.append(f"view {key}: lacks columns of its base table: {missing}")
        unexplained = [
            name
            for name in view_columns
            if name not in columns[key]
            and not (name.endswith(LABEL_SUFFIX) and name[: -len(LABEL_SUFFIX)] in columns[key])
        ]
        if unexplained:
            errors.append(f"view {key}: columns {unexplained} are neither base columns nor labels of base columns")
    return errors


def main(argv: list[str] | None = None) -> int:
    """
    Spustí kontrolu a vypíše rozpory.

    :param argv: Argumenty příkazové řádky (nepoužívají se; cesty jsou pevné vůči modulu).
    :return: ``0`` při souladu, ``1`` při nalezených rozporech.
    """
    errors = collect_errors()
    for error in errors:
        print(f"db_copy drift: {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

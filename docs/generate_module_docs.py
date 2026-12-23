#!/usr/bin/env python3
"""
Skript pro generování Sphinx dokumentace pro všechny Django moduly v webclient/
a jejich uložení do docs/source/04_django_aplikace/04_02_moduly/

Skript extrahuje docstringy z modulů a generuje podrobnou
reStructuredText dokumentaci pro každý adresář modulu.

Plný běh obnovuje i další generované stránky a bloky, mimo jiné tabulku služeb
compose souborů podle režimu nasazení v
docs/source/02_instalace_nasazeni/nasazovani.rst (popisy služeb jsou ručně
v docs/compose_services_meta.yaml; služba bez popisu nebo popis bez služby běh
ukončí kódem 1 a stránku nepřepíše). Pokud některý soubor ``docker-compose*.yml``
nelze přečíst, naparsovat nebo nemá platnou strukturu ``services`` či hodnoty
``image``, generování závislostí skončí kódem 2; problémy souborů
``git_docker-compose*.yml`` ukončí tabulku služeb kódem 1.

Použití::

    python3 generate_module_docs.py [--build] [--mode MODE] [--module MODULE]
                                    [--dependency-docs-only] [--verbose]

    Volby:
        --build         Také sestaví HTML dokumentaci (vyžaduje sphinx-build)
        --mode MODE     Režim generování: 'explicit' (výchozí) nebo 'autodoc'
                        - explicit: Zapisuje docstringy přímo do RST
                        - autodoc: Používá direktivy Sphinx autodoc
        --module MODULE Konkrétní modul ke zpracování (např. 'adb', 'core')
                        Pokud není zadáno, zpracuje všechny moduly
        --dependency-docs-only
                        Obnoví jen stránky závislostí v 12_zavislosti (Docker
                        image, JavaScript knihovny, inventář GitHub Actions)
        --verbose       Podrobnější výstup o zpracování souborů a modulů

    Příklad s virtuálním prostředím:
        source .venv/bin/activate && python3 generate_module_docs.py --build
        source .venv/bin/activate && python3 generate_module_docs.py --module core
"""

from __future__ import annotations

import argparse
import ast
import json
import posixpath
import re
import subprocess
import sys
import traceback
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from yaml.tokens import ScalarToken

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# Define paths
docs_dir = Path(__file__).parent
project_root = docs_dir.parent
webclient_dir = project_root / "webclient"
output_base_dir = docs_dir / "source/04_django_aplikace/04_02_moduly"
docs_scripts_output_dir = docs_dir / "source/03_vyvoj/dokumentacni_skripty"
project_scripts_dir = project_root / "scripts"
project_scripts_output_dir = docs_dir / "source/03_vyvoj/projektove_skripty"
XS_NS = "{http://www.w3.org/2001/XMLSchema}"

# Files to skip
SKIP_FILES = {"urls.py", "__init__.py", "apps.py"}

# Adresáře k přeskočení (nejsou to Django aplikace).
SKIP_DIRS = {"static", "templates", "locale", "__pycache__", "services"}

# Podbalíčky aplikací, jejichž moduly se dokumentují spolu s moduly aplikace. Ostatní podbalíčky
# generátor nedokumentuje; stránky modulů podbalíčku vzniknou v adresáři aplikace jako
# ``<podbalíček>.<modul>.rst`` a jsou uvedené v jejím ``index.rst``.
DOCUMENTED_PACKAGES: Dict[str, Tuple[str, ...]] = {"core": ("db_copy",)}

# Sleduje, zda došlo ke změně souborů.
changes_detected = False
_compose_load_failed = False

# Verbose výstup (zapnuto přes --verbose).
VERBOSE: bool = False


def vprint(*args, **kwargs) -> None:
    """Vypíše zprávu pouze ve verbose režimu.

    :param args: Poziční argumenty předané do ``print()``.
    :param kwargs: Klíčové argumenty předané do ``print()``.
    """
    if VERBOSE:
        print(*args, **kwargs)


# Běžné popisy typů souborů
FILE_TYPE_INFO = {
    "models.py": {"suffix": "modely", "description": "Definice modelů."},
    "forms.py": {"suffix": "formuláře", "description": "Definice formulářů."},
    "views.py": {"suffix": "views", "description": "Definice views."},
    "signals.py": {"suffix": "signály", "description": "Definice signálů."},
    "admin.py": {"suffix": "admin", "description": "Konfigurace Django admin."},
    "managers.py": {"suffix": "managers", "description": "Definice manažerů."},
    "serializers.py": {"suffix": "serializers", "description": "Definice serializérů."},
    "permissions.py": {"suffix": "permissions", "description": "Definice oprávnění."},
    "filters.py": {"suffix": "filtry", "description": "Definice filtrů."},
    "widgets.py": {"suffix": "widgety", "description": "Definice widgetů."},
}


def check_content_changed(content: str, output_file: Path) -> bool:
    """Zkontroluje, zda se obsah liší od existujícího souboru.

    :param content: Nový obsah k porovnání.
    :param output_file: Cesta k existujícímu souboru.
    :return: True, pokud se obsah změnil nebo soubor neexistuje
    """
    if not output_file.exists():
        return True

    try:
        with open(output_file, "r", encoding="utf-8") as f:
            existing_content = f.read()
        return existing_content != content
    except Exception:
        return True


def extract_url_patterns(urls_file: Path) -> Tuple[Optional[str], List[Dict[str, str]]]:
    """Extrahujte vzory URL ze souboru urls.py.

    :param urls_file: Cesta k souboru urls.py.
    :return: Každý url_pattern je slovník s klíči: ``pattern``, ``view``, ```name```
    """
    try:
        with open(urls_file, "r", encoding="utf-8") as f:
            content = f.read()

        tree = ast.parse(content)

        app_name = None
        url_patterns = []

        # Find app_name
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "app_name":
                        if isinstance(node.value, ast.Constant):
                            app_name = node.value.value

        # Find urlpatterns list
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "urlpatterns":
                        if isinstance(node.value, ast.List):
                            for item in node.value.elts:
                                url_info = parse_path_call(item)
                                if url_info:
                                    url_patterns.append(url_info)

        return app_name, url_patterns

    except Exception as e:
        print(f"  ⚠ Warning: Could not parse {urls_file}: {e}")
        return None, []


def parse_path_call(node: ast.AST) -> Optional[Dict[str, str]]:
    """Analyzuje volání path() nebo re_path() a extrahuje informace o vzoru URL.

    :param node: uzel AST představující volání path().
    :return: ```dict: {'pattern': str, 'view': str, 'name': str} or None```
    """
    if not isinstance(node, ast.Call):
        return None

    # Ověří, zda jde o některou z funkcí pro definici URL tras.
    if isinstance(node.func, ast.Name) and node.func.id not in ["path", "re_path"]:
        return None

    if len(node.args) < 2:
        return None

    # Získá pattern (první argument).
    pattern = None
    if isinstance(node.args[0], ast.Constant):
        pattern = node.args[0].value

    # Získá pohled (druhý argument).
    view = None
    if isinstance(node.args[1], ast.Attribute):
        # např. views.zapsat nebo views.MyView.as_view()
        if isinstance(node.args[1].value, ast.Name):
            view = f"{node.args[1].value.id}.{node.args[1].attr}"
    elif isinstance(node.args[1], ast.Name):
        # např. post_upload
        view = node.args[1].id
    elif isinstance(node.args[1], ast.Call):
        # např. MyView.as_view()
        if isinstance(node.args[1].func, ast.Attribute):
            if isinstance(node.args[1].func.value, ast.Name):
                view = f"{node.args[1].func.value.id}.as_view()"
            elif isinstance(node.args[1].func.value, ast.Attribute):
                # Nested attribute like views.MyView.as_view()
                if isinstance(node.args[1].func.value.value, ast.Name):
                    view = f"{node.args[1].func.value.value.id}.{node.args[1].func.value.attr}.as_view()"

    # Získá název z pojmenovaných argumentů.
    name = None
    for keyword in node.keywords:
        if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
            name = keyword.value.value

    if pattern is not None:
        return {"pattern": pattern, "view": view or "N/A", "name": name or "N/A"}

    return None


def generate_url_routing_rst() -> bool:
    """Vygeneruje dokumentaci k směrování URL pro všechny moduly.

    Vytvoří docs/source/04_django_aplikace/04_01_core/url_routing.rst
    s tabulkami všech vzorů URL z urls.py každého modulu.

    :return: True, pokud úspěšné, jinak false
    """
    global changes_detected
    output_file = docs_dir / "source/04_django_aplikace/04_01_core/url_routing.rst"

    vprint("\n  Generating URL routing documentation")
    vprint(f"  Output: {output_file}")

    rst_lines = ["URL Routing", "===========", "", "Dokumentace všech URL adres v aplikaci.", ""]

    # Get all modules
    modules = []
    for item in sorted(webclient_dir.iterdir()):
        if item.is_dir() and not item.name.startswith(".") and item.name not in SKIP_DIRS:
            # Přeskočí hlavní `webclient/urls.py` (URL na úrovni projektu).
            if item.name == "webclient":
                continue
            urls_file = item / "urls.py"
            if urls_file.exists():
                modules.append((item.name, urls_file))

    if not modules:
        vprint("  ⊝ No urls.py files found")
        return False

    # Process each module
    for module_name, urls_file in modules:
        app_name, url_patterns = extract_url_patterns(urls_file)

        if not url_patterns:
            continue

        # Add module section
        module_display = app_name.upper() if app_name else module_name.upper()
        rst_lines.extend(
            [
                "",
                module_display,
                "-" * len(module_display),
                "",
                ".. list-table::",
                "   :header-rows: 1",
                "   :widths: 30 40 30",
                "",
                "   * - Název",
                "     - URL",
                "     - Cíl",
            ]
        )

        # Add URL patterns
        for url_info in url_patterns:
            # Prázdný vzor (kořen aplikace) by jako ```` vytvořil neplatný inline literál.
            pattern = url_info["pattern"] or '""'
            rst_lines.extend(
                [
                    f"   * - ``{url_info['name']}``",
                    f"     - ``{pattern}``",
                    f"     - ``{url_info['view']}``",
                ]
            )

        vprint(f"    ✓ {module_name}: {len(url_patterns)} URLs")

    # Zapíše soubor.
    try:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        new_content = "\n".join(rst_lines)
        if check_content_changed(new_content, output_file):
            changes_detected = True
            print("    ⚠ URL routing documentation needs update")
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(new_content)
        vprint("    ✓ URL routing documentation generated")
        return True
    except Exception as e:
        print(f"    ✗ Error writing URL routing documentation: {e}")
        return False


def extract_signals(signals_file: Path) -> List[Dict[str, str]]:
    """Extrahuje přijímače signálu ze souboru signals.py.

    :param signals_file: Cesta k souboru signals.py.
    :return: Seznam slovníků informací o signálech s klíči: ``function``, ``signal_type``, ``sender``, ```weak```
    """
    try:
        with open(signals_file, "r", encoding="utf-8") as f:
            content = f.read()

        tree = ast.parse(content)
        signals = []

        for node in tree.body:
            # Hledá funkce dekorované `@receiver`.
            if isinstance(node, ast.FunctionDef):
                for decorator in node.decorator_list:
                    if isinstance(decorator, ast.Call):
                        # Ověří, zda je dekorátor `receiver()`.
                        if isinstance(decorator.func, ast.Name) and decorator.func.id == "receiver":
                            signal_info = parse_receiver_decorator(decorator, node.name)
                            if signal_info:
                                signals.append(signal_info)

        return signals

    except Exception as e:
        print(f"  ⚠ Warning: Could not parse {signals_file}: {e}")
        return []


def parse_receiver_decorator(decorator: ast.Call, function_name: str) -> Optional[Dict[str, str]]:
    """Analyzuje dekorátor @receiver() pro extrakci informací o signálu.

    :param decorator: AST Volací uzel představující @receiver()
    :param function_name: Název dekorované funkce
    :return: ```dict: {'function': str, 'signal_type': str, 'sender': str, 'weak': str} or None```
    """
    if len(decorator.args) == 0:
        return None

    # Extract signal type (first argument)
    signal_type = None
    if isinstance(decorator.args[0], ast.Attribute):
        signal_type = decorator.args[0].attr
    elif isinstance(decorator.args[0], ast.Name):
        signal_type = decorator.args[0].id

    # Získá `sender` a `weak` z pojmenovaných argumentů.
    sender = "N/A"
    weak = "True"  # Výchozí hodnota v Django.

    for keyword in decorator.keywords:
        if keyword.arg == "sender":
            if isinstance(keyword.value, ast.Attribute):
                sender = keyword.value.attr
            elif isinstance(keyword.value, ast.Name):
                sender = keyword.value.id
        elif keyword.arg == "weak":
            if isinstance(keyword.value, ast.Constant):
                weak = str(keyword.value.value)

    return {"function": function_name, "signal_type": signal_type or "N/A", "sender": sender, "weak": weak}


def generate_signals_rst() -> bool:
    """Vygeneruje dokumentaci signálů pro všechny moduly.

    Vytvoří docs/source/04_django_aplikace/04_01_core/signals.rst
    s tabulkami všech přijímačů signálů z každého modulu signals.py

    :return: True v případě úspěchu, False v opačném případě.
    """
    global changes_detected
    output_file = docs_dir / "source/04_django_aplikace/04_01_core/signals.rst"

    vprint("\n  Generating signals documentation")
    vprint(f"  Output: {output_file}")

    rst_lines = ["Signály", "=======", "", "Dokumentace všech signálů v aplikaci.", ""]

    # Get all modules
    modules = []
    for item in sorted(webclient_dir.iterdir()):
        if item.is_dir() and not item.name.startswith(".") and item.name not in SKIP_DIRS:
            # Přeskočí hlavní modul `webclient`.
            if item.name == "webclient":
                continue
            signals_file = item / "signals.py"
            if signals_file.exists():
                modules.append((item.name, signals_file))

    if not modules:
        vprint("  ⊝ No signals.py files found")
        return False

    # Process each module
    for module_name, signals_file in modules:
        signals_list = extract_signals(signals_file)

        if not signals_list:
            continue

        # Add module section
        module_display = module_name.upper()
        rst_lines.extend(
            [
                "",
                module_display,
                "-" * len(module_display),
                "",
                ".. list-table::",
                "   :header-rows: 1",
                "   :widths: 30 30 40",
                "",
                "   * - Model",
                "     - Typ signálu",
                "     - Název funkce",
            ]
        )

        # Add signals
        for signal_info in signals_list:
            rst_lines.extend(
                [
                    f"   * - ``{signal_info['sender']}``",
                    f"     - ``{signal_info['signal_type']}``",
                    f"     - ``{signal_info['function']}``",
                ]
            )

        vprint(f"    ✓ {module_name}: {len(signals_list)} signals")

    # Zapíše soubor.
    try:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        new_content = "\n".join(rst_lines)
        if check_content_changed(new_content, output_file):
            changes_detected = True
            print("    ⚠ Signals documentation needs update")
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(new_content)
        vprint("    ✓ Signals documentation generated")
        return True
    except Exception as e:
        print(f"    ✗ Error writing signals documentation: {e}")
        return False


def extract_permissions(models_file: Path) -> List[str]:
    """Extrahuje možnosti akcí z třídy Permissions v models.py.

    :param models_file: Cesta k souboru models.py.
    :return: Seznam názvů akcí (např. ``adb_smazat``, ```vb_smazat```)
    """
    try:
        with open(models_file, "r", encoding="utf-8") as f:
            content = f.read()

        tree = ast.parse(content)
        actions = []

        # Najde třídu Permissions.
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "Permissions":
                # Najde vnořenou třídu actionChoices.
                for item in node.body:
                    if isinstance(item, ast.ClassDef) and item.name == "actionChoices":
                        # Extract all assignments in actionChoices
                        for choice_node in item.body:
                            if isinstance(choice_node, ast.AnnAssign) and isinstance(choice_node.target, ast.Name):
                                # Skip special attributes
                                if not choice_node.target.id.startswith("_"):
                                    actions.append(choice_node.target.id)
                            elif isinstance(choice_node, ast.Assign):
                                for target in choice_node.targets:
                                    if isinstance(target, ast.Name) and not target.id.startswith("_"):
                                        actions.append(target.id)
                        break
                break

        return actions

    except Exception as e:
        print(f"  ⚠ Warning: Could not parse {models_file}: {e}")
        return []


def generate_permissions_rst() -> bool:
    """Vygeneruje dokumentaci oprávnění.

    Aktualizuje docs/source/04_django_aplikace/04_01_core/permissions.rst
    připojením seznamu všech definovaných akcí z Permissions.actionChoices
    za nadpis „Uživatelské akce řízené pomocí oprávnění”.

    :return: True, pokud úspěšné, jinak False.
    """
    global changes_detected
    output_file = docs_dir / "source/04_django_aplikace/04_01_core/permissions.rst"

    vprint("\n  Generating permissions documentation")
    vprint(f"  Output: {output_file}")

    # Find core/models.py
    models_file = webclient_dir / "core" / "models.py"
    if not models_file.exists():
        vprint("  ⊝ core/models.py not found")
        return False

    # Extract actions
    actions = extract_permissions(models_file)

    if not actions:
        vprint("  ⊝ No actions found in Permissions.actionChoices")
        return False

    # Načte existující obsah, pokud soubor existuje.
    existing_content = []
    marker_heading = "Uživatelské akce řízené pomocí oprávnění"
    marker_found = False

    if output_file.exists():
        with open(output_file, "r", encoding="utf-8") as f:
            lines = f.readlines()

        # Najde značkový nadpis a ponechá vše před ním (včetně nadpisu a oddělovače).
        for i, line in enumerate(lines):
            existing_content.append(line.rstrip())
            if line.strip() == marker_heading:
                marker_found = True
                # Zahrne i řádek oddělovače (pomlčky) za nadpisem.
                if i + 1 < len(lines) and lines[i + 1].strip().startswith("-"):
                    existing_content.append(lines[i + 1].rstrip())
                break

    # Pokud značka není nalezena, vytvoří výchozí strukturu.
    if not marker_found:
        existing_content.extend(
            [
                marker_heading,
                "-" * len(marker_heading),
            ]
        )

    # Sestaví nový obsah k připojení.
    new_content = [
        "",
        "Používá se pro bližší specifikaci akce či součásti view, pro které se oprávnění uplatňuje. Seznam všech akcí definovaných ve třídě ``Permissions.actionChoices``:",
        "",
    ]

    # Add actions as bullet list
    for action in actions:
        new_content.append(f"- ``{action}``")

    new_content.append("")
    new_content.append(f"**Celkem:** {len(actions)} akcí")

    # Spojí existující a nový obsah.
    final_content = existing_content + new_content

    # Zapíše soubor.
    try:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        final_text = "\n".join(final_content)
        if check_content_changed(final_text, output_file):
            changes_detected = True
            print("    ⚠ Permissions documentation needs update")
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(final_text)
        vprint(f"    ✓ Found {len(actions)} actions")
        vprint("    ✓ Permissions documentation updated (preserved existing content)")
        return True
    except Exception as e:
        print(f"    ✗ Error writing permissions documentation: {e}")
        return False


def clean_comment_value(value: str) -> str:
    """Odstraní obalové uvozovky/závorky z hodnoty komentáře.

    :param value: Parametr ``value`` pracuje se s atributy ``strip``.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    cleaned = value.strip()
    if cleaned.startswith('"') and cleaned.endswith('"'):
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("{") and cleaned.endswith("}"):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def parse_comment_values(comment_text: str) -> Tuple[str, str]:
    """Vrátí mapované hodnoty získané z inline komentáře XSD.

    :param comment_text: Číselná hodnota ``comment_text`` použitá při výpočtu nebo transformaci.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    if not comment_text:
        return "", ""

    parts = [clean_comment_value(part) for part in comment_text.split("|")]
    value = parts[0] if parts else ""
    description = parts[1] if len(parts) > 1 else ""

    if value.lower() == "self":
        return "", ""

    return value, description


def get_following_comment(parent: ET.Element, element: ET.Element) -> str:
    """Najde první uzel komentáře bezprostředně za daným elementem.

    :param parent: Parametr ``parent`` se předává do volání ``list()``.
    :param element: Parametr ``element`` ovlivňuje větvení podmínek.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    siblings = list(parent)
    for index, node in enumerate(siblings):
        if node is element and index + 1 < len(siblings):
            next_node = siblings[index + 1]
            if next_node.tag is ET.Comment:
                return (next_node.text or "").strip()
    return ""


def collect_choice_element_names(choice_element: ET.Element) -> List[str]:
    """Shromáždí názvy všech uzlů xs:element uvnitř bloku choice.

    :param choice_element: Parametr ``choice_element`` slouží jako vstup pro logiku funkce ``collect_choice_element_names``.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    names: List[str] = []
    for child in choice_element:
        if child.tag == f"{XS_NS}element":
            names.append(child.attrib.get("name", ""))
        elif child.tag in {f"{XS_NS}sequence", f"{XS_NS}choice"}:
            names.extend(collect_choice_element_names(child))
    return names


def format_choice_note(names: List[str]) -> str:
    """Naformátuje poznámku popisující možnosti uvnitř elementu choice.

    :param names: Kolekce ``names`` zpracovávaná touto funkcí.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    options = [name for name in names if name]
    if len(options) < 2:
        return ""
    if len(options) == 2:
        readable = " a ".join(options)
    else:
        readable = ", ".join(options[:-1]) + f" a {options[-1]}"
    return f"Volba mezi {readable}"


def extract_elements_from_parent(
    parent: ET.Element, choice_context: Optional[List[str]] = None
) -> List[Dict[str, str]]:
    """Rekurzivně extrahuje definice elementů a zaznamená kontext choice, pokud existuje.

    :param parent: Parametr ``parent`` se předává do volání ``get_following_comment()``.
    :param choice_context: Kolekce ``choice_context`` zpracovávaná touto funkcí.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    rows: List[Dict[str, str]] = []

    for child in parent:
        if child.tag == f"{XS_NS}element":
            comment = get_following_comment(parent, child)
            value_map, description_map = parse_comment_values(comment)
            rows.append(
                {
                    "name": child.attrib.get("name", ""),
                    "min": child.attrib.get("minOccurs", "1"),
                    "max": child.attrib.get("maxOccurs", "1"),
                    "type": child.attrib.get("type", ""),
                    "value_map": value_map,
                    "description_map": description_map,
                    "note": format_choice_note(choice_context or []),
                }
            )
        elif child.tag == f"{XS_NS}sequence":
            rows.extend(extract_elements_from_parent(child, choice_context=choice_context))
        elif child.tag == f"{XS_NS}choice":
            choice_names = collect_choice_element_names(child)
            rows.extend(extract_elements_from_parent(child, choice_context=choice_names))

    return rows


def extract_elements_from_complex_type(complex_type: ET.Element) -> List[Dict[str, str]]:
    """Extrahuje řádky elementů z definice complexType.

    :param complex_type: Parametr ``complex_type`` slouží jako vstup pro logiku funkce ``extract_elements_from_complex_type``.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    rows: List[Dict[str, str]] = []
    for child in complex_type:
        if child.tag in {f"{XS_NS}sequence", f"{XS_NS}choice"}:
            rows.extend(extract_elements_from_parent(child))
    return rows


def extract_model_mappings(schema_root: ET.Element) -> List[Dict[str, str]]:
    """Načte mapování z volby elementu amcr do řádků Model -> ComplexType.

    :param schema_root: Parametr ``schema_root`` pracuje se s atributy ``find``.
    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    ns = {"xs": "http://www.w3.org/2001/XMLSchema"}
    mappings: List[Dict[str, str]] = []

    amcr_element = schema_root.find("xs:element[@name='amcr']", ns)
    if amcr_element is None:
        return mappings

    choice = amcr_element.find(".//xs:choice", ns)
    if choice is None:
        return mappings

    for element in choice:
        if element.tag != f"{XS_NS}element":
            continue
        comment = get_following_comment(choice, element)
        value_map, _ = parse_comment_values(comment)
        model_name = value_map or element.attrib.get("name", "")
        mappings.append({"model": model_name, "type": element.attrib.get("type", "")})

    return mappings


def extract_xsd_version(schema_root: ET.Element) -> str:
    """Extrahuje atribut verze z kořenového prvku schématu XSD.

    :param schema_root: Kořenový prvek schématu XSD.
    :return: Verze (např. „2.2“) nebo „neznámá“, pokud nebyla nalezena
    """
    return schema_root.attrib.get("version", "neznámá")


def extract_django_command_info(command_file: Path) -> Dict[str, str]:
    """Extrahuje informace o dokumentaci ze souboru příkazů pro správu Django.

    :param command_file: Cesta k příkazovému souboru.
    :return: ```dict: {'name': str, 'help': str, 'docstring': str, 'arguments': list}```
    """
    try:
        with open(command_file, "r", encoding="utf-8") as f:
            content = f.read()

        tree = ast.parse(content)
        command_name = command_file.stem
        command_help = ""
        command_docstring = ""
        arguments = []

        # Najde třídu Command.
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "Command":
                # Získá docstring třídy.
                command_docstring = ast.get_docstring(node) or "Popis není k dispozici."

                # Find help attribute
                for item in node.body:
                    if isinstance(item, ast.Assign):
                        for target in item.targets:
                            if isinstance(target, ast.Name) and target.id == "help":
                                if isinstance(item.value, ast.Constant):
                                    command_help = item.value.value
                                elif isinstance(item.value, ast.Call):
                                    # Help uses gettext(_())
                                    if item.value.args and isinstance(item.value.args[0], ast.Constant):
                                        command_help = item.value.args[0].value

                    # Najde metodu add_arguments a získá informace o argumentech.
                    elif isinstance(item, ast.FunctionDef) and item.name == "add_arguments":
                        arguments = extract_command_arguments(item)
                break

        return {
            "name": command_name,
            "help": command_help,
            "docstring": command_docstring,
            "arguments": arguments,
        }

    except Exception as e:
        print(f"  ⚠ Warning: Could not parse {command_file}: {e}")
        return {
            "name": command_file.stem,
            "help": "",
            "docstring": "Popis není k dispozici.",
            "arguments": [],
        }


def extract_command_arguments(add_arguments_node: ast.FunctionDef) -> List[Dict[str, str]]:
    """Extrahuje definice argumentů z metody add_arguments.

    :param add_arguments_node: AST uzel metody add_arguments.
    :return: Seznam slovníků s informacemi o argumentech s klíči: ``name``, ``type``, ``help``, ```default```
    """
    arguments = []

    for item in add_arguments_node.body:
        if isinstance(item, ast.Expr) and isinstance(item.value, ast.Call):
            call = item.value
            # Ověří, zda jde o `parser.add_argument()`.
            if isinstance(call.func, ast.Attribute) and call.func.attr == "add_argument":
                if call.args and isinstance(call.args[0], ast.Constant):
                    arg_name = call.args[0].value

                    # Extract keyword arguments
                    arg_type = ""
                    arg_help = ""
                    arg_default = ""

                    for keyword in call.keywords:
                        if keyword.arg == "type":
                            if isinstance(keyword.value, ast.Name):
                                arg_type = keyword.value.id
                        elif keyword.arg == "help":
                            if isinstance(keyword.value, ast.Constant):
                                arg_help = keyword.value.value
                            elif isinstance(keyword.value, ast.Call):
                                # Help uses gettext(_())
                                if keyword.value.args and isinstance(keyword.value.args[0], ast.Constant):
                                    arg_help = keyword.value.args[0].value
                        elif keyword.arg == "default":
                            if isinstance(keyword.value, ast.Constant):
                                arg_default = str(keyword.value.value)

                    arguments.append(
                        {
                            "name": arg_name,
                            "type": arg_type,
                            "help": arg_help,
                            "default": arg_default,
                        }
                    )

    return arguments


def generate_management_commands_rst() -> bool:
    """Vygeneruje dokumentaci k příkazům pro správu.

    Vytvoří docs/source/04_django_aplikace/04_01_core/management_commands.rst
    s dokumentací ke všem příkazům pro správu Django v core/management/commands.

    :return: True, pokud úspěšné, jinak False.
    """
    global changes_detected
    output_file = docs_dir / "source/04_django_aplikace/04_01_core/management_commands.rst"
    commands_dir = webclient_dir / "core" / "management" / "commands"

    vprint("\n  Generating management commands documentation")
    vprint(f"  Source: {commands_dir}")
    vprint(f"  Output: {output_file}")

    if not commands_dir.exists():
        vprint("  ⊝ Commands directory not found")
        return False

    # Get all command files
    command_files = []
    for item in sorted(commands_dir.iterdir()):
        if item.is_file() and item.suffix == ".py" and item.name != "__init__.py":
            command_files.append(item)

    if not command_files:
        vprint("  ⊝ No command files found")
        return False

    rst_lines = [
        "Management příkazy",
        "==================",
        "",
        "Dokumentace všech Django management příkazů v aplikaci.",
        "",
        "Spuštění v Docker kontejneru",
        "----------------------------",
        "",
        "Pokud aplikace běží v kontejneru, je možné buď nejprve spustit terminál v kontejneru a následně zadat příkaz,",
        "případně spustit příkaz přímo bez otevření interaktivního shellu.",
        "",
        "**Bez swarm módu (vývoj):**",
        "",
        "Tento postup se využívá pro vývojové prostředí, proto se příkazy spouští s vývojovým nastavením ``--settings=webclient.settings.dev``.",
        "",
        "1. Zjistěte ID běžícího kontejneru:",
        "",
        "   .. code-block:: bash",
        "",
        "      docker ps",
        "",
        "2. Spusťte shell v kontejneru (například s ID ``fdd99a0b6c90``):",
        "",
        "   .. code-block:: bash",
        "",
        "      docker exec -it aiscr-webamcr-web /bin/sh",
        "",
        "3. Poté spusťte požadovaný příkaz:",
        "",
        "   .. code-block:: bash",
        "",
        "      python manage.py <název_příkazu> [parametry] --settings=webclient.settings.dev",
        "",
        "Alternativně je možné vše zapsat do jednoho příkazu (bez otevření interaktivního shellu):",
        "",
        ".. code-block:: bash",
        "",
        "   docker exec -it $(docker ps -q -f name=aiscr-webamcr-web) python manage.py <název_příkazu> [parametry] --settings=webclient.settings.dev",
        "",
        "**Se swarm módem (produkce):**",
        "",
        "Swarm mód se používá pro produkční nasazení, proto se příkazy spouští s produkčním nastavením ``--settings=webclient.settings.production``.",
        "",
        "1. Zjistěte ID běžícího kontejneru:",
        "",
        "   .. code-block:: bash",
        "",
        "      sudo docker ps",
        "",
        "2. Spusťte shell v kontejneru:",
        "",
        "   .. code-block:: bash",
        "",
        "      sudo docker exec -it <ID_kontejneru> /bin/sh",
        "",
        "3. Poté spusťte požadovaný příkaz:",
        "",
        "   .. code-block:: bash",
        "",
        "      python3 manage.py <název_příkazu> [parametry] --settings=webclient.settings.production",
        "",
        "Alternativně je možné vše zapsat do jednoho příkazu (bez otevření interaktivního shellu):",
        "",
        ".. code-block:: bash",
        "",
        "   docker exec -it $(sudo docker ps -q -f name=swarm_webamcr_web) python3 manage.py <název_příkazu> [parametry] --settings=webclient.settings.production",
        "",
    ]

    # Process each command
    for command_file in command_files:
        command_info = extract_django_command_info(command_file)

        # Add command section
        command_title = f"``{command_info['name']}``"
        rst_lines.extend(
            [
                "",
                command_title,
                "-" * len(command_title),
                "",
            ]
        )

        # Přidá odkaz na modul pro autodoc.
        rst_lines.extend(
            [
                f".. automodule:: core.management.commands.{command_info['name']}",
                "   :members: Command",
                "   :undoc-members:",
                "",
            ]
        )

        # Přidá tabulku argumentů, pokud existují.
        if command_info["arguments"]:
            rst_lines.extend(
                [
                    "**Parametry:**",
                    "",
                    ".. list-table::",
                    "   :header-rows: 1",
                    "   :widths: 30 20 20 30",
                    "",
                    "   * - Název",
                    "     - Typ",
                    "     - Výchozí hodnota",
                    "     - Popis",
                ]
            )

            for arg in command_info["arguments"]:
                rst_lines.extend(
                    [
                        f"   * - ``{arg['name']}``",
                        f"     - ``{arg['type']}``" if arg["type"] else "     - ",
                        f"     - ``{arg['default']}``" if arg["default"] else "     - ",
                        f"     - {arg['help']}" if arg["help"] else "     - ",
                    ]
                )

            rst_lines.append("")

        vprint(f"    ✓ {command_info['name']}")

    # Zapíše soubor.
    try:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        new_content = "\n".join(rst_lines)
        if check_content_changed(new_content, output_file):
            changes_detected = True
            print("    ⚠ Management commands documentation needs update")
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(new_content)
        vprint(f"    ✓ Found {len(command_files)} commands")
        vprint("    ✓ Management commands documentation generated")
        return True
    except Exception as e:
        print(f"    ✗ Error writing management commands documentation: {e}")
        return False


def generate_export_structure_rst() -> bool:
    """Vygeneruje docs/source/05_integrace/export_structure.rst ze souboru amcr.xsd.

    :return: Hodnota vrácená funkcí podle aktuální logiky implementace.
    """
    global changes_detected
    xsd_file = project_root / "webclient/xml_generator/definitions/amcr.xsd"
    output_file = docs_dir / "source/05_integrace/export_structure.rst"

    vprint("\n  Generating export structure documentation")
    vprint(f"  Source: {xsd_file}")
    vprint(f"  Output: {output_file}")

    if not xsd_file.exists():
        vprint("  ⊝ XSD schema not found")
        return False

    try:
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        tree = ET.parse(xsd_file, parser=parser)
    except Exception as exc:
        print(f"  ✗ Failed to parse XSD: {exc}")
        return False

    schema_root = tree.getroot()
    xsd_version = extract_xsd_version(schema_root)
    vprint(f"    XSD schema version: {xsd_version}")
    model_mappings = extract_model_mappings(schema_root)

    documented_complex_types: List[ET.Element] = []
    generic_type_names: List[str] = []
    generic_boundary_reached = False

    # Respektuje pozici komentáře „generic-types“ pro rozdělení zpracování.
    for child in list(schema_root):
        if child.tag is ET.Comment and (child.text or "").strip() == "generic-types":
            generic_boundary_reached = True
            continue

        if child.tag == f"{XS_NS}complexType":
            if generic_boundary_reached:
                name = child.attrib.get("name", "")
                if name:
                    generic_type_names.append(name)
            else:
                documented_complex_types.append(child)

    rst_lines = [
        "Struktura XML exportu",
        "=====================",
        "",
        f"Tento dokument popisuje strukturu XML exportu z databáze AMCR podle XML schématu verze {xsd_version}.",
        "",
    ]

    if model_mappings:
        rst_lines.extend(
            [
                "Mapování modelů na komplexní typy",
                "---------------------------------",
                "",
                ".. list-table::",
                "   :header-rows: 1",
                "   :widths: 50 50",
                "",
                "   * - Model",
                "     - Komplexní typ",
            ]
        )

        for mapping in model_mappings:
            rst_lines.extend(
                [
                    f"   * - ``{mapping['model']}``",
                    f"     - ``{mapping['type']}``",
                ]
            )

        rst_lines.append("")

    for complex_type in documented_complex_types:
        type_name = complex_type.attrib.get("name", "")
        rows = extract_elements_from_complex_type(complex_type)

        rst_lines.extend(
            [
                type_name,
                "-" * len(type_name),
                "",
                ".. list-table::",
                "   :header-rows: 1",
                "   :widths: 18 10 10 18 18 18 18",
                "",
                "   * - Název elementu",
                "     - Min. počet",
                "     - Max. počet",
                "     - Typ",
                "     - Mapování hodnoty",
                "     - Mapování popisu",
                "     - Poznámka",
            ]
        )

        if rows:
            for row in rows:
                rst_lines.extend(
                    [
                        f"   * - ``{row['name']}``",
                        f"     - ``{row['min']}``",
                        f"     - ``{row['max']}``",
                        f"     - ``{row['type']}``",
                        f"     - ``{row['value_map']}``" if row["value_map"] else "     - ",
                        f"     - ``{row['description_map']}``" if row["description_map"] else "     - ",
                        f"     - {row['note']}" if row["note"] else "     - ",
                    ]
                )
        else:
            rst_lines.extend(
                [
                    "   * - (bez elementů)",
                    "     - ",
                    "     - ",
                    "     - ",
                    "     - ",
                    "     - ",
                    "     - ",
                ]
            )

        rst_lines.append("")

    if generic_type_names:
        rst_lines.extend(
            [
                "Generické typy",
                "---------------",
                "",
            ]
        )
        for name in generic_type_names:
            rst_lines.append(f"- ``{name}``")
        rst_lines.append("")

    try:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        new_content = "\n".join(rst_lines)
        if check_content_changed(new_content, output_file):
            changes_detected = True
            print("    ⚠ Export structure documentation needs update")
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(new_content)
        vprint("    ✓ Export structure documentation generated")
        return True
    except Exception as exc:
        print(f"    ✗ Error writing export structure documentation: {exc}")
        return False


def has_meaningful_code(source_file: Path) -> bool:
    """Zkontroluje, zda soubor Python obsahuje smysluplný kód (nejen komentáře).

    Soubor, který nejde přečíst nebo naparsovat, se počítá jako smysluplný: generátor se pokusí
    vytvořit jeho stránku a chybu ohlásí, ale dosavadní stránku zdroje, který dál existuje, nesmaže.

    :param source_file: Cesta k souboru.
    :return: True, pokud soubor obsahuje smysluplný kód nebo ho nejde naparsovat; False, pokud
        obsahuje jen komentáře a docstringy.
    """
    try:
        with open(source_file, "r", encoding="utf-8") as f:
            source_code = f.read()

        # Pokusí se soubor naparsovat.
        tree = ast.parse(source_code)

        # Ověří, zda existují smysluplné uzly (třídy, funkce, importy apod.).
        has_code = False
        for node in ast.walk(tree):
            # Ověří přítomnost smysluplného příkazu.
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign)):
                has_code = True
                break

        return has_code
    except Exception as e:
        print(f"  ⚠ Warning: Could not parse {source_file}: {e}; its page is kept")
        return True


def extract_docstrings(source_file: Path) -> Tuple[Optional[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Extrahuje docstrings z modulu Python pomocí AST parsování.

    :param source_file: Cesta ke zdrojovému souboru.
    :return: tuple: (docstring modulu nebo None, třídy, funkce); třídy a funkce jsou seznamy slovníků.
    """
    with open(source_file, "r", encoding="utf-8") as f:
        source_code = f.read()

    tree = ast.parse(source_code)
    module_doc = ast.get_docstring(tree, clean=False)

    classes = []
    functions = []

    # Iteruje jen přes uzly nejvyšší úrovně (ne přes vnořené třídy typu Meta).
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            docstring = ast.get_docstring(node) or "Popis není k dispozici."
            methods = []

            for item in node.body:
                if isinstance(item, ast.FunctionDef) and not _is_property_accessor(item):
                    method_doc = ast.get_docstring(item) or ""
                    methods.append({"name": item.name, "docstring": method_doc, "lineno": item.lineno})

            classes.append({"name": node.name, "docstring": docstring, "methods": methods, "lineno": node.lineno})

        elif isinstance(node, ast.FunctionDef):
            # Pouze funkce nejvyšší úrovně (ne metody).
            docstring = ast.get_docstring(node) or "Popis není k dispozici."
            functions.append(
                {
                    "name": node.name,
                    "docstring": docstring,
                    "args": _signature_parameters(node.args),
                    "lineno": node.lineno,
                }
            )

    return module_doc, classes, functions


def _is_property_accessor(function: ast.FunctionDef) -> bool:
    """Rozpozná setter nebo deleter vlastnosti, jejíž popis nese už getter.

    Setter a deleter mají stejný název jako getter; kdyby se vypsaly jako další metody,
    Sphinx by stejný objekt popsal dvakrát a ohlásil duplicitní popis. Rozpozná i setter
    vlastnosti zděděné od předka (``@Predek.<název>.setter``), jejíž getter popisuje předek.

    :param function: Uzel definice metody třídy.
    :return: True, pokud je metoda dekorovaná ``@<název>.setter`` nebo ``@<název>.deleter``,
        případně ``@<předek>.<název>.setter`` nebo ``@<předek>.<název>.deleter``.
    """
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Attribute) or decorator.attr not in ("setter", "deleter"):
            continue
        prop = decorator.value
        if isinstance(prop, ast.Name) and prop.id == function.name:
            return True
        if isinstance(prop, ast.Attribute) and prop.attr == function.name:
            return True
    return False


def _signature_parameters(arguments: ast.arguments) -> List[str]:
    """Vrátí parametry funkce v pořadí signatury bez výchozích hodnot.

    Zachová pouze poziční parametry s oddělovačem ``/``, ``*args``, holou
    ``*`` před pouze pojmenovanými parametry bez ``*args`` a ``**kwargs``,
    aby direktiva ``py:function`` odpovídala skutečné signatuře.

    :param arguments: Uzel ``ast.arguments`` dokumentované funkce.
    :return: Položky signatury v pořadí zdrojového kódu.
    """
    parameters = [arg.arg for arg in arguments.posonlyargs]
    if arguments.posonlyargs:
        parameters.append("/")
    parameters += [arg.arg for arg in arguments.args]
    if arguments.vararg:
        parameters.append(f"*{arguments.vararg.arg}")
    elif arguments.kwonlyargs:
        parameters.append("*")
    parameters += [arg.arg for arg in arguments.kwonlyargs]
    if arguments.kwarg:
        parameters.append(f"**{arguments.kwarg.arg}")
    return parameters


def _looks_like_sphinx_fieldlist(docstring: str) -> bool:
    """Vrátí True, pokud text vypadá jako Sphinx info pole (:param:, :return: atd.)."""
    return bool(
        re.search(r"^\s*:(?:param|type|return|returns|raises|raise|yield|yields|rtype)\b", docstring, re.I | re.M)
    )


# Řádky začínající Sphinx info polem — po ast.get_docstring() mohou mít zbytečné odsazení
# (např. „:return:“ vnořené pod „:param:“), což dříve vedlo k cyklickým změnám v generovaném RST.
_RST_INFO_FIELD_LINE = re.compile(
    r"^\s*:(?:param|type|return|returns|raises|raise|yield|yields|rtype)\b",
    re.I,
)


def _indent_docstring_lines(docstring: str, indent: str) -> List[str]:
    """Přidá ``indent`` k neprázdným řádkům; prázdné řádky ponechá prázdné."""
    out: List[str] = []
    for line in docstring.splitlines():
        if line.strip():
            if _RST_INFO_FIELD_LINE.match(line):
                line = line.lstrip()
            out.append(f"{indent}{line}")
        else:
            out.append("")
    return out


def format_docstring_for_rst(docstring: str, indent: str = "") -> List[str]:
    """Formátuje docstring pro výstup RST v režimu explicit.

    Docstringy se Sphinx poli (:param:, :return:, …) se předají beze změny obsahu (jen odsazení).
    Google sekce (Args:, Returns:, …) se převedou na stejná Sphinx info pole.

    :param docstring: Docstring, který se má formátovat
    :param indent: Prefix odsazení pro každý řádek.
    :return: Seznam formátovaných řádků RST.
    """
    if not docstring:
        return []

    if _looks_like_sphinx_fieldlist(docstring):
        return _indent_docstring_lines(docstring, indent)

    lines = docstring.split("\n")
    result = []
    in_args_section = False
    args_variant = ""
    in_returns_like = False
    returns_variant = ""
    in_status_codes_section = False
    in_process_section = False
    in_custom_section = False
    in_other_section = False

    field_cont = indent + "   "

    # Sekce převáděné na Sphinx info pole: :param / :ivar (+ volitelně :type).
    args_like_sections = {"Args:", "Attributes:", "Response Data Keys:", "URL Parameters:"}
    # Sekce převáděné na :return / :rtype, :raises resp. :yields.
    returns_like_sections = {"Returns:", "Raises:", "Yields:"}
    # Klíčová slova sekcí, která formátují položky jako seznamy se zpětnými apostrofy kolem kódů.
    status_codes_sections = {"Response Status Codes:"}
    # Klíčová slova sekcí, která formátují položky jako číslované seznamy (kroky procesu).
    process_sections = {"Process Description:"}
    # Klíčová slova sekcí, která pouze předávají text.
    other_sections = {"Examples:", "Note:", "Notes:"}

    all_section_keywords = (
        args_like_sections | returns_like_sections | status_codes_sections | process_sections | other_sections
    )

    # Translation of section names to Czech
    section_translations = {
        "Args": "Argumenty",
        "Attributes": "Atributy",
        "Response Data Keys": "Klíče odpovědi",
        "URL Parameters": "URL parametry",
        "Returns": "Návratová hodnota",
        "Raises": "Výjimky",
        "Yields": "Generuje",
        "Response Status Codes": "Stavové kódy odpovědi",
        "Process Description": "Popis procesu",
        "Examples": "Příklady",
        "Note": "Poznámka",
        "Notes": "Poznámky",
    }

    def is_section_keyword(text: str) -> bool:
        """Ověří, zda text odpovídá klíčovému slovu sekce.

        :param text: Parametr ``text`` vstupuje do návratové hodnoty.
        :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.
        """
        return text in all_section_keywords

    def is_custom_section(text: str, line_index: int) -> bool:
        """Ověří, zda text vypadá jako vlastní hlavička sekce (končí dvojtečkou a má obsah níže).

        :param text: Parametr ``text`` pracuje se s atributy ``endswith``, ovlivňuje větvení podmínek.
        :param line_index: Parametr ``line_index`` ovlivňuje větvení podmínek.
        :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.
        """
        if not text.endswith(":"):
            return False
        # Direktiva RST (``.. list-table::``) ani úvod doslovného bloku (``Příklad::``) nejsou nadpisy sekcí;
        # jejich odsazený obsah se musí zachovat beze změny.
        if text.startswith(".. ") or text.endswith("::"):
            return False
        # Nesmí to být známá sekce.
        if text in all_section_keywords:
            return False
        # Ověří, zda existuje další řádek a je odsazený (značí obsah sekce).
        if line_index + 1 < len(lines):
            next_line = lines[line_index + 1]
            if next_line.startswith("    ") or next_line.startswith("\t"):
                return True
        return False

    def translate_section(section_name: str) -> str:
        """Překládá název sekce do češtiny.

        :param section_name: Parametr ``section_name`` pracuje se s atributy ``rstrip``.
        :return: Vrací hodnotu typu ``str`` (výsledek volání ``get()``).
        """
        name_without_colon = section_name.rstrip(":")
        return section_translations.get(name_without_colon, name_without_colon)

    def section_continues(line_index: int) -> bool:
        """Ověří, zda po prázdném řádku pokračuje obsah sekce.

        :param line_index: Index prázdného řádku v docstringu.
        :return: True, pokud je nejbližší další neprázdný řádek odsazený, a patří tedy ještě do sekce.
        """
        for next_line in lines[line_index + 1 :]:
            if next_line.strip():
                return next_line.startswith("    ") or next_line.startswith("\t")
        return False

    # Odsazení řádku, který otevřel doslovný blok (``…::``) nebo direktivu (``.. …::``); dokud trvá,
    # řádky se předávají beze změny a nehledají se v nich sekce (např. ukázkový docstring s ``Notes:``).
    literal_indent: Optional[int] = None
    # Počet znaků odsazení, o který se blok posune doleva (u sekcí, jejichž text se jinak zarovnává).
    literal_shift = 0

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        line_indent = len(line) - len(line.lstrip())

        if literal_indent is not None:
            if not stripped or line_indent > literal_indent:
                result.append(f"{indent}{line[literal_shift:].rstrip()}" if stripped else "")
                i += 1
                continue
            literal_indent = None

        opens_literal = stripped.endswith("::") or stripped.startswith(".. ")
        in_field_section = in_args_section or in_returns_like or in_status_codes_section or in_process_section
        if opens_literal and not in_field_section and not in_custom_section:
            literal_indent = line_indent
            literal_shift = line_indent if in_other_section else 0
            result.append(f"{indent}{line[literal_shift:].rstrip()}")
            i += 1
            continue

        # Ověří, zda vstupujeme do nové sekce.
        if is_section_keyword(stripped):
            in_args_section = stripped in args_like_sections
            args_variant = stripped if in_args_section else ""
            in_returns_like = stripped in returns_like_sections
            returns_variant = stripped if in_returns_like else ""
            in_status_codes_section = stripped in status_codes_sections
            in_process_section = stripped in process_sections
            in_custom_section = False
            in_other_section = stripped in other_sections

            use_translated_header = bool(in_status_codes_section or in_process_section or in_other_section)
            if use_translated_header:
                translated_name = translate_section(stripped)
                result.append("")
                result.append(f"{indent}**{translated_name}:**")
                result.append("")
            elif in_args_section or in_returns_like:
                if result and result[-1].strip():
                    result.append("")
            i += 1
            continue

        # Ověří, zda vstupujeme do vlastní sekce (např. „Rozdíly oproti NewFileUploadView:“).
        # Vlastní sekce detekuje jen tehdy, když už nejsme uvnitř známé sekce.
        in_any_section = in_field_section or in_custom_section
        if not in_any_section and is_custom_section(stripped, i):
            in_args_section = False
            args_variant = ""
            in_returns_like = False
            returns_variant = ""
            in_status_codes_section = False
            in_process_section = False
            in_custom_section = True
            in_other_section = False

            # Název sekce použije beze změny (u vlastních sekcí není třeba překlad).
            section_name = stripped.rstrip(":")
            result.append("")
            result.append(f"{indent}**{section_name}:**")
            result.append("")
            i += 1
            continue

        # Prázdný řádek ukončí sekci, pokud za ním nepokračuje odsazený obsah sekce; následující text,
        # doslovný blok (``Příklad::``) i direktiva se pak zpracují jako běžný text mimo sekci.
        # Prázdný řádek uvnitř sekce (např. mezi argumenty) se vynechá. Sekce Returns, Raises a Yields
        # skončí u každého prázdného řádku: odsazený odstavec ani ukázka za ním nejsou další položka
        # (``typ: popis``), a jako běžný text proto zůstanou pokračováním posledního pole.
        if not stripped and (in_returns_like or (in_any_section and not section_continues(i))):
            in_args_section = False
            args_variant = ""
            in_returns_like = False
            returns_variant = ""
            in_status_codes_section = False
            in_process_section = False
            in_custom_section = False

        # Zpracuje sekce typu Args – převod na Sphinx :param / :ivar (+ :type).
        if in_args_section and stripped:
            # Ověří, zda jde o řádek argumentu (název (typ): popis).
            # nebo formát (name: description)
            # Podporuje: name, *args, **kwargs
            arg_match = re.match(r"^(\*{0,2}\w+)\s*(?:\(([^)]+)\))?\s*:\s*(.*)$", stripped)
            if arg_match:
                arg_name = arg_match.group(1)
                arg_type = arg_match.group(2)
                arg_desc = arg_match.group(3)
                field = ":ivar" if args_variant == "Attributes:" else ":param"

                result.append(f"{indent}{field} {arg_name}: {arg_desc}")
                if arg_type:
                    result.append(f"{indent}:type {arg_name}: {arg_type}")

                # Ověří navazující řádky (více odsazené než argument).
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    next_stripped = next_line.strip()
                    # Pokud je další řádek prázdný nebo jde o novou sekci, ukončí zpracování.
                    if not next_stripped or is_section_keyword(next_stripped):
                        break
                    # Ověří, zda jde o pokračování (v originálu začíná mezerou).
                    if next_line.startswith("    ") or next_line.startswith("\t"):
                        # Ověří, zda jde o nový argument (podporuje *args, **kwargs).
                        if re.match(r"^\s+\*{0,2}\w+\s*(?:\([^)]+\))?\s*:", next_line):
                            break
                        result.append(f"{field_cont}{next_stripped}")
                    else:
                        break
                    i += 1
                continue

        # Zpracuje sekci Response Status Codes – formátuje ji jako seznam se zpětnými apostrofy kolem kódů.
        if in_status_codes_section and stripped:
            # Ověří, zda jde o řádek stavového kódu (kód: popis).
            status_match = re.match(r"^(\d{3})\s*:\s*(.*)$", stripped)
            if status_match:
                status_code = status_match.group(1)
                status_desc = status_match.group(2)
                result.append(f"{indent}- ``{status_code}``: {status_desc}")

                # Ověří navazující řádky.
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    next_stripped = next_line.strip()
                    if not next_stripped or is_section_keyword(next_stripped):
                        break
                    if next_line.startswith("    ") or next_line.startswith("\t"):
                        # Ověří, zda jde o nový stavový kód.
                        if re.match(r"^\s+\d{3}\s*:", next_line):
                            break
                        result.append(f"{indent}  {next_stripped}")
                    else:
                        break
                    i += 1
                continue

        # Handle Process Description section - format as numbered list
        if in_process_section and stripped:
            # Ověří, zda jde o číslovaný krok (např. „1. Popis kroku“).
            step_match = re.match(r"^(\d+)\.\s+(.*)$", stripped)
            if step_match:
                step_num = step_match.group(1)
                step_desc = step_match.group(2)
                result.append(f"{indent}{step_num}. {step_desc}")

                # Ověří navazující řádky.
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    next_stripped = next_line.strip()
                    if not next_stripped or is_section_keyword(next_stripped):
                        break
                    if next_line.startswith("    ") or next_line.startswith("\t"):
                        # Ověří, zda jde o nový číslovaný krok.
                        if re.match(r"^\s+\d+\.\s+", next_line):
                            break
                        result.append(f"{indent}   {next_stripped}")
                    else:
                        break
                    i += 1
                continue

        # Zpracuje vlastní sekce – formátuje odrážky a číslované seznamy.
        if in_custom_section and stripped:
            # Ověří, zda jde o odrážku (začíná znakem -).
            bullet_match = re.match(r"^-\s+(.*)$", stripped)
            # Ověří, zda jde o číslovanou položku (např. „1. popis“).
            number_match = re.match(r"^(\d+)\.\s+(.*)$", stripped)

            if bullet_match:
                bullet_desc = bullet_match.group(1)
                result.append(f"{indent}- {bullet_desc}")

                # Ověří navazující řádky.
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    next_stripped = next_line.strip()
                    if not next_stripped or is_section_keyword(next_stripped) or is_custom_section(next_stripped, i):
                        break
                    if next_line.startswith("    ") or next_line.startswith("\t"):
                        # Ověří, zda jde o novou odrážku nebo číslovanou položku.
                        if re.match(r"^\s+-\s+", next_line) or re.match(r"^\s+\d+\.\s+", next_line):
                            break
                        result.append(f"{indent}  {next_stripped}")
                    else:
                        break
                    i += 1
                continue
            elif number_match:
                num = number_match.group(1)
                num_desc = number_match.group(2)
                result.append(f"{indent}{num}. {num_desc}")

                # Ověří navazující řádky.
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    next_stripped = next_line.strip()
                    if not next_stripped or is_section_keyword(next_stripped) or is_custom_section(next_stripped, i):
                        break
                    if next_line.startswith("    ") or next_line.startswith("\t"):
                        # Ověří, zda jde o novou odrážku nebo číslovanou položku.
                        if re.match(r"^\s+-\s+", next_line) or re.match(r"^\s+\d+\.\s+", next_line):
                            break
                        result.append(f"{indent}   {next_stripped}")
                    else:
                        break
                    i += 1
                continue

        # Returns / Raises / Yields → Sphinx :return, :raises, :yields
        if in_returns_like and stripped:
            # Ověří, zda to odpovídá formátu typ: popis.
            # Supports: Type, Type[inner], Type | Type2, Optional[Type], etc.
            ret_match = re.match(r"^([\w\[\], |]+)\s*:\s*(.*)$", stripped)
            if ret_match:
                ret_type = ret_match.group(1).strip()
                ret_desc = ret_match.group(2)
                if returns_variant == "Returns:":
                    result.append(f"{indent}:return: {ret_desc}")
                    result.append(f"{indent}:rtype: {ret_type}")
                elif returns_variant == "Raises:":
                    result.append(f"{indent}:raises {ret_type}: {ret_desc}")
                elif returns_variant == "Yields:":
                    body = f"*{ret_type}*: {ret_desc}" if ret_desc else f"``{ret_type}``"
                    result.append(f"{indent}:yields: {body}")

                # Ověří navazující řádky.
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    next_stripped = next_line.strip()
                    if not next_stripped or is_section_keyword(next_stripped):
                        break
                    if next_line.startswith("    ") or next_line.startswith("\t"):
                        # Ověří, zda jde o novou položku typu.
                        if re.match(r"^\s+[\w\[\], |]+\s*:", next_line):
                            break
                        result.append(f"{field_cont}{next_stripped}")
                    else:
                        break
                    i += 1
                continue
            if returns_variant == "Returns:":
                result.append(f"{indent}:return: {stripped}")
            elif returns_variant == "Raises:":
                result.append(f"{indent}{stripped}")
            elif returns_variant == "Yields:":
                result.append(f"{indent}:yields: {stripped}")
            i += 1
            continue

        # Handle other sections or regular text
        if in_other_section and stripped:
            result.append(f"{indent}{stripped}")
        elif (
            not in_args_section
            and not in_returns_like
            and not in_status_codes_section
            and not in_process_section
            and not in_custom_section
        ):
            # Běžný text si ponechá relativní odsazení, jinak by se rozpadly volby a obsah direktiv,
            # pokračování položek seznamu i doslovné bloky.
            result.append(f"{indent}{line.rstrip()}" if stripped else "")

        i += 1

    return result


def generate_rst_explicit(source_file: Path, module_name: str, module_title: str, module_description: str) -> str:
    """Vygeneruje soubor RST s explicitním obsahem docstringu.

    :param source_file: Cesta k zdrojovému souboru.
    :param module_name: Plně kvalifikovaný název modulu; třídy a funkce stránky se v Sphinxu zařadí do něj,
        takže se stejnojmenné objekty z různých modulů nepřekrývají.
    :param module_title: Název souboru RST.
    :param module_description: Popis modulu.
    :return: Vygenerovaný obsah RST.
    """
    module_doc, classes, functions = extract_docstrings(source_file)

    rst_lines = [
        module_title,
        "=" * len(module_title),
        "",
        module_description,
        "",
        f".. py:currentmodule:: {module_name}",
        "",
    ]

    if module_doc and module_doc.strip():
        overview = "Přehled modulu"
        rst_lines.extend([overview, "-" * len(overview), ""])
        rst_lines.extend(format_docstring_for_rst(module_doc.strip(), ""))
        rst_lines.append("")

    if classes:
        rst_lines.extend(["Třídy", "------", ""])

        for cls in classes:
            rst_lines.append(f".. py:class:: {cls['name']}")
            rst_lines.append("")
            # Naformátuje docstring třídy.
            formatted_class_doc = format_docstring_for_rst(cls["docstring"], "   ")
            rst_lines.extend(formatted_class_doc)
            rst_lines.append("")

            if cls["methods"]:
                rst_lines.append("   **Metody:**")
                rst_lines.append("")
                for method in cls["methods"]:
                    rst_lines.append(f"   .. py:method:: {method['name']}()")
                    rst_lines.append("")
                    if method["docstring"]:
                        formatted_method_doc = format_docstring_for_rst(method["docstring"], "      ")
                        rst_lines.extend(formatted_method_doc)
                        rst_lines.append("")
            rst_lines.append("")

    if functions:
        rst_lines.append("Funkce")
        rst_lines.append("------")
        rst_lines.append("")

        for func in functions:
            args_str = ", ".join(func["args"])
            rst_lines.append(f".. py:function:: {func['name']}({args_str})")
            rst_lines.append("")
            formatted_func_doc = format_docstring_for_rst(func["docstring"], "   ")
            rst_lines.extend(formatted_func_doc)
            rst_lines.append("")

    return "\n".join(rst_lines)


def generate_rst_autodoc(module_name: str, module_title: str, module_description: str) -> str:
    """Vygeneruje soubor RST pomocí direktiv Sphinx autodoc.

    :param module_name: Plně kvalifikovaný název modulu.
    :param module_title: Název souboru RST`.
    :param module_description: HPopis modulu.
    :return: Vygenerovaný obsah RST.
    """
    return f"""{module_title}
{"=" * len(module_title)}

{module_description}

.. automodule:: {module_name}
    :members:
    :undoc-members:
    :show-inheritance:
    :member-order: bysource
"""


def get_module_title_and_description(module_dir_name: str, filename: str) -> Tuple[str, str]:
    """Předá příslušný název a popis souboru modulu.

    :param module_dir_name: Název adresáře modulu (např. ``adb``, ``core``).
    :param filename: Název souboru Python (např. ``models.py``).
    :return: tuple: (title, description)
    """
    file_info = FILE_TYPE_INFO.get(
        filename, {"suffix": filename.replace(".py", ""), "description": f'Modul {filename.replace(".py", "")}.'}
    )

    # Použije název modulu s velkým počátečním písmenem do titulku.
    module_display = module_dir_name.upper()

    title = f"{module_display} {file_info['suffix']}"
    description = file_info["description"]

    return title, description


def generate_rst_for_file(
    source_file: Path, module_dir_name: str, output_dir: Path, mode: str = "autodoc", package: str = ""
) -> bool:
    """Vygeneruje dokumentaci RST pro jeden soubor Python.

    :param source_file: Cesta ke zdrojovému souboru Python.
    :param module_dir_name: Název adresáře modulu.
    :param output_dir: Výstupní adresář pro soubory RST.
    :param mode: Režim generování (``autodoc`` nebo ``explicit``).
    :param package: Podbalíček aplikace se souborem (např. ``db_copy``); prázdný u modulů aplikace.
        Stránka modulu podbalíčku se jmenuje ``<podbalíček>.<modul>.rst``.
    :return: True v případě úspěchu, False v opačném případě.
    """
    global changes_detected
    filename = source_file.name
    stem = f"{package}.{source_file.stem}" if package else source_file.stem
    module_name = f"{module_dir_name}.{stem}"
    output_file = output_dir / f"{stem}.rst"

    # Get module info
    module_title, module_description = get_module_title_and_description(
        module_dir_name, f"{stem}.py" if package else filename
    )

    try:
        if mode == "explicit":
            rst_content = generate_rst_explicit(source_file, module_name, module_title, module_description)
        else:
            rst_content = generate_rst_autodoc(module_name, module_title, module_description)

        if check_content_changed(rst_content, output_file):
            changes_detected = True

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(rst_content)

        vprint(f"    ✓ {output_file.name}")
        return True

    except Exception as e:
        print(f"    ✗ Error generating RST for {filename}: {e}")

        traceback.print_exc()
        return False


def generate_index_rst(module_dir_name: str, pages: List[str], output_dir: Path) -> bool:
    """Vygeneruje soubor index.rst s toctree všech stránek modulu.

    :param module_dir_name: Název adresáře modulu.
    :param pages: Názvy stránek modulu bez přípony, které v adresáři zůstaly.
    :param output_dir: Výstupní adresář.
    :return: True v případě úspěchu, False v opačném případě
    """
    global changes_detected
    index_file = output_dir / "index.rst"

    # Stránky seřadí logicky: models, forms, views, signals, admin, …, ostatní abecedně.
    order = [
        "models",
        "forms",
        "views",
        "signals",
        "admin",
        "managers",
        "serializers",
        "permissions",
        "filters",
        "widgets",
    ]
    toctree_entries = [page for page in order if page in pages]
    toctree_entries += [page for page in sorted(pages) if page not in toctree_entries]

    # Module display name
    module_display = module_dir_name.upper()

    index_content = f"""{module_display}
{"=" * len(module_display)}

Dokumentace modulu {module_dir_name}.

.. toctree::
   :maxdepth: 2
   :caption: Contents:

"""

    # Add each entry
    for entry in toctree_entries:
        index_content += f"   {entry}\n"

    # Zapíše indexový soubor.
    try:
        if check_content_changed(index_content, index_file):
            changes_detected = True
        with open(index_file, "w", encoding="utf-8") as f:
            f.write(index_content)
        vprint("    ✓ index.rst")
        return True
    except Exception as e:
        print(f"    ✗ Error updating index.rst: {e}")
        return False


def _remove_page(page: Path) -> None:
    """Smaže stránku RST, vypíše to a nastaví ``changes_detected``, takže hook ohlásí změnu jako u nové stránky.

    :param page: Cesta ke stránce, která se smaže.
    """
    global changes_detected
    page.unlink()
    changes_detected = True
    print(f"    - Removed page without source: {page.parent.name}/{page.name}")


def remove_stale_pages(output_dir: Path, page_stems: List[str]) -> List[str]:
    """Smaže stránky RST, ke kterým už ve zdrojích není soubor, a vrátí stránky, které zůstaly.

    Zachová ``index.rst`` a stránky všech zdrojů, které generátor zpracovává, i když se jejich
    stránku tentokrát nepodařilo vygenerovat. Ostatní soubory ``*.rst`` zbyly po smazaném nebo
    přeskočeném zdroji: nevede na ně žádný toctree a Sphinx by je hlásil jako osiřelé.

    Index se pak sestaví z vrácených stránek, ne ze zdrojů, jejichž stránka vznikla v tomto běhu:
    ponechaná stránka zdroje, jehož generování selhalo, tak v indexu zůstane, a stránka, která
    nevznikla vůbec, se do indexu nedostane.

    :param output_dir: Výstupní adresář jedné skupiny stránek (modul, skripty v ``docs/`` nebo ``scripts/``).
    :param page_stems: Názvy stránek bez přípony, které patří zpracovaným zdrojům.
    :return: Seřazené názvy stránek bez přípony, které v adresáři zůstaly, kromě ``index``.
    """
    kept = set(page_stems) | {"index"}
    remaining = []
    for page in sorted(output_dir.glob("*.rst")):
        if page.stem not in kept:
            _remove_page(page)
        elif page.stem != "index":
            remaining.append(page.stem)
    return remaining


def process_module(module_dir_name: str, mode: str = "autodoc") -> bool:
    """Zpracuje jeden adresář modulu.

    Index modulu vypíše stránky, které po smazání stránek bez zdroje zůstaly. Nezůstane-li žádná,
    smaže se i ``index.rst``, takže modul vypadne i z nadřazeného indexu, který uvádí adresáře
    modulů s ``index.rst``.

    :param module_dir_name: Název adresáře modulu.
    :param mode: Režim generování (``autodoc`` nebo ``explicit``).
    :return: True, pokud modulu zůstala aspoň jedna stránka.
    """
    source_dir = webclient_dir / module_dir_name
    output_dir = output_base_dir / module_dir_name

    # Ověří, zda existuje zdrojový adresář.
    if not source_dir.exists() or not source_dir.is_dir():
        vprint(f"  ⊝ Skipping {module_dir_name}: source directory not found")
        return False

    # Vytvoří výstupní adresář, pokud neexistuje.
    output_dir.mkdir(parents=True, exist_ok=True)

    vprint(f"\n  Processing module: {module_dir_name}")
    vprint(f"  Source: {source_dir}")
    vprint(f"  Output: {output_dir}")

    generated_files = []
    skipped_files = []
    page_stems = []

    # Získá všechny Python soubory v adresáři modulu.
    py_files = sorted(source_dir.glob("*.py"))

    if not py_files:
        vprint("    ⊝ No Python files found")
        return False

    for source_file in py_files:
        filename = source_file.name

        # Skip certain files
        if filename in SKIP_FILES:
            skipped_files.append(filename)
            continue

        # Ověří, zda soubor obsahuje smysluplný kód.
        if not has_meaningful_code(source_file):
            skipped_files.append(filename)
            continue

        # Generate RST
        page_stems.append(source_file.stem)
        if generate_rst_for_file(source_file, module_dir_name, output_dir, mode):
            generated_files.append(filename)

    # Moduly podbalíčků ze seznamu DOCUMENTED_PACKAGES se pojmenují ``<podbalíček>.<modul>``.
    for package in DOCUMENTED_PACKAGES.get(module_dir_name, ()):
        for source_file in sorted((source_dir / package).glob("*.py")):
            if source_file.name in SKIP_FILES or not has_meaningful_code(source_file):
                skipped_files.append(f"{package}/{source_file.name}")
                continue
            page_stems.append(f"{package}.{source_file.stem}")
            if generate_rst_for_file(source_file, module_dir_name, output_dir, mode, package=package):
                generated_files.append(f"{package}.{source_file.name}")

    pages = remove_stale_pages(output_dir, page_stems)
    index_file = output_dir / "index.rst"
    if pages:
        generate_index_rst(module_dir_name, pages, output_dir)
    elif index_file.exists():
        _remove_page(index_file)

    vprint(f"    Generated: {len(generated_files)}, Skipped: {len(skipped_files)}")

    return bool(pages)


def get_all_modules() -> List[str]:
    """Získá všechny adresáře modulů Django z webového klienta.

    :return: Seznam názvů adresářů modulů.
    """
    modules = []
    for item in sorted(webclient_dir.iterdir()):
        if item.is_dir() and item.name not in SKIP_DIRS and not item.name.startswith("."):
            # Ověří, zda to vypadá jako Django aplikace (má `__init__.py` nebo Python soubory).
            if (item / "__init__.py").exists() or list(item.glob("*.py")):
                modules.append(item.name)
    return modules


def remove_stale_module_dirs(modules: List[str]) -> None:
    """Smaže stránky RST v adresářích, ke kterým ve webovém klientu není zpracovávaný modul.

    Takový adresář zbyl po smazané nebo přeskočené aplikaci. Nadřazený index se sestavuje z adresářů
    s ``index.rst``, takže by jeho zastaralé stránky uvedl. Adresář se smaže, pokud v něm po
    stránkách nic dalšího nezůstalo.

    :param modules: Názvy modulů, jejichž adresáře stránek zůstanou.
    """
    if not output_base_dir.is_dir():
        return
    for output_dir in sorted(output_base_dir.iterdir()):
        if not output_dir.is_dir() or output_dir.name in modules:
            continue
        for page in sorted(output_dir.glob("*.rst")):
            _remove_page(page)
        if not any(output_dir.iterdir()):
            output_dir.rmdir()


def generate_all_modules(mode: str = "autodoc", specific_module: Optional[str] = None) -> bool:
    """Vygeneruje soubory RST pro všechny moduly nebo konkrétní modul.

    V každém běhu pak smaže stránky aplikací, které ze zdrojů zmizely, a přepíše nadřazený index
    podle adresářů modulů, které mají ``index.rst``. Běh jen pro jeden modul tak nadřazený index
    nerozbije ani nezúží.

    :param mode: Režim generování (``autodoc`` nebo ``explicit``).
    :param specific_module: Konkrétní modul, který se má zpracovat, nebo None pro všechny.
    :return: True, pokud má stránky aspoň jeden zpracovaný modul.
    """
    print("Generating documentation for webclient modules")
    vprint(f"Mode: {mode}")
    vprint(f"Output base directory: {output_base_dir}")
    vprint("=" * 60)

    if specific_module:
        modules = [specific_module]
        print(f"Processing specific module: {specific_module}")
    else:
        modules = get_all_modules()
        print(f"Found {len(modules)} modules to process")

    total_generated = 0
    successful_modules = []
    failed_modules = []

    for module_name in modules:
        try:
            if process_module(module_name, mode):
                successful_modules.append(module_name)
                total_generated += 1
        except Exception as e:
            print(f"  ✗ Error processing module {module_name}: {e}")
            failed_modules.append(module_name)

    vprint("\n" + "=" * 60)
    print("\nSummary:")
    print(f"  Modules processed successfully: {len(successful_modules)}")
    if failed_modules:
        print(f"  Modules with errors: {len(failed_modules)}")
        for m in failed_modules:
            print(f"    - {m}")

    if VERBOSE and successful_modules:
        print("\n  Successfully processed modules:")
        for m in successful_modules:
            print(f"    - {m}")

    # Modul zadaný přes --module zůstane, i když ho get_all_modules nevrací.
    remove_stale_module_dirs(get_all_modules() + modules)
    _update_modules_index_rst()

    return total_generated > 0


def _update_modules_index_rst() -> None:
    """Přepíše docs/source/04_django_aplikace/04_02_moduly/index.rst.

    Uvede každý adresář modulu, ve kterém je ``index.rst``, a rozdělí moduly na doménové
    a systémové/integrační. Index tak odpovídá stránkám, které existují, ať běh zpracoval všechny
    moduly, nebo jen jeden. Změnu obsahu ohlásí nastavením ``changes_detected``.
    """
    global changes_detected

    domain_modules = {
        "adb",
        "arch_z",
        "dj",
        "dokument",
        "ez",
        "heslar",
        "historie",
        "komponenta",
        "lokalita",
        "nalez",
        "neidentakce",
        "notifikace_projekty",
        "oznameni",
        "pas",
        "pian",
        "projekt",
    }
    system_modules = {
        "api",
        "core",
        "cron",
        "fedora_management",
        "healthcheck",
        "pid",
        "uzivatel",
        "vypis",
        "webclient",
        "xml_generator",
    }

    module_dirs = output_base_dir.iterdir() if output_base_dir.is_dir() else []
    module_set = {module_dir.name for module_dir in module_dirs if (module_dir / "index.rst").is_file()}
    domain = sorted(m for m in module_set if m in domain_modules)
    system = sorted(m for m in module_set if m in system_modules)
    other = sorted(m for m in module_set if m not in domain_modules and m not in system_modules)

    lines = [
        "Moduly aplikace",
        "==================",
        "",
        "Tato sekce popisuje moduly Django aplikace v širším kontextu běhu systému.",
        "Seznam je členěn na doménové a systémové moduly podle aktuálního kódu aplikace.",
        "",
        "Doménové moduly",
        "---------------",
        "",
        ".. toctree::",
        "   :maxdepth: 2",
        "   :caption: Obsah:",
        "",
    ]
    for m in domain:
        lines.append(f"   {m}/index")

    lines += [
        "",
        "Systémové a integrační moduly",
        "-----------------------------",
        "",
        ".. toctree::",
        "   :maxdepth: 2",
        "   :caption: Obsah:",
        "",
    ]
    for m in system:
        lines.append(f"   {m}/index")

    if other:
        lines += [
            "",
            "Ostatní moduly",
            "--------------",
            "",
            ".. toctree::",
            "   :maxdepth: 2",
            "   :caption: Obsah:",
            "",
        ]
        for m in other:
            lines.append(f"   {m}/index")

    lines.append("")
    new_content = "\n".join(lines)
    output_file = output_base_dir / "index.rst"

    try:
        if check_content_changed(new_content, output_file):
            changes_detected = True
            print("    ⚠ Modules index.rst needs update")
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(new_content)
        vprint("    ✓ Modules index.rst updated")
    except Exception as e:
        print(f"    ✗ Error writing modules index.rst: {e}")


def generate_rst_for_docs_script(source_file: Path, output_dir: Path, mode: str = "autodoc") -> bool:
    """Vygeneruje dokumentaci RST pro jeden Python skript v adresáři docs/.

    :param source_file: Cesta ke zdrojovému souboru Python v docs/.
    :param output_dir: Výstupní adresář pro soubory RST.
    :param mode: Režim generování (``autodoc`` nebo ``explicit``).
    :return: True v případě úspěchu, False v opačném případě.
    """
    global changes_detected
    module_name = f"docs.{source_file.stem}"
    output_file = output_dir / f"{source_file.stem}.rst"
    module_title = f"Skript {source_file.stem}"
    module_description = f"Dokumentace skriptu ``docs/{source_file.name}``."

    try:
        if mode == "explicit":
            rst_content = generate_rst_explicit(source_file, module_name, module_title, module_description)
        else:
            rst_content = generate_rst_autodoc(module_name, module_title, module_description)

        if check_content_changed(rst_content, output_file):
            changes_detected = True

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(rst_content)

        vprint(f"    ✓ {output_file.name}")
        return True

    except Exception as e:
        print(f"    ✗ Error generating RST for docs script {source_file.name}: {e}")
        import traceback

        traceback.print_exc()
        return False


def generate_docs_scripts_index_rst(pages: List[str], output_dir: Path) -> bool:
    """Vygeneruje index.rst pro dokumentační skripty v docs/.

    :param pages: Názvy stránek skriptů bez přípony, které v adresáři zůstaly.
    :param output_dir: Výstupní adresář.
    :return: True v případě úspěchu, False v opačném případě.
    """
    global changes_detected
    index_file = output_dir / "index.rst"
    toctree_entries = sorted(pages)

    index_content = """Dokumentační skripty
====================

Tato sekce obsahuje technickou dokumentaci Python skriptů v adresáři ``docs/``.

.. toctree::
   :maxdepth: 2
   :caption: Obsah:

"""

    for entry in toctree_entries:
        index_content += f"   {entry}\n"

    try:
        if check_content_changed(index_content, index_file):
            changes_detected = True
        with open(index_file, "w", encoding="utf-8") as f:
            f.write(index_content)
        vprint("    ✓ index.rst")
        return True
    except Exception as e:
        print(f"    ✗ Error updating docs scripts index.rst: {e}")
        return False


def generate_docs_scripts_docs(mode: str = "autodoc") -> bool:
    """Vygeneruje RST dokumentaci pro všechny ``*.py`` skripty v ``docs/``.

    :param mode: Režim generování (``autodoc`` nebo ``explicit``).
    :return: True, pokud byl vygenerován alespoň jeden soubor.
    """
    output_dir = docs_scripts_output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    vprint("\nGenerating documentation for docs/*.py scripts")
    vprint(f"Mode: {mode}")
    vprint(f"Source: {docs_dir}")
    vprint(f"Output: {output_dir}")

    generated_files = []
    skipped_files = []
    page_stems = []

    py_files = sorted(docs_dir.glob("*.py"))
    if not py_files:
        vprint("  ⊝ No Python scripts found in docs/")
        return False

    for source_file in py_files:
        if source_file.name == "__init__.py":
            skipped_files.append(source_file.name)
            continue

        if not has_meaningful_code(source_file):
            skipped_files.append(source_file.name)
            continue

        page_stems.append(source_file.stem)
        if generate_rst_for_docs_script(source_file, output_dir, mode):
            generated_files.append(source_file.name)

    # Index se zapíše vždy, i prázdný: odkazuje na něj ručně psaný ``03_vyvoj/index.rst``.
    generate_docs_scripts_index_rst(remove_stale_pages(output_dir, page_stems), output_dir)

    vprint(f"  Generated: {len(generated_files)}, Skipped: {len(skipped_files)}")
    return len(generated_files) > 0


def get_script_language(script_name: str) -> str:
    """Vrátí jazyk pro zvýraznění syntaxe podle přípony souboru.

    :param script_name: Parametr ``script_name`` předává se do volání ``Path()``.
    :return: Vrací hodnotu typu ``str`` (str).
    """
    suffix = Path(script_name).suffix.lower()
    if suffix == ".sh":
        return "bash"
    if suffix == ".py":
        return "python"
    if suffix == ".ini":
        return "ini"
    if suffix == ".txt":
        return "text"
    return "text"


def get_script_doc_name(script_name: str) -> str:
    """Vrátí bezpečný název RST souboru pro skript.

    :param script_name: Parametr ``script_name`` předává se do volání ``sub()``, vstupuje do návratové hodnoty.
    :return: Vrací hodnotu typu ``str`` (výsledek volání ``lower()``).
    """
    return re.sub(r"[^a-zA-Z0-9]+", "_", script_name).strip("_").lower()


def generate_rst_for_project_script(source_file: Path, output_dir: Path) -> bool:
    """Vygeneruje RST dokumentaci pro jeden soubor v adresáři scripts/.

    :param source_file: Parametr ``source_file`` předává se do volání ``get_script_doc_name()``, ``get_script_language()``, pracuje se s atributy ``name``.
    :param output_dir: Parametr ``output_dir`` slouží jako vstup pro logiku funkce ``generate_rst_for_project_script``.
    :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.
    """
    global changes_detected
    doc_name = get_script_doc_name(source_file.name)
    output_file = output_dir / f"{doc_name}.rst"
    language = get_script_language(source_file.name)

    if source_file.suffix.lower() == ".py":
        module_title = f"Skript {source_file.name}"
        module_description = f"Automaticky generovaná dokumentace skriptu ``scripts/{source_file.name}``."
        module_name = f"scripts.{source_file.stem}"
        try:
            body = generate_rst_explicit(source_file, module_name, module_title, module_description)
            src_href = f"../../../../scripts/{source_file.name}"
            code_heading = "Zdrojový kód"
            rst_content = (
                body.rstrip()
                + "\n\n"
                + f"{code_heading}\n"
                + "-" * len(code_heading)
                + "\n\n"
                + f".. literalinclude:: {src_href}\n"
                + f"   :language: {language}\n"
                + "   :linenos:\n"
            )
        except Exception as e:
            print(f"    ⚠ Falling back to literalinclude-only for {source_file.name}: {e}")
            rst_content = f"""Skript {source_file.name}
================{'=' * len(source_file.name)}

Automaticky generovaná dokumentace skriptu ``scripts/{source_file.name}``.

.. literalinclude:: ../../../../scripts/{source_file.name}
   :language: {language}
   :linenos:
"""
    else:
        rst_content = f"""Skript {source_file.name}
================{'=' * len(source_file.name)}

Automaticky generovaná dokumentace skriptu ``scripts/{source_file.name}``.

.. literalinclude:: ../../../../scripts/{source_file.name}
   :language: {language}
   :linenos:
"""

    try:
        if check_content_changed(rst_content, output_file):
            changes_detected = True

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(rst_content)

        vprint(f"    ✓ {output_file.name}")
        return True
    except Exception as e:
        print(f"    ✗ Error generating RST for project script {source_file.name}: {e}")
        return False


def generate_project_scripts_index_rst(toctree_entries: List[str], output_dir: Path) -> bool:
    """Vygeneruje index.rst pro skripty v adresáři scripts/.

    :param toctree_entries: Názvy stránek souborů bez přípony, které v adresáři zůstaly.
    :param output_dir: Parametr ``output_dir`` slouží jako vstup pro logiku funkce ``generate_project_scripts_index_rst``.
    :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.
    """
    global changes_detected
    index_file = output_dir / "index.rst"

    index_content = """Projektové skripty
==================

Tato sekce obsahuje automaticky generovanou dokumentaci souborů v adresáři ``scripts/``.

.. toctree::
   :maxdepth: 2
   :caption: Obsah:

"""

    for entry in sorted(toctree_entries):
        index_content += f"   {entry}\n"

    try:
        if check_content_changed(index_content, index_file):
            changes_detected = True
        with open(index_file, "w", encoding="utf-8") as f:
            f.write(index_content)
        vprint("    ✓ index.rst")
        return True
    except Exception as e:
        print(f"    ✗ Error updating project scripts index.rst: {e}")
        return False


def generate_project_scripts_docs() -> bool:
    """Vygeneruje RST dokumentaci pro soubory v ``scripts/``.

    :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.
    """
    output_dir = project_scripts_output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    vprint("\nGenerating documentation for scripts/* files")
    vprint(f"Source: {project_scripts_dir}")
    vprint(f"Output: {output_dir}")

    if not project_scripts_dir.exists() or not project_scripts_dir.is_dir():
        vprint("  ⊝ scripts/ directory not found")
        return False

    generated_entries = []
    script_files = sorted([f for f in project_scripts_dir.iterdir() if f.is_file() and not f.name.startswith(".")])
    if not script_files:
        vprint("  ⊝ No files found in scripts/")
        return False

    page_stems = [get_script_doc_name(source_file.name) for source_file in script_files]
    for source_file, doc_name in zip(script_files, page_stems):
        if generate_rst_for_project_script(source_file, output_dir):
            generated_entries.append(doc_name)

    # Index se zapíše vždy, i prázdný: odkazuje na něj ručně psaný ``03_vyvoj/index.rst``.
    generate_project_scripts_index_rst(remove_stale_pages(output_dir, page_stems), output_dir)

    vprint(f"  Generated: {len(generated_entries)}, Skipped: {len(script_files) - len(generated_entries)}")
    return len(generated_entries) > 0


def build_docs() -> bool:
    """Vytvoří HTML dokumentaci pomocí Sphinx.

    :return: True, pokud se sestavení podařilo, False v opačném případě.
    """
    print("\nBuilding HTML documentation...")
    try:
        result = subprocess.run(["make", "html"], cwd=docs_dir, capture_output=True, text=True)

        if result.returncode == 0:
            print("✓ Documentation built successfully!")
            html_dir = Path(docs_dir) / "build/html/04_django_aplikace/04_02_moduly"
            if html_dir.exists():
                vprint(f"✓ Generated HTML files in: {html_dir}")
            return True
        else:
            print(f"✗ Build failed with return code {result.returncode}")
            if result.stderr:
                print(f"Error output: {result.stderr[-1000:]}")  # Last 1000 chars
            return False

    except FileNotFoundError:
        print("✗ sphinx-build not found. Please activate the virtual environment:")
        print("  source .venv/bin/activate")
        return False
    except Exception as e:
        print(f"✗ Error building documentation: {e}")
        return False


def _fetch_dockerhub_odkaz(image: str) -> str:
    """Načte zdrojovou URL pro Docker Hub image (best-effort, bez autentizace).

    :param image: Základní název image, např. ``grafana/grafana-enterprise``.
    :type image: str
    :return: Řetězec zdrojové URL, nebo prázdný řetězec při chybě nebo nepodporovaném registru.
    :rtype: str
    """
    if image.startswith(("gcr.io/", "docker.elastic.co/", "ghcr.io/")):
        return ""

    if "/" not in image:
        image = f"library/{image}"

    parts = image.split("/")
    if len(parts) != 2:
        return ""

    namespace, name = parts
    url = f"https://hub.docker.com/v2/repositories/{namespace}/{name}/"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.load(resp)

        if data.get("source"):
            return data["source"]

        desc = data.get("full_description", "")
        m = re.search(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", desc)
        return m.group(0) if m else ""

    except (urllib.error.URLError, json.JSONDecodeError):
        return ""


def _is_git_ignored(path: Path) -> bool:
    """Zjistí, zda je soubor ignorovaný gitem (``.gitignore`` apod.).

    Využívá ``git check-ignore``. Pokud git není dostupný nebo příkaz selže,
    soubor se považuje za sledovaný (vrací ``False``), aby kontrola zůstala
    konzervativní mimo git repozitář.

    :param path: Cesta k souboru ke kontrole.
    :type path: Path
    :return: True, pokud je soubor ignorovaný gitem, jinak False.
    :rtype: bool
    """
    try:
        result = subprocess.run(
            ["git", "check-ignore", "-q", path.name],
            cwd=path.parent,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # Exit code 0 = ignorovaný, 1 = neignorovaný, 128 = mimo git repozitář.
    return result.returncode == 0


# Dockerfile, jejichž základní image patří do přehledu image. Služby redis a fcrepo mají v compose
# jen ``build:``, takže verzi určuje výhradně ``FROM``.
DOCKER_IMAGE_DOCKERFILES = ("Dockerfile-DB", "redis/Dockerfile", "fedora/Dockerfile")
# Stejná pravidla pro ``FROM`` jako v ``scripts/check_container_image_reference_parity.py``. Skript se neimportuje,
# protože vyžaduje balíčky, které prostředí generátoru nemá.
DOCKERFILE_FROM_RE = re.compile(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", re.IGNORECASE)


class DockerImageScanner:
    """Prohledává soubory projektu a sbírá tagy Docker image.

    Prochází všechny soubory ``docker-compose*.yml`` v kořenovém adresáři projektu
    a soubory :data:`DOCKER_IMAGE_DOCKERFILES`. Výsledkem je slovník mapující základní název image
    (bez tagu) na jeho plný tag.

    :param project_root: Kořenový adresář projektu.
    :type project_root: Path
    """

    def __init__(self, project_root: Path):
        """Inicializuje scanner s kořenovým adresářem projektu.

        :param project_root: Kořenový adresář projektu.
        :type project_root: Path
        """
        self.project_root = project_root
        self.skipped_files: List[str] = []

    def collect_versions(self) -> Dict[str, str]:
        """Shromáždí verze image ze souborů docker-compose a z vybraných Dockerfile.

        Prochází nejprve compose soubory, poté :data:`DOCKER_IMAGE_DOCKERFILES`. Pro každý
        základní název image je uložen první nalezený plný tag (produkční soubory
        mají přednost díky pořadí vrácenému metodou :meth:`_ordered_compose_files`).

        :return: Slovník ``{základní název image: plný tag}``.
        :rtype: Dict[str, str]
        """
        versions: Dict[str, str] = {}

        for image in self._compose_images():
            base = self._base_image(image)
            versions.setdefault(base, image)

        for image in self._dockerfile_images():
            base = self._base_image(image)
            versions.setdefault(base, image)

        return versions

    def _compose_images(self) -> List[str]:
        """Extrahuje plné tagy image ze souborů docker-compose.

        Soubory načítá jako YAML a čte klíč ``image`` u každé služby v ``services``,
        takže správně zpracuje i hodnoty zalomené na více řádků. Přeskočí proměnné
        (``${...}``), testovací image (``docker.io/library/test_*``) a služby bez
        image. Soubor, který nelze přečíst (včetně kódování jiného než UTF-8),
        naparsovat jako YAML nebo nemá platnou strukturu ``services`` či hodnoty
        ``image``, přeskočí s varováním na stderr.

        :return: Seznam plných tagů image (např. ``redis:8.4.0``).
        :rtype: List[str]
        """
        images: List[str] = []

        for compose_file in self._ordered_compose_files():
            display_name = " ".join(compose_file.name.split())
            try:
                data = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
                self.skipped_files.append(compose_file.name)
                detail = " ".join(str(e).split())
                print(f"warning: Nelze načíst {display_name}: {detail}", file=sys.stderr)
                continue

            services = data.get("services") if isinstance(data, dict) else None
            if not isinstance(services, dict):
                self.skipped_files.append(compose_file.name)
                print(f"warning: {display_name} nemá sekci services", file=sys.stderr)
                continue

            for service_name, service in services.items():
                service_label = " ".join(str(service_name).split())
                if not isinstance(service, dict):
                    self.skipped_files.append(compose_file.name)
                    print(f"warning: {display_name}: služba {service_label} nemá mapování", file=sys.stderr)
                    continue

                if "image" not in service:
                    continue
                full_tag = service.get("image")
                if full_tag is None:
                    full_tag = ""
                elif not isinstance(full_tag, str):
                    self.skipped_files.append(compose_file.name)
                    print(
                        f"warning: {display_name}: služba {service_label} má neplatnou hodnotu image",
                        file=sys.stderr,
                    )
                    continue

                full_tag = full_tag.strip()
                if not full_tag:
                    self.skipped_files.append(compose_file.name)
                    print(
                        f"warning: {display_name}: služba {service_label} má prázdnou hodnotu image",
                        file=sys.stderr,
                    )
                    continue

                if full_tag.startswith("${") or full_tag.startswith("docker.io/library/test_"):
                    continue

                images.append(full_tag)

        return images

    def _dockerfile_images(self) -> List[str]:
        """Extrahuje image z direktiv FROM v souborech :data:`DOCKER_IMAGE_DOCKERFILES`.

        Neexistující soubory, ``scratch`` a odkazy na dřívější stage téhož souboru
        (bez ohledu na velikost písmen) přeskočí.

        :return: Seznam plných tagů image z direktiv FROM.
        :rtype: List[str]
        """
        images: List[str] = []

        for name in DOCKER_IMAGE_DOCKERFILES:
            dockerfile = self.project_root / name
            if not dockerfile.exists():
                continue
            stages = set()
            for line in dockerfile.read_text(encoding="utf-8").splitlines():
                m = DOCKERFILE_FROM_RE.match(line)
                if not m:
                    continue
                image, stage = m.groups()
                if image.lower() != "scratch" and image.lower() not in stages:
                    images.append(image)
                if stage:
                    stages.add(stage.lower())

        return images

    def _ordered_compose_files(self) -> List[Path]:
        """Vrátí seznam souborů docker-compose seřazených podle priority.

        Produkční soubory (``docker-compose.yml``, ``docker-compose-proxy.yml``)
        jsou řazeny jako první, aby jejich verze image měly přednost při volání
        :meth:`collect_versions`.

        :return: Seřazený seznam cest k souborům docker-compose.
        :rtype: List[Path]
        """
        priority_files = ["docker-compose.yml", "docker-compose-proxy.yml"]

        all_compose = [f for f in sorted(self.project_root.glob("docker-compose*.yml")) if not _is_git_ignored(f)]
        ordered: List[Path] = []

        for name in priority_files:
            p = self.project_root / name
            if p in all_compose:
                ordered.append(p)

        for p in all_compose:
            if p not in ordered:
                ordered.append(p)

        return ordered

    @staticmethod
    def _base_image(full_tag: str) -> str:
        """Vrátí základní název image bez tagu a bez případného digestu.

        :param full_tag: Plný tag image (např. ``redis:8.4.0`` nebo ``redis:8.4.0@sha256:…``).
        :type full_tag: str
        :return: Název image bez tagu (např. ``redis``).
        :rtype: str
        """
        reference = _strip_digest(full_tag)
        return reference.rsplit(":", 1)[0] if ":" in reference else reference


def _parse_compose_versions(project_root: Path) -> Dict[str, str]:
    """Parsuje všechny soubory docker-compose*.yml a DOCKER_IMAGE_DOCKERFILES v project_root
    a hledá direktivy image: a FROM. Vrátí slovník mapující základní název image na plný tag.

    Priorita: docker-compose.yml / docker-compose-proxy.yml (produkce) jako první,
    poté ostatní soubory.

    :param project_root: Kořenový adresář projektu.
    :type project_root: Path
    :return: Slovník ``{základní název image: plný tag}``.
    :rtype: Dict[str, str]
    """
    global _compose_load_failed
    scanner = DockerImageScanner(project_root)
    versions = scanner.collect_versions()
    _compose_load_failed = bool(scanner.skipped_files)
    return versions


def _check_missing_meta_images(
    versions: Dict[str, str],
    images_meta: List[Dict[str, str]],
) -> List[str]:
    """Vrátí seznam základních názvů image nalezených v docker-compose a DOCKER_IMAGE_DOCKERFILES,
    které nejsou pokryty žádným záznamem v docker_images_meta.yaml.

    Proměnné reference na image (``${...}``) v compose souborech jsou již filtrovány
    třídou DockerImageScanner, takže jsou kontrolovány pouze konkrétní názvy image.

    :param versions: Slovník ``{základní název image: plný tag}`` z docker-compose souborů.
    :type versions: Dict[str, str]
    :param images_meta: Seznam metadatových záznamů z docker_images_meta.yaml.
    :type images_meta: List[Dict[str, str]]
    :return: Seřazený seznam základních názvů image chybějících v metadatech.
    :rtype: List[str]
    """
    meta_keys = {e.get("image", "") for e in images_meta}
    return sorted(image for image in versions if image not in meta_keys)


ODKAZ_CACHE_FILE = docs_dir / "docker_images_odkaz_cache.yaml"


def _load_odkaz_cache() -> Dict[str, str]:
    """Načte mezipaměť odkazů DockerHub ze souboru ``docker_images_odkaz_cache.yaml``.

    Pokud soubor neexistuje, vrátí prázdný slovník.

    :return: Slovník ``{název image: URL}`` s dříve uloženými odkazy.
    :rtype: Dict[str, str]
    """
    if ODKAZ_CACHE_FILE.exists():
        return yaml.safe_load(ODKAZ_CACHE_FILE.read_text(encoding="utf-8")) or {}
    return {}


def _save_odkaz_cache(cache: Dict[str, str]) -> None:
    """Uloží mezipaměť odkazů DockerHub do souboru ``docker_images_odkaz_cache.yaml``.

    :param cache: Slovník ``{název image: URL}`` k uložení.
    :type cache: Dict[str, str]
    """
    ODKAZ_CACHE_FILE.write_text(yaml.dump(cache, allow_unicode=True), encoding="utf-8")


def _fetch_missing_links(image_keys: List[str], cache: Dict[str, str]) -> Dict[str, str]:
    """Načte DockerHub odkazy pouze pro image, které ještě nejsou v mezipaměti, paralelně.

    :param image_keys: Seznam základních názvů image, pro které se mají načíst odkazy.
    :type image_keys: List[str]
    :param cache: Existující mezipaměť odkazů ``{název image: URL}``.
    :type cache: Dict[str, str]
    :return: Aktualizovaná mezipaměť včetně nově načtených odkazů.
    :rtype: Dict[str, str]
    """
    missing = [img for img in image_keys if img not in cache and not img.startswith("${")]

    if not missing:
        return cache

    vprint(f"  Fetching DockerHub links for {len(missing)} new images...")

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(_fetch_dockerhub_odkaz, img): img for img in missing}
        for future in as_completed(futures):
            img = futures[future]
            try:
                cache[img] = future.result()
            except Exception as e:
                print(f"  ⚠ Failed to fetch link for {img}: {e}")
                cache[img] = ""

    return cache


def generate_docker_images_rst() -> bool:
    """Vygeneruje dokumentaci Docker image.

    :return: True v případě úspěchu, False v opačném případě.
    :rtype: bool
    """
    global changes_detected

    output_file = docs_dir / "source/12_zavislosti/docker_images.rst"
    meta_file = docs_dir / "docker_images_meta.yaml"

    vprint("\n  Generating Docker images documentation")
    vprint(f"  Output: {output_file}")

    versions = _parse_compose_versions(project_root)
    if _compose_load_failed:
        return False

    if not meta_file.exists():
        vprint(f"  ⊝ {meta_file} not found, skipping")
        return False

    meta_data = yaml.safe_load(meta_file.read_text(encoding="utf-8"))
    images_meta: List[Dict[str, str]] = meta_data.get("images", [])

    if not images_meta:
        vprint("  ⊝ No image entries found in docker_images_meta.yaml")
        return False

    # Ověří, zda jsou všechny image z docker-compose souborů zahrnuty v metadatech.
    missing = _check_missing_meta_images(versions, images_meta)
    if missing:
        print("  ✗ Následující Docker image chybí v docker_images_meta.yaml:")
        for img in missing:
            print(f"      - {img}")
        print("  Přidejte chybějící záznamy do docs/docker_images_meta.yaml.")
        global changes_detected
        changes_detected = True
        return False

    # Load cache, fetch only what's missing (in parallel), save back
    hub_cache = _load_odkaz_cache()
    image_keys = [e.get("image", "") for e in images_meta if not e.get("odkaz")]
    hub_cache = _fetch_missing_links(image_keys, hub_cache)
    _save_odkaz_cache(hub_cache)

    content_lines: List[str] = []
    content_lines += _build_section_header(
        "Vlastní image",
        "Tyto image jsou vyvíjeny vývojovým týmem aplikace a jsou specifické pro provoz AMCR.",
    )
    for entry in images_meta:
        if entry.get("image", "").startswith("${"):
            content_lines += _build_image_block(entry, versions, hub_cache)

    content_lines += _build_section_header(
        "Generické image",
        "Tyto image jsou standardní open-source image používané pro provoz podpůrných služeb.",
    )
    for entry in images_meta:
        if not entry.get("image", "").startswith("${"):
            content_lines += _build_image_block(entry, versions, hub_cache)

    banner_lines = [
        "..",
        "   Tento soubor je automaticky generován. Neupravujte ručně.",
        "   Změny tagů: ``docker-compose*.yml``, ``Dockerfile-DB``, ``redis/Dockerfile``, ``fedora/Dockerfile``; popis a licence:",
        "   ``docs/docker_images_meta.yaml``. Obnovení: ``python docs/generate_module_docs.py``",
        "   nebo ``python docs/licenses/convert_to_rst.py``.",
        "",
    ]
    # Komentář banneru musí od nadpisu oddělovat prázdný řádek, jinak docutils ohlásí neukončený blok.
    new_content = "\n".join(banner_lines) + "\nDocker images\n=============\n\n" + "\n".join(content_lines) + "\n"

    if check_content_changed(new_content, output_file):
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(new_content, encoding="utf-8")
        vprint(f"  ✓ Updated {output_file.name} with {len(images_meta)} Docker images")
        changes_detected = True
    else:
        vprint(f"  ⊝ {output_file.name} unchanged")

    return True


def _build_section_header(title: str, description: str) -> List[str]:
    """Vytvoří záhlaví sekce RST.

    :param title: Název sekce.
    :type title: str
    :param description: Popis sekce.
    :type description: str
    :return: Seznam řádků RST záhlaví sekce.
    :rtype: List[str]
    """
    return [
        title,
        "-" * len(title),
        "",
        description,
        "",
    ]


def _build_image_block(
    entry: Dict[str, str],
    versions: Dict[str, str],
    hub_cache: Dict[str, str],
) -> List[str]:
    """Sestaví RST blok pro jeden Docker image.

    :param entry: Metadatový záznam image z docker_images_meta.yaml.
    :type entry: Dict[str, str]
    :param versions: Slovník ``{základní název image: plný tag}`` z docker-compose souborů.
    :type versions: Dict[str, str]
    :param hub_cache: Mezipaměť odkazů DockerHub ``{název image: URL}``.
    :type hub_cache: Dict[str, str]
    :return: Seznam řádků RST bloku pro daný image.
    :rtype: List[str]
    """

    image_key = entry.get("image", "")
    display_name = entry.get("display_name", image_key)

    verze = entry.get("verze_override", "")
    if not verze:
        full_tag = versions.get(image_key, "")
        verze = _extract_version(full_tag)

    licence = entry.get("licence", "")
    odkaz_raw = entry.get("odkaz") or hub_cache.get(image_key, "")
    if isinstance(odkaz_raw, list):
        odkaz = ", ".join(odkaz_raw)
    else:
        odkaz = odkaz_raw
    popis = entry.get("popis", "")
    base_image = entry.get("base_image")

    lines = [
        display_name,
        "~" * len(display_name),
        "",
        f"- **Verze:** {verze}" if verze else "- **Verze:**",
        f"- **Licence:** {licence}" if licence else "- **Licence:**",
        f"- **Odkaz:** {odkaz}" if odkaz else "- **Odkaz:**",
    ]

    if base_image:
        base_name = base_image.get("image", "")
        base_licence = base_image.get("licence", "")
        base_odkaz = base_image.get("odkaz", "")
        lines += [
            "",
            f"- **Bázový image:** {base_name}" if base_name else "- **Bázový image:**",
            f"- **Licence bázového image:** {base_licence}" if base_licence else "- **Licence bázového image:**",
            f"- **Odkaz na bázový image:** {base_odkaz}" if base_odkaz else "- **Odkaz na bázový image:**",
        ]

    if popis:
        lines += ["", popis]

    lines.append("")
    return lines


def _strip_digest(full_tag: str) -> str:
    """Odstraní z odkazu na image připnutý digest, aby tag zůstal čitelný.

    :param full_tag: Odkaz na image, případně ve tvaru ``název:tag@sha256:…``.
    :type full_tag: str
    :return: Odkaz bez části za ``@``.
    :rtype: str
    """
    return full_tag.split("@", 1)[0]


def _extract_version(full_tag: str) -> str:
    """Extrahuje verzi tagu z plného tagu Docker image; připnutý digest ignoruje.

    :param full_tag: Plný tag image (např. ``redis:8.4.0`` nebo ``redis:8.4.0@sha256:…``).
    :type full_tag: str
    :return: Verze tagu (např. ``8.4.0``), nebo ``latest`` pokud tag není přítomen.
    :rtype: str
    """
    if not full_tag:
        return ""
    reference = _strip_digest(full_tag)
    return reference.rsplit(":", 1)[-1] if ":" in reference else "latest"


BEGIN_MARKER = ".. BEGIN GENERATED NODEJS LIBRARIES"
END_MARKER = ".. END GENERATED NODEJS LIBRARIES"
STATIC_BEGIN_MARKER = ".. BEGIN GENERATED STATIC LIBRARIES"
STATIC_END_MARKER = ".. END GENERATED STATIC LIBRARIES"


@dataclass
class JsLibrary:
    """Datová třída reprezentující jednu Node.js knihovnu.

    :param name: Název balíčku (např. ``bootstrap``).
    :type name: str
    :param version: Verze balíčku (např. ``5.3.8``).
    :type version: str
    :param license: Identifikátor licence (např. ``MIT``).
    :type license: str
    :param homepage: URL domovské stránky nebo repozitáře knihovny.
    :type homepage: str
    """

    name: str
    version: str
    license: str
    homepage: str


def load_json(path: Path) -> dict:
    """Načte a vrátí obsah JSON souboru.

    :param path: Cesta k JSON souboru.
    :type path: Path
    :return: Deserializovaný obsah JSON souboru.
    :rtype: dict
    """
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def normalize_repo_url(url: str) -> str:
    """Normalizuje URL repozitáře pro zobrazení v dokumentaci.

    Odstraní prefix ``git+``, převede ``git://host/…`` na ``https://host/…``
    (prohlížeče ``git://`` nepodporují spolehlivě) a ořízne příponu ``.git``.

    :param url: Surová URL repozitáře (např. ``git+https://github.com/foo/bar.git``).
    :type url: str
    :return: Normalizovaná URL (např. ``https://github.com/foo/bar``).
    :rtype: str
    """
    if not url:
        return url
    if url.startswith("git+"):
        url = url[4:]
    if url.startswith("git://"):
        url = "https://" + url[6:]
    if url.endswith(".git"):
        url = url[:-4]
    return url


def npm_package_page_url(package_name: str) -> str:
    """Vrátí kanonickou URL stránky balíčku na https://www.npmjs.com/.

    Používá se jako záložní odkaz, když v ``node_modules`` není k dispozici
    ``homepage`` ani ``repository`` (např. při běhu generátoru bez ``npm install``).
    Scoped balíčky (``@scope/name``) se kódují s ``%2F`` místo lomítka v cestě.

    :param package_name: Název balíčku z ``package.json`` (např. ``leaflet`` nebo ``@types/node``).
    :type package_name: str
    :return: URL ve tvaru ``https://www.npmjs.com/package/...``.
    :rtype: str
    """
    encoded = quote(package_name, safe="@")
    return f"https://www.npmjs.com/package/{encoded}"


def _parse_generated_js_library_column(rst_content: str, column: int) -> Dict[str, str]:
    """Z existujícího RST vytáhne mapu ``název balíčku → hodnota sloupce`` z generovaného bloku.

    Parsuje řádky ``list-table`` mezi značkami ``.. BEGIN GENERATED NODEJS LIBRARIES``
    a ``.. END GENERATED NODEJS LIBRARIES``. Řádek záhlaví tabulky
    (``Název knihovny``) se přeskočí, stejně jako řádky s prázdnou hodnotou
    ve zvoleném sloupci.

    Očekává stejný čtyřřádkový tvar řádků tabulky jako :func:`build_rst_table`;
    ruční zalamování buněk může parsování rozhodit.

    :param rst_content: Obsah souboru ``javascript_knihovny.rst`` (nebo ekvivalent).
    :type rst_content: str
    :param column: Index sloupce za názvem knihovny (``1`` verze, ``2`` licence, ``3`` odkaz).
    :type column: int
    :return: Slovník ``{název balíčku: hodnota}`` pro neprázdné hodnoty.
    :rtype: Dict[str, str]
    """
    if BEGIN_MARKER not in rst_content or END_MARKER not in rst_content:
        return {}

    start = rst_content.index(BEGIN_MARKER)
    end = rst_content.index(END_MARKER)
    section = rst_content[start:end]
    preserved: Dict[str, str] = {}
    lines = section.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("   * - "):
            name = line[7:].strip()
            # Prázdná buňka může po odstranění koncových mezer skončit jako "     -"
            if i + 3 < len(lines) and all(lines[i + k].startswith("     -") for k in (1, 2, 3)):
                value = lines[i + column][len("     -") :].strip()
                if name != "Název knihovny" and value:
                    preserved[name] = value
                i += 4
                continue
        i += 1
    return preserved


def parse_preserved_js_library_links(rst_content: str) -> Dict[str, str]:
    """Z existujícího RST vytáhne mapu ``název balíčku → odkaz`` z generovaného bloku.

    Slouží k zachování odkazů při běhu bez ``node_modules`` (např. CI), aby se
    nepřepisovaly platné URL hodnotami z :func:`npm_package_page_url`.

    :param rst_content: Obsah souboru ``javascript_knihovny.rst`` (nebo ekvivalent).
    :type rst_content: str
    :return: Slovník ``{název balíčku: URL}`` pro neprázdné odkazy.
    :rtype: Dict[str, str]
    """
    return _parse_generated_js_library_column(rst_content, 3)


def parse_preserved_js_library_licenses(rst_content: str) -> Dict[str, str]:
    """Z existujícího RST vytáhne mapu ``název balíčku → licence`` z generovaného bloku.

    Slouží k zachování licencí při běhu bez ``node_modules`` (např. CI) u balíčků,
    jejichž záznam v ``package-lock.json`` neobsahuje pole ``license``
    (např. ``jquery``) — bez zálohy by se sloupec Licence vyprázdnil.

    :param rst_content: Obsah souboru ``javascript_knihovny.rst`` (nebo ekvivalent).
    :type rst_content: str
    :return: Slovník ``{název balíčku: licence}`` pro neprázdné licence.
    :rtype: Dict[str, str]
    """
    return _parse_generated_js_library_column(rst_content, 2)


def load_dependencies(package_json: dict) -> Dict[str, str]:
    """Načte produkční závislosti ze slovníku ``package.json``.

    :param package_json: Deserializovaný obsah souboru ``package.json``.
    :type package_json: dict
    :return: Slovník ``{název balíčku: verze}`` z pole ``dependencies``.
    :rtype: Dict[str, str]
    """
    return package_json.get("dependencies", {})


def load_lock_licenses(lock_file: Path) -> Dict[str, str]:
    """Načte licence balíčků ze souboru ``package-lock.json``.

    Prochází sekci ``packages`` lock souboru a extrahuje pole ``license``
    pro každý záznam pod klíčem ``node_modules/<název>``.

    :param lock_file: Cesta k souboru ``package-lock.json``.
    :type lock_file: Path
    :return: Slovník ``{název balíčku: licence}``.
    :rtype: Dict[str, str]
    """
    licenses: Dict[str, str] = {}

    if not lock_file.exists():
        return licenses

    lock = load_json(lock_file)

    for key, info in lock.get("packages", {}).items():
        if key.startswith("node_modules/"):
            name = key[len("node_modules/") :]
            license_val = info.get("license")
            if isinstance(license_val, dict):
                license_val = (license_val.get("type") or "").strip()

            if license_val:
                licenses[name] = license_val

    return licenses


def read_node_module_metadata(project_root: Path, name: str, expected_version: Optional[str] = None) -> tuple[str, str]:
    """Načte licenci a URL domovské stránky balíčku z adresáře ``node_modules``.

    Pokud soubor ``package.json`` daného balíčku neexistuje, vrátí dvojici
    prázdných řetězců. Pole ``license`` může být řetězec nebo objekt s klíčem
    ``type`` (starší formát npm). URL repozitáře je normalizována pomocí
    :func:`normalize_repo_url`.

    Je-li zadána očekávaná verze, metadata jiné či neznámé instalované verze
    se nepoužijí. Generátor tak nespojí verzi z manifestu s URL či licencí
    zastaralého lokálního balíčku; vypíše upozornění s doporučením ``npm ci``.

    :param project_root: Kořenový adresář projektu obsahující ``node_modules``.
    :type project_root: Path
    :param name: Název balíčku (např. ``bootstrap``).
    :type name: str
    :param expected_version: Přesný pin z manifestu; ``None`` vypne kontrolu instalované verze.
    :type expected_version: Optional[str]
    :return: Dvojice ``(licence, homepage_url)``.
    :rtype: tuple[str, str]
    """

    nm_pkg = project_root / "node_modules" / name / "package.json"

    if not nm_pkg.exists():
        return "", ""

    data = load_json(nm_pkg)

    if expected_version is not None and data.get("version") != expected_version:
        installed_version = data.get("version") or "unknown"
        print(
            f"WARNING: Ignoring node_modules metadata for {name}: installed {installed_version}, "
            f"expected {expected_version}; run npm ci."
        )
        return "", ""

    license_val = data.get("license", "")
    if isinstance(license_val, dict):
        license_val = (license_val.get("type") or "").strip()

    homepage = data.get("homepage", "")

    if not homepage:
        repo = data.get("repository", {})
        if isinstance(repo, dict):
            homepage = repo.get("url", "")
        elif isinstance(repo, str):
            homepage = repo

    homepage = normalize_repo_url(homepage)

    return license_val, homepage


def collect_libraries(
    project_root: Path,
    dependencies: Dict[str, str],
    lock_licenses: Dict[str, str],
    preserved_links: Optional[Dict[str, str]] = None,
    preserved_licenses: Optional[Dict[str, str]] = None,
) -> List[JsLibrary]:
    """Sestaví seznam Node.js knihoven obohacený o licence a URL.

    Pro každou závislost z ``dependencies`` nejprve hledá licenci v ``lock_licenses``
    (ze souboru ``package-lock.json``), a pokud ji nenajde, čte ji přímo
    ze souboru ``package.json`` v ``node_modules``; chybí-li i tam, použije se
    licence z ``preserved_licenses`` (poslední generovaný blok v RST). Homepage se čte z
    ``node_modules`` pouze při shodě instalované verze s přesným pinem z manifestu.
    Nesouhlasící metadata se nepoužijí ani pro licenci. Chybí-li platná homepage,
    použije se dříve uložený odkaz z ``preserved_links``
    (poslední generovaný blok v RST — stabilizuje CI bez ``npm ci``), jinak URL
    stránky balíčku na npm (:func:`npm_package_page_url`). Nový balíček bez
    uloženého odkazu tedy dostane vždy npm URL. Záznamy jsou seřazeny abecedně
    podle názvu balíčku.

    :param project_root: Kořenový adresář projektu obsahující ``node_modules``.
    :type project_root: Path
    :param dependencies: Slovník ``{název balíčku: verze}`` z ``package.json``.
    :type dependencies: Dict[str, str]
    :param lock_licenses: Slovník ``{název balíčku: licence}`` z ``package-lock.json``.
    :type lock_licenses: Dict[str, str]
    :param preserved_links: Volitelně odkazy z existujícího generovaného bloku RST.
    :type preserved_links: Optional[Dict[str, str]]
    :param preserved_licenses: Volitelně licence z existujícího generovaného bloku RST.
    :type preserved_licenses: Optional[Dict[str, str]]
    :return: Seřazený seznam objektů :class:`JsLibrary`.
    :rtype: List[JsLibrary]
    """

    rows: List[JsLibrary] = []

    for name, version in sorted(dependencies.items()):

        license_val = lock_licenses.get(name, "")
        homepage = ""

        nm_license, nm_homepage = read_node_module_metadata(project_root, name, expected_version=version)

        if not license_val:
            license_val = nm_license
        if not license_val and preserved_licenses:
            license_val = preserved_licenses.get(name, "")

        homepage = nm_homepage
        if not homepage and preserved_links:
            homepage = preserved_links.get(name, "")
        if not homepage:
            homepage = npm_package_page_url(name)

        rows.append(JsLibrary(name, version, license_val, homepage))

    return rows


def build_rst_table(rows: List[JsLibrary]) -> str:
    """Sestaví RST blok s tabulkou Node.js knihoven.

    Vygeneruje sekci dokumentace ve formátu ``list-table`` ohraničenou
    značkami ``BEGIN_MARKER`` a ``END_MARKER``, která obsahuje sloupce
    Název knihovny, Verze, Licence a Odkaz.

    :param rows: Seznam záznamů Node.js knihoven k zobrazení v tabulce.
    :type rows: List[JsLibrary]
    :return: Řetězec s RST obsahem tabulky včetně ohraničujících značek.
    :rtype: str
    """

    lines = [
        BEGIN_MARKER,
        "",
        "Knihovny instalované pomocí Node.js",
        "------------------------------------",
        "",
        ".. list-table:: Knihovny v jazyce Javascript instalované pomocí Node.js",
        "   :widths: 25 25 25 25",
        "   :header-rows: 1",
        "",
        "   * - Název knihovny",
        "     - Verze",
        "     - Licence",
        "     - Odkaz",
    ]

    for row in rows:
        lines.append(f"   * - {row.name}")
        lines.append(f"     - {row.version}")
        lines.append(f"     - {row.license}")
        lines.append(f"     - {row.homepage}")

    lines.append("")
    lines.append(END_MARKER)

    return "\n".join(lines) + "\n"


def load_static_vendor_libraries(manifest_file: Path) -> List[dict]:
    """Načte knihovny vložené jako statické soubory z manifestu ``webclient/static_vendor.json``.

    :param manifest_file: Cesta k manifestu.
    :type manifest_file: Path
    :return: Položky pole ``libraries`` seřazené podle názvu; prázdný seznam, pokud manifest chybí.
    :rtype: List[dict]
    """
    if not manifest_file.exists():
        return []
    libraries = load_json(manifest_file).get("libraries", [])
    return sorted(libraries, key=lambda lib: lib.get("name", "").lower())


def build_static_rst_table(libraries: List[dict]) -> str:
    """Sestaví RST blok s tabulkou knihoven vložených jako statické soubory.

    Tabulka je ohraničena značkami ``STATIC_BEGIN_MARKER`` a ``STATIC_END_MARKER``
    a obsahuje sloupce Název knihovny, Verze, Licence, Úpravy a Odkaz. Sloupec
    Úpravy obsahuje poznámku z manifestu, u upravených knihoven s prefixem ``Upraveno.``

    :param libraries: Položky manifestu z :func:`load_static_vendor_libraries`.
    :type libraries: List[dict]
    :return: Řetězec s RST obsahem tabulky včetně ohraničujících značek.
    :rtype: str
    """

    lines = [
        STATIC_BEGIN_MARKER,
        "",
        "Knihovny vkládané jako statické soubory",
        "----------------------------------------",
        "",
        "Generováno z ``webclient/static_vendor.json``; soulad s obsahem ``webclient/static/``",
        "hlídá ``scripts/check_static_vendor_manifest.py``.",
        "",
    ]

    if not libraries:
        lines += ["Manifest neobsahuje žádné knihovny.", "", STATIC_END_MARKER]
        return "\n".join(lines) + "\n"

    lines += [
        ".. list-table:: Knihovny v jazyce Javascript vkládané jako statické soubory",
        "   :widths: 20 12 13 35 20",
        "   :header-rows: 1",
        "",
        "   * - Název knihovny",
        "     - Verze",
        "     - Licence",
        "     - Úpravy",
        "     - Odkaz",
    ]

    for lib in libraries:
        note = lib.get("note", "")
        if lib.get("modified"):
            note = f"Upraveno. {note}".strip()
        lines.append(f"   * - {lib.get('name', '')}")
        lines.append(f"     - {lib.get('version', '')}")
        lines.append(f"     - {lib.get('license', '')}")
        lines.append(f"     - {note}")
        lines.append(f"     - {lib.get('source', '')}")

    lines.append("")
    lines.append(STATIC_END_MARKER)

    return "\n".join(lines) + "\n"


def insert_generated_block(
    content: str, block: str, begin_marker: str = BEGIN_MARKER, end_marker: str = END_MARKER
) -> str:
    """Vloží nebo nahradí generovaný blok mezi značkami v RST obsahu.

    :param content: Původní text souboru (např. ``.rst``).
    :param block: Nový generovaný úsek včetně značek začátku a konce.
    :param begin_marker: Značka začátku bloku (výchozí blok Node.js knihoven).
    :param end_marker: Značka konce bloku.
    :return: Obsah po vložení bloku, jinak ``block`` předřazený před ``content``.
    """
    if begin_marker in content and end_marker in content:
        start = content.index(begin_marker)
        end = content.index(end_marker) + len(end_marker)
        # Consume the trailing newline after END_MARKER to prevent
        # accumulation on each run
        if end < len(content) and content[end] == "\n":
            end += 1
        return content[:start] + block + content[end:]
    return block + "\n" + content


GITHUB_ACTIONS_BEGIN = ".. BEGIN GENERATED GITHUB ACTIONS"
GITHUB_ACTIONS_END = ".. END GENERATED GITHUB ACTIONS"
ACTION_PIN = re.compile(r"[\w.-]+/[\w.-]+(?:/[\w.-]+)*@[0-9a-f]{40}\Z", re.ASCII)
ACTION_VERSION = re.compile(r"#\s*(v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?:\s|$)")


@dataclass(frozen=True)
class WorkflowAction:
    """Ověřený tvar externího odkazu a jeho umístění ve zdroji workflow."""

    action: str
    commit: str
    version: str
    filename: str
    line: int


def mapping_value(node, key):
    """Vrátí položku YAML mapy bez převodu klíče ``on`` na boolean.

    :param node: Uzel mapy nebo jiný YAML uzel.
    :param key: Hledaný název položky.
    :return: Uzel hodnoty, nebo ``None`` při chybějící položce.
    """
    if isinstance(node, MappingNode):
        return next((value for name, value in node.value if name.value == key), None)
    return None


def action_nodes(document):
    """Vybere volání akcí a reusable workflows, nikoli text shellu.

    :param document: Kořen parsovaného workflow.
    :return: Iterátor uzlů ``uses`` na úrovni jobů a jejich kroků.
    """
    jobs = mapping_value(document, "jobs")
    if not isinstance(jobs, MappingNode):
        return
    for _, job in jobs.value:
        reference = mapping_value(job, "uses")
        if reference is not None:
            yield reference
        steps = mapping_value(job, "steps")
        if isinstance(steps, SequenceNode):
            for step in steps.value:
                reference = mapping_value(step, "uses")
                if reference is not None:
                    yield reference


def parse_workflow_actions(text: str, filename: str = "workflow.yml") -> List[WorkflowAction]:
    """Načte externí akce s úplným SHA a skutečným komentářem vydání.

    :param text: Úplný zdroj workflow v YAML.
    :param filename: Název zdroje uváděný v záznamech a diagnostice.
    :return: Odkazy v pořadí zdroje; lokální volání jsou vynechána.
    :raises ValueError: Při neplatném YAML, mutabilním odkazu či chybějící verzi.
    """
    try:
        document = yaml.compose(text, Loader=yaml.BaseLoader)
        scalars = [token for token in yaml.scan(text, Loader=yaml.BaseLoader) if isinstance(token, ScalarToken)]
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 1 if mark else 1
        raise ValueError(f"{filename}:{line}: invalid workflow YAML: {exc}") from exc
    errors = []
    pending = [document]
    visited = set()
    while pending:
        node = pending.pop()
        if id(node) in visited:
            continue
        visited.add(id(node))
        if isinstance(node, MappingNode):
            keys = set()
            for key, value in node.value:
                if isinstance(key, ScalarNode):
                    if key.value in keys:
                        errors.append(f"{filename}:{key.start_mark.line + 1}: duplicate YAML key {key.value!r}")
                    keys.add(key.value)
                pending.append(value)
        elif isinstance(node, SequenceNode):
            pending.extend(node.value)
    if errors:
        raise ValueError("\n".join(errors))

    nodes = list(action_nodes(document))
    external_by_line = {}
    for node in nodes:
        if isinstance(node, ScalarNode) and not node.value.startswith("./"):
            external_by_line.setdefault(node.end_mark.line, set()).add(id(node))
    references = []
    for node in nodes:
        line = node.start_mark.line + 1
        location = f"{filename}:{line}"
        if isinstance(node, ScalarNode) and node.value.startswith("./"):
            continue
        if not isinstance(node, ScalarNode) or not ACTION_PIN.fullmatch(node.value):
            errors.append(f"{location}: external uses must be owner/repository[/path]@<40-character SHA>")
            continue
        if node.start_mark.line != node.end_mark.line:
            errors.append(f"{location}: external uses and its release comment must be on one line")
            continue
        if len(external_by_line.get(node.end_mark.line, ())) > 1:
            errors.append(f"{location}: ambiguous release comment shared by multiple external uses on one line")
            continue
        # Komentář musí být skutečný YAML komentář, ne část dalšího řetězce.
        end = text.find("\n", node.end_mark.index)
        end = len(text) if end < 0 else end
        comment = ""
        for match in re.finditer("#", text[node.end_mark.index : end]):
            position = node.end_mark.index + match.start()
            if not any(token.start_mark.index <= position < token.end_mark.index for token in scalars):
                comment = text[position:end]
                break
        version = ACTION_VERSION.match(comment)
        if not version:
            errors.append(f"{location}: missing same-line release version comment (# vX.Y.Z)")
            continue
        action, commit = node.value.rsplit("@", 1)
        references.append(WorkflowAction(action, commit, version.group(1), filename, line))
    if errors:
        raise ValueError("\n".join(errors))
    return references


def action_reference_errors(text: str, filename: str = "workflow.yml") -> List[str]:
    """Vrátí diagnostiku stejného parseru, který používá inventář.

    :param text: Úplný zdroj workflow v YAML.
    :param filename: Název uváděný v diagnostice spolu s číslem řádku.
    :return: Seznam chyb; existenci SHA v upstream repozitáři neověřuje.
    """
    try:
        parse_workflow_actions(text, filename)
    except ValueError as exc:
        return str(exc).splitlines()
    return []


def generate_github_actions_rst() -> bool:
    """Obnoví inventář GitHub Actions ze skutečných YAML odkazů bez síťových volání.

    :return: True po úspěšném zpracování včetně prázdného inventáře.
    :raises ValueError: Při neplatném workflow nebo odkazu; dokumentaci nepřepíše.
    """
    global changes_detected
    inventory = {}
    for path in sorted((project_root / ".github/workflows").glob("*")):
        if path.suffix not in (".yml", ".yaml"):
            continue
        filename = path.relative_to(project_root).as_posix()
        for ref in parse_workflow_actions(path.read_text(encoding="utf-8"), filename):
            key = (ref.action, ref.commit, ref.version)
            inventory.setdefault(key, set()).add(f"{ref.filename}:{ref.line}")
    lines = [
        GITHUB_ACTIONS_BEGIN,
        "",
        ".. list-table:: Aktivní externí GitHub Actions",
        "   :header-rows: 1",
        "",
        "   * - Akce",
        "     - Vlastník",
        "     - Vydání",
        "     - Commit a zdroj",
        "     - Workflow",
    ]
    for (action, commit, version), locations in sorted(inventory.items()):
        owner, repository, *subpath = action.split("/")
        upstream = f"https://github.com/{owner}/{repository}"
        source = f"{upstream}/tree/{commit}" + ("/" + "/".join(subpath) if subpath else "")
        lines.extend(
            [
                f"   * - ``{action}``",
                f"     - `{owner} <https://github.com/{owner}>`__",
                f"     - `{version} <{upstream}/releases/tag/{version}>`__",
                f"     - `{commit} <{source}>`__",
                "     - " + ", ".join(f"``{location}``" for location in sorted(locations)),
            ]
        )
    if not inventory:
        # Prázdná list-table bez datových řádků není platná RST tabulka.
        lines = [GITHUB_ACTIONS_BEGIN, "", "Žádné aktivní externí akce."]
    block = "\n".join([*lines, "", GITHUB_ACTIONS_END, ""])
    output_file = docs_dir / "source/12_zavislosti/github_actions.rst"
    content = output_file.read_text(encoding="utf-8") if output_file.exists() else ""
    updated = insert_generated_block(content, block, GITHUB_ACTIONS_BEGIN, GITHUB_ACTIONS_END)
    if check_content_changed(updated, output_file):
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(updated, encoding="utf-8")
        changes_detected = True
    return True


def generate_js_libraries_rst() -> bool:
    """Vygeneruje tabulku Node.js JavaScript knihoven pro javascript_knihovny.rst.

    Licence se berou z ``package-lock.json``, pak z ``node_modules``, nakonec
    z existujícího generovaného bloku v souboru; odkazy nejprve z ``node_modules``,
    při jejich absenci z existujícího generovaného bloku v souboru, jinak z
    :func:`npm_package_page_url`. Pro aktualizaci odkazů z metadat balíčků
    (homepage, repository) je potřeba mít nainstalované závislosti (``npm ci``).
    Metadata z ``node_modules`` se použijí pouze při shodě instalované verze
    s přesným pinem v ``package.json``; zastaralá instalace vypíše upozornění
    a použijí se stejné záložní zdroje jako při chybějící instalaci.

    :return: True v případě úspěchu, False v opačném případě.
    :rtype: bool
    """

    global changes_detected

    output_file = docs_dir / "source/12_zavislosti/javascript_knihovny.rst"
    package_json_file = project_root / "package.json"
    package_lock_file = project_root / "package-lock.json"

    vprint("\n  Generating Node.js JavaScript libraries documentation")
    vprint(f"  Output: {output_file}")

    if not package_json_file.exists():
        vprint(f"  ⊝ {package_json_file} not found, skipping")
        return False

    package_json = load_json(package_json_file)

    dependencies = load_dependencies(package_json)

    if not dependencies:
        vprint("  ⊝ No dependencies found in package.json")
        return False

    lock_licenses = load_lock_licenses(package_lock_file)

    existing_content = ""
    if output_file.exists():
        existing_content = output_file.read_text(encoding="utf-8")

    preserved_links = parse_preserved_js_library_links(existing_content)
    preserved_licenses = parse_preserved_js_library_licenses(existing_content)
    rows = collect_libraries(project_root, dependencies, lock_licenses, preserved_links, preserved_licenses)

    table_block = build_rst_table(rows)

    new_content = insert_generated_block(existing_content, table_block)

    # Blok se přepisuje i při prázdném manifestu, aby v dokumentaci nezůstaly staré řádky.
    static_libraries = load_static_vendor_libraries(project_root / "webclient/static_vendor.json")
    new_content = insert_generated_block(
        new_content, build_static_rst_table(static_libraries), STATIC_BEGIN_MARKER, STATIC_END_MARKER
    )

    if check_content_changed(new_content, output_file):

        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(new_content, encoding="utf-8")

        vprint(
            f"  ✓ Updated {output_file.name} with {len(rows)} Node.js packages"
            f" and {len(static_libraries)} static libraries"
        )

        changes_detected = True

    else:
        vprint(f"  ⊝ {output_file.name} unchanged")

    return True


COMPOSE_SERVICES_BEGIN = ".. BEGIN GENERATED COMPOSE SERVICES"
COMPOSE_SERVICES_END = ".. END GENERATED COMPOSE SERVICES"
COMPOSE_SERVICES_PAGE = "source/02_instalace_nasazeni/nasazovani.rst"
COMPOSE_SERVICES_META_FILE = "compose_services_meta.yaml"
COMPOSE_SERVICE_NOT_RUN = "—"

# Režimy nasazení popsané na stránce nasazovani.rst, každý jako jeden sloupec tabulky.
# Soubory jednoho režimu skripty nasazení vždy používají společně (prod_deploy.sh,
# git_prod_deploy.sh, dev_deploy.sh). Výčet je záměrně pevný: nový compose soubor se do
# tabulky nedostane, dokud ho někdo vědomě nepřiřadí k režimu.
COMPOSE_DEPLOYMENT_MODES: Tuple[Tuple[str, ...], ...] = (
    ("docker-compose.yml", "docker-compose-proxy.yml"),
    ("git_docker-compose.yml", "git_docker-compose-proxy.yml"),
    ("docker-compose-dev-local-db.yml",),
)


def compose_service_source(definition: Dict[str, Any]) -> Optional[str]:
    """Popíše, odkud režim nasazení bere obraz služby.

    Klíč ``build`` má přednost před ``image``, protože Compose obraz v takovém případě
    sestaví a ``image`` použije jen jako jeho název. U sestavení vrátí cestu k Dockerfile
    relativně ke kořeni repozitáře (výchozí název ``Dockerfile``, kontext ``.`` se
    vynechá). U staženého obrazu vrátí jeho název bez tagu a digestu, aby aktualizace
    verzí obrazů tabulku nepřepisovaly.

    :param definition: Definice jedné služby ze sekce ``services`` compose souboru.
    :type definition: Dict[str, Any]
    :return: Text buňky tabulky ve tvaru „build <Dockerfile>“ nebo „obraz <název>“
        (cesta i název jako inline literál), případně None, pokud služba nemá
        ``build`` ani neprázdnou řetězcovou hodnotu ``image``. Platnost hodnoty
        ``image`` před voláním ověřuje :func:`collect_compose_services`.
    :rtype: Optional[str]
    """
    build = definition.get("build")
    if build is not None:
        if isinstance(build, dict):
            context = str(build.get("context") or ".")
            dockerfile = str(build.get("dockerfile") or "Dockerfile")
        else:
            context, dockerfile = str(build), "Dockerfile"
        return f"build ``{posixpath.normpath(posixpath.join(context, dockerfile))}``"
    image = definition.get("image")
    if isinstance(image, str) and image.strip():
        return f"obraz ``{DockerImageScanner._base_image(image.strip())}``"
    return None


def collect_compose_services(root: Path) -> Tuple[Dict[str, List[Optional[str]]], List[str]]:
    """Sestaví řádky tabulky služeb ze souborů všech režimů nasazení.

    Řádky jsou v pořadí prvního výskytu: režimy zleva doprava, soubory v pořadí
    režimu a služby v pořadí souboru. Každý řádek má jednu buňku za režim; None
    znamená, že režim službu nespouští. Chybějící nebo nečitelný soubor, službu
    definovanou v jednom režimu dvakrát a službu bez ``build`` i ``image`` nebo s neplatnou
    hodnotou ``image`` vrátí jako problém.

    :param root: Kořenový adresář projektu s compose soubory.
    :type root: Path
    :return: Dvojice (řádky ``{služba: buňky}``, seznam problémů); při neprázdném
        seznamu problémů nejsou řádky úplné.
    :rtype: Tuple[Dict[str, List[Optional[str]]], List[str]]
    """
    rows: Dict[str, List[Optional[str]]] = {}
    problems: List[str] = []
    for column, files in enumerate(COMPOSE_DEPLOYMENT_MODES):
        defined_in: Dict[str, str] = {}
        for filename in files:
            path = root / filename
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
                problems.append(f"{filename} nelze načíst: {exc}")
                continue
            services = data.get("services") if isinstance(data, dict) else None
            if not isinstance(services, dict):
                problems.append(f"{filename} nemá sekci services")
                continue
            for name, definition in services.items():
                label = " ".join(str(name).split())
                if name in defined_in:
                    problems.append(f"služba {label} je v jednom režimu definována v {defined_in[name]} i v {filename}")
                    continue
                defined_in[name] = filename
                if not isinstance(definition, dict):
                    problems.append(f"služba {label} v {filename} nemá mapování")
                    continue
                if "image" in definition:
                    image = definition.get("image")
                    if not isinstance(image, str) or not image.strip():
                        problems.append(f"služba {label} v {filename} má neplatnou hodnotu image")
                        continue
                source = compose_service_source(definition)
                if source is None:
                    problems.append(f"služba {label} v {filename} nemá build ani image")
                    continue
                rows.setdefault(name, [None] * len(COMPOSE_DEPLOYMENT_MODES))[column] = source
    return rows, problems


def load_compose_service_descriptions(meta_file: Path) -> Tuple[Dict[str, str], List[str]]:
    """Načte ručně psané popisy služeb ze sekce ``services`` metadatového souboru.

    Bílé znaky v popisu sloučí do mezer, aby se popis vešel do jedné buňky tabulky.
    Prázdný popis vynechá, takže se služba dále hlásí jako služba bez popisu.

    :param meta_file: Cesta k souboru ``docs/compose_services_meta.yaml``.
    :type meta_file: Path
    :return: Dvojice (popisy ``{služba: popis}``, seznam problémů se souborem samotným).
    :rtype: Tuple[Dict[str, str], List[str]]
    """
    try:
        data = yaml.safe_load(meta_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return {}, [f"{meta_file.name} nelze načíst: {exc}"]
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        return {}, [f"{meta_file.name} nemá sekci services"]
    descriptions = {str(name): " ".join(str(text).split()) for name, text in services.items() if text is not None}
    return {name: text for name, text in descriptions.items() if text}, []


def build_compose_services_block(rows: Dict[str, List[Optional[str]]], descriptions: Dict[str, str]) -> str:
    """Vytvoří generovaný RST blok s tabulkou služeb včetně značek začátku a konce.

    :param rows: Řádky z :func:`collect_compose_services`.
    :type rows: Dict[str, List[Optional[str]]]
    :param descriptions: Popisy z :func:`load_compose_service_descriptions`; musí
        obsahovat každou službu z ``rows``.
    :type descriptions: Dict[str, str]
    :return: Blok ``list-table`` s jedním sloupcem za režim nasazení.
    :rtype: str
    """
    lines = [
        COMPOSE_SERVICES_BEGIN,
        "",
        "Obrazy jsou uvedeny bez tagu a digestu; jejich verze uvádí :doc:`/12_zavislosti/docker_images`.",
        "",
        ".. list-table:: Služby podle režimu nasazení",
        "   :header-rows: 1",
        "",
        "   * - Služba",
        "     - Popis",
    ]
    lines.extend("     - " + " + ".join(f"``{name}``" for name in files) for files in COMPOSE_DEPLOYMENT_MODES)
    for name, cells in rows.items():
        lines.append(f"   * - ``{name}``")
        lines.append(f"     - {descriptions[name]}")
        lines.extend(f"     - {cell or COMPOSE_SERVICE_NOT_RUN}" for cell in cells)
    return "\n".join([*lines, "", COMPOSE_SERVICES_END, ""])


def generate_compose_services_rst() -> bool:
    """Obnoví tabulku služeb compose souborů na stránce ``nasazovani.rst``.

    Služby čte ze souborů režimů :data:`COMPOSE_DEPLOYMENT_MODES`, popisy
    z ``docs/compose_services_meta.yaml``. Před zápisem ověří, že každá služba má
    popis, každý popis patří definované službě a stránka obsahuje obě značky bloku.
    Při jakémkoli problému vypíše dotčené názvy, nastaví ``changes_detected`` a stránku
    nepřepíše; běh skončí kódem 1, případně kódem 2 při neplatném souboru
    ``docker-compose*.yml``, který ukončí i generování závislostí. Problémy souborů
    ``git_docker-compose*.yml`` končí kódem 1.

    :return: True, pokud je tabulka aktuální nebo byla přepsána; False při problému.
    :rtype: bool
    """
    global changes_detected

    output_file = docs_dir / COMPOSE_SERVICES_PAGE
    meta_name = f"docs/{COMPOSE_SERVICES_META_FILE}"
    rows, problems = collect_compose_services(project_root)
    descriptions, meta_problems = load_compose_service_descriptions(docs_dir / COMPOSE_SERVICES_META_FILE)
    problems.extend(meta_problems)
    if not meta_problems:
        problems.extend(f"služba {name} nemá popis v {meta_name}" for name in rows if name not in descriptions)
        problems.extend(
            f"popis služby {name} v {meta_name} nepatří žádné definované službě"
            for name in descriptions
            if name not in rows
        )
    content = output_file.read_text(encoding="utf-8") if output_file.exists() else ""
    if COMPOSE_SERVICES_BEGIN not in content or COMPOSE_SERVICES_END not in content:
        problems.append(f"{output_file.name} neobsahuje značky {COMPOSE_SERVICES_BEGIN} a {COMPOSE_SERVICES_END}")

    if problems:
        print("  ✗ Tabulku služeb compose nelze vygenerovat:")
        for problem in problems:
            print(f"      - {problem}")
        changes_detected = True
        return False

    block = build_compose_services_block(rows, descriptions)
    updated = insert_generated_block(content, block, COMPOSE_SERVICES_BEGIN, COMPOSE_SERVICES_END)
    if check_content_changed(updated, output_file):
        output_file.write_text(updated, encoding="utf-8")
        changes_detected = True
        vprint(f"  ✓ Updated {output_file.name} with {len(rows)} compose services")
    else:
        vprint(f"  ⊝ {output_file.name} unchanged")
    return True


def generate_dependency_docs() -> None:
    """Obnoví generované stránky závislostí v ``docs/source/12_zavislosti/``.

    Postupně obnoví stránku Docker image, stránku JavaScript knihoven a inventář
    GitHub Actions. Volá ji plný běh generátoru i volba ``--dependency-docs-only``,
    kterou pre-commit CI spouští před hooky; změněný soubor nastaví
    ``changes_detected``. Pokud některý ``docker-compose*.yml`` soubor nelze načíst
    nebo nemá platnou strukturu ``services`` či hodnoty ``image``, generování
    skončí výjimkou ``SystemExit`` s kódem 2.

    :raises ValueError: Při neplatném odkazu na externí akci ve workflow; inventář se nepřepíše.
    :raises SystemExit: Když některý ``docker-compose*.yml`` soubor nelze načíst nebo nemá platnou strukturu ``services`` či hodnoty ``image``; generování skončí kódem 2.
    """
    global _compose_load_failed
    _compose_load_failed = False
    generate_docker_images_rst()
    if _compose_load_failed:
        print(
            "error: Dokumentaci Docker image nelze spolehlivě vygenerovat kvůli neplatnému nebo nečitelnému compose souboru.",
            file=sys.stderr,
        )
        sys.exit(2)
    generate_js_libraries_rst()
    generate_github_actions_rst()


def main() -> None:
    """Hlavní funkce pro spuštění generátoru dokumentace."""
    parser = argparse.ArgumentParser(description="Generate Sphinx documentation for Django modules in webclient/")
    parser.add_argument("--build", action="store_true", help="Also build the HTML documentation")
    parser.add_argument(
        "--mode", choices=["autodoc", "explicit"], default="explicit", help="Generation mode (default: explicit)"
    )
    parser.add_argument(
        "--module",
        type=str,
        help="Specific module to process (e.g., 'adb', 'core'). If not specified, processes all modules.",
    )
    parser.add_argument(
        "--dependency-docs-only",
        action="store_true",
        help=(
            "Only regenerate the dependency pages in docs/source/12_zavislosti/ "
            "(Docker images, JavaScript libraries, GitHub Actions inventory)."
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Podrobnější výstup (průběh zpracování jednotlivých souborů a modulů).",
    )
    args = parser.parse_args()
    global VERBOSE
    VERBOSE = args.verbose

    if args.dependency_docs_only:
        generate_dependency_docs()
        if changes_detected:
            print("\n⚠ Documentation changes detected!")
            print("The documentation files have been updated.")
            print("Please review and commit these changes.")
            sys.exit(1)
        return

    # Generate RST files
    if not generate_all_modules(mode=args.mode, specific_module=args.module):
        print("\n✗ No documentation files were generated")
        sys.exit(1)

    # Generate RST files for docs/*.py scripts
    generate_docs_scripts_docs(mode=args.mode)

    # Generate RST files for scripts/* files
    generate_project_scripts_docs()

    # Generate URL routing documentation
    generate_url_routing_rst()

    # Generate signals documentation
    generate_signals_rst()

    # Generate permissions documentation
    generate_permissions_rst()

    # Generate management commands documentation
    generate_management_commands_rst()

    # Generate export structure documentation
    generate_export_structure_rst()

    # Tabulka služeb compose v dokumentaci nasazení; mimo --dependency-docs-only, protože
    # nejde o stránku závislostí.
    generate_compose_services_rst()

    # Docker image, JavaScript knihovny a inventář GitHub Actions obnoví i hook.
    generate_dependency_docs()

    # Build documentation if requested
    if args.build:
        if not build_docs():
            sys.exit(1)
    else:
        vprint("\nNext steps:")
        vprint("1. To build the HTML documentation, run:")
        vprint("   source .venv/bin/activate")
        vprint("   cd docs && make html")
        vprint("\n2. Or run this script with --build flag:")
        vprint("   cd docs && source ../.venv/bin/activate && python3 generate_module_docs.py --build")
        vprint("\n3. To view the generated documentation:")
        vprint("   open build/html/04_django_aplikace/04_02_moduly/")

    # Ukončí se s kódem 1, pokud byly detekovány změny.
    if changes_detected:
        print("\n⚠ Documentation changes detected!")
        print("The documentation files have been updated.")
        print("Please review and commit these changes.")
        sys.exit(1)


if __name__ == "__main__":
    main()

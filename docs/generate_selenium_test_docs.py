#!/usr/bin/env python3
"""Generátor dokumentace Selenium testů z Google‑style docstringů.

Pravidla:

- Každá testovací metoda Selenium (funkce začínající na `test_`) musí mít docstring.
- Číslo v názvu metody a první větě docstringu musí označovat stejné kladné celé číslo.
- Docstring musí obsahovat alespoň sekce `Steps:` a `Expected:` (neprázdné).
- Testy se grupují podle Django appky (adresář před `/tests/`) a řadí podle čísla testu.
- Výstup do RST:

  (A) Přehledová tabulka s odkazy na jednotlivé testy (bez sloupce „popis“ – popis je v tooltipu),
  (B) detailní textová dokumentace ke každému testu.

Přehledová tabulka:

- Test č.
- Modul
- Uživ. role (pokud je rolí více, každá se vypíše na vlastní řádek)
- Název (odkaz; krátký popis se zobrazí po najetí myší)

Doporučený formát docstringu (Google‑style)::

    def test_001_neco(self):
        \"\"\"Test 001 Krátký název scénáře.

        Krátký popis (volitelné) – text mezi názvem a první sekcí se používá jako tooltip v přehledu.

        Role:
            Archeolog, Archivář

        Preconditions:
            - Uživatel je přihlášen.

        TestData:
            - Libovolná data, která pomůžou test reprodukovat.

        Steps:
            1. Udělej toto
            2. Udělej tamto

        Expected:
            - Něco se stane

        Notes:
            - Volitelné poznámky
        \"\"\"

"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import textwrap
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webclient"))
from selenium_test_catalog import (  # noqa: E402
    DEFAULT_TESTS,
    TEST_NUMBER_PATTERN,
    iter_test_methods,
    method_test_number,
    module_source,
)

START_MARKER = ".. AUTO-GENERATED-SELENIUM-TESTS-START"
END_MARKER = ".. AUTO-GENERATED-SELENIUM-TESTS-END"

RE_SECTION = re.compile(r"^(?P<name>[A-Za-z][A-Za-z0-9_ ]*):\s*$")
RE_SUMMARY_PREFIX = re.compile(rf"^Test\s+({TEST_NUMBER_PATTERN})\b\s*(.*)$")

SECTION_MAP = {
    "role": "Uživatelská role",
    "preconditions": "Předpoklady",
    "steps": "Uživatelské kroky",
    "expected": "Očekávané výsledky",
    "notes": "Poznámky",
    "testdata": "Testovací data",
    "data": "Testovací data",
}

REQUIRED_SECTIONS = ("steps", "expected")

IGNORED_DIRS = frozenset((".git", ".venv", "venv", "site-packages", "node_modules", "__pycache__"))


@dataclass(frozen=True)
class TestDoc:
    """Třída `TestDoc` v modulu `docs.generate_selenium_test_docs`.

    Zapouzdřuje související data a chování v rámci dané části aplikace.
    """

    app: str
    test_no: Optional[int]
    summary: str
    description: str
    sections: Dict[str, str]
    impl_path: str
    anchor: str


def _repo_root_from_script() -> Path:
    """Vrátí kořen repozitáře odvozený z umístění tohoto skriptu.

    Předpoklad: skript leží v `<repo>/docs/...`, takže kořen je o dvě úrovně výš.

        :return: Vrací hodnotu typu ``Path`` (vybranou hodnotu z kolekce).
    """
    return Path(__file__).resolve().parents[1]


def _is_ignored_path(p: Path) -> bool:
    """Vrátí True, pokud cesta patří do adresářů, které při hledání ignorujeme.

    Typicky `.git`, virtuální prostředí, cache, node_modules apod.

        :param p: Parametr ``p`` předává se do volání ``set()``, pracuje se s atributy ``parts``.
        :return: Vrací hodnotu typu ``bool`` (výsledek volání ``any()``).
    """
    parts = set(p.parts)
    return any(x in parts for x in IGNORED_DIRS)


def _find_rst_file(root: Path) -> Path:
    """Najde cílový RST soubor `selenium_testy.rst`.

    Nejdřív zkusí preferovanou cestu (docs/source/09_testovani/selenium_testy.rst),
    potom prohledá repozitář. Když soubor nenajde, vyhodí `FileNotFoundError`.

        :param root: Parametr ``root`` pracuje se s atributy ``rglob``.
        :return: Vrací hodnotu typu ``Path``; podle větve může jít o: proměnná ``path``, proměnná ``c``.
        :raises FileNotFoundError: Vyvolá se s textem "Nenalezen soubor selenium_testy.rst (zkontroluj umístění v repozitáři).".
    """
    path = root / "docs" / "source" / "09_testovani" / "selenium_testy.rst"
    if path.exists():
        return path
    for c in root.rglob("selenium_testy.rst"):
        if not _is_ignored_path(c):
            return c
    raise FileNotFoundError("Nenalezen soubor selenium_testy.rst (zkontroluj umístění v repozitáři).")


def _iter_test_files(root: Path) -> List[Path]:
    """Ověří soubory Selenium testů vůči sdílenému seznamu DEV.

    Git vyhledá sledované soubory v adresářích ``tests`` pod ``webclient/``.
    V exportu bez Gitu se soubory vyhledají přímo ve zdrojovém stromu.

    :param root: Kořen repozitáře.
    :return: Seřazené cesty k modulům ze seznamu DEV.
    :raises ValueError: Pokud soubor ze seznamu chybí nebo nalezený soubor není v seznamu.
    """
    source_root = root / "webclient"
    listed = sorted(module_source(source_root, module) for module in DEFAULT_TESTS)
    discovered = _git_tracked_test_files(source_root)
    if discovered is None:
        discovered = _walk_test_files(source_root)
    errors = [
        f"{path.relative_to(root).as_posix()}: chybí v seznamu Selenium modulů pro DEV."
        for path in sorted(set(discovered).difference(listed))
    ]
    errors.extend(
        f"{path.relative_to(root).as_posix()}: zdroj modulu ze seznamu Selenium testů pro DEV chybí."
        for path in listed
        if not path.is_file()
    )
    if errors:
        raise ValueError("\n".join(errors))
    return listed


def _git_tracked_test_files(root: Path) -> Optional[List[Path]]:
    """Vrátí sledované soubory `test_selenium*.py` v adresářích `tests` přes git.

    Když git není dostupný nebo `root` není git repozitář, vrátí `None`
    (volající pak použije fallback přes procházení stromu).

        :param root: Parametr ``root`` předává se do volání ``subprocess.run()``.
        :return: Vrací seznam cest, nebo `None`, pokud git nelze použít.
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "**/test_selenium*.py", "test_selenium*.py"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    files: List[Path] = []
    for line in proc.stdout.split("\0"):
        line = line.strip()
        if not line:
            continue
        p = Path(line)
        if "tests" not in p.parts[:-1]:
            continue
        files.append(root / p)
    return files


def _walk_test_files(root: Path) -> List[Path]:
    """Fallback hledání `test_selenium*.py` přes rekurzivní procházení (`rglob`).

    Ignoruje typické „šumové“ adresáře (venv, node_modules, …).

        :param root: Parametr ``root`` pracuje se s atributy ``rglob``.
        :return: Vrací hodnotu typu ``List[Path]`` (seznam nalezených cest).
    """
    files: List[Path] = []
    for p in root.rglob("test_selenium*.py"):
        if _is_ignored_path(p):
            continue
        if "tests" not in p.relative_to(root).parts[:-1]:
            continue
        files.append(p)
    return files


def _get_app_name(file_path: Path) -> str:
    """Určí název Django appky podle cesty k souboru.

    Jako appku bere adresář bezprostředně před segmentem `tests`.

        :param file_path: Parametr ``file_path`` předává se do volání ``list()``, pracuje se s atributy ``parts``.
        :return: Vrací hodnotu typu ``str``; podle větve může jít o: str, vybranou hodnotu z kolekce.
    """
    parts = list(file_path.parts)
    if "tests" not in parts:
        return "Unknown"
    idx = len(parts) - 1 - parts[::-1].index("tests")
    if idx == 0:
        return "Unknown"
    return parts[idx - 1]


def _module_dotted(root: Path, file_path: Path) -> str:
    """Převede cestu k Python souboru na tečkovaný importní název modulu.

    Např. `webclient/ez/tests/test_selenium.py` -> `webclient.ez.tests.test_selenium`.

        :param root: Parametr ``root`` předává se do volání ``relative_to()``.
        :param file_path: Parametr ``file_path`` pracuje se s atributy ``relative_to``.
        :return: Vrací hodnotu typu ``str`` (výsledek volání ``join()``).
    """
    rel = file_path.relative_to(root).with_suffix("")
    return ".".join(rel.parts)


def _split_summary_and_rest(doc: str) -> Tuple[str, str]:
    """Rozdělí docstring na první řádek (summary) a zbytek.

    - Summary = první neprázdný řádek docstringu.
    - Rest = zbytek textu (bez počátečních/prázdných okrajů).

        :param doc: Parametr ``doc`` předává se do volání ``dedent()``.
        :return: Vrací hodnotu typu ``Tuple[str, str]`` (n-tici).
    """
    cleaned = textwrap.dedent(doc).strip("\n")
    lines = cleaned.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return "Bez názvu", ""
    summary = lines[0].strip()
    rest = "\n".join(lines[1:]).strip("\n")
    return summary, rest


def _parse_description_and_sections(rest: str) -> Tuple[str, Dict[str, str]]:
    """Parsuje zbytek docstringu na „popis“ a sekce.

    Popis je volný text mezi summary a první hlavičkou sekce (např. `Role:`).
    Sekce jsou ve tvaru „NázevSekce:“ na samostatném řádku a obsah je odsazený.

    Vrací dvojici `(description, sections)` kde `sections` mapuje normalizovaný klíč
    (`steps`, `expected`, `role`, …) na text obsahu sekce.

        :param rest: Parametr ``rest`` pracuje se s atributy ``strip``, ``splitlines``, ovlivňuje větvení podmínek.
        :return: Vrací hodnotu typu ``Tuple[str, Dict[str, str]]`` (n-tici).
    """
    if not rest.strip():
        return "", {}

    lines = rest.splitlines()
    desc_lines: List[str] = []
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    seen_any_section = False

    def normalize(name_raw: str) -> str:
        """Normalizuje název sekce z docstringu na interní klíč (např. Steps -> steps).

        :param name_raw: Parametr ``name_raw`` pracuje se s atributy ``lower``.
        :return: Vrací hodnotu typu ``str``; podle větve může jít o: str, proměnná ``name_norm``.
        """
        name_norm = name_raw.lower().replace(" ", "").replace("_", "")
        if name_norm in ("precondition",):
            return "preconditions"
        if name_norm in ("expectation", "expectedresults"):
            return "expected"
        if name_norm in ("step",):
            return "steps"
        return name_norm

    def strip_blank_edges(buf: List[str]) -> List[str]:
        """Ořízne prázdné řádky na začátku a na konci seznamu řádků.

        :param buf: Parametr ``buf`` pracuje se s atributy ``pop``, vstupuje do návratové hodnoty.
        :return: Vrací hodnotu typu ``List[str]`` (proměnná ``buf``).
        """
        while buf and not buf[0].strip():
            buf.pop(0)
        while buf and not buf[-1].strip():
            buf.pop()
        return buf

    for line in lines:
        m = RE_SECTION.match(line.strip())
        if m:
            seen_any_section = True
            current = normalize(m.group("name").strip())
            sections.setdefault(current, [])
            continue

        if not seen_any_section:
            desc_lines.append(line)
            continue

        if current is None:
            continue

        sections[current].append(line)

    description = textwrap.dedent("\n".join(desc_lines)).strip()
    out_sections: Dict[str, str] = {}
    for k, buf in sections.items():
        buf = strip_blank_edges(buf)
        if not buf:
            out_sections[k] = ""
            continue
        out_sections[k] = textwrap.dedent("\n".join(buf)).rstrip() + "\n"

    return description, out_sections


def _summary_title_or_error(summary: str, test_no: Optional[int], origin: str) -> str:
    """Vrátí název scénáře bez úvodního ``Test <číslo>``.

    Ověří, že číslo v první větě docstringu odpovídá číslu metody.

        :param summary: Parametr ``summary`` předává se do volání ``match()``.
        :param test_no: Parametr ``test_no`` předává se do volání ``ValueError()``, ovlivňuje větvení podmínek.
        :param origin: Parametr ``origin`` předává se do volání ``ValueError()``.
        :return: Vrací hodnotu typu ``str`` (proměnná ``rest``).
        :raises ValueError: Vyvolá se při splnění podmínky ``not m``; nebo při splnění podmínky ``not rest``.
    """
    m = RE_SUMMARY_PREFIX.match((summary or "").strip())
    if not m:
        raise ValueError(f"{origin}: summary musí začínat 'Test <číslo> ...' (např. 'Test 024 ...').")

    summary_no = int(m.group(1))
    rest = (m.group(2) or "").strip()

    if not rest:
        raise ValueError(f"{origin}: po 'Test {summary_no:03d}' musí následovat název scénáře.")

    if test_no is not None and summary_no != test_no:
        raise ValueError(
            f"{origin}: číslo v summary (Test {summary_no:03d}) nesouhlasí s číslem testu ({test_no:03d})."
        )

    return rest


def _validate_unique_test_numbers(all_docs: List[TestDoc]) -> List[str]:
    """Vrátí seznam chyb, pokud se stejné číslo testu vyskytuje vícekrát.

    Testy bez čísla (test_no is None) ignoruje.

        :param all_docs: Parametr ``all_docs`` slouží jako vstup pro logiku funkce ``_validate_unique_test_numbers``.
        :return: Vrací hodnotu typu ``List[str]`` (proměnná ``errs``).
    """
    by_no: Dict[int, List[TestDoc]] = defaultdict(list)
    for t in all_docs:
        if t.test_no is None:
            continue
        by_no[t.test_no].append(t)

    errs: List[str] = []
    for no, items in sorted(by_no.items()):
        if len(items) <= 1:
            continue
        # vyjmenuj konfliktní testy
        locations = ", ".join(f"{x.app}:{x.impl_path}" for x in items)
        errs.append(f"Duplicita čísla testu {no:03d}: {locations}")
    return errs


def _validate(
    origin: str, summary: str, sections: Dict[str, str], has_docstring: bool, test_no: Optional[int]
) -> List[str]:
    """Zkontroluje, že test splňuje povinná pravidla dokumentace.

    Kontroluje:
    - existenci docstringu,
    - existenci summary,
    - kladné číslo v názvu metody a jeho shodu s číslem v summary,
    - povinné sekce `Steps:` a `Expected:`.

    Vrací seznam chybových hlášek.

        :param origin: Parametr ``origin`` předává se do volání ``append()``, ``_summary_title_or_error()``.
        :param summary: Parametr ``summary`` předává se do volání ``_summary_title_or_error()``, pracuje se s atributy ``strip``, ovlivňuje větvení podmínek.
        :param sections: Parametr ``sections`` ovlivňuje větvení podmínek.
        :param has_docstring: Parametr ``has_docstring`` ovlivňuje větvení podmínek.
        :param test_no: Parametr ``test_no`` předává se do volání ``_summary_title_or_error()``.
        :return: Vrací hodnotu typu ``List[str]`` (proměnná ``errs``).
    """
    errs: List[str] = []
    if test_no is None:
        errs.append(f"{origin}: název metody musí mít tvar 'test_<kladné číslo>_...'.")
    if not has_docstring:
        errs.append(f"{origin}: test nemá dokumentaci (docstring).")
        return errs
    if not summary.strip():
        errs.append(f"{origin}: chybí summary (1. řádek docstringu).")
    try:
        _summary_title_or_error(summary, test_no, origin)
    except ValueError as e:
        errs.append(str(e))
    for req in REQUIRED_SECTIONS:
        if req not in sections or not sections[req].strip():
            errs.append(f"{origin}: chybí povinná sekce '{req.capitalize()}:' nebo je prázdná.")
    return errs


def _rst_title(text: str, underline: str) -> str:
    """Vytvoří reST nadpis (text + podtržení).

    Parametr `underline` je znak použítý jako podtržení (např. '-', '~', '^').

        :param text: Parametr ``text`` předává se do volání ``len()``, vstupuje do návratové hodnoty.
        :param underline: Parametr ``underline`` vstupuje do návratové hodnoty.
        :return: Vrací hodnotu typu ``str`` (hodnotu podle větve zpracování).
    """
    return f"{text}\n{underline * len(text)}\n"


def _app_heading(app: str) -> str:
    """Vytvoří nadpis pro sekci jedné Django appky v RST.

    :param app: Parametr ``app`` předává se do volání ``_rst_title()``, pracuje se s atributy ``replace``, vstupuje do návratové hodnoty.
    :return: Vrací hodnotu typu ``str`` (výsledek volání ``_rst_title()``).
    """
    return _rst_title(app.replace("_", " ").title(), "-")


def _test_anchor(app: str, test_no: Optional[int], fallback_name: str) -> str:
    """Vytvoří stabilní RST kotvu (anchor) pro daný test.

    Kotva se skládá z appky, čísla testu a „bezpečné“ části názvu.

        :param app: Parametr ``app`` předává se do volání ``sub()``, pracuje se s atributy ``lower``.
        :param test_no: Parametr ``test_no`` slouží jako vstup pro logiku funkce ``_test_anchor``.
        :param fallback_name: Parametr ``fallback_name`` předává se do volání ``sub()``, pracuje se s atributy ``lower``.
        :return: Vrací hodnotu typu ``str`` (výsledek volání ``rstrip()``).
    """
    no = f"{test_no:03d}" if test_no is not None else "na"
    safe_app = re.sub(r"[^a-z0-9]+", "-", app.lower()).strip("-")
    safe_fb = re.sub(r"[^a-z0-9]+", "-", fallback_name.lower()).strip("-")
    return f"selenium-test-{safe_app}-{no}-{safe_fb}"[:80].rstrip("-")


def _first_nonempty_line(s: str) -> str:
    """Vrátí první neprázdný řádek ze zadaného textu (ořezaný).

    :param s: Parametr ``s`` slouží jako vstup pro logiku funkce ``_first_nonempty_line``.
    :return: Vrací hodnotu typu ``str``; podle větve může jít o: výsledek volání ``strip()``, str.
    """
    for line in (s or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _role_short(sections: Dict[str, str]) -> str:
    """Vrátí krátký text role (první neprázdný řádek ze sekce Role).

    :param sections: Parametr ``sections`` předává se do volání ``_first_nonempty_line()``, pracuje se s atributy ``get``, vstupuje do návratové hodnoty.
    :return: Vrací hodnotu typu ``str`` (výsledek volání ``_first_nonempty_line()``).
    """
    return _first_nonempty_line(sections.get("role", ""))


def _popis_short(description: str) -> str:
    """Vrátí krátký popis (první neprázdný řádek) z description.

    Používá se pro tooltip v přehledové tabulce; delší text zkrátí.

        :param description: Parametr ``description`` předává se do volání ``_first_nonempty_line()``.
        :return: Vrací hodnotu typu ``str``; podle větve může jít o: hodnotu podle větve zpracování, proměnná ``line``.
    """
    line = _first_nonempty_line(description)
    if len(line) > 120:
        return line[:117] + "..."
    return line


def _render_detail_for_test(t: TestDoc) -> str:
    """Vygeneruje detailní (textovou) dokumentaci pro jeden test do RST.

    Výstup obsahuje:
    - kotvu (anchor),
    - nadpis testu,
    - volitelný popis,
    - sekce (Role/Preconditions/TestData/Steps/Expected/Notes),
    - a nakonec „Stav testu“ s cestou na implementaci.

        :param t: Parametr ``t`` předává se do volání ``append()``, ``_rst_title()``, pracuje se s atributy ``anchor``, ``summary``, ovlivňuje větvení podmínek.
        :return: Vrací hodnotu typu ``str`` (výsledek volání ``join()``).
    """
    out: List[str] = []
    out.append(f".. _{t.anchor}:\n\n")
    out.append(_rst_title(t.summary, "~"))
    out.append("\n")

    if t.description.strip():
        out.append(t.description.rstrip() + "\n\n")

    def render_section(key: str) -> None:
        """Vloží do výstupu jednu sekci detailní dokumentace (pokud má obsah).

        :param key: Parametr ``key`` předává se do volání ``get()``, ``append()``.
        """
        content = t.sections.get(key, "").rstrip()
        if not content:
            return
        out.append(_rst_title(SECTION_MAP[key], "^"))
        out.append("\n")
        out.append(content + "\n\n")

    if t.sections.get("role", "").strip():
        render_section("role")
    if t.sections.get("preconditions", "").strip():
        render_section("preconditions")
    if t.sections.get("testdata", "").strip():
        render_section("testdata")
    if t.sections.get("data", "").strip():
        render_section("data")

    render_section("steps")
    render_section("expected")

    if t.sections.get("notes", "").strip():
        render_section("notes")

    out.append(_rst_title("Stav testu", "^"))
    out.append("\n")
    out.append("Implementován v\n")
    out.append(f"``{t.impl_path}``.\n\n")
    return "".join(out)


def _render_summary_table(all_docs: List[TestDoc]) -> str:
    """Vygeneruje přehledovou tabulku testů do RST.

    Tabulka je řazená podle čísla testu. Sloupec „Název“ je odkaz na detail testu
    a krátký popis se zobrazuje jako HTML tooltip při najetí myší.

    Pozn.: funkce používá `.. raw:: html`, protože cílíme pouze na HTML výstup.

        :param all_docs: Parametr ``all_docs`` předává se do volání ``sorted()``.
        :return: Vrací hodnotu typu ``str`` (hodnotu podle větve zpracování).
    """
    out: List[str] = []
    out.append(_rst_title("Přehled testů", "-"))
    out.append("\n")
    out.append(".. list-table::\n")
    out.append("   :widths: 5 9 12 24\n")
    out.append("   :header-rows: 1\n\n")
    out.append("   * - Test č.\n")
    out.append("     - Modul\n")
    out.append("     - Uživ. role\n")
    out.append("     - Název\n\n")

    RE_TITLE_PREFIX = re.compile(
        r"^(?:test|scenar|scénář)\s*[_\-]?\s*\d+\s*",
        re.IGNORECASE,
    )

    def _clean_title_for_table(title: str) -> str:
        """Odstraní prefixy typu 'Test 024', 'Scenar_24' z názvu pro zobrazení v tabulce.

        :param title: Parametr ``title`` předává se do volání ``sub()``, vstupuje do návratové hodnoty.
        :return: Vrací hodnotu typu ``str`` (výsledek volání ``strip()``).
        """
        return RE_TITLE_PREFIX.sub("", title).strip()

    def sort_key(t: TestDoc):
        """Klíč řazení: testy bez čísla až na konec, jinak podle čísla testu.

        :param t: Parametr ``t`` pracuje se s atributy ``test_no``, vstupuje do návratové hodnoty.
        :return: Vrací n-tici.
        """
        return (t.test_no is None, t.test_no if t.test_no is not None else 999999)

    def _role_lines(sections: Dict[str, str]) -> List[str]:
        """Rozdělí sekci Role na seznam rolí.

        Podporuje více rolí oddělených čárkami i po řádcích. Odstraní odrážky a duplicity.

            :param sections: Parametr ``sections`` pracuje se s atributy ``get``.
            :return: Vrací hodnotu typu ``List[str]``; podle větve může jít o: seznam, proměnná ``out``.
        """
        raw = (sections.get("role", "") or "").strip()
        if not raw:
            return []
        items = []
        for line in raw.splitlines():
            line = line.strip().lstrip("-• ").strip()
            if not line:
                continue
            items.extend([p.strip() for p in re.split(r"\s*,\s*", line) if p.strip()])
        # dedupe
        seen, out = set(), []
        for it in items:
            if it not in seen:
                seen.add(it)
                out.append(it)
        return out

    def _escape_html_attr(s: str) -> str:
        """Escapuje text pro použití v HTML atributu (např. title=...).

        :param s: Parametr ``s`` vstupuje do návratové hodnoty.
        :return: Vrací hodnotu typu ``str`` (výsledek volání ``replace()``).
        """
        return (s or "").replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")

    def _html_link_with_tooltip(anchor: str, label: str, tooltip: str) -> str:
        """Vygeneruje reST blok `raw:: html` s odkazem a tooltipem (title).

        Vrací text, který je potřeba správně odsadit do buňky list-table.

            :param anchor: Parametr ``anchor`` vstupuje do návratové hodnoty.
            :param label: Parametr ``label`` předává se do volání ``_escape_html_attr()``, vstupuje do návratové hodnoty.
            :param tooltip: Parametr ``tooltip`` předává se do volání ``_escape_html_attr()``, vstupuje do návratové hodnoty.
            :return: Vrací hodnotu typu ``str`` (hodnotu podle větve zpracování).
        """
        tooltip = _escape_html_attr(tooltip)
        label = _escape_html_attr(label)
        # raw html blok musí být odsazený tak, aby byl "uvnitř" buňky list-table
        return ".. raw:: html\n\n" f'   <a class="reference internal" href="#{anchor}" title="{tooltip}">{label}</a>\n'

    for t in sorted(all_docs, key=sort_key):
        scenar = f"{t.test_no:03d}" if t.test_no is not None else ""
        role_items = _role_lines(t.sections)

        clean_title = _clean_title_for_table(t.summary)
        tooltip = _popis_short(t.description)
        name_cell = _html_link_with_tooltip(t.anchor, clean_title, tooltip)
        out.append(f"   * - {scenar}\n")
        out.append(f"     - {t.app}\n")
        if role_items:
            out.append("     - | " + role_items[0] + "\n")
            for r in role_items[1:]:
                out.append("       | " + r + "\n")
        else:
            out.append("     - \n")
        out.append("     -\n")
        for line in name_cell.splitlines(True):
            out.append("       " + line)
        out.append("\n")

    return "".join(out).rstrip() + "\n"


def _render(all_docs: List[TestDoc]) -> str:
    """Sestaví celé tělo autogenerované části: přehled + detailní sekce podle appky.

    :param all_docs: Parametr ``all_docs`` slouží jako vstup pro logiku funkce ``_render``.
    :return: Vrací hodnotu typu ``str`` (hodnotu podle větve zpracování).
    """
    by_app: Dict[str, List[TestDoc]] = {}
    for d in all_docs:
        by_app.setdefault(d.app, []).append(d)

    def sort_key(t: TestDoc):
        """Funkce `sort_key` v modulu `docs.generate_selenium_test_docs`.

        Zajišťuje dílčí aplikační logiku pro tento modul.

        :param t: Hodnota předaná callbacku pro převod nebo formátování.
        :return: Výsledek odpovídající logice volání této funkce.
        """
        return (t.test_no is None, t.test_no if t.test_no is not None else 999999, t.summary.lower())

    ordered_for_table: List[TestDoc] = []
    for app in sorted(by_app.keys(), key=lambda s: s.lower()):
        ordered_for_table.extend(sorted(by_app[app], key=sort_key))

    out: List[str] = []
    out.append(_render_summary_table(ordered_for_table))
    out.append("\n")

    for app in sorted(by_app.keys(), key=lambda s: s.lower()):
        tests = sorted(by_app[app], key=sort_key)
        out.append(_app_heading(app))
        out.append("\n")
        for t in tests:
            out.append(_render_detail_for_test(t))
            out.append("\n")

    return "".join(out).rstrip() + "\n"


def _replace_autoblock(original: str, generated: str) -> str:
    """Nahradí autogenerovaný blok mezi START/END markerem v `selenium_testy.rst`.

    Pokud značky chybí, vyhodí `RuntimeError`.

        :param original: Parametr ``original`` pracuje se s atributy ``split``, ovlivňuje větvení podmínek.
        :param generated: Parametr ``generated`` pracuje se s atributy ``rstrip``.
        :return: Vrací hodnotu typu ``str`` (hodnotu podle větve zpracování).
        :raises RuntimeError: Vyvolá se při splnění podmínky ``START_MARKER not in original or END_MARKER not in original``.
    """
    if START_MARKER not in original or END_MARKER not in original:
        raise RuntimeError(
            f"V selenium_testy.rst chybí značky:\n{START_MARKER}\n{END_MARKER}\n"
            "Přidej je kolem autogenerované části."
        )

    pre, rest = original.split(START_MARKER, 1)
    _, post = rest.split(END_MARKER, 1)

    block = (
        f"{START_MARKER}\n\n"
        ".. (tuto část generuje pre-commit, neupravovat ručně)\n\n"
        f"{generated.rstrip()}\n\n"
        f"{END_MARKER}\n"
    )

    return pre.rstrip() + "\n\n" + block + "\n" + post.lstrip()


def main() -> int:
    """Hlavní vstup skriptu.

    - najde test soubory,
    - vyparsuje docstringy,
    - provede validace (včetně jedinečnosti čísel testů),
    - vygeneruje RST a případně přepíše autogenerovanou část.

    Návratové kódy:
    - 0: vše OK a bez změn,
    - 1: chyba validace nebo došlo k přegenerování souboru (je třeba `git add`),
    - 2: prázdný seznam modulů Selenium testů (defenzivní stav).

    :return: Návratový kód procesu generování dokumentace selenium testů.
    """
    root = _repo_root_from_script()
    rst_file = _find_rst_file(root)
    try:
        test_files = _iter_test_files(root)
    except ValueError as exc:
        print(f"✗ Selenium dokumentace: {exc}")
        return 1

    if not test_files:
        print("✗ Seznam modulů Selenium testů je prázdný.")
        return 2

    all_docs: List[TestDoc] = []
    all_errors: List[str] = []

    for f in test_files:
        app = _get_app_name(f)
        module = _module_dotted(root, f)

        for class_name, method in iter_test_methods(f):
            origin = f"{f}:{class_name}.{method.name}"
            raw_doc = ast.get_docstring(method)
            has_doc = raw_doc is not None and raw_doc.strip() != ""

            summary = ""
            description = ""
            sections: Dict[str, str] = {}

            if has_doc:
                summary, rest = _split_summary_and_rest(raw_doc or "")
                description, sections = _parse_description_and_sections(rest)

            test_no = method_test_number(method.name)
            all_errors.extend(_validate(origin, summary, sections, has_doc, test_no))
            if not has_doc:
                continue

            impl = f"{module}.{class_name}.{method.name}"
            anchor = _test_anchor(app, test_no, summary or method.name)

            all_docs.append(
                TestDoc(
                    app=app,
                    test_no=test_no,
                    summary=summary,
                    description=description,
                    sections=sections,
                    impl_path=impl,
                    anchor=anchor,
                )
            )
    all_errors.extend(_validate_unique_test_numbers(all_docs))

    if all_errors:
        print("✗ Selenium dokumentace: nalezeny problémy:\n")
        for e in all_errors:
            print(f" - {e}")
        print("\nOprav docstringy (povinné sekce: Steps, Expected) a zkus commit znovu.")
        return 1

    generated = _render(all_docs)
    original = rst_file.read_text(encoding="utf-8")
    updated = _replace_autoblock(original, generated)

    if updated != original:
        rst_file.write_text(updated, encoding="utf-8")
        print(f"⚠ Aktualizováno: {rst_file}. Přidej změny do commitu (git add) a commit spusť znovu.")
        return 1

    print("✓ Selenium test docs OK (bez změn).")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())

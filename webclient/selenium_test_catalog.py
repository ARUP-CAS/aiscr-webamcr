"""Sdílený seznam Selenium testů pro DEV a jejich dokumentaci."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

# Testy v těchto modulech zapisují řádky pro opakování neúspěšných testů.
DEFAULT_TESTS = (
    "core.tests.test_selenium",
    "core.tests.test_selenium_distribuce",
    "projekt.tests.test_selenium",
    "dokument.tests.test_selenium",
    "lokalita.tests.test_selenium",
    "arch_z.tests.test_selenium",
    "pas.tests.test_selenium",
    "oznameni.tests.test_selenium",
    "ez.tests.test_selenium",
    "uzivatel.tests.test_selenium",
    "heslar.tests.test_selenium",
)
TEST_NUMBER_PATTERN = r"0*[1-9][0-9]*"
TEST_METHOD_PATTERN = re.compile(rf"^test_({TEST_NUMBER_PATTERN})_")


def module_source(root: Path, module: str) -> Path:
    """Převede název modulu na cestu ke zdrojovému souboru.

    :param root: Kořen Django aplikace.
    :param module: Tečkovaný název testovacího modulu.
    :return: Cesta k souboru modulu.
    """
    return root.joinpath(*module.split(".")).with_suffix(".py")


def iter_test_methods(source: Path) -> Iterator[tuple[str, ast.FunctionDef]]:
    """Najde metody testů deklarované ve třídách na úrovni modulu.

    :param source: Cesta k Python souboru se Selenium testy.
    :return: Názvy tříd a AST uzly jejich testovacích metod.
    """
    tree = ast.parse(source.read_bytes(), filename=str(source))
    for test_class in tree.body:
        if not isinstance(test_class, ast.ClassDef):
            continue
        for method in test_class.body:
            if isinstance(method, ast.FunctionDef) and method.name.startswith("test_"):
                yield test_class.name, method


def method_test_number(name: str) -> int | None:
    """Přečte kladné číslo z názvu testovací metody.

    :param name: Název metody ve tvaru ``test_<číslo>_...``.
    :return: Číslo bez úvodních nul nebo ``None`` při neplatném názvu.
    """
    match = TEST_METHOD_PATTERN.match(name)
    return int(match[1]) if match else None

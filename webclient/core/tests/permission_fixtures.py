"""Sdílené vstupy testů matice oprávnění: verzovaný CSV soubor a sestavený importní list XLSX."""

import io

from core.permission_validation import POLICY_SOURCE
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

# Hlavička je záměrně vypsaná doslova, ne odvozená z konstant produkčního kódu,
# aby testy nezávisle ověřovaly očekávaný formát importního listu.
POLICY_XLSX_HEADER_ROWS = (
    (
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
    ),
    ("app", "URL", "action", "A", *list("BCDE") * 4),
)


def policy_source_upload():
    """Vrátí nový nahraný soubor s obsahem verzované matice.

    :return: Soubor CSV připravený pro načtení validací nebo importem.
    """
    return SimpleUploadedFile(POLICY_SOURCE.name, POLICY_SOURCE.read_bytes())


def policy_workbook(rows, name="policy.xlsx", invalid_header=False):
    """Sestaví list ``URLs`` s platnou dvouřádkovou hlavičkou a zadanými datovými řádky.

    :param rows: Datové řádky ve stejném pořadí sloupců jako ``POLICY_COLUMNS``.
    :param name: Název vráceného souboru.
    :param invalid_header: Zda nahradit kategorii ``Základní`` v prvním řádku hlavičky neplatnou hodnotou.
    :return: Soubor XLSX připravený pro načtení validací nebo importem.
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "URLs"
    for header in POLICY_XLSX_HEADER_ROWS:
        sheet.append(list(header))
    if invalid_header:
        sheet.cell(1, 4, "wrong-header")
    for row in rows:
        sheet.append(list(row))
    output = io.BytesIO()
    workbook.save(output)
    return SimpleUploadedFile(name, output.getvalue())

"""
Pravidla pro názvy alternativních distribucí a paradat souborů (issue #3527).

Název distribuce je zároveň cestou kontejneru ve Fedoře (``…/file/{uuid}/{distribuce}``),
takže musí projít stejnou kontrolou na obou vrstvách: při validaci importního CSV
(``core.import_data_mappers``) i těsně před zápisem do repozitáře
(``core.repository_connector``). Aby se obě vrstvy nemohly rozejít, žijí pravidla zde —
odděleně od ``core.constants``, kam patří jen konstanty bez logiky.
"""

import re
from typing import Final

# Vyhrazené názvy distribucí — vyhrazený je vždy i celý podstrom pod nimi. ``paradata`` chrání
# kontejner paradat, ``orig`` původní obsah souboru a ``thumb/page`` stránkové náhledy
# souborového API; samotné ``thumb`` a ``thumb-large`` vyhrazené nejsou a upravovat je lze.
RESERVED_DISTRIBUTION_PREFIXES: Final = frozenset({"orig", "paradata", "thumb/page"})
# Název kontejneru s původním obsahem souboru; výchozí volba při stahování.
ORIGINAL_DISTRIBUTION_NAME: Final = "orig"
# Containers created with the file itself, not by a distribution import; excluded from the distribution
# list and the child walk. Thumbnails still get DIST01/DIST11 history like other distributions.
IMPLICIT_DISTRIBUTION_NAMES: Final = frozenset({"orig", "thumb", "thumb-large"})
# Segmenty, které by dovolily opustit kontejner souboru nebo vytvořit prázdný segment cesty.
UNSAFE_DISTRIBUTION_SEGMENTS: Final = frozenset({"", ".", ".."})
# Characters allowed in one segment; anything URL-significant (e.g. %2e%2e, ?, #) would change the Fedora path.
SAFE_DISTRIBUTION_SEGMENT: Final = re.compile(r"[A-Za-z0-9._-]+")


def normalize_distribution_name(name: str) -> str:
    """Sjednotí zápis názvu distribuce – odstraní bílé znaky a okrajová lomítka.

    Jediné místo, kde se název distribuce normalizuje; volají ho jak validace importu,
    tak connector, aby obě vrstvy pracovaly se stejnou hodnotou.

    :param name: Název distribuce z importu (např. ``" /ocr/alto-xml/ "``).
    :return: Normalizovaný název, případně prázdný řetězec.
    """
    return (name or "").strip().strip("/")


def is_reserved_distribution_name(name: str) -> bool:
    """Ověří, zda je název distribuce vyhrazený a nesmí být použit pro alternativní distribuci.

    Vyhrazený je jak samotný název, tak cokoli pod ním: ``paradata/alto-xml`` by zapsalo
    do kontejneru paradat mimo ``ParadataMapper`` a ``orig/x`` pod binární obsah souboru,
    kde by zápis stejně selhal až ve Fedoře.

    :param name: Název distribuce z importu (např. ``ocr/alto-xml``).
    :return: ``True``, pokud je název vyhrazený, jinak ``False``.
    """
    normalized = normalize_distribution_name(name)
    return any(
        normalized == reserved or normalized.startswith(reserved + "/") for reserved in RESERVED_DISTRIBUTION_PREFIXES
    )


def has_unsafe_distribution_segments(name: str) -> bool:
    """Ověří, zda název distribuce obsahuje segment, který by vedl mimo kontejner souboru.

    Zachytí prázdné segmenty (``ocr//alto``), průchod adresáři (``ocr/../orig``) i segmenty se
    znaky mimo ``A-Z``, ``a-z``, ``0-9``, ``.``, ``_`` a ``-``. Název se do URL Fedory vkládá
    bez kódování, takže např. ``%2e%2e`` by mohlo být dekódováno na ``..`` a ``?`` nebo ``#``
    by cestu zkrátily. Validace importu i connector používají tuto funkci, aby CSV neprošlo
    validací jen proto, že by chybu zachytil až zápis do Fedory.

    :param name: Název distribuce z importu.
    :return: ``True``, pokud je některý segment nepovolený, jinak ``False``.
    """
    normalized = normalize_distribution_name(name)
    return any(
        segment in UNSAFE_DISTRIBUTION_SEGMENTS or not SAFE_DISTRIBUTION_SEGMENT.fullmatch(segment)
        for segment in normalized.split("/")
    )


def find_distribution_prefix_collisions(names) -> list[tuple[str, str]]:
    """Najde dvojice názvů distribucí, kde jeden je předkem druhého v cestě.

    Název ``ocr`` je předkem ``ocr/alto-xml``: tentýž název nesmí být zároveň binární distribucí
    (list) i nadřazeným kontejnerem jiné distribuce. Zápis listu by ve Fedoře vytvořil binární
    uzel tam, kde pozdější ``ocr/alto-xml`` očekává kontejner, takže by zápis potomka selhal.
    Kontrola proto běží nad názvy jedné dávky (pro jeden soubor), kde jich jsou jednotky až
    desítky — kvadratické porovnání dvojic je tu levnější než budování indexu.

    :param names: Iterovatelný soubor názvů distribucí z importu (s duplicitami i mezerami).
    :return: Seznam dvojic ``(predchudce, potomek)`` v lexikografickém pořadí; prázdný,
        pokud nedošlo ke kolizi.
    """
    unique = sorted({name for name in (normalize_distribution_name(n) for n in names) if name})
    collisions = []
    for index, ancestor in enumerate(unique):
        prefix = ancestor + "/"
        for descendant in unique[index + 1 :]:
            if descendant.startswith(prefix):
                collisions.append((ancestor, descendant))
    return collisions

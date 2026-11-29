"""
Souběžné zpracování položek, které zapisují do Fedory, s omezeným počtem vláken.

Zápis jednoho záznamu do Fedory tráví většinu času čekáním na odpovědi (otevření transakce, kontrola
kontejneru, metadata, commit). Vlákna tato čekání překryjí. Hlavní vlákno úlohy přebírá výsledky
postupně, jak dobíhají, a samo zapisuje stav do Redisu a reportu; vlákna jen zpracují položku a vrátí
výsledek.
"""

import contextvars
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterable, Iterator

from django.db import connections

#: Kolik úloh na jedno vlákno smí čekat ve frontě exekutoru. Vlákno, které dokončí úlohu, tak hned
#: bere další a nečeká, až hlavní vlákno převezme výsledek.
_QUEUED_PER_WORKER = 2

#: Jak dlouho (v sekundách) hlavní vlákno nejvýš čeká na dokončení úlohy, než znovu ověří požadavek
#: na zastavení (a obnoví importní zámek), i když žádná úloha nedoběhla.
_WAIT_TIMEOUT = 1


class OutcomeStatus(Enum):
    """Stav zpracování jedné položky."""

    SUCCESS = "success"
    FAILED = "failed"
    UNATTEMPTED = "unattempted"


@dataclass(frozen=True)
class Outcome:
    """
    Výsledek zpracování jedné položky.

    :param status: Stav zpracování.
    :param value: Návratová hodnota úlohy (jen u ``SUCCESS``).
    :param error: Výjimka, kterou úloha skončila (jen u ``FAILED``).
    :param traceback: Textový výpis zásobníku výjimky (jen u ``FAILED``).
    """

    status: OutcomeStatus
    value: Any = None
    error: Exception | None = None
    traceback: str | None = None


_UNATTEMPTED = Outcome(OutcomeStatus.UNATTEMPTED)


def _run_task(task: Callable[[Any], Any], item: Any, close_connections: bool) -> Outcome:
    """
    Zpracuje jednu položku a převede výsledek nebo výjimku na ``Outcome``.

    :param task: Funkce zpracovávající jednu položku.
    :param item: Zpracovávaná položka.
    :param close_connections: ``True`` ve vlákně exekutoru: po úloze se zavřou DB spojení tohoto
        vlákna, aby po skončení fáze nezůstala otevřená. V hlavním vlákně se spojení nezavírají.
    :return: ``SUCCESS`` s návratovou hodnotou úlohy, nebo ``FAILED`` s výjimkou a výpisem zásobníku.
    """
    try:
        return Outcome(OutcomeStatus.SUCCESS, value=task(item))
    except Exception as exc:
        return Outcome(OutcomeStatus.FAILED, error=exc, traceback=traceback.format_exc())
    finally:
        if close_connections:
            connections.close_all()


def run_parallel(
    items: Iterable[Any], task: Callable[[Any], Any], *, workers: int, should_stop: Callable[[], bool]
) -> Iterator[tuple[int, Any, Outcome]]:
    """
    Zpracuje položky souběžně v nejvýš ``workers`` vláknech a vrací výsledky, jak dobíhají.

    Po prvním neúspěchu nebo když ``should_stop`` vrátí ``True`` se už žádná další položka nespustí:
    rozběhnuté úlohy doběhnou a jejich výsledky se vrátí, nespuštěné položky se nakonec vrátí jako
    ``UNATTEMPTED``. ``should_stop`` se volá v hlavním vlákně před první položkou a pak nejméně
    jednou za ``_WAIT_TIMEOUT`` sekund.

    Úlohy běží v kopii kontextu volajícího (``contextvars``), aby se ve vláknech uplatnily
    kontextové proměnné, např. odložení aktualizace DigiArchivu během importu.

    Při ``workers <= 1`` se položky zpracují postupně v hlavním vlákně, se stejným pořadím kontrol
    jako dřívější sériová smyčka.

    :param items: Položky ke zpracování.
    :param task: Funkce zpracovávající jednu položku; její výjimka znamená neúspěch položky.
    :param workers: Nejvyšší počet souběžně zpracovávaných položek.
    :param should_stop: Funkce vracející ``True``, když se už nemají spouštět další položky.
    :return: Iterátor trojic ``(index položky, položka, Outcome)``, každá položka právě jednou.
    """
    items = list(items)
    if workers <= 1:
        yield from _run_inline(items, task, should_stop)
        return
    stopped = False
    next_index = 0
    running = {}
    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        while True:
            if not stopped and should_stop():
                stopped = True
            while not stopped and next_index < len(items) and len(running) < workers * _QUEUED_PER_WORKER:
                future = executor.submit(contextvars.copy_context().run, _run_task, task, items[next_index], True)
                running[future] = next_index
                next_index += 1
            if not running:
                break
            done, _ = wait(running, timeout=_WAIT_TIMEOUT, return_when=FIRST_COMPLETED)
            for future in done:
                index = running.pop(future)
                outcome = future.result()
                if outcome.status is OutcomeStatus.FAILED:
                    stopped = True
                yield index, items[index], outcome
    finally:
        executor.shutdown(wait=True)
    for index in range(next_index, len(items)):
        yield index, items[index], _UNATTEMPTED


def _run_inline(items: list, task: Callable[[Any], Any], should_stop: Callable[[], bool]) -> Iterator:
    """
    Zpracuje položky postupně v hlavním vlákně.

    :param items: Položky ke zpracování.
    :param task: Funkce zpracovávající jednu položku.
    :param should_stop: Funkce vracející ``True``, když se už nemají spouštět další položky.
    :return: Iterátor trojic ``(index položky, položka, Outcome)``.
    """
    stopped = False
    for index, item in enumerate(items):
        if not stopped and should_stop():
            stopped = True
        if stopped:
            yield index, item, _UNATTEMPTED
            continue
        outcome = _run_task(task, item, False)
        if outcome.status is OutcomeStatus.FAILED:
            stopped = True
        yield index, item, outcome

"""
Souběžné zpracování položek, které zapisují do Fedory, s omezeným počtem vláken.

Zápis jednoho záznamu do Fedory tráví většinu času čekáním na odpovědi (otevření transakce, kontrola
kontejneru, metadata, commit). Vlákna tato čekání překryjí. Hlavní vlákno úlohy přebírá výsledky
postupně, jak dobíhají, a samo zapisuje stav do Redisu a reportu; vlákna jen zpracují položku a vrátí
výsledek.
"""

import contextvars
import logging
import threading
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterable, Iterator

from django.db import connections

logger = logging.getLogger(__name__)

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


class _WorkerConnections:
    """
    DB spojení vláken exekutoru jedné fáze.

    Vlákno používá své spojení pro všechny své položky, takže se nepřipojuje znovu pro každou položku.
    Po položce zavře jen spojení, které položka nechala nepoužitelné. Všechna spojení vláken se zavřou
    až po skončení fáze, z hlavního vlákna: ``ThreadPoolExecutor`` nemá hook na ukončení vlákna.
    """

    def __init__(self):
        """Inicializuje prázdný seznam spojení."""
        self._lock = threading.Lock()
        self._connections = {}

    def after_task(self):
        """
        Ve vlákně exekutoru zaznamená jeho spojení a zavře ta, která položka nechala nepoužitelná.

        Spojení se zavře, když zůstalo mimo režim autocommit (otevřená transakce), nebo když při něm
        nastala chyba databáze a neprojde kontrolou ``is_usable()``. Zdravé spojení zůstane otevřené pro
        další položku vlákna. Chyba při kontrole nebo zavření se zaloguje, aby nenahradila výsledek položky.
        """
        for connection in connections.all(initialized_only=True):
            with self._lock:
                self._connections[id(connection)] = connection
            if connection.connection is None:
                continue
            try:
                if connection.get_autocommit() != connection.settings_dict["AUTOCOMMIT"]:
                    connection.close()
                elif connection.errors_occurred:
                    if connection.is_usable():
                        connection.errors_occurred = False
                    else:
                        connection.close()
            except Exception:
                logger.exception("core.fedora_parallel.close_broken_connection_failed")

    def close_all(self):
        """
        Po skončení vláken zavře z hlavního vlákna všechna zaznamenaná spojení.

        Django spojení jiného vlákna zavřít nedovolí, proto se na dobu zavření povolí sdílení mezi
        vlákny. Chyba při zavření jednoho spojení se zaloguje a nezastaví zavření ostatních.
        """
        with self._lock:
            worker_connections = list(self._connections.values())
            self._connections.clear()
        for connection in worker_connections:
            connection.inc_thread_sharing()
            try:
                connection.close()
            except Exception:
                logger.exception("core.fedora_parallel.close_worker_connection_failed")
            finally:
                connection.dec_thread_sharing()


def _run_task(task: Callable[[Any], Any], item: Any, worker_connections: _WorkerConnections | None) -> Outcome:
    """
    Zpracuje jednu položku a převede výsledek nebo výjimku na ``Outcome``.

    :param task: Funkce zpracovávající jednu položku.
    :param item: Zpracovávaná položka.
    :param worker_connections: Ve vlákně exekutoru spojení fáze: po úloze se zaznamenají a zavřou jen
        nepoužitelná, zbytek až po fázi. V hlavním vlákně ``None``, spojení se nezavírají.
    :return: ``SUCCESS`` s návratovou hodnotou úlohy, nebo ``FAILED`` s výjimkou a výpisem zásobníku.
    """
    try:
        return Outcome(OutcomeStatus.SUCCESS, value=task(item))
    except Exception as exc:
        return Outcome(OutcomeStatus.FAILED, error=exc, traceback=traceback.format_exc())
    finally:
        if worker_connections is not None:
            worker_connections.after_task()


def run_parallel(
    items: Iterable[Any],
    task: Callable[[Any], Any],
    *,
    workers: int,
    should_stop: Callable[[], bool],
    abort_event: threading.Event | None = None,
    on_abandoned: Callable[[int, Any, Outcome], None] | None = None,
) -> Iterator[tuple[int, Any, Outcome]]:
    """
    Zpracuje položky souběžně v nejvýš ``workers`` vláknech a vrací výsledky, jak dobíhají.

    Když ``should_stop`` vrátí ``True``, žádná další položka se už nespustí: úlohy čekající ve frontě
    exekutoru se zruší a vrátí jako ``UNATTEMPTED``, rozběhnuté úlohy doběhnou a jejich výsledky se
    vrátí, neodeslané položky se nakonec vrátí také jako ``UNATTEMPTED``. Neúspěch
    položky sám nic nezastaví; zda se po chybě pokračuje, rozhoduje volající přes ``should_stop``.
    ``should_stop`` se volá v hlavním vlákně před první položkou, po převzetí výsledků a pak nejméně
    jednou za ``_WAIT_TIMEOUT`` sekund, a to i po zastavení, dokud rozběhnuté úlohy dobíhají – volající
    tak může dál obnovovat svůj zámek. Po prvním ``True`` už jeho návratová hodnota nic nemění.

    Když fáze skončí předčasně – volající přestane číst výsledky (výjimka v těle jeho smyčky, ``break``)
    nebo výjimku vyvolá ``should_stop`` –, úlohy čekající ve frontě se zruší bez spuštění a nastaví se
    ``abort_event``, aby rozběhnuté úlohy mohly skončit dřív. Rozběhnuté úlohy přesto doběhnou a mohou
    zapsat data; jejich výsledky, které už volající nepřevezme přes iterátor, předá ``run_parallel`` po
    doběhnutí exekutoru funkci ``on_abandoned``.

    Úlohy běží v kopii kontextu volajícího (``contextvars``), aby se ve vláknech uplatnily
    kontextové proměnné, např. odložení aktualizace DigiArchivu během importu.

    Při ``workers <= 1`` se položky zpracují postupně v hlavním vlákně, se stejným pořadím kontrol
    jako dřívější sériová smyčka.

    :param items: Položky ke zpracování.
    :param task: Funkce zpracovávající jednu položku; její výjimka znamená neúspěch položky.
    :param workers: Nejvyšší počet souběžně zpracovávaných položek.
    :param should_stop: Funkce vracející ``True``, když se už nemají spouštět další položky.
    :param abort_event: Událost nastavená při předčasném ukončení fáze; úloha zpracovávající více kroků
        ji může ověřovat mezi kroky. Při ``workers <= 1`` se nenastavuje, protože úloha běží v hlavním
        vlákně a mezi položkami nic rozběhnutého nezůstává.
    :param on_abandoned: Funkce ``(index položky, položka, Outcome)`` volaná po předčasném ukončení fáze
        pro každou úlohu, která doběhla, ale její výsledek už iterátor nevrátil; volající jí výsledek
        zaznamená stejně jako v těle smyčky. Její výjimka se zaloguje a nepřekryje původní výjimku.
        Aby proběhla dřív než kód volajícího za smyčkou, má volající iterátor uzavřít
        (``contextlib.closing``).
    :return: Iterátor trojic ``(index položky, položka, Outcome)``, každá položka právě jednou.
    """
    items = list(items)
    if workers <= 1:
        yield from _run_inline(items, task, should_stop)
        return
    stopped = False
    finished = False
    next_index = 0
    running = {}
    worker_connections = _WorkerConnections()
    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        while True:
            # Called also while running items drain after a stop, so the caller can keep its lock alive.
            if should_stop() and not stopped:
                stopped = True
                for future in [future for future in running if future.cancel()]:
                    index = running.pop(future)
                    yield index, items[index], _UNATTEMPTED
            while not stopped and next_index < len(items) and len(running) < workers * _QUEUED_PER_WORKER:
                future = executor.submit(
                    contextvars.copy_context().run, _run_task, task, items[next_index], worker_connections
                )
                running[future] = next_index
                next_index += 1
            if not running:
                break
            done, _ = wait(running, timeout=_WAIT_TIMEOUT, return_when=FIRST_COMPLETED)
            for future in done:
                index = running.pop(future)
                yield index, items[index], future.result()
        finished = True
    finally:
        if not finished:
            # Cancel the queued items before signalling the running ones, so a worker freed by the abort
            # cannot pick up a queued item; cancel() leaves running and finished futures untouched.
            for future in running:
                future.cancel()
            if abort_event is not None:
                abort_event.set()
        executor.shutdown(wait=True)
        worker_connections.close_all()
        if not finished and on_abandoned is not None:
            _report_abandoned(items, running, on_abandoned)
    for index in range(next_index, len(items)):
        yield index, items[index], _UNATTEMPTED


def _report_abandoned(items: list, running: dict, on_abandoned: Callable[[int, Any, Outcome], None]) -> None:
    """
    Předá volajícímu výsledky úloh, které doběhly po předčasném ukončení fáze.

    Zrušené úlohy se nespustily a výsledek nemají. Výjimka ``on_abandoned`` se zaloguje a další výsledky
    se předají dál, protože fáze už končí jinou výjimkou, kterou nesmí překrýt.

    :param items: Položky fáze.
    :param running: Úlohy, jejichž výsledky iterátor nevrátil, ``future -> index položky``.
    :param on_abandoned: Funkce ``(index položky, položka, Outcome)`` zaznamenávající výsledek.
    """
    for future, index in sorted(running.items(), key=lambda entry: entry[1]):
        if future.cancelled():
            continue
        try:
            on_abandoned(index, items[index], future.result())
        except Exception:
            logger.exception("core.fedora_parallel.run_parallel.abandoned_outcome_failed", extra={"index": index})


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
        yield index, item, _run_task(task, item, None)

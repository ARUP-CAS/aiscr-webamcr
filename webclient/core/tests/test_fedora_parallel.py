"""Testy ``core.fedora_parallel.run_parallel``."""

import contextvars
import threading
import time
from contextlib import closing
from unittest.mock import patch

from core.fedora_parallel import OutcomeStatus, run_parallel
from django.test import SimpleTestCase

_marker = contextvars.ContextVar("marker", default=None)


class _FakeConnection:
    """Náhrada DB spojení jednoho vlákna, která zaznamenává zavření."""

    def __init__(self):
        """Vytvoří otevřené, zdravé spojení v režimu autocommit."""
        self.connection = object()
        self.settings_dict = {"AUTOCOMMIT": True}
        self.errors_occurred = False
        self.usable = True
        self.thread_sharing = 0
        self.closes = []

    def get_autocommit(self):
        """
        Vrátí režim autocommit spojení.

        :return: Vždy ``True``.
        """
        return True

    def is_usable(self):
        """
        Vrátí, zda spojení projde kontrolou použitelnosti.

        :return: Hodnota ``usable`` nastavená testem.
        """
        return self.usable

    def inc_thread_sharing(self):
        """Povolí sdílení spojení mezi vlákny."""
        self.thread_sharing += 1

    def dec_thread_sharing(self):
        """Zruší povolení sdílení spojení mezi vlákny."""
        self.thread_sharing -= 1

    def close(self):
        """Zaznamená vlákno a stav sdílení při zavření a spojení zavře."""
        self.closes.append((threading.current_thread(), self.thread_sharing))
        self.connection = None


class _FakeConnections:
    """Náhrada ``django.db.connections``: každé vlákno má své spojení."""

    def __init__(self):
        """Vytvoří prázdnou mapu spojení vláken."""
        self.lock = threading.Lock()
        self.by_thread = {}

    def current(self):
        """
        Vrátí spojení aktuálního vlákna, případně ho vytvoří.

        :return: ``_FakeConnection`` aktuálního vlákna.
        """
        with self.lock:
            return self.by_thread.setdefault(threading.current_thread(), _FakeConnection())

    def all(self, initialized_only=False):
        """
        Vrátí spojení aktuálního vlákna.

        :param initialized_only: Ignoruje se.
        :return: Seznam se spojením aktuálního vlákna.
        """
        return [self.current()]


class RunParallelTest(SimpleTestCase):
    """Souběh je omezený, každá položka má právě jeden výsledek a spouštění zastaví jen ``should_stop``."""

    @staticmethod
    def collect(items, task, *, workers, should_stop=lambda: False):
        """
        Projde všechny výsledky ``run_parallel``.

        :param items: Zpracovávané položky.
        :param task: Funkce zpracovávající jednu položku.
        :param workers: Nejvyšší počet souběžných úloh.
        :param should_stop: Funkce požadavku na zastavení.
        :return: Slovník ``index -> Outcome``.
        """
        return {
            index: outcome for index, _, outcome in run_parallel(items, task, workers=workers, should_stop=should_stop)
        }

    def test_concurrency_never_exceeds_workers(self):
        """Najednou neběží víc úloh, než je vláken."""
        lock = threading.Lock()
        state = {"running": 0, "peak": 0}

        def task(item):
            with lock:
                state["running"] += 1
                state["peak"] = max(state["peak"], state["running"])
            time.sleep(0.02)
            with lock:
                state["running"] -= 1
            return item

        outcomes = self.collect(range(20), task, workers=3)

        self.assertEqual(len(outcomes), 20)
        self.assertLessEqual(state["peak"], 3)
        self.assertGreater(state["peak"], 1)

    def test_every_item_has_one_outcome_in_any_completion_order(self):
        """Výsledek patří své položce i při jiném pořadí dokončení."""

        def task(item):
            time.sleep(0.01 * (5 - item))
            return item * 10

        outcomes = self.collect(range(5), task, workers=5)

        self.assertEqual({index: outcome.value for index, outcome in outcomes.items()}, {i: i * 10 for i in range(5)})
        self.assertTrue(all(outcome.status is OutcomeStatus.SUCCESS for outcome in outcomes.values()))

    def test_failure_does_not_stop_submission(self):
        """Chyba položky sama nic nezastaví; ostatní položky se zpracují."""

        def task(item):
            if item == 0:
                raise ValueError("boom")
            time.sleep(0.01)
            return item

        outcomes = self.collect(range(10), task, workers=2)

        self.assertEqual(len(outcomes), 10)
        self.assertIs(outcomes[0].status, OutcomeStatus.FAILED)
        self.assertIsInstance(outcomes[0].error, ValueError)
        self.assertIn("boom", outcomes[0].traceback)
        self.assertTrue(all(outcomes[i].status is OutcomeStatus.SUCCESS for i in range(1, 10)))

    def test_should_stop_after_failure_stops_submission(self):
        """Když volající po chybě požádá o zastavení, nic nového se nespustí; zbytek je neprovedený."""
        started = []
        failed = False

        def task(item):
            started.append(item)
            if item == 0:
                raise ValueError("boom")
            time.sleep(0.05)
            return item

        outcomes = {}
        for index, _, outcome in run_parallel(range(50), task, workers=2, should_stop=lambda: failed):
            outcomes[index] = outcome
            failed = failed or outcome.status is OutcomeStatus.FAILED

        self.assertEqual(len(outcomes), 50)
        unattempted = [i for i, outcome in outcomes.items() if outcome.status is OutcomeStatus.UNATTEMPTED]
        self.assertTrue(unattempted)
        self.assertFalse(set(unattempted) & set(started))

    def test_stop_cancels_queued_tasks(self):
        """Po požadavku na zastavení se úlohy čekající ve frontě exekutoru nespustí a vrátí se jako neprovedené."""
        started = []
        both_running = threading.Barrier(2, timeout=5)
        stop_requested = threading.Event()
        release = threading.Event()

        def task(item):
            started.append(item)
            # Items 0 and 1 occupy both workers, so items 2 and 3 stay queued until the stop.
            both_running.wait()
            if item == 0:
                stop_requested.set()
            release.wait(timeout=5)
            return item

        outcomes = {}
        with patch("core.fedora_parallel._WAIT_TIMEOUT", 0.01):
            for index, _, outcome in run_parallel(range(6), task, workers=2, should_stop=stop_requested.is_set):
                outcomes[index] = outcome
                if outcome.status is OutcomeStatus.UNATTEMPTED:
                    release.set()

        self.assertEqual(sorted(started), [0, 1])
        self.assertEqual(
            [outcomes[i].status for i in range(6)],
            [OutcomeStatus.SUCCESS] * 2 + [OutcomeStatus.UNATTEMPTED] * 4,
        )

    def test_should_stop_is_called_while_running_tasks_drain(self):
        """Po zastavení se ``should_stop`` volá dál, dokud rozběhnutá úloha nedoběhne (obnova zámku)."""
        started = threading.Event()
        stopped_calls = threading.Event()
        calls_after_start = 0

        def should_stop():
            nonlocal calls_after_start
            if not started.is_set():
                return False
            calls_after_start += 1
            if calls_after_start >= 3:
                stopped_calls.set()
            return True

        def task(item):
            started.set()
            # Finishes only after the stopped phase has called should_stop at least twice more.
            return stopped_calls.wait(timeout=5)

        with patch("core.fedora_parallel._WAIT_TIMEOUT", 0.01):
            outcomes = [outcome for _, _, outcome in run_parallel([0], task, workers=2, should_stop=should_stop)]

        self.assertEqual([outcome.status for outcome in outcomes], [OutcomeStatus.SUCCESS])
        self.assertIs(outcomes[0].value, True)

    def test_early_exit_cancels_queued_tasks_and_sets_abort_event(self):
        """Výjimka uvnitř fáze nespustí úlohy z fronty a nastaví ``abort_event`` rozběhnutým úlohám."""
        started = []
        saw_abort = []
        abort_event = threading.Event()
        both_running = threading.Barrier(2, timeout=5)
        calls = 0

        def task(item):
            started.append(item)
            # Items 0 and 1 occupy both workers, so items 2 and 3 stay queued until the failure.
            both_running.wait()
            saw_abort.append(abort_event.wait(timeout=5))
            return item

        def should_stop():
            nonlocal calls
            calls += 1
            if calls > 1:
                raise RuntimeError("redis down")
            return False

        with patch("core.fedora_parallel._WAIT_TIMEOUT", 0.01):
            with self.assertRaises(RuntimeError):
                list(run_parallel(range(6), task, workers=2, should_stop=should_stop, abort_event=abort_event))

        self.assertEqual(sorted(started), [0, 1])
        self.assertEqual(saw_abort, [True, True])

    def test_consumer_exception_sets_abort_event(self):
        """Výjimka v těle smyčky volajícího nastaví ``abort_event`` úloze, která ještě běží."""
        abort_event = threading.Event()
        second_started = threading.Event()
        saw_abort = []

        def task(item):
            if item == 1:
                second_started.set()
                saw_abort.append(abort_event.wait(timeout=5))
            return item

        with patch("core.fedora_parallel._QUEUED_PER_WORKER", 1):
            with self.assertRaises(RuntimeError):
                for _ in run_parallel(range(2), task, workers=2, should_stop=lambda: False, abort_event=abort_event):
                    # A task that hasn't started yet is cancelled instead; wait until item 1 is running.
                    self.assertTrue(second_started.wait(timeout=5))
                    raise RuntimeError("redis down")

        self.assertEqual(saw_abort, [True])

    def test_consumer_exception_reports_running_task_through_on_abandoned(self):
        """Úloha, která po výjimce volajícího ještě doběhne, předá výsledek ``on_abandoned``."""
        second_started = threading.Event()
        release_second = threading.Event()
        abandoned = []

        def task(item):
            if item == 1:
                second_started.set()
                self.assertTrue(release_second.wait(timeout=5))
            return item

        def on_abandoned(index, item, outcome):
            abandoned.append((index, item, outcome.status, outcome.value))

        with patch("core.fedora_parallel._QUEUED_PER_WORKER", 1):
            with self.assertRaises(RuntimeError):
                with closing(
                    run_parallel(range(2), task, workers=2, should_stop=lambda: False, on_abandoned=on_abandoned)
                ) as outcomes:
                    for _ in outcomes:
                        # Item 1 is still running when the consumer fails; it finishes during shutdown.
                        self.assertTrue(second_started.wait(timeout=5))
                        release_second.set()
                        raise RuntimeError("redis down")

        self.assertEqual(abandoned, [(1, 1, OutcomeStatus.SUCCESS, 1)])

    def test_on_abandoned_error_is_logged_and_keeps_consumer_exception(self):
        """Chyba ``on_abandoned`` se zaloguje a nepřekryje výjimku, která fázi ukončila."""
        second_started = threading.Event()
        release_second = threading.Event()

        def task(item):
            if item == 1:
                second_started.set()
                self.assertTrue(release_second.wait(timeout=5))
            return item

        def on_abandoned(index, item, outcome):
            raise ValueError("redis still down")

        with patch("core.fedora_parallel._QUEUED_PER_WORKER", 1):
            with self.assertLogs("core.fedora_parallel", level="ERROR") as logs:
                with self.assertRaisesMessage(RuntimeError, "redis down"):
                    with closing(
                        run_parallel(range(2), task, workers=2, should_stop=lambda: False, on_abandoned=on_abandoned)
                    ) as outcomes:
                        for _ in outcomes:
                            self.assertTrue(second_started.wait(timeout=5))
                            release_second.set()
                            raise RuntimeError("redis down")

        self.assertIn("core.fedora_parallel.run_parallel.abandoned_outcome_failed", logs.output[0])

    def test_on_abandoned_is_not_called_when_phase_finishes(self):
        """Po dokončení fáze převezme volající všechny výsledky přes iterátor a ``on_abandoned`` se nevolá."""
        abandoned = []
        outcomes = list(
            run_parallel(
                range(4),
                lambda item: item,
                workers=2,
                should_stop=lambda: False,
                on_abandoned=lambda *args: abandoned.append(args),
            )
        )

        self.assertEqual(len(outcomes), 4)
        self.assertEqual(abandoned, [])

    def test_should_stop_before_start_runs_nothing(self):
        """Požadavek na zastavení před první položkou nic nespustí."""
        started = []

        outcomes = self.collect(range(5), started.append, workers=2, should_stop=lambda: True)

        self.assertEqual(started, [])
        self.assertTrue(all(outcome.status is OutcomeStatus.UNATTEMPTED for outcome in outcomes.values()))

    def test_context_variables_are_visible_in_workers(self):
        """Úlohy ve vláknech vidí kontextové proměnné volajícího."""
        token = _marker.set("import")
        try:
            outcomes = self.collect(range(4), lambda item: _marker.get(), workers=2)
        finally:
            _marker.reset(token)

        self.assertEqual({outcome.value for outcome in outcomes.values()}, {"import"})

    def test_single_worker_runs_inline_in_order(self):
        """S jedním vláknem se položky zpracují postupně v hlavním vlákně."""
        seen = []

        def task(item):
            seen.append((item, threading.current_thread()))
            return item

        outcomes = self.collect(range(3), task, workers=1)

        self.assertEqual([item for item, _ in seen], [0, 1, 2])
        self.assertTrue(all(thread is threading.main_thread() for _, thread in seen))
        self.assertEqual(len(outcomes), 3)

    def test_single_worker_continues_after_failure(self):
        """I při postupném zpracování chyba položky nezastaví další položky."""

        def task(item):
            if item == 1:
                raise ValueError("boom")
            return item

        outcomes = self.collect(range(4), task, workers=1)

        self.assertEqual(
            [outcomes[i].status for i in range(4)],
            [OutcomeStatus.SUCCESS, OutcomeStatus.FAILED, OutcomeStatus.SUCCESS, OutcomeStatus.SUCCESS],
        )

    def test_worker_connection_is_reused_and_closed_after_phase(self):
        """Zdravé spojení vlákna se mezi položkami nezavírá; zavře se jednou po fázi z hlavního vlákna."""
        fake_connections = _FakeConnections()
        closes_during_phase = []

        def task(item):
            closes_during_phase.extend(fake_connections.current().closes)

        with patch("core.fedora_parallel.connections", fake_connections):
            self.collect(range(6), task, workers=2)

        self.assertEqual(closes_during_phase, [])
        self.assertTrue(fake_connections.by_thread)
        for connection in fake_connections.by_thread.values():
            self.assertEqual(connection.closes, [(threading.main_thread(), 1)])
            self.assertEqual(connection.thread_sharing, 0)

    def test_unusable_worker_connection_is_closed_after_its_item(self):
        """Spojení, které položka nechala po chybě databáze nepoužitelné, se zavře hned ve vlákně."""
        fake_connections = _FakeConnections()

        def task(item):
            connection = fake_connections.current()
            connection.errors_occurred = True
            connection.usable = False

        with patch("core.fedora_parallel.connections", fake_connections):
            self.collect(range(1), task, workers=2)

        (connection,) = fake_connections.by_thread.values()
        worker_thread, thread_sharing = connection.closes[0]
        self.assertIsNot(worker_thread, threading.main_thread())
        self.assertEqual(thread_sharing, 0)

    def test_worker_connection_usable_after_error_is_kept(self):
        """Spojení, které po chybě databáze projde kontrolou, zůstane otevřené a chyba se vynuluje."""
        fake_connections = _FakeConnections()

        def task(item):
            fake_connections.current().errors_occurred = True

        with patch("core.fedora_parallel.connections", fake_connections):
            self.collect(range(1), task, workers=2)

        (connection,) = fake_connections.by_thread.values()
        self.assertFalse(connection.errors_occurred)
        self.assertEqual(connection.closes, [(threading.main_thread(), 1)])

    def test_inline_mode_closes_no_connection(self):
        """Při postupném zpracování v hlavním vlákně se spojení nezavírají."""
        fake_connections = _FakeConnections()

        with patch("core.fedora_parallel.connections", fake_connections):
            self.collect(range(3), lambda item: fake_connections.current(), workers=1)

        self.assertEqual(fake_connections.current().closes, [])

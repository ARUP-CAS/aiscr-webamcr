"""Testy ``core.fedora_parallel.run_parallel``."""

import contextvars
import threading
import time

from core.fedora_parallel import OutcomeStatus, run_parallel
from django.test import SimpleTestCase

_marker = contextvars.ContextVar("marker", default=None)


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

# Design

All files in this change are created and edited locally in this repository. Nothing comes from hub sync, and no operation here needs a separate sync approval.

## Context

See proposal.md (Why) for motivation and `specs/data-import-fedora-sync/spec.md` for the required behavior. The current state that shapes the approach (line numbers at `778f8b8c5`):

- **The Fedora phase** (`cron/tasks.py:2994`) loops serially over `fedora_target_items`:
  - For each target it loads the record (`objects.get` or `get_record_from_ident`), opens `FedoraTransaction(transaction_user=…)`, calls `record.save_metadata(tx)` and commits with `mark_transaction_as_closed()`.
  - On an error it calls `rollback_transaction()` inside a `try/except` that logs `cron.tasks.run_data_import.fedora_rollback.error`.
  - The loop body also checks the stop flag, refreshes the import lock, writes the progress message, and fills `fedora_target_results` and `import_fedora_result`, with Redis writes throttled by `HISTORY_REDIS_UPDATE_INTERVAL`.
- **The data phase** runs with `DryRunFedoraTransaction` in its own `atomic()` block and commits before the Fedora phase starts. New INSERT records therefore get their Fedora container in the Fedora phase. The Fedora phase runs outside any `atomic()` block, so worker threads with their own database connections see all imported data.
- **Container and link:** `save_metadata` → `_check_container` (`core/repository_connector.py:1229`) does the following:
  - On a `404`, it calls `_create_container` (`:1111`), which creates the container under `/record` and then calls `create_link()` under `/model/{model}/member`.
  - On a container marked deleted, it calls `_connect_deleted_container`, which writes to `/model/deleted/member`.
  - Finally it creates a missing link (`if not self.link_exists(): self.create_link()`).

  All of this runs in one transaction, and the import keeps it that way. Fedora 7.0.0 can deadlock when two such transactions commit at once (FCREPO-4109, observed in the `generate_metadata_fast` run of #3967). The import doesn't work around it. The local dev stack pins Fedora 7.1.0; the versions on the test and production servers are set outside this repository. Whether 7.1.0 is affected hasn't been verified (tasks 5.2).
- **PERF4:** `run_data_import` runs under `@defer_digiarchiv_update()`, which is a `ContextVar`. `ThreadPoolExecutor` threads start with an empty context.
- **`sdilena_fk_cache()`** (`xml_generator/generator.py:69`) caches code-table rows across documents. It's shared across threads by design and not synchronised: threads that miss the same row at the same time each load it, so the worst case is one load per running thread, not one per document. The XSD tree is already per thread.
- **Celery** uses the prefork pool, so threads inside the import task are fine.

## Goals / Non-Goals

**Goals:**

- Run the Fedora metadata phase on a bounded thread pool, with all Redis, report and progress writes kept in the main thread.
- No deadlock between parallel targets, for INSERT and UPDATE imports alike, on a Fedora not affected by FCREPO-4109 (D3).
- With `FEDORA_IMPORT_WORKERS = 1`, behavior identical to today's.

**Non-Goals:**

- Parallelizing the file phase, the owner metadata regeneration or the distributions.
- Retries, `Location` checks, connection-pool or DNS changes, and changes to rollback.
- Changing link creation.
- Reusing the runner in `generate_metadata` / `generate_metadata_fast`.

## Decisions

### D1. Parallel runner in its own module

New module `core/fedora_parallel.py` with:

```python
def run_parallel(items, task, *, workers, should_stop) -> Iterator[tuple[int, item, Outcome]]
```

- **Submission:**
  - A `ThreadPoolExecutor(max_workers=workers)` keeps at most `2 × workers` tasks in flight.
  - Each task is submitted as `contextvars.copy_context().run(_wrapped, task, item)`, so the PERF4 deferral applies in worker threads. The deferral state is a mutable object shared by the copied contexts, so "something changed" is still recorded and the single DigiArchiv update at the end still happens.
- **Collection:**
  - The main thread loops on `wait(futures, timeout=1, return_when=FIRST_COMPLETED)`. It yields each finished outcome with the item's index and calls `should_stop()` on every iteration.
  - When `should_stop()` returns `True`, it submits nothing more, cancels the submitted tasks that haven't started and yields them as `Outcome.unattempted`, collects the running tasks to completion, and then yields the unsubmitted items as `Outcome.unattempted`. A failed outcome stops nothing by itself: the import's `should_stop` returns `True` after a failure when "stop after error" is set, so stopping after errors is the caller's decision.
  - The 1-second timeout keeps the stop flag and the lock refresh responsive even when no task finishes.
- **Worker wrapper:** `_wrapped` turns any exception into `Outcome.failed(error, traceback_text)`, so reporting stays in the main thread. A worker thread keeps its database connection across its items, so it doesn't reconnect for every item. In `finally`, the wrapper records the thread's connections and closes only one the item left unusable: outside autocommit (an open transaction), or after a database error when `is_usable()` fails. `ThreadPoolExecutor` has no per-thread teardown hook, so after `executor.shutdown(wait=True)` the main thread closes all recorded worker connections, with thread sharing temporarily allowed. Inline mode closes nothing.
- **Inline mode:** when `workers == 1`, items run in the calling thread with the same outcome semantics. That keeps exact serial behavior, and existing tests (which run inside a `TestCase` transaction) see their data.

*Alternatives:*
- Reusing `_run_parallel` from `generate_metadata_fast`: rejected. It's tied to the command (watchdog, `os._exit`, circuit breaker, querysets).
- `executor.map` in batches, as `generate_metadata` does: rejected. One slow target would hold up the whole batch.

### D2. Target task and main-thread handling

- **Worker task** (`write_fedora_target(item)` in `cron/tasks.py`, a closure over `transaction_user`; it writes through the helper `save_record_metadata`):
  1. Load the record as today.
  2. Open `FedoraTransaction(transaction_user=…)`, call `record.save_metadata(tx)` and `tx.mark_transaction_as_closed()`. The container, the missing link and the metadata are all written in this one transaction.
  3. Return the record and its committed transaction.

  On an error, it rolls back the open transaction with the existing `rollback_transaction()` inside the existing `try/except` and log message, then raises `FedoraTargetWriteError`, which carries the original error, the record and the failed transaction.
- **Main thread:** it does with each outcome what the loop body does today:
  - `fedora_target_results[index]` (`fedora_target_created` or `success`, chosen by `created_fedora_targets`);
  - `import_fedora_result` per affected record id;
  - throttled Redis writes;
  - the progress message, counting completed targets;
  - on failure, the existing error recording and `failed = True`.

  `should_stop` reads the stop flag, sets the existing stop message and calls `refresh_import_lock()`. When `ImportLockLostError` is raised, the runner stops submitting, the current results are saved as today, and the error is re-raised after the running tasks finish.
- The phase is wrapped in `with sdilena_fk_cache():` (D4).

### D3. Link stays in the record transaction

The connector is unchanged: `_create_container` creates the link with the container, and `_check_container` creates a missing link of an existing or restored container. No record attribute and no connector flag is added, and a second transaction is never opened for a link.

*Why not split the link into its own transaction:* the split leaves a window between the two commits: a hard stop there leaves a committed record without its link, with no marker to resume from. The price is FCREPO-4109, a containment-index deadlock between concurrent transactions that each write two shared parents: on an affected Fedora (7.0.0 is), a parallel INSERT import can fail on it. Setting `FEDORA_IMPORT_WORKERS` to 1 in the admin import settings avoids parallel commits.

### D4. Shared code-table cache

`sdilena_fk_cache()` is used unchanged around the parallel Fedora phase. The later phases that generate metadata (the refresh after files, and the distributions and paradata) use it the same way. Code tables the import changes (heslář, organizations, persons, users) are committed before the phase starts, so they're final for the rest of the run. The cache isn't used in the data phase, which writes them.

### D5. Settings

- `base.py`: `FEDORA_IMPORT_WORKERS = get_positive_int_secret("FEDORA_IMPORT_WORKERS", 20)`, next to the Fedora timeouts, with a short Czech comment (concurrency, PostgreSQL connections, `1` = serial).
- **Test runs:** `manage.py test` forces `FEDORA_IMPORT_WORKERS = 1` in `base.py`, following the existing `"test" in sys.argv` pattern. That way the existing import tests keep running inline inside their `TestCase` transaction.
- `dev.py`: `FEDORA_IMPORT_WORKERS = get_positive_int_secret("FEDORA_IMPORT_WORKERS", 10)`, placed so the test override still applies. `local_test.py` inherits from `dev.py`.
- **Admin override:** the phase reads the worker count from `get_import_tuning()` (`core/import_settings.py`): the value in the admin import settings, or `settings.FEDORA_IMPORT_WORKERS` when none is set.

### D6. Tests

- **Runner** (`SimpleTestCase`, fake tasks, no database):
  - concurrency never exceeds `workers`;
  - one outcome per item in any completion order;
  - a failure alone doesn't stop submission (threaded and inline);
  - `should_stop`, including one that turns true after a failure, with the remaining items unattempted;
  - a stop cancels tasks still queued in the executor and reports them as unattempted, with real threads;
  - `ContextVar` propagation into workers;
  - inline mode in the calling thread.
- **Connector:** with a mocked `_send_request`, check the following for a new container, an existing container with its link, and an existing container without its link:
  - a new container is created together with its link;
  - an existing container without its link gets the link;
  - an existing container with its link sends neither request.
- **Import:** the existing `TestCase` import harness with `FEDORA_IMPORT_WORKERS=2`, where the runner's `ThreadPoolExecutor` is replaced by a synchronous executor. Worker threads would not see the uncommitted `TestCase` data, so the parallel branch (batched submission, collection, stopping) runs in the main thread; real concurrency is covered by the runner tests. With `save_metadata` and `FedoraTransaction` mocked, it checks:
  - all targets are reported;
  - a failing target stops submission, with running targets finished and the rest unattempted;
  - a stop request leaves the remaining targets unattempted.

  No assertion may depend on order.
- **Cache:** metadata generated inside `sdilena_fk_cache()` equals metadata generated without it.
- **Existing suite:** the import suite passes unchanged with workers forced to 1.

## Risks / Trade-offs

- **[Other Fedora errors still stop the import]** A `409` (a record held by another transaction, for example a concurrent user edit), a `410` (an expired transaction) or a timeout fails the target and stops the import, as it does today. The higher concurrency may make them slightly more likely. → No retries, by decision. Lower `FEDORA_IMPORT_WORKERS` if needed. Committed targets stay committed.
- **[Short turns on shared rows]** Commits of new records take turns briefly on the `/record` and `/model/{model}/member` rows. That limits the speed-up for INSERT imports. → Measure it (tasks 5.2).
- **[More database connections]** Up to `FEDORA_IMPORT_WORKERS + 1` PostgreSQL connections per running import. → Document it with the setting, and check `max_connections` for each deployment.
- **[Fedora on the same server]** CPU and disk are shared with Fedora, so the gain is bounded by Fedora's capacity. → The setting can be tuned per deployment.
- **[Thread identity]** The phase passes `transaction_user` explicitly to each record's transaction, so the creator is correct in worker threads.
- **[Ordering]** Completion order is arbitrary. Results are keyed by target index and record id.

## Migration Plan

- **Deploy:** no migration. The default is 20 workers outside `dev`.
- **Rollback without a deploy:** set `FEDORA_IMPORT_WORKERS` to 1 in the admin import settings (`import_directory_settings`). The admin value is read at the start of each import, so it applies from the next import with no restart. The secret of the same name is only the fallback and is read when the process starts: changing it needs a restart of the Celery worker service or a full redeploy (`scripts/prod_deploy.sh -u` updates only `web` and `proxy`). Targets then run inline and in order, as before this change.

## Open Questions

- **Does a soft delete leave a tombstone at `/model/{model}/member/<ident>`?** If it does, re-creating the link of a restored record would be placed under a generated name. That's existing behavior, which this change neither introduces nor changes, and the answer doesn't change this design. Check on the test stack's Fedora (tasks 4.4).

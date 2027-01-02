# Design

All files in this change are created and edited locally in this repository. Nothing comes from hub sync, and no operation here needs a separate sync approval.

## Context

See proposal.md (Why) for motivation and `specs/data-import-fedora-sync/spec.md` for the required behavior. The current state that shapes the approach (line numbers at `4e434c8c9`):

- **The file loop** (`cron/tasks.py:3509`) processes `import_files_list` serially. For each `Soubor` it:
  - checks the user stop flag and refreshes the import lock;
  - skips the file through `skip_file` (a Redis write) when its name already exists on the owner or it's missing in the import directory;
  - opens a `FedoraTransaction`, reads the whole file into a `BytesIO`, runs the MIME checks, removes GPS data for finds, uploads with `save_binary_file` or `update_binary_file`, and commits;
  - saves the `Soubor`, its links (INSERT), thumbnail distributions and history;
  - adds the owner and the related history targets to `pending_related_metadata`;
  - writes the file entry, progress and throttled results to Redis.

  Errors go through `report_file_phase_error`, which rolls back the open transaction, logs, records the row result and, with "stop after error", sets the stop key.
- **The owner metadata refresh** (`:3633`) loops serially over `pending_related_metadata`: `save_metadata` in a new transaction, a `Historie` entry, and the Fedora result for each affected row.
- **The file phase runs outside any `atomic()` block.** Worker threads with their own database connections see the committed data, and their `Soubor` and `Historie` writes autocommit.
- **`run_parallel`** (`core/fedora_parallel.py`) runs one item per task on a bounded pool, yields outcomes in completion order, and stops starting items only when `should_stop` returns `True` (after `4e434c8c9`). It closes each worker's database connections and copies the caller's `contextvars`.
- **`should_stop_fedora_writes`** (`:3165`) holds the Fedora metadata phase's stop rules: an error with "stop after error", a user stop (which also writes the stop message), and a lost import lock (kept in `lock_lost_error` and raised after the running tasks finish). It's defined inside the metadata phase's block.

## Goals / Non-Goals

**Goals:**

- All Redis, report and progress writes stay in the main thread, as in the metadata phase.
- With one file worker, the same per-file steps and results as today. Two things differ: files are processed grouped by owner instead of in import order (so a stopped import may have processed different files), and progress is written per owner.
- One shared stop check for every parallel phase instead of a copy per phase.

**Non-Goals:**

- Changing any per-file step or its error classification.
- Real thread concurrency in the import test suite (covered by the `run_parallel` tests).

## Decisions

### D1. Grouping by owner

`import_files_list` is grouped into an ordered list of `(owner, [soubor, …])`, where the owner key is `(class, pk)` of `soubor.vazba.navazany_objekt`. Owners keep the order of their first file, and files keep their import order. The grouping runs in the main thread before the phase.

*Alternative:* scheduling single files with a per-owner lock in `run_parallel` (approach B in the brainstorm). Rejected by the user: it doesn't keep an owner's files in one thread and makes the runner more complex.

### D2. Owner task and per-file results

The worker task `upload_owner_files(group)` is a closure in `run_data_import`. It runs today's per-file steps for each file of the owner, unchanged, and appends one result per file to a list it returns:

- `uploaded`: the record id, file name, size, MIME type, history record id and the related-metadata keys (the owner and `SouborMapper.get_related_history_targets`);
- `skipped`: the record id, file name and the reason id;
- `failed`: the record id, file name and the exception.

On a failed file it rolls back that file's open transaction (as `report_file_phase_error` does today) before recording the failure. With "stop after error" it stops the owner's remaining files after a failure. It checks the user stop key in Redis (a read) and the phase's abort event (D8) before each file and stops when either is set. The task never writes to Redis.

The per-file body moves from the loop into a helper used by the task. `report_file_phase_error` is split: rolling back the transaction happens in the worker, and logging plus recording the row result and the stop key stay in the main thread, called with the failed result.

### D3. Main thread

The main thread iterates `run_parallel(groups, upload_owner_files, workers=import_tuning.fedora_file_workers, should_stop=…, abort_event=…)`. The worker count comes from `get_import_tuning()`: the value in the admin import settings, or `settings.FEDORA_IMPORT_FILE_WORKERS` when none is set. For each owner's outcome it walks the per-file results in order and does what today's loop does per file:

- `skipped`: today's `skip_file` writes;
- `uploaded`: the `import_data_files` entry, history result, and the related-metadata entries;
- `failed`: the error handling of `report_file_phase_error`.

Then it advances file progress by the owner's file count and saves the throttled results. An owner whose task raised outside a file (an `Outcome.FAILED`) is reported like an error outside a single file today: it always stops the import. Owners returned as `UNATTEMPTED` are left out of the report, as today's loop leaves unprocessed files after a stop.

### D4. Shared stop check

`should_stop_fedora_writes` and `lock_lost_error` move from the metadata phase's block to `run_data_import` scope, as `should_stop_parallel_phase`. The metadata phase, the file phase and the metadata refresh all pass it to `run_parallel`. After each `run_parallel` loop, a lost lock saves that phase's results and is raised, as the metadata phase does today. The file phase's existing `except ImportLockLostError` path stays for lock loss outside the runner.

### D5. Parallel metadata refresh

The refresh loop over `pending_related_metadata` becomes `run_parallel` with one record per task and `FEDORA_IMPORT_FILE_WORKERS`. The task loads the record, writes its metadata through `save_record_metadata`, the same helper the metadata phase's task uses, saves the `Historie` entry and returns the record transaction's `uid`. The helper writes the container, a missing `/model/{model}/member` link and the metadata in one transaction, and it rolls back that transaction on an error. The main thread fills `import_fedora_result` for the affected rows and reports errors as today.

### D6. Settings

`base.py`: `FEDORA_IMPORT_FILE_WORKERS = get_positive_int_secret("FEDORA_IMPORT_FILE_WORKERS", 4)`, next to `FEDORA_IMPORT_WORKERS`, with a short Czech comment (files in memory, PostgreSQL connections, `1` = serial), forced to 1 under `"test" in sys.argv`. `dev.py` needs no override, because 4 fits the shared dev machine. The admin import settings can override the value (`core/import_settings.py`).

### D7. Tests

The existing `test_run_data_import_soubor.py` tests run unchanged with workers forced to 1. New import tests use `FEDORA_IMPORT_FILE_WORKERS = 2` and the synchronous executor of `test_run_data_import_parallel_fedora.py`, so the parallel branch runs in the main thread where the `TestCase` data is visible:

- two owners with two files each: every file is uploaded, the owner task receives each owner's files together and in order, and progress reaches the file total;
- a failing upload with "continue after error": the other files of both owners are uploaded and the import finishes with errors;
- a failing upload with "stop after error": the owner's remaining file is not uploaded and the import fails;
- a user stop before the phase: no file is uploaded;
- the metadata refresh: each owner gets its history entry and Fedora result.

### D8. Early exit in the runner

A phase ends early when the caller's loop over `run_parallel` raises (for example a Redis write in the main thread) or `should_stop` raises. The file phase's correctness depends on what the runner does then, so `run_parallel` changes as follows:

- **Queued tasks:** cancelled first, without running, so a worker freed by the abort can't pick one up. Running tasks always finish, because a Fedora write can't be interrupted.
- **`abort_event`** (optional): set after the cancellation. The file phase passes it, and the owner task checks it before each file (D2), so a running owner stops after its current file instead of uploading the rest.
- **`on_abandoned(index, item, outcome)`** (optional): called after the pool has shut down for each task that finished but whose outcome the caller didn't read. The metadata phase and the metadata refresh (D5) pass the same handler they use in their loop, so writes committed during the abort still reach the report. An error in it is logged and doesn't replace the exception that ended the phase. Callers wrap the iterator in `contextlib.closing`, so this runs before their own error handling.

A caller that passes neither parameter keeps the previous behavior, except that queued tasks are now cancelled on an early exit.

## Risks / Trade-offs

- **[Memory]** Each running upload holds one whole file. → The default of 4 workers bounds it to 4 files. Lower the setting for batches with very large scans.
- **[Coarse progress]** An owner with many files shows no file progress until all its files are done. → Accepted with approach A. After each owner, the status message shows the number of finished files and the last finished file with its owner.
- **[Uneven owners]** One owner with most of the files runs in one thread, so the gain for such a batch is small. → Inherent in the one-thread-per-owner rule.
- **[Shared related targets]** Two owners can share a related history target (for example a project). The refresh is collected after all owners finish and runs once per record, so the shared record is not written concurrently.
- **[Stop granularity]** After a user stop, a running owner finishes its current file before stopping. → Same as the serial loop, which also finishes the current file.

## Migration Plan

- **Deploy:** no migration. The default is 4 workers.
- **Rollback without a deploy:** set `FEDORA_IMPORT_FILE_WORKERS` to 1 in the admin import settings (`import_directory_settings`). The admin value is read at the start of each import, so it applies from the next import with no restart. The secret of the same name is only the fallback and is read when the process starts: changing it needs a restart of the Celery worker service or a full redeploy (`scripts/prod_deploy.sh -u` updates only `web` and `proxy`). Files are then uploaded inline, one at a time, in owner-group order.

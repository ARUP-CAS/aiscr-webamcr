# Tasks

## 1. Settings

- [x] 1.1 Add `FEDORA_IMPORT_FILE_WORKERS = get_positive_int_secret("FEDORA_IMPORT_FILE_WORKERS", 4)` with a short Czech comment next to `FEDORA_IMPORT_WORKERS` in `webclient/webclient/settings/base.py`, forced to 1 when `"test" in sys.argv` (design D6). Verify: `python manage.py shell -c "from django.conf import settings; print(settings.FEDORA_IMPORT_FILE_WORKERS)"` prints 4 with `webclient.settings.dev`.
- [x] 1.2 Document `FEDORA_IMPORT_FILE_WORKERS` in `docs/source/02_instalace_nasazeni/secrets.rst`: its meaning, the default 4, `1` for serial, files held in memory, and the PostgreSQL connection impact. Verify: the row renders in the secrets table next to `FEDORA_IMPORT_WORKERS`.

## 2. Shared stop check (spec: User stop and lock loss in the parallel file phase)

- [x] 2.1 Move `should_stop_fedora_writes` and `lock_lost_error` from the Fedora metadata phase to `run_data_import` scope as `should_stop_parallel_phase`, and use it in the metadata phase (design D4). Verify: `test_run_data_import_parallel_fedora.py` and `test_run_data_import_continue_on_error.py` pass unchanged.

## 3. Parallel file phase (spec: Parallel file uploads per owner, Error handling, File progress and result reporting)

- [x] 3.1 Group `import_files_list` by owner, keeping owner and file order (design D1). Verify: covered by the order assertion in 3.4.
- [x] 3.2 Move the per-file steps into a helper and add the owner task that returns per-file `uploaded` / `skipped` / `failed` results, rolls back a failed file's transaction, stops the owner after a failure with "stop after error", and checks the user stop key before each file. Split `report_file_phase_error` into the worker rollback and the main-thread reporting (design D2). Verify: `test_run_data_import_soubor.py` passes unchanged with workers forced to 1.
- [x] 3.3 Replace the file loop with `run_parallel` over the owner groups and `FEDORA_IMPORT_FILE_WORKERS`, writing per-file results, progress per owner and throttled results in the main thread, and treating an owner task failure outside a file as a stopping error (design D3). Verify: `test_run_data_import_soubor.py`, `test_run_data_import_continue_on_error.py` and `test_run_data_import_distribuce.py` pass unchanged.
- [x] 3.4 Add import tests with `FEDORA_IMPORT_FILE_WORKERS = 2` and the synchronous executor (design D7): two owners with two files each (all uploaded, each owner's files passed together and in order, progress at the total); a failing upload with "continue after error" (the other files uploaded, import finished with errors); a failing upload with "stop after error" (the owner's remaining file not uploaded, import failed); a user stop before the phase (no file uploaded). Verify: the new tests pass.

## 4. Parallel metadata refresh after files (spec: Parallel metadata refresh after files)

- [x] 4.1 Replace the `pending_related_metadata` loop with `run_parallel`, one record per task and `FEDORA_IMPORT_FILE_WORKERS`, with the transaction, history and result handling of design D5. Verify: a new test with the synchronous executor shows each owner's history entry and Fedora result, and the existing file tests pass unchanged.

## 5. Integration checks

- [ ] 5.1 Run the import test suites (`cron/tests/test_run_data_import_*`, `core/tests/test_fedora_parallel.py`) in the Docker test stack. Verify: no new failures compared with the known pre-existing ones.
- [ ] 5.2 Run one INSERT import with files of several owners against the local Fedora with `FEDORA_IMPORT_FILE_WORKERS` 1 and 4, recording the file phase duration. Verify: the reports match between the two runs, ignoring row order, and the timings are noted in the PR description.
- [x] 5.3 Run `openspec validate import-parallel-file-upload --strict` after any edit to these artifacts. Verify: validation passes.

## Workflow follow-up

- Archive the change after the PR is merged and the specs are synced.

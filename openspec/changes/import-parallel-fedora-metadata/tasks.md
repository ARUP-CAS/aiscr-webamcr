# Tasks

## 1. Settings

- [x] 1.1 Add `FEDORA_IMPORT_WORKERS = int(get_secret("FEDORA_IMPORT_WORKERS", 20))` with a short Czech comment next to the Fedora timeouts in `webclient/webclient/settings/base.py`, and force it to 1 when `"test" in sys.argv` (design D5). Verify: `python manage.py shell -c "from django.conf import settings; print(settings.FEDORA_IMPORT_WORKERS)"` prints 20 with `webclient.settings.production`-derived settings.
- [x] 1.2 Set `FEDORA_IMPORT_WORKERS = int(get_secret("FEDORA_IMPORT_WORKERS", 10))` in `webclient/webclient/settings/dev.py`, keeping the test override effective. Verify: the same command prints 10 with `webclient.settings.dev`, and a test that reads the setting gets 1.
- [x] 1.3 Document `FEDORA_IMPORT_WORKERS` in `docs/source/02_instalace_nasazeni/secrets.rst`: its meaning, the defaults 20 and 10 in dev, `1` for serial, and the PostgreSQL connection impact. Verify: the docs build shows no new warnings for that page.

## 2. Link deferral (spec: Record link in its own transaction)

- [x] 2.1 Add the `defer_fedora_link` and `fedora_link_missing` attributes to `ModelWithMetadata.__init__` in `webclient/xml_generator/models.py` (design D3). Verify: `ModelWithMetadata` instances and `User` instances have both attributes set to `False`.
- [x] 2.2 In `webclient/core/repository_connector.py`, read `defer_fedora_link` in `FedoraRepositoryConnector.__init__`. When it's set, skip `create_link()` in `_create_container` and record `fedora_link_missing` instead of creating the link at the end of `_check_container` (design D3). Verify: new connector tests with a mocked `_send_request` cover a new container, an existing container with its link, an existing container without its link, and a restored container. With the flag, no `CREATE_LINK` request is sent and `fedora_link_missing` is correct. Without it, the requests match today's.

## 3. Parallel runner

- [x] 3.1 Create `webclient/core/fedora_parallel.py` with `run_parallel` and its outcome types per design D1: bounded submission, `contextvars.copy_context().run`, `FIRST_COMPLETED` collection with a 1 s timeout, stop only when `should_stop` returns `True` (an item failure stops nothing by itself), unattempted items, worker connections reused across items, closed per task only when unusable and all closed after the phase, and inline mode for `workers == 1`. Czech Sphinx docstrings. Verify: `SimpleTestCase` tests with fake tasks show that concurrency never exceeds `workers`, there's one outcome per item in any completion order, a failure alone doesn't stop submission, a `should_stop` that turns true (also after a failure) stops it and leaves the remaining items unattempted, tasks still queued in the executor at a stop are cancelled and reported as unattempted (real threads), `ContextVar` values are visible in workers, and inline mode runs in the calling thread.

## 4. Parallel Fedora metadata phase (spec: Parallel metadata updates per target, Stop on first failure, User stop and lock loss, Progress and result reporting, Shared code-table cache)

- [x] 4.1 Replace the serial target loop in `run_data_import` (`webclient/cron/tasks.py`, Fedora phase) with `run_parallel` per design D2. The worker task sets `defer_fedora_link`, commits the record transaction, and creates a missing link in a second transaction. Failures keep today's `rollback_transaction()` handling. The main thread keeps today's result, Redis, progress, stop and lock handling. The phase is wrapped in `sdilena_fk_cache()`. Verify: the existing `webclient/cron/tests/test_run_data_import_*` tests pass unchanged with workers forced to 1.
- [x] 4.2 Add an import test with `FEDORA_IMPORT_WORKERS=2` that runs the runner's parallel branch through a synchronous executor (worker threads can't see `TestCase` data) and a mocked connector. Verify: all targets are reported; a new record gets a separate link transaction; a failing target stops submission, running targets finish and the rest are unattempted; a failing link transaction reports its target as failed; a stop request leaves the remaining targets unattempted. No assertion depends on order.
- [x] 4.3 Add a test that metadata generated for an import target inside `sdilena_fk_cache()` equals metadata generated without it. Verify: the test passes.
- [ ] 4.4 Against the local test-stack Fedora: soft-delete a record, then restore it, and check whether a tombstone remains at `/model/{model}/member/<ident>` and where the re-created link ends up. Verify: the result is recorded in the PR description, and the design's open question is answered.

## 5. Integration checks

- [ ] 5.1 Run the full import test suite in the Docker test stack. Verify: no new failures compared with the known pre-existing ones.
- [ ] 5.2 Run one INSERT import and one UPDATE import against the local Fedora with workers 1, 10 and 20, recording the duration of the Fedora phase. Verify: results are identical across worker counts, no target fails with a containment deadlock, and the timings are noted in the PR description.
- [x] 5.3 Run `openspec validate import-parallel-fedora-metadata --strict` after any edit to these artifacts. Verify: validation passes.

## Workflow follow-up

- Archive the change after the PR is merged and the specs are synced.

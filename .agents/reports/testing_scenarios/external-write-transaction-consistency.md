# Consistency of DB transactions with Fedora and DataCite writes — testing scenario

**Key:** `external-write-transaction-consistency` (feature)
**Scope:** How request, cron and test code keep the PostgreSQL transaction consistent with writes to external repositories — the Fedora transaction lifecycle (ordering of the Fedora commit relative to the DB commit, commit failure, request timeouts, conflicts between concurrent writers) and DataCite DOI/IGSN compensation when a request transaction is rolled back. It also covers the guard that keeps destructive Fedora integration tests away from production. Driven by #4453 (PR #4520), #4473 (PR #4493), #4454 (PRs #4459, #4547), #4500 (PR #4519), #4219 (PR #4605), #4427 (PRs #4428, #4460) and #4529 case 4 (PR #4549). Most behaviour here is a failure path that cannot be triggered over HTTP without fault injection, so the matrix separates live evidence from code evidence.
**Principle:** Concrete record ids are deliberately not embedded — record states drift. Use the discovery recipes below to find fresh candidates; a verification command may carry an identifier placeholder the recipe fills.

## Durable knowledge

### Environments and endpoints

- Test instance `https://amcr-test.aiscr.cz` (application, Fedora `fcrepo` container, Celery cron); production `https://amcr.aiscr.cz`.
- Logs: application events are shipped to the Kibana index `amcr-*` (the `message` field carries the event name, `logger_name`, `level`, `user_id`); Django tracebacks of HTTP 500 are in the container log `swarm_webamcr_web` (filebeat), not in `amcr-*`.
- File preview: `GET /soubor/stahnout-nahled/<typ>/<ident_cely>/<soubor_id>` reads the thumbnail from Fedora outside any transaction and falls back to the original.
- Document archiving: `POST /dokument/archivovat/<ident_cely>` (document in state `D2`) publishes the DOI; analogous archive/return/delete/detach endpoints exist for `pas`, `arch_z`, `projekt` and `ez`.
- Announcement second step: `POST /oznameni/dokumentace/<ident_cely>` (see `http-500-input-hardening` for its ident checks).

### Architecture and implementation facts

- **Request transactions.** `ATOMIC_REQUESTS = True`. A Fedora transaction (`core.repository_connector.FedoraTransaction`) is opened per write; its result is stored in Redis under `<main record ident>` + `<user id>` (`_save_transaction_result_to_redis`), and `core.middleware.StatusMessageMiddleware` turns it into a success or error message on the next request whose path contains that ident. An `ABORTED` result without a custom `error_message` shows `ZAZNAM_SE_NEPOVEDLO_EDITOVAT`.
- **Commit ordering (#4453 part A).** Signals and views write Fedora metadata inside the DB transaction and close the Fedora transaction with `transaction.on_commit(fedora_transaction.mark_transaction_as_closed)` (`adb/signals.py:36`, `arch_z/signals.py:168` and `:191`, `dj/signals.py:111`, `dokument/signals.py:261`, `heslar/signals.py:158` and `:227`, views in `dokument`, `core`, `adb`, `dj`, `uzivatel/admin.py`). `User.save_metadata(close_transaction=True)` defers the same way (`uzivatel/models.py`). `api/views.py`, `fedora_management/views.py` and `pid/views.py` intentionally keep the synchronous close because their error branches catch a failed commit directly.
- **Post-commit metadata writes (#4453 part B, not changed).** Several `post_save` handlers still schedule the whole Fedora metadata write after the DB commit, e.g. `dokument/signals.py:143`, `ez/signals.py:54`, `heslar/signals.py:69`, `notifikace_projekty/signals.py:23`, `uzivatel/signals.py:153` (`transaction.on_commit(lambda: …save_metadata(fedora_transaction, close_transaction=True))`). A Fedora failure there happens after the DB commit.
- **Commit failure (#4473).** `FedoraTransactionCommitFailedError` subclasses `FedoraError` (`core/repository_connector.py:3070`) and carries the transaction. `ErrorMiddleware.process_exception` rolls back `exception.fedora_transaction` and renders `fedora_error.html` with status 500; `fedora_management.decorators.handle_fedora_error` rolls back, maps `FedoraNoResponseError` → 503 and `FedoraUpdatedByAnotherTransactionError` → 409 with a message, and re-raises other `FedoraError`s to the middleware. API views use `_rollback_fedora_transaction` (`api/views.py:156`), which tolerates a missing, inactive or failing transaction, and release the record lock in every error branch.
- **Timeouts (#4454).** Every Fedora request carries `(connect, read)` from `_get_fedora_timeout` (`core/repository_connector.py:356`): content transfers and the transaction commit use `FEDORA_CONTENT_READ_TIMEOUT` (default 600 s), GETs outside a transaction use `FEDORA_GET_READ_TIMEOUT` (60 s), everything else `FEDORA_READ_TIMEOUT` (300 s); connect is `FEDORA_CONNECT_TIMEOUT` (10 s). All four are `get_secret` keys (`webclient/settings/base.py:738-741`). A GET failure raises `FedoraNoResponseError` instead of returning `None`; write timeouts become `FedoraNoResponseError`, commit/rollback failures `FedoraTransactionCommitFailedError`. Not introduced (deliberately, per the issue thread): `idle_in_transaction_session_timeout`, uWSGI `harakiri`, a shorter `fcrepo.session.timeout` (1 h), 409 retry in request paths.
- **Cron conflicts (#4500).** `cron.zamek.cron_task_lock(key)` takes a session-level PostgreSQL advisory lock with `pg_try_advisory_lock` (non-blocking, no TTL, released in `finally` or on connection loss). Keys: `372_004_101` personal data of cancelled projects, `_102` reporter data after ten years, `_103` cancel old projects, `_104` delete unsubmitted projects. A second concurrent run logs `<prefix>.do.already_running` and returns. Each project is processed in its own `transaction.atomic()` with `select_for_update(nowait=True)`; a locked row is skipped (`.do.project.locked_skipped`); a Fedora 409 is retried up to 3 times with a 5 s × attempt delay (`.do.project.conflict_retry`), then logged (`.do.project.error`) and the run continues; a lost DB connection ends the run (`.do.project.connection_lost`).
- **DataCite compensation (#4219).** In every handler named by the issue, the DOI/IGSN compensation (`doi_hide`, `doi_update`, `igsn_update`, `igsn_publish`, `igsn_lokalita_*`) now runs **before** `transaction.set_rollback(True)`, mostly after a nested `transaction.atomic()` savepoint has rolled back, so no ORM access follows `set_rollback`. `dokument.archivovat` and `arch_z.archivovat` restore the original `ident_cely` before the Fedora rollback so that the ABORTED message is found on the detail page the response redirects to. No handler adds its own `messages.add_message`; the refusal message comes from the Fedora rollback via Redis.
- **Announcement 409 (#4529 case 4).** `OznameniDokumentaceView.post` wraps `set_oznameny()` and `save()` in `transaction.atomic()`; `FedoraUpdatedByAnotherTransactionError` rolls back the Fedora transaction, adds `ZAZNAM_SE_NEPOVEDLO_EDITOVAT` and redirects back to the step (no retry). Event `oznameni.views.index.second_part.another_transaction` (INFO).
- **Integration-test guard (#4427).** `core.tests.integration.require_integration_environment(base_url)` (`webclient/core/tests/integration.py:33`) requires `settings.FEDORA_INTEGRATION_TESTS is True` (a `get_secret` switch, default false since #4460) and an application origin that is `https://amcr-test.aiscr.cz` or a loopback origin with `DEBUG=True`. The Fedora integration modules pass `SITE_URL` to it, but then write to `FedoraRepositoryConnector.get_base_url()`, built from the separate `FEDORA_PROTOCOL`, `FEDORA_SERVER_HOSTNAME`, `FEDORA_PORT_NUMBER` and `FEDORA_SERVER_NAME` secrets, with the `FEDORA_ADMIN_USER` credentials. The Fedora endpoint itself is not checked.
- **Tests.** The PRs add mock-based `SimpleTestCase` modules: `core/tests/test_fedora_commit_after_db_commit.py`, `core/tests/test_smazat_deleted_count.py`, `core/tests/test_soubor_delete_concurrent.py`, `core/tests/test_fedora_timeout.py`, `api/tests/test_api.py` (`SamostatnyNalezEvidencniCisloPatchViewTests`, `RollbackFedoraTransactionHelperTests`), `cron/tests/test_project_data_deletion_tasks.py`, `projekt/tests/test_vratit_navrh_zruseni_lock.py`, `core/tests/test_doi_compensation_before_set_rollback.py`, `dokument/tests/test_fedora_recovery_order.py`, `core/tests/test_neosetrene_vstupy_4529.py`. No CI workflow executes them, and none reproduces real concurrency or a real `TransactionManagementError`.

### Feature or entity model

| Failure | Expected handling at the deployed build |
| --- | --- |
| Fedora commit fails after the DB work (timeout, non-2xx) | Fedora rollback, DB rollback (`ATOMIC_REQUESTS`), `fedora_error.html` (500) or a JSON 500 in the API; API record lock released. |
| Fedora hangs on a read for display | GET aborted after 60 s (`FEDORA_GET_READ_TIMEOUT`); preview falls back to the original once, then 404 — worker free after ≤ 2 × 60 s. |
| Fedora hangs inside a write transaction | 300 s per request (`FEDORA_READ_TIMEOUT`), 600 s for content and commit; then `FedoraNoResponseError` → 503 message via `handle_fedora_error` or the error page. |
| Fedora 409 (resource held by another transaction) | Request views with `handle_fedora_error`: 409 message; announcement: message and redirect; cron: retry ×3, then skip the project. |
| Two runs of the same cron task overlap | The second run exits at once (`already_running`). |
| DataCite rejects a DOI/IGSN write during archive/return/delete/detach | Compensation, Fedora rollback, DB rollback; JSON redirect to the detail page, record keeps its state, the ABORTED message appears there. |
| Fedora failure in a post-commit metadata write (part B) | Not handled by this change set: DB already committed, Fedora left behind, error page. |

### Discovery recipes

1. Preview candidate: open any list a role can read (e.g. `/pas/vyber` as badatel), open record details from it until one renders `/soubor/stahnout-nahled/<typ>/<ident>/<id>` links; use that link.
2. Archive candidate for #4219: as archivář, find a document in state `D2` (sent) through the document list filtered by state; the archive dialog posts to `/dokument/archivovat/<ident>`.
3. API lock candidate for #4473: follow the discovery recipes of `pas-upload-foto-size-limit` to obtain a token and a PAS record, then use the evidence-number PATCH endpoint; a second call while the first holds the lock answers 429 `record_locked`.
4. Cron evidence for #4500: in Kibana, `message.keyword : core.cron.delete_personal_data_canceled_projects*` on the test host over the period since the last deployment; count per `message` value.
5. Announcement 409 evidence for #4529 case 4: `message.keyword : "oznameni.views.index.second_part.another_transaction"` or the connector event `core_repository_connector._send_request.response.another_transaction_error` with `url : *oznameni*`.

### Verification commands

- Preview timing: `curl -sS -b <jar> -o /dev/null -w '%{http_code} %{content_type} %{time_total}\n' "$BASE/soubor/stahnout-nahled/<TYP>/<IDENT>/<ID>"`.
- Fault injection (operator only, disrupts the test instance): `docker pause fcrepo` / `docker unpause fcrepo` on the test host, then repeat the preview command or a write.
- DataCite rejection (operator only): set `DIGIARCHIV_PURL` and `OAI_PURL` to `""` in the test secrets (issue reproduction), archive a `D2` document, restore the values.
- Static checks: `grep -n "mark_transaction_as_closed" webclient/*/signals.py webclient/*/views.py` and `grep -n "on_commit(lambda" webclient/*/signals.py` show the remaining synchronous and post-commit sites.

## Current verification (2026-12-20, https://amcr-test.aiscr.cz, build at or after `a7ddfd2cd`; code at `21fe60411`)

Every implementation PR listed above is in the deployed build (static and template fingerprints; see `view-access-control`) and on `main` as v2.0.0-alpha.4.

### Verified behaviour matrix

| Issue | Capability | Evidence | Result |
| --- | --- | --- | --- |
| #4454 | Preview read outside a transaction with Fedora healthy | live (badatel, 3 runs) | 200 `image/png` in 0.20–0.27 s. |
| #4454 | Timeout classes and defaults (`FEDORA_GET_READ_TIMEOUT` 60 s outside transactions, 300 s in transactions, 600 s content/commit, connect 10 s) | code | Present as described; GET failures raise `FedoraNoResponseError`. |
| #4454 | Preview with Fedora paused ends within ≤ 2 × 60 s | — | Maintainer-assisted. The issue thread records the same test on 2026-11-23 with the earlier 300 s value (worker freed after 600 s); the 60 s change of #4547 has not been exercised live. |
| #4473 | Commit failure is a `FedoraError`, rolled back by the decorator, middleware and API helper | code | Present; the evidence-number PATCH and the photo upload release the record lock in each error branch (lock-release test exists for PATCH only); the XML import holds no record lock and uses the same rollback helper. |
| #4473 | Lock released after a real commit failure | — | Maintainer-assisted (needs Fedora fault injection). |
| #4453 | Part A: Fedora close deferred to `on_commit` at every signal and view site named by the issue except API, fedora_management and PID (kept synchronous by design) | code | Present. |
| #4453 | Part B: post-commit metadata writes moved into the transaction or after `save_m2m()` | code | Not implemented — see D01. |
| #4500 | Advisory lock per cron task, row lock `NOWAIT` per project, 409 retry | code | Present. |
| #4500 | Behaviour on test since 2026-12-02 | Kibana (operator) | 320,358 events of the task prefix; none `.do.already_running`, `.do.project.locked_skipped`, `.do.project.conflict_retry`, `.do.project.error`, `.do.error` or `.do.project.connection_lost`. No conflict recurred; no overlapping run occurred, so the lock has not been exercised live. |
| #4219 | Compensation before `set_rollback(True)` in all 16 handlers named by the issue and its 2026-10-29 comment, incl. `arch_z.vratit` | code | Present; no ORM access after `set_rollback` in the handlers read. |
| #4219 | User sees the refusal; document stays `D2` | code | ABORTED transaction result → generic `ZAZNAM_SE_NEPOVEDLO_EDITOVAT` on the detail page; DB rolled back. Live run maintainer-assisted (needs a DataCite rejection). |
| #4219 | Tests without live DataCite for the handlers in scope | code | Present for every handler except `ExterniZdrojPotvrditView` — see D03. |
| #4529 case 4 | 409 in the announcement gives a message and redirect, not 500 | code | Present. |
| #4529 case 4 | Recurrence on test since 2026-12-02 | Kibana (operator) | None found. |
| #4427 | Destructive Fedora tests are opt-in (`FEDORA_INTEGRATION_TESTS` from `get_secret`, default false) and refuse application origins other than the test instance or a DEBUG loopback | code | Present. |
| #4427 | Guard against running against the production Fedora | code | Not enforced — see D02. |
| all | Regression tests | code | Present (modules above); not executed in this run and not executed by CI. |

### Known defects

- `external-write-transaction-consistency-D01` (Medium, #4453): part B of the issue is not implemented. `post_save` handlers still write Fedora metadata after the DB commit (e.g. `dokument/signals.py:143`, `ez/signals.py:54`, `heslar/signals.py:69`, `notifikace_projekty/signals.py:23`, `uzivatel/signals.py:153`), so a Fedora failure there still leaves Fedora behind the committed DB and returns an error page. PR #4520 states that it implements part A only; the issue remains the only place tracking B.
- `external-write-transaction-consistency-D02` (Medium, #4427): the guard validates only the application origin (`SITE_URL`), not the Fedora endpoint the tests create, rename and delete records in (`core/tests/integration.py:33-65`; `core/tests/test_fedora_integration_child_walk.py:48` and `:55`, `core/tests/test_fedora_integration_paradata.py:40` and `:47`). A configuration with the switch enabled, `SITE_URL=https://amcr-test.aiscr.cz` and `FEDORA_*` pointing at production passes the guard. The #4460 review recorded the same gap as an unverified documented residual; the docs leave the Fedora target check to the operator.
- `external-write-transaction-consistency-D03` (Low, #4219): the `(DoiWriteError, FedoraError)` handler of `ExterniZdrojPotvrditView` (`ez/views.py:587-601`), listed in the issue scope, has no test, while acceptance criterion 5 asks for analogous coverage of every handler in scope.

### Corrections made during this run

- None.

### Pre-existing observations

- No CI workflow runs `manage.py test`; pull requests get CodeQL, GitGuardian and pre-commit only, and `run-tests.yml` is a manually dispatched Selenium run. The mock-based regression modules of all seven issues have no recorded execution, and the workstation cannot run them (no GDAL).
- The cause of the overlapping cron runs reported in #4500 (a run at about 18:00 that nobody started by hand, then the scheduled 20:30 run) was not established by the issue thread or PR #4519; the advisory lock makes a repeat harmless but does not explain it.
- `arch_z.views.vratit` still catches `Exception` broadly around its body; the issue thread chose to include it with the same compensation order, which is present.

## Verification log

| Date | Instance / build verified | What changed |
| --- | --- | --- |
| 2026-12-20 | https://amcr-test.aiscr.cz (build ≥ `a7ddfd2cd`), code at `21fe60411`, Kibana `amcr-*` (operator) | First run: seven issues checked against code and live smoke tests; D01–D03 recorded; fault-injection checks left maintainer-assisted. |

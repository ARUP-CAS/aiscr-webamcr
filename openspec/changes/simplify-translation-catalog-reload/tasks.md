# Tasks

## 1. Publish catalog revisions

- [x] 1.1 Add the shared revision writer. Verify that every successful publication gets a distinct revision, that the record is replaced atomically, and that a failed replacement leaves the prior record readable.
- [x] 1.2 Publish a revision after `import_translation_catalog` completes the compiled catalog replacement. Extend import tests to verify that import and backup restoration publish a revision and that failed compilation or replacement preserves the previous revision.
- [x] 1.3 Publish after Rosetta confirms a successful save and compilation of the selected runtime catalog. Extend the edit-view tests to verify that a real edit publishes the revision and that a stale target, rejected edit, or failed compilation leaves the previous revision in place.
- [x] 1.4 Publish once after `scripts/entrypoint.sh` has installed the Czech and English catalogs. Exercise startup publication with both languages in a disposable volume, including a failed build of the second language. Verify that the runtime user can update the record and Celery can read it in the supported layouts.
- [x] 1.5 Update the Rosetta and deployment guidance in `preklady.rst` and `administrace.rst`. Verify that it explains what to do if a write fails after replacing a catalog, and directs operators to redeploy after manual binary replacement with any desired persistent text stored in the repository `.po`.

## 2. Adopt revisions in web and Celery

- [x] 2.1 Gate catalog loading on the publication record at the existing per-process interval. Instrument the unchanged request path over two eligible checks to verify a single record metadata lookup per interval and zero per-catalog metadata checks. Test legacy startup without a record, rapid successive revisions, and the existing disabled and immediate-check settings.
- [x] 2.2 Reuse catalog stability checks and restore the old translations if a published revision cannot be adopted. Test a malformed catalog, a concurrent publication, a transient failure that recovers on the same revision, and a fresh revision that bypasses the failed revision's cooldown.
- [x] 2.3 Wire adoption before request locale activation and before Celery task execution. Verify that a Czech or English request keeps its selected language and that both parts of the notification footer render from the adopted catalogs. Update the operator guidance with adoption and retry timing and regenerate the changed module pages where applicable.

## 3. Verify across processes and close out validation

- [x] 3.1 Run the focused translation suites and a multi-process acceptance probe covering import, individual Rosetta edit, and startup publication with already-warmed web and Celery processes. Verify observable responses and an internally rendered notification in both languages, then record the fixture and outcomes.
- [x] 3.2 Run `npm run openspec:validate` after the last artifact edit and run the repository's pre-commit checks for the implementation diff. Record the results against this change.

## 4. Move web adoption out of HTTP requests

- [x] 4.1 Wire the shared revision to a uWSGI directory watch and register adoption for startup and worker signals. Exercise the pinned uWSGI configuration with `enable-threads = false`. Verify two successive publications reach every warmed worker without HTTP traffic or worker restarts, and a newly forked worker loads the current revision before serving requests.
- [x] 4.2 Add slow uWSGI background reconciliation and reuse the catalog load safeguards and retry cooldown. In the uWSGI fixture, suppress the publication event for an idle worker and verify recovery on the timer. Verify recovery from a transient failure on the same revision and prompt adoption of a fresh revision after a failed attempt.
- [x] 4.3 Remove the translation reload middleware and its Django registration. Replace the former metadata-only request assertion with instrumentation proving zero reload calls, revision lookups or reload-lock acquisitions while handling ordinary requests across recovery intervals. Verify Czech and English requests continue using the selected language and the Celery task hook adopts a new revision in its notification output.
- [x] 4.4 Update operator documentation for web publication, background recovery and the Celery task interval. Regenerate affected module docs, run the focused translation suites and the multi-worker probe, and run pre-commit and OpenSpec validation after the final artifact edits. Record the results against this change.

## 5. Address the PR review

- [x] 5.1 Make a revision-write filesystem error after both catalog installations warn and allow startup. Exercise the entrypoint on a disposable locale volume with the revision write forced to fail. Verify that startup can continue with both installed languages and that a failed build or installation still stops startup. [Review F1](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787078)
- [x] 5.2 Give Rosetta imports a distinct outcome for a successful catalog write followed by a failed revision write. Update the localized publication error used by imports and edits to direct the operator to export and re-import the saved catalog after addressing the cause. Verify preservation of the saved files, import backup, and previous revision on the error path, then verify that re-import publishes a new revision. [Review F3](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787087)
- [x] 5.3 Skip publication after an individual Rosetta save only when the effective compiled translations are equivalent. Exercise an unchanged `Save and translate next block`, a real edit, and successful compilation when the previous binary is unavailable. Cover plural and fuzzy changes that affect compiled lookups and retain the failed-compilation regression. [Review F7](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787098)
- [x] 5.4 Add a regression for the chosen revision metadata failure behavior. Verify that a continuing lookup error warns once and preserves the previous catalogs, and that a newly readable revision can be adopted at the next eligible check. Verify that the five-minute cooldown still limits reloading an identified failed revision. [Review F4](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787092)
- [x] 5.5 Run the zero-reload regression through the configured Django middleware chain with a fixture view. Stub unrelated service dependencies while preserving the middleware under test. Exercise Czech and English request language selection with a pending revision and verify that the reload, metadata, and lock assertions detect an intentional reload call in the request chain. [Review F6](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787096)
- [x] 5.6 Align the three stale extraction references for the two restart messages and the account deletion message with their source lines in both catalogs. [Review F5](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787094)
- [x] 5.7 Document coordinated web and Celery rollback and the recovery steps for failed publication or manual binary replacement in the administration guide. Link to that procedure from the translations guide. [Review F2](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787083) · [Review F8](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#pullrequestreview-6213149513)
- [x] 5.8 Rerun the focused Django tests and pinned uWSGI and Celery probe. Verify that a real edit and a re-import reach running consumers and that an unchanged edit leaves the revision in place. Regenerate affected module docs and run `msgfmt --check-format` for both catalogs, pre-commit, and OpenSpec validation after the final artifact edits. Record the results against this change.

## 6. Address the second PR review

- [x] 6.1 Require a known unchanged shared revision as well as equivalent compiled translations before an individual Rosetta save skips publication. Read the selected locale root's revision before Rosetta loads the catalog and after it compiles the save. Interleave a real import after Rosetta loads its source and before it writes, then verify that the save publishes a fresh revision and consumers on either earlier revision converge. Cover a stable revision with an unchanged save and a missing or unreadable revision record. [Review F9](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4819687194)
- [x] 6.2 Align the extraction reference for `common.message.CHYBA_SPOJENI_REPOZITAR.text` in both source catalogs with the string literal in `core/message_constants.py`. Verify the affected references and run `msgfmt --check-format` for both catalogs. [Review F10](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#pullrequestreview-6214180056)
- [x] 6.3 Rerun the focused Rosetta and translation suites and record the overlap regression results. Regenerate affected module docs and run scoped pre-commit and OpenSpec validation after the final artifact edits.

## Verification of the publication and task-hook baseline

- The 83 focused Django translation and Rosetta tests passed with the repository's pinned test requirements in a disposable Python 3.12.15 container. Both source catalogs passed `msgfmt --check-format`.
- The startup probe ran the catalog section of the entrypoint on a disposable locale tree as UID 1000. Both languages compiled, a forced failure in the English build preserved the prior revision, and a separate process could read the record.
- Two warmed Django request processes and a separate Celery worker rendered the expected Czech and English text after a Czech catalog import, an English edit through the Rosetta form, and startup publication of both catalogs. The notification used the application template with an in-memory Celery broker and result backend. The fixture disconnected the unrelated Redis-backed worker health metric.
- The pre-commit checks for the implementation diff, repository-wide OpenSpec validation, strict validation of this change, and `git diff --check` passed.

## Verification of worker-side web adoption

- The 78 focused Django translation and Rosetta tests passed with the pinned test requirements in a disposable Python 3.12.15 container. The operator guidance and generated core module pages describe the worker lifecycle and timing.
- The integration fixture used uWSGI 2.0.31 with the repository ini, two workers, `enable-threads = false`, disposable endpoints, and an instrumented Django WSGI application. Both warmed workers adopted a real Rosetta Czech import and English edit while idle and kept their PIDs. A replacement worker refreshed the master's inherited catalogs before its first request. The startup publication refreshed both languages in the existing web workers and a separate Celery worker rendering the application notification template.
- With the directory watch suppressed and a one-second recovery timer, both idle workers adopted a missed publication. They kept the previously loaded catalogs through a simulated read error and retried the same revision after a fixture-shortened four-second cooldown. They accepted a newer revision during the cooldown after a malformed catalog. Separate runs confirmed that interval `0` keeps the 60-second web recovery timer and interval `None` disables automatic adoption.
- Instrumentation measured zero reload calls, revision metadata lookups, and reload-lock acquisitions inside the fixture's Czech and English HTTP requests before and after two recovery ticks. Responses used the selected language and the loaded catalog values. The fixture used the locale middleware selected from the configuration. Task 5.5 covers the full configured middleware chain in the regression suite.
- Both source catalogs passed `msgfmt --check-format`. The scoped pre-commit checks, repository-wide OpenSpec validation, strict change validation, and `git diff --check` passed.

## Verification of the review follow-up

- The catalog section of the entrypoint ran as UID 1000 against disposable locale trees. Both catalogs installed and the script reached the uWSGI launch step when the revision write failed. The prior revision remained readable. A forced English build error and a forced installation error each stopped startup. The fixture stubbed unrelated startup services and the launch command.
- The 83 focused Django translation and Rosetta tests passed with the pinned test dependencies in a Python 3.12.15 container. The configured middleware regression passed for Czech and English requests with a revision awaiting adoption. Separate counterchecks confirmed that it failed for an injected reload call, revision lookup, or reload-lock acquisition.
- With uWSGI 2.0.31, two workers, and `enable-threads = false`, real Rosetta edits and imports reached already-running web and Celery processes. An unchanged save rewrote the binary headers and retained the revision. After a forced publication error, the same processes kept their prior translations, then adopted the saved catalog after it was exported from Rosetta and re-imported.
- A second uWSGI run recovered a missed watch event and retried a failed load after a fixture-shortened cooldown. It accepted a new revision during cooldown. Czech and English requests through the configured middleware performed zero reload calls, revision lookups, or reload-lock acquisitions across two recovery ticks. The fixture stubbed unrelated Redis and database lookups.
- The core module pages were regenerated. Both catalogs passed `msgfmt --check-format` and the three source reference checks. Scoped pre-commit, strict change validation, repository-wide OpenSpec validation, and `git diff --check` passed.

## Verification of the second review follow-up

- The 85 focused Django translation and Rosetta tests passed with the pinned test dependencies in a disposable Python 3.12.15 container. The edit regressions cover an unchanged save with a stable revision, a missing or unreadable revision record, and a real import after Rosetta has loaded its source catalog.
- In the overlap probe, one Django consumer adopted the intervening import while a second retained the original revision. The editor then wrote its loaded catalog and published a new revision. Both independent processes adopted the final catalog. A countercheck that hid the intervening revision from the editor left those consumers using different translations under the same revision.
- The affected core module pages were regenerated. The five extraction references affected by the original insertion matched their source literals in each catalog, and both catalogs passed `msgfmt --check-format`.
- Scoped pre-commit, strict change validation, repository-wide OpenSpec validation, and `git diff --check` passed.

## Workflow follow-up

- Preview any later spec sync before applying it as a separately authorized close-out operation.

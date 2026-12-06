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

## Verification of the publication and task-hook baseline

- The 83 focused Django translation and Rosetta tests passed with the repository's pinned test requirements in a disposable Python 3.12.15 container. Both source catalogs passed `msgfmt --check-format`.
- The startup probe ran the catalog section of the entrypoint on a disposable locale tree as UID 1000. Both languages compiled, a forced failure in the English build preserved the prior revision, and a separate process could read the record.
- Two warmed Django request processes and a separate Celery worker rendered the expected Czech and English text after a Czech catalog import, an English edit through the Rosetta form, and startup publication of both catalogs. The notification used the application template with an in-memory Celery broker and result backend. The fixture disconnected the unrelated Redis-backed worker health metric.
- The pre-commit checks for the implementation diff, repository-wide OpenSpec validation, strict validation of this change, and `git diff --check` passed.

## Verification of worker-side web adoption

- The 78 focused Django translation and Rosetta tests passed with the pinned test requirements in a disposable Python 3.12.15 container. The operator guidance and generated core module pages describe the worker lifecycle and timing.
- The integration fixture used uWSGI 2.0.31 with the repository ini, two workers, `enable-threads = false`, disposable endpoints, and an instrumented Django WSGI application. Both warmed workers adopted a real Rosetta Czech import and English edit while idle and kept their PIDs. A replacement worker refreshed the master's inherited catalogs before its first request. The startup publication refreshed both languages in the existing web workers and a separate Celery worker rendering the application notification template.
- With the directory watch suppressed and a one-second recovery timer, both idle workers adopted a missed publication. They kept the previously loaded catalogs through a simulated read error and retried the same revision after a fixture-shortened four-second cooldown. They accepted a newer revision during the cooldown after a malformed catalog. Separate runs confirmed that interval `0` keeps the 60-second web recovery timer and interval `None` disables automatic adoption.
- Instrumentation measured zero reload calls, revision metadata lookups, and reload-lock acquisitions inside Czech and English HTTP requests before and after two recovery ticks. Responses used the selected language and the loaded catalog values.
- Both source catalogs passed `msgfmt --check-format`. The scoped pre-commit checks, repository-wide OpenSpec validation, strict change validation, and `git diff --check` passed.

## Workflow follow-up

- Preview any later spec sync before applying it as a separately authorized close-out operation.

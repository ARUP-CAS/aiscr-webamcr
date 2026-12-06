# Tasks

## 1. Publish catalog revisions

- [ ] 1.1 Add the shared revision writer. Verify that every successful publication gets a distinct revision, that the record is replaced atomically, and that a failed replacement leaves the prior record readable.
- [ ] 1.2 Publish a revision after `import_translation_catalog` completes the compiled catalog replacement. Extend import tests to verify that import and backup restoration publish a revision and that failed compilation or replacement preserves the previous revision.
- [ ] 1.3 Publish after Rosetta confirms a successful save and compilation of the selected runtime catalog. Extend the edit-view tests to verify that a real edit publishes the revision and that a stale target, rejected edit, or failed compilation leaves the previous revision in place.
- [ ] 1.4 Publish once after `scripts/entrypoint.sh` has installed the Czech and English catalogs. Exercise startup publication with both languages in a disposable volume, including a failed build of the second language. Verify that the runtime user can update the record and Celery can read it in the supported layouts.
- [ ] 1.5 Update the Rosetta and deployment guidance in `preklady.rst` and `administrace.rst`. Verify that it explains what to do if a write fails after replacing a catalog, and directs operators to redeploy after manual binary replacement with any desired persistent text stored in the repository `.po`.

## 2. Adopt revisions in web and Celery

- [ ] 2.1 Gate catalog loading on the publication record at the existing per-process interval. Instrument the unchanged request path over two eligible checks to verify a single record metadata lookup per interval and zero per-catalog metadata checks. Test legacy startup without a record, rapid successive revisions, and the existing disabled and immediate-check settings.
- [ ] 2.2 Reuse catalog stability checks and restore the old translations if a published revision cannot be adopted. Test a malformed catalog, a concurrent publication, a transient failure that recovers on the same revision, and a fresh revision that bypasses the failed revision's cooldown.
- [ ] 2.3 Wire adoption before request locale activation and before Celery task execution. Verify that a Czech or English request keeps its selected language and that both parts of the notification footer render from the adopted catalogs. Update the operator guidance with adoption and retry timing and regenerate the changed module pages where applicable.

## 3. Verify across processes and close out validation

- [ ] 3.1 Run the focused translation suites and a multi-process acceptance probe covering import, individual Rosetta edit, and startup publication with already-warmed web and Celery processes. Verify observable responses and an internally rendered notification in both languages, then record the fixture and outcomes.
- [ ] 3.2 Run `npm run openspec:validate` after the last artifact edit and run the repository's pre-commit checks for the implementation diff. Record the results against this change.

## Workflow follow-up

- Preview any later spec sync before applying it as a separately authorized close-out operation.

# Tasks

## 1. Export definitions and drift check

- [x] 1.1 Add the basic export queries under the new module's `sql/` directory (design D1): the 53 queries of the attachment's `zakladni` variant without `ORDER BY`, with `heslar_dokument_typ_material_rada.sql` replaced by `heslar_dokument_typ_material.sql` for the 2.0 schema; verify the directory holds one file per import key except `distribution` and `paradata`, plus the nine reference tables.
- [x] 1.2 Add the table manifest as TOML (design D1): table kind, primary keys taken from the mappers' `primary_key` for import tables and declared for reference tables, declared foreign keys, the declared extra columns of `soubory`, and `distribution` and `paradata` as classes without a database model; verify a unit test that every foreign key in the manifest names a declared table and one of its columns.
- [x] 1.3 Move the INSERT column set of `_check_column_structure` (`webclient/core/import_data_mappers.py:1913-1915`) into a class method that the check calls (design D10), with a Czech Sphinx docstring; verify `manage.py test core` passes with the existing import tests unchanged.
- [x] 1.4 Add the drift check as the plain-Python hook `scripts/check_db_copy_drift.py` and register it in `.pre-commit-config.yaml` (design D10); verify it passes on the definitions from 1.1, and on deliberately broken copies in a temporary directory fails with the class and column named for a missing column and for an undeclared extra column, fails for an unmatched definition such as `heslar_dokument_typ_material_rada`, accepts the `soubory` extras and ignores `distribution` and `paradata`; verify `pre-commit run --all-files` runs the hook.
- [x] 1.5 Add the extended views under `views/` (design D1), rewriting the `rozsireny` labels as joins over the basic tables and correcting `zlicence_pom` to `licence_pom`; verify the hook parses every view and confirms each view selects every column of its base table.
- [x] 1.6 Add a `SimpleTestCase` comparing the hook's static column derivation with the runtime INSERT column set from 1.3 for every registered import class (design D10); verify it passes in the local Docker test environment.

## 2. Settings and secret

- [x] 2.1 Validate the copy settings item in `CustomAdminSettings.clean` (`webclient/core/setting_models.py:23`, design D2): known keys and types, `HH:MM` refresh time, parallel connections at least 1, and rejection of any key naming a password or secret; verify unit tests for a valid item, an unknown key, a password key and a malformed time.
- [x] 2.2 Add the connection helpers (design D2, D3): writer password through `get_secret` under the new `db_conf` key, the production connection from `DATABASES["default"]` without the `statement_timeout` option, and the target connection from the settings; verify unit tests that a missing secret fails with an error naming the key and no value, and that the production connection parameters carry no `statement_timeout`.
- [x] 2.3 Add the new key with a placeholder to `webclient/webclient/settings/sample_secrets_db.json` and describe the target-server prerequisites of the design's migration plan in the Czech docstring of the module; verify the sample file is valid JSON and contains the key.

## 3. Refresh pipeline

- [x] 3.1 Implement the snapshot read (design D3): leader transaction `REPEATABLE READ READ ONLY`, `pg_export_snapshot()`, worker connections with `SET TRANSACTION SNAPSHOT`, longest table first; verify an integration test with a small fixture manifest that rows inserted after the snapshot was exported appear in no loaded table.
- [x] 3.2 Implement the load into a staging schema (design D4): column types from a zero-row execution, streamed `COPY` through a bounded pipe, primary keys, foreign keys, indexes on foreign-key columns, views and the metadata table; verify integration tests with the fixture manifest for table names, column types, row counts, keys and metadata, and that a foreign-key violation fails the load.
- [x] 3.3 Implement publication by schema rename with grants and retired-schema cleanup (design D5); verify integration tests that a second connection reads the previous version while a load runs and the new version after it, and that a failed load leaves `aktualni` unchanged and removes the staging schema.
- [x] 3.4 Take the import lock with a `db_copy:` token, keep it alive from a heartbeat and release it by token (design D7); verify tests that a copy job does not start while an import holds the lock, that a second copy job does not start, and that a lost lock aborts the job and drops its staging schema.
- [x] 3.5 Handle insufficient-resources errors (SQLSTATE class `53`, design D6) with an error-level log, a failure status and staging cleanup; verify a test that simulates `53100` and checks the log level, the stored reason and that `aktualni` is unchanged.
- [x] 3.6 Sync reader access after every publish (design D9): grants on the published schema, membership granted to listed existing accounts and revoked from unlisted members, warnings for listed accounts that do not exist; verify integration tests that create and drop their own roles, including a revoke after an account leaves the list.
- [x] 3.7 Regenerate the module documentation with `docs/generate_module_docs.py`; verify the diff is limited to the pages of the new module and of the changed modules.

## 4. Snapshots and schedule

- [x] 4.1 Add snapshot creation through the same pipeline with name validation (design D6); verify tests that a valid name creates a schema with every table and view while `aktualni` stays unchanged, and that invalid, reserved and existing names are rejected with the reason and nothing created.
- [x] 4.2 Add snapshot deletion with a lock timeout (design D6); verify tests that deletion removes only the named schema and that a snapshot held by another connection is reported as busy.
- [x] 4.3 Add the beat tick entry to `CELERY_BEAT_SCHEDULE` (`webclient/webclient/settings/base.py:687`) and its due logic (design D8); verify unit tests with a frozen clock: due after the configured time when the last success is older, not due again the same day, skipped with a log while the lock is held and started by a later tick, and never due without a refresh time.

## 5. Administration

- [x] 5.1 Add the copy page and its actions in the "správa DB" section (`webclient/core/admin_sites.py:100`, `:685`, design D11) with texts in `locale/cs/LC_MESSAGES/django.po` and `locale/en/LC_MESSAGES/django.po`; verify view tests that non-superusers are denied, that an unconfigured copy shows the notice without actions, that actions enqueue the tasks, and that no password appears in the rendered page.
- [x] 5.2 Show a distinct message on the bulk-import page when a copy job holds the import lock (`webclient/core/admin_sites.py:482`, design D7); verify a view test with a `db_copy:` token in the lock.
- [x] 5.3 Regenerate the module documentation and run `pre-commit run --all-files`; verify both complete without changes left unstaged by the generators and without failures.

## 6. Verification against TEST data

- [x] 6.1 Run a dry run of the full manifest from TEST (read-only through the maintainer's libpq service) into a local PostGIS; verify every declared primary and foreign key holds and every view is queryable, or remove a failing key from the manifest with the reason recorded there, and record the measured durations in `design.md` (Open Questions).
- [x] 6.2 Run `manage.py test core cron heslar` on the committed and the working tree in the local Docker test environment; verify the working tree adds no failing test (without Fedora the suite cannot pass in full locally; the full run is part of the operator follow-up).

## 7. Review fixes

Review: [ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6153033110) at `17137f9fb`; each task names the review findings it answers.

- [x] 7.1 Make lock release independent of status bookkeeping in `webclient/core/db_copy/jobs.py` (design D7; `LOCK-CLEANUP`, `RUNNING-OWNERSHIP`): open the protected region right after the lock is acquired, release the lock in an inner `finally` after the status cleanup, store the lock token in the running status and clear it with `RedisConnector.delete_if_value_matches`; verify tests that inject a Redis failure into the initial status write and into the final status removal and assert that the heartbeat stops and the lock is released, and that a stale job does not clear a successor's running status.
- [x] 7.2 Show a running copy job from the lock holder and renew the running status from the heartbeat (design D7, D11; `RUNNING-TTL`); verify a view test that a `db_copy:` lock without a running status shows the job as running with the actions disabled, and a unit test that the heartbeat renews the status TTL.
- [x] 7.3 Synchronize reader access at the start of every refresh and snapshot instead of after publication, grant the current reader role `USAGE` and `SELECT` on every marked schema, and describe the change of reader role for IT administrators in the Czech docstring of `core.db_copy.access` (design D9; `READER-REVOCATION-ON-FAILURE`, `POST-PUBLICATION-ACCESS-SYNC`, `READER-ROLE-ROTATION`); verify integration tests that a removed account loses access when the following load fails, that a failing synchronization fails the job before production is read and leaves `aktualni` unchanged, and that after the reader role changes in the settings the new role reads an existing snapshot.
- [x] 7.4 Mark copy schemas and act only on marked ones (design D12; `SCHEMA-OWNERSHIP`): create each staging schema and its `amcr-db-copy` comment in one transaction, and restrict the snapshot list, the rename of `aktualni`, snapshot deletion, the cleanup of staging and retired schemas and the grants of 7.3 to marked schemas; verify integration tests that an unmarked schema is not listed, cannot be deleted through `jobs.delete_snapshot`, survives a refresh and its cleanup, and that an unmarked `aktualni` fails the refresh with a reason and stays unchanged.
- [x] 7.5 Drop the marked staging and retired schemas of interrupted jobs at the start of every refresh and snapshot, with the lock timeout (design D12; `ORPHAN-STAGING`); verify an integration test that a marked staging schema left by a simulated killed job is gone after the next refresh, and that an unmarked schema with the staging prefix stays.
- [x] 7.6 Treat the publication commit as success (design D5; `RETIRED-CLEANUP-OUTCOME`): a failure to drop retired schemas after the commit is logged as a warning and added to the job's warnings; verify a test that injects an error into the post-commit cleanup and asserts a successful outcome with the warning, the new version published and no stored failure.
- [x] 7.7 Record the day of every started scheduled refresh and read only the rolling metadata in the tick (design D8; `SCHEDULED-FAILURE-RETRY`, `PERF-OVERVIEW-SCHEDULER`); verify frozen-clock tests that a started scheduled refresh that fails is not attempted again the same day and is due the next day, that a refresh that could not start (busy lock, missing settings) is retried by a later tick, and that the tick does not call `target_overview`.
- [x] 7.8 Acquire the target and source connections of `SchemaBuilder.build` inside the protected region and close every acquired one, and build the production connection from the `OPTIONS` of `DATABASES["default"]` overriding only `options` (design D2; `CONNECTION-ACQUISITION-CLEANUP`, `TLS-CONNECTION-CONTROL`); verify a test that a failing source connection closes the target connection, and a unit test that an `sslmode` in `OPTIONS` survives while `statement_timeout` is still overridden.
- [x] 7.9 Isolate the integration fixtures in `webclient/core/tests/test_db_copy_pipeline.py` (`TEST-RESOURCE-PARALLELISM`, `TEST-PARTIAL-SETUP-CLEANUP`): derive the target database and role names from a per-class suffix, and drop in teardown and on a privilege skip only what the fixture created; verify by fault injection after database creation that the database is dropped, and that two fixture classes in one run use distinct names.
- [x] 7.10 Correct the drift docstring to `ImportModelMapper.expected_column_set` (`webclient/core/db_copy/drift.py:210`; `DOC-SYMBOL`); verify no `insert_column_set` remains in the repository.
- [x] 7.11 Regenerate the module documentation with `docs/generate_module_docs.py` and run `pre-commit run --all-files`; verify both complete without unstaged generator changes or failures.
- [x] 7.12 Run `manage.py test core cron heslar` in the local Docker test environment; verify the working tree adds no failing test relative to `17137f9fb`.

## 8. Change close-out

- [x] 8.1 Run `npm run openspec:validate` after the last artifact edit; verify it passes.
- [x] 8.2 Update the usage-log entry for this change in `.agents/reports/usage/`; verify it carries the required fields.

## Workflow follow-up

- Operator-driven deployment and verification on TEST and in production — target server, accounts, network access, the `DB_COPY_PASS` secret, the `db_copy_settings` item, the first refresh, the PgAdmin and ODBC reader check, the snapshot check, the full test run in an environment with Fedora, and the refresh time — are tracked in the [follow-up comment on ARUP-CAS/aiscr-webamcr#4550](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4550#issuecomment-7337528196), outside this change.
- Extend the operator follow-up comment on [ARUP-CAS/aiscr-webamcr#4550](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4550#issuecomment-7337528196) with the rollback order and the change of reader role from the design's Migration Plan.
- Archive the change after the pull request is reviewed and merged into `test`.

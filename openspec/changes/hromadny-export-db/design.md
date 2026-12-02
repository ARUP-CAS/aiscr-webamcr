# Design

Line references are to `da6c3cd84`. Motivation: see `proposal.md` (Why).
Requirements: see `specs/readable-db-copy/spec.md`. All files are created
locally in this repository; nothing here is expected from aiscr-management hub
sync.

## Context

- The export is defined today by the `zakladni` variant of the issue attachment
  (`_SQL.ZIP`): 53 SELECT queries that replace internal IDs with `ident_cely` or
  prefixed keys (`hier-`, `soub-`, `ruian-`…) and write geometries with
  `ST_asText`. The `rozsireny` variant adds a `*_pom` label column beside each
  reference; every label comes from a table that is itself exported (`heslar`,
  `osoby`, `organizace`, RÚIAN, `uzivatele`).
- Static comparison with the import (`webclient/core/import_data_mappers.py`):
  the basic queries produce exactly the columns the import of the same class
  expects, except `soubory`, which adds `path`, `mimetype`, `rozsah`,
  `size_mb`, `sha_512`. The import's INSERT column set is computed inside
  `_check_column_structure` (`:1903-1915`); classes register under their CSV key
  with `ImportModelMapper.register` (`:1577`). `distribution` and `paradata`
  have no database model (`:5218`, `:5481`). Nine queries are reference tables
  with no import class (RÚIAN kraj/okres/katastr, klady SM5/ZM, user groups,
  notification types, login log, notification log).
- `heslar_dokument_typ_material_rada.sql` no longer runs: migration
  `webclient/heslar/migrations/0012_heslardokumenttypmaterial.py` renamed the
  table to `heslar_dokument_typ_material` and dropped `dokument_rada`; the mapper
  is registered as `heslar_dokument_typ_material` (`:2427`).
- Measured on TEST on 2026-12-02 (PostgreSQL 16, 3.71 GB, read-only, one
  `REPEATABLE READ READ ONLY` transaction): 8.1 M rows, about 993 MB of text.
  Server-side execution took 59 s sequentially and 19 s over 4 connections
  sharing one snapshot; `historie` is the longest at 16.5 s. With `work_mem`
  4 MB the queries spilled 1.8 GB to temporary files. Production is reported to
  be of almost the same size, so these figures are taken to hold there too
  (reported, not measured on production).
- The application has one database; both connections (`default`, `urgent`) set
  `statement_timeout=90000` (`webclient/webclient/settings/base.py:157`, `:169`).
  Secrets come from `/run/secrets/db_conf` through `get_secret`
  (`webclient/webclient/settings/base.py:12`); the secret is mounted in the web
  and Celery containers (`docker-compose.yml:10`, `:99`, `:124`).
- Settings that administrators edit live in `CustomAdminSettings`
  (`webclient/core/setting_models.py:10`), a group/id/JSON-text store already
  used for the import directory (`webclient/core/admin_sites.py:401`). Its
  `clean` (`:23`) validates selected groups.
- The bulk import is serialized by the Redis key `IMPORT_DATA_LOCK_KEY`
  (`webclient/core/connectors.py:23`): acquired with `SET NX` and a TTL (`:161`),
  kept alive by `refresh_import_lock` (`:173`), released by token
  (`:224`). The import page reads the key to decide whether an import is
  running (`webclient/core/admin_sites.py:482`).
- Celery beat uses `DatabaseScheduler`, seeded from `CELERY_BEAT_SCHEDULE`
  (`webclient/webclient/settings/base.py:683-697`).
- The "správa DB" admin section lists superuser tools such as the bulk import
  (`webclient/core/admin_sites.py:100-112`); custom admin URLs are added in
  `get_urls` (`:685`).
- The review of the implementation in
  [ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6153033110)
  (head `17137f9fb`) verified 17 defects in the job lifecycle, publication,
  schema handling, reader access, scheduling, connections and test fixtures.
  The maintainer decided on 2026-12-02 to fix all of them in this change; D2,
  D5, D7, D8, D9 and D11 are revised, D12 is new, and the Migration Plan gains
  the rollback order and the change of reader role.

## Goals / Non-Goals

**Goals:**

- One set of export definitions serves the copy and is checked against the
  import, so the two cannot drift apart unnoticed.
- Production is only read, in one consistent snapshot, over a connection that
  does not inherit the application's 90 s statement timeout.
- Readers only ever see complete versions; table names stay stable across
  refreshes, so saved PgAdmin queries and Access links keep working.
- The application changes nothing on the target server beyond the schemas it
  owns, their grants, and membership in one reader role.

**Non-Goals:**

- Incremental or near-real-time refresh; every refresh is a full rebuild.
- Any change to how the bulk import parses or stores data.
- Managing login accounts or passwords on the target server.

## Decisions

### D1 — Export definitions as SQL files plus a table manifest

A new module (working name `webclient/core/db_copy/`) holds:

- `sql/<key>.sql`: one basic query per table, taken from the attachment's
  `zakladni` variant with `ORDER BY` removed. `<key>` is the import key for
  importable classes; `heslar_dokument_typ_material_rada.sql` is replaced by
  `heslar_dokument_typ_material.sql` for the 2.0 schema.
- `views/<key>.sql`: the `rozsireny` labels rewritten as views joining the
  basic tables of the same schema (the attachment's `zlicence_pom` typo becomes
  `licence_pom`).
- A manifest in TOML declaring, per table, whether it is an import table or a
  reference table, its primary key (declared for every table, none for the two
  logs; for import tables the hook requires it to equal the mapper's
  `primary_key`, and the D10 test confirms that against runtime), its
  foreign keys, and any declared extra columns (`soubory`). It also declares
  the import classes without a database model (`distribution`, `paradata`). It
  is plain data so that the drift hook (D10) reads it without Django.

Alternatives considered:

- *Generate the queries from the mappers.* Rejected: mappers describe how a CSV
  row becomes model instances; the reverse joins (correlated lookups, the
  `historie` and `soubory` CTEs over the `*_vazby` tables) are not derivable
  from them.
- *Keep the queries outside the repository.* Rejected: that is how they drifted.
- *Materialized views in production.* Rejected in the issue (option B).

### D2 — Settings in `CustomAdminSettings`, password in server secrets

One settings item (working names: group `db_copy`, id `db_copy_settings`) holds
JSON with the target host, port, database name, writer account, reader role
name, list of reader accounts, daily refresh time (`HH:MM`, absent means no
scheduled refresh) and number of parallel read connections (default 4).
`CustomAdminSettings.clean` validates this item: known keys only, value types,
and rejection of any key that names a password or secret. The writer password
is read with `get_secret` under a new key in `/run/secrets/db_conf`; error
messages name the key, never a value.

The target server sits on the same trusted internal network as the Celery
workers (maintainer decision, 2026-12-02), so the settings carry no TLS options
and both connections use the libpq defaults. The production connection starts
from the `OPTIONS` of `DATABASES["default"]` and overrides only `options`, so a
connection option a deployer adds there (for example `sslmode`) carries over to
the copy job.

Alternatives considered:

- *Password in the settings item.* Rejected by the maintainer: the value is
  readable by every superadmin.
- *A separate secret file.* Possible, but `db_conf` is already mounted in every
  container that runs the jobs; a new key needs no compose change.

### D3 — Read production in one exported snapshot

The job opens its own psycopg2 connection to production with the parameters of
`DATABASES["default"]` but without the `statement_timeout` option, starts a
`REPEATABLE READ READ ONLY` transaction and calls `pg_export_snapshot()`. Up to
the configured number of worker connections each run
`SET TRANSACTION SNAPSHOT` and take tables from a queue, longest first. The
leader transaction stays open until every worker has finished. The
application's own connections are not touched.

Alternatives considered:

- *Sequential read in one connection.* Kept as the degenerate case (one
  connection); measured at 59 s versus 19 s server-side.
- *`pg_dump` of a schema prepared in production.* Rejected: it needs export
  tables or materialized views inside production.

### D4 — Stream each table into a staging schema, then add keys and views

For each table the worker describes the query result (column names and types
from a zero-row execution inside the snapshot, types resolved with
`format_type`), creates the table in a staging schema of the copy database, and
streams `COPY (<query>) TO STDOUT` from production into
`COPY <staging>.<table> FROM STDIN` on the target through a bounded in-memory
pipe — no intermediate file and no full table in memory. When all tables are
loaded, the job adds the manifest's primary keys and foreign keys, indexes the
foreign-key columns, creates the views, and writes two metadata tables:
`_kopie_info` (snapshot time, finish time, duration, application version) and
`_kopie_tabulky` (rows and seconds per table; the next refresh orders tables by
these seconds, longest first).

Alternatives considered:

- *Pull from the target with `postgres_fdw` or `dblink`.* Rejected: production
  credentials and an extension on the target server.
- *Intermediate CSV files.* Rejected: about 1 GB of disk per run plus cleanup,
  for no gain.

### D5 — Publish by renaming schemas

The rolling copy lives in one schema (working name `aktualni`). After a
successful load the job, in one transaction on the target, renames `aktualni`
to a retired name — refusing with a reason if `aktualni` exists without the
marker of D12 — renames the staging schema to `aktualni`, and grants the reader
role `USAGE` on the schema and `SELECT` on its tables and views. Views follow
the rename because they reference tables by identity, not by name. On any
failure before the commit the staging schema is dropped and `aktualni` is
untouched.

The commit of that transaction is the point at which the job has succeeded.
Dropping the retired schema afterwards is best-effort: a failure is logged as a
warning and shown among the job's warnings on the copy page, the job still
counts as successful, and the next refresh or snapshot drops the schema (D12).
A retired schema that a reader still holds is likewise dropped at the next run.

Alternatives considered:

- *One database per version.* Rejected by the maintainer in favour of schemas:
  readers would have to switch databases, and grants and accounts would multiply.
- *Truncate and reload in place.* Rejected: readers would see a partial copy.

### D6 — Named snapshots are schemas, deleted only by hand

A snapshot runs the same pipeline as a refresh and publishes the staging schema
under the requested name instead of `aktualni`. Names must be lowercase
identifiers (`[a-z][a-z0-9_]{0,39}`), must not be reserved (`aktualni`,
`public`, `pg_*`, `information_schema`, the staging and retired prefixes) and
must not exist. The copy page lists snapshots with their creation time and size
and offers deletion (`DROP SCHEMA … CASCADE` with a lock timeout; a snapshot in
use is reported as busy). Nothing deletes snapshots automatically.

A job that fails with a PostgreSQL insufficient-resources error (SQLSTATE class
`53`, for example `53100 disk_full`) is logged at error level with the reason,
and the page shows it; dropping the staging schema in the failure path releases
the space the job used.

### D7 — The import lock keeps copy jobs, imports and each other apart

Every copy job (refresh, snapshot, snapshot deletion) acquires
`IMPORT_DATA_LOCK_KEY` with a token prefixed `db_copy:` before touching
anything, refreshes it from a heartbeat thread like the import does, aborts if
the refresh reports the lock lost, and releases it by token at the end. Because
the key is global, this one lock excludes a copy job from the bulk import and
from another copy job. `import_data` already refuses to start while the key is
held; it gains a distinct message when the token carries the copy prefix.

Releasing the lock does not depend on the job's status bookkeeping. Once the
lock is acquired, everything the job does, including writing and clearing its
running status in Redis, runs inside a region whose last step stops the
heartbeat and releases the lock by token. The running status carries the lock
token, the heartbeat renews it together with the lock, and it is cleared only
while it still carries that token, so a job that lost the lock cannot clear its
successor's status. The copy page treats a copy job as running while a
`db_copy:` token holds the lock and takes only the job's kind, name and start
from the running status.

Alternatives considered:

- *A separate Postgres advisory lock for copy jobs* (`webclient/cron/zamek.py`).
  Rejected as redundant: the global import lock already serializes copy jobs,
  and two locks would need an acquisition order.

### D8 — Schedule by a beat tick that reads the settings

A `CELERY_BEAT_SCHEDULE` entry runs a tick task every 15 minutes. The tick
reads the refresh time from the settings; a refresh is due when that time has
passed today, the last successful refresh (from `_kopie_info` in `aktualni`) is
older than today's scheduled moment, and no scheduled refresh has started today.
Whenever a scheduled refresh actually starts, the tick records the day in Redis,
whether the refresh then succeeds or fails; a refresh that fails every time (for
example on a foreign key that no longer holds) therefore runs once a day instead
of at every tick, and does not hold the import lock for the rest of the day. If
Redis loses the record, at most one extra attempt follows. When the lock is busy
or the settings are incomplete the refresh has not started: the tick logs the
skip and a later tick retries. The tick reads only `_kopie_info` of `aktualni`,
not the sizes and metadata of every schema that the copy page shows. No refresh
time means no scheduled refresh. Deploys are not detected; the refresh time is
expected to avoid deploy windows (maintainer decision).

Alternatives considered:

- *Rewrite a `PeriodicTask` crontab whenever the settings item is saved.*
  Rejected: two sources of truth for the time and side effects in a settings
  save.
- *Detect deploys or announced outages.* Declined by the maintainer.

### D9 — Reader access through one role the application only fills

IT administrators create the reader role (no login), the reader accounts with
their passwords, and grant the writer account `ADMIN OPTION` on the reader role,
which PostgreSQL 16 requires for granting and revoking its membership. At the
start of every refresh and snapshot, before production is read, the job grants
the role to every listed account that exists, revokes it from every member that
is no longer listed, reports listed accounts that do not exist as a warning, and
grants the role `USAGE` and `SELECT` on every schema carrying the marker of D12.
Publication grants the same on the newly published schema (D5). Access runs
through role membership and does not depend on the new data, so a removed
account loses access even when the rebuild then fails; if the synchronization
itself fails, the job fails before reading production and readers keep the
previous version. The reader role holds no other privilege, so writes are
refused by the database.

When the settings name a new reader role, the next job grants it on every
marked schema, so listed accounts keep reading existing snapshots. The
application does not revoke the privileges of a role that is no longer
configured: the IT administrators remove them when they retire that role
(Migration Plan).

Alternatives considered:

- *Synchronize after publication, with a separate published-but-access-failed
  outcome and a sync-only retry.* Rejected: a failed rebuild would keep access
  that the list removed, and the extra outcome is not needed once the sync runs
  first.
- *Record the granted role in each schema's `_kopie_info` and move the grants on
  every run.* Rejected by the maintainer: more code for a role change that IT
  administrators perform anyway.

### D10 — Drift check as a pre-commit hook, cross-checked by a Django test

The only automated check on pull requests into `test` is the pre-commit workflow
(`.github/workflows/pre_commit.yml`); Django unit tests run nowhere
automatically — `webclient/run_tests.py:62-72` runs the Selenium suites only,
and the pre-commit hooks are plain Python without Django
(`.pre-commit-config.yaml`). The drift check is therefore a plain-Python script
(working name `scripts/check_db_copy_drift.py`) registered as a pre-commit
hook. It needs neither Django nor a database:

- it parses each `sql/<key>.sql` with `sqlparse` (pinned as the hook's
  dependency at the version of `webclient/requirements.txt:244`) and takes the
  output column names of the outermost `SELECT`, including after a leading
  `WITH`;
- it derives each import class's INSERT column set statically from
  `webclient/core/import_data_mappers.py` with `ast`: the registered key,
  `fields` (including the multi-class `(model, field)` tuples), `primary_key`,
  the keys `get_mapping` assigns, and inheritance within the module;
- it compares the two using the manifest, which is plain data (TOML) so the hook
  reads it without importing application code.

A static derivation can drift from runtime behaviour, so a `SimpleTestCase`
(Django refuses database queries in it) asserts for every registered class that
the hook's derivation equals the INSERT column set the import enforces. That set
is moved from `_check_column_structure` (`:1913-1915`) into a class method that
both the import check and the test call; the existing import tests guard that
the move changes no import behaviour. Module-level heslář lookups that run when
the mappers load degrade to a logged error without a database
(`webclient/heslar/hesla_dynamicka.py`, `get_id_from_database`) and do not
affect column names.

Alternatives considered:

- *A `SimpleTestCase` only.* Rejected after promotion: it would run only when
  someone runs unit tests by hand, not on pull requests.
- *Run the Django tests in the pre-commit workflow.* Rejected: GDAL and the full
  application environment in every pre-commit run, for one check.
- *Regular-expression parsing.* Rejected: fragile for nested subqueries.
- *Execute the queries against a test database in CI.* Declined by the
  maintainer as disproportionate; schema drift in reference tables is left to
  the refresh, which fails visibly.

### D11 — Copy page and status

A new admin view in the "správa DB" section, superuser only, shows the
configured target (without password), whether a copy job or import is running
(from the holder of the import lock, D7), the last result (success from `_kopie_info`, failure from a Redis key holding
the time and translation-ID reason, following `translate_status_value`
in `webclient/core/utils.py`), the list of snapshots, warnings from the last
job (reader sync, a replaced version that could not be dropped), and the actions "Obnovit nyní", create snapshot and delete
snapshot. Refresh and snapshot creation enqueue Celery tasks; snapshot deletion
runs within the request because it only drops a schema. Before any action the
page checks the import lock and refuses with the reason. While a job runs, the
page reloads itself every 15 seconds.

### D12 — Copy schemas carry an ownership marker

Each schema a copy job creates gets the comment `amcr-db-copy` in the same
transaction as its `CREATE SCHEMA`, before any data are loaded; the comment
follows the schema through renames. The copy page's list of snapshots, the
rename of `aktualni` at publication, snapshot deletion, the cleanup of staging
and retired schemas, and the grants of D9 act only on schemas carrying the
marker. An unmarked schema is never renamed or dropped: an unmarked `aktualni`
fails the refresh with a reason, an unmarked schema is neither listed nor
deletable from the page, and its name still counts as taken for a new snapshot.
Only the owner of a schema or a superuser can set its comment — on the copy
database the writer account and the IT administrators, the same principals that
could write any registry table. Nothing is deployed yet, so no existing schema
needs the marker added afterwards.

Every copy job holds the global import lock for its whole run (D7), so a marked
staging schema present when a refresh or snapshot starts belongs to a job that
no longer runs. At its start, before creating its own staging schema, the job
drops every marked staging and retired schema with the lock timeout of D6; one
that a reader still holds waits for the next run. A worker killed mid-load, for
example by a deploy restarting Celery, leaves its partial copy only until the
next refresh or snapshot.

Alternatives considered:

- *A registry table of owned schemas in the copy database.* Rejected: no more
  trustworthy than the comment, and a second state to keep consistent with the
  catalog.
- *Register each staging schema before creating it and reconcile unfinished
  ones.* Rejected: the global lock already identifies every staging schema seen
  at job start as abandoned.
- *Ownership by the schema's PostgreSQL owner.* Rejected: the writer account
  owns every schema created under it, including any created by hand, so
  ownership does not tell them apart.

## Risks / Trade-offs

- [A deploy during the read phase] → `manage.py migrate` in
  `scripts/entrypoint.sh:65` waits for the snapshot's read locks for up to the
  read phase (minutes, per the measurement). Accepted by the maintainer; the
  refresh time is set outside deploy windows.
- [A declared foreign key does not hold in production data] → the refresh fails
  every time. Mitigation: each foreign key in the manifest is checked against
  TEST data before it is declared; keys that do not hold are left out and
  recorded in the manifest with the reason.
- [Snapshots fill the target disk] → no automatic deletion by decision; the
  job fails with an error-level log and the page shows the failure and the
  snapshot sizes so an administrator can delete some.
- [The leader transaction is held open for the whole read phase] → vacuum on
  production is held back for minutes; negligible at the measured duration.
- [Reference tables drift from the schema] → not caught by the drift check by
  decision; the refresh fails on the broken query and reports it.
- [Personal data leave production] → the copy is readable only by listed
  accounts on a server administered by IT; the data scope was decided in the
  issue.
- [A deploy or crash kills a running job] → its partial staging schema stays
  until the next refresh or snapshot drops it (D12); the lock expires after its
  TTL.
- [A scheduled refresh fails every day] → it is attempted once a day (D8); the
  copy page shows the failure until it is fixed.

## Migration Plan

1. IT administrators prepare the target server: the copy database, the writer
   account (owner of the copy database, `ADMIN OPTION` on the reader role), the
   reader role, and the reader accounts. Network access from the Celery workers
   to the target server.
2. Add the writer password under the new key in `/run/secrets/db_conf` on each
   environment.
3. Deploy the application; create the settings item in the administration;
   run "Obnovit nyní" once and check the copy page and a reader connection.
4. Set the refresh time.

Changing the reader role: the IT administrators create the new role and grant
the writer account `ADMIN OPTION` on it; a superadmin changes the role in the
settings; after the next refresh or snapshot has completed, the IT
administrators run `DROP OWNED BY <old role>` in the copy database and drop the
old role.

Rollback: remove the refresh time from the settings item so that no scheduled
refresh starts; wait until the copy page shows no running copy job (the page
shows nothing once the settings item is gone); then delete the settings item, so
that no manual job can start either, and, if wanted, drop the copy database. A
job killed instead of awaited leaves at most a staging schema, which dropping
the copy database removes. Production holds no new object, so nothing needs to
be reverted there.

## Open Questions

- Duration of the write side on the TEST target server is measured during the
  operator follow-up on
  [ARUP-CAS/aiscr-webamcr#4550](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4550)
  (linked from `tasks.md`); it only affects the
  recommended refresh time, not the design.
  A local dry run on 2026-12-02 (full manifest, source TEST read-only over VPN,
  target a local PostGIS 16, 4 connections) gives the shape: 8,100,283 rows,
  load 368 s limited by the VPN link (about 2.7 MB/s; `historie` 300 s,
  `ruian_katastr` 246 s for its WKT boundaries), keys and indexes 20 s, views and
  metadata under 1 s, publication under 1 s, 1.9 GB per copy including indexes.
  All 179 declared keys held on TEST data. On the internal network the read
  side measured 19 s server-side, so a full refresh is expected to take a few
  minutes (inferred).

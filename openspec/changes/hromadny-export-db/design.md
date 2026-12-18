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
- The second review of the implementation in
  [ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6160284307)
  (head `1dcfe2d06`) raised findings on publication after a lost lock,
  revocation from members holding `ADMIN OPTION`, error text in logs, concurrent
  scheduler checks, the snapshot deletion confirmation, test isolation,
  duplicated grants, retired schemas held by readers, image rollback and the
  missing module documentation, and asked for evidence on error messages and on
  the permissions of the settings item. The maintainer decided on 2026-12-03 to
  fix them in this change, except that a schema still held by a reader gets only
  a warning and documented manual removal, and the permissions of the settings
  item are accepted as implemented. D2, D5, D8, D9, D11 and D12 are revised, D13
  and D14 are new, and the rollback gains the scheduler entry.
- The third review of the implementation in
  [ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6164500151)
  (head `61210cc25`) found that a scheduled refresh failing before it held the
  import lock kept its day claim, that leftover schemas held by readers stayed
  invisible on the copy page, and that an unlisted member holding only
  `ADMIN OPTION` can grant the reader role to itself. The maintainer decided on
  2026-12-04 to report such a refresh as not started, to list the leftovers
  read-only on the copy page, and to keep admin-only memberships, with the
  reader role created by a superuser and the self-grant covered by a test. D5,
  D8, D9, D11 and D14 are revised.
- The fourth review of the implementation in
  [ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6188836120)
  (head `0ba39e708`) found passages of D9 and the Migration Plan, and the code
  docstring of reader access, that did not name a superuser as the creator of
  the reader role. Meanwhile
  [ARUP-CAS/aiscr-webamcr#4602](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4602)
  made the module documentation generator remove pages without a source, which
  would have removed the copy's generated pages. The maintainer decided on
  2026-12-06 to merge `test` into this change's branch and to name the IT
  administrators acting as the target server's superuser; D9, D14 and the
  Migration Plan are revised.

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

The item is edited through the generic `CustomAdminSettings` admin
(`webclient/core/admin.py:232`), which applies Django's model permissions, not a
superuser check. Members of the Administrátor group are staff
(`webclient/uzivatel/admin.py:465-466`). On TEST (read-only check, 2026-12-02)
that group holds only `view_customadminsettings` and no account holds a direct
grant, so those staff can read the item — target host, port, database, writer
account, reader role and reader accounts, never the password — but cannot change
it. The maintainer accepted this on 2026-12-03: the item holds no secret, and who
may change it follows the same group permissions as every other settings item.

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

The publication transaction runs with a lock timeout of one minute, so a
publication blocked by another session fails instead of waiting without bound,
and it checks the import lock again immediately before the commit. A job that
lost the lock while waiting rolls back, drops its staging schema and fails, so it
never publishes while another job may already hold the lock.

The commit of that transaction is the point at which the job has succeeded.
Dropping the retired schema afterwards is best-effort: a failure is logged as a
warning and shown among the job's warnings on the copy page, the job still
counts as successful, and the next refresh or snapshot drops the schema (D12).
A retired schema that a reader still holds cannot be dropped within the lock
timeout of D6; the job then adds a warning naming that schema, every later job
that still cannot drop it warns again (D12), and the operator documentation
(D14) describes how to find the holding session and drop the schema by hand.
Until a job drops it, the copy page lists the schema with its size and whether a
session holds it (D11), so the space it takes is visible.

No separate cleanup is needed when a job runs out of space: every refresh and
snapshot drops the unused staging and retired schemas at its start, before it
reads production (D12). A job that fails for lack of space therefore leaves only
retired schemas that a reader holds, which no cleanup could drop.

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
Before starting a due refresh the tick claims the day in Redis with an atomic
write that only the first check of that day can make, so of two checks running
at the same moment only one starts a refresh. The claim stays once the refresh
has started, whether the refresh then succeeds or fails; a refresh that fails
every time (for example on a foreign key that no longer holds) therefore runs
once a day instead of at every tick, and does not hold the import lock for the
rest of the day. If Redis loses the record, at most one extra attempt follows.
When the lock is busy, the settings are incomplete, or reading the settings, the
import lock or its holder fails before the job holds the lock, the refresh has
not started: the job logs such a failure like any job failure (D13) and reports
it as not started instead of raising, the tick removes its claim, logs the skip,
and a later tick retries. The tick reads only `_kopie_info` of `aktualni`,
not the sizes and metadata of every schema that the copy page shows. No refresh
time means no scheduled refresh. Deploys are not detected; the refresh time is
expected to avoid deploy windows (maintainer decision).

Alternatives considered:

- *Rewrite a `PeriodicTask` crontab whenever the settings item is saved.*
  Rejected: two sources of truth for the time and side effects in a settings
  save.
- *Detect deploys or announced outages.* Declined by the maintainer.
- *Release the claim in the tick whenever the refresh raises.* Rejected: it
  would also release the claim of a refresh that had started and was then
  interrupted, which this decision keeps; the defect is that the job raised
  instead of reporting that it had not started.

### D9 — Reader access through one role the application only fills

IT administrators, connected as the target server's superuser, create the
reader role (no login) and the reader accounts with their passwords, and grant
the writer account `ADMIN OPTION` on the reader role, which PostgreSQL 16
requires for granting and revoking its membership. At the
start of every refresh and snapshot, before production is read, the job grants
the role to every listed account that exists, reports listed accounts that do
not exist as a warning, and grants the role `USAGE` and `SELECT` on every schema
carrying the marker of D12. One helper issues these grants for a schema, and
publication calls the same helper for the newly published schema (D5).

Every member that is not listed, except the writer account, whose membership
lets it use the role's privileges (`INHERIT` or `SET`) loses that membership,
whether or not it also holds `ADMIN OPTION`. PostgreSQL 16 lets the writer
revoke only memberships it granted itself and leaves others in place with a
warning, so the job reads the membership again after revoking: if an unlisted
member can still use the role, the synchronization fails naming the account and
the job stops before reading production. A membership that holds only
`ADMIN OPTION`, without `INHERIT` or `SET`, is left in place because it cannot
read the copy. Its holder can grant the role onward, to another account or to
itself; a grant that lets an unlisted account use the role is one the writer
did not make, so the next job cannot revoke it, fails before reading production
and names the account. Only the writer account should hold `ADMIN OPTION` on the
reader role. A superuser creates the reader role, so no administrator holds the
admin-only membership that PostgreSQL 16 gives an administrator without
superuser rights who creates a role with `CREATEROLE`. Reader accounts
therefore receive the role only from the job; a membership granted by hand by
another role fails the job once its account leaves the list. Access runs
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
- *Exempt every member holding `ADMIN OPTION`* (the first implementation).
  Rejected: an unlisted member holding `ADMIN OPTION` together with `INHERIT` or
  `SET` kept reading the copy.
- *Revoke every unlisted membership, including one that only holds
  `ADMIN OPTION`, and fail when one remains.* Rejected by the maintainer
  (2026-12-03; reason restated 2026-12-04, with the reader role created by a
  superuser): an admin-only membership gives no read access, and failing every
  job because of one would stop refreshes for all readers. Whenever the admin
  right is used to give read access, by granting the role to another account or
  to itself, the next job catches it: it fails before reading production and
  names the account.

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
page reloads itself every 15 seconds. The confirmation before deleting a
snapshot takes the schema name from a data attribute of the form and inserts it
as text; no schema name is written into inline JavaScript.

When marked staging or retired schemas wait to be dropped, the page lists them
in a separate table with name, kind, size and status. The status says whether
another session holds a lock on the schema or on one of its tables, read from
`pg_locks` when the page loads, because that is what makes the drop wait; the
working schema of a running copy job is shown as such. The size is read with a
lock timeout of one second and shown as unknown when an exclusive lock, such as
a running job adding keys or a drop in progress, does not release in time, so
the page never waits on a job. The table offers no
delete action: a schema that a session holds cannot be dropped from the page
either, and the next refresh or snapshot drops the others (D12).

When the page cannot read the copy database, it says why with a translated
reason instead of the exception's class name. A missing writer password gives
the same configuration reason as a failed job, naming the secret key (D2). The
connection is opened apart from the queries that read the schemas, and an error
raised while opening it shows the first line of the text the PostgreSQL client
library reports: no query has run, so the text cannot carry a row of the copy,
and it names only the server, port, account and database the page already
shows, or the address of the application server when `pg_hba.conf` refuses it,
never the password. Psycopg2 raises a connection that no server answered, such
as a refused connection or an unknown host, without an SQLSTATE code, so the
code alone would tell the administrator nothing. An error raised by a query is
shown by its type only, with the reason that refers to the log, and logged at
warning level through the helper of D13. A failed job keeps its reason: the
overview is read on every page load, so while the copy database stays
unreachable the page shows why next to the job's failure.

Alternatives considered:

- *Show the text of every error the overview catches.* Rejected: it would show
  the text of query errors, which D13 keeps out of the logs, relying on the
  overview's queries reading only the catalog.
- *Show the SQLSTATE code alone.* Rejected: a connection that no server
  answered has none.
- *Fixed texts for a missing secret and a failed connection.* Rejected: they do
  not tell a wrong host or port, a refused password and a missing database
  apart.
- *Give a failed job's connection error the same reason, through one function
  that opens every connection to the copy database.* Deferred: it changes every
  module that connects to the copy database, while the overview already names
  the cause on the same page.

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
that a reader still holds waits for the next run, and the job adds a warning
naming it (D5). A worker killed mid-load, for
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

### D13 — Copy job logs carry no production data

The copy holds personal data, and a PostgreSQL error raised while loading can
quote the row it failed on: in `DETAIL` and `CONTEXT`, and for type-conversion
errors such as `invalid input syntax for type integer: "…"` or
`value "…" is out of range for type integer` in the primary message itself, for
example when the column type of an export definition drifts from the data.
Copy jobs therefore log a database error through one helper that records only
the error type, the SQLSTATE code and the schema, table, column and constraint
names that PostgreSQL reports in the error's diagnostic fields — never the
message text, and without a traceback. The failure log of a job and the warnings
of the staging and retired cleanup use the same helper. Errors outside the
database keep their message and traceback. The copy page applies the same rule
to errors of its queries and shows the text only of a failed connection, which
no query has preceded (D11).

Alternatives considered:

- *Log the primary message without `DETAIL` and `CONTEXT`* (the first fix).
  Rejected: type-conversion errors carry the value in the primary message.
- *Log a fixed text per SQLSTATE.* Rejected: it drops the object names an
  administrator needs to locate the failure, which the diagnostic fields
  provide without data.

### D14 — Operator documentation and generated module pages

A Czech page in the installation and deployment section of the documentation
(`docs/source/02_instalace_nasazeni/`) is the durable home of the operator and
setup procedures: the target server and its sizing, the writer account, the
reader role and the reader accounts (membership only through the job, D9),
network access, the secret key, the settings item and who can see it (D2), the
first refresh and its checks, the schedule, snapshots, out-of-space failures and
schemas held by readers together with the copy page's table of schemas waiting
to be dropped (D11), the rule that only the writer account holds `ADMIN OPTION`
on the reader role, which a superuser creates (D9), the change of reader role,
rollback, and the drift check. The writer password key joins the `db_conf`
table of `secrets.rst`. The page cites no change or task identifiers.

`docs/generate_module_docs.py` documents only the top-level modules of each app,
so the copy's package has no generated pages. The generator gains an explicit
list of packages whose modules it documents, holding only the copy's package;
their pages are generated into the owning app's directory and listed in its
index like any other module. Since
[ARUP-CAS/aiscr-webamcr#4602](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4602)
the generator deletes every page in an app's directory that belongs to no
source it processes and builds the index from the pages that remain; the
package's modules count among the processed sources, so their pages stay and
the index lists them.

Alternatives considered:

- *Document every subpackage.* Rejected: it would also import the modules of
  `webclient/settings`, which configure the whole application when imported,
  and document `core/templatetags` and `heslar/ruian_sync`, which are outside
  this change.
- *A hand-written module page under `04_02_moduly/core/`.* Rejected: the
  generator deletes every page in that directory that belongs to no source it
  processes, so a hand-written page would be removed at the next regeneration.
- *Keep the procedures in the issue comment.* Rejected: the comment is not
  versioned with the code it describes.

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
- [A reader keeps a replaced or leftover copy open for a long time] → that
  schema stays and uses disk space; every job warns with its name (D5, D12), and
  the operator documentation describes the manual removal (D14).
- [Staff without superuser rights read the settings item] → accepted by the
  maintainer (D2); the item holds no secret.

## Migration Plan

1. IT administrators, connected as the target server's superuser, prepare the
   target server: the copy database, the writer account (owner of the copy
   database, `ADMIN OPTION` on the reader role), the reader role, and the reader
   accounts, which receive the role only from the job (D9). Network access from
   the Celery workers to the target server.
2. Add the writer password under the new key in `/run/secrets/db_conf` on each
   environment.
3. Deploy the application; create the settings item in the administration;
   run "Obnovit nyní" once and check the copy page and a reader connection.
4. Set the refresh time.

Changing the reader role: the IT administrators, connected as the target
server's superuser, create the new role and grant the writer account
`ADMIN OPTION` on it; a superadmin changes the role in the settings; after the
next refresh or snapshot has completed, the IT administrators run
`DROP OWNED BY <old role>` in the copy database and drop the old role.

Rollback: remove the refresh time from the settings item so that no scheduled
refresh starts; wait until the copy page shows no running copy job (the page
shows nothing once the settings item is gone); then delete the settings item, so
that no manual job can start either, and, if wanted, drop the copy database. A
job killed instead of awaited leaves at most a staging schema, which dropping
the copy database removes. Production holds no new object, so nothing needs to
be reverted there. Before reverting the application image to a version without
the copy, delete the periodic task `db_copy_schedule_tick` in the
administration: `DatabaseScheduler` keeps it as a database row and does not
remove entries missing from `CELERY_BEAT_SCHEDULE`, so beat would keep sending a
task that the older workers do not know every 15 minutes. Deploying a version
with the copy again recreates the row from `CELERY_BEAT_SCHEDULE`.

The operator documentation (D14) carries these procedures for administrators.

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

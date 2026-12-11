# Proposal

Source: [ARUP-CAS/aiscr-webamcr#4550](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4550).
Parent: [ARUP-CAS/aiscr-webamcr#391](https://github.com/ARUP-CAS/aiscr-webamcr/issues/391) (bulk import).
Line references are to `da6c3cd84`.

## Why

Work on the whole AMČR database — analyses, and preparing bulk imports that
must link to existing records — runs on MS Access helper queries adopted when
[ARUP-CAS/aiscr-webamcr#743](https://github.com/ARUP-CAS/aiscr-webamcr/issues/743)
was closed in 2024. That route is hitting the limits of MS Access, and with the
size of the database downloading the data this way is increasingly impractical
(reported in the issue; no independent measurement of the Access side).

The queries live in an issue attachment, outside the repository, and have
already drifted from the schema: `heslar_dokument_typ_material_rada.sql` reads a
table and a column that `webclient/heslar/migrations/0012_heslardokumenttypmaterial.py`
renamed and removed, and it fails on TEST, which already runs the 2.0 schema
(measured 2026-12-02). Nothing checks the remaining queries.

A read-only copy of the database, rebuilt by the application from versioned
export definitions, gives these users the data in the form they need — import
identifiers instead of internal IDs — without opening production to them.

## What Changes

- A separate PostgreSQL database, the copy of AMČR, on a target server whose
  connection parameters are set in `CustomAdminSettings`; the password of the
  account that writes the copy comes from server secrets.
- A refresh job that reads production in one consistent snapshot, optionally
  over several connections sharing it, loads every export table into a staging
  schema, adds primary keys, foreign keys and indexes, and only then replaces
  the schema of the rolling copy in one step. A failed refresh leaves the
  previous version in place.
- Export definitions in the repository: one SQL query per table in the form of
  the bulk-import CSV (the `zakladni` variant of the issue attachment), without
  `ORDER BY` and with geometries as WKT text, plus the reference tables that
  have no import, and the readable `*_pom` labels of the `rozsireny` variant as
  views built over those tables inside the copy.
- An admin page in the "správa DB" section, for superadmins only: result and
  time of the last refresh, an "Obnovit nyní" action, and named snapshots
  stored as schemas of the copy, which are only ever deleted by hand. A refresh
  or snapshot that fails for lack of free space on the target server is logged
  as an error and shown on the page.
- A scheduled refresh at a time set in `CustomAdminSettings`. Keeping it away
  from deploys is left to that time; the jobs do not detect deploys.
- Membership of a reader role in the copy kept in sync with an account list in
  `CustomAdminSettings` at the start of every refresh and snapshot; the role
  named in the settings receives SELECT on every copy schema and snapshot.
- Copy jobs act only on schemas they created, which carry a marker, and remove
  what an interrupted job left behind.
- The bulk import and the copy jobs exclude each other through the existing
  import lock.
- A CI test that needs no database connection and fails when an export query no
  longer matches the columns its import class expects.
- Log entries of the copy jobs that name error types, SQLSTATE codes and
  database objects, never values from production rows.
- Czech operator and setup documentation for the copy in the installation and
  deployment section of the documentation, and generated module documentation
  for the copy's package.

Decided during promotion (2026-12-02), deviating from the issue: the issue's
acceptance item that snapshots over a retention limit are removed is replaced
by manual deletion only, with out-of-space failures logged; the issue's open
question on deploys is settled as scheduling only.

Decided after the implementation review (2026-12-02): every finding of the
review of
[ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6153033110)
is fixed in this change; see `design.md` (Context).

Decided after the second implementation review (2026-12-03): the findings of the
review of
[ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6160284307)
are fixed in this change, with two exceptions. A replaced or leftover copy that a
reader still holds is reported as a warning of the job, and its manual removal is
documented, without listing such schemas on the copy page. The permissions that
the generic `CustomAdminSettings` admin applies to the copy settings item are
accepted as implemented. See `design.md` (Context).

Decided after the third implementation review (2026-12-04): the findings of the
review of
[ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#pullrequestreview-6164500151)
are fixed in this change. Contrary to the second-review decision, the copy page
now lists the leftover staging and retired schemas read-only, with their size
and whether a session holds them. Memberships of the reader role that hold only
`ADMIN OPTION` stay in place, and the reader role is created by a superuser. See
`design.md` (Context).

Decided after the fourth implementation review (2026-12-06): its documentation
findings are fixed in this change, and the branch is merged with `test`, whose
module documentation generator now removes pages without a source. See
`design.md` (Context).

Decided after the fifth implementation review (2026-12-11): following the
[review comment on ARUP-CAS/aiscr-webamcr#4582](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4582#discussion_r4870613370),
the copy page names why it cannot read the copy database, while a failed job's
connection error keeps its existing reason. See `design.md` (D11).

Out of scope:

- Downloading a ZIP of CSV files in the bulk-import format (possible follow-up).
- Provisioning the target server and creating reader accounts and their
  passwords — done by the AMČR administrators and IT administrators.
- File contents and Fedora metadata; the copy carries database data only.
- Writing from the copy back to production, and giving further users direct
  access to production.
- Native PostGIS geometry columns in the copy (deferred; geometries stay WKT).
- Running the export queries against a test database in CI.
- Exports for `distribution` and `paradata`, which have no database model.
- Automatic removal of snapshots, and any detection of deploys by the jobs.
- Encrypted or authenticated connections to the target server, which sits on
  the same trusted internal network as the Celery workers.
- Revoking the privileges of a reader role that is no longer configured; IT
  administrators do it when they retire the role.
- Deleting leftover staging and retired schemas from the copy page; the page
  lists them read-only, every job warns about the ones a reader holds, and
  their manual removal is documented.
- A superuser-only gate on the copy settings item beyond the model permissions
  that `CustomAdminSettings` already applies.

This change affects application behaviour only. It touches no governance
surface, and no aiscr-management hub baseline or sync path supplies any file it
changes.

## Capabilities

### New Capabilities

- `readable-db-copy`: the read-only copy of the AMČR database kept outside
  production — what it contains and in which form, how it is refreshed and
  published, named snapshots, reader access, coexistence with the bulk import,
  and how its export definitions stay aligned with the import.

### Modified Capabilities

None. `openspec/specs/` holds no capability yet; the bulk import has no spec, so
its side of the mutual exclusion is stated in `readable-db-copy`.

## Impact

- `webclient/core/admin_sites.py`: a link in the "sprava_db" section (`:100`),
  a new admin view registered in `get_urls` (`:685`), and a message in
  `import_data` (`:453`) when a copy job holds the import lock.
- `webclient/core/connectors.py`: the import lock (`:161-232`) is also taken by
  the copy jobs, which keeps them apart from the import and from each other.
- `webclient/cron/tasks.py`: new tasks (refresh, snapshot, snapshot deletion,
  schedule tick).
- `webclient/webclient/settings/base.py`: a tick entry in `CELERY_BEAT_SCHEDULE`
  (`:687`); the writer password through `get_secret` (`:12`) from
  `/run/secrets/db_conf`.
- `webclient/core/setting_models.py`: validation of the new settings item in
  `CustomAdminSettings.clean` (`:23`).
- `webclient/core/import_data_mappers.py`: the expected-column computation of
  `_check_column_structure` (`:1903-1915`) becomes reusable by the drift test,
  without changing import behaviour.
- `scripts/check_db_copy_drift.py` and its registration in
  `.pre-commit-config.yaml`: the drift check runs on every pull request through
  the pre-commit workflow, the only automated check on pull requests.
- A new module with the export definitions, the table manifest and the loader;
  admin templates; `locale/cs/LC_MESSAGES/django.po` and
  `locale/en/LC_MESSAGES/django.po`; tests; generated module documentation
  under `docs/source/04_django_aplikace/04_02_moduly/`.
- `docs/generate_module_docs.py`: an explicit list of packages whose modules are
  documented, holding the copy's package, whose pages are generated under
  `docs/source/04_django_aplikace/04_02_moduly/core/`.
- `docs/source/02_instalace_nasazeni/`: a new Czech operator and setup page for
  the copy, its entry in `index.rst`, and the writer password key in the
  `db_conf` table of `secrets.rst`.
- Outside the repository: the target server, a writer account with the rights
  described in `design.md`, the reader role and reader accounts, and the
  password key in the server secret.
- No migration of the production database, no API or XML schema change, no
  change to `webclient/core/resources/uzivatelska_prava.csv`.

# Spec Delta

## Purpose

Provides a read-only copy of the AMČR database outside production, in the
identifier form of the bulk-import CSV, so that whole-database analyses and the
preparation of bulk imports do not need access to production.

## ADDED Requirements

### Requirement: Copy holds every export table in import form

The rolling copy SHALL contain one table for each export definition — every
importable class under its import key and every declared reference table — with
the columns of the bulk-import CSV, geometries as WKT text, and, inside the
copy, the readable views of the extended variant built over those tables.

#### Scenario: Refreshed copy lists all export tables and views

- **GIVEN** a refresh of the rolling copy has completed
- **WHEN** a reader lists the objects of the rolling copy
- **THEN** it holds a table for each export definition, such as `heslar`, `az_akce`, `soubory` and `ruian_katastr`
- **AND** it holds an extended view for each table that has readable labels

#### Scenario: Geometry is WKT text

- **GIVEN** a project with a geometry in production
- **WHEN** a reader queries the project in table `projekty` of the copy
- **THEN** columns `geom` and `geom_sjtsk` hold the geometry as WKT text

#### Scenario: Extended view adds readable labels

- **GIVEN** an archaeological action whose main leader is a person in production
- **WHEN** a reader queries the extended view of `az_akce`
- **THEN** column `hlavni_vedouci` holds the person's identifier and column `hlavni_vedouci_pom` the person's full listing name

#### Scenario: Personal data are part of the copy

- **WHEN** a reader queries table `uzivatele` of the copy
- **THEN** user e-mail addresses and phone numbers are present as in production

### Requirement: One refresh reflects one point in time

All tables of one refresh or snapshot SHALL reflect a single point in time of
the production database, and the copy SHALL enforce the declared primary and
foreign keys of its tables.

#### Scenario: Production changes during a refresh

- **GIVEN** a refresh has started reading production
- **WHEN** a user saves a new record in production before the refresh finishes
- **THEN** no table of the copy produced by that refresh contains the new record or any row referring to it

#### Scenario: Data violating a declared key fail the refresh

- **GIVEN** exported data violate a declared foreign key of the copy
- **WHEN** the refresh adds the keys to the loaded tables
- **THEN** the refresh fails and readers keep seeing the previous version of the copy

### Requirement: Readers never see a partial copy

A refresh SHALL make its result visible to readers only after it has completed;
while it runs, and after it fails, readers SHALL see the previous complete
version of the rolling copy.

#### Scenario: Reading during a refresh

- **GIVEN** a complete rolling copy and a refresh in progress
- **WHEN** a reader queries the rolling copy
- **THEN** the reader gets the data of the previous complete version

#### Scenario: Failed refresh keeps the previous version

- **WHEN** a refresh fails
- **THEN** the previous version of the rolling copy stays readable
- **AND** the copy page in the administration shows the failure with its time and reason

#### Scenario: Completed refresh is reported

- **WHEN** a refresh completes
- **THEN** readers see the new version
- **AND** the copy page shows the time, duration and result of that refresh

#### Scenario: Removing the replaced version fails

- **GIVEN** a refresh has published its new version
- **WHEN** dropping the replaced version fails
- **THEN** the refresh is reported as completed, with a warning on the copy page
- **AND** the next refresh or snapshot drops the replaced version

#### Scenario: Replaced version still in use

- **GIVEN** a reader still holds the replaced version of the rolling copy when a refresh publishes
- **WHEN** the refresh cannot drop the replaced version
- **THEN** the refresh is reported as completed, with a warning on the copy page naming the schema left in place
- **AND** every later refresh or snapshot that still cannot drop it shows the warning again, and the first one that can drops it
- **AND** until a job drops it, the copy page lists the schema with its size and shows whether a session holds it

### Requirement: Superadmin starts a refresh by hand

A superadmin SHALL be able to start a refresh of the rolling copy from the
copy page in the "správa DB" section of the administration; every other user
SHALL be denied the page and its actions.

#### Scenario: Superadmin starts a refresh

- **GIVEN** the copy is configured and no copy job or bulk import is running
- **WHEN** a superadmin chooses "Obnovit nyní" on the copy page
- **THEN** a refresh of the rolling copy starts and the page shows it as running

#### Scenario: Long refresh stays shown as running

- **GIVEN** a refresh has been running for longer than 15 minutes
- **WHEN** a superadmin opens the copy page
- **THEN** the page shows the refresh as running and offers no refresh or snapshot action

#### Scenario: Other users are denied

- **WHEN** a logged-in user who is not a superadmin requests the copy page or one of its actions
- **THEN** the request is denied and no copy job starts

#### Scenario: Copy not configured

- **GIVEN** the copy settings are missing or incomplete
- **WHEN** a superadmin opens the copy page
- **THEN** the page states that the copy is not configured and offers no refresh or snapshot action

### Requirement: Rolling copy is refreshed on schedule

The system SHALL refresh the rolling copy automatically once a day at the time
set in the copy settings, without user action, SHALL retry later the same day
when the refresh could not start at that time, and SHALL NOT start another
scheduled refresh the same day after a scheduled refresh has started and failed,
nor start two scheduled refreshes from checks that run at the same time.

#### Scenario: Scheduled time passes

- **GIVEN** the copy settings set the refresh time to 02:00, no refresh has completed since the previous 02:00, and no scheduled refresh has started since then
- **WHEN** the time passes 02:00
- **THEN** a refresh of the rolling copy starts without user action

#### Scenario: Scheduled refresh starts and fails

- **GIVEN** the copy settings set the refresh time to 02:00
- **AND** the scheduled refresh started after 02:00 today and failed
- **WHEN** later checks run the same day
- **THEN** no further scheduled refresh starts that day
- **AND** a scheduled refresh starts again after 02:00 the next day

#### Scenario: Scheduled refresh blocked by a running bulk import

- **GIVEN** a bulk import is running at the scheduled time
- **WHEN** the scheduled time passes
- **THEN** the refresh does not start and the skip is logged
- **AND** the refresh starts at a later check the same day once the bulk import has finished

#### Scenario: Two checks run at the same time

- **GIVEN** the scheduled time has passed today and no scheduled refresh has started since
- **WHEN** two scheduler checks run at the same moment
- **THEN** at most one of them starts a scheduled refresh

#### Scenario: Scheduled refresh fails before it starts

- **GIVEN** the scheduled time has passed today and no scheduled refresh has started since
- **WHEN** a scheduler check finds the refresh due but the refresh fails to read its settings or the import lock before it holds the lock
- **THEN** no refresh has started and the failure is logged
- **AND** a later check the same day starts the refresh

### Requirement: Superadmin manages named snapshots

A superadmin SHALL be able to create a named snapshot, stored as its own schema
of the copy database next to the rolling copy, and to delete it. Snapshots
SHALL NOT be removed automatically, and refreshes of the rolling copy SHALL
NOT change them.

#### Scenario: Create a snapshot

- **GIVEN** no copy job or bulk import is running
- **WHEN** a superadmin creates a snapshot with a valid unused name
- **THEN** a schema of that name appears in the copy database with every export table and extended view
- **AND** the rolling copy is unchanged

#### Scenario: Invalid or taken name

- **WHEN** a superadmin creates a snapshot with a name that is not a valid schema name, is reserved, or is already used
- **THEN** the request is rejected with the reason and nothing is created

#### Scenario: Delete a snapshot

- **WHEN** a superadmin deletes a snapshot on the copy page
- **THEN** its schema is removed from the copy database and the rolling copy and other snapshots are unchanged

#### Scenario: Refresh leaves snapshots alone

- **GIVEN** a snapshot exists
- **WHEN** the rolling copy is refreshed
- **THEN** the snapshot still holds the data it was created with

### Requirement: Lack of space fails visibly without damage

When a refresh or snapshot fails because the copy database lacks free space,
the system SHALL log the failure as an error and show it on the copy page, and
the rolling copy and existing snapshots SHALL stay intact.

#### Scenario: Snapshot on a full server

- **GIVEN** the target server has too little free space for another snapshot
- **WHEN** a superadmin creates a snapshot
- **THEN** the job fails, an error-level log entry records the lack of space, and the copy page shows the failure
- **AND** the rolling copy and existing snapshots stay readable and unchanged

### Requirement: Copy jobs change only the schemas they created

Copy jobs and the copy page SHALL list, rename, grant on and delete only schemas
of the copy database that a copy job created, and the next refresh or snapshot
SHALL remove a partial schema that an interrupted job left behind.

#### Scenario: Schema created outside the copy jobs

- **GIVEN** the copy database holds a schema that no copy job created
- **WHEN** a superadmin opens the copy page or requests deletion of a snapshot with that name, or a refresh completes
- **THEN** the schema is not listed as a snapshot, the deletion is refused, and the schema is unchanged

#### Scenario: Rolling copy name held by a foreign schema

- **GIVEN** the copy database holds a schema with the rolling copy's name that no copy job created
- **WHEN** a refresh is ready to publish
- **THEN** the refresh fails with the reason and that schema is unchanged

#### Scenario: Interrupted job left a partial copy

- **GIVEN** a copy job was terminated while loading data and left its partial schema in the copy database
- **WHEN** the next refresh or snapshot starts
- **THEN** the partial schema is removed

### Requirement: Copy jobs and the bulk import exclude each other

A refresh or snapshot SHALL NOT start while a bulk import or another copy job
is running, and a bulk import SHALL NOT start while a copy job is running; the
administration SHALL state the reason in each case. A copy job that has lost the
import lock SHALL NOT publish its result.

#### Scenario: Refresh requested during a bulk import

- **GIVEN** a bulk import is running
- **WHEN** a superadmin chooses "Obnovit nyní" or creates a snapshot
- **THEN** no copy job starts and the copy page says a bulk import is running

#### Scenario: Bulk import requested during a copy job

- **GIVEN** a refresh or snapshot is running
- **WHEN** a superadmin starts a bulk import
- **THEN** the import does not start and the import page says a copy job is running

#### Scenario: Second copy job

- **GIVEN** a refresh or snapshot is running
- **WHEN** a superadmin requests another refresh or snapshot
- **THEN** no second job starts and the copy page says a copy job is running

#### Scenario: Recording the job status fails

- **GIVEN** a copy job holds the import lock
- **WHEN** recording or clearing the job's status fails
- **THEN** the copy job releases the import lock when it ends
- **AND** a bulk import requested afterwards starts

#### Scenario: Lock lost while publishing

- **GIVEN** a refresh is publishing its result and waits for a lock in the copy database
- **WHEN** the refresh loses the import lock before its publication is committed
- **THEN** the refresh fails and readers keep seeing the previous version of the rolling copy
- **AND** the refresh's staging schema is removed

### Requirement: Listed accounts can only read the copy

Accounts listed in the copy settings SHALL be able to read the rolling copy and
every snapshot with any PostgreSQL client and SHALL NOT be able to change them,
also after the reader role named in the copy settings changes; an account
removed from the list SHALL lose this access at the latest when the next refresh
or snapshot starts, whether or not that job then completes.

#### Scenario: Listed account reads through PgAdmin or ODBC

- **GIVEN** an account is listed in the copy settings and exists on the target server
- **WHEN** it connects to the copy database through PgAdmin or MS Access over ODBC
- **THEN** it can read every table and view of the rolling copy and of every snapshot

#### Scenario: Writing is refused

- **WHEN** a listed account tries to insert, change or delete data or objects in the copy database
- **THEN** the database refuses the operation

#### Scenario: Account removed from the list

- **GIVEN** an account had read access and is removed from the list in the copy settings
- **WHEN** the next refresh or snapshot starts
- **THEN** the account can no longer read the rolling copy or any snapshot

#### Scenario: Removal holds when the job fails

- **GIVEN** an account had read access and is removed from the list in the copy settings
- **WHEN** the next refresh fails while loading data
- **THEN** the account can no longer read the rolling copy or any snapshot

#### Scenario: Reader access cannot be synchronized

- **GIVEN** the writer account cannot change the membership of the reader role
- **WHEN** a refresh starts
- **THEN** the refresh fails before reading production and the copy page shows the failure
- **AND** readers keep seeing the previous version of the rolling copy

#### Scenario: Reader role replaced in the settings

- **GIVEN** snapshots exist and the copy settings now name a different reader role, which exists on the target server
- **WHEN** the next refresh or snapshot starts
- **THEN** listed accounts can read the rolling copy and every existing snapshot through the new role

#### Scenario: Listed account missing on the server

- **GIVEN** the list names an account that does not exist on the target server
- **WHEN** a refresh runs
- **THEN** the refresh completes and the copy page shows a warning naming the missing account

### Requirement: Unlisted members cannot read through the reader role

When a refresh or snapshot starts, every member of the reader role other than
the listed accounts and the writer account SHALL lose the ability to use the
role's privileges, including members that may administer the role; a job that
cannot remove such access SHALL fail before reading production.

#### Scenario: Unlisted member that administers the role

- **GIVEN** an account that is not listed is a member of the reader role with the right to administer it and can read the copy through the role
- **WHEN** the next refresh or snapshot starts
- **THEN** the account can no longer read the rolling copy or any snapshot

#### Scenario: Access the writer account cannot remove

- **GIVEN** an account that is not listed can read the copy through a membership in the reader role that the writer account cannot revoke
- **WHEN** a refresh starts
- **THEN** the refresh fails before reading production and the copy page names the account
- **AND** readers keep seeing the previous version of the rolling copy

#### Scenario: Membership that only administers the role

- **GIVEN** an account that is not listed holds a membership in the reader role that lets it administer the role but not use its privileges
- **WHEN** a refresh runs
- **THEN** the membership is left in place and the refresh does not fail because of it

### Requirement: Writer password stays in server secrets

The password of the account that writes the copy SHALL come from server
secrets; it SHALL NOT be stored in the copy settings and SHALL NOT be displayed
in the administration.

#### Scenario: Password entered into the copy settings

- **WHEN** a superadmin saves copy settings whose value contains a password
- **THEN** saving is rejected with the reason

#### Scenario: Copy page shows the connection without the password

- **WHEN** a superadmin opens the copy page
- **THEN** it shows the target host, port, database and writer account but no password

#### Scenario: Secret missing

- **GIVEN** the server secrets hold no password for the writer account
- **WHEN** a refresh runs
- **THEN** it fails and the copy page names the missing secret key without revealing any secret value

#### Scenario: Secret missing when the copy page opens

- **GIVEN** the copy is configured and the server secrets hold no password for the writer account
- **WHEN** a superadmin opens the copy page
- **THEN** the page states that the copy database is not reachable and names the missing secret key without revealing any secret value

### Requirement: Copy page states why the copy database cannot be read

When the copy page cannot read the state of the copy database, it SHALL say so
with the reason: for a failed connection, the reason the database client
reports, which names the server, port, account or database involved; for an
error of a query, only the error type, with the details in the log and never
the text of the error. The page SHALL NOT show a password in either case.

#### Scenario: Connection to the copy database fails

- **GIVEN** the copy settings name a host or port where no server accepts the connection, a database the server does not have, or an account whose password the server refuses
- **WHEN** a superadmin opens the copy page
- **THEN** the page states that the copy database is not reachable with the reason the database client reports for that connection, without the password

#### Scenario: Query on the copy database fails

- **GIVEN** the connection to the copy database succeeds but a query reading the state of the copy fails
- **WHEN** a superadmin opens the copy page
- **THEN** the page states that the copy database is not reachable, names only the error type and shows no text of the error
- **AND** a warning in the log records the error type and its SQLSTATE code

### Requirement: Job logs carry no production data

Log entries written by copy jobs SHALL NOT contain values of production rows; a
database error SHALL be logged by its type, its SQLSTATE code and the names of
the database objects that PostgreSQL reports for it.

#### Scenario: Load fails on a row value

- **GIVEN** a production value does not fit the type that an export definition reads or stores it as
- **WHEN** the refresh fails on that value
- **THEN** an error-level log entry names the error type and the SQLSTATE code
- **AND** no log entry of the job contains the value

#### Scenario: Cleanup fails with a database error

- **WHEN** dropping a staging or replaced schema fails with a database error
- **THEN** a warning-level log entry names the error type, the SQLSTATE code and the schema
- **AND** the entry contains no value from a production row

### Requirement: Export queries are not cut off by the application timeout

Export queries of a refresh or snapshot SHALL NOT be limited by the statement
timeout of the application's own database connections.

#### Scenario: Export query longer than 90 seconds

- **GIVEN** one export query takes longer than 90 seconds on production
- **WHEN** a refresh runs it
- **THEN** the query completes and the refresh succeeds

### Requirement: Export definitions stay aligned with the import

An automated check that needs no database connection SHALL fail when the export
definition of an importable class does not produce exactly the columns that the
class's import expects, apart from declared extra columns, or when an export
definition matches no import class and is not declared a reference table.

#### Scenario: Column missing from an export

- **GIVEN** the import of an importable class expects a column that its export definition does not produce
- **WHEN** the check runs
- **THEN** it fails and names the class and the missing column

#### Scenario: Undeclared extra column

- **GIVEN** an export definition produces a column that its import class does not accept and that is not declared as an extra column
- **WHEN** the check runs
- **THEN** it fails and names the class and the column
- **AND** the declared computed columns of `soubory` (`path`, `mimetype`, `rozsah`, `size_mb`, `sha_512`) do not fail it

#### Scenario: Export without an import class

- **GIVEN** an export definition such as `heslar_dokument_typ_material_rada` matches no import class and is not declared a reference table
- **WHEN** the check runs
- **THEN** it fails and names the export definition

#### Scenario: Import classes without a database model

- **GIVEN** the import classes `distribution` and `paradata` have no export definition
- **WHEN** the check runs
- **THEN** it does not fail on them, because they are declared as having no database model

#### Scenario: Check runs without a database

- **GIVEN** no database connection is available to the check
- **WHEN** the check runs
- **THEN** it completes and reports its result

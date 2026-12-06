# Runtime Translation Catalogs

## Purpose

Keep the translations used by AMČR web and notification processes current after supported catalog updates, with bounded work and recovery during normal operation.

## ADDED Requirements

### Requirement: Running processes adopt supported catalog publications

With automatic reload enabled, each web and Celery process SHALL adopt valid runtime catalogs at its next eligible request or task after a successful publication from Rosetta or deployment. Adoption SHALL preserve the selected language and require no additional restart of a running process.

#### Scenario: An import or backup restoration becomes visible across processes

- **GIVEN** multiple running web processes and a running Celery process have loaded the previous catalogs
- **WHEN** a translator successfully imports a catalog in Rosetta, including an import from a backup
- **THEN** eligible requests across those web processes and a notification rendered by the running Celery process use the updated translation

#### Scenario: Saving one translation becomes visible across processes

- **GIVEN** multiple running web processes and a running Celery process have loaded the previous catalogs
- **WHEN** a translator changes and successfully saves an individual entry in Rosetta
- **THEN** eligible requests and notification rendering in those processes use the changed entry

#### Scenario: A running process adopts the catalogs produced by a deployment

- **GIVEN** a process has already loaded the previous Czech and English catalogs
- **WHEN** a normal deployment completes publication of the replacement catalogs
- **THEN** the process uses the new Czech and English translations at its next eligible request or task without another restart

### Requirement: Ordinary web requests skip per-catalog metadata checks

Ordinary web requests between catalog publications SHALL skip periodic metadata checks of the individual compiled catalogs. A process MAY inspect catalog files to load a publication or retry adoption of one it has yet to adopt.

#### Scenario: Requests continue with the already adopted catalogs

- **GIVEN** a web process has adopted the current catalogs and no adoption retry is due
- **WHEN** requests arrive across normal check intervals without a new publication
- **THEN** responses use the current translations without checking the metadata of the individual compiled catalogs

### Requirement: A failed adoption preserves working translations

A process that has loaded a valid catalog set SHALL continue to serve requests or execute tasks with that set if reading or loading a publication fails. It SHALL make a bounded further attempt after a transient failure and SHALL consider a new publication at the next eligible check.

#### Scenario: Loading a published catalog fails

- **GIVEN** a web process and a Celery process each have valid catalogs in memory
- **WHEN** an eligible check finds a publication whose catalog set cannot be loaded
- **THEN** the request and task complete using the previously loaded translations and the process records a diagnostic for the failure

#### Scenario: A temporary read error clears without another catalog write

- **GIVEN** a running process kept its earlier catalog after a transient failure to load a published revision
- **WHEN** reading succeeds again and the retry becomes eligible
- **THEN** the process adopts the published catalogs without requiring a second catalog write

### Requirement: Operators have a documented deployment route for manual replacements

The operator documentation SHALL describe when Rosetta and deployment publications become visible to running processes. It SHALL direct operators to redeploy AMČR after a manual replacement of a compiled catalog on the shared volume and explain how to retain a desired change in the repository's source catalog.

#### Scenario: An operator needs to retain a manually applied translation change

- **GIVEN** an operator has replaced a compiled catalog directly on the shared volume
- **WHEN** the operator follows the documented recovery procedure
- **THEN** the guidance directs them to put the desired translation in the corresponding repository `.po` before redeploying AMČR to rebuild the runtime catalogs

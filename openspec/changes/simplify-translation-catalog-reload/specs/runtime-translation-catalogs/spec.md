# Runtime Translation Catalogs

## Purpose

Keep the translations used by AMČR web and notification processes current after supported catalog updates, with bounded work and recovery during normal operation.

## ADDED Requirements

### Requirement: Running processes adopt supported catalog publications

With automatic reload enabled, each running web worker SHALL adopt valid runtime catalogs in response to a successful publication from Rosetta or deployment. A running Celery process SHALL adopt them at its next eligible task. Adoption SHALL preserve the selected language and require no additional restart of a running process.

#### Scenario: An import or backup restoration becomes visible across processes

- **GIVEN** multiple running web processes and a running Celery process have loaded the previous catalogs
- **WHEN** a translator successfully imports a catalog in Rosetta, including an import from a backup
- **THEN** each web process handles the publication and its subsequent responses show the updated translation, and the running Celery process uses it in its next eligible notification

#### Scenario: Saving one translation becomes visible across processes

- **GIVEN** multiple running web processes and a running Celery process have loaded the previous catalogs
- **WHEN** a translator changes and successfully saves an individual entry in Rosetta
- **THEN** web workers adopt the revision through their publication notification and the next eligible Celery notification uses the changed entry

#### Scenario: A running process adopts the catalogs produced by a deployment

- **GIVEN** a process has already loaded the previous Czech and English catalogs
- **WHEN** a normal deployment completes publication of the replacement catalogs
- **THEN** a web worker adopts the new Czech and English catalogs through its publication notification and a Celery process adopts them before its next eligible task without an additional restart

#### Scenario: An idle web worker adopts consecutive publications

- **GIVEN** multiple idle web workers have loaded an earlier revision
- **WHEN** two supported publications complete in succession and each notification is processed
- **THEN** each worker adopts both revisions outside HTTP request handling and keeps its process identity

### Requirement: Ordinary HTTP requests incur zero translation reload work

Web catalog adoption SHALL run outside HTTP request handling. Ordinary HTTP requests SHALL use the worker's loaded catalogs with zero translation reload callbacks, revision checks, or catalog reload work in the request chain.

#### Scenario: Requests continue with the already adopted catalogs

- **GIVEN** a web worker has adopted the current catalogs
- **WHEN** ordinary requests arrive both before and after the background recovery interval
- **THEN** the request chain performs zero translation reload callbacks, revision lookups, or reload locks, and responses use the loaded translations

### Requirement: Web workers recover missed publications outside HTTP requests

With automatic reload enabled, web workers SHALL reconcile the latest published revision at startup and on a slow background schedule. Background reconciliation SHALL allow a worker to recover from a missed notification and from transient adoption failures while it is idle.

#### Scenario: A worker misses a publication notification

- **GIVEN** an idle web worker has the previous catalogs loaded
- **WHEN** a valid publication completes and the notification does not reach that worker
- **THEN** the worker adopts the revision at its next eligible background reconciliation without an HTTP request

#### Scenario: A worker starts after a publication

- **GIVEN** valid catalogs have been published while the web service is running
- **WHEN** a new worker starts with an earlier revision in its inherited state
- **THEN** the startup check adopts the current revision before the worker serves requests

### Requirement: A failed adoption preserves working translations

A process that has loaded a valid catalog set SHALL continue to serve requests or execute tasks with that set if reading or loading a publication fails. It SHALL make a bounded further attempt after a transient failure. A new publication SHALL be eligible on the next web notification or reconciliation, or the next eligible Celery task.

#### Scenario: Loading a published catalog fails

- **GIVEN** a web process and a Celery process each have valid catalogs in memory
- **WHEN** a web worker or Celery task detects a publication whose catalog set cannot be loaded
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

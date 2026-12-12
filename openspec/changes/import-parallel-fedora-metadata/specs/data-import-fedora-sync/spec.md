# Spec Delta

## Purpose

Defines how the data import writes its committed changes to Fedora: what runs in parallel and in which units, how many workers are used, how transactions are split, how the import stops and reports results, and the caching used while generating metadata.

## ADDED Requirements

### Requirement: Parallel metadata updates per target
The import SHALL write the Fedora metadata of its targets concurrently, one target per task, with no more than the configured number of tasks running at once. Each target SHALL keep its own Fedora transaction for its container and metadata.

#### Scenario: Targets are processed concurrently
- **GIVEN** an import with 50 Fedora targets and `FEDORA_IMPORT_WORKERS = 20`
- **WHEN** the Fedora metadata phase runs
- **THEN** up to 20 targets are written at the same time
- **AND** every target's container and metadata are committed in its own Fedora transaction

#### Scenario: Results do not depend on completion order
- **GIVEN** targets that finish in a different order than they were submitted
- **WHEN** the phase completes
- **THEN** each target's result (success, created, failed, unattempted) is recorded under that target, as in a serial run

### Requirement: Configurable worker count
The number of concurrent tasks in the Fedora metadata phase SHALL come from the `FEDORA_IMPORT_WORKERS` setting. Its default SHALL be 20, and 10 in the `dev` settings. A deployment SHALL be able to override it. A value of 1 SHALL give the serial behavior.

#### Scenario: Default outside dev
- **WHEN** the import runs with `base`- or `production`-derived settings and no override
- **THEN** at most 20 targets are written at once

#### Scenario: Default in dev
- **WHEN** the import runs with `dev` settings and no override
- **THEN** at most 10 targets are written at once

#### Scenario: Serial fallback
- **GIVEN** `FEDORA_IMPORT_WORKERS = 1`
- **WHEN** the phase runs
- **THEN** targets are written one after another, as before this change

### Requirement: Record link in its own transaction
In the import's Fedora metadata phase, a target's `/model/{model}/member` link, if missing, SHALL be created in a separate transaction committed after the target's own transaction. No transaction of the phase SHALL write both the record container and the link. Link creation elsewhere SHALL stay unchanged.

#### Scenario: New record
- **GIVEN** an INSERT import target with no Fedora container
- **WHEN** the target is written
- **THEN** the first transaction creates the container and metadata and commits
- **AND** a second transaction creates the link and commits

#### Scenario: Existing record with its link
- **GIVEN** an UPDATE import target whose container and link exist
- **WHEN** the target is written
- **THEN** only one transaction is used and no link is created

#### Scenario: Restored record without a link
- **GIVEN** a target whose Fedora container is marked deleted and whose link is missing
- **WHEN** the target is written
- **THEN** the restore and metadata are committed in the first transaction
- **AND** the link is created in a second transaction

#### Scenario: Parallel INSERTs do not deadlock
- **GIVEN** an INSERT import with many new records of the same model and 20 workers
- **WHEN** the phase runs
- **THEN** no target fails with a Fedora containment deadlock

#### Scenario: Link transaction fails
- **WHEN** a target's record transaction commits and its link transaction then fails
- **THEN** the link transaction is rolled back and the target is reported as failed
- **AND** the import handles it as any other target failure

#### Scenario: Web saves are unaffected
- **WHEN** a record is saved outside the import's metadata phase
- **THEN** a missing link is created in the same transaction as before

### Requirement: Failure handling in the parallel phase
When a target fails and "stop after error" is set, the import SHALL start no further targets, let running targets finish and record their results, report every unstarted target as unattempted, and fail the import with the first failure's error (F43). Without "stop after error", a target failure SHALL NOT stop the phase: the remaining targets SHALL be written and reported, and the import SHALL finish with errors. In both cases the failed target's open transaction SHALL be rolled back as today.

#### Scenario: One target fails while others are running, stop after error
- **GIVEN** 100 targets, 20 workers and "stop after error" set
- **WHEN** target 30 fails
- **THEN** no new target starts
- **AND** running targets finish and are reported as succeeded or failed
- **AND** unstarted targets are reported as unattempted
- **AND** the import ends as failed

#### Scenario: One target fails, continue after error
- **GIVEN** 100 targets, 20 workers and "stop after error" not set
- **WHEN** target 30 fails
- **THEN** all other targets are written and reported as succeeded or failed
- **AND** no target is reported as unattempted
- **AND** the import finishes with errors

### Requirement: User stop and lock loss in the parallel phase
A user stop request or a lost import lock SHALL stop starting new targets. Running targets SHALL finish, and unstarted targets SHALL be reported as unattempted, as in the serial run. A lost lock SHALL save the current results and end the import with the lock-lost error.

#### Scenario: User stops during the phase
- **WHEN** the user requests a stop while targets are being written
- **THEN** no new target starts, running targets finish, and the remaining targets are reported as unattempted

#### Scenario: Import lock is lost
- **WHEN** the import lock can't be refreshed during the phase
- **THEN** no new target starts, running targets finish, the current results are saved, and the import ends with the lock-lost error

### Requirement: Progress and result reporting
Progress messages and per-target results SHALL have the same content and throttling as in the serial run. Progress SHALL count completed targets.

#### Scenario: Progress advances as targets complete
- **WHEN** targets complete in any order
- **THEN** the progress message shows the number of completed targets out of the total

### Requirement: Shared code-table cache during the phase
While the phase generates metadata, rows of shared code tables SHALL be served from a cache shared by the phase's threads instead of being loaded once per document. The cache is not synchronised: a row MAY be loaded more than once when several threads request it before the first load is cached. The cache SHALL NOT be active during the data phase. Generated metadata SHALL be identical to metadata generated without the cache.

#### Scenario: Code tables are read from the cache, not per document
- **GIVEN** many targets referencing the same heslář entries
- **WHEN** the phase generates their metadata
- **THEN** each referenced heslář row is read from the database only until it is cached: typically once for the phase, and at most once per target running at the same time, never once per document

#### Scenario: Metadata is unchanged
- **WHEN** a target's metadata is generated with the cache
- **THEN** it is identical to the metadata generated without it

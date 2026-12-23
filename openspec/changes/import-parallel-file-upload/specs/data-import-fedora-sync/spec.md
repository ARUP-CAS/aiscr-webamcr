# Spec Delta

## ADDED Requirements

### Requirement: Parallel file uploads per owner
The import SHALL upload the binary files of different owners concurrently, with no more than the configured number of owners processed at once. All files of one owner SHALL be processed by one task, in one thread, in their import order. Each file SHALL keep its own Fedora transaction and the same steps, checks and results as in a serial run.

#### Scenario: Owners are processed concurrently
- **GIVEN** an import with files of 10 owners and `FEDORA_IMPORT_FILE_WORKERS = 4`
- **WHEN** the file phase runs
- **THEN** files of up to 4 owners are uploaded at the same time
- **AND** every file is uploaded and committed in its own Fedora transaction

#### Scenario: Files of one owner stay together
- **GIVEN** an owner with 3 files in the import
- **WHEN** the file phase runs
- **THEN** the 3 files are uploaded one after another by the same task, in their import order
- **AND** no file of that owner is uploaded at the same time as another file of that owner

#### Scenario: Skipped files
- **GIVEN** a file whose name already exists on its owner, or that is missing in the import directory
- **WHEN** its owner's task processes it
- **THEN** the file is reported as skipped with the same reason as in a serial run
- **AND** the owner's other files are still processed

### Requirement: Configurable file worker count
The number of owners processed at once in the file phase, and the number of records refreshed at once after it, SHALL come from the `FEDORA_IMPORT_FILE_WORKERS` setting. Its default SHALL be 4. A deployment SHALL be able to override it. A value of 1 SHALL upload the files one at a time in the main thread.

#### Scenario: Default
- **WHEN** the import runs with no override
- **THEN** files of at most 4 owners are uploaded at once

#### Scenario: Serial fallback
- **GIVEN** `FEDORA_IMPORT_FILE_WORKERS = 1`
- **WHEN** the file phase runs
- **THEN** files are uploaded one after another in the main thread
- **AND** owners are processed in the order of their first file, and each owner's files in their import order

### Requirement: Error handling in the parallel file phase
A failed file SHALL be reported with the same error result as in a serial run. With "stop after error", the owner's remaining files SHALL NOT be processed, no further owner SHALL start, running owners SHALL finish their current file, and files of owners that never started SHALL be left out of the files report, as in a serial run that stops. With "continue after error", the owner's remaining files and all other owners SHALL still be processed.

#### Scenario: Failure with stop after error
- **GIVEN** "stop after error" and an upload that fails for an owner's first file
- **WHEN** the file phase runs
- **THEN** that owner's remaining files are not uploaded
- **AND** no further owner starts and the import ends as failed
- **AND** files of owners that never started have no entry in the files report

#### Scenario: Failure with continue after error
- **GIVEN** "continue after error" and an upload that fails for one file
- **WHEN** the file phase runs
- **THEN** the failed file is reported with its error
- **AND** every other file of every owner is uploaded
- **AND** the import finishes with errors

### Requirement: User stop and lock loss in the parallel file phase
A user stop request or a lost import lock SHALL stop starting new owners. A running owner's task SHALL stop before its next file after a user stop. A lost lock SHALL save the current file results and end the import with the lock-lost error.

#### Scenario: User stops during the file phase
- **WHEN** the user requests a stop while files are being uploaded
- **THEN** no new owner starts, running owners stop before their next file, and the import ends as stopped

#### Scenario: Import lock is lost
- **WHEN** the import lock can't be refreshed during the file phase
- **THEN** no new owner starts, running owners finish, the current results are saved, and the import ends with the lock-lost error

### Requirement: File progress and result reporting
The files report, the per-row Fedora results and the history results SHALL have the same content as in a serial run. File progress SHALL count processed files and SHALL advance when an owner's files are finished.

#### Scenario: Progress advances per owner
- **GIVEN** an owner with 5 files
- **WHEN** its task finishes
- **THEN** file progress increases by 5 and the report lists all 5 files

### Requirement: Parallel metadata refresh after files
After the file phase, the metadata of every record affected by the uploaded files SHALL be refreshed concurrently, one record per task, with the same worker limit as the file phase. Each record SHALL keep its own Fedora transaction and history entry as in a serial run. Stop, failure and lock-loss handling SHALL follow the file phase rules.

#### Scenario: Owners are refreshed concurrently
- **GIVEN** files uploaded for 10 owners
- **WHEN** the metadata refresh runs
- **THEN** up to `FEDORA_IMPORT_FILE_WORKERS` owners are refreshed at once
- **AND** each owner gets one history entry and its Fedora result per affected row, as in a serial run

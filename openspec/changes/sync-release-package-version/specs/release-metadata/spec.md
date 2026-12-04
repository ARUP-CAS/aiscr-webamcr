# Release metadata

## Purpose

Keep the repository files that declare the application's version
(`CITATION.cff`, `package.json` and `package-lock.json`) equal to the released
version in the commit every release tag points to.

## ADDED Requirements

### Requirement: Release commits carry the released version

For every release, the release workflow SHALL write the tag into
`CITATION.cff` and the tag without its `v` prefix into the `version` field of
`package.json` and both root `version` fields of `package-lock.json`, and the
release tag SHALL point to a commit containing all of them. No workflow input
SHALL skip any of these files.

#### Scenario: A pre-release

- **GIVEN** a release run for the tag `v2.0.0-alpha.3`
- **WHEN** the tag is created
- **THEN** the tagged commit has `version: "v2.0.0-alpha.3"` in `CITATION.cff`
- **AND** `2.0.0-alpha.3` in `package.json` and in both root `version` fields of `package-lock.json`

#### Scenario: The release form

- **GIVEN** the manual run form of the release workflow
- **WHEN** a maintainer starts a release
- **THEN** the form offers no input that skips `CITATION.cff` or the npm manifests

### Requirement: Only the version changes in the npm manifests

The release commit SHALL change only the root version lines of `package.json`
and `package-lock.json`, and the manifests in that commit SHALL install with
`npm ci`.

#### Scenario: Manifests at 1.0.0

- **GIVEN** `package.json` and `package-lock.json` at `1.0.0`
- **WHEN** a release run for `v2.0.0-alpha.3` creates its release commit
- **THEN** the commit's diff of both manifests consists of exactly the three root version lines
- **AND** `npm ci` succeeds on that commit

### Requirement: A tag that is not written as given is refused

The release workflow SHALL fail when the version written into the npm
manifests differs from the tag without its `v` prefix, before it pushes a
release commit or creates the tag.

#### Scenario: A tag npm normalises

- **GIVEN** a release run for the tag `v2.0.0-rc.01`, which the tag pattern admits
- **WHEN** the version is written into the manifests
- **THEN** the run fails with a message naming the tag and the written value
- **AND** no release commit is pushed and no tag is created

### Requirement: A repeated release run completes

Running the release workflow again with a tag that does not exist yet SHALL
not fail because the release files on `main` already carry that version, and
SHALL create no commit when no file changes.

#### Scenario: Retry after a failed tag push

- **GIVEN** `main` already holds the release files for `v2.0.0-alpha.3` from an earlier run on the same day, and the tag does not exist
- **WHEN** the release is run again with `v2.0.0-alpha.3`
- **THEN** writing the release files succeeds without a new commit
- **AND** the tag points to the existing release commit

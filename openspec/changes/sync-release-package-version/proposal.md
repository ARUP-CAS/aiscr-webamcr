# Proposal

Source: [ARUP-CAS/aiscr-webamcr#4406](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4406).
Builds on: [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572)
and its change `harden-deployment-trust`. Line references are to `5424a86b0`.

## Why

The `version` field of `package.json` and both root `version` fields of
`package-lock.json` have read `1.0.0` since the npm migration in
[ARUP-CAS/aiscr-webamcr#3585](https://github.com/ARUP-CAS/aiscr-webamcr/pull/3585)
(`e851ddf27`), also in the commits the tags `v1.4.0`, `v2.0.0-alpha.1` and
`v2.0.0-alpha.2` point to, while `CITATION.cff` in those commits carries the
released version. The release workflow updates only `CITATION.cff`
(`new-version.yml:91-192`), and nothing fails when the manifests disagree:
`npm ci` accepts a lock file whose root version differs from `package.json`
(reproduced on copies of the manifests).

Why now: the `v2.0.0-alpha.*` series is being released, and
[ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572)
reworks the same `update_files` job (the `release` environment, actions pinned
by SHA), so this change builds on that shape instead of competing with it.

## What Changes

- Every release run writes the tag without its `v` prefix into `package.json`
  and both root `version` fields of `package-lock.json` through npm, and fails
  unless the written value equals the tag exactly: npm normalises some tags the
  tag pattern admits (`v2.0.0-rc.01` was written as `2.0.0-rc.1`, reproduced).
- A repeated run with the same tag does not fail on the version already
  written; `npm version` refuses an unchanged version unless explicitly allowed
  (reproduced).
- **BREAKING** for anything that dispatches the workflow with inputs: the
  `citation_update` input is removed and `CITATION.cff` is updated on every
  release. Of the 178 tags since the citation step exists, the only one it left
  behind is `v1.1.5-wf`, which has no GitHub release. A dispatch that still
  passes the input is expected to be rejected by GitHub (inferred, not
  verified); no caller in this repository passes it.
- `CITATION.cff` and both manifests are committed together before
  `Set final SHA`, so the release tag points to a commit carrying all three;
  the job name and the commit message cover all release files.
- Documentation that describes the release commit as a `CITATION.cff` push
  names the manifests as well.

## Capabilities

### New Capabilities

- `release-metadata`: the release workflow records the released version in the
  repository files that declare it (`CITATION.cff`, `package.json`,
  `package-lock.json`) in the commit every release tag points to.

### Modified Capabilities

None. `openspec/specs/` holds no capability yet, and `github-actions-trust`
from `harden-deployment-trust` governs the release credentials, not the files
a release writes.

## Impact

- Neither Django application behaviour nor assistant governance changes: this
  is a change to the release CI workflow and its documentation. The
  application never reads the `version` field
  (`webclient/webclient/settings/base.py:333` reads only `dependencies`), and
  the footer version comes from `Dockerfile:129`. No aiscr-management hub
  baseline or sync path supplies any file this change touches.
- Workflow: `.github/workflows/new-version.yml` (inputs, job `update_files`).
- Tests: a new regression suite matching `scripts/test_pre_commit*.py`, which
  `pre_commit.yml:173` already runs.
- Documentation: `CONTRIBUTING.md:219`,
  `docs/source/03_vyvoj/kodovaci_standardy.rst:111` and the hand-written text of
  `docs/source/12_zavislosti/github_actions.rst:415-416`; the generated block of
  that page (`:20-111`) cites `new-version.yml` line numbers that shift.
- Release runs: the release commit on `main` also changes `package.json` and
  `package-lock.json` and reaches `test` through the usual back-merge. Pushes to
  `main` start only `pre_commit.yml`, which skips release-app runs
  (`CONTRIBUTING.md:214-220`), and no workflow filters on manifest paths, so no
  new run starts.

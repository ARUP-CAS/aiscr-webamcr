# Design

Line references are to `5424a86b0` (branch
`agents/claude/4570-harden-deployment-trust`). Every file this change touches is
created or edited locally in this repository; nothing is expected from an
aiscr-management hub sync.

## Context

See proposal.md (Why) for the motivation. The job `update_files` of
`.github/workflows/new-version.yml` (`:42-197`) runs in the `release`
environment (`:45-48`) and, in order: validates the tag against
`^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$` (`:55-63`), checks out `main`
with the release app token (`:65-78`), refuses an existing tag (`:80-89`), and
runs `Update CITATION.cff` (`:91-192`) only when `inputs.citation_update` is
true (`:10-14`, `:92`). That step rewrites `version` and `date-released` with
inline Python (`:101-177`) and then stages, commits, rebases and pushes to
`main` itself (`:179-192`), printing "No changes to commit." when nothing is
staged (`:183-184`) and asking for a retry when the push fails (`:188-191`).
`Set final SHA` (`:194-197`) records `HEAD`, which `new_version` tags
(`:243`).

Evidence gathered while shaping the issue, on copies of the manifests at
`5424a86b0` with npm 12.2.3 (reproduced):

- `npm version v2.0.0-alpha.2 --no-git-tag-version --ignore-scripts` changes
  exactly three lines: `package.json:3` and `package-lock.json:3,9`.
- `npm pkg set version=…` changes only `package.json`, and
  `npm ci --dry-run --offline` still succeeds with the lock at `1.0.0`.
- `npm version v2.0.0-rc.01 …` succeeds and writes `2.0.0-rc.1`.
- Repeating `npm version` with the version already written fails with
  `npm error Version not changed`; `--allow-same-version` makes it succeed.

Regression tests for the workflows live in `scripts/test_pre_commit*.py`, which
`pre_commit.yml:173` runs on pull requests; the SSH and VPN suites already load
a workflow with `yaml` and execute a step's `run` text in a temporary workspace
(`scripts/test_pre_commit_actions_trust.py:323-372`).

## Goals / Non-Goals

**Goals:**

- Enforce the `release-metadata` requirements inside the workflow itself, so a
  newer npm on the runner image cannot change the outcome unnoticed.
- Keep one commit and one push per release, so the existing retry path still
  works.

**Non-Goals:**

- Changing how `CITATION.cff` is rewritten (`:101-177`); only its condition
  and its git block move.
- Tightening the tag pattern (`:60`), changing the branch a release checks out
  ([ARUP-CAS/aiscr-webamcr#3914](https://github.com/ARUP-CAS/aiscr-webamcr/issues/3914))
  or any credential or environment decision of `harden-deployment-trust`.
- Correcting the current `1.0.0` by hand; the first release after the merge
  does it.

## Decisions

### Write the version with npm from the runner image

A new inline step `Write package version` after `Update CITATION.cff` logs
`npm --version` and runs
`npm version "$NEW_TAG" --no-git-tag-version --allow-same-version --ignore-scripts`
with `NEW_TAG` passed through step `env`, as the other steps of the job do.
npm strips the `v` prefix and keeps `package.json` and both root fields of the
lock file consistent; `--ignore-scripts` keeps lifecycle scripts out of a job
that holds the release app token.

Alternatives: `npm pkg set` leaves the lock behind, silently; editing the JSON
with Python would hand-maintain three fields in two files and risk reformatting
them; removing the `version` field was rejected when the issue was shaped.
`actions/setup-node` was rejected by the maintainer: it would bring a
third-party action into a job with release credentials, needing a SHA pin, a
trust-registry entry and documentation, while `npm version` installs nothing.

### Verify the written value and the diff, not only the exit code

Right after `npm version`, the same step fails unless `package.json`
`version`, `package-lock.json` `version` and `packages[""].version` all equal
`${NEW_TAG#v}`, and unless `git diff --numstat` of the two manifests is either
empty (a repeated run) or exactly one changed line in `package.json` and two in
`package-lock.json`. The failure message names the tag and the written value.

The value check is what refuses a normalised tag such as `v2.0.0-rc.01`, before
anything is committed. The diff check turns "only the version changes" into an
enforced property instead of an assumption about whichever npm the runner image
ships. The tag pattern stays as it is (maintainer decision): npm's own parsing
plus this check is the single rule, and a second pattern would have to be kept
in line with the citation script (`:113-117`) and the deployment tag check.

### Update `CITATION.cff` on every release

The `citation_update` input (`:10-14`) and the condition (`:92`) are removed.
Of the 178 tags reachable from the commit that introduced the step
(`298015fd8`), 104 carry their own name in `CITATION.cff`, 73 older pre-release
tags (up to `v1.0.16-rc1`, 2024-11-24) carry it with a `-pre-release` suffix,
and only `v1.1.5-wf` (2025-06-23), a tag without a GitHub release, was left at
another version. With the manifests always written, `citation_update: false`
would no longer mean "a release without a commit to `main`", only a release
whose files disagree. If pre-releases ever need different citation handling
(an open question of
[ARUP-CAS/aiscr-webamcr#3914](https://github.com/ARUP-CAS/aiscr-webamcr/issues/3914)),
it has to follow from `environment` or the tag suffix, not from a checkbox.

### One commit step for all release files

The git block moves out of `Update CITATION.cff` into a new inline step
`Commit release metadata` between `Write package version` and `Set final SHA`.
It stages `CITATION.cff`, `package.json` and `package-lock.json`, commits with
`Update release metadata for $VERSION` only when something is staged, and keeps
the existing `pull --rebase`, push and retry message. The job is renamed
`Update release metadata`. Both writing steps therefore finish, and both checks
pass, before anything is pushed, so a refused tag leaves `main` untouched.

### Test the steps as the workflow runs them

A new suite `scripts/test_pre_commit_release_metadata.py` (picked up by the
existing discovery pattern) loads `new-version.yml` and executes the `run` text
of the three steps with bash: the version step on copies of the repository
manifests with the real npm, and the commit sequence against a temporary clone
of a local bare repository. `HOME` and `GIT_CONFIG_GLOBAL` point into the
temporary directory, because the steps run `git config --global`. The suite
fails with a clear message when bash, git or npm is missing, as the SSH suite
does for bash. Static assertions cover the removed input, the step order and
that only the commit step pushes. The suite keeps its own `ROOT_VERSION_LINES`
instead of reading the workflow's constant: it states the spec's expectation,
exactly the three root version lines, and deriving it from the step under test
would make the diff assertions compare the workflow with itself.

## Risks / Trade-offs

- [The runner image's npm may differ from the npm the tests ran with] → The
  value and diff checks run inside the release job and stop it before the
  push; the tests run on the same `ubuntu-latest` image family in
  `pre_commit.yml`, and the step logs `npm --version`.
- [A dispatch that still passes `citation_update` is rejected (inferred, not
  verified)] → No caller in this repository passes it; the change is marked
  **BREAKING** in the proposal and the pull request.
- [A re-run on a later day rewrites `date-released` and creates a second
  commit] → This is the current behaviour of the citation step and is kept;
  the version step itself never fails on a repeated tag.
- [The branch is stacked on
  [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572)]
  → Line references are pinned to `5424a86b0`; if #4572 changes `update_files`
  before it merges, rebase and re-check them.

## Migration Plan

No data migration. The pull request merges into `test` and reaches `main` with
the next `test` → `main` merge; the first release after that writes the
manifests. Rollback is reverting the workflow change; a release commit already
on `main` stays correct because it only states the released version.
Operations needing separate approval: pushing this branch and opening its draft
pull request, implementing this change (`/openspec-apply-change`), and the
first release after the merge (the existing release gate).

## Issue criteria

Mapping of the acceptance criteria of
[ARUP-CAS/aiscr-webamcr#4406](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4406)
to requirements and tasks; the live evidence comes from the first release after
the merge (tasks.md, Workflow follow-up).

Test names refer to `scripts/test_pre_commit_release_metadata.py`.

| # | Criterion (shortened) | Requirement | Tasks | Evidence in this pull request | Live follow-up |
| --- | --- | --- | --- | --- | --- |
| 1 | Tagged commit carries the version in `package.json` and both lock fields | Release commits carry the released version | 2.1, 3.1 | `test_release_commit_carries_every_release_file_once` | First release: tagged commit |
| 2 | Release commit changes only the root version lines | Only the version changes in the npm manifests | 2.1, 3.1 | `test_version_step_writes_only_the_root_version_lines`, `test_version_step_refuses_changes_beyond_the_version_lines` | First release: manifest diff |
| 3 | No `citation_update` input; `CITATION.cff` carries the tag | Release commits carry the released version | 1.1, 3.1 | `test_release_form_has_no_citation_switch` (failed at `5424a86b0`) | None |
| 4 | A tag npm normalises fails before commit and tag | A tag that is not written as given is refused | 2.1, 3.2 | `test_version_step_refuses_a_tag_npm_does_not_write_as_given`, `test_release_files_are_written_before_the_only_push`, `test_order_check_rejects_push_before_version` | None |
| 5 | A repeated run does not fail on the version step | A repeated release run completes | 2.1, 3.1 | Repeated runs in `test_version_step_writes_only_the_root_version_lines` and `test_release_commit_carries_every_release_file_once` | None |
| 6 | `npm ci` in the image build passes on the release commit | Only the version changes in the npm manifests | 2.2 | `npm ci --dry-run --ignore-scripts` on step-written manifests (usage entry) | First release: image build |
| 7 | Documentation describes the release commit with both manifests | none (documentation) | 4.1 | `CONTRIBUTING.md`, `kodovaci_standardy.rst`, `github_actions.rst` | None |

## Open Questions

- Does the SBOM that Trivy generates in `publish_images.yml` (`Generate SBOM`,
  `:199-206`) list the root package `aiscr-webamcr` from `/package.json` in
  the image (`Dockerfile:111`)? Inferred, not verified. If it does, the first
  release after the merge shows the released version there instead of
  `1.0.0`; the answer changes neither the requirements nor the tasks.

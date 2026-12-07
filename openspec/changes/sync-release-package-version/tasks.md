# Tasks

Source: [ARUP-CAS/aiscr-webamcr#4406](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4406).
Line references are to `5424a86b0`, except in group 6, which cites `a3273c62c`.
This change is stacked on
[ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572)
(`harden-deployment-trust`), which is itself stacked on
[ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544)
(`agents/codex/4394-pin-github-actions`); tracked tasks land in the draft pull request of
`agents/claude/4406-release-package-version` before this change is archived.
Work that needs the merge to `main` or a live release is listed under Workflow
follow-up. No aiscr-management hub asset or configuration sync is involved; any
future sync needs a reviewed dry run first.

## 1. CITATION.cff on every release

- [x] 1.1 Remove the `citation_update` input (`.github/workflows/new-version.yml:10-14`) and the condition of `Update CITATION.cff` (`:92`); verify with a new regression suite `scripts/test_pre_commit_release_metadata.py` that the workflow declares no `citation_update` input, that no expression references `inputs.citation_update` and that `Update CITATION.cff` has no `if`, and that the suite fails against the workflow at `5424a86b0`.

## 2. npm manifest version

- [x] 2.1 Add the inline step `Write package version` to `update_files` after `Update CITATION.cff`: log `npm --version`, run `npm version "$NEW_TAG" --no-git-tag-version --allow-same-version --ignore-scripts` with `NEW_TAG` from step `env`, then fail with a message naming the tag and the written value unless `package.json` `version`, `package-lock.json` `version` and `packages[""].version` equal `${NEW_TAG#v}` and `git diff --numstat` of the two manifests is empty or exactly 1/1 and 2/2 lines (design.md, Verify the written value and the diff); verify with regression tests that execute the step's `run` text on copies of the repository manifests in a temporary git repository: `v2.0.0-alpha.3` changes exactly the three root version lines, a second run with the same tag passes with no diff, and `v2.0.0-rc.01` fails with both values in the message.
- [x] 2.2 Run `npm ci --dry-run --ignore-scripts` on a copy of the manifests written by the step for `v2.0.0-alpha.3`; verify exit code 0 and record the command and result in the usage entry.

## 3. Shared release commit

- [x] 3.1 Move the git block of `Update CITATION.cff` (`:179-192`) into a new inline step `Commit release metadata` between `Write package version` and `Set final SHA` that stages `CITATION.cff`, `package.json` and `package-lock.json`, commits with `Update release metadata for $VERSION` only when something is staged and keeps the `pull --rebase`, push and retry message, and rename the job (`:43`) to `Update release metadata`; verify with a regression test that runs the three steps in order in a temporary clone of a local bare repository, with `HOME` and `GIT_CONFIG_GLOBAL` inside the temporary directory, that the pushed commit changes exactly those three files and carries the tag's version in each, and that a second run on the same day pushes nothing.
- [x] 3.2 Assert in the suite that `update_files` runs `Update CITATION.cff`, `Write package version`, `Commit release metadata` and `Set final SHA` in this order and that no other step of the job runs `git push`; verify that the assertion fails when the commit step is moved before `Write package version`.

## 4. Documentation

- [x] 4.1 Describe the release commit as carrying `CITATION.cff`, `package.json` and `package-lock.json` in `CONTRIBUTING.md` (`:219`), `docs/source/03_vyvoj/kodovaci_standardy.rst` (`:111`) and the hand-written text of `docs/source/12_zavislosti/github_actions.rst` (`:415-416`), and state there that every release writes them; verify that the documentation hooks of `pre-commit run --all-files` pass.
- [x] 4.2 Regenerate the generated documentation with `docs/generate_module_docs.py` (the `new-version.yml` line references in `github_actions.rst:20-111` and the script reference for the new suite); verify that a second generator run leaves no diff.

## 5. Close-out

- [x] 5.1 Map every acceptance criterion of [ARUP-CAS/aiscr-webamcr#4406](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4406) to evidence in the pull request or to the follow-up below (design.md, Issue criteria); verify that each criterion appears exactly once.
- [x] 5.2 Run `npm run openspec:validate`, `python -m unittest discover -s scripts -p 'test_pre_commit*.py' -v` and `pre-commit run --all-files`; verify that all three pass on the final tree.
- [x] 5.3 Update the rolling usage entry `.agents/reports/usage/usage-2026-12-01-sync-release-package-version.md` with runtime, model, verification and close-out; verify that it carries the required labels.

## 6. Review round 1

Source: the review of
[ARUP-CAS/aiscr-webamcr#4575](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4575#pullrequestreview-6126614473)
at `a3273c62c` (five Low findings, F1–F5). F1, F2 and F5 are taken up below.
F3, a shared Bash runner and `python3` shim for the test suites, is declined
here: the other copies and the shared home `scripts/test_shell_utils.py` come
from [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544)
and [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572),
both still in review, so the consolidation waits until the stack has merged into
`test`. F4, the stale `new-version.yml` entry of `.agents/analysis/cicd_analysis.json:73,76`,
is declined here: the file is the codebase review's T09 snapshot, and that entry
was already stale before this change (it names the `dev` branch, `yq` and
`rickstaa/action-create-tag`), so the next T09 run rewrites the entry as a whole.
The second half of F2, deriving the suite's `ROOT_VERSION_LINES` from the
workflow, is declined (design.md, Test the steps as the workflow runs them).

- [x] 6.1 In `test_version_step_refuses_a_tag_npm_does_not_write_as_given`, replace the assertion of npm's normalised value with the workflow invariant for both tags: a non-zero exit and the tag in the output, whether npm normalises or rejects the tag (review F1); verify that the suite passes and that the test no longer contains a normalised version literal.
- [x] 6.2 Add a test that puts a no-op `npm` on the test `PATH`, writes the manifests with the three root version fields at `2.0.0-alpha.3` except one left at `1.0.0`, and runs `Write package version` with `v2.0.0-alpha.3` once per field; each run must exit non-zero with the tag and the field's name (`package.json version`, `package-lock.json version`, `package-lock.json packages[""].version`) in the output (review F1, F2). Verify that the suite passes and that the run for `packages[""]` fails when that entry is temporarily removed from the value check (`new-version.yml:201`); restore the file and record the result in the usage entry.
- [x] 6.3 Describe the release App's push in `.github/workflows/pre_commit.yml:68,72` as a push of the release metadata (`CITATION.cff`, `package.json`, `package-lock.json`) instead of a citation push, keeping the line count so the generated line references in `docs/source/12_zavislosti/github_actions.rst` stay valid (review F5); verify that `grep -n -i "citation push" .github/workflows/pre_commit.yml` finds nothing and that a run of `docs/generate_module_docs.py` leaves no diff.
- [x] 6.4 Run `npm run openspec:validate`, `python -m unittest discover -s scripts -p 'test_pre_commit*.py' -v` and `pre-commit run --all-files`, and update the rolling usage entry with this round, including its outdated sentence about the task count in the pull request body; verify that all three pass on the final tree and that the entry carries the required labels.

## Workflow follow-up

- When [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572) merges, confirm that this draft pull request now targets `agents/codex/4394-pin-github-actions`, and when [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544) merges, that it targets `test`; after a squash merge of either, rebase with `git rebase --onto <new base> <old base branch>` and re-check the line references against `update_files`.
- At the next approved update of the pull request body, correct its statement that this pull request retargets `test` when [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572) merges.
- After the merge to `main`: in the first release through `new-version.yml`, confirm that the tagged commit carries the tag in `CITATION.cff` and `${tag#v}` in `package.json` and both root fields of `package-lock.json`, that its manifest diff is the three version lines, and that the image build (`npm ci`, `Dockerfile:4-6`) succeeds; record the run link. Check the release's SBOM for a root `aiscr-webamcr` entry (design.md, Open Questions).
- Sync specs or archive this change only on explicit instruction.

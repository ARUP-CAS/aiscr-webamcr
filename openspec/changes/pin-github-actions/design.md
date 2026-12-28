# Design

## Context

See [proposal.md](proposal.md) for motivation and scope. Requirements are in
[github-actions-trust](specs/github-actions-trust/spec.md),
[ci-test-results](specs/ci-test-results/spec.md) and
[deployment-automation](specs/deployment-automation/spec.md).

State at the start (base `d327f2caf`, 2026-11-22):

- Six workflow files held 33 external `uses:` references to 17 action paths,
  all by tag, plus one local reusable workflow. The policy read returned
  `allowed_actions: all` and `sha_pinning_required: false`.
- Dependabot already updated actions weekly into `test`, with the
  `docker-actions` and `attest` groups.
- The DEV test workflow fetched `results.xlsx` and `test_summary.env` from
  fixed paths and executed the summary with `source`.

The only DEV run of this branch,
[job 138090470675](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45288367885/job/138090470675)
at `65b0f6a8e`, reported success although no tests ran. The input-transport
repair had switched the remote script from `bash -c` to `bash -s`, and
`docker exec -i` in the deployment script then read the remaining script
from stdin. Comparing with the base confirmed four older gaps:

- The workflow accepted results from an earlier run.
- The runner ignored migration and test return codes, and turned a crash
  into `PASSED=0 FAILED=0` with exit 0.
- The wrappers hid failed operations and recorded a failed deployment as
  successful.
- Readiness accepted tasks that were already unhealthy.

No DEV run or deployment has exercised any later commit. Outcome format v1
(`5ae9cf45c`) was replaced by v2 (`d90182be3`) before any server ran either.

All files in this change are repository-owned local edits. Generated
assistant assets come from the hub baseline named in the proposal, and no
sync is needed.

## Goals / Non-Goals

**Goals:**

- Meet the issue's pinning, SSH, inventory and runbook criteria.
- Make the DEV test run a reliable acceptance check, preferring the smallest
  mechanism that does so.
- Keep valid workflow inputs, triggers, permissions, publishing and test
  modes unchanged.

**Non-Goals:**

- Pinning container images or replacing `docker/*` actions.
- Automatic rollback, or deployment topology changes.
- Server-side history beyond one previous test run.
- Locking against a manual test run started during a CI run.
- Compatibility with result formats that were never deployed.

## Decisions

### Pin format and release selection

Use `@<40-character-commit> # vX.Y.Z`, resolved against the upstream
repository with annotated tags peeled to commits. Each workflow uses the
latest compatible stable release, including newer majors, and every
occurrence of the same release shares one SHA and comment.

Alternatives: a pinning tool such as `pinact` adds a dependency for a
bounded inventory, and a JSON evidence snapshot duplicated the workflows (it
was removed).

Assessment on 2026-11-22:

- 15 of 16 retained paths were already at the latest release. Docker Scout
  moved to `v1.30.0`, with an identical manifest.
- CodeQL uses the action release `v4.39.4`, not the CLI bundle releases.
- All upstream repositories are active and released. The GitHub Advisory
  Database showed no active match for the selected actions, the nested
  actions or Cosign CLI `3.1.4`.
- Trivy's wrapper defaults to CLI `0.70.0`. Its three known advisories need
  alternate OCI repositories, plugin installation or Helm misconfiguration
  scanning, and none is configured here. The risk is accepted for these
  calls, not judged safe in general.

### Parser and inventory in the existing documentation tooling

`docs/generate_module_docs.py` parses the workflows and generates the
inventory on `docs/source/12_zavislosti/github_actions.rst` through the
existing `generate-module-docs` hook. The parser:

- distinguishes step actions from job-level reusable workflows;
- ignores local and commented calls;
- rejects mutable references, malformed hashes, missing comments, comments
  shared by several calls on one line, and duplicate mapping keys.

Each rejection carries a file and line diagnostic. Regression tests in
`scripts/` define the expected inventory rows independently of the
production code, so an omission cannot appear on both sides. Requiring
block style everywhere was rejected because flow syntax is already covered
by tests.

### Retain Trivy and Cosign

The operator chose on 2026-11-22 to keep both actions with pins and recorded
rationale. Replacing them would make this repository own binary
installation, verification and upgrades. Trust in the downloaded tools and
the vulnerability database remains a documented residual risk.

### Native SSH agents and key scope

- **`run-tests.yml`** starts `ssh-agent` in a setup step and passes only
  `SSH_AUTH_SOCK` and `SSH_AGENT_PID` to the later SSH and SCP steps. An
  unconditional step stops the agent.
- **`deployment.yml`** keeps the whole agent lifetime inside the SSH step,
  with an EXIT trap set before the key is loaded.

Both read the key from step environment with CRLF normalization and no
tracing. Copying the single-step `deployment.yml` pattern into
`run-tests.yml` would lose the agent between steps.

### Workflow values as data, stdin detached

Inputs and reference names travel through step environment variables and
are validated before the VPN or SSH starts. The remote script is a quoted
static heredoc run with `sudo bash -s --`. Each argument is POSIX-quoted by
`scripts/ssh_arguments.sh`, which both SSH workflows share.

`deployment.yml` checks out the requested release tag. It loads the helper
from a separate sparse checkout of `github.workflow_sha`, so tags older than
the helper stay deployable. Deployment and test commands on the server get
`< /dev/null`, so they cannot read the remaining script.

### Result directories and run identity

```text
/opt/selenium_test/                (TEST_SCREENSHOT_PATH, results root)
  results.xlsx    failed-only selection input, replaced after completed runs
  current/        emptied when a run starts; output of this run
    outcome.json      written last: run id, mode, number, state, counts, file hashes
    test_summary.env  PASSED / FAILED
    test_output.log
    results.xlsx, *.png
  previous/       the run before; never read by selection or the workflow
```

At start the runner validates the run ID: `<run_id>-<run_attempt>` from CI,
or `local-<uuid>` when run by hand. It then:

1. refuses to continue if `current/` or `previous/` is a symbolic link;
2. removes `previous/`;
3. renames `current/` to `previous/`, if present;
4. creates an empty `current/`.

The test-only output setting points the Selenium tests at `current/`.

After a completed run the merged workbook replaces the root `results.xlsx`,
and `outcome.json` is written last. The workflow downloads
`current/outcome.json`, rejects a missing file or a different run ID, then
downloads and hash-checks the listed files. A run that never started
therefore leaves the previous run's ID in place and fails. A run that
stopped after the rotation leaves no outcome and also fails. The format
keeps `version: 2`; v1 existed only in unmerged history.

Alternatives considered:

- **Ten finished runs in `runs/<id>/`.** This needed lock files, atomic
  marker publication, a 30-day rule and v1 backfill, which caused six later
  review findings. It was implemented, then removed in this revision.
- **`current/` only.** This loses the evidence of the run before the latest.
  `previous/` costs one rename.
- **A lock file held during the run.** The DEV concurrency group already
  serializes CI test runs and deployments. A manual run started during a CI
  run is a documented operator error. The run ID and hash checks catch an
  overwrite after publication.
- **Screenshots in the GitHub artifact.** This is the better place for long
  history and is left to a separate issue.

Files from the old base layout in the results root are left untouched.

### Numbered Selenium runs

For `konkretni`, the workflow passes `test_cislo` through `start_selenium_tests.sh`
as `run_tests.py -t`. Full runs and numbered selection use the same ordered
DEV module list in `webclient/selenium_test_catalog.py`. The helper uses the
standard library and ships with the deployed application. For numbered runs,
the runner parses the listed modules relative to the deployed application
root and matches the requested integer against methods on module-level
classes. It passes the single matching module, class and method as a dotted
Django label. Zero or multiple matches produce a selection error before
migration or import of the Django test modules.

The root workbook supplies test labels for failed-only selection. When a
numbered test completes, the runner validates its result workbook and merges
the new row by index into a valid root workbook. This replaces any older
label for the requested number and preserves the other rows. If the root
workbook is absent, the runner publishes the current validated workbook as
the initial root workbook. An unreadable or invalid root workbook causes a
publication error and is preserved for diagnosis.

#### Selenium documentation and DEV module list

The runner and `docs/generate_selenium_test_docs.py` use the shared helper
to read positive ASCII decimal numbers from `test_<number>_...` method names.
The generator applies the same decimal rule to `Test <number> <title>` in
the docstring and checks that the two numbers agree. It formats catalog
numbers with at least three digits, so `001` and `1000` both display in full.
Duplicate checks compare integers and detect identifiers that differ only
in zero padding.

The generator builds the catalog from the shared DEV module list. Its Git
file discovery checks for tracked `test_selenium*.py` files in `tests`
directories under `webclient/` that are missing from the list. A missing
entry or a listed module without a source file fails the hook before it
writes the catalog. For a source export, the existing filesystem fallback
checks the Selenium files present in that export.

The Actions guide describes missing prior results as a selection error for
`neuspesne`. It explains how `konkretni` can select a new test and create the
root workbook after a completed run. [PR #4609 review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4609#pullrequestreview-6213261236).

### Runner outcomes and counts

The runner:

- checks the migration result;
- reads both output streams to the end in both logging modes;
- reconciles the `Ran N tests` line, the status line and the process return
  code;
- requires at least one executed test body.

Skips and expected failures are counted separately, and the outcome counts
must add up to the total. Failed-only selection with no failures is the only
successful run with no tests executed. Selection and publication accept a
test name when every dotted part is a Python identifier
(`str.isidentifier()`), so Czech letters in Selenium method names are valid.
The names reach `manage.py test` as separate arguments without a shell.
Selenium tests register driver cleanup when the driver is created, and
classify each workbook row from their own result.

### Runner diagnostics

A runner failure is reported as
`Chyba testovacího běhu (<stage>): <type>: <message>`. Before the message is
printed or recorded:

- the configured results root is replaced by `<results-root>` in its
  configured, absolute and resolved forms;
- control characters, including line breaks, become spaces;
- the length is capped.

The runner prints this line to stderr and stores it as the outcome
`message`. Outcome validation accepts only one bounded line. For an error
outcome, `scripts/collect_test_results.py` adds the cause to the step summary
and emits one `::error::` annotation, escaping `%`, CR and LF as
workflow-command data.

Alternatives considered:

- **Fixed stage only.** This was the earlier decision, taken after CodeQL
  alert 7461 flagged a printed results path. The first DEV run that reached
  publication (run 45895898223) failed as `publication` without a cause.
  Diagnosing it needed the result artifact and a local reproduction.
- **Own validation messages only, exception type otherwise.** Nothing could
  leak, but library failures lose their detail. This is the fallback if
  hosted CodeQL flags the sanitised text.

### DEV runs only Selenium tests

The DEV default selection holds only the 11 Selenium modules. Their test
classes derive from `BaseSeleniumTestClass`, which records a workbook row for
each test so failed-only selection sees every DEV failure. The row-writing
behavior includes tests whose setup fails. [Failed test workbook rows](#every-failed-test-keeps-a-workbook-row).

This matches the split in
[ARUP-CAS/aiscr-webamcr#4465](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4465):
its inventory excludes the Selenium modules as the DEV workflow's and assigns
unit and import modules to its `fast` and `database` jobs, each with its own
summary and log artifact. A regression test fails when a default module
contains a test class outside `BaseSeleniumTestClass`.

Removed from DEV:

- the four #4450 unit and import modules
  (`core.tests.test_organization_ownership`,
  `core.tests.test_mappers.test_organizace_mapper`,
  `cron.tests.test_run_data_import_organizace` and
  `heslar.tests.test_organization_import_guard`). #4465 assigns two of them
  to its `database` job; the other two postdate its branch;
- the two Fedora integration modules. They need a deployed Fedora, are
  skipped on DEV because the integration flag is off, and #4465 excludes
  them. They now run only through the manual Docker command in the
  integration-test guide; a separate DEV step for them is follow-up.

Alternatives considered:

- **Two DEV suites with their own steps and summaries.** This changes the
  result format and the workflow, duplicates #4465, and keeps the
  reused-database failures on DEV.
- **Rerun every untracked module in each failed-only run.** This restores
  correctness but keeps mixed reporting on DEV.

### Every failed test keeps a workbook row

`BaseSeleniumTestClass` writes the workbook row only in `tearDown`. unittest
does not call `tearDown` when `setUp` raises, so a test whose Fedora reset,
database clone or `webdriver.Remote` call fails has no row. A full run still
completes and replaces the root workbook, and a failed-only run that follows
can publish the successful no-op. A failed `setUpClass` in one class of a
multi-class run, or a failed workbook write, loses rows the same way.

Two layers close this:

1. **The test records its own setup error.** Before any setup step, `setUp`
   registers a cleanup. When `tearDown` has not started and this test is
   among the result's errors, the cleanup writes an ERROR row. The container
   runs Python 3.12, where unittest runs cleanups after a failed `setUp` and
   has already added the error to the result. The row write moves out of
   `_record_test_result` into a function that does not use the driver,
   because the driver may not exist or may already be released. No Selenium
   subclass overrides `setUp`, so one cleanup covers every DEV test.
2. **The runner checks that failures and rows agree.** Before publishing a
   completed outcome, the runner compares the FAIL and ERROR rows in
   `current/results.xlsx` with the `FAILED` count parsed from unittest. When
   they differ, it publishes an error outcome that states the counts and
   leaves the root workbook unchanged. `prepare_current` empties `current/`
   for every run, so the check holds in all three modes.

Layer 1 handles the likely case, an infrastructure error during setup, as an
ordinary ERROR row that the next failed-only run selects. Layer 2 turns the
rare remaining cases into a visible error instead of a false pass. A
class-level `setUpClass` error reaches the result as unittest's
`_ErrorHolder`, which has no test number; `_exc_info_to_string` therefore
reads `progress_index` defensively and prints the error without a number,
so the run reaches the summary and the row check instead of aborting with
`AttributeError`.

Alternatives considered:

- **Layer 1 only.** A failed class setup or workbook write still loses rows.
- **Layer 2 only.** Every setup error turns a full run into an error that
  publishes no workbook, so the most likely failure becomes the most
  disruptive.
- **Let the runner add missing rows from the verbose test output.** The row
  format would then have two writers, and the runner would depend on the
  output format of unittest.

### Deployment failures, readiness and script hygiene

Every required operation in `test_deploy.sh`, `prod_deploy.sh`,
`start_selenium_tests.sh` and both CI wrappers checks its status explicitly
(`|| return $?`, `|| exit $?`). The success record is written only after
`scripts/check_stack_ready.py` confirms the required services, tasks and
health of the target stack. `scripts/deployment_helpers.sh` holds the shared
code:

- command logging;
- network and stack checks;
- stack removal;
- web-container lookup;
- log rotation;
- the Swarm precondition.

Both deployment scripts validate the whole request, including help, before
any side effect.

`set -eo pipefail` is removed from `prod_deploy.sh`. It duplicated the
explicit checks and already caused one regression (R4-F3, the Swarm message
became unreachable). On the production command it would abort on harmless
nonzero statuses that no test reproduces. The CI wrappers and DEV-only
scripts keep it: they contain few commands, each explicitly checked, and DEV
runs exercise them before any production deployment.

Older release tags run their own wrapper with its historical failure
handling. For example, `v1.4.0` can record success after a failed readiness
check, so the guide requires independent verification for such tags.

### Ordinary dependency maintenance

Keep the Dependabot ecosystem, schedule, target and groups. Updates are
reviewed by humans like any dependency. The inventory refreshes at the
existing pre-commit and release documentation points, because the
documentation CI skips bot branches. No Actions-only schedule, review dates
or privileged bot path is added.

### Inherited dependency-documentation drift (found after delivery)

Release PR [ARUP-CAS/aiscr-webamcr#4498](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4498)
failed its [pre-commit job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/47205314133/job/144610936446)
at `d039388c1` after Dependabot merged
[ARUP-CAS/aiscr-webamcr#4589](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4589) and
[ARUP-CAS/aiscr-webamcr#4590](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4590)
into `test` without refreshing the inventory. The `generate-module-docs` hook
rewrote `github_actions.rst` and exited 1, which keeps the check red until the
fix PR merges. In docs and refresh mode, `docs/licenses/convert_to_rst.py`
already refreshed `docker_images.rst` before the hooks with
`--docker-images-only`, so Docker drift never failed those runs. The Actions
inventory and the JavaScript page had no such step, and checks mode refreshed
nothing before the hooks.

The dependency-documentation step of `pre_commit.yml` now runs in every mode
and refreshes the generated dependency pages before the hooks:

- `docs/generate_module_docs.py --dependency-docs-only` replaces
  `--docker-images-only` and refreshes the Docker image page, the JavaScript
  library page and the Actions inventory. Exit code 1 still means that a file
  changed; exit code 2 signals an unreadable, unparseable, or structurally invalid
  `docker-compose*.yml` file, while `git_docker-compose*.yml` table problems end with
  exit code 1.
- Docs and refresh mode run `convert_to_rst.py`, which calls the new flag after
  the Python library table. Checks mode runs the flag alone and accepts exit
  code 1, as `convert_to_rst.py` does.
- The hook is unchanged. It still refreshes the pages on local commits, and in
  CI it reruns the generators after the refresh, so an invalid action reference
  or missing Docker metadata still fails the check.

Rejected: refreshing only in docs and refresh mode, which leaves development
PRs red on drift they did not cause; and removing the three pages from the
hook, which loses the local refresh and moves the Docker metadata validation.
Delivered in [ARUP-CAS/aiscr-webamcr#4602](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4602).

### Original PR scope freeze

From this revision on, a review finding is fixed in this PR only if this PR
introduced it and it is Critical or High. Everything else goes to a
follow-up issue. Eight review rounds showed that accepting every pre-existing
observation keeps generating new code to review.

The first live DEV run at `e0831d563` found a High defect this PR
introduced: the readiness check fails on the host's Python 3.6, which stops
every DEV and TEST deployment. The freeze keeps it in this PR (task 7.1).
The round-nine deployment-guide correction O16 is a deliberate author
exception, made in the same revision (task 7.2). Round-nine observation O15,
the OpenVPN configuration taken from the selected tag, goes to a follow-up
issue. The hosted pre-commit job at `de9a4fc8d` showed a false
`Selhalo 1 testů` error annotation because three execution tests let runner
and report output reach the job log. This Low finding was introduced by this
PR and is fixed here as a further author exception (task 7.4).

The DEV run at `de9a4fc8d` (run 45895898223) passed readiness and executed
the tests, then found two more problems:

- **Test names.** Selection and publication rejected the 17 Selenium tests
  whose names contain Czech letters, so every full run ends as an error.
  This PR introduced the ASCII-only name check, so the freeze keeps the High
  fix here (task 7.5).
- **Diagnostics.** The stage-only message hid that cause. Reporting the cause
  is a deliberate author exception, made in the same revision (task 7.6).

The run's 68 failures in `test_organizace_mapper` and
`test_run_data_import_organizace` predate this PR. These #4450 tests insert
fixed `heslar_nazev` keys into the reused DEV database. They are deferred to
[ARUP-CAS/aiscr-webamcr#4465](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4465).

A failed-only DEV run at `bca3b69d6` (run 45959732625) then reported success
without running a test. The workbook lists only Selenium tests, so the 68
failures of the previous full run were invisible to selection, and the run
published the explicit successful no-op. Before this PR the same run failed
only because the workflow read the previous run's stale summary. This PR
made the no-op explicit, so the freeze keeps this High false pass here. DEV
now runs only Selenium tests, in line with #4465 (task 7.8).

Round ten (review at `bca3b69d6`) found two Low items this PR introduced:

- **Duplicated ssh-agent key-load block.** `deployment.yml` and
  `run-tests.yml` carry the same block, and only `deployment.yml` sets the
  `~/.ssh` and `known_hosts` permissions. This is maintenance only and joins
  the SSH and VPN hardening already tracked in
  [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570),
  together with O15.
- **Stale usage sentence.** The usage entry still calls the committed 7.6
  checkbox uncommitted. The close-out corrects it (task 7.11).

Its pre-existing observations O17 (wrong `git_prod_deploy.sh` paths in the
deployment guide) and O18 (the documentation generator drops `*args`,
keyword-only and `**kwargs` parameters from function signatures) are
deliberate author exceptions, fixed in the same revision (tasks 7.9 and
7.10). The generator fix also feeds the Django module pages, so it
regenerates 99 signatures on 28 pages, each only adding missing
parameters.

Round eleven (review at `64cdbd48b`) confirmed these repairs and found one
Medium item this PR introduced: the Selenium-only guarantee does not cover a
test whose `setUp` fails, so a failed-only run can still publish the
successful no-op. The freeze would send a Medium finding to a follow-up
issue; fixing it here is a deliberate author exception, because it is the
false pass task 7.8 set out to remove
([Every failed test keeps a workbook row](#every-failed-test-keeps-a-workbook-row),
tasks 7.12 and 7.13). F1 is still not addressed in code, and round eleven
noted that #4570 does not mention it yet. Revising #4570 is follow-up.

The single-test DEV run at `64cdbd48b` (run 45999248513) stopped at
readiness in attempt 1, when `swarm_webamcr_web` stayed at 0/1 replicas. No
change in this revision touches deployment or startup, so this was the DEV
environment. Attempt 2 passed deployment, readiness, test 1 and publication.

## Risks / Trade-offs

- **Activation blocks unprepared refs.** Activating enforcement stops
  workflows on refs that still use tags. → Follow the runbook: prepare or
  retire each intended ref first.
- **Pins still trust upstream.** Pinned actions and their runtime downloads
  are still trusted code. → The assessment and residual risk are recorded,
  and normal dependency review continues.
- **Fixtures are not real Docker.** They replace `docker`, `ssh` and `sudo`
  with stand-ins. → The DEV and TEST checks in the migration plan come before
  relying on the change.
- **Workflow and DEV host must match.** A deployment-disabled run against an
  older DEV host fails because `current/outcome.json` is missing. → Run with
  deployment enabled first. The failure is visible, not a false pass.
- **A manual run during CI can mix `current/` files.** → Rare and
  documented. The run ID and hashes catch an overwrite after publication.
- **`prod_deploy.sh` has not run live.** Its first live run comes with the
  first tagged deployment. → Deploy to TEST first and verify the version and
  readiness before production.
- **Dependabot inventory lags.** A Dependabot diff can update pins before the
  inventory. → The next pre-commit CI run refreshes it before the hooks and
  proposes it through the fix PR without failing the check.
- **Exit code 1 is ambiguous.** The generator returns 1 both when it changes a
  file and when it crashes; `docker-compose*.yml` read, parse, or schema failures
  exit 2. → The refresh step accepts 1; the hook reruns the generator and reports
  the error.
- **A contributor's own stale page no longer fails CI.** → The fix PR proposes
  it, the local hook still refreshes it on commit, and the release refresh
  catches anything left behind.
- **A sanitised cause could still carry a path.** A path in a form the
  sanitiser does not recognise could appear in a message. → The root is
  replaced in three forms, fixtures cover a secret-backed root and a resolved
  root, and hosted CodeQL checks the flow. If CodeQL flags it, fall back to
  the runner's own messages and the exception type.
- **The tests removed from DEV have no hosted run until #4465 lands.** #4465's
  branch predates `core.tests.test_organization_ownership` and
  `heslar.tests.test_organization_import_guard`. → Ask its owner to add them
  to its inventory when rebasing (workflow follow-up). On DEV they only
  failed against the reused database.
- **The row check also stops runs for class-level errors.** A failed
  `setUpClass` in a multi-class run, a failed `tearDownClass`, or a test that
  unittest counts twice makes the FAIL and ERROR rows differ from `FAILED`,
  and the run ends with the count-mismatch error. A single-class
  `setUpClass` failure stops earlier with the missing-summary error. → The
  cause names the failure, and the root workbook keeps the previous run for
  selection. `_quit_driver` swallows its own errors, so the
  current base class has no path that counts one test twice.

## Migration Plan

1. Before merge, after separate approval, dispatch `Run tests` from the PR
   branch with deployment enabled. This covers stdin, deployment, readiness
   and the new result directories. Then run it with deployment disabled.
   Record run URLs, revisions and attempt IDs. Both runs are expected to
   pass, because DEV runs only Selenium tests. The single-test run 45999248513
   already passed deployment, readiness and publication at `64cdbd48b`; the
   full runs remain.
2. A colleague reviews the PR and merges it into `test`. The PR description
   gives a reading order and flags the production script changes.
3. The first TEST deployment of a release containing this change is the
   first live run of `prod_deploy.sh` and `deploy_server.sh`. Verify the
   deployed version and stack readiness independently, before any production
   deployment.
4. Promote the pinned workflows to `main`, and audit every other ref intended
   to run.
5. With separate approval, enable only `sha_pinning_required`, read it back,
   and run a pinned control and a tag-pinned probe. The probes use no secrets
   or write tokens.

Recovery: for a broken pin, prefer another verified SHA. Disabling
enforcement needs approval and a recorded policy state. Reverting the PR is
safe; an older runner ignores `current/` and `previous/`.

## Issue criteria and PR boundary

| Issue criterion | Delivered in this PR | Follow-up |
| --- | --- | --- |
| SHA pins with version comments | Complete pins, parser and tests | Normal delivery |
| Native SSH, DEV connection works | Native agent with fixture tests | DEV run (migration step 1) |
| Dependabot updates SHA and comment | Configuration kept and tested | Observed in [ARUP-CAS/aiscr-webamcr#4589](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4589), [ARUP-CAS/aiscr-webamcr#4590](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4590) |
| Enforcement on, tag run rejected | Runbook | Rollout, activation, probes |
| Registry of retained actions | Generated inventory and rationale | Normal dependency review |
| Trivy and Cosign decisions | Recorded rationale and assessment | Normal dependency review |

## Review history

Per-item evidence and dispositions are in the linked reviews and in the git
history of this file. Every round from 5 to 13 confirmed all repairs from the
round before. Pre-commit and CodeQL passed on each delivered head from
`d90182be3` to `f09a38ccb`, and the round-thirteen head's hooks passed locally.

| Round | Reviewed head | Source | Introduced | Pre-existing fixed | Main outcome |
| --- | --- | --- | --- | --- | --- |
| 1 | `0735cb560` | PR review | 5 | 4 | Parser hardening, key scope, input transport |
| 2 | `62146241c` | PR review | 1 | 1 | Summary read as data |
| DEV run | `65b0f6a8e` | [job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45288367885/job/138090470675) | 1 (stdin) | 4 | Execution reliability |
| CI | `5ae9cf45c` | [pre-commit job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45374557884/job/138377173853), [CodeQL 7461](https://github.com/ARUP-CAS/aiscr-webamcr/security/code-scanning/7461) | 2 | 0 | Executable stubs, runner diagnostics |
| 4 | `09d4d12e1` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6043320852) | 7 | 7 (O4 declined) | Selenium cleanup, counts, helpers, retention |
| 5 | `d90182be3` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6049994746) | 7 | 2 | Older tags, attempt ownership |
| 6 | `5dc50a879` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6053375832) | 5 | 1 | Lock marker, artifact contents, container lookup |
| 7 | `244db4ac5` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6061348584) | 1 | 2 | Lease markers, request validation |
| 8 | `0bae037a9` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6066800751) | 3 (docs) | 1 | Guides aligned |
| 9 | `e0831d563` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6069580737) | 0 | 1 (O16; O15 deferred) | No new findings |
| DEV run | `e0831d563` | [job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45771045340/job/139747914273), attempt 2 | 1 (host Python) | 0 | Readiness check must run on Python 3.6 |
| CI | `de9a4fc8d` | [pre-commit job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45895469093/job/140168151293) | 1 (leaked annotation) | 0 | Test output captured and asserted |
| DEV run | `de9a4fc8d` | [job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45895898223/job/140169581355), attempt 2 | 1 (test names) | 0 | Readiness passed; non-ASCII names rejected at publication; cause reporting added; #4450 failures deferred to #4465 |
| DEV run | `5932d146c` | [run 45911203331](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45911203331), attempt 1 | 0 | 0 | Completed; 17 non-ASCII names accepted; only the #4450 modules failed |
| DEV run | `bca3b69d6` | [job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45959732625/job/140374449093), attempt 1, failed-only | 1 (false pass) | 0 | No-op success despite 68 untracked failures; DEV becomes Selenium-only |
| 10 | `bca3b69d6` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6085012707) | 2 (Low) | 2 (O17, O18; O15 in #4570) | ssh-agent block to #4570; usage sentence; guide paths; generator signatures |
| DEV run | `64cdbd48b` | [run 45999248513](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45999248513), test 1 only | 0 | 0 | Attempt 1 stopped at readiness (DEV environment); [attempt 2](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/45999248513/job/140546677814) passed |
| 11 | `64cdbd48b` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6089472584) | 1 (Medium) | 0 (F1 and O15 in #4570) | Setup errors record a row; failures without a row end as an error |
| 12 | `f09a38ccb` | [review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544#pullrequestreview-6094573096) | 0 | 0 (round-eleven Medium fixed; O19 recorded) | Setup errors record a row; failures without a row end as an error |
| 13 | `d9a696354` | Review round thirteen | 2 (Low, record/spec) | 1 (O19) | `_ErrorHolder` guard; spec single-class case and change record aligned |
| Simplification | `f11aa5629` | Exploration on 2026-11-26 | - | - | Retention replaced, v1 code and `set -e` removed, specs split |
| CI (release PR) | `d039388c1` | [pre-commit job](https://github.com/ARUP-CAS/aiscr-webamcr/actions/runs/47205314133/job/144610936446) | 1 (inherited drift fails check) | 0 | Dependency pages refreshed before the hooks in every mode |

## Sources

- [GitHub: supported Dependabot ecosystems](https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories)
- [GitHub: repository Actions settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository)
- [GitHub: use an intermediate environment variable](https://docs.github.com/en/actions/reference/security/secure-use#use-an-intermediate-environment-variable)
- [Trivy action manifest at v0.36.0](https://github.com/aquasecurity/trivy-action/blob/v0.36.0/action.yaml)
- [Cosign installer manifest at v4.1.3](https://github.com/sigstore/cosign-installer/blob/v4.1.3/action.yml)
- [Docker Scout v1.30.0 release](https://github.com/docker/scout-action/releases/tag/v1.30.0)
- Trivy advisories: [OCI artifact path traversal](https://github.com/advisories/GHSA-mcj4-mphf-j9ff), [plugin manager path traversal](https://github.com/advisories/GHSA-8rc5-4fr6-64pw), [Helm decompression](https://github.com/advisories/GHSA-q3fv-x8vg-qqm4)
- [Dependabot Actions parser](https://github.com/dependabot/dependabot-core/blob/main/github_actions/lib/dependabot/github_actions/file_parser.rb)
- [GitHub runner duplicate-key handling](https://github.com/actions/runner/blob/main/src/Sdk/DTObjectTemplating/ObjectTemplating/TemplateReader.cs#L213-L219)
- [util-linux `script`: exit status and stdin](https://github.com/util-linux/util-linux/blob/master/term-utils/script.1.adoc)
- [Docker: container health filtering](https://docs.docker.com/reference/cli/docker/container/ls/#filtering---filter)

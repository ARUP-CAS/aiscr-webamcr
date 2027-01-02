# Usage: live acceptance review of moving a find to another project (#3954)

- **When:** 2026-12-22
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-6`
- **Subagents used:** none
- **MCP servers used:** none
- **Workflow context used:** `/aiscr-review-live` (in-repo tier) for #3954
- **What:** Established the expected behaviour from #3954 and its implementation #4584, then checked permissions, target projects, identifiers, files, history, Fedora, the public API and IGSN on https://amcr-test.aiscr.cz as researcher, archeologist and archivist. With the operator's approval: moves, archiving and returning of finds created for the test, a test collaboration between two test accounts, and read-only requests to the test Fedora with a login the operator supplied. Recorded defect `pas-find-project-move-D02` (reused container keeps `dcterms:replaces`).
- **Impacted:** `.agents/reports/testing_scenarios/pas-find-project-move.md` (new), `.agents/reports/testing_scenarios/index.toml`, generated `.agents/reports/testing_scenarios/INDEX.md`, this entry; hand-off scratch `.agents/local_scratch/aiscr-review-live/issue-3954/`. On the test instance: six finds created and deleted (deleted containers remain in Fedora and in the public API, two hidden IGSN records remain in the DataCite test environment), one collaboration created and deactivated, notification e-mails to test accounts.
- **Verification:** `testing_scenario_corpus.py merge`, `render` and `check`; comment shape and references through `github_issues.py approval-view post-comment`. Django and Selenium tests not executed.
- **Corrections:** the maintainer rejected `pas-find-project-move-D01` (reuse of a vacated identifier) as known and accepted behaviour; it was removed from the comment and recorded as a fact in the scenario report.
- **Close-out:** Comment posted through `github_issues.py post-comment` under the maintainer's digest approval ([ARUP-CAS/aiscr-webamcr#3954](https://github.com/ARUP-CAS/aiscr-webamcr/issues/3954#issuecomment-7969869194)) and the hand-off directory removed with `cleanup-handoff`.

# Usage: live acceptance review of organisation ownership inheritance (#4340)

- **When:** 2026-12-22
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-6`
- **Subagents used:** none
- **MCP servers used:** none
- **Workflow context used:** `/aiscr-review-live` (in-repo tier) for #4340
- **What:** Established the expected behaviour from #4340 and its implementation #4450, confirmed a three-level NPÚ chain in the public test metadata, and compared details, actions, lists, maps, pickers and autocompletes on https://amcr-test.aiscr.cz for archeologists at each level, one outside the tree and an archivist. With the operator's approval: aggregate read-only counts on the TEST database, one edit with restore on an AZ1 action, and cyclic `soucast` values submitted to the organisation admin form (all refused). Recorded defect `organization-hierarchy-ownership-D01` (organisation snapshot not refreshed) and one pre-existing observation (find map in record pages).
- **Impacted:** `.agents/reports/testing_scenarios/organization-hierarchy-ownership.md` (new), `.agents/reports/testing_scenarios/index.toml`, generated `.agents/reports/testing_scenarios/INDEX.md`, this entry; hand-off scratch `.agents/local_scratch/aiscr-review-live/issue-4340/`; on the test instance two saves of one action (value restored).
- **Verification:** `testing_scenario_corpus.py render`, `check` and `validate`; comment shape and references through `github_issues.py approval-view post-comment`. Django tests not executed (no GDAL locally, no CI job).
- **Close-out:** Comment posted through `github_issues.py post-comment` under the maintainer's digest approval ([ARUP-CAS/aiscr-webamcr#4340](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4340#issuecomment-7956588668)) and the hand-off directory removed with `cleanup-handoff`; report, index, view and this entry committed to `new-testing-scenarios` on the maintainer's order.

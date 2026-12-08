# Usage: public-pages-footer

Rolling entry for the OpenSpec change `public-pages-footer`
([ARUP-CAS/aiscr-webamcr#4616](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4616)).

- **When:** 2026-12-08.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** One session in two phases.
  (1) `aiscr-plan-issue` developed the issue above, whose description was empty, into its posted Czech description by reading the footer, base templates, footer styles, error-page handling and the image build: the login page, the `_auth_base.html` pages and the public Oznámení pages have no footer, and the footer's year and version are placeholders that `Dockerfile:129-130` rewrites in `base_logged_in.html` only; the maintainer chose the public pages as scope, an identical footer, runtime year and version, the výpis pages and error pages out of scope, and the issue was retitled.
  (2) `aiscr-plan-from-issue` promoted it into this change on `agents/claude/4616-public-pages-footer` (from `41adfee55`); the maintainer chose an explicit include per layout, no Verze entry for an empty version, and a commit link for non-release versions.
- **Impacted:** `openspec/changes/public-pages-footer/` (`.openspec.yaml`, proposal, `specs/site-footer/spec.md`, design, tasks); this entry. Outside the repository: the description and title of the issue above, and the draft pull request opened from this commit.
- **Subagents used:** none.
- **MCP servers used:** none.
- **Workflow context used:** `aiscr-plan-issue`, `aiscr-plan-from-issue`.
- **Verification:** The issue body passed `github_issues.py verify-composition` (no findings) before posting, and a re-gather after posting showed it workflow-owned with the posted digest and not edited since; `assess-readiness` reported the issue ready with no missing or empty section. `npm run openspec:validate` passed 5 of 5 items and `openspec validate public-pages-footer --strict` passed. Cited line numbers were checked against `41adfee55`.
- **Corrections:** None.
- **Close-out:** The change's planning artifacts are complete and no task is started; implementation waits for a separate instruction to run `openspec-apply-change`.

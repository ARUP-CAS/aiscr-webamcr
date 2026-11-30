# Usage: sync-release-package-version

Rolling entry for the OpenSpec change `sync-release-package-version`
([ARUP-CAS/aiscr-webamcr#4406](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4406)).

- **When:** 2026-12-01.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** One session in two phases.
  (1) `aiscr-plan-issue` developed the issue above, whose description was empty, into its posted description by investigating the release workflow, the manifests at each release tag and npm's behaviour on copies of the manifests (version bump, normalisation of `v2.0.0-rc.01`, repeated runs, `npm ci` with a mismatched lock); the maintainer chose `npm version`, an always-on bump, no manual correction of `1.0.0`, a cross-reference to [ARUP-CAS/aiscr-webamcr#3914](https://github.com/ARUP-CAS/aiscr-webamcr/issues/3914), line references on the branch of [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572), and removal of `citation_update`.
  (2) `aiscr-plan-from-issue` promoted it into this change on the stacked branch `agents/claude/4406-release-package-version` (from `5424a86b0`); the maintainer chose the runner's preinstalled npm, no change to the tag pattern and inline workflow steps.
- **Impacted:** `openspec/changes/sync-release-package-version/` (proposal, `specs/release-metadata/spec.md`, design, tasks); this entry. Outside the repository: the description and title of the issue above.
- **Subagents used:** none.
- **MCP servers used:** none.
- **Workflow context used:** `aiscr-plan-issue`, `aiscr-plan-from-issue`.
- **Verification:** Before the commit: `openspec validate sync-release-package-version --strict` reports the change valid; `npm run openspec:validate` passes 3 of 3 items (the existing archive note on `harden-deployment-trust` is unchanged); `pre-commit run --files` on the change and this entry passes with no file modified. The npm behaviour cited in the change was reproduced with npm 12.2.3 on copies of the manifests at `5424a86b0`; the per-tag `CITATION.cff` counts come from `git show <tag>:CITATION.cff` over the 178 tags reachable from `298015fd8`.
- **Corrections:** The maintainer asked for line references and the branch base to follow `agents/claude/4570-harden-deployment-trust` rather than `test`, because it reworks the release workflow; the issue description and this change cite `5424a86b0`. The maintainer asked to remove `citation_update`; the session checked its use across all release tags before folding it in.
- **Close-out:** Planning artifacts only; no workflow, test or documentation file is changed yet. The commit, the branch push and the draft pull request are each made only after the maintainer approves their exact content. During the pre-commit check the session ran `git add -N --dry-run`, which does not write the index; `git status` confirmed nothing was staged. Implementation needs a separate `/openspec-apply-change sync-release-package-version` instruction.

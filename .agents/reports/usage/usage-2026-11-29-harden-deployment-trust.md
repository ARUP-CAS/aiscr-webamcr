# Usage: harden-deployment-trust

Rolling entry for the OpenSpec change `harden-deployment-trust`
([ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570)).

- **When:** 2026-11-29.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** Promoted the issue above into the change `harden-deployment-trust` with `aiscr-plan-from-issue`: proposal, three spec deltas (`github-actions-trust`, `deployment-automation`, new `deployment-provenance`), design and tasks on the stacked branch `agents/claude/4570-harden-deployment-trust`. The same session first developed that issue with `aiscr-plan-issue`; its posted description is the change's source.
- **Impacted:** `openspec/changes/harden-deployment-trust/` and this entry. No code, workflow or repository setting changed.
- **Subagents used:** none.
- **MCP servers used:** none.
- **Workflow context used:** `aiscr-plan-issue`, `aiscr-plan-from-issue`.
- **Verification:** `openspec validate harden-deployment-trust --strict` passes; it reports, as expected, that archive needs `pin-github-actions` archived first.
- **Close-out:** Planning only. Implementation has not started and needs a separate instruction (`/openspec-apply-change harden-deployment-trust`).

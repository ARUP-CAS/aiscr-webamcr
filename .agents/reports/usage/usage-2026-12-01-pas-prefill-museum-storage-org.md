# Usage: plan museum prefill of the PAS storage organisation aiscr-webamcr

- **When:** 2026-12-01
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **What:** Shaped [ARUP-CAS/aiscr-webamcr#4574](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4574) with `/aiscr-plan-issue` and promoted it with `/aiscr-plan-from-issue` into the OpenSpec change `pas-prefill-museum-storage-org`, which introduces the capability `pas-find-storage`. Scope decided with the maintainer: both the "Potvrdit" and "Uložení" modals, museum type `HES-001127` only, and a visible notice on prefill.
- **Impacted:** `openspec/changes/pas-prefill-museum-storage-org/` (proposal, spec, design, tasks) and this usage entry. The issue body and its provenance comment were updated on GitHub under exact-content approval.
- **Subagents used:** None.
- **MCP servers used:** None.
- **Workflow context used:** `aiscr-plan-issue`, `aiscr-plan-from-issue`; issue thread and parent [ARUP-CAS/aiscr-management#181](https://github.com/ARUP-CAS/aiscr-management/issues/181) gathered through the engine.
- **Verification:** `npm run openspec:validate` and `openspec validate pas-prefill-museum-storage-org --strict` passed.
- **Close-out:** Planning artifacts complete; implementation not started and awaits `/openspec-apply-change pas-prefill-museum-storage-org`.

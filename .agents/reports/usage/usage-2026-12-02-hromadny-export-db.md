# Usage: plan the readable copy of the AMČR database aiscr-webamcr

- **When:** 2026-12-01 – 2026-12-02
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **What:** Shaped [ARUP-CAS/aiscr-webamcr#4550](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4550) with `/aiscr-plan-issue` and promoted it with `/aiscr-plan-from-issue` into the OpenSpec change `hromadny-export-db`, which introduces the capability `readable-db-copy`. Decided with the maintainer: a separate copy database filled from one production snapshot (option A), a rolling copy plus named snapshots as schemas, the extended variant as views, WKT geometries, full data with read-only access for listed accounts, the writer password in server secrets, mutual exclusion with the bulk import, and a drift check without a database. The issue attachment's SQL was read, compared statically with the import mappers, and timed read-only on TEST.
- **Impacted:** `openspec/changes/hromadny-export-db/` (proposal, spec, design, tasks) and this usage entry. The issue body, its title and its provenance comment were updated on GitHub under exact-content approval.
- **Subagents used:** None.
- **MCP servers used:** None.
- **Workflow context used:** `aiscr-plan-issue`, `aiscr-plan-from-issue`; the issue, its parent [ARUP-CAS/aiscr-webamcr#391](https://github.com/ARUP-CAS/aiscr-webamcr/issues/391) and its thread gathered through the engine; read-only timing probes on TEST through a maintainer-provided libpq service, with no row data read into the session.
- **Corrections:** The maintainer narrowed the drift check to a static comparison without a database instead of running the export queries in CI, and replaced the issue's automatic snapshot retention with manual deletion plus error logging on lack of space; both are recorded in the change.
- **Verification:** `npm run openspec:validate` and `openspec validate hromadny-export-db --strict` passed.
- **Close-out:** Planning artifacts complete; implementation not started and awaits `/openspec-apply-change hromadny-export-db`.

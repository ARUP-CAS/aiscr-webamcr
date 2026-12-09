# Usage: generated compose services table in the deployment docs (#4334)

## Promotion - 2026-12-09

- **When:** 2026-12-09
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **Subagents used:** none
- **MCP servers used:** none
- **Workflow context used:** `aiscr-plan-issue` (second shaping round of ARUP-CAS/aiscr-webamcr#4334, posted under exact-content approval), then `aiscr-plan-from-issue`; OpenSpec change `generate-compose-services-table` (schema `spec-driven`).
- **What:** Re-verified the issue's findings against `test` at `83dbd6d57`: the `memcached` finding was already resolved by ARUP-CAS/aiscr-webamcr#4420, the four missing services and the `git_docker-compose.yml` description remain wrong, and the development section lists `pgadmin`, which `docker-compose-dev-local-db.yml` does not define. The maintainer chose to generate the listing. Created the OpenSpec change with proposal, design (D1-D7), tasks and the new `deployment-documentation` capability spec.
- **Impacted:** `openspec/changes/generate-compose-services-table/` (`.openspec.yaml`, `proposal.md`, `design.md`, `tasks.md`, `specs/deployment-documentation/spec.md`), this entry; on GitHub, the body and provenance comment of ARUP-CAS/aiscr-webamcr#4334 and the draft pull request for branch `agents/claude/4334-compose-services-table`.
- **Verification:** `openspec validate generate-compose-services-table --strict` and `npm run openspec:validate` passed (5 changes, 0 failed); `assess-readiness` reported the issue ready with no shape findings.
- **Close-out:** Planning artifacts and this entry are committed on `agents/claude/4334-compose-services-table` and opened as a draft pull request after explicit approval. Implementation has not started; it needs a separate `/openspec-apply-change generate-compose-services-table` instruction.

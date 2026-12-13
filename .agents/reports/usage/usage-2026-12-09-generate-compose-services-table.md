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

## Implementation - 2026-12-09

- **When:** 2026-12-09
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **Subagents used:** none
- **MCP servers used:** none
- **Workflow context used:** `openspec-apply-change` for `generate-compose-services-table`, started on the maintainer's explicit instruction after the draft pull request ARUP-CAS/aiscr-webamcr#4622 was opened.
- **What:** `docs/generate_module_docs.py` renders the compose services table into a marked block of `nasazovani.rst` in the full run only: one row per service of the three deployment modes, one column per mode, cells stating a pulled image (without tag and digest) or a local build with its Dockerfile. It stops without rewriting the page on a service without a description, a description without a service, a service defined twice in one mode, or missing markers. New `docs/compose_services_meta.yaml` describes the 18 services. The page's hand-written service lists and comparative sentences are replaced by the generated table and a reference to it; `CONTRIBUTING.md` names the new output and the regeneration rule.
- **Impacted:** `docs/generate_module_docs.py`, new `docs/compose_services_meta.yaml`, `docs/source/02_instalace_nasazeni/nasazovani.rst`, `CONTRIBUTING.md`, new `scripts/test_generate_compose_services.py`, `scripts/test_generate_github_actions.py` (the new step added to its isolated full-run lists), regenerated `docs/source/03_vyvoj/dokumentacni_skripty/generate_module_docs.rst`, `docs/source/03_vyvoj/projektove_skripty/index.rst` and new `docs/source/03_vyvoj/projektove_skripty/test_generate_compose_services_py.rst`, `openspec/changes/generate-compose-services-table/tasks.md`, this entry. No kind C plumbing path was touched.
- **Verification:** `python -m unittest discover -s scripts -p 'test_generate_*.py'` ran 52 tests OK, including 12 new ones (cells, row order and header, idempotence, stale rows, each failure case leaving the page byte-identical, full-run and `--dependency-docs-only` wiring, and the repository's own compose files fully described). Two consecutive full generator runs exited 1 then 0; the generated table has 18 rows, includes `redis-exporter`, `celery_exporter`, `cadvisor` and `postgresql_exporter`, has no `pgadmin` row, and shows `Dockerfile-DEV` in the `git_docker-compose.yml` cells of `celery_worker` and `celery_beat`. Counter-check: a hand-edited table row made the `generate-module-docs` hook exit 1 and restore the page byte-for-byte. `pre-commit run --all-files` passed. The full Sphinx build was not run: the project venv has no Sphinx and `docs/source/conf.py` calls `django.setup()`, which needs GDAL. Instead a disposable `python:3.12.15-bookworm` container (repository mounted read-only, removed after the run) built `nasazovani.rst` with the two pages it links to, using Sphinx 9.1.1 because the pinned 9.2.0 does not support Python 3.12: the table rendered with 18 data rows, the section reference and the link to the Docker image page resolved, and the only warning on the page was the pre-existing link to `dockerfile_stages` (line 32), absent from that reduced build.
- **Close-out:** All 12 tracked tasks are complete in the working tree. Nothing from this implementation is staged, committed or pushed; archive and the cross-reference on the issue remain workflow follow-up.

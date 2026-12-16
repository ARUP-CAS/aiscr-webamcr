# Usage: keep hook diagnostics after documentation failure and record malformed compose files

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed two verified Low findings from the seventh AIS CR review round of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660): `_compose_images` now records a compose file whose YAML has no `services` mapping in `skipped_files` and emits `warning: <file> nemá sekci services`, so the failure contract (warning, code 2) applies instead of silently producing incomplete versions; the pre-commit workflow runs the hook step after a failed dependency-documentation step (with all prior setup and test steps successful) so `precommit.clean.log` warnings still reach the check report and sticky comment. Updated the round-2 usage entry's superseded exit-code-1 wording.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_docker_images.py`, `.github/workflows/pre_commit.yml`, `scripts/test_pre_commit_workflow.py`, `.agents/reports/usage/usage-2026-12-16-4660-review-round-2-fix.md`, generated `docs/source/03_vyvoj/projektove_skripty/test_generate_docker_images_py.rst` and `docs/source/03_vyvoj/projektove_skripty/test_pre_commit_workflow_py.rst`, this entry.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (65 tests) and `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_pre_commit_workflow.py" -v` passed; pre-commit hooks run on commit.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

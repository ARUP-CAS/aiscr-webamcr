# Usage: use a distinct exit code for compose parser failures

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed the verified Low integration finding from the fourth AIS CR review round of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660): a compose read/parse failure in `generate_dependency_docs` now exits with code 2 instead of 1, so it is not confused with the generator's "documentation changed" exit code 1. `convert_to_rst.py` therefore reports and propagates the failure, and the CI dependency-documentation step no longer records the compose failure as a successful refresh. Module and `generate_dependency_docs` docstrings and the exit-path test now use code 2; the OpenSpec design note records exit code 2 as well.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_docker_images.py`, `openspec/changes/pin-github-actions/design.md`, generated `docs/source/03_vyvoj/dokumentacni_skripty/generate_module_docs.rst`, `.agents/reports/usage/usage-2026-12-16-4660-review-round-3-fix.md`, this entry.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (63 tests) passed; pre-commit hooks run on commit.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

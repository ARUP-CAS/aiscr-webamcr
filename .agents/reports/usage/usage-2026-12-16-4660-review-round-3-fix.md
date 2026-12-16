# Usage: fix all round-2 review follow-up findings on the compose image parser

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed the four Low findings and the `fix-in-pr` pre-existing observation from the third AIS CR review round of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660). Warning detail from PyYAML exceptions is flattened onto the single `warning:` line so CI extraction keeps the parse location. `generate_docker_images_rst` now parses compose files before the missing/empty metadata returns and returns before writing when a compose file was skipped; `generate_dependency_docs` exits with a failure code immediately after a compose failure, before the JS and Actions generators. The round-2 usage entry now lists the regenerated test-method page, and the failure-exit/SystemExit contract is documented in the module and `generate_dependency_docs` docstrings. Tests cover flattened warnings, failure detection with missing metadata, and that the other dependency generators are skipped on failure.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_docker_images.py`, `.agents/reports/usage/usage-2026-12-16-4660-review-round-2-fix.md`, generated `docs/source/03_vyvoj/dokumentacni_skripty/generate_module_docs.rst` and `docs/source/03_vyvoj/projektove_skripty/test_generate_docker_images_py.rst`, this entry.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (63 tests) passed; pre-commit hooks run on commit.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

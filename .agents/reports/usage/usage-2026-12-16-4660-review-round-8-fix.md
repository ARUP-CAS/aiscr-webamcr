# Usage: finish compose failure contract, docstrings, and cancellation gate

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed three verified Low findings from the eighth AIS CR review round of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660): `_compose_images` now records and warns about non-mapping service definitions and non-string non-null image values so malformed service entries join the failure contract; module and function docstrings, the error message, the generated docs, and the OpenSpec note now cover unreadable, unparseable, and structurally invalid compose files; the pre-commit workflow hook condition uses `!cancelled()` instead of `always()` so cancelled runs do not start expensive hooks.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_docker_images.py`, `.github/workflows/pre_commit.yml`, `scripts/test_pre_commit_workflow.py`, `openspec/changes/pin-github-actions/design.md`, generated `docs/source/03_vyvoj/dokumentacni_skripty/generate_module_docs.rst` and `docs/source/03_vyvoj/projektove_skripty/test_generate_docker_images_py.rst`, this entry.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (66 tests) and `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_pre_commit_workflow.py" -v` passed; pre-commit hooks run on commit.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

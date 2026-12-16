# Usage: close remaining compose parser edge cases and workflow docs

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed four verified Low findings from the ninth AIS CR review round of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660): empty whitespace-only image values are now warned and recorded in `skipped_files`; warning components (compose filename and service key) are flattened to one line so only the first line is prefixed `warning:` and service detail is not lost; `compose_service_source` and `collect_compose_services` reject non-string image values consistently with the image scanner before any `nasazovani.rst` rewrite; and `kodovaci_standardy.rst` documents the hook step running after a failed dependency-documentation step with diagnostics in the failure report. Docstrings now mention invalid image values.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_docker_images.py`, `scripts/test_generate_compose_services.py`, `docs/source/03_vyvoj/kodovaci_standardy.rst`, generated `docs/source/03_vyvoj/dokumentacni_skripty/generate_module_docs.rst`, `docs/source/03_vyvoj/projektove_skripty/test_generate_docker_images_py.rst`, and `docs/source/03_vyvoj/projektove_skripty/test_generate_compose_services_py.rst`, this entry.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (68 tests) and `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_pre_commit_workflow.py" -v` (13 tests) passed; pre-commit hooks run on commit.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

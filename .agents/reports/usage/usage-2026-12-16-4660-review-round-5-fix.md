# Usage: handle non-UTF-8 compose files in compose services table

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed the verified Low integration finding from the fifth AIS CR review round of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660): `collect_compose_services` and `load_compose_service_descriptions` now catch `UnicodeDecodeError` alongside `OSError` and `yaml.YAMLError`, so a non-UTF-8 deployment-mode compose file in the full generator run is reported as a problem instead of crashing with a traceback and exit code 1 before the compose parser can emit its `warning:` and exit code 2. Added a regression test for a non-UTF-8 `docker-compose.yml`.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_compose_services.py`, generated `docs/source/03_vyvoj/projektove_skripty/test_generate_compose_services_py.rst`, this entry.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (64 tests) passed; pre-commit hooks run on commit.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

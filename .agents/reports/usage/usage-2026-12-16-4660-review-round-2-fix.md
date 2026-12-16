# Usage: fix second-round review findings on the compose image parser

- **When:** 2026-12-16
- **Agent / runtime:** Kilo (CLI agent)
- **Model / backend:** `e-infra-cz/deepseek-v4.1-flash-thinking`
- **What:** Addressed F-INT-1 and F-INT-2 (both Low) of the second AIS CR review of [ARUP-CAS/aiscr-webamcr#4660](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4660). F-INT-1: a skipped compose file now sets `_compose_load_failed`, so `generate_dependency_docs` fails the generator with a nonzero failure code instead of passing silently, and the warning starts with the `warning:` prefix that `.github/workflows/pre_commit.yml` extracts into the PR check report. F-INT-2: `sys.stderr` is reconfigured to UTF-8 alongside stdout and the warning line drops the `⚠` glyph; the skip regression test asserts the `warning:` prefix, both filenames, and no glyph, and new tests cover the failure flag and exit path.
- **Impacted:** `docs/generate_module_docs.py`, `scripts/test_generate_docker_images.py`, generated `docs/source/03_vyvoj/projektove_skripty/test_generate_docker_images_py.rst`, this entry; `.pre-commit-config.yaml` is protected and was not edited.
- **Verification:** `.venv/Scripts/python.exe -m unittest discover -s scripts -p "test_generate_*.py" -v` (62 tests) passed; local pre-commit hook execution was not run.
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` and pushed to the pull request on the maintainer's order.

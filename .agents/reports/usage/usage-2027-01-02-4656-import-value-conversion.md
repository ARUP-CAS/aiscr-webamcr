# Usage: 4656-import-value-conversion

Minimal entry for cases 2a and 2b of [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`; the test runs were delegated to a Haiku subagent.
- **What:** `IntegerImportField` rejects text that is not a whole number instead of taking its first group of digits. `BooleanImportField` reads an empty cell as NULL; fields without `null` still reject it in the required-field and model checks.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_boolean_import_fields.py`; `webclient/core/tests/test_mappers/test_datetime_import_fields.py`; generated `docs/source/04_django_aplikace/04_02_moduly/core/import_data_mappers.rst`; this entry.
- **Verification:** All 88 tests of the two changed test modules and `cron.tests.test_run_data_import_validation` passed in Docker, in two runs: 5 Boolean tests needed redis, which was stopped in the first run. Not checked that the new tests fail without the fixes.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

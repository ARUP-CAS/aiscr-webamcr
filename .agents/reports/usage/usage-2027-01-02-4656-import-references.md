# Usage: 4656-import-references

Minimal entry for cases 1a and 1b of [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656) and for references within one batch, on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`; the test run was delegated to a Haiku subagent.
- **What:** `DateImportField` reports a date shifted out of the supported range as an invalid value. `VazbaLookupImportField` reports a missing document part, documentation unit or document as a missing reference. Validation also accepts a component whose document part or documentation unit is inserted by an earlier row of the same batch; this is an addition outside the issue, requested by the maintainer.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_datetime_import_fields.py`; `webclient/core/tests/test_mappers/test_komponenta_mapper.py`; `webclient/cron/tests/test_run_data_import_komponenta.py`; `webclient/cron/tests/test_run_data_import_validation.py`; generated `docs/source/04_django_aplikace/04_02_moduly/core/import_data_mappers.rst`; this entry.
- **Verification:** All 109 tests of the four changed test modules passed in Docker. Not checked that the new tests fail without the fixes.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

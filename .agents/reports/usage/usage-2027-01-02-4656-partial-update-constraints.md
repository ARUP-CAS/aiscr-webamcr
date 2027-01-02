# Usage: 4656-partial-update-constraints

Minimal entry for cases 3a and 3b of [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`.
- **What:** When a row updates any column of a CHECK or unique constraint, validation checks the whole constraint and takes the columns missing from the CSV from the stored record. This includes uniqueness within the batch. INSERT is unchanged.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_model_validation.py`; `webclient/cron/tests/test_run_data_import_validation.py`; generated `docs/source/04_django_aplikace/04_02_moduly/core/import_data_mappers.rst`; this entry.
- **Verification:** The record check was tried on local data without saving: the 3a and 3b collisions were rejected and the control changes accepted. The new and existing tests were not run for this change.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

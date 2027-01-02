# Usage: 4656-delete-document-parts

Minimal entry for deleting document parts together with an archaeological record in the import, on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)). Not requested in [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656); decided by the maintainer during the work on it.

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`.
- **What:** When the import deletes an archaeological record, it also deletes the linked document parts, as the application's delete view does. The documents stay. Validation predicts the deleted parts, so a later row deleting one of them is rejected.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_model_validation.py`; generated module docs; this entry.
- **Verification:** Formatting and syntax checks passed. The new test and the rest of the test suite were not run after this change.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

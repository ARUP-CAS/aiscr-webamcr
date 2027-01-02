# Usage: 4656-delete-archeologicky-zaznam

Minimal entry for the import deletion of archaeological records, found while testing case 3c of [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`; the test run was delegated to a Haiku subagent.
- **What:** Before deleting an archaeological record, the import deletes its documentation units and external links with its own Fedora transaction, as the application does. Before, the import failed on a record with a documentation unit that has a component link.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_model_validation.py`; generated module docs; this entry.
- **Verification:** 113 tests passed in Docker: `test_model_validation`, `test_run_data_import_validation`, `test_run_data_import_archeologicky_zaznam_akce`, `test_run_data_import_lokalita`, `test_run_data_import_externi_odkaz`. Fedora is mocked in them. The rest of the test suite was not run.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

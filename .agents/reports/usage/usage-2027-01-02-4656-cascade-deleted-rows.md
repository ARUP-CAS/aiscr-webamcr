# Usage: 4656-cascade-deleted-rows

Minimal entry for case 3c of [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`; the test run was delegated to a Haiku subagent.
- **What:** Validation rejects a DELETE row whose record an earlier row already removes together with another record, by database cascade or by a model signal (`ImportDataCascadeDeletedInBatchError`). DELETE rows for distributions and paradata no longer count as deleting the file. Signal docstrings and the generated signal overview point to `_get_records_deleted_by_signals`, which has to be kept in step with the signals by hand.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_model_validation.py`; docstrings in `signals.py` of `arch_z`, `core`, `dj`, `dokument`, `ez`, `pas`, `pian` and `uzivatel` and in `webclient/xml_generator/models.py`; `locale/cs` and `locale/en` `django.po`; `docs/generate_module_docs.py` and the generated pages; this entry.
- **Verification:** 82 tests of `test_model_validation`, `test_run_data_import_validation` and `test_run_data_import_adb` passed in Docker. Three import tests (`test_import_of_deleted_*_matches_validation`) and the docstring changes were added after that run, and the tests were not run again. Not checked that the new tests fail without the fix.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

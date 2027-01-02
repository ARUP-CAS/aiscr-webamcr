# Usage: 4656-unexpected-row-error

Minimal entry for the row-level handling of unexpected exceptions from [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`.
- **What:** An unexpected exception during import validation rejects only its own row and validation continues. A lost database connection or an unresponsive Fedora still stops the whole validation.
- **Impacted:** `webclient/cron/tasks.py`; `webclient/cron/tests/test_run_data_import_validation.py`; `locale/cs` and `locale/en` `django.po`; this entry.
- **Verification:** Formatting, syntax and `msgfmt --check` passed. The two new tests and the rest of the test suite were not run.
- **Close-out:** Committed and pushed at the maintainer's instruction.

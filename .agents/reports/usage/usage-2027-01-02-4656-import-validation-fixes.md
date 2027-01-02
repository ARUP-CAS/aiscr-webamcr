# Usage: 4656-import-validation-fixes

Minimal entry for the bulk import validation bugs in [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`.
- **What:** Compared the eight cases of the issue with the code on the branch. Case 1c was already fixed by `511f58df7`; added its regression test, which runs the validation of a partial UPDATE of `osoby.csv` with empty length-limited cells.
- **Impacted:** `webclient/cron/tests/test_run_data_import_validation.py`; this entry.
- **Verification:** Syntax check only. The new test was not run.
- **Close-out:** Committed and pushed at the maintainer's instruction. The other seven cases are open.

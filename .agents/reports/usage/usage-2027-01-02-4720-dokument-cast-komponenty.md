# Usage: 4720-dokument-cast-komponenty

Minimal entry for the components left behind when a document part is deleted, [ARUP-CAS/aiscr-webamcr#4720](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4720), on branch `bugfix/4720-dokument-cast-komponenty` (from `origin/test`, `f56c1d3ec`).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`.
- **What:** The `post_delete` signal of `DokumentCast` now deletes the part's `KomponentaVazby`, and with it its components and finds. Until now only the view deleting a document part and the deletion of a whole document did so. Two new tests cover the import and a direct deletion of the instance.
- **Impacted:** `webclient/dokument/signals.py`; `webclient/cron/tests/test_run_data_import_dokument_cast.py`; documentation of signals and tests; this entry.
- **Verification:** The new tests were not run. Pre-commit hooks ran with the commit.
- **Close-out:** Committed and pushed at the maintainer's instruction, with a draft pull request to `test`. The import validation rule for components deleted with their part stays out, because it depends on [ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581).

# Usage: 4656-geometry-dimension

Minimal entry for the 3D geometry check (`POINT Z`) from case 1c of [ARUP-CAS/aiscr-webamcr#4656](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4656), on branch `bugfix/391-import-live-test-fixes` ([ARUP-CAS/aiscr-webamcr#4581](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4581)).

- **When:** 2027-01-02.
- **Agent / runtime:** Claude Code.
- **Model / backend:** `claude-opus-5-6`.
- **What:** Import validation rejects a geometry whose number of dimensions differs from its database column. Only height points (`VyskovyBod.geom`) are 3D. Before, a 3D value passed validation and the database refused it during the import.
- **Impacted:** `webclient/core/import_data_mappers.py`; `webclient/core/tests/test_mappers/test_geom_import_field.py`; `locale/cs` and `locale/en` `django.po`; generated module docs; this entry.
- **Verification:** The old behaviour was confirmed on local data, with the one write refused by the database. Formatting, syntax and `msgfmt --check` passed. The new test and the rest of the test suite were not run.
- **Close-out:** Committed and pushed at the maintainer's instruction; progress reported in a comment on the pull request.

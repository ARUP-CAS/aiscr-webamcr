# Usage: mapa-pas-vlastnictvi

Minimal entry for the fix of [ARUP-CAS/aiscr-webamcr#4694](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4694) on branch `bugfix/4694-mapa-pas-vlastnictvi` (from `test`, `63b5070a5`).

- **When:** 2026-12-23.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** The PAS layer of the record-detail map (`/mapa-pian-pas`) chose an archeolog's "ours" finds by the organization of the user who recorded them. `get_pas_from_envelope` now uses `PasPermissionFilterMixin`, the rule of the PAS list and detail: the organization of the project or `predano_organizace`, including subordinate organizations. The unused `get_num_pass_from_envelope`, which had the same defect, was removed. A new database test compares the map with the list and with the detail permission check for every role.
- **Impacted:** `webclient/core/utils.py`; `webclient/core/tests/test_mapa_pas_vlastnictvi.py` (new); generated `docs/source/04_django_aplikace/04_02_moduly/core/utils.rst`; this entry.
- **Verification:** `core.tests.test_mapa_pas_vlastnictvi` (6 tests) passed on the clean test database `test_org_empty`. Against `core/utils.py` from `test` it failed 9 subtests, all for archeolog users and in both directions, and the badatel, archivář and admin cases passed. `core.tests.test_organization_ownership` passed alongside it. `pas.tests.test_presun_nalezu` (`SimpleTestCase`) fails 10 tests whenever it runs in one process with a database test module, without the new test as well; it passes on its own. `docs/generate_module_docs.py --module core` changed only `core/utils.rst`. `pre-commit run --files` on the changed files and `compileall` passed.
- **Close-out:** Committed on `bugfix/4694-mapa-pas-vlastnictvi` at the maintainer's instruction; not pushed.

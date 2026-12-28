# Usage: admin-uzivatel-pes-okresy

Minimal entry for the slow user change page in the Django admin, on branch `bugfix/admin-uzivatel-pes-okresy` (from `origin/test`, `fddee4dfe`). No issue was opened.

- **When:** 2026-12-23.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** The watchdog form (`create_pes_form`) built its district choices from `RuianOkres.objects.select_related("kraj")`, which loaded the boundaries and definition points of every district and of its region. The query ran once for every form of the admin inline, 7 times on the page of user 72. The choices now come from `values_list("pk", "nazev", "kraj__nazev")` with the same grouping and order. The same form serves the user's watchdog pages in `notifikace_projekty/views.py`. A new database test checks the grouping and that the choices query reads no geometry.
- **Impacted:** `webclient/notifikace_projekty/forms.py`; `webclient/notifikace_projekty/tests.py`; generated `docs/source/04_django_aplikace/04_02_moduly/notifikace_projekty/index.rst` and `tests.rst` (new); this entry.
- **Verification:** On the local development database, rendering `/admin/uzivatel/user/72/change/` in a rolled-back transaction took 7.4 s with 5.8 s of SQL before the fix and 0.31 s with 0.05 s of SQL after it; the HTML size was the same (118118 B). `notifikace_projekty` tests (2) passed on `test_org_empty`; against `forms.py` from `origin/test` the geometry test failed and the grouping test passed. `pre-commit run --all-files` and `compileall` passed.
- **Close-out:** Committed on `bugfix/admin-uzivatel-pes-okresy` at the maintainer's instruction, without an issue; not pushed.

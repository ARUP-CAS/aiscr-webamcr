# Usage: ruian-kotva-review-4634-kolo2

Entry for the uncommitted change set addressing the second review round of [ARUP-CAS/aiscr-webamcr#4634](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4634) on `bugfix/372-ruian-kotva-dle-obsahu`.

- **When:** 2026-12-15.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** `urci_kotvu` now scans the whole 21-day window and takes the last proof day before the earliest day with a missing change, so a change that left the compared state unchanged can no longer certify a day after the SHP cutoff. Deletions of elements absent from SHP are inconclusive rather than proof. Scanning whole windows on four real archives showed that SHP kraj/okres polygons differ from VFR by 0.01–3 m² for the same state (delta of 2026-11-30 equals `ST_UKSH` of that day exactly, 28 of 90 kraje/okresy differ in the 2026-12-09 SHP), so kraje and okresy are compared by name and parent only and a match is inconclusive. GEOS construction errors are a non-match, a parent supplied by the change but missing in SHP is a mismatch, `--valid-to` is checked before downloads, parser and SHP errors become `CommandError`, `_POLE_NADRAZENEHO` is shared with the loaders, and the directory example uses `--bez-overeni-obsahu`.
- **Impacted:** `webclient/heslar/ruian_sync/kotva_shp.py`; `webclient/heslar/ruian_sync/shp_importer.py`; `webclient/heslar/management/commands/aktualizuj_ruian_shp.py`; `webclient/heslar/tests/test_ruian_sync.py`; `docs/source/02_instalace_nasazeni/ruian_sync_nasazeni.rst`; this entry.
- **Close-out:** 73 `SimpleTestCase` tests in the related `heslar.tests.test_ruian_sync` classes passed; the command path with live ČÚZK downloads returned anchors 2026-10-02, 2026-11-10, 2026-12-09 and 2026-12-11 for the four archives generated on those days or on 2026-10-12. Uncommitted; replies to the review threads not posted.

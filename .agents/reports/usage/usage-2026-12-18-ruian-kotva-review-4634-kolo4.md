# Usage: ruian-kotva-review-4634-kolo4

Entry for the uncommitted change set addressing the fourth review round of [ARUP-CAS/aiscr-webamcr#4634](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4634) on `bugfix/372-ruian-kotva-dle-obsahu`.

- **When:** 2026-12-18.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** In `urci_kotvu` a later deletion (delete event or boundary-less katastr upsert) suppresses an earlier change of the same element only when the element is absent from SHP; when it is still present, daily sync may have kept it (`_vyhodnot_katastry_bez_hranice` coverage threshold, restricted delete), so the earlier change is evaluated. Added a regression test for both deletion forms.
- **Impacted:** `webclient/heslar/ruian_sync/kotva_shp.py`; `webclient/heslar/tests/test_ruian_sync.py`; this entry.
- **Close-out:** 76 `SimpleTestCase` tests in the related `heslar.tests.test_ruian_sync` classes passed; the command path with live ČÚZK downloads still returned anchor 2026-11-10 for the archive generated that day, which contains the boundary-less upsert of 2026-11-04. Uncommitted; replies to the review threads not posted.

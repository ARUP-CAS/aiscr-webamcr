# Usage: ruian-kotva-review-4634-kolo3

Entry for the uncommitted change set addressing the third review round of [ARUP-CAS/aiscr-webamcr#4634](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4634) on `bugfix/372-ruian-kotva-dle-obsahu`.

- **When:** 2026-12-16.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** A later change the daily sync does not apply (rejected katastr boundary, WKT that GEOS cannot read) no longer suppresses an earlier change of the same element in `urci_kotvu` (`_sync_ji_pouzije`). Command examples use an `RRRR-MM-DD` placeholder and state that a ZIP keeps the generation-date check without content verification; an explicitly chosen earlier `--valid-to` is printed after the overview; the SHP error message takes layer names from the new `shp_importer.NAZVY_VRSTEV`. Added a command-boundary test for `--bez-overeni-obsahu` and a regression test for the suppression case. The disputed definition-point residual and the pre-existing CLI help observation (translation catalogues, maintained by the reviewer) were left unchanged.
- **Impacted:** `webclient/heslar/ruian_sync/kotva_shp.py`; `webclient/heslar/ruian_sync/shp_importer.py`; `webclient/heslar/management/commands/aktualizuj_ruian_shp.py`; `webclient/heslar/tests/test_ruian_sync.py`; this entry.
- **Close-out:** 75 `SimpleTestCase` tests in the related `heslar.tests.test_ruian_sync` classes passed; the command path with live ČÚZK downloads still returned anchors 2026-10-02 and 2026-12-11 for the archives generated on 2026-10-12 and 2026-12-11. Uncommitted; replies to the review threads not posted.

# Usage: ruian-kotva-review-4634

Entry for the uncommitted change set addressing the first review round of [ARUP-CAS/aiscr-webamcr#4634](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4634) on `bugfix/372-ruian-kotva-dle-obsahu`.

- **When:** 2026-12-14.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** Addressed the review findings on the content-derived RÚIAN full-sync anchor. `kotva_shp` now verifies every kraj, okres and katastr event of a day (boundary, name and parent code; deletions and katastr upserts without a boundary by absence; rejected boundaries as unverifiable), drops the unordered vertex-multiset match, and distinguishes a feature present without usable geometry from an absent one. `ShpUzszSource.prvky_shp` builds one KOD-to-FID index per layer per search instead of rescanning the layer each day. The command determines the anchor under `ruian_sync_lock`, streams parser events and deletes each daily file after it is consumed. Event-kind counts over 47 downloaded daily files (okres/kraj boundary changes on most days, one katastr upsert without a boundary, 30 % of katastr upserts without `okres_kod`) informed the design.
- **Impacted:** `webclient/heslar/ruian_sync/kotva_shp.py`; `webclient/heslar/ruian_sync/shp_importer.py`; `webclient/heslar/management/commands/aktualizuj_ruian_shp.py`; `webclient/heslar/tests/test_ruian_sync.py`; `docs/source/02_instalace_nasazeni/ruian_sync_nasazeni.rst`; this entry. Translation keys (`bez_overeni_obsahu_help`, stale `valid_to_help`) left to the maintainer; locale files not edited.
- **Close-out:** 63 `SimpleTestCase` tests in the related `heslar.tests.test_ruian_sync` classes passed; the command path run against the three real archives (2026-10-12, 2026-11-10, 2026-12-09) with live ČÚZK downloads still returned anchors 2026-10-02, 2026-11-10 and 2026-12-09. Uncommitted; replies to the review threads not posted.

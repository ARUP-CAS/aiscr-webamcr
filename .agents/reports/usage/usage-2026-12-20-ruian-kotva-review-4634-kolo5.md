# Usage: ruian-kotva-review-4634-kolo5

Entry for the uncommitted change set addressing the residual of the Medium finding `correctness-boundaryless-upsert-suppresses-earlier` from the fifth review round of [ARUP-CAS/aiscr-webamcr#4634](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4634) on `bugfix/372-ruian-kotva-dle-obsahu`.

- **When:** 2026-12-20.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** In `urci_kotvu` a later deletion (delete event or boundary-less katastr upsert) no longer suppresses an earlier change of the same element, even when the element is absent from SHP: absence is also the pre-creation state of an element created after the snapshot, so its creation must stay evaluated as missing. `_sync_ji_pouzije` lost its `v_shp` parameter. The regression test now expects anchor 2026-10-02 for the absent-element branch; module docstring and the deployment guide state the rule.
- **Impacted:** `webclient/heslar/ruian_sync/kotva_shp.py`; `webclient/heslar/tests/test_ruian_sync.py`; `docs/source/02_instalace_nasazeni/ruian_sync_nasazeni.rst`; this entry.
- **Close-out:** all 118 `SimpleTestCase` tests in `heslar.tests.test_ruian_sync` passed; the command path with live ČÚZK downloads returned unchanged anchors for the four real archives (generated 2026-10-12, 2026-11-10, 2026-12-09, 2026-12-11 → 2026-10-02, 2026-11-10, 2026-12-09, 2026-12-11); pre-commit on the changed files passed with `container-image-reference-parity` skipped (selenium digest mismatch inherited from `test`). Uncommitted; the reply to the review thread not posted.

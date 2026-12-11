# Usage: ruian-kotva-dle-obsahu

Rolling entry for the uncommitted change set on `bugfix/372-ruian-kotva-dle-obsahu` (follow-up to [ARUP-CAS/aiscr-webamcr#372](https://github.com/ARUP-CAS/aiscr-webamcr/issues/372)).

- **When:** 2026-12-10 – 2026-12-11.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** Investigated the test-server RÚIAN full sync failures reported in the issue above (holes, `TopologyException` in `ST_CoverageUnion`). Comparing three `1.zip` archives with the per-municipality VFR state files and daily `ZKSH` deltas showed that the file times in `1.zip` do not tell the data state: the archive generated 2026-10-12 held changes only up to 2026-10-02, the ones generated 2026-11-10 and 2026-12-09 held changes up to the generation day. The anchor derived as "day before generation" therefore skipped the changes of 2026-10-05 – 2026-10-10 on test. At the maintainer's instruction `aktualizuj_ruian_shp` now determines the anchor from the SHP content: new module `heslar/ruian_sync/kotva_shp.py` walks the daily change files back from the generation day and takes the last day whose boundary changes the SHP fully contains; an explicit `--valid-to` must not be later; `--bez-overeni-obsahu` skips the check with a mandatory `--valid-to`.
- **Impacted:** `webclient/heslar/ruian_sync/kotva_shp.py` (new); `webclient/heslar/ruian_sync/shp_importer.py` (`ShpUzszSource.hranice_katastru`); `webclient/heslar/management/commands/aktualizuj_ruian_shp.py`; `webclient/heslar/tests/test_ruian_sync.py`; `docs/source/02_instalace_nasazeni/ruian_sync_nasazeni.rst`; this entry. New translation key `heslar.management.commands.aktualizuj_ruian_shp.Command.add_arguments.bez_overeni_obsahu_help` and an outdated `valid_to_help` text are left to the maintainer (locale files not edited).
- **Subagents used:** none.
- **MCP servers used:** none.
- **Verification:** `DatumSnapshotuTests`, the new `KotvaPodleObsahuShpTests` and related `SimpleTestCase` classes of `heslar.tests.test_ruian_sync` passed (54 tests). The new `urci_kotvu` run against the three real archives and locally downloaded deltas returned 2026-10-02, 2026-11-10 and 2026-12-09, matching the full per-day comparison. `pre-commit run --files` on the changed files passed after `black` reformatting; DB-backed test classes were not run locally.
- **Close-out:** Uncommitted; awaiting maintainer review and commit instruction.

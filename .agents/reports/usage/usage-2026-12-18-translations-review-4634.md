# Usage: translations-review-4634

Entry for the uncommitted change set from the `aiscr-review-translations` run on review observation O1 of [ARUP-CAS/aiscr-webamcr#4634](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4634) on `bugfix/372-ruian-kotva-dle-obsahu`.

- **When:** 2026-12-18.
- **Agent / runtime:** Claude Code (VS Code extension).
- **Model / backend:** `claude-opus-5-5`.
- **What:** The `--shp` and `--uzsz` help texts of `aktualizuj_ruian_shp` name the unpacked directory and the unpacked XML in both languages. Both catalogues were rewrapped to their 78-column profile so the guarded writer round-trips them. The Rosetta plural entries in `en` now have two forms in the right order, and the `cs` forms follow the `nplurals=4` rule. Deploy-time `makemessages` ignores `tests` directories and `tests.py` files, so synthetic test strings no longer reach Rosetta. The two test-only keys `Test` and `key` were removed.
- **Impacted:** `locale/cs/LC_MESSAGES/django.po`; `locale/en/LC_MESSAGES/django.po`; `scripts/entrypoint.sh`; `docs/source/06_funkcionalita/preklady.rst`; this entry.
- **Subagents used:** aiscr-verify.
- **MCP servers used:** none.
- **Workflow context used:** `aiscr-review-translations`; `.agents/scripts/translation_revision_portable.py` (`prepare`, `write`, `verify`).
- **Verification:** Portable `verify` passed the approved-text, catalogue, source and build layers; rendering is unverified. `msgfmt --check-format --check-header` and plain `msgfmt` pass on both catalogues in a local image without network. Compared with `HEAD`, each catalogue changes only the four scoped entries and drops the two removed keys. Pre-commit passed on the changed files with `container-image-reference-parity` skipped, because it rewrites an unrelated compose file whose fix is already on `test`.
- **Close-out:** Delivered in the commit that carries this entry, after merging `origin/test` so that the container-image parity hook passes; the reply to the O1 review thread follows the push. The run record (ledger, review table, plural record, verification report) was not committed. Remaining gaps: help and Rosetta rendering unverified, and the changed `makemessages` call first runs at the next deploy, which writes one catalogue backup per language.

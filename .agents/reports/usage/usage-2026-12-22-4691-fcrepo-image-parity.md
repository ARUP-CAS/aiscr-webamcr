# Usage: 4691-fcrepo-image-parity

Entry for the change set on `agents/claude/4691-fcrepo-image-parity` that resolves [ARUP-CAS/aiscr-webamcr#4691](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4691).

- **When:** 2026-12-22.
- **Agent / runtime:** Claude Code (cloud session).
- **Model / backend:** not recorded; the session configuration keeps the backend model id out of pushed files.
- **What:** The container image parity hook compares the `fcrepo/fcrepo` tag in the dev compose with the base image in `fedora/Dockerfile` instead of accepting any tag as a whitelisted exception. New tests cover drift, match and `--fix` through the real mapping on temporary files.
- **Impacted:** `scripts/check_container_image_reference_parity.py`; `scripts/test_check_container_image_reference_parity.py`; `docs/source/03_vyvoj/projektove_skripty/test_check_container_image_reference_parity_py.rst` (generated); this entry.
- **Close-out:** The targeted tests pass, and the drift and `--fix` tests fail when the mapping is removed. Pre-commit was run on the changed files. No pull request was opened.

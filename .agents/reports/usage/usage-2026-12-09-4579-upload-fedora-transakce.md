# Usage: release the Fedora transaction of a rejected upload

- **When:** 2026-12-09
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **What:** Fixed [ARUP-CAS/aiscr-webamcr#4579](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4579). `BasePostUploadView.post` now creates the Fedora transaction only after the file passes validation (missing file, encrypted archive, rejected MIME type, virus, antivirus failure no longer open one). It also rolls back a transaction that is still active when `handle_upload()` returns without handing it over for closing via the new `_close_transaction_after_commit()`, or when it raises; a rollback failure is logged and does not mask the original response or exception. On the maintainer's request this also covers the leaks inside `handle_upload()` of `NewFileUploadView` and `UpdateExistingFileUploadView` (anonymous 403, empty MIME extensions, Fedora errors from saving the binary, `Http404`), and the now redundant explicit rollbacks in the handlers were removed. The `rep_bin_file is None` branch keeps committing despite its 500 response, which is why the decision follows the hand-over, not the HTTP status.
- **Impacted:** `webclient/core/views.py`, `webclient/core/tests/test_upload_fedora_transaction.py` (new), `webclient/core/tests/test_upload_typ_vazby.py`, the generated page `docs/source/04_django_aplikace/04_02_moduly/core/views.rst`, and this entry; no kind C path.
- **Subagents used:** None.
- **MCP servers used:** None.
- **Workflow context used:** No `aiscr-*` or OpenSpec workflow; a session plan approved by the maintainer, extended to `handle_upload()`.
- **Verification:** `manage.py test core.tests.test_upload_fedora_transaction core.tests.test_upload_typ_vazby` (19 tests, `SimpleTestCase`, no DB) passed; one existing assertion of the explicit rollback in `_resolve_object_and_name` was dropped because `post()` now owns it. `compileall` on the changed files passed and `pre-commit run --files` on them passed after the module docs were regenerated. No end-to-end upload against a real Fedora was run.
- **Corrections:** None.
- **Close-out:** Committed on `bugfix/4579-upload-fedora-transakce` (created from `origin/test` with `--no-track`) on the maintainer's order; not pushed.

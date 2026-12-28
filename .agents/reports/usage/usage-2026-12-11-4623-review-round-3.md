# Usage: address the third review of the upload Fedora transaction pull request

- **When:** 2026-12-11
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **What:** Addressed F2 and F3 (both Low) of the third AIS CR review of [ARUP-CAS/aiscr-webamcr#4623](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4623). `UspesnyUploadPredaTransakciTest` seeds `close_active_transaction_when_finished` to `False` on the saved `Soubor`, records the view flag and that receiver flag at every `save()`, and asserts the exact sequence `[(False, False), (True, True)]` for both handlers, so a hand-over moved before the first save (F2) or applied to another object (F3) fails. The same seeding fixes the vacuous receiver assertion in `test_predana_transakce_se_neodvola`. No production code changed.
- **Impacted:** `webclient/core/tests/test_upload_fedora_transaction.py` and this entry; no kind C path.
- **Verification:** `manage.py test core.tests.test_upload_fedora_transaction core.tests.test_upload_typ_vazby` (29 tests) passed. `test_novy_soubor` fails when the new-file hand-over is moved before the first `save()` and when it is applied to `objekt` instead of `soubor_instance` (temporary mutations, reverted; `views.py` diff empty afterwards). `pre-commit run --files` on the test file passed. No end-to-end upload against a real Fedora was run.
- **Close-out:** Committed on `bugfix/4579-upload-fedora-transakce` on the maintainer's order; not pushed, thread replies not posted.

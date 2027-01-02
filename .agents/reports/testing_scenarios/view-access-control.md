# View access control outside the permission table — testing scenario

**Key:** `view-access-control` (feature)
**Scope:** Authentication and authorization of views that the permission table cannot protect for anonymous users: the export temporary-value endpoints (`read-temp-value`, `delete-temp-value`, `abort-download-temp-value`) and the Rosetta translation-catalogue import (`rosetta-import-file`). Exercised anonymously and as badatel, archeolog and archivář. Driven by #4557 (implemented by #4604) and #4542 (implemented by #4548, reworked by #4543).
**Principle:** Concrete record ids are deliberately not embedded — record states drift. Use the discovery recipes below to find fresh candidates; a verification command may carry an identifier placeholder the recipe fills.

## Durable knowledge

### Environments and endpoints

- Test instance `https://amcr-test.aiscr.cz`; production `https://amcr.aiscr.cz` is used only for anonymous read-only comparison.
- Web login is a plain Django form at `POST /accounts/login/` (fields `username` = e-mail, `password`, `csrfmiddlewaretoken`); a successful login answers 302 to `/`. Session cookies are reusable for every probe below.
- The test footer shows no application version (`APP_VERSION` unset on test). The deployed build is fingerprinted instead by comparing hashed static file names (`ManifestStaticFilesStorage`, first 12 hex digits of the MD5 of the file content) or template output against git revisions.
- `GET /read-temp-value?temp_name=<name>` reads the export progress JSON; `GET /delete-temp-value?temp_name=<name>` deletes the key; `GET /abort-download-temp-value?temp_name=<name>` sets `<name>_stat = -1` with TTL 3500 s. All three answer JSON.
- `GET|POST /rosetta/files/import/<po_filter>/<lang_id>/<idx>/` (route name `rosetta-import-file`), e.g. `po_filter=project`, `lang_id=cs`, `idx=0`. Neighbouring Rosetta routes: `/rosetta/files/<po_filter>/` (catalogue list) and `/rosetta/files/<po_filter>/<lang_id>/<idx>/` (editor).

### Architecture and implementation facts

- `core.middleware.PermissionMiddleware.process_view` evaluates the permission table (`webclient/core/resources/uzivatelska_prava.csv`, imported into `Permissions`) **only for authenticated users**. Column `Základní_A` (anonymous) is never enforced by the middleware; the `B`–`E` columns map to group ids 1–4 (badatel, archeolog, archivář, admin). Anonymous protection therefore has to come from the view itself (`LoginRequiredMixin`, decorators).
- Temp-value views share `ExportTempValueMixin(LoginRequiredMixin)` (`webclient/core/views.py`): anonymous requests redirect to `/accounts/login/?next=…`; an authenticated request is allowed only when `temp_name` fully matches `export_<user e-mail with '@'→'(at)'>_<20 alphanumerics>`; anything else returns 403 JSON `{"error": "Access to this temporary value is forbidden"}`. The client builds the same name in `templates/search_list.html` (`escapejs`, `replaceAll("@", "(at)")`) and URL-encodes it in `core/templates/core/export_modal.html`.
- The permission table grants the three temp-value routes to every logged-in role (`B`–`E` = `*`), so "a logged-in user without the right" is in practice a user presenting another user's key; that case is the 403 above.
- `TranslationImportView(RosettaFileLevelMixinWithBackup, FormView)`: the Rosetta mixin is first, so `RosettaBaseMixin.dispatch` decorators apply. In django-rosetta the class decorators are `never_cache` (outer) around `user_passes_test(can_translate, LOGIN_URL)` (inner), so even the login redirect carries `Cache-Control: max-age=0, no-cache, no-store, must-revalidate, private`. `can_translate` is `settings.ROSETTA_ACCESS_CONTROL_FUNCTION` = membership in group `ROLE_UPRAVA_TEXTU` (id 6).
- The permission table allows every Rosetta route only for admin (`E`); badatel, archeolog and archivář are refused by `PermissionMiddleware` with the application 403 page before the Rosetta decorators run. Anonymous users pass the middleware and are stopped by `user_passes_test` (302 to login).
- A POST without a CSRF token is refused by `CsrfViewMiddleware` with a bare `403 Forbidden` page; the application's own refusals render `AMČR - 403 Forbidden`. The page title distinguishes the two layers.
- Tests: `webclient/core/tests/test_temp_value_views.py` (anonymous, foreign, prefix-collision, own key, plus-address, both templates) and `webclient/core/tests/test_translation_import_view.py` (anonymous, non-translator, translator, no-cache headers). No CI workflow executes Django unit tests (see the pre-existing observations).

### Feature or entity model

| Surface | Anonymous | badatel / archeolog / archivář | Admin without `ROLE_UPRAVA_TEXTU` | Admin translator |
| --- | --- | --- | --- | --- |
| temp-value routes, own key | 302 login | 200 JSON | 200 JSON | 200 JSON |
| temp-value routes, foreign or malformed key | 302 login | 403 JSON | 403 JSON | 403 JSON |
| `rosetta-import-file` GET/POST | 302 login, no-cache | 403 (permission table) | 302 login, no-cache (`user_passes_test`) | 200 form / import |

### Discovery recipes

1. Session per role: GET `/accounts/login/`, take `csrfmiddlewaretoken` from the form, POST it with `username`/`password` and a `Referer` of the login page; keep the cookie jar.
2. Own temp-value name: `export_<account e-mail with '@' replaced by '(at)'>_<any 20 alphanumeric characters>`. It need not exist: read answers `{"percent": 0, …}` for a missing key, delete and abort answer `{"result": "success"}`.
3. Foreign name: the same shape built from another account's e-mail; malformed names: a short suffix, or `export_test`.
4. Rosetta import target: `po_filter=project`, `lang_id=cs`, `idx=0`. For an anonymous POST that passes CSRF, take the token and cookie from the login page and send a multipart `file` of more than 1000 bytes; nothing is imported because the request is refused first.
5. Translator positive path: an admin account in group `ROLE_UPRAVA_TEXTU` (none of the AI test accounts has it).

### Verification commands

- Anonymous: `curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' "$BASE/read-temp-value?temp_name=export_test"` (repeat for `delete-temp-value`, `abort-download-temp-value`).
- Authenticated: `curl -sS -b <jar> -G "$BASE/read-temp-value" --data-urlencode 'temp_name=<NAME>'`.
- Rosetta: `curl -sS -D - -o /dev/null -b <jar> "$BASE/rosetta/files/import/project/cs/0/"`; check the status, `Location` and `Cache-Control`.
- Credentials: AI test accounts for badatel, archeolog and archivář; the translator path needs an admin in `ROLE_UPRAVA_TEXTU`. Never store passwords in the corpus.
- Only `abort-download-temp-value` with an own key writes (one Redis key, TTL 3500 s). Do not run write-capable probes against production.

## Current verification (2026-12-20, https://amcr-test.aiscr.cz, build at or after `a7ddfd2cd`; production anonymous comparison)

The build lower bound comes from two fingerprints: all hashed JS files on the login and home pages match `HEAD`, and `/pas/vyber` serves the `search_list.html` and `export_modal.html` changes of #4604.

### Verified behaviour matrix

| Capability | Result |
| --- | --- |
| #4557 anonymous GET on all three temp-value routes | 302 to `/accounts/login/?next=…` on each; no JSON, no Redis access. |
| #4557 badatel with a foreign key, a short suffix and `export_test` | 403 JSON `{"error": "Access to this temporary value is forbidden"}` on all 9 combinations. |
| #4557 badatel with an own-format key | read 200 `{"percent": 0, "text": "Váš export se připravuje."}`, abort 200 `{"result": "success"}`, delete 200 `{"result": "success"}`. |
| #4557 archeolog with badatel's own-format key | 403 JSON (ownership is per user, not per role). |
| #4542 anonymous GET on `rosetta-import-file` | 302 to login with `Cache-Control: max-age=0, no-cache, no-store, must-revalidate, private`. |
| #4542 anonymous POST with a valid CSRF token and a 1500-byte file | 302 to login with the same no-cache header; refused at dispatch, before form handling. |
| #4542 anonymous POST without a CSRF token | 403 from `CsrfViewMiddleware` (bare page), as expected for any POST. |
| #4542 badatel, archeolog, archivář GET of the import route and of the catalogue list; badatel POST with a CSRF token and file | 403 application page from `PermissionMiddleware` for every role. |
| #4542 authorized translator import | Not run (maintainer-assisted: needs an admin in `ROLE_UPRAVA_TEXTU`; an import would change the test catalogues). |
| Regression tests | Present in the two test modules listed above; not executed in this run and not executed by CI. |
| Production comparison (anonymous, read-only) | `GET /read-temp-value?temp_name=export_test` answered 200 JSON, i.e. the pre-#4604 behaviour; `GET /rosetta/files/import/project/cs/0/` answered 404, so the Rosetta comparison is inconclusive. |

### Known defects

- None identified. No defect identifiers were minted for this run.

### Corrections made during this run

- Expected for logged-in non-translators on the import route: 302 to login from Rosetta's `user_passes_test`. Observed: 403 from `PermissionMiddleware`, because the permission table grants Rosetta routes only to admin. The refusal happens even earlier than expected; the Rosetta redirect applies only to anonymous users and to admins outside `ROLE_UPRAVA_TEXTU`.

### Pre-existing observations

- Production still serves the export temp-value routes to anonymous users (read probe 200). All implementation PRs are on `main` (v2.0.0-alpha.4), so this is a deployment gap on production, not an implementation defect; abort and delete were not probed there because they write.
- No CI workflow runs `manage.py test`: pull requests get CodeQL, GitGuardian and pre-commit, and `run-tests.yml` is a manually dispatched Selenium run. The regression tests required by both issues exist but have no recorded execution.

## Verification log

| Date | Instance / build verified | What changed |
| --- | --- | --- |
| 2026-12-20 | https://amcr-test.aiscr.cz (build ≥ `a7ddfd2cd`); https://amcr.aiscr.cz anonymous comparison | First run: #4557 and #4542 verified live for anonymous users and three roles; translator path left maintainer-assisted. |

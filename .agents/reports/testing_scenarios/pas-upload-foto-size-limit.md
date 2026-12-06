# PAS API photo upload size limit — testing scenario

**Key:** `pas-upload-foto-size-limit` (feature)
**Scope:** Oversized photo uploads on `POST /api/pas/nalez/{ident_cely}/upload-foto` through the deployed nginx proxy to Django, the documented 250 MiB limit and HTTP 422 contract, the opt-in HTTP integration test, and the published PAS API documentation. Driven by #4225, implemented by #4428, with #3196 as the origin of the endpoint contract.
**Principle:** Concrete record ids are deliberately not embedded — record states drift. Use the discovery recipes below to find fresh candidates; a verification command may carry an identifier placeholder the recipe fills.

## Durable knowledge

### Environments and endpoints

- Test instance `https://amcr-test.aiscr.cz` (nginx/1.27.3 observed 2026-12-06); the proxy container and the Django container deploy separately.
- Production instance `https://amcr.aiscr.cz`, used only for the stated comparison.
- `POST /api/pas/nalez/{ident_cely}/upload-foto` — one multipart field `file`, with `Content-Digest: sha-512=:<base64>:` over the file bytes.
- `POST /api/token-auth/` — JSON `{"username", "password"}` returns `{"token"}`; the token is sent as a Bearer header.
- `POST /api/pas/import-xml` — multipart `file` carrying an AMCR 2.2 XML document and a `Content-Digest`; returns `X-Record-ID` and `Location`.
- `GET /healthcheck/` — JSON health payload; it exposes no build revision.

### Architecture and implementation facts

- Request path: client → outer proxy (outside this repository) → nginx container on port 8080 → uWSGI `web:8000` → Django.
- The nginx location matching the upload endpoint sets `client_max_body_size 260M` (272,629,760 bytes), `error_page 413 =422 @pas_upload_too_large`, and a named location that returns `application/json` `{"detail": "..."}`. The message is selected by `map $language_suffix` from `Accept-Language` (`cs` or `sk` → Czech, otherwise English). Other locations keep `client_max_body_size 250M`.
- Django holds `MAX_PAS_API_FOTOGRAFIE_FILE_SIZE_BYTES = 250 * 1024 * 1024` (262,144,000 bytes). The `uploaded_file.size > constant` check runs after authentication, access rules, throttling, record lookup, permission, file-presence and multiple-file checks, and before MIME, digest, antivirus, record locking and Fedora writes.
- The comparison is strict `>`: exactly 250 MiB reaches the next validation, 250 MiB + 1 byte does not.
- An application-level 422 writes a failed `ApiRequestLog`; an nginx-level 422 never reaches Django, authenticates nobody and leaves only a proxy-log entry.
- Both layers render the same Czech and English size message, so the response body alone does not identify the rejecting layer; the timing relative to the upload and the layer's log do.
- Documentation `docs/source/05_integrace/pas_api.rst` states the 250 MiB file limit, the 260 MiB proxy body limit and 422 at both layers; it is published under `https://aiscr-webamcr.readthedocs.io/cs/latest/05_integrace/pas_api.html`.
- Tests: `webclient/api/tests/test_upload_foto_integration.py` is an opt-in HTTP matrix over real multipart bodies; `webclient/api/tests/test_api.py::test_file_size_boundary_before_content_validation` pins the exact-limit boundary.

### Feature or entity model

- Permission `soubor_nahrat_pas`: archeolog and higher use `skip_status=True` (any state, including archived); badatel follows the standard rule (typically an own record in state 1). Denied access returns 403.
- Import requires the target project to be a survey (`průzkum`) project in state P3 (zahájený v terénu) or P4 (ukončený v terénu) for archeolog/badatel, inside the user's organization subtree; otherwise `_has_import_permissions` returns 403.
- Status codes on this path: 404 record, 403 permission, 400 missing or multiple file, 422 oversize/MIME/digest/virus, 429 record lock or throttle, 500 antivirus check failure.
- A rejected oversized upload is a read-only outcome: no `Soubor` record, no Fedora write and no history entry.

### Discovery recipes

1. Obtain a Bearer token: `POST /api/token-auth/` with a test account that has the required role and permission.
2. Create a dedicated candidate: pick a survey project in state P3/P4 owned by the account's organization, build the minimal AMCR 2.2 XML with `projekt`, `stav` and `pristupnost`, POST it to `/api/pas/import-xml` with a correct `Content-Digest`, and read `X-Record-ID`.
3. Confirm upload permission cheaply: POST `/api/pas/nalez/<ident>/upload-foto` with `Content-Length: 0`. `400` (missing file) means the record and permission are usable; `403` means another record is needed; `404` means the record is gone.
4. Probe the proxy ceiling without sending a body: POST with `Content-Length` above 260 MiB and `Expect: 100-continue`, then send no body. Above the ceiling the translated 422 JSON arrives immediately; a length between 250 MiB and 260 MiB is admitted (`100 Continue`) and then times out because no body follows.
5. Probe the application branch: send a real multipart file of 250 MiB + 1 byte, and separately 255 MiB, with a valid `Content-Digest`; expect the same 422 JSON after the upload completes.
6. Probe the boundary: send exactly 250 MiB; the size check passes and the response is the next 422 (MIME content/extension mismatch) with a different `detail`.

### Verification commands

- Token: `curl -sS -X POST "$BASE/api/token-auth/" -H 'Content-Type: application/json' -d '{"username":"...","password":"..."}'`
- Proxy ceiling: `curl -sS -i -X POST "$BASE/api/pas/nalez/<IDENT>/upload-foto" -H 'Content-Length: 300000000' -H 'Expect: 100-continue' -H 'Content-Type: multipart/form-data; boundary=probe' -H 'Accept-Language: en' --data-binary @nul`
- Application branch and boundary: use the opt-in Django test or an equivalent streaming client; allow up to 600 seconds per upload and use a dedicated record.
- Credentials: the token needs an account with `soubor_nahrat_pas`; the HTTP test also needs `settings.FEDORA_INTEGRATION_TESTS`, `INTEGRATION_API_TEST_USERNAME`, `INTEGRATION_API_TEST_PASSWORD`, `PAS_UPLOAD_BASE_URL` and `PAS_UPLOAD_IDENT_CELY`. Never store them in the corpus.

## Current verification (2026-12-06, https://amcr-test.aiscr.cz, nginx/1.27.3; production comparison)

### Verified behaviour matrix

| Capability | Result |
| --- | --- |
| 250 MiB + 1 byte, authenticated, real multipart | 422 JSON `{"detail":"The uploaded file exceeds the maximum allowed size."}` on 3 of 3 runs (233.8 s, 296.5 s, 249.7 s); no 502 and no timeout. |
| 255 MiB, authenticated, real multipart | 422 JSON with the same detail (288.1 s), so the result does not depend on how far the file exceeds the limit. |
| Exactly 250 MiB, authenticated | Size check passed; the next validation returned 422 with the MIME content/extension detail, confirming the strict `>` boundary. |
| Body above 260 MiB, header-only, anonymous | 422 JSON in 0.12-0.16 s, with English and Czech detail; repeated 3 times, never 413, 502 or a timeout. |
| Body of 255 MiB, header-only, anonymous | `100 Continue` (admitted by the proxy) instead of 413, proving `client_max_body_size` is above the 250 MiB application limit. |
| Published documentation | `pas_api.rst` on ReadTheDocs (cs/latest) states 250 MiB, 260 MiB and 422 at both layers. |
| Opt-in HTTP test and unit boundary test in the repository | Present and encode the sizes, repetitions, `Expect: 100-continue` variant and the exact-limit boundary; the Django test suite itself was not executed in this run. |
| Production comparison | `https://amcr.aiscr.cz` returned `413 Request Entity Too Large` HTML (nginx/1.27.3) for the same header-only request, in English and Czech; the #4428 proxy mapping is not deployed there. |

### Known defects

- None identified on the test instance. No defect identifiers were minted for this run.

### Corrections made during this run

- None.

### Pre-existing observations

- The production 413 is a deployment gap, not an implementation defect of #4428; production rollout is outside this issue's acceptance.
- The reported 502 originates outside this repository's nginx, which has its own `error_page 502 /custom_502.html`; its root cause was not determined and is out of scope for #4225.
- #4427 (guard against running Fedora integration tests against a production Fedora) remains open and is separate from this scenario.

## Verification log

| Date | Instance / build verified | What changed |
| --- | --- | --- |
| 2026-12-06 | https://amcr-test.aiscr.cz (nginx/1.27.3; proxy mapping from #4428); https://amcr.aiscr.cz comparison | First run: the 422 contract is verified at both layers on the test instance; production still returns 413. |

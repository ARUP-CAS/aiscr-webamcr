# HTTP 500 hardening of unvalidated request input — testing scenario

**Key:** `http-500-input-hardening` (feature)
**Scope:** Request parameters and path values that used to reach the ORM unvalidated and end in HTTP 500: the `sort` parameter of search lists, the `export_suffix_string` parameter of list exports, missing records in the document table (`dokumenty-tabulka`) and the second step of the public project announcement (`oznameni/dokumentace`). Driven by #4529 cases 1, 2, 3 and 5 (production monitoring 2026-11-04 to 2026-11-18), implemented by #4549. Case 4 of #4529 (Fedora 409 in the announcement) belongs to `external-write-transaction-consistency`.
**Principle:** Concrete record ids are deliberately not embedded — record states drift. Use the discovery recipes below to find fresh candidates; a verification command may carry an identifier placeholder the recipe fills.

## Durable knowledge

### Environments and endpoints

- Test instance `https://amcr-test.aiscr.cz`; session login as in `view-access-control` (Django form at `/accounts/login/`).
- Search lists with ORM ordering from the `sort` parameter: `/pas/vyber`, `/pas/spoluprace/vyber`, `/arch-z/akce/vyber`, `/arch-z/lokalita/vyber`, `/dokument/vyber`, `/dokument/model/vyber`, `/ext-zdroj/vyber`, `/projekt/vyber`.
- List export: `GET <list>?_export=<format>&export_suffix_string=<20 alphanumerics>`; the page JavaScript always adds the suffix.
- Document table: `GET /dokument/dokumenty-tabulka/<typ_vazby>/<ident_cely>` with `typ_vazby` `arch_z` or `projekt`.
- Announcement second step: `POST /oznameni/dokumentace/<ident_cely>` with form field `ident_cely`; public (no login), CSRF-protected.

### Architecture and implementation facts

- `SearchListView._get_sort_params()` (`webclient/core/views.py`) de-duplicates `sort` values and keeps at most `max_sort_params = 8`; `filter_valid_sort_params(qs, params)` compiles each ordering with `as_sql()` without executing it and drops values raising `FieldError` (unknown field and invalid relation path alike), logging `core.views.SearchListView.filter_valid_sort_params.invalid_field`. Every list that orders by `sort` calls it: `arch_z`, `dokument` (two lists), `ez`, `lokalita`, `pas` (two lists), `projekt`.
- `SearchListView.create_export` returns `400 "Missing parameter export_suffix_string"` (text/html) when the suffix is absent and the list defines `redis_value_list_field`/`redis_snapshot_prefix` (akce, lokalita, dokument, model, externí zdroj); the check runs before any Redis or dataset work, logging `core.views.SearchListView.create_export.missing_export_suffix_string`.
- `DokumentyAzTableView.get` loads the record with `get_object_or_404` for both branches. The permission table denies the `projekt` branch to badatel (`dokumenty_tabulka_projekt`), so badatel gets 403 there before the view runs.
- `OznameniDokumentaceView.post` (`webclient/oznameni/views.py`) refuses with `PermissionDenied` (403) unless the posted `ident_cely` equals the URL ident **and** the project held in this session; only then does it `get_object_or_404` the project and require state `PROJEKT_STAV_VYTVORENY`. A fresh anonymous session therefore always gets 403, before any database lookup.
- The application 403/404 pages carry the titles `AMČR - 403 Forbidden` / `AMČR - 404 Not Found`; a CSRF failure renders a bare `403 Forbidden` page.
- Tests: `webclient/core/tests/test_neosetrene_vstupy_4529.py` (sort filtering and cap, export suffix, document table, announcement POST). No CI workflow executes Django unit tests.

### Feature or entity model

| Input | Before #4549 | Expected and implemented |
| --- | --- | --- |
| Unknown or invalid `sort` field | `FieldError` → 500 | Field dropped; list renders with remaining or default ordering (200). |
| Export without `export_suffix_string` | `MultiValueDictKeyError` → 500 | 400 with a plain-text reason. |
| `dokumenty-tabulka` for a missing record | `DoesNotExist` → 500 | 404 (403 where the role lacks the route). |
| Announcement POST with an unknown or foreign ident | `Projekt.DoesNotExist` → 500 | 403 (ident ≠ URL or ≠ session), 404 only for a session-held ident that no longer exists. |

### Discovery recipes

1. Invalid sort: append `?sort=katasgettr&sort=ident_cely` (unknown field plus a valid one) and `?sort=projekt__neexistuje` (invalid relation path) to any list above. The original monitored URL was `/pas/vyber?ident_cely=C-&sort=katasgettr&sort=ident_cely`.
2. Missing suffix: `?_export=json` on a list with Redis export fields (lokalita or akce) as any logged-in role.
3. Missing record: build a syntactically valid ident that cannot exist, e.g. a `C-2099…` project ident (append a capital letter for an `arch_z` record). Use archeolog or higher for the `projekt` branch.
4. Announcement: GET `/oznameni/` to obtain the CSRF cookie and token in a fresh anonymous session, then POST to `/oznameni/dokumentace/<ident>` with a non-existent temporary ident (`X-C-9…`), once with `ident_cely` equal to the URL and once different.

### Verification commands

- `curl -sS -b <jar> -o /dev/null -w '%{http_code}\n' "$BASE/pas/vyber?sort=katasgettr&sort=ident_cely"`
- `curl -sS -b <jar> "$BASE/arch-z/lokalita/vyber?_export=json"` → `Missing parameter export_suffix_string`
- `curl -sS -b <jar> -o /dev/null -w '%{http_code}\n' "$BASE/dokument/dokumenty-tabulka/arch_z/<NONEXISTENT_AZ_IDENT>"`
- `curl -sS -b <anon-jar> -H "Referer: $BASE/oznameni/dokumentace/<IDENT>" --data-urlencode "csrfmiddlewaretoken=<TOKEN>" --data-urlencode "ident_cely=<IDENT>" -o /dev/null -w '%{http_code}\n' "$BASE/oznameni/dokumentace/<IDENT>"`
- Credentials: badatel suffices except for `/projekt/vyber` and the `projekt` table branch (archeolog). All probes are read-only; the announcement POST is refused before any write.

## Current verification (2026-12-20, https://amcr-test.aiscr.cz, build at or after `a7ddfd2cd`)

### Verified behaviour matrix

| Capability | Result |
| --- | --- |
| Case 1: `sort=katasgettr&sort=ident_cely` on all 8 lists (badatel; archeolog for `/projekt/vyber`) | 200 with the list page on every list (0.5–3.1 s). |
| Case 1: relation-invalid `sort=projekt__neexistuje` on `/pas/vyber` | 200. |
| Case 1: the monitored URL `/pas/vyber?ident_cely=C-&sort=katasgettr&sort=ident_cely` | 200. |
| Case 3: `?_export=json` without suffix on `/arch-z/lokalita/vyber` and `/arch-z/akce/vyber` | 400, body `Missing parameter export_suffix_string`; no export started. |
| Case 5: `dokumenty-tabulka/arch_z/<missing>` (badatel) and `dokumenty-tabulka/projekt/<missing>` (archeolog) | 404 application page on both. |
| Case 5: `dokumenty-tabulka/projekt/<missing>` as badatel | 403 from the permission table (route not granted to badatel). |
| Case 2: anonymous POST `/oznameni/dokumentace/<missing>` with `ident_cely` equal to the URL and with a different `ident_cely` | 403 application page on both (not the CSRF page); no record touched. |
| Regression tests | Present in `test_neosetrene_vstupy_4529.py`; not executed in this run and not executed by CI. |

### Known defects

- None identified. No defect identifiers were minted for this run.

### Corrections made during this run

- None.

### Pre-existing observations

- No CI workflow runs `manage.py test`; the regression module has no recorded execution (see `view-access-control`).

## Verification log

| Date | Instance / build verified | What changed |
| --- | --- | --- |
| 2026-12-20 | https://amcr-test.aiscr.cz (build ≥ `a7ddfd2cd`) | First run: #4529 cases 1, 2, 3 and 5 verified live; every former 500 now answers 200, 400, 403 or 404 as designed. |

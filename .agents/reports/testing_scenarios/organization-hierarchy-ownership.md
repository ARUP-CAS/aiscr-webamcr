# Ownership inheritance between organisations — testing scenario

**Key:** `organization-hierarchy-ownership` (feature)
**Scope:** The "our organisation" ownership (`ownershipChoices.our`) extended to all descendants through `Organizace.soucast`: record details, actions, lists, maps, autocompletes, the project picker, and cycle protection of `soucast`. Driven by [ARUP-CAS/aiscr-webamcr#4340](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4340), implemented by [ARUP-CAS/aiscr-webamcr#4450](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4450).
**Principle:** Concrete record ids are deliberately not embedded — record states drift. Use the discovery recipes below to find fresh candidates; a verification command may carry an identifier placeholder the recipe fills.

## Durable knowledge

### Environments and endpoints

- Test instance `https://amcr-test.aiscr.cz`; session login as in `view-access-control`.
- `https://api-test.aiscr.cz/2.2/oai?verb=ListRecords&metadataPrefix=oai_amcr&set=organizace` publishes each organisation with its `amcr:soucast`, anonymously. It is the evidence of the hierarchy that does not depend on the behaviour under test. The index can hold organisations no longer present in the application database, so confirm the links in use in the admin form.
- Admin form: `/admin/uzivatel/organizace/<pk>/change/` (`soucast` is an ordinary form field).
- Ownership-gated surfaces: `/pas/vyber`, `/pas/spoluprace/vyber`, `/projekt/vyber`, `/arch-z/akce/vyber`, `/arch-z/lokalita/vyber`, the corresponding details and actions, `/projekt/radek-tabulky-odkaz?id=<pk>`, `/pas/zapsat` (project picker), `/arch-z/autocomplete/akce`, `/dokument/autocomplete`.
- Map endpoints, all read-only POST with JSON and a CSRF header: `/mapa-list-data/<layer>` (selection map in list filters), `/mapa-pian-pas` (map in record pages), `/pian/mapa-connections/<pian>`.

### Architecture and implementation facts

- `User.organizace_podstrom_ids` (`webclient/uzivatel/models.py`) returns the user's organisation and all descendants from a recursive CTE (`Organizace.get_subtree_ids`), cached per user instance. It feeds `Permissions.check_ownership` (detail and actions, also accessibility), every `add_ownership_lookup`, the raw PIAN SQL in `core.utils.get_pian_from_envelope`, `ProjectTableRowView` and `User.moje_spolupracujici_organizace`.
- Owner per entity: project = `projekt.organizace`; find = project organisation **or** `predano_organizace`; action, site, document, external source = organisation of the user who wrote the record; collaboration = leader's organisation; PIAN = its writer's organisation, or the writer's or project organisation of any connected action.
- Two sources hold the writer's organisation: the user's **current** organisation (detail, actions, most lists) and `Historie.organizace_snapshot` (the `AZ01` branch of the PIAN list lookup, both history branches of the raw PIAN SQL, and all `historie_uzivatel_organizace` list filters). The snapshot is written when a history row is saved; `Historie.set_snapshots()` has no caller and the cron job fills only empty snapshots.
- `/mapa-pian-pas` selects finds with the base `PermissionFilterMixin`, which decides ownership by the writer of the find; `/mapa-list-data/pas` uses `PasPermissionFilterMixin`, the same as the list.
- Menu and dashboard links such as "Naše projekty" filter by the user's own organisation only. These are search filters, which the issue puts out of scope; records of descendants are visible but not preselected there.
- The bulk CSV import runs only while the instance is in maintenance mode, so its cycle check cannot be exercised without an outage of the instance.
- Several dialogs answer 403 with JSON when a state precondition fails. A permission refusal is the HTML page titled `AMČR - 403 Forbidden`; tell the two apart by the title.
- Archeologists have no right to `/projekt/autocomplete/<typ>`; `/dokument/autocomplete` returns documents without parts only when the `ident` parameter is present, as the UI sends it.

### Feature or entity model

For a chain C → B → A (`soucast` points up), "our" means:

| Account in | Owns records of | Gains nothing on |
| --- | --- | --- |
| A | A, B, C and every other descendant of A | organisations outside the subtree |
| B | B, C | A, siblings of B |
| C | C | A, B, siblings |

- A cycle, including self-reference, is refused by `OrganizaceAdminForm.clean_soucast` and by `OrganizaceMapper.validate_batch_ordering`.
- Only the archeologist role depends on "our"; badatel uses "my", archivář and admin are unrestricted.

### Discovery recipes

1. Hierarchy: harvest the `organizace` set above and pick a chain of depth two or more. On test, NPÚ provides one (`NPÚ ÚOP Praha` → `NPÚ ÚOP Střední Čechy` → `NPÚ Generální ředitelství`, with further units directly under the top) and ARÚB provides a second, two-level tree.
2. Organisation keys for filters: read the options of the `organizace` select on `/projekt/vyber`.
3. Reference counts: the archivist sees every record. For each owner, compare the archivist's `pocet_zaznamu` with each archeologist's on lists where "our" is the only way in:
   - unarchived finds: `/pas/vyber?stav=1&stav=2&stav=3&projekt_organizace=<ORG>` and the same with `predano_organizace`;
   - archivist-only actions, sites, projects: `pristupnost=<ARCHIVAR>` (projects: `pristupnost_snapshot`) with the owner filter `historie_typ_zmeny=AZ01&historie_uzivatel_organizace=<ORG>` or `organizace=<ORG>`.
4. Actions: for records in AZ1, D1, P2–P4 and SN2 of each owner, open the edit form or confirmation dialog as each role. GET writes nothing there, except `dokument/edit`, which can create missing extra data; use `dokument/stav/odeslat` instead.
5. Restricted PIAN: list archivist-only actions with `pian_ident_obsahuje=-`, read the PIAN from the documentation unit page, and locate its centroid by scanning `/mapa-pian-pas` in small tiles as archivist.
6. Stale snapshots: count history rows of a create type where `organizace_snapshot_id` differs from the writer's `organizace`.

### Verification commands

- `curl -sS -b <jar> "$BASE/pas/vyber?stav=2&projekt_organizace=<ORG>" | grep pocet_zaznamu`
- `curl -sS -b <jar> -o /dev/null -w '%{http_code}\n' "$BASE/arch-z/akce/edit/<AZ1_IDENT>"`
- `curl -sS -b <jar> -H "X-CSRFToken: <TOKEN>" -H "Referer: $BASE/pas/" -H 'Content-Type: application/json' -d '{"bounds": <BOUNDS>, "zoom": 17, "pas": true, "pian": false}' "$BASE/mapa-pian-pas"`
- Snapshots (read-only): `select h.typ_zmeny, count(*) from historie h join auth_user u on u.id = h.uzivatel where h.organizace_snapshot_id <> u.organizace group by 1`
- Credentials: archeologist accounts at three levels of one chain, an archeologist outside it, an archivist; an administrator for the cycle checks. Never store passwords in the corpus. Pause between requests.

## Current verification (2026-12-22, https://amcr-test.aiscr.cz, build containing the merge of #4450)

The deployment is dated by behaviour only: inheritance is active, and the page footer shows no version.

### Verified behaviour matrix

"Top", "middle" and "bottom" are the three NPÚ levels; "outside" is the ARÚB archeologist.

| Capability | Result |
| --- | --- |
| Hierarchy fixture | Three-level chain confirmed in public metadata and in the admin form. 26 links, no cycle, maximum depth two links (test database). |
| Detail and actions | 324 probes of details, edit forms and dialogs over seven owners and four accounts; every answer matched the hierarchy. Top reached all NPÚ units, middle only itself and bottom, bottom only itself, outside only the ARÚB tree. |
| Real write | Top saved an edit on an AZ1 action of the bottom organisation; the value was restored and the form matched the original. |
| Restricted accessibility | Archivist-only actions and project: detail 200 for the owner and its ancestors, 403 for units outside the owner's line and for the outside account. No restricted record of the middle or top organisation existed, so the downward direction was checked on unarchived records only. |
| Lists (finds, actions, projects) | Counts of unarchived finds and of archivist-only actions and projects for top equal the archivist's for every NPÚ unit; middle and bottom see only their subtree. |
| Collaborations | Totals 7 / 1 / 1 for top / middle / bottom equal the collaborations whose leader belongs to the respective subtree. |
| Second tree | ARÚB archeologist sees a find whose project belongs to `ARÚB – Opava`; all 177 archivist-only actions of the ARÚB tree are visible. |
| Project picker and `ProjectTableRowView` | Survey projects (P3, P4) of descendants offered and returned (200); others absent and 403. |
| Autocompletes for actions and documents | Match the hierarchy for all accounts. |
| PIAN of archivist-only actions | Selection map, record map (raw SQL over the snapshot) and connections agree with the list on five PIAN for the NPÚ accounts. The outside account sees four of them on the record map but not the actions; ownership through the PIAN's writer would explain it, which was not confirmed. |
| Cycle in admin | Self-reference, two-node and three-node cycles refused with "Organizace nemůže být součástí sama sebe ani některé ze svých podřízených organizací."; stored values unchanged. |
| Snapshot and current organisation agree | Not for all rows, see D01. |
| Cycle in CSV import | Not run (maintainer-assisted: needs maintenance mode). |
| Sites, external sources | Inheritance not exercised: no archivist-only or unarchived records of a descendant existed. |
| Organisation with no link in either direction | Not exercised: no account available. |
| Existing permission tests | Not executed; no CI workflow runs the Django tests and they need GDAL locally. |

### Known defects

- `organization-hierarchy-ownership-D01` (Medium): `Historie.organizace_snapshot` is not refreshed when a user changes organisation, so conditions over the snapshot and over the user's current organisation name different owners for the same record; the issue requires them to agree. The implementation of #4450 keeps both sources (`webclient/pian/views.py`, `webclient/core/utils.py` against `Permissions.check_ownership`). On the test database 26 `AZ01` and 108 `PI01` rows differ, 132 of them from `Muzeum Rokycany` to `Muzeum Plzeň` (17 users are affected across all create types; `D01` 1,374 and `SN01` 1,014 rows matter only to list filters). A present effect on access is unlikely: the affected actions are public and the affected PIAN are confirmed. The effect was not reproduced through the UI. Tracked in [ARUP-CAS/aiscr-webamcr#4695](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4695), a sub-issue of #4340.

### Corrections made during this run

- `Střední Čechy` and `Praha` were first taken for siblings, which made the visibility of `Praha` records look like a leak. The metadata shows `Praha` under `Střední Čechy`; the behaviour is correct.
- One of the 324 probes first appeared as a mismatch (the outside account opened a find handed over to `Praha`). The project belongs to a child of ARÚB, so it is correct inheritance; the expectation had ignored the project organisation.
- D01 first looked theoretical, because list counts showed no difference (18 of 18 and 177 of 177). The database counts then showed the diverging rows.

### Pre-existing observations

- `/mapa-pian-pas` selects unarchived finds by the organisation of the user who wrote them instead of by their owner (project organisation or `predano_organizace`). It happens to the directly owning organisation as well, so it is not an inheritance failure. The base mixin has been used in `get_pas_from_envelope` and `get_num_pass_from_envelope` since 2023; `PasPermissionFilterMixin` holds the matching condition. Tracked in [ARUP-CAS/aiscr-webamcr#4694](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4694). The error goes both ways:
  - **Owned finds are missing** although the list, the detail and the selection map show them: 0 of 3 shown for top, 0 of 3 for middle, 0 of 2 for bottom, and 24 of the first 25 listed finds missing for the ARÚB archeologist. By list counts, ARÚB owns 2,297 unarchived finds, of which about 461 were written inside its tree.
  - **Finds of other owners are shown** with their location when a member of the user's tree wrote them. For the ARÚB archeologist 51 of 512 such finds are not on their list; all 16 sampled appeared on the record map while the detail answered 403 and the selection map omitted them.

## Verification log

| Date | Instance / build verified | What changed |
| --- | --- | --- |
| 2026-12-22 | https://amcr-test.aiscr.cz (build with #4450) | First run: inheritance verified on details, actions, lists, maps and pickers; cycle refusal verified in admin; D01 recorded; CSV import left maintainer-assisted. |

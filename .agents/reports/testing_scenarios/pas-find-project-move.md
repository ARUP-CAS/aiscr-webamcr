# Moving a find to another project — testing scenario

**Key:** `pas-find-project-move` (feature)
**Scope:** The action "Přesunout nález" on a `samostatny_nalez`: who may use it, which target projects it offers, and what happens to the identifier, files, history, IGSN, Fedora containers and old links. Driven by [ARUP-CAS/aiscr-webamcr#3954](https://github.com/ARUP-CAS/aiscr-webamcr/issues/3954), implemented by [ARUP-CAS/aiscr-webamcr#4584](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4584).
**Principle:** Concrete record ids are deliberately not embedded — record states drift. Use the discovery recipes below to find fresh candidates; a verification command may carry an identifier placeholder the recipe fills.

## Durable knowledge

### Environments and endpoints

- Test instance `https://amcr-test.aiscr.cz`; session login as in `view-access-control`.
- `GET|POST /pas/presunout/<ident>?sent_stav=<stav>`: the dialog and its submission. Success answers 200 with JSON `redirect` to the new identifier; an invalid choice answers 200 with the form and `is-invalid`; a stale state answers 403 with JSON; a missing permission answers the HTML 403 page.
- `GET /id/<ident>` redirects to the record. For an identifier that no longer exists it searches history notes for `<ident> ->`, which is how old links of moved finds keep working.
- `https://api-test.aiscr.cz/2.2/oai?verb=GetRecord&metadataPrefix=oai_amcr&identifier=https://api-test.aiscr.cz/id/<IDENT>`: public, shows `status="deleted"` for a vacated identifier.
- Test Fedora `https://fedora-test.aiscr.cz/rest/AMCR/`: needs a read-only login. `record/<ident>` holds `dcterms:replaces` and `dcterms:type`, `record/<ident>/metadata` the XML, `model/deleted/member/<ident>` the deletion mark.
- The test instance registers IGSN in the DataCite test environment: `https://api.test.datacite.org/dois/<prefix>/<ident>` answers 200 for a findable record and 404 for a hidden one.

### Architecture and implementation facts

- `SamostatnyNalez.presun_do_projektu` (`webclient/pas/models.py`) keeps the database row and changes `ident_cely` and `projekt`, so history and files stay attached. The issue describes this as copying and deleting; the visible result is the same.
- Permission is the separate action `pas_presunout` in `uzivatelska_prava.csv`, with the same conditions as `pas_edit`. `check_presun_permission` additionally ignores `predano_organizace`. The menu item and the view use the same check.
- Target projects come from `Projekt.get_pruzkum_projekty_pro_uzivatele`, the same queryset as `/pas/zapsat`, minus the current project. The queryset has no ordering.
- `get_sn_ident` takes the highest number among the finds **currently** in the project. Moving (or deleting) the find with the highest number frees that number for the next find. The maintainer confirmed this as known and accepted: Fedora keeps the versioned history of the container and it is available in AMČR too. From the reuse on, `/id/<old>`, `dcterms:replaces` and the SN01 note of the moved find lead to the new holder of the identifier, and archiving that find offers to overwrite an existing PID. Do not report it as a defect.
- In Fedora the old container stays and is marked `deleted`. When its identifier is assigned again, the same container is switched to `restored` and its old files are removed (`_check_container`).
- An archived find cannot be moved by anyone. A find that has an IGSN must first be returned, which already hides the IGSN; the move then clears the field and queues a second cleanup.
- Setting up a researcher: the collaboration needs activation **and** assigned projects, and only projects owned directly by the leader's organisation are accepted, not those of its subordinate organisations.

### Feature or entity model

| Role | May move | Offered targets |
| --- | --- | --- |
| Badatel | own find in SN1 | projects of the active collaboration, P3–P4 |
| Archeolog | finds of own organisation's projects (and subtree) or written by the user, SN1–SN2 | survey projects of the same organisations, P3–P4 |
| Archivář, admin | any find in SN1–SN3 | all survey projects |
| Organisation known only from `predano_organizace` | nothing, although it may edit | — |

### Discovery recipes

1. Candidates per state and owner: `/pas/vyber?stav=<n>&projekt_organizace=<ORG>` as the role under test.
2. Finds owned only through `predano_organizace`: as archivist, take `/pas/vyber?stav=<n>&predano_organizace=<ORG>` and subtract the same query with `projekt_organizace=<ORG>`.
3. Own test find: `/pas/zapsat/kopie/<IDENT>` pre-fills a complete valid form; change `projekt` and the note, then upload a photo at `/soubor/nahrat/pas/<IDENT>`. Without a photo the find cannot be sent.
4. Reused identifier: move the find with the highest number out of a quiet project, then record a new find there.
5. Quiet target: an open survey project with no finds in `/pas/vyber?ident_cely=<PROJEKT>-N`.

### Verification commands

- `curl -sS -b <jar> -o /dev/null -w '%{http_code}\n' "$BASE/pas/presunout/<IDENT>"`
- `curl -sS -b <jar> -o /dev/null -w '%{redirect_url}\n' "$BASE/id/<OLD_IDENT>"`
- `curl -sS -u <USER>:<PASSWORD> -H 'Accept: application/n-triples' "https://fedora-test.aiscr.cz/rest/AMCR/record/<IDENT>" | grep 'dc/terms/'`
- Write checks change data: use only finds created for the test and delete them afterwards. Returning a find and requesting a collaboration send e-mail. Never store credentials in the corpus. Pause between requests.

## Current verification (2026-12-22, https://amcr-test.aiscr.cz, v2.0.0-alpha.4)

The version is taken from the maintainer's test comment on the issue. All moves used six finds created for this run, which were deleted at the end. Production was not compared, because the feature is not deployed there.

### Verified behaviour matrix

| Capability | Result |
| --- | --- |
| Menu item and dialog follow the edit permission | 31 read-only probes over archeologist (four organisations), archivist and researcher in SN1–SN4: move allowed exactly where edit is, except for `predano_organizace`. |
| `predano_organizace` gives no right to move | An unsent find handed over to an NPÚ organisation: edit 200, move 403 and no menu item, for all three NPÚ accounts. |
| Offered projects | Identical to `/pas/zapsat` minus the current project for every role. |
| Refused submissions | Project outside the offer, current project, empty and invalid value rejected by the form; stale state 403; another organisation 403 on GET and POST. |
| Researcher | Moved an own SN1 find between two projects of the collaboration; other targets rejected; after sending, and on a colleague's find, 403. |
| New identifier, data, list | Next number of the target project; the list shows the new identifier at once and no longer finds the old one. |
| Files | Renamed to the new identifier; original and both thumbnails byte-identical over two moves. |
| History of the find and file | All entries, dates and authors preserved; `old -> new` added to SN01, one line per move. |
| Old links | `/id/<old>` leads to the current identifier, also after two moves, until the old identifier is assigned to another find (accepted behaviour, see the facts above). |
| Fedora | New container with files, metadata and `dcterms:replaces` to the previous identifier; old container `deleted`; project metadata lists the finds correctly; old files are removed when a container is reused. |
| Public API | Old identifier `deleted`, new one present. |
| IGSN | After the return the field still held the IGSN; the move cleared it; archiving assigned a new one from the new identifier. The old one is not findable in DataCite. |
| Double submission | Two parallel submissions moved the find once; both answered with the same new identifier. |
| Concurrent edit and move | Not run; tracked in [ARUP-CAS/aiscr-webamcr#4617](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4617). |
| Fedora or DataCite outage during a move | Not run; it cannot be induced from outside. |
| Django and Selenium tests of the feature | Not executed. |

The maintainer's three remarks from the same day were confirmed: target projects are unordered, the SN01 note carries no time, and consecutive moves are separated only by a line break that HTML shows as a space.

### Known defects

- `pas-find-project-move-D02` (Low): a reused container keeps `dcterms:replaces` of its previous find. A newly recorded find that never moved carried `dcterms:replaces` to an unrelated identifier. Cause: `_connect_deleted_container` in `webclient/core/repository_connector.py` changes only `dcterms:type`.

### Corrections made during this run

- `pas-find-project-move-D01` (reuse of a vacated identifier, observed four times) was first recorded as a defect and withdrawn after the maintainer confirmed the behaviour as accepted. The identifier D01 is not used again.
- The researcher was first given projects of a subordinate organisation and was offered none, which looked like a defect of the move. The collaboration form accepts only projects of the leader's own organisation; with those the offer was correct.
- The researcher's find first appeared movable after sending. It had not been sent, because it had no photo; after a real send the move was refused.

## Verification log

| Date | Instance / build verified | What changed |
| --- | --- | --- |
| 2026-12-22 | https://amcr-test.aiscr.cz (v2.0.0-alpha.4) | First run: permissions, target offer, files, history, Fedora, public API and IGSN verified; D02 recorded, D01 withdrawn as accepted behaviour. |

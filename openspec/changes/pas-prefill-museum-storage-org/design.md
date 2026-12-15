# Design

Line references are to `d7f8bbb0a`. Motivation: see `proposal.md` (Why).
Requirements: see `specs/pas-find-storage/spec.md`.

## Context

- One form, three uses. `PotvrditNalezForm` (`webclient/pas/forms.py:71`)
  renders the "Uložení" modal (`edit_ulozeni`, `webclient/pas/views.py:534`),
  the "Potvrdit" modal (`potvrdit`, `:719`), and the read-only "Uložení" card on
  the detail page (`webclient/pas/views.py:105`, `readonly=True`).
- The modals are loaded by GET and submitted by POST to the same view
  (`webclient/pas/templates/pas/detail.html:138-152`). Each GET branch builds an
  unbound form from the instance with `initial={"old_stav": sn.stav}`.
- Who reaches the modals (`webclient/core/resources/uzivatelska_prava.csv:259`,
  `:261`): the archaeologist (role C) only for their own finds in SN2;
  archivist and administrator "Potvrdit" in SN2 and "Uložení" in SN1–SN3.
- The organisation type is `Organizace.typ_organizace`, a non-null foreign key
  to the `typ_organizace` heslář (`webclient/uzivatel/models.py:558`).
  `Projekt.organizace` is nullable (`webclient/projekt/models.py:154`).
- `HES-001127` = muzeum is attested in this repository only by a test resource
  (`webclient/uzivatel/tests/resources/test_152/create_organizce/record__ORG-000202__metadata.xml:8`);
  the production heslář is not in the repository.
- Heslář identifiers are referenced through dynamic constants
  (`webclient/heslar/hesla_dynamicka.py:96`): an `ident_cely` is resolved to a
  primary key at import, admin settings can remap it, and a missing entry
  resolves to `None` with a logged error (`:40-50`).

## Goals / Non-Goals

**Goals:**

- One decision point for "should this find's storage organisation be
  prefilled", shared by both modals.
- The read-only detail card and every POST path stay exactly as they are.
- No new query pattern beyond reading the project's organisation.

**Non-Goals:**

- Changing `PotvrditNalezForm` validation, its required-field rules, or the
  `predano_hidden` layout variant.
- Client-side (JavaScript) logic: the prefill is server-rendered.

## Decisions

### D1 — Eligibility lives on the model, prefill is opt-in on the form

A method on `SamostatnyNalez` (working name `navrh_predano_organizace`) returns
the project organisation when the find has no storage organisation, the project
has an organisation, and that organisation's type is museum; otherwise `None`.
`PotvrditNalezForm` gains a keyword (working name `predano_prefill`, default
`False`, alongside `predano_required` and `predano_hidden`). When it is `True`
and the form is unbound, the form sets the field's initial value from that
method and records that it prefilled. Only the GET branches of `edit_ulozeni`
and `potvrdit` pass `predano_prefill=True`.

Alternatives considered:

- *Prefill unconditionally inside the form.* Rejected: the detail card builds the
  same form (`webclient/pas/views.py:105`) and would display an organisation
  that is not stored, contradicting the "Prefill alone stores nothing"
  requirement.
- *Compute `initial` separately in each view.* Rejected: two copies of the
  eligibility rule, and the notice (D3) belongs to the form's layout anyway.
- *Set the value on the model before rendering.* Rejected: it blurs "proposed"
  and "stored"; an accidental save would persist it.

### D2 — Museum type through a dynamic heslář constant

Add `TYP_ORGANIZACE_MUZEUM_ID` mapping to `HES-001127` in
`webclient/heslar/hesla_dynamicka.py` and compare
`organizace.typ_organizace_id` with it.

Alternatives considered:

- *Compare `typ_organizace.ident_cely` with a literal.* Rejected: bypasses the
  mechanism every other heslář reference uses, and admin remapping.
- *Compare the heslo text "muzeum".* Rejected: translatable and editable.

A missing heslář entry resolves the constant to `None`, which no
`typ_organizace_id` equals, so the prefill silently never applies and the
existing error log reports the missing entry.

### D3 — Notice as a separate layout element

When the form prefilled, its layout places a short notice (new translation key
in `locale/cs` and `locale/en`, Czech text e.g. "Předvyplněno podle organizace
projektu") directly after `predano_organizace`. The field's existing help text,
which explains what the field means, stays untouched.

Alternative considered: *append the notice to the help text.* Rejected: it mixes
the field's meaning with the value's origin, and the read-only variant clears
help text (`webclient/pas/forms.py:161-162`), so the two concerns would be
coupled.

### D4 — Prefill only for an unbound form

The initial value is applied only when the form has no submitted data. A form
re-rendered after a failed POST shows what the user submitted, with no notice:
by then the value is the user's choice, not a proposal.

## Risks / Trade-offs

- [Users accept the prefill unchecked, as feared in the parent request] →
  limited to museums, where the assumption usually holds, and marked by the
  notice (D3).
- [`HES-001127` absent or remapped in an environment] → the prefill never
  applies there and an error is logged (D2); tests check the mapping with the
  heslář lookup mocked and need no database.
- [A museum's sub-unit with a different organisation type gets no prefill] →
  accepted: the rule is the project organisation's own type, as the issue
  states.
- [Selenium test 147 (`webclient/pas/tests/test_selenium.py:612`) runs against
  a project whose organisation might be a museum] → it selects the organisation
  explicitly, so the stored result is unchanged; run it to confirm.
- [`edit_ulozeni` loads the find without `select_related`] → reading the
  project organisation adds at most two small queries per modal opening;
  acceptable, optionally add `select_related("projekt__organizace")`.

## Migration Plan

No database migration and no data change. Deploy with the normal release;
roll back by reverting the commit. All files are created locally in this
repository; none come from aiscr-management hub sync, and no config sync apply
is involved.

Operations needing separate approval: implementation itself
(`/openspec-apply-change pas-prefill-museum-storage-org`), and each commit,
push, and pull-request update.

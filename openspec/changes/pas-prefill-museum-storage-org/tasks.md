# Tasks

## 1. Museum eligibility

- [ ] 1.1 Add `TYP_ORGANIZACE_MUZEUM_ID` mapping to `HES-001127` in `webclient/heslar/hesla_dynamicka.py` next to the existing `HES-…` entries (design D2); verify a test that creates the heslář entry sees the constant resolve to its primary key.
- [ ] 1.2 Add the eligibility method on `SamostatnyNalez` (design D1) with a Czech Sphinx docstring; verify unit tests in a new `webclient/pas/tests/test_predano_organizace.py` cover museum project organisation, another type, a project without an organisation, and an already set storage organisation.

## 2. Form opt-in and notice

- [ ] 2.1 Add the opt-in keyword to `PotvrditNalezForm` that sets the initial `predano_organizace` only for an unbound form and records that it prefilled (design D1, D4); verify form tests show the initial value when eligible, none when not eligible, none for a bound form, and none without the keyword (the read-only detail card case).
- [ ] 2.2 Render the notice as a separate layout element directly after `predano_organizace` when the form prefilled, with a new translation key in `locale/cs/LC_MESSAGES/django.po` and `locale/en/LC_MESSAGES/django.po` (design D3); verify rendering tests find the notice only on a prefilled form and the field's help text unchanged.

## 3. Modal views

- [ ] 3.1 Pass the opt-in keyword in the GET branches of `edit_ulozeni` and `potvrdit` only, and update their docstrings (`webclient/pas/views.py:496`, `:675`), which currently state the value is never derived from the project; verify view tests: for a find in SN2 of a museum project both modals render the project organisation selected with the notice, and for another type or no project organisation the field is empty without the notice.
- [ ] 3.2 Verify "Prefill alone stores nothing" with view tests: after a GET the find's `predano_organizace` reloaded from the database is still empty and the detail page shows no storage organisation; a POST of the prefilled value stores the project organisation; a POST of another organisation stores that one.
- [ ] 3.3 Verify "Prefill depends only on the find" with a view test: the museum's archaeologist and an archivist opening "Uložení" for the same SN2 find both get the prefilled project organisation.

## 4. Documentation and regression

- [ ] 4.1 Regenerate the module documentation with `docs/generate_module_docs.py`; verify the diff is limited to the PAS pages under `docs/source/04_django_aplikace/04_02_moduly/pas/` and reflects the updated docstrings.
- [ ] 4.2 Run `manage.py test pas` and `manage.py test heslar`; verify both pass.
- [ ] 4.3 Run Selenium test 147 (`webclient/pas/tests/test_selenium.py:612`) where a Selenium environment is available, or record that it was not run; verify it passes with the explicit organisation selection in "Uložení".
- [ ] 4.4 Run `pre-commit run --all-files`; verify it passes.

## 5. Change close-out

- [ ] 5.1 Run `npm run openspec:validate` after the last artifact edit; verify it passes.
- [ ] 5.2 Update the usage-log entry for this change in `.agents/reports/usage/`; verify it carries the required fields.

## Workflow follow-up

- Archive the change after the pull request is reviewed and merged into `test`.

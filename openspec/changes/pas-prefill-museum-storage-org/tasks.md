# Tasks

## 1. Museum eligibility

- [x] 1.1 Add `TYP_ORGANIZACE_MUZEUM_ID` mapping to `HES-001127` in `webclient/heslar/hesla_dynamicka.py` next to the existing `HES-…` entries (design D2); verify a test in `webclient/pas/tests/test_predano_organizace.py` checks the mapping and that the constant lookup asks the heslář for `HES-001127` and takes its primary key (heslář lookup mocked).
- [x] 1.2 Add the eligibility method on `SamostatnyNalez` (design D1) with a Czech Sphinx docstring; verify unit tests in a new `webclient/pas/tests/test_predano_organizace.py` cover museum project organisation, another type, a project without an organisation, and an already set storage organisation.

## 2. Form opt-in and notice

- [x] 2.1 Add the opt-in keyword to `PotvrditNalezForm` that sets the initial `predano_organizace` only for an unbound form and records that it prefilled (design D1, D4); verify form tests show the initial value when eligible, none when not eligible, none for a bound form, and none without the keyword (the read-only detail card case).
- [x] 2.2 Render the notice as a separate layout element directly after `predano_organizace` when the form prefilled, with a new translation key in `locale/cs/LC_MESSAGES/django.po` and `locale/en/LC_MESSAGES/django.po` (design D3); verify layout tests find the notice directly after the field only on a prefilled form and the field's help text unchanged.

## 3. Modal views

- [x] 3.1 Pass the opt-in keyword in the GET branches of `edit_ulozeni` and `potvrdit` only, and update their docstrings (`webclient/pas/views.py:496`, `:675`), which currently state the value is never derived from the project; verify view tests: for a find in SN2 of a museum project both modals get a form with the project organisation as the field value and the notice, and for another type or no project organisation the field is empty without the notice.
- [x] 3.2 Verify "Prefill alone stores nothing" with view tests: opening both modals does not save the find and leaves its `predano_organizace` empty, the detail page's read-only storage form shows no storage organisation, and a POST builds the form from the submitted data without the prefill (storing the submitted organisation is the unchanged POST path).
- [x] 3.3 Verify "Prefill depends only on the find" with a view test: the museum's archaeologist and an archivist opening "Uložení" for the same SN2 find both get the prefilled project organisation.

## 4. Documentation and regression

- [x] 4.1 Regenerate the module documentation with `docs/generate_module_docs.py`; verify the diff is limited to the PAS pages under `docs/source/04_django_aplikace/04_02_moduly/pas/` and reflects the updated docstrings.
- [x] 4.2 Run `manage.py test pas.tests.test_predano_organizace` where Django can start (it needs GDAL, not a database), or record that it was not run; verify the tests pass.
- [x] 4.3 Run Selenium test 147 (`webclient/pas/tests/test_selenium.py:612`) where a Selenium environment is available, or record that it was not run; verify it passes with the explicit organisation selection in "Uložení".
- [x] 4.4 Run `pre-commit run --all-files`; verify it passes.

## 5. Change close-out

- [x] 5.1 Run `npm run openspec:validate` after the last artifact edit; verify it passes.
- [x] 5.2 Update the usage-log entry for this change in `.agents/reports/usage/`; verify it carries the required fields.

## Workflow follow-up

- Archive the change after the pull request is reviewed and merged into `test`.

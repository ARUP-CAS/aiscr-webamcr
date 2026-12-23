# Tasks

Code, tests and documentation do not cite this change's name, its design
decision numbers or its task numbers.

## 1. Runtime version

- [x] 1.1 Read `APP_VERSION` from the `VERSION` environment variable, stripped and defaulting to an empty string, in `webclient/webclient/settings/base.py`; add the pure version-link function and the context processor to `webclient/core/context_processors.py` with Czech Sphinx docstrings and a comment naming `.github/workflows/new-version.yml` next to the release pattern; register the processor in `TEMPLATES` (`settings/base.py:363-372`) (design D4). Verify `SimpleTestCase` tests in a new `webclient/core/tests/test_footer.py`, using `override_settings(APP_VERSION=…)`, cover `2.0.0` and `2.0.0-alpha.3` (release tag link), `v2.0.0-alpha.3_41adfee5`, `v2.0.0-alpha.3-5-g41adfee5_41adfee5_with_uncommitted` and `41adfee5` (commit link to `41adfee5`), `local_build` (no link), and an empty or blank value (no version).
- [x] 1.2 Regenerate the module documentation with `docs/generate_module_docs.py`; verify the diff is limited to the pages of `core/context_processors.py` and of the settings module under `docs/source/04_django_aplikace/04_02_moduly/`.

## 2. Shared footer

- [x] 2.1 Create `webclient/templates/footer.html` from `base_logged_in.html:395-460`: the footer markup and the `footer_licence.html` and `footer_kontakt.html` includes, the year as `{% now "Y" %}`, and the Verze entry rendered only for a known version and linked only when a link exists (design D1, D3, D4, D6); verify template render tests in `webclient/core/tests/test_footer.py` show the current year, never "YYYY" or "1.0.0", a linked release version, a linked commit version, an unlinked other version, and no Verze entry for an empty version.
- [x] 2.2 Move the logo-collapse script from `base_logged_in.html:905-1006` to `webclient/static/js/footer_logos.js`, with the show and hide labels as `data-` attributes rendered by `footer.html`, which loads the script after the markup (design D2); verify a render test finds the script reference once and both translated labels on the toggle, and `node --check webclient/static/js/footer_logos.js` passes.
- [x] 2.3 Replace the content of `{% block footer %}` in `base_logged_in.html` with `{% include "footer.html" %}` and remove the moved script (design D1); verify a structural test in `webclient/core/tests/test_footer.py`, which resolves a page's effective `footer` block through its template inheritance chain without rendering the page, finds exactly one `footer.html` include for `core/index.html`, that `base_logged_in.html` no longer contains a `<footer>` element or the logo-collapse script, and that the `base_logged_in.html` diff removes only the footer markup, the dialog includes and the script.

## 3. Public pages

- [x] 3.1 Override `{% block footer %}` with `{% include "footer.html" %}` in `webclient/templates/registration/login.html` and `webclient/templates/registration/_auth_base.html` (design D1); verify the structural test finds exactly one `footer.html` include for `registration/login.html` and for every template that extends `registration/_auth_base.html`; the rendered footer and its dialogs are covered by the render tests of 2.1 and the page check under Workflow follow-up.
- [x] 3.2 Override `{% block footer %}` the same way in `webclient/oznameni/templates/oznameni/index.html`, `index_2.html` and `success.html` (design D1); verify the structural test finds exactly one `footer.html` include for each of the three templates; the rendered pages are covered by the page check under Workflow follow-up.
- [x] 3.3 Confirm that `base.html`, `vypis/vypis.html`, `vypis/vypis_list.html` and `fedora_error.html` are unchanged; verify `git diff --stat` lists none of them and the structural test finds no `footer.html` include in their effective `footer` block.

## 4. Image build

- [x] 4.1 Remove `Dockerfile:129-130` so that the `RUN` instruction ends at the `/version.txt` line (design D5); verify `Dockerfile` no longer contains `sed -i` on a template, and the image build in CI, or `docker build -f Dockerfile .` where Docker is available, succeeds.

## 5. Integration

- [x] 5.1 Run `manage.py test core.tests.test_footer` where Django can start (it needs GDAL), or in CI; verify the tests pass.
- [x] 5.2 Run `pre-commit run --all-files`; verify it passes.

## 6. Change close-out

- [x] 6.1 Run `npm run openspec:validate` after the last artifact edit; verify it passes.
- [x] 6.2 Update the usage-log entry for this change in `.agents/reports/usage/`; verify it carries the required fields.

## 7. Fixes from the test of v2.0.0-alpha.4

- [x] 7.1 Pass `VERSION` through `sudo` to uWSGI in `scripts/entrypoint.sh` (design D4); verify a uWSGI process started this way as a member of the `sudo` group sees the value, and does not see it without the option.
- [x] 7.2 Hold the footer at the bottom of the window on the public pages in `webclient/static/scss/_app-layout.scss` and `_app-login.scss` (design D7); verify in a browser at window sizes from 390×844 to 2560×1440 and 1280×2000 that the login, registration, password-reset and Oznámení pages have no free space below the footer, and that the footer is visible without scrolling where the content leaves room for it.

## Workflow follow-up

Not part of this change's task progress: these checks need a dev deployment, a Selenium run on DEV or a release.

- On a dev deployment of this branch, check at a narrow and a wide viewport and in Czech and English: the login page, the registration form, a password-reset page, the three Oznámení steps, the logged-in homepage and a výpis. Confirm that the footer follows the content without covering it, Kontakt and Licence open, wrapped logos collapse, the year is current, Verze links to the deployed commit, and the výpis shows no footer. If the check needs a style adjustment, make it in `_app-footer.scss` or the login and Oznámení layout styles before the merge, and repeat the check.
- Run the Selenium suite on this branch through the `Run tests` workflow on DEV; confirm that the tests that pass through the login page still pass.
- After the first release deployed with this change, confirm that the footer on the public login page shows the release version linked to its GitHub release tag.
- Archive the change after the pull request is reviewed and merged into `test`.

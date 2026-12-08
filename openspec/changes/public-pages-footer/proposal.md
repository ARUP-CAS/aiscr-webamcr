# Proposal

Source: [ARUP-CAS/aiscr-webamcr#4616](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4616).
Line references are to `41adfee55`.

## Why

An anonymous visitor who opens `/` is redirected to the login page
(`@login_required` on `core.views.index`, `webclient/core/views.py:158`), which
now serves as the public landing page of AMČR, yet it has no footer:
`webclient/templates/registration/login.html` extends
`webclient/templates/base.html`, whose `{% block footer %}{% endblock %}` is
empty (`base.html:147`). The registration, activation and password-reset pages
(through `registration/_auth_base.html`) and the public Oznámení pages are in
the same state. Only logged-in pages show the footer
(`webclient/templates/base_logged_in.html:394-460`): partner logos, "© AIS CR"
with the year, Kontakt, Nápověda, Licence and Verze, last reworked in
[ARUP-CAS/aiscr-webamcr#4000](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4000)
by [ARUP-CAS/aiscr-webamcr#4121](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4121).
Anonymous visitors therefore find no contact, licence, help link, version or
logos of the operators and funders on the pages they can reach.

The footer cannot simply be copied. Its year and version are build-time
placeholders (`YYYY` and `1.0.0`, `base_logged_in.html:433`, `:453`) that `sed`
in `Dockerfile:129-130` rewrites in `templates/base_logged_in.html` only, so a
copy in another template would ship "AIS CR YYYY" and "Verze: 1.0.0". The dev
image (`Dockerfile-DEV`) runs no such `sed`, so dev deploys show the
placeholders today. In production the year is the year the image was built
(`$(date +%Y)`, `Dockerfile:130`), so after New Year it stays on the old year
until the next build (inferred, not observed).

## What Changes

- The footer that logged-in pages show today moves into one shared template,
  together with its Kontakt and Licence dialogs and the logo-collapse script.
  Logged-in pages render it from there with unchanged content and look.
- The login page, every page built on `registration/_auth_base.html`
  (registration, activation and password reset; nine templates) and the public
  Oznámení pages (`oznameni/index.html`, `index_2.html`, `success.html`) render
  the same footer.
- The footer's year is the current year when the page is rendered.
- The footer's version is the `VERSION` environment variable of the running
  container, read at runtime:
  - a release version (`X.Y.Z` with an optional suffix, the release tag without
    its `v`) links to its GitHub release tag;
  - a version that is, or ends in, a commit hash (dev deploys, local builds)
    links to that commit;
  - any other non-empty version is shown without a link;
  - an empty or missing `VERSION` omits the version entry.
- `Dockerfile` no longer rewrites templates with `sed` for the year and the
  version. `/version.txt` stays as it is.

Out of scope:

- Changing the footer's content or design.
- The print views `vypis/vypis.html` and `vypis/vypis_list.html`: they require
  login (`LoginRequiredMixin`, `webclient/vypis/views.py:99`, `:154`) and stay
  without a footer.
- Error pages. `400.html`, `403.html`, `404.html`, `500.html` and
  `db_timeout_error.html` extend the standalone `base_error.html`, which loads
  neither Bootstrap nor the footer styles scoped to `#app-page-wrapper`
  (`webclient/static/scss/_app-layout.scss:98-121`), and Django renders
  `500.html` without a request context (`server_error` in
  `django/views/defaults.py`). `fedora_error.html` and the proxy's static
  `proxy/custom_html/*/custom_50x.html`, which nginx serves for 500, 502 and
  503 (`proxy/default.conf:45-47`), are out of scope too.

This change affects application behaviour only: templates, a runtime context
value and the image build. It touches no governance surface, and no
aiscr-management hub baseline or sync path supplies any file it changes.

## Capabilities

### New Capabilities

- `site-footer`: which pages show the application footer, what it contains, and
  how its year and version are determined. This change introduces its first
  requirements.

### Modified Capabilities

None.

## Impact

- `webclient/templates/base_logged_in.html`: the footer markup (`:395-460`) and
  the logo-collapse script (`:905-1006`) move out; its `footer` block includes
  the shared template.
- A new shared footer template under `webclient/templates/` and a static script
  under `webclient/static/js/`.
- `webclient/templates/registration/login.html`,
  `webclient/templates/registration/_auth_base.html` and
  `webclient/oznameni/templates/oznameni/index.html`, `index_2.html`,
  `success.html`: each overrides the `footer` block.
- `webclient/templates/footer_kontakt.html`, `footer_licence.html`: reused
  unchanged.
- `webclient/core/context_processors.py` and `TEMPLATES` in
  `webclient/webclient/settings/base.py:363-372`: the runtime version.
- `Dockerfile:128-130`: the two `sed` lines are removed.
- `webclient/static/scss/_app-footer.scss` and `_app-layout.scss`: only if the
  login or Oznámení layout needs an adjustment (not yet verified).
- Translation keys `templates.baseLogedIn.footer.*` are reused; no `.po` change
  is expected.
- Tests under `webclient/core/tests/`; generated module documentation under
  `docs/source/04_django_aplikace/04_02_moduly/`, regenerated by
  `docs/generate_module_docs.py`.
- No migration, and no API, model or permission change.

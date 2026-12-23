# Design

Line references are to `41adfee55`. Motivation: see proposal.md, Why.
Requirements: see specs/site-footer/spec.md.

## Context

- `webclient/templates/base.html` declares an empty `footer` block (`:147`)
  inside `#app-page-wrapper` (`:105`) and loads jQuery and the Bootstrap bundle
  (`:33`, `:38`). Its direct children are `base_logged_in.html`, which fills the
  block (`:394-460`, including the dialogs at `:459-460`),
  `registration/login.html`, `registration/_auth_base.html` (nine children), the
  three Oznámení templates, the two výpis templates and `fedora_error.html`.
- The footer styles are compiled into the theme under `#app-page-wrapper`
  (`webclient/static/scss/_app-layout.scss:98-121`), so they already apply to
  every page built on `base.html`.
- The logo-collapse script is inline in `base_logged_in.html:905-1006`; its
  show and hide labels are rendered with `{% trans %}` into JavaScript strings
  (`:918-919`).
- Year and version are build-time placeholders rewritten by
  `Dockerfile:129-130`. The image exports `ENV VERSION=${VERSION_APP}`
  (`Dockerfile:75`, `Dockerfile-DEV:47`). `VERSION_APP` is the release tag
  without its `v` for published images (`.github/workflows/publish_images.yml:85`),
  matching the tag pattern of `.github/workflows/new-version.yml:55`. Dev
  deploys pass `<git describe --tags>_<8-character hash>[_with_uncommitted]`
  (`scripts/dev_deploy.sh:175-176`, passed at `:183`), where
  `git describe --tags` gives `<tag>-<n>-g<hash>` when HEAD is not tagged.
  Local production builds pass a bare 8-character hash
  (`scripts/build_prod_image.sh:5`). Nothing in Python reads `VERSION` today.
- Settings read deployment configuration from a secrets JSON through
  `get_secret` (`webclient/webclient/settings/base.py:12`). Context processors
  live in `webclient/core/context_processors.py` and are registered in
  `TEMPLATES` (`settings/base.py:363-372`); `digi_links_from_settings` already
  exposes a settings value to every template.
- Every in-scope page renders with its request: the login, registration and
  password-reset pages are class-based views (`UserLoginView`,
  `webclient/uzivatel/views.py:256`, and the Django and django-registration
  views), and the Oznámení views call `render(request, …)`
  (`webclient/oznameni/views.py:146`, `:207`, `:305`, `:346`). Context
  processors therefore run for all of them.
- `TIME_ZONE` is `Europe/Prague` with `USE_TZ = True`
  (`settings/base.py:407`, `:413`).

## Goals / Non-Goals

**Goals:**

- One source for the footer markup, dialogs and script, so public and
  logged-in footers cannot drift apart.
- Year and version computed when the page is rendered, identically in every
  environment.
- No change on pages outside the scope: `base.html` itself, the výpis pages and
  `fedora_error.html` render as before.

**Non-Goals:**

- Renaming the `templates.baseLogedIn.footer.*` translation keys. It would touch
  both catalogues and the translation review without changing behaviour.
- Dark mode on public pages, or a separate base template for public pages.
- Changing what `/version.txt` contains or who reads it.

## Decisions

### D1 — One footer template, included explicitly per layout

A new `webclient/templates/footer.html` holds the `<footer>` element and
includes `footer_licence.html` and `footer_kontakt.html`. Six templates override
`{% block footer %}` with `{% include "footer.html" %}`: `base_logged_in.html`,
`registration/login.html`, `registration/_auth_base.html` and
`oznameni/index.html`, `index_2.html`, `success.html`. `base.html` keeps its
empty block.

Alternative: default content in `base.html`'s `footer` block with an opt-out.
Rejected by the reporter. The výpis templates would need an empty override,
`fedora_error.html` would gain a footer although it is out of scope, and a
forgotten opt-out on a future print page would add a footer unnoticed.
Trade-off: a future public page has to add the include itself.

### D2 — Logo-collapse script as a static file

The script moves from `base_logged_in.html:905-1006` to
`webclient/static/js/footer_logos.js`, loaded by `footer.html` after the
markup. The show and hide labels move from JavaScript strings to `data-`
attributes on the toggle, rendered with `{% trans %}` by the template.

Alternative: keep the script inline in `footer.html`. It would work, but keeps
template-rendered strings inside JavaScript. A static file matches the existing
`webclient/static/js/` scripts such as `maintenance_toggle.js` and is cached by
the browser.

### D3 — Year from Django's `now` tag

`footer.html` renders the year with `{% now "Y" %}`: the current year in the
active time zone at render time, with no context needed.

Alternative: a context value. Rejected because it adds code without adding
behaviour.

### D4 — Version read once from the environment, classified by a pure function

`settings/base.py` reads `APP_VERSION` from the `VERSION` environment variable,
stripped, defaulting to an empty string. It does not go through `get_secret`:
the image sets the value (`ENV VERSION`), it is not a secret, and the secrets
JSON does not carry it. `scripts/entrypoint.sh` starts uWSGI through `sudo`,
whose default `env_reset` drops the variable, so the script passes it on with
`--preserve-env=VERSION`; no other variable is passed.

A context processor in `core/context_processors.py`, registered in `TEMPLATES`,
exposes the version text and an optional link. A pure function decides the
link:

- `^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$` (the release tag pattern of
  `new-version.yml:55` without its `v`):
  `https://github.com/ARUP-CAS/aiscr-webamcr/releases/tag/v<version>`;
- a bare hexadecimal hash of 7 to 40 characters, or a version ending in
  `_<hash>` optionally followed by `_with_uncommitted`:
  `https://github.com/ARUP-CAS/aiscr-webamcr/commit/<hash>`;
- any other non-empty version: no link;
- an empty version: `footer.html` renders no Verze entry.

The reporter chose the commit link for non-release versions and the omitted
entry for an empty version.

Alternatives:

- A template tag reading the setting. It would also work without a request
  context, but every in-scope page has one, and the context processor follows
  `digi_links_from_settings`.
- Reading `/version.txt`. Rejected: it needs file parsing and does not exist
  outside containers.
- Taking the hash from the `git describe` part. Rejected: that part is absent
  on a tagged HEAD, whereas the hash after the last `_` is always the built
  commit.

### D5 — The image build stops rewriting templates

`Dockerfile:129-130` are removed, and the `RUN` instruction ends at the
`/version.txt` line (`:128`). `Dockerfile-DEV` has no rewrite and needs no
change.

### D6 — Translation keys reused

`footer.html` keeps the existing `templates.baseLogedIn.footer.*` keys. Because
an empty version omits the entry instead of rendering a placeholder, no new key
is needed and both catalogues stay unchanged.

### D7 — Public pages keep the footer at the bottom of the window

The rules that hold the logged-in footer at the bottom of a short page are in
`_app-sidebar.scss`, which `base.html` does not load for anonymous visitors.
The public layouts (`app-accounts`, `app-oznameni`) in `_app-layout.scss`
therefore share their own: the page wrapper is a column at least as high as the
window, and the content fills the free space. The height is `100dvh`, with
`100vh` for browsers without it, because on phones `100vh` includes the area
under the address bar and the footer would end below the visible window. This
replaces the
`calc(100vh - 7rem)` minimum height of the registration, activation and
password-reset content, which left no room for the footer in the window. On the
login page the background area fills the free space too.

Alternative: move the `_app-sidebar.scss` rules to a stylesheet every page
loads. Rejected: they also make `#app-wrapper` the scrolling element, which
would change scrolling on the login page.

## Risks / Trade-offs

- [The login and Oznámení layouts (`app-auth-v2`; `app-oznameni`,
  `_app-layout.scss:29-41`) were built without a footer, and the footer may sit
  awkwardly in them or the logo-collapse may measure their width wrongly;
  inferred, not verified] → visual check at narrow and wide widths in the
  tasks, with any SCSS adjustment limited to those layouts.
- [A dev deploy of a commit that was never pushed links to a commit GitHub does
  not have] → accepted; the version text still identifies the build.
- [The release pattern can drift from `new-version.yml:55`] → unit tests cover
  the tag forms that pattern admits, and a code comment next to the pattern
  names the workflow, so a change there is made in both places together.
- [Public pages now show the deployed version, and dev deploys the commit] →
  accepted by the reporter, who asked for a footer identical to the logged-in
  one; release versions are published on GitHub anyway.
- [A public page added later on `base.html` gets no footer] → accepted (D1).
- [Selenium tests that drive the login page may meet a longer page] → the
  Selenium suite runs on DEV, listed under Workflow follow-up in the tasks.

## Migration Plan

Deploy as usual; there is no data migration. Images built from this change
render year and version at runtime; older images keep their build-time values.
Rollback is a revert of the change, which restores the `sed` lines and the
inline footer.

## Open Questions

- Whether the login and Oznámení layouts need SCSS adjustments is settled by
  the visual check in the tasks. It changes neither the specs nor the approach.

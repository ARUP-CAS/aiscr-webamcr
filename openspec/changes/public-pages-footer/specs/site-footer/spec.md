# Spec Delta

## Purpose

Defines which pages of the AMČR web application show the site footer, what the
footer contains, and how its year and version are determined.

## ADDED Requirements

### Requirement: Public pages show the site footer

The login page, the registration, account-activation and password-reset pages,
and the public Oznámení pages SHALL show the site footer to anonymous visitors,
after the page content and without covering any of it.

#### Scenario: Anonymous visitor on the landing page

- **GIVEN** an anonymous visitor
- **WHEN** the visitor opens `/` and is redirected to the login page
- **THEN** the page shows the site footer

#### Scenario: Registration, activation and password-reset pages

- **GIVEN** an anonymous visitor
- **WHEN** the visitor opens the registration form, an account-activation page,
  or any page of the password-reset flow
- **THEN** the page shows the site footer

#### Scenario: Oznámení pages

- **GIVEN** an anonymous visitor
- **WHEN** the visitor opens the Oznámení form, its documentation step, or its
  confirmation page
- **THEN** the page shows the site footer

#### Scenario: Footer placement on narrow and wide screens

- **GIVEN** a public page that shows the site footer, on a narrow or a wide
  viewport
- **WHEN** the visitor scrolls to the end of the page
- **THEN** the footer follows the page content and covers none of it

#### Scenario: Oznámení page shorter than the window

- **GIVEN** an anonymous visitor on an Oznámení page whose content is shorter
  than the browser window
- **WHEN** the page renders
- **THEN** the footer ends at the bottom edge of the window, with free space
  between it and the page content

### Requirement: Logged-in pages show the site footer

Every page of the logged-in layout SHALL show the site footer.

#### Scenario: Logged-in homepage

- **GIVEN** a logged-in user
- **WHEN** the user opens `/`
- **THEN** the page shows the site footer

### Requirement: The site footer has the same content wherever it is shown

The site footer SHALL show the same entries in the same order on public and
logged-in pages: the partner logos, "© AIS CR" with the year, Kontakt,
Nápověda, Licence and, when a version is known, Verze. Its labels SHALL follow
the active language.

#### Scenario: Public and logged-in footer match

- **GIVEN** the same deployment, language and viewport width
- **WHEN** an anonymous visitor opens the login page and a logged-in user opens
  the homepage
- **THEN** both footers show the same entries in the same order

#### Scenario: Footer in English on a public page

- **GIVEN** an anonymous visitor who switched the login page to English
- **WHEN** the page renders
- **THEN** the footer labels are in English

### Requirement: Footer dialogs and logo collapsing work wherever the footer is shown

Activating Kontakt or Licence in the site footer SHALL open its dialog, and
partner logos that wrap onto more than one line SHALL collapse behind a control
that shows and hides them, on public pages as on logged-in pages.

#### Scenario: Kontakt dialog on the login page

- **GIVEN** an anonymous visitor on the login page
- **WHEN** the visitor activates Kontakt in the footer
- **THEN** the Kontakt dialog opens

#### Scenario: Licence dialog on an Oznámení page

- **GIVEN** an anonymous visitor on the Oznámení form
- **WHEN** the visitor activates Licence in the footer
- **THEN** the Licence dialog opens

#### Scenario: Wrapped logos on a narrow screen

- **GIVEN** a viewport narrow enough that the partner logos wrap onto more than
  one line
- **WHEN** an anonymous visitor opens the login page
- **THEN** the logos are collapsed behind a control that shows and hides them

### Requirement: The footer year is the current year

The year next to "© AIS CR" SHALL be the current year at the time the page is
rendered, in the application's time zone, in every environment.

#### Scenario: Image built in an earlier year

- **GIVEN** a deployment whose image was built in an earlier year
- **WHEN** a page with the footer is rendered
- **THEN** the footer shows the current year

#### Scenario: Development environment

- **GIVEN** a development deployment
- **WHEN** a page with the footer is rendered
- **THEN** the footer shows the current year and never the text "YYYY"

### Requirement: The footer version is the version of the running deployment

The footer SHALL show the version provided to the running application by its
deployment, and SHALL omit the Verze entry when no version is provided. It
SHALL never show a version fixed in a template.

#### Scenario: Version provided

- **GIVEN** a deployment whose version is `2.0.0-alpha.3`
- **WHEN** a page with the footer is rendered
- **THEN** the Verze entry shows `2.0.0-alpha.3`

#### Scenario: No version provided

- **GIVEN** a deployment that provides no version, or an empty one
- **WHEN** a page with the footer is rendered
- **THEN** the footer has no Verze entry and the text "1.0.0" does not appear
  in it

### Requirement: The footer version links to its source

When the version has the form of a release (`X.Y.Z` with an optional suffix),
the Verze entry SHALL link to the repository's GitHub release tag `v<version>`.
When the version is a commit hash, or ends in `_<commit hash>` optionally
followed by `_with_uncommitted`, it SHALL link to that commit of the
repository. Any other version SHALL be shown without a link.

#### Scenario: Release version

- **GIVEN** a deployment whose version is `2.0.0-alpha.3`
- **WHEN** a page with the footer is rendered
- **THEN** the Verze entry links to
  `https://github.com/ARUP-CAS/aiscr-webamcr/releases/tag/v2.0.0-alpha.3`

#### Scenario: Development deployment

- **GIVEN** a deployment whose version is
  `v2.0.0-alpha.3_41adfee5_with_uncommitted`
- **WHEN** a page with the footer is rendered
- **THEN** the Verze entry shows that value and links to
  `https://github.com/ARUP-CAS/aiscr-webamcr/commit/41adfee5`

#### Scenario: Local build

- **GIVEN** a deployment whose version is `41adfee5`
- **WHEN** a page with the footer is rendered
- **THEN** the Verze entry links to
  `https://github.com/ARUP-CAS/aiscr-webamcr/commit/41adfee5`

#### Scenario: Version of another form

- **GIVEN** a deployment whose version is `local_build`
- **WHEN** a page with the footer is rendered
- **THEN** the Verze entry shows `local_build` without a link

### Requirement: Record print views stay without the site footer

The record print views (výpis) SHALL NOT show the site footer.

#### Scenario: Výpis of a record

- **GIVEN** a logged-in user
- **WHEN** the user opens the výpis of a record or a list of výpisy
- **THEN** the page shows no site footer

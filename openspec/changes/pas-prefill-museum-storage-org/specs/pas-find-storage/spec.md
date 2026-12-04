# Spec Delta

## Purpose

Defines how the PAS find forms offer and set the organisation where a find
(samostatný nález) is permanently stored, shown to users as "Předáno organizaci".

## ADDED Requirements

### Requirement: Museum project organisation prefills an empty storage organisation

When the "Potvrdit" or "Uložení" form of a PAS find opens and the find has no
stored storage organisation, the system SHALL show the organisation of the
find's project as the field's initial value if that organisation's type is
museum. Otherwise the field SHALL show the stored value, or stay empty when
there is none.

#### Scenario: Confirmation form for a find of a museum project

- **GIVEN** a find in state SN2 with no storage organisation, whose project
  organisation is of type museum
- **WHEN** a user opens the "Potvrdit" form
- **THEN** the storage organisation field shows the project organisation

#### Scenario: Storage form for a find of a museum project

- **GIVEN** a find with no storage organisation, whose project organisation is
  of type museum
- **WHEN** a user opens the "Uložení" form
- **THEN** the storage organisation field shows the project organisation

#### Scenario: Project organisation of another type

- **GIVEN** a find with no storage organisation, whose project organisation is
  not of type museum
- **WHEN** a user opens the "Potvrdit" or "Uložení" form
- **THEN** the storage organisation field is empty

#### Scenario: Project without an organisation

- **GIVEN** a find with no storage organisation, whose project has no
  organisation
- **WHEN** a user opens the "Potvrdit" or "Uložení" form
- **THEN** the storage organisation field is empty

#### Scenario: Storage organisation already set

- **GIVEN** a find whose storage organisation is set, including one different
  from its museum project organisation
- **WHEN** a user opens the "Potvrdit" or "Uložení" form
- **THEN** the storage organisation field shows the stored organisation

### Requirement: Prefilled storage organisation carries a notice

When the system prefills the storage organisation, it SHALL display a notice
next to the field stating that the value was prefilled from the project's
organisation. It SHALL NOT display the notice when the field shows a stored
value or is empty.

#### Scenario: Notice on prefill

- **GIVEN** a find whose storage organisation is prefilled from its museum
  project organisation
- **WHEN** the "Potvrdit" or "Uložení" form is displayed
- **THEN** the notice is shown next to the storage organisation field

#### Scenario: No notice without prefill

- **GIVEN** a find whose storage organisation is stored, or whose project
  organisation is missing or not of type museum
- **WHEN** the "Potvrdit" or "Uložení" form is displayed
- **THEN** no prefill notice is shown

### Requirement: Prefill alone stores nothing

A prefilled storage organisation SHALL NOT change the stored record until the
user submits the form. On submission the system SHALL store the organisation
the field holds at that moment.

#### Scenario: Form closed without submitting

- **GIVEN** a find whose storage organisation was prefilled in an opened form
- **WHEN** the user closes the form without submitting it
- **THEN** the find's stored storage organisation stays empty
- **AND** the read-only storage section of the find's detail page shows no
  storage organisation

#### Scenario: Prefilled value submitted

- **GIVEN** a find whose storage organisation was prefilled in an opened form
- **WHEN** the user submits the form without changing the field
- **THEN** the project organisation is stored as the find's storage
  organisation

#### Scenario: Prefilled value replaced

- **GIVEN** a find whose storage organisation was prefilled in an opened form
- **WHEN** the user selects another organisation and submits the form
- **THEN** the selected organisation is stored as the find's storage
  organisation

### Requirement: Prefill depends only on the find

Whether the storage organisation is prefilled SHALL depend only on the find's
stored storage organisation and its project's organisation. The role and
organisation of the user opening the form SHALL NOT affect it.

#### Scenario: Different users, same find

- **GIVEN** a find in state SN2 with no storage organisation, whose project
  organisation is of type museum
- **WHEN** an archaeologist of that museum and an archivist each open the
  "Uložení" form for it
- **THEN** both see the storage organisation prefilled with the project
  organisation

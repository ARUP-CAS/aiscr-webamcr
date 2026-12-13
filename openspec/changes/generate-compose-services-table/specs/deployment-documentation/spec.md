# Deployment documentation

## Purpose

Keep the deployment documentation's account of which services each deployment
mode runs, and how that mode obtains their images, consistent with the compose
files that define them.

## ADDED Requirements

### Requirement: Services are listed from the compose files

The deployment documentation SHALL list services only in a table generated from
the compose files. The table SHALL have one row per service defined by any of
`docker-compose.yml`, `docker-compose-proxy.yml`, `git_docker-compose.yml`,
`git_docker-compose-proxy.yml` and `docker-compose-dev-local-db.yml`, and one
column per deployment mode those files define.

#### Scenario: A service defined in a compose file appears in the table

- **GIVEN** `docker-compose.yml` defines `cadvisor`
- **WHEN** the documentation generator runs
- **THEN** the generated table has a `cadvisor` row

#### Scenario: A service no file defines is absent

- **GIVEN** no listed compose file defines `pgadmin`
- **WHEN** the documentation generator runs
- **THEN** the generated table has no `pgadmin` row

#### Scenario: Deployment modes are columns

- **WHEN** the documentation generator runs
- **THEN** the table has one column for `docker-compose.yml` with
  `docker-compose-proxy.yml`, one for `git_docker-compose.yml` with
  `git_docker-compose-proxy.yml`, and one for `docker-compose-dev-local-db.yml`

### Requirement: Each cell states how the mode obtains the service

Each cell SHALL state whether the deployment mode builds the service locally,
pulls an image, or does not define it. A locally built service SHALL name the
Dockerfile used. A service with both a build and an image reference SHALL be
shown as built.

#### Scenario: Pulled image

- **GIVEN** `docker-compose.yml` defines `web` with `image: ${amcr_image}`
- **WHEN** the documentation generator runs
- **THEN** the `web` cell of that mode states a pulled image `${amcr_image}`

#### Scenario: Local build names its Dockerfile

- **GIVEN** `git_docker-compose.yml` builds `celery_worker` with
  `dockerfile: Dockerfile-DEV`
- **WHEN** the documentation generator runs
- **THEN** the `celery_worker` cell of that mode states a local build from
  `Dockerfile-DEV`

#### Scenario: Build without an explicit Dockerfile

- **GIVEN** `git_docker-compose-proxy.yml` builds `proxy` from context `./proxy`
  without naming a Dockerfile
- **WHEN** the documentation generator runs
- **THEN** the `proxy` cell of that mode states a local build from
  `proxy/Dockerfile`

#### Scenario: Build and image together

- **GIVEN** `git_docker-compose.yml` defines `redis` with `build: ./redis` and
  `image: redis:8.10.3`
- **WHEN** the documentation generator runs
- **THEN** the `redis` cell of that mode states a local build from
  `redis/Dockerfile`

#### Scenario: Service not defined by a mode

- **GIVEN** `git_docker-compose.yml` and `git_docker-compose-proxy.yml` do not
  define `sidecar`
- **WHEN** the documentation generator runs
- **THEN** the `sidecar` cell of that mode states that the mode does not run it

### Requirement: Every listed service has one description

Every service row SHALL carry the Czech description recorded for that service
name in the service description metadata. The generator SHALL fail with a
non-zero exit, naming each service concerned and leaving the documentation
unchanged, when a defined service has no description or a description names no
defined service.

#### Scenario: Service without a description

- **GIVEN** a compose file defines a service with no description in the
  metadata
- **WHEN** the documentation generator runs
- **THEN** it exits non-zero, names that service, and does not rewrite the
  table

#### Scenario: Description for a removed service

- **GIVEN** the metadata describes a service that no listed compose file
  defines
- **WHEN** the documentation generator runs
- **THEN** it exits non-zero, names that service, and does not rewrite the
  table

### Requirement: Hand-written text does not restate the service listing

The deployment documentation's hand-written text SHALL NOT enumerate the
services of a compose file or state that two compose files define the same
services; it SHALL refer to the generated table instead.

#### Scenario: Comparative sentence replaced

- **WHEN** a reader looks up which services `./git_docker-compose.yml` runs
- **THEN** the page answers through the generated table, not through a sentence
  comparing it with `./docker-compose.yml`

#### Scenario: Development section refers to the table

- **WHEN** a reader looks up which services the development deployment runs
- **THEN** the development section refers to the generated table instead of
  listing services

### Requirement: Stale tables are visible in CI

The documentation generator run by the `generate-module-docs` pre-commit hook
SHALL regenerate the services table, so a compose change committed without the
regenerated table appears as a modified file and a failing hook.

#### Scenario: Compose change without regeneration

- **GIVEN** a commit adds a described service to `docker-compose.yml` but does
  not regenerate the documentation
- **WHEN** the pre-commit check runs in CI
- **THEN** the `generate-module-docs` hook rewrites the table and the check
  reports the modified page

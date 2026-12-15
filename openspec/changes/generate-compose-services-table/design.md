# Design

## Context

See `proposal.md` (Why) for the drift this change removes and
`specs/deployment-documentation/spec.md` for the required behaviour.

`docs/generate_module_docs.py` already keeps several pages in step with their
sources and already rewrites marked blocks inside hand-written pages
(`docs/source/12_zavislosti/javascript_knihovny.rst:4`,
`docs/source/12_zavislosti/github_actions.rst:20`) through
`insert_generated_block`. Its Docker image page reads compose files with a
line regex for `image:` only (`DockerImageScanner`, which globs
`docker-compose*.yml` and so never sees the `git_*` files). The
`generate-module-docs` pre-commit hook runs the full generator on every commit
(`.pre-commit-config.yaml:52`) with `pyyaml` installed.

The deployment scripts always combine the files of a mode:
`scripts/prod_deploy.sh:202-203` uses `docker-compose.yml` with
`docker-compose-proxy.yml`, `scripts/git_prod_deploy.sh:130-131,189` uses
`git_docker-compose.yml` with `git_docker-compose-proxy.yml`, and
`scripts/dev_deploy.sh:149` uses `docker-compose-dev-local-db.yml` alone.

All files in this change are created and edited locally in this repository;
none is expected from aiscr-management hub sync.

## Goals / Non-Goals

**Goals:**

- One generated table answers, for each deployment mode the page describes,
  which services run and whether each is pulled or built.
- Any compose change that adds, removes or re-sources a service either
  regenerates the table or fails the hook in CI.

**Non-Goals:**

- `docker-compose-test.yml` and `docker-compose-dev-local-db-all-containers.yml`,
  which the page does not describe.
- Image versions: the table names images without tag or digest;
  `docs/source/12_zavislosti/docker_images.rst` remains the version inventory.
- Ports, secrets, networks and the prose describing them, including the
  `git_docker-compose.override.yml` description, which is accurate.
- Any change to compose files or deployment scripts.

## Decisions

### D1: One table, one column per deployment mode

This answers the issue's question of one table versus a separate one for the
development section. The table sits in the section *Manuální nasazení pomocí
docker-compose souborů* under a reference label; the development section and
the file descriptions refer to it. Its three mode columns name their files in
the header: `docker-compose.yml` + `docker-compose-proxy.yml`,
`git_docker-compose.yml` + `git_docker-compose-proxy.yml`, and
`docker-compose-dev-local-db.yml`.

Alternatives: one column per file (five columns, two of them holding only
`proxy`, and a reader must combine pairs the scripts always combine); a
separate development table (two blocks and two markers for one concept, and
the cross-mode comparison the issue is about is lost).

If both files of one mode define the same service, the generator fails and
names it: the cell would be ambiguous. No mode does so today.

### D2: Descriptions live in `docs/compose_services_meta.yaml`, keyed by service

This answers the issue's question about where the descriptions live.

Alternatives: a new section of `docs/docker_images_meta.yaml` (that file is
keyed by image, its header defines it as image metadata, and `web`,
`celery_worker` and `celery_beat` share `${amcr_image}`, so the two key spaces
would sit in one file with two contracts); `x-` extension fields in the compose
files (documentation text inside files Docker parses on the servers).

The file maps each service name to its Czech description, with a header
comment in the style of `docs/docker_images_meta.yaml` explaining that it is
maintained by hand and why the generator fails on gaps.

### D3: Parse compose files structurally

The step loads each of the five files with `yaml.safe_load` and reads
`services`. A cell is derived per service and mode:

- `build` present (string or mapping): a local build from
  `<context>/<dockerfile>`, with `dockerfile` defaulting to `Dockerfile` and a
  `.` context omitted, so `Dockerfile-DEV`, `redis/Dockerfile` and
  `proxy/Dockerfile` read naturally. `build` wins over `image`, because Compose
  builds and tags the result.
- otherwise `image`: a pulled image, shown without tag and digest by reusing
  the existing base-name helper, so Dependabot bumps do not rewrite this page.
- otherwise: not run by that mode.

Alternative: extend `DockerImageScanner`'s line regex (it cannot read `build`
mappings or tell services apart, and widening its glob would change what the
Docker image page reports).

### D4: Failures follow the image-metadata precedent

The step checks before writing: every defined service has a description, every
description names a defined service, no service is defined twice within one
mode, and the marker pair exists in `nasazovani.rst`. On any failure it prints
each offending name, sets `changes_detected` and returns without writing, as
`generate_docker_images_rst` does for missing image metadata. `main()` then
exits 1.

Missing markers fail instead of using `insert_generated_block`'s fallback,
which would prepend the table above the page title.

### D5: Full runs only

The step runs in the full generator run with the other non-dependency pages,
not under `--dependency-docs-only`, which is scoped to
`docs/source/12_zavislosti/`. CI's pre-commit job still reaches it: it runs the
`generate-module-docs` hook after the dependency refresh.

### D6: Row order follows the compose files

Rows appear in order of first definition, scanning modes in column order and
each file top to bottom, so the production services lead and the
development-only `livereload` and `db` follow. Alphabetical order would split
related services; ordering by the metadata file would add a second ordering
rule to maintain.

### D7: Tests

`scripts/test_generate_compose_services.py`, a `unittest` module in the style
of `scripts/test_generate_docker_images.py`, builds compose and metadata
fixtures in a temporary directory. It covers the scenarios of each spec
requirement, and CI picks it up through `test_generate_*.py` discovery
(`.github/workflows/pre_commit.yml:174`).

## Risks / Trade-offs

- [Exit code 1 also means "files changed"] → The step prints the service names
  before the generic message, as the image-metadata check does.
- [A reader needs image versions] → The table header links to the Docker image
  page.
- [Wide table in narrow layouts] → Three short mode columns, with the
  description column taking the remaining width, keep it readable.
- [A future deployment mode with its own files] → It needs a column, a
  documented file pair and a test; the generator lists modes explicitly rather
  than globbing, so a new file cannot silently join the wrong mode.

## Migration Plan

Documentation and tooling only; nothing is deployed. The first run replaces the
hand-written lists with the generated block. Rollback is reverting the commit.
No operation in this change needs approval beyond the ordinary commit and pull
request review.

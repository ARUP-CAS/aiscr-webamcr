# Proposal

Source: [ARUP-CAS/aiscr-webamcr#4334](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4334).

## Why

The service lists in `docs/source/02_instalace_nasazeni/nasazovani.rst` are
hand-written and no script generates them, so they no longer match the compose
files they describe. Verified on `test` at `83dbd6d57` (2026-12-09), each claim
read in the repository:

- The `./docker-compose.yml` list (`nasazovani.rst:230-242`) omits
  `redis-exporter`, `celery_exporter`, `cadvisor` and `postgresql_exporter`
  (`docker-compose.yml:69`, `:143`, `:262`, `:280`).
- `nasazovani.rst:248` says `git_docker-compose.yml` has the same services as
  `docker-compose.yml` and builds only `web` locally, "instead of pulling from
  docker-hub". The file adds `db`, lacks `sidecar`, `cadvisor` and
  `postgresql_exporter`, and also builds `redis`, `celery_worker` and
  `celery_beat` locally, the last two from `Dockerfile-DEV`. The default
  registry is GitHub Container Registry (`nasazovani.rst:230`).
- The development section (`nasazovani.rst:210-214`) lists `pgadmin`, which
  `docker-compose-dev-local-db.yml` (used by `scripts/dev_deploy.sh:149`) does
  not define.

The lists drifted twice in unrelated changes: `pgadmin` left the development
compose file in `0ebbf5c3f`
([ARUP-CAS/aiscr-webamcr#979](https://github.com/ARUP-CAS/aiscr-webamcr/pull/979))
and the four monitoring services entered `docker-compose.yml` in `479fb793b`
([ARUP-CAS/aiscr-webamcr#3119](https://github.com/ARUP-CAS/aiscr-webamcr/pull/3119)),
both without a documentation change. A hand correction would drift again the
same way, so the issue decided to generate the listing from the compose files.

The original `memcached` finding is already resolved by `dd94501f5`
([ARUP-CAS/aiscr-webamcr#4420](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4420)).

## What Changes

- `docs/generate_module_docs.py` renders one comparison table of services into
  a marked block of `nasazovani.rst`. Rows are services; columns are the
  deployment modes the page describes, each backed by its compose files:
  `docker-compose.yml` with `docker-compose-proxy.yml`,
  `git_docker-compose.yml` with `git_docker-compose-proxy.yml`, and
  `docker-compose-dev-local-db.yml`. A cell states whether the mode pulls an
  image, builds one locally (with the Dockerfile), or does not define the
  service.
- A new hand-maintained metadata file holds a Czech description per service
  name. The generator fails, naming the service, when a compose file defines a
  service without a description or a description names no defined service,
  and it leaves the page unchanged.
- The hand-written service lists and the comparative sentences in both page
  sections are replaced by the generated table or a reference to it.
- The existing `generate-module-docs` pre-commit hook runs the new step, so a
  compose change without a regenerated table shows up as a file change in CI.
- Unit tests cover the table and the failure cases. `CONTRIBUTING.md` names the
  new output.

The change affects neither application behaviour nor governance: it changes
documentation tooling and the deployment documentation only. No
aiscr-management hub baseline or sync path supplies any file it touches.

## Capabilities

### New Capabilities

- `deployment-documentation`: the deployment documentation's account of which
  services each deployment mode runs and how it obtains their images, kept
  consistent with the compose files.

### Modified Capabilities

None.

## Impact

- `docs/generate_module_docs.py`: new generation step for the services table.
- New `docs/compose_services_meta.yaml`: service descriptions.
- `docs/source/02_instalace_nasazeni/nasazovani.rst`: generated block replaces
  the hand-written lists and comparative sentences.
- New `scripts/test_generate_compose_services.py`, run by the existing CI step
  in `.github/workflows/pre_commit.yml:174`.
- `CONTRIBUTING.md`: the generated-documentation table names the new output.
- Generated documentation of the generator script, refreshed by the generator
  itself.
- Compose files, deployment scripts and the running application are not
  changed.

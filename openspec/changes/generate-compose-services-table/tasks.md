# Tasks

Source: [ARUP-CAS/aiscr-webamcr#4334](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4334).
Line references are to `83dbd6d57`. No aiscr-management hub asset or
configuration sync is involved; any future sync needs a reviewed dry run first.

## 1. Generation step

- [ ] 1.1 In `docs/generate_module_docs.py`, declare the three deployment modes and their compose files (design D1), load each file with `yaml.safe_load` and derive one cell per service and mode (D3): local build from `<context>/<dockerfile>` with `Dockerfile` as default and `.` omitted, `build` winning over `image`, pulled image shown without tag and digest, or not run. Verify with a new `scripts/test_generate_compose_services.py` covering `${amcr_image}`, a digest-pinned image, `dockerfile: Dockerfile-DEV`, a context without a Dockerfile (`proxy/Dockerfile`), `build: ./redis` with `image:` (`redis/Dockerfile`) and an undefined service.
- [ ] 1.2 Assemble rows in order of first definition across modes (D6) and render an RST `list-table` with a service column, a description column and one column per mode naming its files, linked to the Docker image page, between `.. BEGIN GENERATED COMPOSE SERVICES` and `.. END GENERATED COMPOSE SERVICES`. Verify with tests that the rows are exactly the union of fixture services in the expected order and that the header names every mode's files.
- [ ] 1.3 Check before writing (D4): a service without a description, a description naming no defined service, a service defined twice within one mode, and a missing marker pair each print the names concerned, set `changes_detected` and leave the page unwritten. Verify with one test per case that the fixture page is byte-identical afterwards and the output names the service or marker.
- [ ] 1.4 Call the step from the full run in `main()` but not from `generate_dependency_docs()` (D5), and update the module docstring and usage text. Verify with tests that `--dependency-docs-only` does not call the step and that a full run with a stale fixture block rewrites it and leaves `changes_detected` set.

## 2. Service descriptions and the deployment page

- [ ] 2.1 Create `docs/compose_services_meta.yaml` (D2) with a header comment in the style of `docs/docker_images_meta.yaml` and a Czech description for every service the five compose files define. Verify that a full `python docs/generate_module_docs.py` run reports no missing or orphan service.
- [ ] 2.2 In `docs/source/02_instalace_nasazeni/nasazovani.rst`, add a reference label and the marker pair in the section *Manuální nasazení pomocí docker-compose souborů*. Replace the `./docker-compose.yml` bullet list (`:232-242`), the comparative wording of the `./git_docker-compose.yml` and `./git_docker-compose-proxy.yml` lines (`:248-249`) and the development list (`:210-214`) with references to the table. Keep the image-variable, port, `proxy_image` and override prose. Run the full generator and verify that the block has rows for `redis-exporter`, `celery_exporter`, `cadvisor` and `postgresql_exporter`, no `pgadmin` row, and `Dockerfile-DEV` in the `git_docker-compose.yml` cells of `celery_worker` and `celery_beat`.
- [ ] 2.3 Build the documentation (`cd docs && make html`) and verify that no warning names `nasazovani.rst` and that the table and its references render; if autodoc imports fail on the workstation, record that and confirm the page's own output.
- [ ] 2.4 In `CONTRIBUTING.md`, add the services table and `docs/compose_services_meta.yaml` to the generated-documentation row for `docs/generate_module_docs.py` (`:293`) and to the instruction to regenerate after compose changes (`:301`). Verify the row and instruction name the new output and metadata file.

## 3. Integration and close-out

- [ ] 3.1 With a clean tree, verify that `pre-commit run generate-module-docs --all-files` passes unchanged; then edit one generated table row by hand, run the hook again, and verify that it restores the row and exits non-zero; revert the edit.
- [ ] 3.2 Run `python -m unittest discover -s scripts -p 'test_generate_*.py' -v` and `pre-commit run --all-files`; verify both are green on the final tree.
- [ ] 3.3 Run `npm run openspec:validate` after the last artifact edit; verify it passes.
- [ ] 3.4 Write the usage-log entry for this change set under `.agents/reports/usage/` with the fields `aiscr-usage-logging` requires; verify the labels are present.

## Workflow follow-up

- Record the change slug `generate-compose-services-table` on [ARUP-CAS/aiscr-webamcr#4334](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4334).
- Archive the change after the pull request is merged into `test`.

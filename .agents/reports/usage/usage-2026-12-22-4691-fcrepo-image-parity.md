# Usage: 4691-fcrepo-image-parity

Entry for the change set on `agents/claude/4691-fcrepo-image-parity` that resolves [ARUP-CAS/aiscr-webamcr#4691](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4691).

- **When:** 2026-12-22 to 2026-12-23.
- **Agent / runtime:** Claude Code (cloud session).
- **Model / backend:** `claude-opus-5-6`.
- **What:** The locally built `fcrepo` and `redis` services no longer carry the name of the official image they are based on, so Compose builds them instead of pulling the official image. The container image parity hook reports a built service named after a base image from a local Dockerfile; this replaces the compose-to-Dockerfile tag mapping. The documentation generator reads the redis and fcrepo versions from their Dockerfiles.
- **Impacted:** `docker-compose-dev-local-db-all-containers.yml`; `docker-compose-dev-local-db.yml`; `git_docker-compose.yml`; `scripts/check_container_image_reference_parity.py`; `scripts/test_check_container_image_reference_parity.py`; `docs/generate_module_docs.py`; `docs/docker_images_meta.yaml`; `scripts/test_generate_docker_images.py`; `CONTRIBUTING.md`; generated pages under `docs/source/`; this entry.
- **Corrections:** The first version only enforced equal tags. A review comment on [ARUP-CAS/aiscr-webamcr#4692](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4692#issuecomment-7992618839) showed that equal names are the defect, and the maintainer asked to rework the issue and the pull request. The [follow-up review](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4692#pullrequestreview-6486867299) added three Low findings, all fixed: the collision check covers `git_docker-compose-proxy.yml`, the `redis` description matches its new role, and the generator reads `FROM` lines by the same rules as the hook.
- **Close-out:** The hook and generator tests and pre-commit pass on the changed files. In Docker, `redis` and `fcrepo` were built on first `up`; `fcrepo` was built without its `apt-get` steps, which had no network access. The containers were not run.

# Usage: parse compose image references as YAML in the module docs generator

- **When:** 2026-12-15
- **Agent / runtime:** Claude Code (VS Code extension)
- **Model / backend:** `claude-opus-5-5`
- **What:** The `generate-module-docs` pre-commit hook failed on every commit with an empty missing image (`- `) after the dependency bot (#4659) wrapped long `image:` values in `docker-compose-dev-local-db-all-containers.yml` onto a continuation line. `DockerImageScanner._compose_images` read compose files line by line with a regex and took the blank remainder of `image: ` as the image name. It now loads each compose file with `yaml.safe_load` and reads `services.*.image`, skipping `${...}` variables, `docker.io/library/test_*` images, services without an image, and files that fail to load (with a warning). The regenerated `docker_images.rst` now shows the redis 8.12.0 the bot had already bumped.
- **Impacted:** `docs/generate_module_docs.py`, generated `docs/source/03_vyvoj/dokumentacni_skripty/generate_module_docs.rst` and `docs/source/12_zavislosti/docker_images.rst`, this entry; new branch `bugfix/docs-compose-image-parser` from `origin/test` (no upstream); no kind C path.
- **Verification:** `pre-commit run generate-module-docs --all-files` passed on the second run (the first regenerated the two RST files). `pre-commit run --files` on the three changed files passed (isort, black, flake8, image parity, docstring reminder, both doc generators).
- **Close-out:** Committed on `bugfix/docs-compose-image-parser` on the maintainer's order; not pushed.

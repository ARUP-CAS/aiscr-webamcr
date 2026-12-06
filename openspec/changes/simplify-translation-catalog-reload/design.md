# Design

## Context

This plan follows the [proposal](proposal.md) and records decisions for [ARUP-CAS/aiscr-webamcr#4613](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4613). The current code checks `django.mo` metadata before eligible web requests and Celery tasks. The issue's local two-process probe reproduced one limitation of an import callback. Reloading in the importing process left the other process on the old catalog until its own task hook ran. Request latency was outside that probe.

The production and test Compose definitions mount the catalog volume in both web and Celery services. `scripts/entrypoint.sh` publishes Czech and English catalogs before starting uWSGI. Rosetta imports through `import_translation_catalog`, while editing delegates to django-rosetta. In pinned django-rosetta 0.10.4, `post_save` is emitted after the optional `.mo` compilation. The save response alone cannot establish that compilation succeeded. [django-rosetta save path](https://github.com/mbi/django-rosetta/blob/2b242504d7a99d3170c7fb0eebdd17374b20d7eb/rosetta/views.py#L393-L426)

## Goals and Boundaries

Use the shared catalog volume to let each running process identify a completed publication and reload at its normal execution boundary. Keep import preparation, backups, and the per-file replacement contract as defined in the current operator workflow. For direct binary catalog replacement, the supported recovery procedure is to preserve any intended translation in the repository source and redeploy AMČR.

The runtime changes, tests, and operator documentation belong in this repository. Where changed Python docstrings feed Sphinx module pages, regenerate those pages with the repository generator.

## Decisions

### Publish a revision on the shared volume

Use a small record on the shared runtime locale volume containing a fresh revision value for each completed publication. Stage the record beside its destination and replace it atomically. Each writer can publish a unique value independently. A reader that missed intermediate revisions can load the latest available catalog set. Use the existing locale paths to locate the record and verify write access from Rosetta and startup in the supported deployment layout.

Publish only after a successful import and after Rosetta successfully saves and compiles a writable runtime catalog. Use the actual Rosetta save-success boundary and the target already resolved by the view, since the upstream signal carries the language and request. The entrypoint should publish once after the whole language loop finishes. Keep the revision format and publication semantics consistent across the three writers.

An import-local reload leaves other processes stale, as demonstrated in the issue. Restarting uWSGI workers would change the live editing behavior and would still leave Celery to update separately. The shared revision travels over a volume the consumers already read. A filesystem watcher or Redis subscription would introduce a background consumer and recovery for missed events.

### Check at the existing request and task boundaries

Keep the web boundary immediately before locale activation and reuse the Celery `task_prerun` boundary. Reduce the middleware's responsibility to triggering the throttled revision check. The normal interval remains `TRANSLATION_CATALOG_CHECK_INTERVAL` with its existing default of 60 seconds and its `0` and `None` behavior. Between eligible checks, the process reuses its local state. At an eligible check, inspect the metadata of the one publication record. Read its revision on a change or an eligible retry. With an unchanged adopted revision, this means one metadata lookup and no catalog I/O.

The expected visibility is the next eligible request or task for each process, so an idle process waits for work. Keep the earlier locale activation order so a request that selects English still obtains English when adoption happens. This answers the review question about removing middleware by preserving the boundary where web translations can be refreshed and making its unchanged path cheaper.

### Reuse the current load and recovery path

For a new or retryable revision, reuse the existing catalog construction, stability checks, and cache restoration. Check the revision again around loading so a newer publication can be picked up on a subsequent eligible operation. Record a revision as adopted only after loading succeeds. Preserve the existing five-minute cooldown for retrying the same failed revision and the quieter repeated-failure behavior. A subsequent published revision is eligible at the normal check interval.

When a legacy volume has no publication record yet, preserve normal initial translation loading and wait for a supported writer to publish one. Once a process has adopted a revision, a missing or unreadable record is a check failure and the already-loaded translations stay available. Regular checks of `.mo` metadata are reserved for adoption attempts.

## Publication Failures and Concurrent Writes

Catalogs and the publication record are separate file operations. A writer can fail after changing files and before announcing the revision. Report that failure at the writer and document how to retry the supported publication or redeploy. Already-loaded processes can keep the earlier translation until a publication succeeds.

Concurrent catalog writes can change the files while a consumer is loading. Keep the existing stability checks on adoption and keep the last valid translations when a load fails. A publication record limits when a process inspects the catalogs. The catalog files still follow the existing per-file publication rules.

## Rollout and Rollback

Use the full stack release procedure for the initial rollout so the web writer and Celery consumers both get the new code. The current `scripts/prod_deploy.sh -u` path updates web and proxy only. Verify that startup creates the record on the shared volume after publishing both languages and that a compatible worker which has already loaded translations adopts the new version without another restart. Check record ownership in the actual container layout. For rollback, redeploy the previous web and Celery versions together so workers use the catalog discovery behavior supported by the deployed publisher.

Implementation and any live deployment require separate approval. This change plan and the initial validation are local to the repository.

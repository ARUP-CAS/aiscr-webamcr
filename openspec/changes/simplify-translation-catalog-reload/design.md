# Design

## Context

This plan follows the [proposal](proposal.md) and records decisions for [ARUP-CAS/aiscr-webamcr#4613](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4613). The first implementation reads the publication record before loading catalogs. Ordinary HTTP requests still enter middleware and take a lock, read the clock, and check the interval. The tests established reduced filesystem work and successful adoption across processes. The original review asked whether the middleware could be removed. [ARUP-CAS/aiscr-webamcr#4543](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4543#discussion_r4816047870)

The production and test Compose definitions mount the catalog volume in both web and Celery services. `scripts/entrypoint.sh` publishes Czech and English catalogs before starting uWSGI. Rosetta imports through `import_translation_catalog`, while editing delegates to django-rosetta. In pinned django-rosetta 0.10.4, `post_save` is emitted after the optional `.mo` compilation. The save response alone cannot establish that compilation succeeded. [django-rosetta save path](https://github.com/mbi/django-rosetta/blob/2b242504d7a99d3170c7fb0eebdd17374b20d7eb/rosetta/views.py#L393-L426)

## Goals and Boundaries

Use the shared catalog volume so web workers can adopt a completed publication through their worker lifecycle and Celery can adopt it at task start. Ordinary HTTP requests render using the worker's loaded catalogs. Keep import preparation, backups, and the per-file replacement contract as defined in the current operator workflow. For direct binary catalog replacement, the supported recovery procedure is to preserve any intended translation in the repository source and redeploy AMČR.

The runtime changes, tests, and operator documentation belong in this repository. Where changed Python docstrings feed Sphinx module pages, regenerate those pages with the repository generator.

## Decisions

### Publish a revision on the shared volume

Use a small record on the shared runtime locale volume containing a fresh revision value for each completed publication. Stage the record beside its destination and replace it atomically. Each writer can publish a unique value independently. A reader that missed intermediate revisions can load the latest available catalog set. Use the existing locale paths to locate the record and verify write access from Rosetta and startup in the supported deployment layout.

Publish only after a successful import and after Rosetta successfully saves and compiles a writable runtime catalog. Use the actual Rosetta save-success boundary and the target already resolved by the view, since the upstream signal carries the language and request. The entrypoint should publish once after the whole language loop finishes. Keep the revision format and publication semantics consistent across the three writers.

An import-local reload leaves other processes stale, as demonstrated in the issue. Restarting uWSGI workers would discard the running workers' translation state. Use the shared revision to announce completion across processes.

### Notify web workers from uWSGI

Register the catalog signal before uWSGI forks its web workers. Let each master watch the directory containing the revision record, so replacing the record atomically keeps generating filesystem events. Have the master route the signal to every worker. On a signal, the worker examines the current published revision and adopts it at its worker boundary. A temporary-file event with the previous revision must leave the following publication eligible for immediate adoption. On worker startup, check the current revision so a worker forked after a publication can refresh inherited catalogs before serving requests. [uWSGI 2.0.31 filesystem monitoring](https://github.com/unbit/uwsgi/blob/2.0.31/core/fsmon.c#L76-L108) · [Signal routing](https://github.com/unbit/uwsgi/blob/2.0.31/core/signal.c#L316-L335)

Register a slow uWSGI timer to reconcile the revision in every worker outside HTTP requests. It covers a missed filesystem event and drives later attempts after a failed adoption. Use the configured positive `TRANSLATION_CATALOG_CHECK_INTERVAL` for reconciliation, with a default of 60 seconds. With `0`, handle publication signals promptly and use the default timer for recovery. With `None`, disable automatic adoption. Web publication signals can pick up a fresh revision without waiting for the timer. Verify the watcher, signal routing, and timer on pinned uWSGI with `enable-threads = false` and the shared-volume layout. [uWSGI timers](https://uwsgi-docs.readthedocs.io/en/latest/Signals.html#timers)

Remove `TranslationCatalogReloadMiddleware` from the web request chain. A request activates its selected language and uses the catalogs already loaded by its worker. Startup and signal registration belong to the uWSGI lifecycle so management commands and Celery can continue importing the application independently.

### Adopt in Celery before work starts

Celery checks the publication record through `task_prerun` at its configured interval. Its `0` setting checks before each task. The next eligible task uses the latest valid published catalogs. The notification footer continues to render using its selected languages.

### Reuse the current load and recovery path

For a new or retryable revision, reuse the existing catalog construction, stability checks, and cache restoration. Check the revision again around loading so a newer publication can be picked up on a subsequent event or reconciliation. Record a revision as adopted only after loading succeeds. Preserve the five-minute cooldown and quiet repeated attempts for the same failed revision. A fresh revision is eligible on a web publication signal or the next eligible Celery task.

When a legacy volume has no publication record yet, preserve normal initial translation loading and wait for a supported writer to publish one. Once a process has adopted a revision, a missing or unreadable record is a check failure and the already-loaded translations stay available. Regular checks of `.mo` metadata are reserved for adoption attempts.

## Publication Failures and Concurrent Writes

Catalogs and the publication record are separate file operations. A writer can fail after changing files and before announcing the revision. Report that failure at the writer and document how to retry the supported publication or redeploy. Already-loaded processes can keep the earlier translation until a publication succeeds.

Concurrent catalog writes can change the files while a consumer is loading. Keep the existing stability checks on adoption and keep the last valid translations when a load fails. A publication record limits when a process inspects the catalogs. The catalog files still follow the existing per-file publication rules.

A busy worker can handle a queued signal at its next worker boundary. A missed event can delay adoption until background reconciliation runs. Verify catch-up with the file notification suppressed while the same worker is idle, then confirm that subsequent requests use the recovered revision.

## Rollout and Rollback

Use the full stack release procedure for the initial rollout so the web writer and Celery consumers both get the new code. The current `scripts/prod_deploy.sh -u` path updates web and proxy only. Verify that startup creates the record on the shared volume after publishing both languages and that a compatible worker which has already loaded translations adopts the new version without another restart. Check record ownership in the actual container layout. For rollback, redeploy the previous web and Celery versions together so workers use the catalog discovery behavior supported by the deployed publisher.

Implementation and any live deployment require separate approval. This change plan and the initial validation are local to the repository.

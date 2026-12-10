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

Publish after every successful import, including a re-import of the same catalog to recover a failed announcement. The entrypoint attempts publication after the whole language loop finishes. For the individual editor, use Rosetta's confirmed save and compilation boundary and the runtime target already resolved by the view.

An unchanged Rosetta save can rewrite both files. django-rosetta updates the translator and revision date, and polib includes those headers in the compiled file. Compare the effective compiled translations for the selected catalog before and after a confirmed save, including contextual and plural lookups and whether fuzzy entries are included. Ignore changes to bookkeeping headers. A successful compilation that replaces a missing or unreadable compiled catalog still publishes. [Review F7](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787098) · [Rosetta metadata and compilation](https://github.com/mbi/django-rosetta/blob/2b242504d7a99d3170c7fb0eebdd17374b20d7eb/rosetta/views.py#L378-L402) · [polib binary metadata](https://github.com/izimobil/polib/blob/1.2.0/polib.py#L550-L571)

Read the selected locale root's publication record before Rosetta loads the source catalog and check it again after successful compilation. Skip publication only when the effective translations are equivalent and both reads identify the same revision. If another writer publishes during the save, or the editor cannot establish which revision was present, publish the completed save through the existing writer. These checks belong to Rosetta saves. Rosetta can still write an older snapshot over a concurrent update. The new revision lets workers converge on the final catalog even if some workers already adopted the intervening revision. [Review F9](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4819687194)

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

If the metadata lookup fails before identifying a revision, continue probing the publication record on the next eligible check. The five-minute cooldown for an identified failed revision still limits catalog loads. A continuing metadata error emits one warning, and a readable record can make a newer revision eligible immediately. A five-minute pause before the metadata lookup would also delay discovery of those newer publications. [Review F4](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787092)

## Publication Failures and Concurrent Writes

Catalogs and the publication record are separate file operations. At startup, compilation and installation of both languages are prerequisites for starting uWSGI. If the catalogs are installed and only the revision write encounters a filesystem error, log the failure and continue starting the web service. Fresh workers can read the installed catalogs. Already-running workers may retain earlier translations until a supported publication succeeds because the watch and recovery timer use the revision record. [Review F1](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787078)

In Rosetta, report a revision-write failure after a successful catalog write as a distinct outcome. Keep the saved catalog and any import backup. After addressing the cause, export the saved runtime `.po` and re-import it to publish the revision. This gives operators a publication retry even when an unchanged editor save would skip it. [Review F3](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787087)

Concurrent catalog writes can change the files while a consumer is loading. Keep the existing stability checks on adoption and keep the last valid translations when a load fails. A publication record limits when a process inspects the catalogs. The catalog files still follow the existing per-file publication rules.

A busy worker can handle a queued signal at its next worker boundary. A missed event can delay adoption until background reconciliation runs. Verify catch-up with the file notification suppressed while the same worker is idle, then confirm that subsequent requests use the recovered revision.

## Rollout and Rollback

Use the full stack release procedure for the initial rollout so the web writer and Celery consumers both get the new code. The current `scripts/prod_deploy.sh -u` path updates web and proxy only. Verify that startup creates the record on the shared volume after publishing both languages and that a compatible worker which has already loaded translations adopts the new version without another restart. Check record ownership in the actual container layout. For rollback, redeploy the previous web and Celery versions together so workers use the catalog discovery behavior supported by the deployed publisher.

Keep the operator procedure for publication failures, manual compiled catalog replacement, and coordinated rollback in the Rosetta section of `administrace.rst`. Link to it from the translations page, which covers editing and restoring catalogs. [Review F2](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#discussion_r4818787083) · [Review F8](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4614#pullrequestreview-6213149513)

Implementation and any live deployment require separate approval. This change plan and the initial validation are local to the repository.

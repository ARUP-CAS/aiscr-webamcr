# Proposal

## Why

Web and Celery processes periodically inspect every compiled runtime catalog even when translators and deployments have published no changes. The follow-up asks for a simpler check that still lets already-running processes adopt supported catalog updates. [ARUP-CAS/aiscr-webamcr#4613](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4613)

## What Changes

- Let running web and Celery processes detect successful catalog publication from Rosetta imports, individual edits, and normal deployment. Restoring a backup through Rosetta uses the import path.
- Detect a publication before loading the catalog set. On an ordinary web request with no new publication or retry due, skip the per-catalog metadata checks.
- Keep rendering with the last valid translations when a process cannot adopt a publication, and retain bounded recovery from transient failures.
- **BREAKING** An operator who manually replaces a compiled catalog on the shared volume must redeploy AMČR. Document how to retain a desired change in the repository's source catalog before deployment rebuilds the binary catalog.

## Capabilities

### New Capabilities

- `runtime-translation-catalogs` defines publication and adoption of AMČR runtime catalogs across web and Celery processes.

### Modified Capabilities

## Impact

The change affects application behavior, including Rosetta's runtime catalog writes, the web and Celery reload hooks, and startup catalog publication. Update the operator guidance and its verification alongside the runtime changes. The deployment guidance will distinguish a manual replacement from the supported runtime edit and import paths.

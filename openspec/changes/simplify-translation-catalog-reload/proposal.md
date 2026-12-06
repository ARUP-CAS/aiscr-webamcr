# Proposal

## Why

Every HTTP request enters the catalog reload middleware even though catalog writes occur at three defined points. Revision-based checking reduced disk work in the first pass. The follow-up removes the translation reload work from ordinary HTTP requests and preserves live adoption by running processes. [ARUP-CAS/aiscr-webamcr#4613](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4613) · [ARUP-CAS/aiscr-webamcr#4543](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4543#discussion_r4816047870)

## What Changes

- Let running web and Celery processes detect successful catalog publication from Rosetta imports, individual edits, and normal deployment. Restoring a backup through Rosetta uses the import path.
- Signal running uWSGI workers after a revision is published so they adopt it outside the HTTP request chain. Run a slow background check in uWSGI to recover missed publications and retry failed adoption. Remove the translation reload middleware and test that ordinary HTTP requests incur zero translation reload work.
- Let Celery consume the shared revision at its existing task boundary.
- Keep rendering with the last valid translations when a process cannot adopt a publication, and retain bounded recovery from transient failures.
- **BREAKING** An operator who manually replaces a compiled catalog on the shared volume must redeploy AMČR. Document how to retain a desired change in the repository's source catalog before deployment rebuilds the binary catalog.

## Capabilities

### New Capabilities

- `runtime-translation-catalogs` defines publication and adoption of AMČR runtime catalogs across web and Celery processes.

### Modified Capabilities

## Impact

The change affects application behavior, including Rosetta's runtime catalog writes, the web and Celery reload hooks, and startup catalog publication. Update the operator guidance and its verification alongside the runtime changes. The deployment guidance will distinguish a manual replacement from the supported runtime edit and import paths.

# Deployment provenance

## Purpose

Ensure that only release tags reviewed into `main` and container images built
by the release workflow from `main` reach the DEV, TEST and production
deployments, and that their origin is verified before anything is deployed.

## ADDED Requirements

### Requirement: Deployed release tags come from main

The deployment workflow SHALL deploy a release tag only when the tag's commit
is in the history of `main`. Otherwise it SHALL fail before the VPN connection,
and no workflow input SHALL bypass the check.

#### Scenario: A tag outside the history of main

- **GIVEN** the tag `v0.4.68`, whose commit no branch contains
- **WHEN** a deployment to DEV or TEST is requested
- **THEN** the workflow fails before the VPN connection with a message naming the failed check

#### Scenario: A release tag from main

- **GIVEN** the release tag `v2.0.0-alpha.2`
- **WHEN** a deployment is requested
- **THEN** the tag check passes

### Requirement: Deployed images carry provenance from main

Before the VPN connection, the deployment workflow SHALL verify for each
deployed image (web, proxy and redis) in the selected registry a
build-provenance attestation signed by this repository's `publish_images.yml`
from `refs/heads/main`, and SHALL fail when any image lacks one.

#### Scenario: Images built from main

- **GIVEN** the release `1.4.0` from the GitHub registry
- **WHEN** the deployment workflow verifies its images
- **THEN** all three attestations verify

#### Scenario: Images built from another branch

- **GIVEN** the release `1.2.0`, whose images were attested from `dev`
- **WHEN** the deployment workflow verifies its images
- **THEN** it fails before the VPN connection

#### Scenario: An image replaced under an existing release tag

- **GIVEN** an image without an attestation from `main` pushed under an existing release tag
- **WHEN** the deployment workflow verifies the images of that release
- **THEN** it fails before the VPN connection

### Requirement: Deployment uses the verified digests

The deployment workflow SHALL pass the verified image digests to the server.
A server deployment script that accepts digests SHALL pull and deploy every
image by its verified digest instead of by tag.

#### Scenario: A release whose script accepts digests

- **GIVEN** verified digests for a release whose deployment script accepts them
- **WHEN** the server deploys the release
- **THEN** every service image reference uses the verified digest

#### Scenario: An attested release whose script predates digests

- **GIVEN** a release that passes the provenance checks and whose deployment script does not accept digests
- **WHEN** the server deploys the release
- **THEN** the script pulls the images by tag
- **AND** the deployment documentation records this gap between verification and pull

### Requirement: Manual production deployment verifies provenance

The server deployment script SHALL verify the same provenance for each image
before pulling it during a manual production deployment, and SHALL stop
without changing the running stack when verification fails.

#### Scenario: An image without provenance from main

- **GIVEN** a release with an image that has no attestation from `main`
- **WHEN** an operator runs the production deployment
- **THEN** the script stops before pulling any image
- **AND** the running stack is unchanged

#### Scenario: A release with verified images

- **GIVEN** a release whose images all verify
- **WHEN** an operator runs the production deployment
- **THEN** the script deploys every image by its verified digest

### Requirement: Third-party runtime images are pinned by digest

Every third-party image in the deployment compose files SHALL be referenced by
its tag together with an immutable digest.

#### Scenario: The production compose file is read

- **WHEN** the image references in `docker-compose.yml` are read
- **THEN** every third-party image reference carries a digest

#### Scenario: A third-party image is updated

- **GIVEN** a dependency update proposes a newer third-party image
- **WHEN** the update is merged
- **THEN** the reference still carries a digest
- **AND** the consumer compose files carry the same reference

# Deployment automation

## MODIFIED Requirements

### Requirement: Manual deployment can select older release tags

The deployment workflow SHALL run the deployment code of the requested
release tag on the server, including tags older than the workflow's own
helper scripts, provided the tag passes the release provenance checks.
Guidance SHALL state that an older tag keeps its historical failure handling
and SHALL name the oldest release the provenance checks accept.

#### Scenario: The requested tag predates the workflow helpers

- **GIVEN** the selected release tag passes the provenance checks but does not contain the SSH helper used by the current workflow
- **WHEN** the deployment job prepares and sends its SSH command
- **THEN** it uses the helper from the workflow revision and the server deploys the requested tag

#### Scenario: A maintainer rolls back to an older tag

- **GIVEN** an older tag whose wrapper can report success despite a failed readiness check
- **WHEN** the maintainer follows the deployment guidance
- **THEN** the guide requires independent verification of the deployed version and stack readiness

#### Scenario: A release older than the provenance boundary is requested

- **GIVEN** a release tag whose images were not attested by the release workflow on `main`
- **WHEN** a maintainer requests its deployment
- **THEN** the workflow refuses it before the VPN connection
- **AND** the deployment guidance names the oldest release that can still be deployed

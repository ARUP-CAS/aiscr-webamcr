# GitHub Actions trust

## ADDED Requirements

### Requirement: OpenVPN configuration comes from the workflow revision

The deployment and DEV test workflows SHALL start OpenVPN with the
configuration file from the workflow's own revision. The deployment workflow
SHALL NOT read any VPN configuration or VPN file path from the checkout of
the selected release tag.

#### Scenario: A release tag carries a different VPN configuration

- **GIVEN** the selected release tag contains a different `.github/vpn/openvpn20_huldio_ci.ovpn`
- **WHEN** the deployment workflow connects the VPN
- **THEN** OpenVPN uses the configuration from the workflow revision
- **AND** the configuration file of the tag is not read

#### Scenario: An older release tag still connects

- **GIVEN** a release tag that passes the provenance checks and was created before this change
- **WHEN** the deployment workflow connects the VPN
- **THEN** the connection uses the configuration from the workflow revision and succeeds

### Requirement: VPN key material stays outside repository checkouts

The workflows SHALL write the VPN certificates, key and passphrase into a
runner-private directory outside every repository checkout, with access for
the runner user only, and OpenVPN SHALL resolve those files relative to that
directory.

#### Scenario: The release checkout holds files at the VPN paths

- **GIVEN** the selected release tag contains files or symbolic links under `.github/vpn/`
- **WHEN** the VPN setup step writes the key material
- **THEN** nothing is written into the release checkout
- **AND** OpenVPN reads only the files written by the current run

### Requirement: VPN steps receive secrets only through their environment

The VPN setup and connection-wait steps SHALL receive secrets and server
addresses through step environment variables. Their script text SHALL NOT
contain workflow expression expansion.

#### Scenario: A secret contains shell syntax

- **GIVEN** a VPN passphrase containing a quote, a dollar sign or a backtick
- **WHEN** the VPN setup step writes it
- **THEN** the written file holds the unchanged value and no part of it executes

#### Scenario: An expression returns to a VPN step

- **GIVEN** a VPN step whose script text contains `${{`
- **WHEN** the workflow trust regression tests run
- **THEN** the tests fail and name the step

### Requirement: SSH key loading and host trust are shared

Both SSH workflows SHALL start the SSH agent, load the key without carriage
returns and record the trusted host through one shared helper. The helper
SHALL set the SSH directory to mode 700 and `known_hosts` to mode 644. Each
workflow SHALL keep its own agent lifetime, and the deployment workflow SHALL
read the helper from its workflow revision.

#### Scenario: Both workflows apply the same permissions

- **GIVEN** the DEV test workflow and the deployment workflow
- **WHEN** each prepares its SSH connection
- **THEN** the SSH directory has mode 700 and `known_hosts` has mode 644 in both

#### Scenario: The selected tag predates the helper

- **GIVEN** a release tag that passes the provenance checks and does not contain the shared helper
- **WHEN** the deployment workflow prepares SSH
- **THEN** it uses the helper from the workflow revision

#### Scenario: The workflow-revision helper is missing

- **GIVEN** the shared helper is absent from the workflow revision
- **WHEN** the deployment workflow prepares SSH
- **THEN** the step fails before any remote command
- **AND** the SSH agent is stopped

### Requirement: Deployment secrets are scoped to environments

Deployment server addresses, host keys, SSH keys and VPN credentials SHALL be
secrets of the `DEV` or `TEST` environment under the same names in both, and
SHALL NOT exist at repository level. A deployment job SHALL declare the
environment of its target.

#### Scenario: Repository level holds no deployment secret

- **WHEN** the repository-level secret list is read
- **THEN** it contains no deployment server address, host key, SSH key, VPN credential or `DNS_RESOLVER`

#### Scenario: DEV tests run from a feature branch

- **GIVEN** a feature branch
- **WHEN** `Run tests` runs from it
- **THEN** the job receives the `DEV` secrets without approval and deploys and tests DEV

### Requirement: TEST credentials require main and an approved deployer

The `TEST` environment SHALL admit only runs from `main` and SHALL require
approval by a designated deployer, who MAY approve their own run.

#### Scenario: A branch run requests TEST

- **GIVEN** a deployment run for TEST started from a branch other than `main`
- **WHEN** the job requests the `TEST` environment
- **THEN** the job fails before it receives any secret

#### Scenario: An approved deployment from main

- **GIVEN** a deployment run for TEST started from `main`
- **WHEN** a designated deployer approves it
- **THEN** the job receives the `TEST` secrets

### Requirement: Release credentials are available only to main

The release app key and the Docker Hub write token SHALL be secrets of a
`release` environment that admits only runs from `main`. Only the release jobs
that use them SHALL declare that environment, and release approval SHALL
remain the existing release gate.

#### Scenario: A branch workflow requests the release environment

- **GIVEN** a workflow started from a branch other than `main`
- **WHEN** a job requests the `release` environment
- **THEN** the job fails before it receives any secret

#### Scenario: An approved release still publishes

- **GIVEN** a release run from `main` approved at the release gate
- **WHEN** it updates the citation, creates the tag and publishes the images
- **THEN** it uses the credentials from the `release` environment and succeeds

### Requirement: Pre-commit fixes use an app without ruleset exemptions

Pre-commit fix pull requests SHALL be created by a GitHub App that has no
bypass in any branch ruleset. The release app SHALL keep only its exemption
from the `main` branch rules.

#### Scenario: A fix pull request is published

- **GIVEN** pre-commit changed files in a pull request run
- **WHEN** the fix pull request is published
- **THEN** its author is the pre-commit app and the checks run on it

#### Scenario: Ruleset exemptions are read

- **WHEN** the branch rulesets are read
- **THEN** no app bypasses the `test` branch rules
- **AND** only the release app is exempt from the `main` branch rules

### Requirement: GitHub Actions cannot approve pull requests

The repository SHALL NOT allow GitHub Actions to approve pull requests.

#### Scenario: Workflow permissions are read

- **WHEN** the repository's workflow permission settings are read
- **THEN** pull request approval by GitHub Actions is disabled

### Requirement: Docker Scout uses read-only registry access

Docker Scout analysis SHALL authenticate to Docker Hub with a read-only token
that is distinct from the publishing token.

#### Scenario: A pull request to main is analysed

- **GIVEN** a pull request to `main`
- **WHEN** Docker Scout runs
- **THEN** it authenticates with the read-only token
- **AND** the publishing token is not available to the job

# Proposal

Source: [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570).
Builds on: [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544)
and its change `pin-github-actions`.

## Why

Every credential that reaches DEV, TEST and production is a repository-level
secret: the SSH keys, the VPN identity, the release app key and the Docker Hub
write token. Any workflow started from any branch can therefore read them. The
release app is exempt from the `main` and `test` branch rules, so its key also
lets such a workflow write to `main` without code-owner review. Deployment
additionally runs the selected tag's OpenVPN configuration as root and pulls
images by mutable tag without checking their origin. Each gap alone defeats a
boundary built around the others, so they are closed together.

Why now: [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544)
introduced the workflow-revision boundary and pinned actions, but its scope
freeze deferred observation O15 (OpenVPN from the selected tag) and finding F1
(duplicated SSH key loading) to the source issue. The access review recorded in
that issue on 2026-11-29 showed that a TEST environment alone would not hold
without isolating the release app key and verifying images. The issue records
the evidence and the decisions; this change turns them into requirements.

## What Changes

### Workflow credentials and VPN

- OpenVPN reads its configuration from the workflow revision. VPN key material
  is written from the step environment outside the release checkout, and VPN
  steps contain no secret expressions in their script text.
- One shared helper starts the SSH agent, loads the key and writes
  `known_hosts` with modes 700 and 644 in both SSH workflows; each workflow
  keeps its own agent lifetime (finding F1).
- Deployment secrets move into the environments `DEV` (any branch, no
  reviewers) and `TEST` (`main` only, required reviewers who may deploy,
  self-review allowed) under uniform names. No deployment secret and no unused
  `DNS_RESOLVER` remain at repository level. **BREAKING** for branches created
  before the move: `Run tests` needs a rebase onto `test`.
- The release app key and the Docker Hub write token move into a `release`
  environment that admits only `main`. A second GitHub App without ruleset
  exemptions creates pre-commit fix pull requests, the release app loses its
  `test` exemption, Docker Scout uses a separate read-only Docker Hub token and
  GitHub Actions can no longer approve pull requests.
- The TEST SSH key, the release app key and the Docker Hub write token are
  rotated during the move, because moving a secret does not revoke a copy read
  earlier.

### Release provenance

- Deployment refuses, before the VPN connection and without an override, a tag
  outside the history of `main` and any image without a build-provenance
  attestation from `publish_images.yml` on `main`. **BREAKING**: releases
  before `1.2.1-beta3` and the stray tag `v0.4.68` can no longer be deployed
  through the workflow.
- Verified digests are passed to the server and new deployment scripts deploy
  by digest. Verifying image provenance during a manual production deployment
  is follow-up work, because the server tooling is still to be chosen.
- Third-party runtime images in the deployment compose files are pinned by
  digest.
- The image publishing job declares the `artifact-metadata: write` permission
  its caller already grants, so its attestation steps create their storage
  records (review observation O1).

### Deployment automation

- Selecting an older release tag remains possible only for tags that pass the
  provenance checks.

### Delivery boundary

The pull request carries the code, tests and documentation, the repository
settings no workflow on `main` depends on, and the new environments and
credentials created beside the repository-level copies the current `main`
still reads. The deployment secrets that need other owners, the live
verification after the merge, the removal of the repository-level copies and
production verification are follow-up work tracked in the source issue
(tasks.md, Workflow follow-up).

### Governance and application behaviour

The change affects both repository governance (environments, secrets, branch
ruleset exemptions, GitHub Apps and the Actions approval setting) and the
deployment behaviour of the CI workflows and server deployment scripts. It does
not change Django application behaviour. No aiscr-management hub baseline or
sync path supplies any asset of this change; every file is created or edited
locally.

## Capabilities

### New Capabilities

- `deployment-provenance`: which release tags and container images the
  deployment workflow may deploy, and how their origin is verified first.

### Modified Capabilities

- `github-actions-trust`: adds requirements for the VPN configuration source,
  secrets in VPN steps, shared SSH key loading, environment-scoped deployment
  secrets and release and registry credentials confined to `main`.
- `deployment-automation`: "Manual deployment can select older release tags" is
  limited to tags that pass the provenance checks.

Both modified capabilities are introduced by the in-flight change
`pin-github-actions` and do not exist under `openspec/specs/` yet. This change
is archived after it; see design.md, Archive order.

## Impact

- Workflows: `.github/workflows/deployment.yml`, `run-tests.yml`,
  `new-version.yml`, `publish_images.yml`, `pre_commit.yml` and
  `docker_scout.yml`.
- Scripts and configuration: new `scripts/ssh_agent.sh`,
  `scripts/prod_deploy.sh`, `.github/vpn/openvpn20_huldio_ci.ovpn` and the
  regression tests in `scripts/test_pre_commit_actions_trust.py`.
- Compose files: digests in `docker-compose.yml` and the consumer compose
  files, checked by the `container-image-reference-parity` pre-commit hook; the
  documentation generator reads pinned references.
- Repository settings, applied by an administrator: environments `DEV`, `TEST`
  and `release`, secrets, ruleset exemptions, the Actions approval setting, the
  second GitHub App and the rotated credentials.
- Documentation: `docs/source/12_zavislosti/github_actions.rst`,
  `docs/source/02_instalace_nasazeni/nasazovani.rst` and the generated script
  reference page for the new helper.
- Operations: deployments of releases before `1.2.1-beta3` are refused,
  branches created before the secret move must rebase, and a manual production
  deployment keeps pulling by tag without verification until the follow-up
  work lands.

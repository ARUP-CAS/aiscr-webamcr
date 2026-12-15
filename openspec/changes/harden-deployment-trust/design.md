# Design

Source: [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570).
The issue's Problem section holds the evidence with its tiers; this document
cites it rather than repeating it. Motivation: proposal.md, Why.

## Context

- Line references below are to `00c68a561`, the head of
  [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544).
  The workflows and `.github/vpn/` are unchanged since `e0831d563`.
- `deployment.yml` checks out the selected tag (`:66-69`) and reads only
  `scripts/ssh_arguments.sh` from `github.workflow_sha` (`:71-79`). The VPN
  configuration, its relative key paths
  (`.github/vpn/openvpn20_huldio_ci.ovpn:16-18`) and the secrets written for it
  (`:88-91`) all live in the tag checkout. `run-tests.yml` checks out its own
  revision (`:74-75`).
- Both deployment jobs read every deployment secret at repository level
  (`deployment.yml:39-44,114`, `run-tests.yml:42-45,111,136-137`) and expand
  secrets into VPN script text (`deployment.yml:88-91,101,106`,
  `run-tests.yml:84-87,97,102`) (read).
- `aiscr-amcr-actions` is exempt from the `main` and `test` branch rulesets, has
  `contents: write` without `workflows`, and its key is a repository-level secret
  (read via API). It pushes the citation commit straight to `main`
  (`new-version.yml:183-184`; commit `3d4a4dd15` has no pull request,
  instrumented). That any branch workflow can mint its token and write to
  `main` is inferred and was not attempted.
- `publish_images.yml` signs images and attaches build-provenance attestations
  (`:166-191`) since `a38f7efbd`. `gh attestation verify` pinned to
  `publish_images.yml` on `refs/heads/main` accepts `1.2.1-beta3` and later and
  refuses `1.2.1-alpha5` and `1.2.0`, which were built from `dev`
  (instrumented on 2026-11-29, GitHub registry only). Server scripts pull images
  by tag (`scripts/prod_deploy.sh:170-177,206`).
- DEV tests run from any branch and build their own images
  (`scripts/test_deploy.sh:158`); `deployment.yml` has run only from `main` since
  2026-04 (read via API).
- The capabilities `github-actions-trust` and `deployment-automation` exist only
  as deltas of the unarchived change `pin-github-actions`.

## Goals / Non-Goals

**Goals:**

- Each credential is readable only from the branches and jobs that need it.
- Everything a deployment runs on the runner comes from the workflow revision;
  everything it deploys on a server traces back to reviewed `main`.
- Older releases stay deployable only when they meet the same provenance rule.

**Non-Goals:**

- Restricting GHCR writes to `main`; the only mechanism is a personal token.
- A `creation` rule for release tags; the ancestry check covers the same risk.
- Changing the deployment scripts of existing tags or unifying SSH agent
  lifetimes.
- Any asset from the aiscr-management hub: every file is created locally and no
  configuration sync is involved.

## Decisions

### OpenVPN configuration and key material

`deployment.yml` adds `.github/vpn/openvpn20_huldio_ci.ovpn` to its existing
`github.workflow_sha` sparse checkout. Both workflows write the VPN files from
step environment variables into `$RUNNER_TEMP/vpn` under umask 077 and run
`sudo openvpn --cd "$RUNNER_TEMP/vpn" --config <absolute path>`, with `--cd`
before `--config`. The configuration names bare file names. `run-tests.yml`
reads the same file from its own revision, so both change in one commit.

Alternatives: keeping the tag's configuration and comparing its hash breaks
older tags whose file differs; writing the key material into `.workflow-source`
places it inside a repository checkout, which the spec excludes. The
current behaviour of relative paths without `--cd` is inferred; `--cd` makes
the resolution explicit instead of relying on it.

### Secrets in VPN steps

The VPN setup and wait steps take secrets and the server address from step
`env`. The existing assertion that refuses `${{` in script text
(`scripts/test_pre_commit_actions_trust.py:785-786`) extends to every VPN step
in both workflows. Leaving the expansions in place was rejected: the repository
already passes inputs as data, and the values only stay safe while no secret
contains shell syntax.

### Shared SSH helper

A new sourced `scripts/ssh_agent.sh` provides one function that starts the agent
and loads the key without carriage returns, and one that records the host with
modes 700 and 644. `scripts/ssh_arguments.sh` keeps only argument quoting.
`deployment.yml` lists both files in its sparse checkout and keeps its `trap`;
`run-tests.yml` sources the helper from its own checkout and keeps its
`GITHUB_ENV` hand-off and the "Stop SSH agent" step. Extending
`scripts/ssh_arguments.sh` instead was rejected because it would mix a pure
quoting helper with side effects. The generated script reference page is
regenerated with `docs/generate_module_docs.py`.

### Environments for deployment secrets

`DEV` has no branch policy and no reviewers: DEV tests must run from any
branch, and approving 10 to 18 test runs a month would add friction without a
basis for the reviewer's decision. The separation is organisational and the
accepted risk is documented. `TEST` admits only `main` and requires approval by
designated deployers, who may approve their own run; the reviewer list is the
list of people allowed to deploy TEST. Reusing `testing` was rejected because it
is the release gate and would mix release approvals with deployments.

The names match the workflow input (`DEV`, `TEST`), so `deployment.yml`
declares `environment: ${{ inputs.environment }}` and both environments carry
`DEPLOYMENT_SERVER`, `SSH_KNOWN_HOST`, `SSH_PRIVATE_KEY_SERVER` and copies of
`VPN_*`. `run-tests.yml` declares `DEV` with `deployment: false`, because a test
run is not a deployment record; whether environment secrets reach a job with
`deployment: false` is to be confirmed by the first DEV run, with a plain
environment declaration as the fallback.

### Release credentials confined to main

This is variant b of the issue: the release app keeps its `main` exemption for
the citation commit, and its key moves into a `release` environment that admits
only `main`, has no reviewers and is declared with `deployment: false`. The
existing `release_gate` remains the approval. The jobs that use the key
(`update_files`, `new_version`) and the reusable publishing job declare
`release`, because `secrets: inherit` does not pass environment secrets to a
reusable workflow; the release run verifies this.

A second GitHub App with `contents` and `pull_requests` write and no ruleset
bypass creates the pre-commit fix pull requests. Its key stays at repository
level because pre-commit runs for pull requests to `main` and `test`; with it,
a writer can act only within their own rights. The release app loses its unused
`test` exemption, and GitHub Actions may no longer approve pull requests.
Variant a, dropping the citation push and the exemption, was rejected by the
maintainer because it adds a manual step to every release.

### Registry credentials

The Docker Hub write token moves into `release`. Docker Scout gets a distinct
read-only token; if Docker Scout needs more than read access, the narrowest
working scope is recorded instead. GHCR writes through `GITHUB_TOKEN` with
`packages: write` stay possible from any branch; deployment verification is the
control for them.

### Tag provenance

After the tag checkout, `deployment.yml` checks
`git merge-base --is-ancestor <tag commit> origin/main` for DEV and TEST alike,
before the VPN connection and without an override. 479 of 480 release tags pass;
`v0.4.68` is refused and stays in place. A `creation` ruleset rule was rejected:
it would need the release app as a bypass actor and add nothing over the
ancestry check.

### Image provenance and digests

Before the VPN connection, the runner verifies the web, proxy and redis images
of the selected registry with
`gh attestation verify --repo ARUP-CAS/aiscr-webamcr --signer-workflow ARUP-CAS/aiscr-webamcr/.github/workflows/publish_images.yml --source-ref refs/heads/main`
and records each digest. The `gh` CLI is preinstalled on hosted runners and was
used for the probes; `cosign verify` with the same certificate identity is an
equivalent fallback. The Docker Hub variant was probed during implementation:
`docker.io/aiscr/webamcr:1.4.0` verifies with the same digest as GHCR, because
each attestation names both registries.

The digests travel to the server as `ssh_command` arguments under the static
remote body from the workflow revision. `scripts/prod_deploy.sh` in new tags
accepts them and deploys `image@sha256:` references; scripts of older tags
ignore them and pull by tag, which leaves a short gap that the documentation
records. Verifying only on the server was rejected for TEST, because the
scripts of older tags cannot verify anything.

Because the server runs the deployment scripts of the selected tag, only a
release cut after this change deploys by digest. The TEST deployment that
proves criterion 8 therefore follows the first release after the merge;
`v2.0.0-alpha.2` passes the checks but still pulls by tag.

### Attestation storage records

Observation O1 of the review of
[ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572#pullrequestreview-6104632421):
`build_publish_images` declares its own permissions and so never received the
`artifact-metadata: write` that `new-version.yml` grants since `0c1c1b5dd`.
The token of the `v2.0.0-alpha.2` release run lists no `ArtifactMetadata`, and
each of its attestation steps logged
`Failed to create storage record: ... no artifacts found`. The job now declares
the permission.

The repair is expected to be sufficient. GitHub documents two conditions for
the attest action's storage record, `push-to-registry: true` and this
permission. Public organisation repositories using the same pinned
`actions/attest` commit with the permission create storage records for both
`ghcr.io` and `docker.io` subjects, including a Docker Hub namespace that
differs from the GitHub organisation. The read endpoint returns the same
`no artifacts found` for the `v2.0.0-alpha.2` digest, because no record was
ever created. ARUP-CAS is on the Free plan; the documentation states no plan
requirement, and the organisation's linked-artifacts page is available
(checked by the maintainer on 2026-11-29). The release run in the follow-up
confirms that records are created; if the warning persists while the token
lists `ArtifactMetadata: write`, the four attestation steps get
`create-storage-record: false` and the caller's grant is removed.

Storage records feed only the organisation's linked-artifacts view. Deployment
verification does not read them, and `v2.0.0-alpha.2` verifies without one. The
permission lets this job, which also runs third-party actions, write artifact
metadata of the organisation; no control in this repository reads that
metadata.

### Manual production verification (follow-up)

Not part of this change. `scripts/prod_deploy.sh` deploys the verified digests
when the deployment workflow passes them, but an operator running it by hand on
the production server still pulls by tag without any verification. Which tool
and which network path the servers use is an open question, so the requirement
was removed from this change rather than archived unimplemented; the
documentation records the gap and the source issue tracks the work.

### Third-party images

Third-party images in `docker-compose.yml` get `tag@digest` references. The
`container-image-reference-parity` hook
(`scripts/check_container_image_reference_parity.py --fix`) treats
`docker-compose.yml` as the source of truth and aligns the consumer compose
files, including the local `docker-compose-dev-local-*.yml`. The issue excludes
those files from deliberate work; their automatic alignment is accepted.
Dependabot already covers `docker-compose` (`.github/dependabot.yml:97`).

Two findings from implementation: the hook's `--fix` rewrites whole files
through `ruamel.yaml` and wraps long values and commands at 80 columns, so the
consumer files are pinned with the same line-level edits as
`docker-compose.yml` and the hook only confirms alignment. The documentation
generator derived an image's name and version by splitting on the last `:`;
it now drops the `@sha256:` suffix first, so pinned images keep their entries in
the generated image overview (`scripts/test_generate_docker_images.py`).

### Credential rotation

The TEST SSH key, the release app key and the Docker Hub write token are
replaced during the move, and the old values are revoked only after the new path
is verified. Moving a secret does not revoke a copy read earlier, and earlier
reads cannot be ruled out, although nothing indicates a leak. The DEV key and
the VPN identity stay reachable from any branch, so rotating them would close
nothing.

### Archive order

This change archives after `pin-github-actions`: its MODIFIED delta of
`deployment-automation` needs that capability's main spec, and
`openspec validate` reports that archive would refuse it until then. The branch
is stacked on the branch of
[ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544);
when that pull request merges, the draft pull request moves to `test`, and a
squash merge requires `git rebase --onto test`.

### Operations outside the code

Creating the environments and the second app, editing rulesets and the Actions
setting, rotating credentials and deleting repository-level secrets are
administrator actions, each approved on its own. Live runs on DEV and TEST and
the release run touch live environments and need explicit approval in the
apply phase. No configuration sync is planned.

## Risks / Trade-offs

- [The DEV key and the VPN identity remain reachable from any branch] →
  Documented as accepted; neither DEV nor TEST holds production personal data
  (TEST through the anonymisation in
  [ARUP-CAS/aiscr-webamcr#4264](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4264),
  DEV as confirmed by the maintainer on 2026-11-29; both reported, not
  inspected); a DEV-only VPN identity depends on an open question.
- [Administrators can bypass environment protection and pull request rules] →
  Accepted for a small internal group and documented.
- [Any branch workflow can push to GHCR] → Deployments verify attestations;
  external consumers are told to verify them.
- [Older attested releases pull by tag after verification] → The gap is short
  and documented; new releases deploy by digest.
- [An attestation proves origin, not version] → An older signed image under a
  newer tag would deploy an older reviewed release; accepted and documented.
- [The release run breaks after the key move] → Repository-level copies are
  removed only after a successful release run; until then a revert restores the
  old path.
- [Branches created before the secret move fail `Run tests`] → The deployment
  guide tells contributors to rebase onto `test`.
- [A manual production deployment does not verify image provenance] → The
  workflow-driven deployments verify; the production gap is documented and
  closed by follow-up work once the server tooling is chosen.
- [#4544 is squash-merged] → Rebase this branch with `git rebase --onto test`.

## Migration Plan

1. In this pull request: the code, tests and documentation; the `DEV`, `TEST`
   and `release` environments, the second app and the rotated release
   credentials, created beside the repository-level copies that the current
   `main` still reads; and the settings nothing on `main` uses (pull request
   approval by Actions, the `test` exemption, `DNS_RESOLVER`).
2. Before the first run of the new workflows (follow-up): the SSH key, host key
   and VPN secrets in `DEV` and `TEST`, with a new TEST key pair.
3. After the merge to `main` (follow-up): the live deployments and refusal
   probes, a release run, the first fix pull request from the pre-commit app
   and a Docker Scout run.
4. Then the cleanup (follow-up): delete the repository-level copies, revoke the
   old app key and Docker Hub token, and remove the old TEST public key from
   the host.

Rollback before step 4 is a revert of the workflow commits, because the
repository-level copies still exist. After step 4 it means re-creating them
from the rotated values.

## Issue criteria and PR boundary

The acceptance criteria of
[ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570),
numbered in the issue's order, map to this pull request or to the follow-up
items in tasks.md. The issue stays open until the follow-up evidence exists.

| # | Criterion (short) | Evidence in this pull request | Follow-up |
| --- | --- | --- | --- |
| 1 | OpenVPN from the workflow revision, VPN files outside the tag checkout, no `${{` in VPN steps | `VPNTests` (tasks 1.1-1.5) | none |
| 2 | One SSH helper with modes 700 and 644 in both workflows | `SSHHelperTests` (tasks 2.1-2.3) | none |
| 3 | No deployment secret or `DNS_RESOLVER` at repository level; release key and Docker Hub write token only in `release` | `release` holds both and `DNS_RESOLVER` is gone (API, tasks 3.3, 7.1); no job reads a suffixed or repository-level deployment secret (`CredentialScopeTests`) | Delete the repository-level copies after the merge |
| 4 | A TEST run from another branch fails before it receives secrets | `TEST` admits only `main` (API, task 4.1) | Probe after the merge |
| 5 | No `test` exemption; fix pull requests from the second app; Actions cannot approve pull requests | Second app and its wiring (tasks 3.1, 3.2); settings (task 7.1) | First fix pull request from the new app |
| 6 | A release through `new-version.yml` with the key in `release` | `release` declarations and test (task 3.4) | Release run |
| 7 | A tag outside `main` and an image without attestation are refused before SSH | `ProvenanceTests` (tasks 5.1, 5.2) | Probes for `v0.4.68` and `1.2.0` |
| 8 | `Run tests` from a feature branch on DEV; TEST deployment by verified digests | Workflow code and tests (tasks 4.2, 5.3) | Runs once the `DEV`/`TEST` secrets exist and after the merge |
| 9 | `prod_deploy.sh` deploys by digest and verifies before pulling; one verified production deployment | Deployment by digest (task 5.3) | Production verification as separate work |
| 10 | Third-party images pinned by digest | Task 6.1 | none |
| 11 | TEST SSH key, release key and Docker Hub write token rotated, old values revoked | New release key and token in `release` (task 3.3, confirmed by the maintainer) | New TEST key with the `DEV`/`TEST` secrets; revocation after the cleanup |
| 12 | Model, secrets and accepted risks documented | Tasks 1.5, 2.3, 3.6, 4.4, 5.5 | none |

Two scenarios of `github-actions-trust` describe the state after the cleanup
rather than at archive time: "Repository level holds no deployment secret", and
the release credentials being reachable only through `release` while the old
repository-level copy still exists. The workflows already satisfy both; the
repository settings follow in step 4.

## Open Questions

- Where does the CI VPN identity reach in the institute network, and can a
  DEV-only identity be issued? Owner: vojtakus (task in the source issue). `VPN_*` is
  duplicated into both environments either way; a separate identity would be
  follow-up work outside this change.
- Which tool and network path do the TEST and production servers use to verify
  image attestations before pulling? Owner: jhavrlant (task in the source issue).
  Production verification is follow-up work that waits for the answer; this
  change does not depend on it.

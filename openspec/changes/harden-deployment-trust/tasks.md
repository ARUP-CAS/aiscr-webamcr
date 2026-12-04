# Tasks

Source: [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570).
Line references are to `00c68a561`. Tracked tasks land in
[ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572)
before this change is archived. Tasks marked *(admin)* change repository or
organisation settings and need their own approval. Work that needs the merge to
`main`, a live run, another owner's secrets or decision is listed under Workflow
follow-up and tracked in the source issue (design.md, Issue criteria and PR
boundary). No aiscr-management hub asset or configuration sync is involved; any
future sync needs a reviewed dry run first.

## 1. VPN configuration from the workflow revision

- [x] 1.1 In `.github/workflows/deployment.yml`, add `.github/vpn/openvpn20_huldio_ci.ovpn` to the `github.workflow_sha` sparse checkout (`:71-79`), write the VPN files from step `env` into `$RUNNER_TEMP/vpn` under umask 077 and start `sudo openvpn --cd "$RUNNER_TEMP/vpn"` with `--config` on the absolute `.workflow-source` path; verify with a new regression test in `scripts/test_pre_commit_actions_trust.py` that asserts the sparse-checkout entry, the `--cd` before `--config` order and that no path points into the tag checkout.
- [x] 1.2 Change the `ca`, `cert` and `key` lines of `.github/vpn/openvpn20_huldio_ci.ovpn` (`:16-18`) to bare file names and apply the same `$RUNNER_TEMP/vpn` pattern in `.github/workflows/run-tests.yml` (`:82-90`); verify that the regression test from 1.1 covers both workflows.
- [x] 1.3 Move the secrets and server addresses of the "Setup VPN config" and "Wait for VPN & DNS resolve" steps in both workflows (`deployment.yml:88-91,101,106`, `run-tests.yml:84-87,97,102`) into step `env`, and extend the `${{` assertion (`scripts/test_pre_commit_actions_trust.py:785-786`) to every VPN step; verify that the test fails when a `${{` expression is put back into a VPN step and passes on the final workflows.
- [x] 1.4 Add a regression test that runs the VPN setup step with a passphrase containing `'`, `$` and a backtick and a tag checkout holding a symbolic link under `.github/vpn/`; verify that the written file holds the unchanged value, nothing executes and nothing is written into the checkout.
- [x] 1.5 Describe the VPN configuration source and the location of the key material in `docs/source/12_zavislosti/github_actions.rst` (next to `:220-230`); verify that the documentation check of the pre-commit run passes.

## 2. Shared SSH helper (finding F1)

- [x] 2.1 Create `scripts/ssh_agent.sh`, sourced rather than executed, with one function that starts `ssh-agent` and loads the key without carriage returns and one that records the trusted host with `~/.ssh` at 700 and `known_hosts` at 644; verify with regression tests that run both functions in isolation, including a key that fails to load.
- [x] 2.2 Replace the duplicated blocks in `deployment.yml:122-132` and `run-tests.yml:114-120,141-142` with the helper, list it in the `deployment.yml` sparse checkout next to `scripts/ssh_arguments.sh` and keep each workflow's agent lifetime (`trap` at `deployment.yml:124`; `GITHUB_ENV` and "Stop SSH agent" in `run-tests.yml`); verify that the existing SSH tests, including `test_missing_workflow_helper_stops_before_ssh`, pass and that new assertions check modes 700 and 644 in both workflows.
- [x] 2.3 Regenerate the script reference with `docs/generate_module_docs.py` and update the SSH sections of `docs/source/12_zavislosti/github_actions.rst`; verify that a second generator run leaves no diff.

## 3. Release credentials confined to main

- [x] 3.1 *(admin)* Create a second GitHub App for pre-commit fixes with `contents` and `pull_requests` write, install it on the repository and store its key and client id at repository level; verify through the API that the app appears in no ruleset bypass list.
- [x] 3.2 Switch `.github/workflows/pre_commit.yml` (`:283`) to the second app (`vars.AISCR_PRECOMMIT_CLIENT_ID`, `secrets.AISCR_PRECOMMIT_KEY`); verify with a regression test that the fix-PR token uses the new app and that only the pre-commit job reads its key.
- [x] 3.3 *(admin)* Create the `release` environment with a `main`-only branch policy and no reviewers, generate a new private key for `aiscr-amcr-actions` and a new Docker Hub write token and store both in `release`, keeping the repository-level copies for now; verify the environment's secret names and branch policy through the API.
- [x] 3.4 Declare `environment: {name: release, deployment: false}` on the `update_files` and `new_version` jobs of `.github/workflows/new-version.yml` and on `build_publish_images` in `.github/workflows/publish_images.yml`; verify with a regression test that only these jobs declare `release` and that every reference to the release key or the Docker Hub write token sits in one of them.
- [x] 3.5 *(admin)* Create a read-only Docker Hub token for Docker Scout at repository level and switch `.github/workflows/docker_scout.yml` (`:37-38`) to it; verify through the API that the token is at repository level and absent from `release`, and with a regression test that Docker Scout reads it without declaring an environment.
- [x] 3.6 Document the `release` environment, the two apps, the Docker Hub tokens and the Actions approval setting in `docs/source/12_zavislosti/github_actions.rst`; verify that the documentation check passes.

## 4. Deployment secrets in environments

- [x] 4.1 *(admin)* Create `DEV` without branch policy or reviewers and `TEST` with a `main`-only policy, the designated deployers as required reviewers and self-review allowed, and store `DEPLOYMENT_SERVER` in both; verify the protection rules and secret names through the API.
- [x] 4.2 Declare `environment: ${{ inputs.environment }}` in `deployment.yml` and `environment: {name: DEV, deployment: false}` in `run-tests.yml`, switch both to the uniform secret names and remove the DEV/TEST selector expressions (`deployment.yml:43-44,114`); verify that the regression tests pin the new environment declarations and secret names.
- [x] 4.4 Update the secret list in `docs/source/02_instalace_nasazeni/nasazovani.rst` (`:107-115`) to the environments and document the model, the accepted risks and the rebase needed by older branches in `docs/source/12_zavislosti/github_actions.rst`; verify that the documentation check passes.

## 5. Release provenance

- [x] 5.1 In `deployment.yml`, after the tag checkout and before the VPN connection, refuse a tag whose commit is not an ancestor of `origin/main`; verify with a regression test on a fixture repository that a tag outside `main` fails before any VPN or SSH command and a tag on `main` passes.
- [x] 5.2 Before the VPN connection, verify the web, proxy and redis images of the selected registry with `gh attestation verify` pinned to `publish_images.yml` on `refs/heads/main` and record their digests; verify with a regression test using a stubbed `gh` that any failed verification stops before the VPN connection and that success yields three digests.
- [x] 5.3 Pass the digests through `ssh_command` and teach `scripts/ci_deployment/deploy_server.sh` and `scripts/prod_deploy.sh` (`:170-177,206`) to deploy `image@sha256:` references when digests are given; verify with execution tests that the stack receives digest references with digests and that the tag-only path still works for older scripts.
- [x] 5.5 Document the oldest deployable release `1.2.1-beta3`, the refusal of older releases and of `v0.4.68`, the rollback guidance and the remaining gaps in `docs/source/02_instalace_nasazeni/nasazovani.rst` and `docs/source/12_zavislosti/github_actions.rst`; verify that the documentation check passes.
- [x] 5.6 Add `artifact-metadata: write` to the permissions of `build_publish_images` in `.github/workflows/publish_images.yml` (`:59-64`), which its caller in `.github/workflows/new-version.yml` (`:333-339`) already grants, so the attestation steps create their default storage records (observation O1 of the review of [ARUP-CAS/aiscr-webamcr#4572](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4572#pullrequestreview-6104632421); design.md, Attestation storage records); verify with a regression test in `scripts/test_pre_commit_actions_trust.py` that the job declares the permission and its caller grants it.

## 6. Third-party images

- [x] 6.1 Pin every third-party image in `docker-compose.yml` as `tag@digest` and align the consumer compose files with `python scripts/check_container_image_reference_parity.py --fix`; verify that a second run of the hook changes nothing and that `.github/dependabot.yml:97` still covers `docker-compose`.

## 7. Repository settings safe before merge

- [x] 7.1 *(admin)* Clear "Allow GitHub Actions to create and approve pull requests" (one setting for both; every fix pull request on `main`, `test` and this branch is opened with the pre-commit app token, which the setting does not govern), remove the app exemption from "Test branch rules" and delete the unused `DNS_RESOLVER`; nothing on `main` or `test` relies on them (checked on `origin/main` and `origin/test`). Verify each through the API.

## 8. Close-out

- [x] 8.1 Map every acceptance criterion of [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570) to evidence in this pull request or to a follow-up item in design.md (Issue criteria and PR boundary); verify that each criterion appears exactly once.
- [x] 8.2 Run `npm run openspec:validate`, `python -m unittest discover -s scripts -p 'test_pre_commit*.py' -v` and `pre-commit run --all-files`; verify that all three pass on the final tree.
- [x] 8.3 Update the rolling usage entry `.agents/reports/usage/usage-2026-11-29-harden-deployment-trust.md` with runtime, model, verification and close-out; verify that it carries the required labels.

## Workflow follow-up

Tracked in the follow-up checklist of [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570#issuecomment-7262571942), not in this change's task progress.

- `DEV`/`TEST` secrets (jhavrlant, vojtakus): store `SSH_KNOWN_HOST`, `SSH_PRIVATE_KEY_SERVER` and copies of `VPN_*` in both environments, with a newly generated TEST key pair whose public key is installed on the TEST host; then run `Run tests` from a branch, confirm that a job declared with `deployment: false` receives the `DEV` secrets (otherwise fall back to a plain declaration) and record the run.
- After the merge to `main`: first a release through `new-version.yml` with the credentials from `release`, whose `build_publish_images` jobs log `Storage record created` and no storage-record warning; then an approved TEST deployment of that release by verified digests, because releases up to `v2.0.0-alpha.2` run deployment scripts that ignore digests and pull by tag; a Docker Hub deployment of the new release by digest; a TEST deployment started from another branch failing before it receives secrets; refusal probes for `v0.4.68` and `1.2.0`; the first pre-commit fix pull request opened by `aiscr-pre-commit`; and a Docker Scout run on a pull request to `main`. Record each link. If the storage-record warning persists while the job's token lists `ArtifactMetadata: write`, set `create-storage-record: false` on the four attestation steps and remove the caller's `artifact-metadata: write` (design.md, Attestation storage records).
- Cleanup once those pass: delete the repository-level deployment secrets, `AISCR_AMCR_ACTIONS_KEY` and the Docker Hub write token, revoke the old app key and Docker Hub token, and remove the old TEST public key from the host.
- Production verification (jhavrlant): verify image attestations in `scripts/prod_deploy.sh` before a manual production pull, with the tool and network path still to be chosen, as a separate change.
- If vojtakus reports that a DEV-only VPN identity is possible, issue it, replace `VPN_*` in `DEV` with it and rotate the identity kept in `TEST`, because the earlier one was reachable from any branch.
- Archive `pin-github-actions` before this change: the MODIFIED delta of `deployment-automation` needs its main spec.
- When [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544) merges, confirm that the draft pull request now targets `test`; after a squash merge, rebase with `git rebase --onto test agents/codex/4394-pin-github-actions`.
- Sync specs or archive this change only on explicit instruction.

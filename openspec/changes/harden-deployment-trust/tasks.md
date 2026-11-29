# Tasks

Source: [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570).
Line references are to `00c68a561`. Tasks marked *(admin)* change repository
or organisation settings, and tasks marked *(live)* run against DEV, TEST,
production or a release; each needs its own approval in the apply phase. No
aiscr-management hub asset or configuration sync is involved; any future sync
needs a reviewed dry run first.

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
- [ ] 3.2 Switch `.github/workflows/pre_commit.yml` (`:283`) to the second app; verify *(live)* that a fix pull request is opened by that app and that its checks run.
- [x] 3.3 *(admin)* Create the `release` environment with a `main`-only branch policy and no reviewers, generate a new private key for `aiscr-amcr-actions` and a new Docker Hub write token and store both in `release`, keeping the repository-level copies for now; verify the environment's secret names and branch policy through the API.
- [x] 3.4 Declare `environment: {name: release, deployment: false}` on the `update_files` and `new_version` jobs of `.github/workflows/new-version.yml` and on `build_publish_images` in `.github/workflows/publish_images.yml`; verify with a regression test that only these jobs declare `release` and that every reference to the release key or the Docker Hub write token sits in one of them.
- [ ] 3.5 *(admin)* Create a read-only Docker Hub token for Docker Scout and switch `.github/workflows/docker_scout.yml` (`:37-38`) to it; verify *(live)* a Docker Scout run on a pull request to `main`, and record the narrowest working scope if read-only access does not suffice.
- [x] 3.6 Document the `release` environment, the two apps, the Docker Hub tokens and the Actions approval setting in `docs/source/12_zavislosti/github_actions.rst`; verify that the documentation check passes.

## 4. Deployment secrets in environments

- [ ] 4.1 *(admin)* Create `DEV` without branch policy or reviewers and `TEST` with a `main`-only policy, the designated deployers as required reviewers and self-review allowed; store `DEPLOYMENT_SERVER`, `SSH_KNOWN_HOST`, `SSH_PRIVATE_KEY_SERVER` and copies of `VPN_*` in both, with a newly generated TEST key pair whose public key is installed on the TEST host; verify the secret names and protection rules through the API.
- [x] 4.2 Declare `environment: ${{ inputs.environment }}` in `deployment.yml` and `environment: {name: DEV, deployment: false}` in `run-tests.yml`, switch both to the uniform secret names and remove the DEV/TEST selector expressions (`deployment.yml:43-44,114`); verify that the regression tests pin the new environment declarations and secret names.
- [ ] 4.3 *(live)* Run `Run tests` from the feature branch; verify that it receives the `DEV` secrets without approval, deploys and tests DEV, and record the run link. If secrets do not reach a job declared with `deployment: false`, fall back to a plain declaration and repeat.
- [x] 4.4 Update the secret list in `docs/source/02_instalace_nasazeni/nasazovani.rst` (`:107-115`) to the environments and document the model, the accepted risks and the rebase needed by older branches in `docs/source/12_zavislosti/github_actions.rst`; verify that the documentation check passes.

## 5. Release provenance

- [x] 5.1 In `deployment.yml`, after the tag checkout and before the VPN connection, refuse a tag whose commit is not an ancestor of `origin/main`; verify with a regression test on a fixture repository that a tag outside `main` fails before any VPN or SSH command and a tag on `main` passes.
- [x] 5.2 Before the VPN connection, verify the web, proxy and redis images of the selected registry with `gh attestation verify` pinned to `publish_images.yml` on `refs/heads/main` and record their digests; verify with a regression test using a stubbed `gh` that any failed verification stops before the VPN connection and that success yields three digests.
- [x] 5.3 Pass the digests through `ssh_command` and teach `scripts/ci_deployment/deploy_server.sh` and `scripts/prod_deploy.sh` (`:170-177,206`) to deploy `image@sha256:` references when digests are given; verify with execution tests that the stack receives digest references with digests and that the tag-only path still works for older scripts.
- [ ] 5.4 Add provenance verification before the pull to `scripts/prod_deploy.sh` for manual production deployment, with the tool chosen in the open question owned by jhavrlant; verify with an execution test that a failed verification stops before any pull without changing the stack, and record *(live)* one verified production deployment.
- [x] 5.5 Document the oldest deployable release `1.2.1-beta3`, the refusal of older releases and of `v0.4.68`, the rollback guidance and the remaining gaps in `docs/source/02_instalace_nasazeni/nasazovani.rst` and `docs/source/12_zavislosti/github_actions.rst`; verify that the documentation check passes.

## 6. Third-party images

- [x] 6.1 Pin every third-party image in `docker-compose.yml` as `tag@digest` and align the consumer compose files with `python scripts/check_container_image_reference_parity.py --fix`; verify that a second run of the hook changes nothing and that `.github/dependabot.yml:97` still covers `docker-compose`.

## 7. Cutover and verification on main

- [ ] 7.1 *(live)* After the change reaches `main`, run an approved TEST deployment of the current release and a TEST deployment started from another branch; verify that the first deploys by verified digests and the second fails before it receives secrets, and record both links.
- [ ] 7.2 *(live)* Run the refusal probes for `v0.4.68` and `1.2.0` and one Docker Hub deployment; verify that both probes fail before the VPN connection and that the Docker Hub attestations verify, and record the links.
- [ ] 7.3 *(live)* Publish a release through `new-version.yml` with the credentials from `release`; verify that the citation commit, the tag and the signed images are produced, and record the link.
- [ ] 7.4 *(admin)* Delete the repository-level deployment secrets, `DNS_RESOLVER`, `AISCR_AMCR_ACTIONS_KEY` and the Docker Hub write token, revoke the old app key and token, remove the old TEST public key from the host, remove the app exemption from "Test branch rules" and turn off pull request approval by GitHub Actions; verify each through the API or on the host.

## 8. Close-out

- [ ] 8.1 Reconcile every acceptance criterion of [ARUP-CAS/aiscr-webamcr#4570](https://github.com/ARUP-CAS/aiscr-webamcr/issues/4570) with its evidence link; verify that each criterion has a run, pull request or API record.
- [ ] 8.2 Run `npm run openspec:validate`, `python -m unittest discover -s scripts -p 'test_pre_commit*.py' -v` and `pre-commit run --all-files`; verify that all three pass on the final tree.
- [ ] 8.3 Update the rolling usage entry `.agents/reports/usage/usage-2026-11-29-harden-deployment-trust.md` with runtime, model, verification and close-out; verify that it carries the required labels.

## Workflow follow-up

- Archive `pin-github-actions` before this change: the MODIFIED delta of `deployment-automation` needs its main spec.
- When [ARUP-CAS/aiscr-webamcr#4544](https://github.com/ARUP-CAS/aiscr-webamcr/pull/4544) merges, confirm that the draft pull request now targets `test`; after a squash merge, rebase with `git rebase --onto test agents/codex/4394-pin-github-actions`.
- If vojtakus reports that a DEV-only VPN identity is possible, track it as separate work.
- Sync specs or archive this change only on explicit instruction.

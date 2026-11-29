"""Ověří neměnné odkazy na GitHub Actions a zachování jejich aktualizací."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from scripts.test_shell_utils import bash_executable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))
from generate_module_docs import (  # noqa: E402  # pylint: disable=wrong-import-position
    GITHUB_ACTIONS_END,
    action_nodes,
    action_reference_errors,
)

VPN_CONFIG = Path(".github/vpn/openvpn20_huldio_ci.ovpn")
VPN_SECRETS = {
    "VPN_CA_CRT": "ca-fixture",
    "VPN_USER_CRT": "cert-fixture",
    "VPN_USER_KEY": "key-fixture",
    "VPN_SECRET_USERNAME_PASSWORD": "pass'word\"$(printf INJECTION_CANARY >&2)`printf INJECTION_CANARY >&2`",
}
# Náhrada OpenVPN řeší --cd v pořadí argumentů a čte soubory z konfigurace jako skutečný klient.
OPENVPN_STUB = r"""set -euo pipefail
printf '%s\0' "$#" "$@" >> "$VPN_TRACE"
config=""
askpass=""
while (($#)); do
  case "$1" in
    --cd) cd -- "$2"; shift 2 ;;
    --config) config="$2"; shift 2 ;;
    --askpass) askpass="$2"; shift 2 ;;
    *) shift ;;
  esac
done
printf 'config=%s\n' "$config" > "$VPN_RESOLVED"
while read -r directive value || [[ -n "$directive" ]]; do
  value="${value%$'\r'}"
  case "$directive" in
    ca|cert|key) printf '%s=' "$directive" >> "$VPN_RESOLVED"; cat -- "$value" >> "$VPN_RESOLVED" ;;
  esac
done < "$config"
printf 'askpass=' >> "$VPN_RESOLVED"
cat -- "$askpass" >> "$VPN_RESOLVED"
"""


def vpn_expression_steps(steps):
    """Vrátí kroky VPN, jejichž shellový zdroj obsahuje výraz GitHub Actions.

    :param steps: Kroky jobu workflow.
    :return: Názvy kroků VPN s ``${{`` ve zdroji shellu.
    """
    return [step["name"] for step in steps if "VPN" in step.get("name", "") and "${{" in step.get("run", "")]


def tree_snapshot(path):
    """Zachytí obsah složky včetně cílů symbolických odkazů.

    :param path: Kořen sledované složky.
    :return: Slovník relativních cest na obsah souboru nebo cíl odkazu.
    """
    snapshot = {}
    for item in sorted(path.rglob("*")):
        key = item.relative_to(path).as_posix()
        if item.is_symlink():
            snapshot[key] = "link:" + os.readlink(item)
        elif item.is_file():
            snapshot[key] = item.read_bytes()
    return snapshot


class ActionReferenceTests(unittest.TestCase):
    """Záměrně poškodí odkazy a ověří odmítnutí i přesnou diagnostiku."""

    def workflow(self, reference, comment=" # v1.2.3"):
        """Sestaví malý workflow s jedním krokem.

        :param reference: Testovaný obsah položky ``uses``.
        :param comment: Text za odkazem na stejném řádku.
        :return: Zdroj YAML se známým číslem řádku volání.
        """
        return f"jobs:\n  test:\n    steps:\n      - uses: {reference}{comment}\n"

    def test_rejects_mutable_or_malformed_references(self):
        """Tagy, větve, zkrácené či nehexadecimální SHA musí selhat."""
        for ref in ("v1", "v1.2.3", "main", "a" * 7, "a" * 39, "a" * 41, "g" * 40):
            with self.subTest(ref=ref):
                errors = action_reference_errors(self.workflow(f"owner/action@{ref}"), "fixture.yml")
                self.assertEqual(len(errors), 1)
                self.assertIn("fixture.yml:4:", errors[0])
                self.assertIn("40-character SHA", errors[0])

    def test_requires_full_release_comment(self):
        """Samotné SHA a komentáře bez úplné verze nejsou přijaty."""
        for comment in ("", " # action", " # v1", " # v1.2", " # v1.2.3oops"):
            with self.subTest(comment=comment):
                errors = action_reference_errors(self.workflow("owner/action@" + "a" * 40, comment))
                self.assertEqual(len(errors), 1)
                self.assertIn("release version comment", errors[0])

    def test_accepts_pins_subpaths_quoted_values_and_local_calls(self):
        """Podporuje subpath akcí, uvozovky i lokální reusable workflow."""
        for reference in ("owner/action@" + "a" * 40, '"owner/action/subpath@' + "b" * 40 + '"'):
            with self.subTest(reference=reference):
                self.assertEqual(action_reference_errors(self.workflow(reference)), [])
        local = "jobs:\n  publish:\n    uses: ./.github/workflows/publish_images.yml\n"
        self.assertEqual(action_reference_errors(local), [])

    def test_ignores_comments_and_shell_uses_text(self):
        """Zakomentované kroky a podobný text v shellu nejsou závislosti."""
        text = "jobs:\n  test:\n    steps:\n      # - uses: owner/action@main\n      - run: |\n          uses: owner/action@main\n"
        self.assertEqual(action_reference_errors(text), [])

    def test_reusable_workflow_jobs_are_checked(self):
        """Externí reusable volání nezmizí při kontrole pouze kroků."""
        text = "jobs:\n  reuse:\n    uses: owner/repo/.github/workflows/build.yml@main\n"
        self.assertIn("workflow.yml:3:", action_reference_errors(text)[0])
        pinned = text.replace("@main", "@" + "a" * 40 + " # v1.2.3")
        self.assertEqual(action_reference_errors(pinned), [])

    def test_flow_mapping_comment_is_not_a_quoted_string(self):
        """Verze v jiném řetězci nenahradí skutečný komentář vydání."""
        reference = "owner/action@" + "a" * 40
        text = 'jobs: {test: {steps: [{uses: "' + reference + '", name: "# v1.2.3"}]}}'
        self.assertEqual(len(action_reference_errors(text)), 1)
        self.assertEqual(action_reference_errors(text + " # v1.2.3\n"), [])

    def test_repository_action_references(self):
        """Zkontroluje aktivní volání ve všech YAML workflow repozitáře."""
        paths = sorted(path for path in (ROOT / ".github/workflows").iterdir() if path.suffix in (".yml", ".yaml"))
        self.assertTrue(paths)
        errors = [
            error for path in paths for error in action_reference_errors(path.read_text(encoding="utf-8"), path.name)
        ]
        self.assertEqual(errors, [])

    def test_shared_flow_comment_is_rejected_for_steps_and_reusable_jobs(self):
        """Jeden komentář nesmí označit verzi dvou odlišných volání na řádku."""
        one, two = "owner/one@" + "a" * 40, "owner/two@" + "b" * 40
        for text in (
            f"jobs: {{test: {{steps: [{{uses: {one}}}, {{uses: {two}}}]}}}} # v1.2.3\n",
            f"jobs: {{one: {{uses: {one}}}, two: {{uses: {two}}}}} # v1.2.3\n",
        ):
            with self.subTest(text=text):
                errors = action_reference_errors(text, "flow.yml")
                self.assertTrue(errors)
                self.assertTrue(
                    all("flow.yml:1:" in error and "ambiguous release comment" in error for error in errors)
                )

    def test_duplicate_mapping_keys_fail_before_reference_traversal(self):
        """Duplicitní uses, jobs ani steps nesmí skrýt druhou závislost."""
        for text, line in (
            (self.workflow("owner/good@" + "a" * 40) + "        uses: owner/bad@main\n", 5),
            ("jobs: {}\njobs: {bad: {uses: owner/bad@main}}\n", 2),
            ("jobs:\n  test:\n    steps: []\n    steps: [{uses: owner/bad@main}]\n", 4),
        ):
            with self.subTest(text=text):
                errors = action_reference_errors(text, "duplicate.yml")
                self.assertEqual(len(errors), 1)
                self.assertIn(f"duplicate.yml:{line}: duplicate YAML key", errors[0])

    def test_dependabot_update_contract(self):
        """Zachová týdenní aktualizace do test a obě existující skupiny."""
        config = yaml.load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        actions = [item for item in config["updates"] if item["package-ecosystem"] == "github-actions"]
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["target-branch"], "test")
        self.assertEqual(actions[0]["schedule"]["interval"], "weekly")
        self.assertEqual(actions[0]["directory"], "/")
        self.assertIn("docker/*", actions[0]["groups"]["docker-actions"]["patterns"])
        self.assertIn("actions/attest*", actions[0]["groups"]["attest"]["patterns"])
        workflow = yaml.load(
            (ROOT / ".github/workflows/pre_commit.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )
        tests = next(step for step in workflow["jobs"]["pre-commit"]["steps"] if step.get("id") == "tests")
        self.assertIn("-p 'test_pre_commit*.py'", tests["run"])

    def test_registry_covers_retained_third_party_actions(self):
        """Nová third-party závislost bez záznamu registru neprojde kontrolou."""
        third_party = set()
        for path in (ROOT / ".github/workflows").iterdir():
            if path.suffix not in (".yml", ".yaml"):
                continue
            for node in action_nodes(yaml.compose(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)):
                if not node.value.startswith(("./", "actions/", "github/")):
                    third_party.add(node.value.rsplit("@", 1)[0])
        page = (ROOT / "docs/source/12_zavislosti/github_actions.rst").read_text(encoding="utf-8")
        rationale = page.split(GITHUB_ACTIONS_END, 1)[1]
        registered = third_party.intersection(re.findall(r"``([^`]+)``", rationale))
        self.assertEqual(third_party, registered)
        index = (ROOT / "docs/source/12_zavislosti/index.rst").read_text(encoding="utf-8")
        self.assertIn("   github_actions\n", index)

    def test_retained_scanning_and_signing_calls(self):
        """Převod pinů zachová dvě Trivy volání a instalátor Cosign."""
        path = ROOT / ".github/workflows/publish_images.yml"
        calls = [node.value.rsplit("@", 1)[0] for node in action_nodes(yaml.compose(path.read_text(encoding="utf-8")))]
        self.assertEqual(calls.count("aquasecurity/trivy-action"), 2)
        self.assertEqual(calls.count("sigstore/cosign-installer"), 1)

    def test_shared_ssh_helper_and_dev_serialization(self):
        """Oba SSH kroky používají společné uvozování a DEV operace sdílejí zámek."""
        workflows = [
            yaml.load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
            for name in ("run-tests.yml", "deployment.yml")
        ]
        tests, deployment = workflows
        test_group = tests["concurrency"]["group"]
        deployment_group = deployment["concurrency"]["group"]
        for deploy_enabled in (True, False):
            with self.subTest(deploy_enabled=deploy_enabled):
                self.assertEqual(test_group, deployment_group.replace("${{ inputs.environment }}", "DEV"))
                self.assertNotEqual(test_group, deployment_group.replace("${{ inputs.environment }}", "TEST"))
        for workflow, helper in zip(
            workflows, ("scripts/ssh_arguments.sh", ".workflow-source/scripts/ssh_arguments.sh"), strict=True
        ):
            self.assertEqual(workflow["concurrency"]["cancel-in-progress"], "false")
            calls = [
                step["run"]
                for job in workflow["jobs"].values()
                for step in job["steps"]
                if 'ssh "amcr@$DEPLOYMENT_SERVER"' in step.get("run", "")
            ]
            self.assertEqual(len(calls), 1)
            self.assertIn(f'source "$GITHUB_WORKSPACE/{helper}"', calls[0])
            self.assertIn('remote_command="$(ssh_command ', calls[0])
            self.assertNotIn("shell_quote()", calls[0])
            self.assertNotIn("date_stamp", calls[0])


class CredentialScopeTests(unittest.TestCase):
    """Ověří, že přihlašovací údaje vydání a aplikace pre-commit čtou jen jejich joby."""

    RELEASE_SECRETS = ("AISCR_AMCR_ACTIONS_KEY", "DOCKER_HUB_TOKEN")
    RELEASE_JOBS = {
        ("new-version.yml", "update_files"),
        ("new-version.yml", "new_version"),
        ("publish_images.yml", "build_publish_images"),
    }

    def jobs(self):
        """Načte všechny joby všech workflow.

        :return: Trojice názvu souboru, identifikátoru jobu a jeho definice.
        """
        for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
            workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
            for job_id, job in workflow["jobs"].items():
                yield path.name, job_id, job

    def test_release_credentials_stay_in_release_jobs(self):
        """Jen joby vydání deklarují release a jen ony čtou klíč vydání nebo zapisovací token Docker Hub."""
        declared, readers = set(), set()
        for name, job_id, job in self.jobs():
            environment = job.get("environment")
            if isinstance(environment, dict) and environment.get("name") == "release":
                declared.add((name, job_id))
                self.assertEqual(environment.get("deployment"), "false", (name, job_id))
            text = json.dumps(job)
            if any(f"secrets.{secret}" in text for secret in self.RELEASE_SECRETS):
                readers.add((name, job_id))
        self.assertEqual(declared, self.RELEASE_JOBS)
        self.assertEqual(readers, self.RELEASE_JOBS)

    def test_deployment_jobs_read_uniform_secrets_from_their_environment(self):
        """Nasazení volí prostředí podle vstupu, testy DEV čtou DEV a žádný job nečte secret s příponou prostředí."""
        jobs = {(name, job_id): job for name, job_id, job in self.jobs()}
        deployment = jobs[("deployment.yml", "deployment")]
        tests = jobs[("run-tests.yml", "deployment")]
        self.assertEqual(deployment["environment"], "${{ inputs.environment }}")
        workflow = yaml.load(
            (ROOT / ".github/workflows/deployment.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )
        self.assertEqual(workflow["on"]["workflow_dispatch"]["inputs"]["environment"]["options"], ["DEV", "TEST"])
        self.assertEqual(tests["environment"], {"name": "DEV", "deployment": "false"})
        allowed = {
            "DEPLOYMENT_SERVER",
            "SSH_KNOWN_HOST",
            "SSH_PRIVATE_KEY_SERVER",
            "VPN_CA_CRT",
            "VPN_USER_CRT",
            "VPN_USER_KEY",
            "VPN_SECRET_USERNAME_PASSWORD",
        }
        for job in (deployment, tests):
            names = set(re.findall(r"secrets\.([A-Z0-9_]+)", json.dumps(job)))
            self.assertEqual(names, allowed)
        for name, job_id, job in self.jobs():
            self.assertIsNone(re.search(r"secrets\.[A-Z0-9_]+_(DEV|TEST)\b", json.dumps(job)), (name, job_id))

    def test_pre_commit_fixes_and_scout_use_their_own_credentials(self):
        """Opravné PR mintuje aplikace pre-commit a Docker Scout čte samostatný token mimo prostředí."""
        jobs = {(name, job_id): job for name, job_id, job in self.jobs()}
        login = next(step for step in jobs[("pre_commit.yml", "pre-commit")]["steps"] if step.get("id") == "app-token")
        self.assertEqual(login["with"]["client-id"], "${{ vars.AISCR_PRECOMMIT_CLIENT_ID }}")
        self.assertEqual(login["with"]["private-key"], "${{ secrets.AISCR_PRECOMMIT_KEY }}")
        scout = jobs[("docker_scout.yml", "create-report")]
        self.assertNotIn("environment", scout)
        self.assertIn("secrets.DOCKER_SCOUT_TOKEN", json.dumps(scout))
        readers = {key for key, job in jobs.items() if "secrets.AISCR_PRECOMMIT_KEY" in json.dumps(job)}
        self.assertEqual(readers, {("pre_commit.yml", "pre-commit")})

    def test_publishing_job_may_create_attestation_storage_records(self):
        """Publikační job deklaruje artifact-metadata: write a volající job vydání mu ho předává."""
        jobs = {(name, job_id): job for name, job_id, job in self.jobs()}
        caller = jobs[("new-version.yml", "docker_deploy")]
        self.assertEqual(caller["uses"], "./.github/workflows/publish_images.yml")
        for key in (("new-version.yml", "docker_deploy"), ("publish_images.yml", "build_publish_images")):
            self.assertEqual(jobs[key]["permissions"].get("artifact-metadata"), "write", key)


class SSHTestCase(unittest.TestCase):
    """Připraví izolované prostředí pro skutečný agent a náhrady síťových operací."""

    def setUp(self):
        """Připraví dočasný klíč a náhrady pouze vzdálených operací."""
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT"))))
        self.bash = bash_executable()
        self.assertIsNotNone(self.bash, "Bash is required for SSH-agent regression tests")
        workflow = yaml.load(
            (ROOT / ".github/workflows/run-tests.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )
        steps = workflow["jobs"]["deployment"]["steps"]
        self.setup = next(step for step in steps if step.get("id") == "ssh-agent")
        self.cleanup = next(step for step in steps if step.get("name") == "Stop SSH agent")
        self.remote = next(step["run"] for step in steps if step.get("name") == "SSH deployment a testy")
        self.results = next(step["run"] for step in steps if step.get("id") == "test-result")
        self.assertEqual(self.cleanup["if"], "always()")
        self.assertEqual(self.setup["env"]["SSH_PRIVATE_KEY"], "${{ secrets.SSH_PRIVATE_KEY_SERVER }}")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.runner_temp = self.root / "runner-temp"
        self.runner_temp.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.state = self.root / "github-env"
        self.state.write_text("", encoding="utf-8")
        executable = self.run_shell("command -v ssh-agent")
        self.assertEqual(executable.returncode, 0, executable.stderr)
        self.agent_executable = executable.stdout.strip()
        self.write_tool(
            "ssh-agent",
            'output="$("$REAL_SSH_AGENT" "$@")"\nstatus=$?\n'
            'if [[ "$*" == "-s" ]]; then printf "%s\\n" "$output" > "$AGENT_TRACE"; fi\n'
            'printf "%s\\n" "$output"\nexit "$status"\n',
        )
        self.write_tool(
            "ssh",
            'ssh-add -l >> "$FINGERPRINTS" || exit $?\n'
            'printf "ssh\\n" >> "$CLIENT_TRACE"\ncat > /dev/null\nexit "${CLIENT_EXIT:-0}"\n',
        )
        self.write_tool(
            "scp",
            'ssh-add -l >> "$FINGERPRINTS" || exit $?\n'
            'printf "scp\\n" >> "$CLIENT_TRACE"\n'
            'if [[ "${CLIENT_EXIT:-0}" != "0" ]]; then exit "$CLIENT_EXIT"; fi\n'
            'name="${1##*/}"\ncp "$REMOTE_RESULTS/$name" "$2"\n',
        )
        self.write_tool("python3", 'exec "$PYTHON_TEST_EXE" "$@"\n')
        self.remote_results = self.root / "remote-results"
        self.remote_results.mkdir()
        self.result_fixture(b"PASSED=1\nFAILED=0\n")
        self.addCleanup(self.release_agent)
        key = self.run_shell('ssh-keygen -q -t ed25519 -N "" -C actions-trust-test -f "$KEY_PATH"')
        self.assertEqual(key.returncode, 0, key.stderr)
        self.private_key = (self.root / "identity").read_text(encoding="utf-8")

    def result_fixture(self, content, identity="123-1", state="completed", code=0, mode="konkretni", number="42"):
        """Připraví nezávisle sestavený vzdálený balík s kontrolními otisky.

        :param content: Bajty číselného souhrnu.
        :param identity: Identita pokusu.
        :param state: Stav výsledku.
        :param code: Návratový kód testů.
        :param mode: Režim výběru.
        :param number: Číslo testu.
        """
        files = {}
        if state != "error":
            files["test_summary.env"] = content
        if state == "completed":
            files["results.xlsx"] = b"test-result"
        for name, value in files.items():
            (self.remote_results / name).write_bytes(value)
        numeric = dict(re.findall(rb"(?m)^(PASSED|FAILED)=([0-9]+)\r?$", content))
        passed, failed = int(numeric.get(b"PASSED", b"1")), int(numeric.get(b"FAILED", b"0"))
        counts = dict(total=passed + failed, passed=passed, failed=failed, skipped=0, expected_failures=0)
        record = dict(
            version=2,
            attempt_id=identity,
            mode=mode,
            number=number,
            state=state,
            exit_code=code,
            spreadsheet_required=state == "completed",
            message="fixture",
            counts=None if state == "error" else counts,
            files={name: hashlib.sha256(value).hexdigest() for name, value in files.items()},
        )
        (self.remote_results / "outcome.json").write_text(json.dumps(record), encoding="utf-8")

    def write_tool(self, name, body):
        """Vytvoří klienta, který místo síťového připojení ověří identitu agenta.

        :param name: Název příkazu v izolovaném PATH.
        :param body: Shellové tělo testovací náhrady.
        """
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        path.chmod(0o755)

    def run_shell(self, script, **values):
        """Spustí shell bez zděděného uživatelského agenta a vzdálené sítě.

        :param script: Skutečný blok workflow nebo kontrolní shellový příkaz.
        :param values: Proměnné předané pouze tomuto testovacímu kroku.
        :return: Výsledek procesu s odděleným stdout a stderr.
        """
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in ("SSH_AUTH_SOCK", "SSH_AGENT_PID", "SSH_PRIVATE_KEY")
        }
        environment.update(
            GITHUB_ENV=self.state.as_posix(),
            GITHUB_OUTPUT=(self.root / "outputs").as_posix(),
            GITHUB_STEP_SUMMARY=(self.root / "summary").as_posix(),
            TEST_BIN=self.bin.as_posix(),
            HOME=self.home.as_posix(),
            GITHUB_WORKSPACE=ROOT.as_posix(),
            RUNNER_TEMP=self.runner_temp.as_posix(),
            PYTHON_TEST_EXE=Path(sys.executable).as_posix(),
            REMOTE_RESULTS=(self.root / "remote-results").as_posix(),
            KEY_PATH=(self.root / "identity").as_posix(),
            AGENT_TRACE=(self.root / "agent-start").as_posix(),
            CLIENT_TRACE=(self.root / "clients").as_posix(),
            FINGERPRINTS=(self.root / "fingerprints").as_posix(),
            REAL_SSH_AGENT=getattr(self, "agent_executable", ""),
            NASADIT="false",
            TEST_MOD="konkretni",
            TEST_CISLO="42",
            REF_NAME="agents/codex/test-fixture",
            REF_TYPE="branch",
            SERVER_ROOT=self.root.as_posix(),
            DEP_SCRIPT="deploy fixture.sh",
            TEST_SCRIPT="test fixture.sh",
            ATTEMPT_ID="123-1",
            DEPLOYMENT_SERVER="test-fixture",
            SSH_KNOWN_HOST="test-fixture-known-host",
            GIT_TAG="v1.2.3",
            IMAGE_TAG="1.2.3",
            DEPLOYMENT_SOURCE="GitHub",
            OPERATIONS=(self.root / "operations").as_posix(),
            WEB_DIGEST="sha256:" + "1" * 64,
            PROXY_DIGEST="sha256:" + "2" * 64,
            REDIS_DIGEST="sha256:" + "3" * 64,
        )
        environment.update(values)
        prefix = (
            'test_bin="$TEST_BIN"\n'
            'if command -v cygpath > /dev/null 2>&1; then test_bin="$(cygpath -u "$test_bin")"; fi\n'
            'export PATH="$test_bin:$PATH"\n'
        )
        return subprocess.run(
            [self.bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", prefix + script],
            cwd=self.root,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=20,
        )

    def release_agent(self):
        """Ukončí pouze testem vytvořený agent i při selhání assertion."""
        if (self.root / "agent-start").is_file():
            self.run_shell('eval "$(cat "$AGENT_TRACE")" > /dev/null\n' + self.cleanup["run"])

    def workflow_source(self, steps):
        """Ověří checkout revize workflow a vrátí soubory, které z ní deployment čte.

        :param steps: Kroky deployment workflow.
        :return: Cílová složka checkoutu a relativní cesty jeho sparse checkoutu.
        """
        checkout = next(step for step in steps if step.get("id") == "checkout-workflow-source")
        release = next(step for step in steps if step.get("with", {}).get("ref", "").startswith("refs/tags/"))
        self.assertEqual(checkout["uses"], release["uses"])
        self.assertEqual(release["with"]["ref"], "refs/tags/${{ steps.normalize-tag.outputs.git_tag }}")
        self.assertEqual(checkout["with"]["ref"], "${{ github.workflow_sha }}")
        self.assertEqual(checkout["with"]["persist-credentials"], "false")
        self.assertEqual(checkout["with"]["sparse-checkout-cone-mode"], "false")
        files = [Path(line) for line in checkout["with"]["sparse-checkout"].split()]
        self.assertIn(Path("scripts/ssh_arguments.sh"), files)
        return checkout["with"]["path"], files

    def deployment_workspace(self, steps, tag, helper=True, tag_has_helper=False):
        """Připraví dvě oddělené složky podle deklarace checkoutu v deployment workflow.

        :param steps: Kroky deployment workflow.
        :param tag: Název testovaného tagu.
        :param helper: Zda jsou dostupné soubory z revize workflow.
        :param tag_has_helper: Zda stejné soubory obsahuje také tag.
        :return: Kořen lokálního checkoutu tagu.
        """
        source, files = self.workflow_source(steps)
        workspace = self.root / tag
        workspace.mkdir(exist_ok=True)
        for relative in files:
            for parent, available in ((workspace / source, helper), (workspace, tag_has_helper)):
                path = parent / relative
                if available:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes((ROOT / relative).read_bytes())
        return workspace.as_posix()

    def agent_environment(self):
        """Načte proměnné, které by GitHub přenesl do samostatného kroku.

        :return: Socket a PID načtené ze skutečného souboru GITHUB_ENV.
        """
        return dict(line.split("=", 1) for line in self.state.read_text(encoding="utf-8").splitlines())

    def workflow_script(self, script):
        """Nahradí vstupy GitHub Actions bez změny řízení SSH kroku.

        Domovská složka je pro každý test dočasná, takže ``known_hosts`` zapisuje sdílený pomocník mimo uživatelský profil.

        :param script: Zdroj shellového kroku se vstupy GitHub Actions.
        :return: Blok workflow se syntetickým hostem.
        """
        context = {"secrets.DEPLOYMENT_SERVER": "test-fixture"}
        return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", lambda match: context[match.group(1)], script)

    def assert_trusted_host(self, lines):
        """Ověří záznamy hostitele a na POSIX i oprávnění 700 a 644.

        :param lines: Očekávané řádky souboru ``known_hosts``.
        """
        ssh_dir = self.home / ".ssh"
        self.assertEqual((ssh_dir / "known_hosts").read_text(encoding="utf-8").splitlines(), lines)
        if os.name != "nt":
            self.assertEqual(ssh_dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual((ssh_dir / "known_hosts").stat().st_mode & 0o777, 0o644)

    def assert_agent_stopped(self):
        """Ověří nedostupnost zaznamenaného socketu po skutečném úklidu."""
        status = self.run_shell('eval "$(cat "$AGENT_TRACE")" > /dev/null\nssh-add -l')
        self.assertEqual(status.returncode, 2, status.stdout + status.stderr)


class SSHAgentTests(SSHTestCase):
    """Spustí skutečný agent a shell workflow s izolovanými SSH/SCP klienty."""

    def test_identity_survives_ssh_and_scp_steps_then_cleanup(self):
        """Klíč s CRLF funguje pro SSH a výsledková SCP bez opětovného načtení."""
        setup = self.run_shell(self.setup["run"], SSH_PRIVATE_KEY=self.private_key.replace("\n", "\r\n"))
        self.assertEqual(setup.returncode, 0, setup.stderr)
        self.assert_trusted_host(["test-fixture-known-host"])
        state = self.agent_environment()
        self.assertEqual(set(state), {"SSH_AUTH_SOCK", "SSH_AGENT_PID"})
        self.assertNotIn("PRIVATE KEY", setup.stdout + setup.stderr + self.state.read_text(encoding="utf-8"))
        remote = self.run_shell(self.workflow_script(self.remote), **state)
        self.assertEqual(remote.returncode, 0, remote.stderr)
        results = self.run_shell(self.workflow_script(self.results), **state)
        self.assertEqual(results.returncode, 0, results.stderr)
        self.assertEqual((self.root / "clients").read_text(encoding="utf-8").splitlines(), ["ssh", "scp", "scp", "scp"])
        fingerprints = (self.root / "fingerprints").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(fingerprints), 4)
        self.assertEqual(len(set(fingerprints)), 1)
        self.assertEqual((self.root / "outputs").read_text(encoding="utf-8"), "ARTIFACTS=true\n")
        self.assertIn("| ✅ Prošlo | 1 |", (self.root / "summary").read_text(encoding="utf-8"))
        cleanup = self.run_shell(self.cleanup["run"], **state)
        self.assertEqual(cleanup.returncode, 0, cleanup.stderr)
        self.assert_agent_stopped()

    def test_invalid_key_fails_without_persisting_or_logging_it(self):
        """Neplatný klíč zastaví inicializaci a trap odstraní vytvořený agent."""
        secret = "invalid-test-key-that-must-not-appear"
        result = self.run_shell(self.setup["run"], SSH_PRIVATE_KEY=secret)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertEqual(self.state.read_text(encoding="utf-8"), "")
        self.assertFalse((self.root / "clients").exists())
        self.assert_agent_stopped()

    def test_cleanup_after_remote_or_result_failure(self):
        """Stejný always cleanup ukončí agent po chybě SSH i SCP."""
        for script in (self.workflow_script(self.remote), self.workflow_script(self.results)):
            with self.subTest(script=script.splitlines()[0]):
                setup = self.run_shell(self.setup["run"], SSH_PRIVATE_KEY=self.private_key)
                self.assertEqual(setup.returncode, 0, setup.stderr)
                state = self.agent_environment()
                failed = self.run_shell(script, CLIENT_EXIT="7", **state)
                self.assertNotEqual(failed.returncode, 0)
                cleanup = self.run_shell(self.cleanup["run"], **state)
                self.assertEqual(cleanup.returncode, 0, cleanup.stderr)
                self.assert_agent_stopped()
                self.state.write_text("", encoding="utf-8")

    def test_cleanup_is_safe_when_setup_did_not_run(self):
        """Chyba VPN před inicializací nesmí poškodit cizí agent."""
        cleanup = self.run_shell(self.cleanup["run"])
        self.assertEqual(cleanup.returncode, 0, cleanup.stderr)


class SSHHelperTests(SSHTestCase):
    """Spustí sdílený pomocník SSH samostatně, se skutečným agentem a dočasným domovem."""

    helper = 'source "$GITHUB_WORKSPACE/scripts/ssh_agent.sh"\n'
    trap = "trap 'ssh-agent -k > /dev/null 2>&1 || true' EXIT\n"

    def test_load_key_strips_carriage_returns(self):
        """Klíč s CRLF se načte do agenta, který volající uklidí svým trapem."""
        result = self.run_shell(
            self.helper + self.trap + 'ssh_agent_load_key "fixture error"\nssh-add -l > "$FINGERPRINTS"\n',
            SSH_PRIVATE_KEY=self.private_key.replace("\n", "\r\n"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("actions-trust-test", (self.root / "fingerprints").read_text(encoding="utf-8"))
        self.assertNotIn("PRIVATE KEY", result.stdout + result.stderr)
        self.assert_agent_stopped()

    def test_invalid_key_reports_annotation_and_caller_trap_stops_agent(self):
        """Neplatný klíč vrátí chybu s anotací, bez obsahu klíče, a trap volajícího agent ukončí."""
        secret = "invalid-helper-key-that-must-not-appear"
        result = self.run_shell(
            self.helper + self.trap + 'ssh_agent_load_key "fixture error"\necho UNREACHABLE\n', SSH_PRIVATE_KEY=secret
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("::error::fixture error", result.stdout)
        self.assertNotIn("UNREACHABLE", result.stdout)
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assert_agent_stopped()

    def test_trust_host_appends_with_restricted_modes(self):
        """Záznam hostitele se připojí a nastaví 700 pro složku i 644 pro soubor, i když složka existovala volněji."""
        (self.home / ".ssh").mkdir(mode=0o755)
        result = self.run_shell(self.helper + 'ssh_trust_host "$SSH_KNOWN_HOST"\nssh_trust_host "second host"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_trusted_host(["test-fixture-known-host", "second host"])

    def test_workflows_load_keys_and_hosts_only_through_the_helper(self):
        """Žádný krok obou workflow nenačítá klíč ani nezapisuje host mimo sdílený pomocník."""
        for name in ("deployment", "run-tests"):
            with self.subTest(workflow=name):
                steps = yaml.load(
                    (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
                )["jobs"]["deployment"]["steps"]
                runs = [step.get("run", "") for step in steps]
                self.assertEqual(sum("ssh_agent_load_key" in run for run in runs), 1)
                self.assertEqual(sum('ssh_trust_host "$SSH_KNOWN_HOST"' in run for run in runs), 1)
                for run in runs:
                    for inline in ("ssh-agent -s", "ssh-add", "known_hosts", ".ssh"):
                        self.assertNotIn(inline, run)


class SummaryResultTests(SSHTestCase):
    """Ověří skutečný výsledkový krok, aktuální identitu a publikaci až po ověření."""

    def setUp(self):
        """Připraví skutečný jednorázový agent a izolované klienty."""
        super().setUp()
        setup = self.run_shell(self.setup["run"], SSH_PRIVATE_KEY=self.private_key)
        self.assertEqual(setup.returncode, 0, setup.stderr)
        self.agent_state = self.agent_environment()
        self.output = self.root / "outputs"
        self.summary = self.root / "summary"
        self.invocations = 0

    def execute_result(self, content, *, state="completed", code=0, edit=None):
        """Spustí nezměněný krok s jedním samostatným výsledkem.

        :param content: Souhrn simulovaného vzdáleného pokusu.
        :param state: Stav pokusu.
        :param code: Návratový kód testů.
        :param edit: Volitelná mutace vzdáleného balíku.
        :return: Výsledek skutečného shellového kroku.
        """
        self.invocations += 1
        identity = f"123-{self.invocations}"
        mode, number = ("neuspesne", "") if state == "no-tests" else ("konkretni", "42")
        self.result_fixture(content, identity, state, code, mode, number)
        if edit:
            edit()
        self.output.write_text("existing-output\n", encoding="utf-8")
        self.summary.write_text("existing-summary\n", encoding="utf-8")
        result = self.run_shell(
            self.workflow_script(self.results),
            ATTEMPT_ID=identity,
            TEST_MOD=mode,
            TEST_CISLO=number,
            **self.agent_state,
        )
        self.assertEqual(list(self.runner_temp.iterdir()), [])
        return result

    def assert_rejected(self, content, edit=None):
        """Ověří neúspěch bez publikovaných částečných výstupů.

        :param content: Neplatný souhrn.
        :param edit: Mutace balíku.
        :return: Neúspěšný výsledek kroku.
        """
        result = self.execute_result(content, edit=edit)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("SUMMARY_CANARY", result.stdout + result.stderr)
        self.assertNotIn("::error::Selhalo", result.stdout + result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "existing-output\n")
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "existing-summary\n")
        return result

    def test_valid_counts_preserve_reporting_and_failure_status(self):
        """Pořadí, CRLF, poslední řádek a úvodní nuly zachovají výsledek."""
        for content, passed, failed in (
            (b"PASSED=1\nFAILED=0\n", "1", "0"),
            (b"FAILED=2\nPASSED=0\n", "0", "2"),
            (b"PASSED=12\r\nFAILED=3\r\n", "12", "3"),
            (b"FAILED=0\r\nPASSED=4", "4", "0"),
            (b"PASSED=7\nFAILED=1", "7", "1"),
            (b"PASSED=0008\nFAILED=0000\n", "8", "0"),
            (b"FAILED=0009\nPASSED=000\n", "0", "9"),
            (b"PASSED=" + b"9" * 40 + b"\nFAILED=1\n", "9" * 40, "1"),
        ):
            with self.subTest(content=content):
                result = self.execute_result(content, code=int(int(failed) > 0))
                self.assertEqual(result.returncode, int(int(failed) > 0), result.stderr)
                annotations = [line for line in result.stdout.splitlines() if line.startswith("::error::Selhalo")]
                self.assertEqual(annotations, [f"::error::Selhalo {failed} testů"] if int(failed) else [])
                output = self.output.read_text(encoding="utf-8")
                self.assertEqual(output, "existing-output\nARTIFACTS=true\n")
                report = self.summary.read_text(encoding="utf-8")
                self.assertIn(f"| ✅ Prošlo | {passed} |", report)
                self.assertIn(f"| ❌ Selhalo | {failed} |", report)
                bundle = self.root / f"test-results/123-{self.invocations}"
                self.assertEqual(
                    {path.name for path in bundle.iterdir()}, {"outcome.json", "test_summary.env", "results.xlsx"}
                )
                self.assertEqual((bundle / "results.xlsx").read_bytes(), b"test-result")

    def test_noop_and_error_are_explicit_and_cannot_reuse_spreadsheet(self):
        """No-op nemá starý artefakt; chyba nikdy nemá úspěšné nulové počty."""
        result = self.execute_result(b"PASSED=0\nFAILED=0\n", state="no-tests")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "existing-output\nARTIFACTS=true\n")
        self.assertIn("stav: `no-tests`", self.summary.read_text(encoding="utf-8"))
        self.assertFalse((self.root / f"test-results/123-{self.invocations}/results.xlsx").exists())
        result = self.execute_result(b"", state="error", code=1)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("::error::Selhalo", result.stdout + result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "existing-output\nARTIFACTS=true\n")
        report = self.summary.read_text(encoding="utf-8")
        self.assertIn("stav: `error`", report)
        self.assertNotIn("| Stav | Počet |", report)
        self.assert_rejected(b"PASSED=0\nFAILED=0\n")

    def test_error_cause_is_reported_once_as_escaped_data(self):
        """Příčina chyby je v souhrnu i v jediné anotaci a nespustí další příkaz workflow."""

        def set_message(message):
            """Vrátí mutaci, která do vzdáleného výsledku zapíše danou příčinu.

            :param message: Zapisovaná zpráva výsledku.
            :return: Funkce měnící ``outcome.json`` před stažením.
            """

            def edit():
                """Přepíše zprávu ve vzdáleném ``outcome.json``."""
                path = self.remote_results / "outcome.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                record["message"] = message
                path.write_text(json.dumps(record), encoding="utf-8")

            return edit

        cause = "Chyba testovacího běhu (publication): ValueError: 100% hotovo ``kód`` ::warning::canary"
        result = self.execute_result(b"", state="error", code=1, edit=set_message(cause))
        self.assertEqual(result.returncode, 1, result.stderr)
        commands = [line for line in (result.stdout + result.stderr).splitlines() if line.startswith("::")]
        self.assertEqual(commands, ["::error::" + cause.replace("%", "%25")])
        report = self.summary.read_text(encoding="utf-8")
        self.assertIn(f"Příčina: ``` {cause} ```", report)
        result = self.execute_result(b"", state="error", code=1, edit=set_message("first\n::warning::canary"))
        self.assertNotEqual(result.returncode, 0)
        output = result.stdout + result.stderr
        self.assertFalse([line for line in output.splitlines() if line.startswith("::warning::")], output)
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "existing-summary\n")

    def test_malformed_binary_and_command_summaries_publish_nothing(self):
        """Celé neplatné souhrny i příkazové canary jsou data a nezveřejní nic."""
        for content in (
            b"",
            b"PASSED=1\n",
            b"FAILED=0\n",
            b"PASSED=1\nPASSED=2\nFAILED=0\n",
            b"PASSED=1\nFAILED=0\nFAILED=1\n",
            b"PASSED=1\nFAILED=0\nOTHER=2\n",
            b"PASSED=1\nFAILED=0\n\n",
            b"PASSED=1\nFAILED=0\n" + b"x" * 4097,
            b"\nPASSED=1\nFAILED=0\n",
            b"PASSED=\nFAILED=0\n",
            b"PASSED=1\nFAILED=-1\n",
            b"PASSED=1.5\nFAILED=0\n",
            b"PASSED=0x10\nFAILED=0\n",
            b"PASSED=1e2\nFAILED=0\n",
            b" PASSED=1\nFAILED=0\n",
            b"PASSED=1 \nFAILED=0\n",
            b'PASSED="1"\nFAILED=0\n',
            b"PASSED=1 # count\nFAILED=0\n",
            b"export PASSED=1\nFAILED=0\n",
            b"passed=1\nFAILED=0\n",
            b"PASSED=1\x00\nFAILED=0\n",
            b"PASSED=1\nFAILED=0\n\x00",
            b"PASSED=1\nFAILED=\xff\n",
            b"PASSED=1\nFAILED=0\nprintf SUMMARY_CANARY >&2\n",
            b"PASSED=$(printf SUMMARY_CANARY >&2; printf 1)\nFAILED=0\n",
            b"PASSED=1\nFAILED=" + bytes([96]) + b"printf SUMMARY_CANARY >&2; printf 0" + bytes([96]) + b"\n",
        ):
            with self.subTest(content=content):
                self.assert_rejected(content)

    def test_old_only_missing_mixed_and_malicious_outcomes_are_rejected(self):
        """Identita, chybějící soubory a nebezpečné cesty selžou před publikací."""
        path = self.remote_results / "outcome.json"

        def mutate(**changes):
            """Změní metadata vzdáleného výsledku.

            :param changes: Přepsaná pole.
            """
            data = json.loads(path.read_text(encoding="utf-8"))
            data.update(changes)
            path.write_text(json.dumps(data), encoding="utf-8")

        for edit in (
            lambda: path.unlink(),
            lambda: mutate(attempt_id="old-1"),
            lambda: mutate(mode="vsechny", number=""),
            lambda: mutate(files={"../outside": "a" * 64}),
            lambda: mutate(state="$(printf SUMMARY_CANARY)"),
            lambda: (self.remote_results / "test_summary.env").unlink(),
            lambda: (self.remote_results / "results.xlsx").write_bytes(b"another-attempt"),
        ):
            with self.subTest(edit=edit):
                self.assert_rejected(b"PASSED=1\nFAILED=0\n", edit)

    def test_summary_rejection_still_allows_unconditional_agent_cleanup(self):
        """Chyba validace ponechá always úklidu možnost ukončit agent."""
        self.assert_rejected(b"PASSED=1\nFAILED=0\nUNKNOWN=1\n")
        cleanup = self.run_shell(self.cleanup["run"], **self.agent_state)
        self.assertEqual(cleanup.returncode, 0, cleanup.stderr)
        self.assert_agent_stopped()

    def test_expected_failure_only_counts_and_counter_corruption(self):
        """Skutečný workflow přijme očekávané selhání, ale odmítne rozporná metadata."""

        def expected_only():
            """Doplní nezávislé kategorie skutečně provedeného expected-failure běhu."""
            path = self.remote_results / "outcome.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            record["counts"] = dict(total=2, passed=0, failed=0, skipped=0, expected_failures=2)
            path.write_text(json.dumps(record), encoding="utf-8")

        result = self.execute_result(b"PASSED=0\nFAILED=0\n", edit=expected_only)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "existing-output\nARTIFACTS=true\n")
        self.assertIn("| Očekávaná selhání | 2 |", self.summary.read_text(encoding="utf-8"))
        for edit_counts in (
            dict(total=1, passed=1, failed=0, skipped=True, expected_failures=0),
            dict(total=2, passed=2, failed=0, skipped=0, expected_failures=0),
        ):

            def corrupt():
                """Změní kategorie bez změny souhrnu."""
                path = self.remote_results / "outcome.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                record["counts"] = edit_counts
                path.write_text(json.dumps(record), encoding="utf-8")

            self.assert_rejected(b"PASSED=1\nFAILED=0\n", corrupt)


class DeploymentAgentTests(SSHTestCase):
    """Ověří omezení klíče a celý životní cyklus agenta v jediném deployment kroku."""

    def test_deployment_key_is_step_scoped_and_agent_stops_on_every_exit(self):
        """Úspěch, chyba SSH i neplatný klíč zachovají výsledek a uvolní agent."""
        workflow = yaml.load(
            (ROOT / ".github/workflows/deployment.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )
        job = workflow["jobs"]["deployment"]
        self.assertNotIn("SSH_PRIVATE_KEY", job["env"])
        connection = next(step for step in job["steps"] if step.get("name") == "SSH connection")
        for step in job["steps"]:
            self.assertEqual("SSH_PRIVATE_KEY" in step.get("env", {}), step == connection)
        self.assertEqual(connection["env"]["SSH_PRIVATE_KEY"], "${{ secrets.SSH_PRIVATE_KEY_SERVER }}")
        self.write_tool("ping", "exit 0\n")
        workspace = self.deployment_workspace(job["steps"], "v1.2.3")
        for key, client_exit, expected in (
            (self.private_key, "0", 0),
            (self.private_key, "7", 7),
            ("invalid-key", "0", 1),
        ):
            with self.subTest(client_exit=client_exit, valid_key=key == self.private_key):
                clients = self.root / "clients"
                clients.unlink(missing_ok=True)
                result = self.run_shell(
                    self.workflow_script(connection["run"]),
                    SSH_PRIVATE_KEY=key,
                    CLIENT_EXIT=client_exit,
                    GITHUB_WORKSPACE=workspace,
                )
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual(clients.exists(), key == self.private_key)
                self.assertNotIn(key, result.stdout + result.stderr + self.state.read_text(encoding="utf-8"))
                self.assertNotIn("SSH_AUTH_SOCK", self.state.read_text(encoding="utf-8"))
                if key == self.private_key:
                    self.assert_trusted_host(["test-fixture-known-host"])
                    (self.home / ".ssh" / "known_hosts").unlink()
                self.assert_agent_stopped()


class VPNTests(SSHTestCase):
    """Spustí skutečné kroky VPN s náhradou OpenVPN, která řeší cesty jako skutečný klient."""

    def setUp(self):
        """Načte kroky obou workflow a nahradí sudo, OpenVPN a ping záznamem volání."""
        super().setUp()
        self.steps = {
            name: yaml.load(
                (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
            )["jobs"]["deployment"]["steps"]
            for name in ("deployment", "run-tests")
        }
        self.write_tool("sudo", 'exec "$@"\n')
        self.write_tool("openvpn", OPENVPN_STUB)
        self.write_tool("ping", 'printf "%s\\n" "$3" >> "$PING_TRACE"\n')
        self.vpn_dir = self.runner_temp / "vpn"

    def step(self, workflow, name):
        """Vrátí krok workflow podle názvu.

        :param workflow: Název workflow bez přípony.
        :param name: Název kroku.
        :return: Definice kroku.
        """
        return next(step for step in self.steps[workflow] if step.get("name") == name)

    def checkout(self, workflow):
        """Připraví checkout, ze kterého daný workflow spouští VPN.

        Deployment dostane checkout tagu s cizí konfigurací a symbolickým odkazem na místě klíče
        a oddělenou revizi workflow podle sparse checkoutu. Workflow testů čte vlastní revizi.

        :param workflow: Název workflow bez přípony.
        :return: Kořen checkoutu a cesta konfigurace, kterou má OpenVPN použít.
        """
        workspace = self.root / f"{workflow}-checkout"
        tag_vpn = workspace / VPN_CONFIG.parent
        tag_vpn.mkdir(parents=True)
        if workflow == "run-tests":
            (workspace / VPN_CONFIG).write_bytes((ROOT / VPN_CONFIG).read_bytes())
            return workspace, workspace / VPN_CONFIG
        source, files = self.workflow_source(self.steps["deployment"])
        self.assertIn(VPN_CONFIG, files)
        (workspace / VPN_CONFIG).write_text("ca tag-controlled.crt\n", encoding="utf-8")
        try:
            (tag_vpn / "openvpn20_huldio_ci_user.key").symlink_to(self.root / "outside-canary")
        except OSError:
            pass
        trusted = workspace / source / VPN_CONFIG
        trusted.parent.mkdir(parents=True)
        trusted.write_bytes((ROOT / VPN_CONFIG).read_bytes())
        return workspace, trusted

    def run_vpn(self, workflow, workspace):
        """Spustí nastavení a připojení VPN s hodnotami secrets pouze v prostředí kroku.

        :param workflow: Název workflow bez přípony.
        :param workspace: Kořen checkoutu jako GITHUB_WORKSPACE.
        :return: Výsledky kroků nastavení a připojení.
        """
        values = dict(
            GITHUB_WORKSPACE=workspace.as_posix(),
            VPN_TRACE=(self.root / "vpn-trace").as_posix(),
            VPN_RESOLVED=(self.root / "vpn-resolved").as_posix(),
            **VPN_SECRETS,
        )
        setup = self.run_shell(self.step(workflow, "Setup VPN config")["run"], **values)
        connect = self.run_shell(self.step(workflow, "Connect VPN")["run"], **values)
        return setup, connect

    def test_vpn_steps_take_values_only_from_their_environment(self):
        """Kroky VPN nemají výraz ve zdroji shellu a kontrola vložený výraz odhalí."""
        expected = {key: f"${{{{ secrets.{key} }}}}" for key in VPN_SECRETS}
        for workflow, steps in self.steps.items():
            with self.subTest(workflow=workflow):
                self.assertEqual(vpn_expression_steps(steps), [])
                self.assertEqual(self.step(workflow, "Setup VPN config")["env"], expected)
        wait = self.step("run-tests", "Wait for VPN & DNS resolve")
        self.assertEqual(wait["env"], {"DEPLOYMENT_SERVER": "${{ secrets.DEPLOYMENT_SERVER }}"})
        reinserted = "\necho ${{ secrets.VPN_USER_KEY }}"
        mutated = [dict(step, run=step.get("run", "") + reinserted) for step in self.steps["deployment"]]
        self.assertIn("Setup VPN config", vpn_expression_steps(mutated))

    def test_openvpn_uses_workflow_revision_config_and_private_key_material(self):
        """OpenVPN čte konfiguraci revize workflow a soubory VPN jen z vlastní složky běhu."""
        for workflow in ("deployment", "run-tests"):
            with self.subTest(workflow=workflow):
                for name in ("vpn-trace", "vpn-resolved"):
                    (self.root / name).unlink(missing_ok=True)
                workspace, config = self.checkout(workflow)
                before = tree_snapshot(workspace)
                setup, connect = self.run_vpn(workflow, workspace)
                self.assertEqual(setup.returncode, 0, setup.stderr)
                self.assertEqual(connect.returncode, 0, connect.stderr)
                self.assertNotIn("INJECTION_CANARY", setup.stdout + setup.stderr + connect.stdout + connect.stderr)
                resolved = (self.root / "vpn-resolved").read_text(encoding="utf-8")
                self.assertEqual(
                    resolved,
                    f"config={config.as_posix()}\n"
                    + "".join(
                        f"{directive}={VPN_SECRETS[key]}\n"
                        for directive, key in (("ca", "VPN_CA_CRT"), ("cert", "VPN_USER_CRT"), ("key", "VPN_USER_KEY"))
                    )
                    + f"askpass={VPN_SECRETS['VPN_SECRET_USERNAME_PASSWORD']}\n",
                )
                fields = (self.root / "vpn-trace").read_text(encoding="utf-8").split("\0")[1:-1]
                self.assertLess(fields.index("--cd"), fields.index("--config"))
                self.assertEqual(fields[fields.index("--cd") + 1], self.vpn_dir.as_posix())
                self.assertEqual(fields[fields.index("--askpass") + 1], (self.vpn_dir / "askpass.txt").as_posix())
                self.assertEqual(tree_snapshot(workspace), before)
                self.assertFalse((self.root / "outside-canary").exists())
                if os.name != "nt":
                    modes = {path.name: path.stat().st_mode & 0o777 for path in self.vpn_dir.iterdir()}
                    self.assertEqual(set(modes.values()), {0o600}, modes)
                    self.assertEqual(self.vpn_dir.stat().st_mode & 0o777, 0o700)
                for path in self.vpn_dir.iterdir():
                    path.unlink()

    def test_wait_step_passes_the_server_address_as_data(self):
        """Adresa serveru z prostředí dojde do ping beze změny a nic z ní se nevykoná."""
        address = "dev.example$(printf INJECTION_CANARY >&2)"
        for workflow in ("deployment", "run-tests"):
            with self.subTest(workflow=workflow):
                trace = self.root / "ping-trace"
                trace.unlink(missing_ok=True)
                result = self.run_shell(
                    self.step(workflow, "Wait for VPN & DNS resolve")["run"],
                    DEPLOYMENT_SERVER=address,
                    PING_TRACE=trace.as_posix(),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("INJECTION_CANARY", result.stdout + result.stderr)
                self.assertEqual(trace.read_text(encoding="utf-8").splitlines(), [address, address])


class ProvenanceTests(SSHTestCase):
    """Spustí kontrolu původu nad skutečným repozitářem Git a náhradou ``gh``, která zaznamená volání."""

    GH_STUB = r"""printf '%s\0' "$#" "$@" >> "$GH_TRACE"
image="${3#oci://}"
if [[ -n "${GH_FAIL_IMAGE:-}" && "$image" == *"$GH_FAIL_IMAGE"* ]]; then echo "no attestation" >&2; exit 1; fi
if [[ "${GH_TWO_DIGESTS:-}" == 1 ]]; then printf '%064d\n%064d\n' 1 2; exit 0; fi
printf '%s' "$image" | sha256sum | cut -c1-64
"""

    def setUp(self):
        """Připraví repozitář s tagem v historii main i mimo ni a načte kroky nasazení."""
        super().setUp()
        steps = yaml.load(
            (ROOT / ".github/workflows/deployment.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )["jobs"]["deployment"]["steps"]
        self.steps = steps
        self.provenance = next(step for step in steps if step.get("id") == "provenance")
        self.repo = self.root / "release-checkout"
        script = (
            "set -e\n"
            'git init -q -b main "$FIXTURE_REPO"\ncd "$FIXTURE_REPO"\n'
            "git -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m released\n"
            "git tag v1.2.3\ngit checkout -q -b side\n"
            "git -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m unreviewed\n"
            "git tag v9.9.9\ngit checkout -q main\ngit update-ref refs/remotes/origin/main refs/heads/main\n"
        )
        created = self.run_shell(script, FIXTURE_REPO=self.repo.as_posix())
        self.assertEqual(created.returncode, 0, created.stderr)
        self.write_tool("gh", self.GH_STUB)
        self.outputs = self.root / "outputs"
        self.trace = self.root / "gh-trace"

    def verify(self, tag, source="GitHub", **values):
        """Spustí skutečný krok kontroly původu v checkoutu tagu.

        :param tag: Tag vydání s předponou ``v``.
        :param source: Zdroj image ze vstupu workflow.
        :param values: Další proměnné náhrady ``gh``.
        :return: Výsledek kroku.
        """
        self.outputs.write_text("", encoding="utf-8")
        self.trace.unlink(missing_ok=True)
        return self.run_shell(
            'cd "$FIXTURE_REPO"\n' + self.provenance["run"],
            FIXTURE_REPO=self.repo.as_posix(),
            GIT_TAG=tag,
            IMAGE_TAG=tag[1:],
            DEPLOYMENT_SOURCE=source,
            GITHUB_REPOSITORY="ARUP-CAS/aiscr-webamcr",
            GH_TOKEN="fixture-token",
            GH_TRACE=self.trace.as_posix(),
            **values,
        )

    def calls(self):
        """Načte argumenty volání ``gh`` oddělené znakem NUL.

        :return: Seznam argumentů každého volání.
        """
        fields = self.trace.read_text(encoding="utf-8").split("\0")[:-1] if self.trace.exists() else []
        calls = []
        while fields:
            count = int(fields[0])
            calls.append(fields[1 : 1 + count])
            fields = fields[1 + count :]
        return calls

    def test_provenance_runs_before_any_credential_and_feeds_the_ssh_step(self):
        """Kontrola předchází VPN i SSH a krok SSH bere digesty jen z jejích výstupů."""
        names = [step.get("name") for step in self.steps]
        index = self.steps.index(self.provenance)
        for name in ("Install OpenVPN", "Setup VPN config", "Connect VPN", "SSH connection"):
            self.assertLess(index, names.index(name))
        connection = self.steps[names.index("SSH connection")]
        for variable, output in (("WEB_DIGEST", "web"), ("PROXY_DIGEST", "proxy"), ("REDIS_DIGEST", "redis")):
            self.assertEqual(connection["env"][variable], f"${{{{ steps.provenance.outputs.{output}_digest }}}}")
        self.assertNotIn("${{", self.provenance["run"])

    def test_tag_from_main_with_attested_images_yields_three_digests(self):
        """Tag v historii main a ověřené image dají tři digesty pro oba registry."""
        for source, prefix in (("GitHub", "ghcr.io/arup-cas/aiscr-"), ("DockerHub", "docker.io/aiscr/")):
            with self.subTest(source=source):
                result = self.verify("v1.2.3", source)
                self.assertEqual(result.returncode, 0, result.stderr)
                images = [f"{prefix}webamcr{suffix}:1.2.3" for suffix in ("", "-proxy", "-redis")]
                self.assertEqual([call[2] for call in self.calls()], [f"oci://{image}" for image in images])
                for call in self.calls():
                    self.assertEqual(call[:2], ["attestation", "verify"])
                    for flag, value in (
                        ("--repo", "ARUP-CAS/aiscr-webamcr"),
                        ("--signer-workflow", "ARUP-CAS/aiscr-webamcr/.github/workflows/publish_images.yml"),
                        ("--source-ref", "refs/heads/main"),
                    ):
                        self.assertEqual(call[call.index(flag) + 1], value)
                    self.assertIn("--deny-self-hosted-runners", call)
                expected = [
                    f"{name}_digest=sha256:{hashlib.sha256(image.encode()).hexdigest()}"
                    for name, image in zip(("web", "proxy", "redis"), images, strict=True)
                ]
                self.assertEqual(self.outputs.read_text(encoding="utf-8").splitlines(), expected)

    def test_tag_outside_main_is_refused_before_any_image_check(self):
        """Tag mimo historii main skončí chybou dřív, než se ověří jakýkoli image."""
        result = self.verify("v9.9.9")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not in the history of main", result.stdout)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.outputs.read_text(encoding="utf-8"), "")

    def test_image_without_provenance_or_with_ambiguous_digest_is_refused(self):
        """Chybějící atestace i nejednoznačný digest zastaví nasazení s názvem image."""
        result = self.verify("v1.2.3", GH_FAIL_IMAGE="aiscr-webamcr-proxy")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("aiscr-webamcr-proxy:1.2.3 has no build provenance from main", result.stdout)
        result = self.verify("v1.2.3", GH_TWO_DIGESTS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not verify to exactly one digest", result.stdout)
        self.assertEqual(self.outputs.read_text(encoding="utf-8"), "")


class WorkflowInputTests(SSHTestCase):
    """Spustí validaci a dvě shellové interpretace transportu bez připojení k serveru."""

    def setUp(self):
        """Nahradí vzdálený host lokálním POSIX shellem a zaznamená argumenty příkazů."""
        super().setUp()
        workflows = {
            name: yaml.load(
                (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
            )
            for name in ("deployment", "run-tests")
        }
        self.steps = workflows["run-tests"]["jobs"]["deployment"]["steps"]
        self.validation = next(step for step in self.steps if step.get("id") == "validate-inputs")
        self.deployment_steps = workflows["deployment"]["jobs"]["deployment"]["steps"]
        deployment_steps = self.deployment_steps
        self.normalize = next(step for step in deployment_steps if step.get("id") == "normalize-tag")
        self.deploy = next(step for step in deployment_steps if step.get("name") == "SSH connection")
        self.write_tool(
            "ssh",
            'printf "ssh\\n" >> "$CLIENT_TRACE"\n' "shift\n" 'exec /bin/sh -c "$*"\n',
        )
        self.write_tool("sudo", 'exec "$@"\n')
        self.write_tool("ping", "exit 0\n")
        self.write_tool("git", 'printf "%s\\0" git "$#" "$@" >> "$OPERATIONS"\n')
        for name, operation in (("deploy fixture.sh", "deploy"), ("test fixture.sh", "test")):
            path = self.root / name
            path.write_text(
                f'#!/usr/bin/env bash\nprintf "%s\\0" {operation} "$#" "$@" >> "$OPERATIONS"\n'
                + (
                    'printf "%s\\n" "${AMCR_WEB_DIGEST-}" "${AMCR_PROXY_DIGEST-}" "${AMCR_REDIS_DIGEST-}"'
                    ' > "${DIGEST_TRACE:-/dev/null}"\n'
                    'cat > /dev/null\nexit "${DEPLOY_FIXTURE_EXIT:-0}"\n'
                    if operation == "deploy"
                    else ""
                ),
                encoding="utf-8",
                newline="\n",
            )
            path.chmod(0o755)

    def operations(self):
        """Načte záznamy s NUL oddělovači, které zachovávají i uvozovky a nové řádky.

        :return: Dvojice názvu operace a původních argumentů v pořadí volání.
        """
        path = self.root / "operations"
        fields = path.read_text(encoding="utf-8").split("\0")[:-1] if path.exists() else []
        records = []
        while fields:
            name, count = fields[:2]
            count = int(count)
            records.append((name, fields[2 : 2 + count]))
            fields = fields[2 + count :]
        return records

    def test_validation_precedes_connection_and_uses_the_same_input_environment(self):
        """Konfigurace nepředá neveřejné vstupy do zdroje shellu a validuje před VPN."""
        validation_index = self.steps.index(self.validation)
        remote = next(step for step in self.steps if step.get("name") == "SSH deployment a testy")
        for step in self.steps:
            if step.get("name") in ("Connect VPN", "Setup SSH agent", "SSH deployment a testy"):
                self.assertLess(validation_index, self.steps.index(step))
        self.assertEqual(
            self.validation["env"],
            {
                "NASADIT": "${{ inputs.nasadit_verzi }}",
                "TEST_MOD": "${{ inputs.test_mod }}",
                "TEST_CISLO": "${{ inputs.test_cislo }}",
            },
        )
        for key, expression in self.validation["env"].items():
            self.assertEqual(remote["env"][key], expression)
        self.assertEqual(remote["env"]["REF_NAME"], "${{ github.ref_name }}")
        self.assertEqual(remote["env"]["REF_TYPE"], "${{ github.ref_type }}")
        self.assertEqual(self.normalize["env"]["RAW_TAG"], "${{ inputs.tag }}")
        for step in (self.validation, remote, self.normalize, self.deploy):
            self.assertNotIn("${{", step["run"])

    def test_tag_normalization_preserves_valid_releases_and_rejects_shell_syntax(self):
        """Tagy se normalizují jako data a škodlivý obsah se nevykoná před kontrolou."""
        output = self.root / "outputs"
        for raw_tag in ("1.2.3", "v1.2.3", "v1.2.3-rc.1"):
            with self.subTest(raw_tag=raw_tag):
                output.write_text("", encoding="utf-8")
                result = self.run_shell(self.normalize["run"], RAW_TAG=raw_tag)
                self.assertEqual(result.returncode, 0, result.stderr)
                image = raw_tag.removeprefix("v")
                self.assertEqual(
                    output.read_text(encoding="utf-8").splitlines(), [f"git_tag=v{image}", f"image_tag={image}"]
                )
        for raw_tag in (
            "",
            "main",
            "1.2",
            "$(printf INJECTION_CANARY >&2)1.2.3",
            '1.2.3"; printf INJECTION_CANARY >&2; #',
            "1.2.3\nprintf INJECTION_CANARY >&2",
        ):
            with self.subTest(raw_tag=raw_tag):
                output.write_text("", encoding="utf-8")
                result = self.run_shell(self.normalize["run"], RAW_TAG=raw_tag)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("INJECTION_CANARY", result.stderr)
                self.assertEqual(output.read_text(encoding="utf-8"), "")
                self.assertFalse((self.root / "clients").exists())

    def test_invalid_test_inputs_stop_before_remote_execution(self):
        """Neplatné režimy, boolean a čísla ukončí workflow před spuštěním SSH."""
        cases = [
            {"TEST_MOD": "unknown"},
            {"NASADIT": "yes"},
            {"TEST_CISLO": ""},
            {"TEST_CISLO": "-1"},
            *(
                {"TEST_CISLO": value}
                for value in ("$(printf INJECTION_CANARY >&2)", "'", '"', "42\nprintf INJECTION_CANARY >&2")
            ),
            {"TEST_MOD": "vsechny", "TEST_CISLO": "not-a-number"},
        ]
        for values in cases:
            with self.subTest(values=values):
                result = self.run_shell(self.validation["run"] + "\n" + self.workflow_script(self.remote), **values)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("INJECTION_CANARY", result.stdout + result.stderr)
                self.assertFalse((self.root / "clients").exists())
                self.assertEqual(self.operations(), [])

    def test_all_modes_and_optional_deployment_keep_their_remote_arguments(self):
        """Skutečný vzdálený skript obdrží všechny argumenty a zachová tři režimy testů."""
        for mode, number, arguments in (
            ("vsechny", "", []),
            ("neuspesne", "", ["-f"]),
            ("konkretni", "42", ["-t", "42"]),
        ):
            for deploy in ("false", "true"):
                with self.subTest(mode=mode, deploy=deploy):
                    (self.root / "operations").unlink(missing_ok=True)
                    result = self.run_shell(
                        self.validation["run"] + "\n" + self.workflow_script(self.remote),
                        TEST_MOD=mode,
                        TEST_CISLO=number,
                        NASADIT=deploy,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    expected = [("test", arguments)]
                    if deploy == "true":
                        expected.insert(0, ("deploy", [self.root.as_posix(), "agents/codex/test-fixture", "branch"]))
                    self.assertEqual(self.operations(), expected)

    def test_reference_names_are_literal_through_both_shells(self):
        """Uvozovky a substituce ve validním názvu reference zůstanou jediným argumentem."""
        reference = "agents/codex/x'\"$(printf${IFS}INJECTION_CANARY>&2)"
        for ref_type in ("branch", "tag"):
            with self.subTest(ref_type=ref_type):
                (self.root / "operations").unlink(missing_ok=True)
                result = self.run_shell(
                    self.validation["run"] + "\n" + self.workflow_script(self.remote),
                    NASADIT="true",
                    REF_NAME=reference,
                    REF_TYPE=ref_type,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("INJECTION_CANARY", result.stdout + result.stderr)
                self.assertEqual(self.operations()[0], ("deploy", [self.root.as_posix(), reference, ref_type]))

    def test_consuming_deployment_reproduces_old_transport_and_stops_on_failure(self):
        """Čtení stdin reprodukuje původní přeskočení testů; chyba nasazení testy zastaví."""
        old = self.remote.replace(" < /dev/null", "")
        result = self.run_shell(self.workflow_script(old), NASADIT="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([operation for operation, _ in self.operations()], ["deploy"])
        (self.root / "operations").unlink()
        result = self.run_shell(self.workflow_script(self.remote), NASADIT="true", DEPLOY_FIXTURE_EXIT="7")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual([operation for operation, _ in self.operations()], ["deploy"])

    DIGESTS = {name: "sha256:" + hashlib.sha256(name.encode()).hexdigest() for name in ("web", "proxy", "redis")}

    def digest_values(self, **overrides):
        """Sestaví proměnné kroku SSH s ověřenými digesty.

        :param overrides: Náhrady jednotlivých digestů.
        :return: Proměnné ``WEB_DIGEST``, ``PROXY_DIGEST`` a ``REDIS_DIGEST`` a cesta záznamu.
        """
        digests = dict(self.DIGESTS, **overrides)
        return dict(
            WEB_DIGEST=digests["web"],
            PROXY_DIGEST=digests["proxy"],
            REDIS_DIGEST=digests["redis"],
            DIGEST_TRACE=(self.root / "digests").as_posix(),
        )

    def test_deployment_transport_preserves_source_and_tag_arguments(self):
        """Deployment předá normalizovaný tag, oba zdroje a ověřené digesty beze změny přes vzdálený shell."""
        for source, tag, tag_has_helper in (("GitHub", "v1.4.0", False), ("DockerHub", "v2.0.0", True)):
            with self.subTest(source=source, tag=tag):
                (self.root / "operations").unlink(missing_ok=True)
                workspace = self.deployment_workspace(self.deployment_steps, tag, tag_has_helper=tag_has_helper)
                result = self.run_shell(
                    self.workflow_script(self.deploy["run"]),
                    SSH_PRIVATE_KEY=self.private_key,
                    DEPLOYMENT_SOURCE=source,
                    GITHUB_WORKSPACE=workspace,
                    GIT_TAG=tag,
                    IMAGE_TAG=tag[1:],
                    **self.digest_values(),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.operations()[-1], ("deploy", [tag[1:], self.root.as_posix(), source]))
                self.assertIn(("git", ["checkout", "-f", f"refs/tags/{tag}"]), self.operations())
                self.assertEqual(
                    (self.root / "digests").read_text(encoding="utf-8").splitlines(), list(self.DIGESTS.values())
                )
                self.assert_agent_stopped()

    def test_malformed_digest_stops_the_remote_body_before_deployment(self):
        """Digest mimo tvar sha256 se odmítne na serveru dřív, než se změní pracovní kopie či stack."""
        workspace = self.deployment_workspace(self.deployment_steps, "v1.4.0")
        for value in ("", "sha256:short", "sha256:" + "A" * 64, "sha256:" + "a" * 64 + "; printf INJECTION_CANARY"):
            with self.subTest(value=value):
                (self.root / "operations").unlink(missing_ok=True)
                result = self.run_shell(
                    self.workflow_script(self.deploy["run"]),
                    SSH_PRIVATE_KEY=self.private_key,
                    GITHUB_WORKSPACE=workspace,
                    GIT_TAG="v1.4.0",
                    IMAGE_TAG="1.4.0",
                    **self.digest_values(proxy=value),
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Invalid image digest", result.stdout + result.stderr)
                self.assertNotIn("INJECTION_CANARY", result.stdout + result.stderr)
                self.assertEqual(self.operations(), [])
                self.assert_agent_stopped()

    def test_missing_workflow_helper_stops_before_ssh(self):
        """Chybějící pomocníci workflow zastaví krok před agentem i při dostupné kopii v tagu."""
        workspace = self.deployment_workspace(self.deployment_steps, "v2.0.0", helper=False, tag_has_helper=True)
        result = self.run_shell(
            self.workflow_script(self.deploy["run"]), SSH_PRIVATE_KEY=self.private_key, GITHUB_WORKSPACE=workspace
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ssh_agent.sh", result.stderr)
        self.assertFalse((self.root / "clients").exists())
        self.assertEqual(self.operations(), [])
        self.assertFalse((self.root / "agent-start").exists())
        self.assertFalse((self.home / ".ssh").exists())


if __name__ == "__main__":
    unittest.main()

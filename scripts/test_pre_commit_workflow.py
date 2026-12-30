"""Ověří rozhodování workflow, publikační skripty s neaktivními testovacími službami a umístění kontroly oprávnění."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

from scripts import test_shell_utils
from scripts.test_shell_utils import bash_executable

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.load((ROOT / ".github/workflows/pre_commit.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
JOB = WORKFLOW["jobs"]["pre-commit"]
STEPS = {step.get("id", step["name"]): step for step in JOB["steps"]}
POLICY_WORKFLOW = yaml.load(
    (ROOT / ".github/workflows/permission_policy.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
)
POLICY_JOB = POLICY_WORKFLOW["jobs"]["permission-policy"]
PRE_COMMIT_CONFIG = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))


class BashDiscoveryTests(unittest.TestCase):
    """Nalezení interpretu funguje i mimo výchozí instalaci Gitu."""

    def test_git_relative_fallback_unavailable_and_linux(self):
        """Ověří alternativní Git, PATH, odmítnutí WSL a běžný linuxový Bash."""
        with tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT")) as directory:
            git_root = Path(directory) / "Portable Git"
            git = git_root / "cmd/git.exe"
            bash = git_root / "bin/bash.exe"
            git.parent.mkdir(parents=True)
            bash.parent.mkdir()
            git.touch()
            bash.touch()
            with patch.object(test_shell_utils, "os", SimpleNamespace(name="nt")), patch.object(
                test_shell_utils.shutil,
                "which",
                side_effect=lambda name: str(git) if name == "git" else "fallback-bash",
            ):
                self.assertEqual(bash_executable(), str(bash.resolve()))
                bash.unlink()
                self.assertEqual(bash_executable(), "fallback-bash")
        for platform, fallback, expected in (
            ("nt", None, None),
            ("nt", r"C:\Windows\System32\bash.exe", None),
            ("nt", r"C:\Windows\Sysnative\bash.exe", None),
            ("posix", "/bin/bash", "/bin/bash"),
        ):
            with patch.object(test_shell_utils, "os", SimpleNamespace(name=platform)), patch.object(
                test_shell_utils.shutil, "which", side_effect=lambda name: fallback if name == "bash" else None
            ):
                self.assertEqual(bash_executable(), expected)


class WorkflowTests(unittest.TestCase):
    """Ověří skutečný shell a JavaScript místo kopie jejich rozhodovacích pravidel."""

    def setUp(self):
        """Připraví dočasný adresář testu a ověří dostupnost Bashe."""
        # unittest owns the context across setUp and the test.
        # pylint: disable-next=consider-using-with
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT"))))
        self.bash = bash_executable()
        self.assertIsNotNone(self.bash, "Bash is required for workflow regression tests")

    def run_shell(self, script, **values):
        """Spustí skutečný shellový blok workflow v dočasném adresáři.

        :param script: Shellový blok načtený z workflow nebo doplněný testovacími náhradami služeb.
        :param values: Proměnné prostředí přepisující hodnoty pro daný testovací běh.
        :return: Výsledek subprocess s návratovým kódem, standardním výstupem a chybovým výstupem.
        """
        environment = dict(os.environ)
        environment.update(
            GITHUB_OUTPUT=(self.root / "outputs").as_posix(),
            GITHUB_STEP_SUMMARY=(self.root / "summary").as_posix(),
        )
        environment.update(values)
        return subprocess.run(
            [self.bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
            cwd=self.root,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=20,
        )

    def gate(self, **values):
        """Vyhodnotí režim a zachová čitelný důvod vyloučení.

        :param values: Proměnné události, autora, větví a ručního režimu přepisující výchozí PR do test.
        :return: Slovník výstupů rozhodovacího kroku včetně ``mode``, ``run`` a ``full``.
        """
        (self.root / "outputs").write_text("", encoding="utf-8")
        environment = {
            "EVENT_NAME": "pull_request",
            "ACTOR": "human",
            "PR_AUTHOR": "human",
            "BRANCH": "feature/example",
            "BASE": "test",
            "MANUAL_MODE": "",
        }
        environment.update(values)
        completed = self.run_shell(STEPS["gate"]["run"], **environment)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return dict(line.split("=", 1) for line in (self.root / "outputs").read_text(encoding="utf-8").splitlines())

    def test_automatic_events_and_manual_choices(self):
        """Piny obnoví jen release PR test → main; jiné PR a push do main obnoví dokumentaci bez upgradu."""
        for values, expected in (
            ({"BASE": "main", "BRANCH": "test"}, "refresh"),
            ({"BASE": "main"}, "docs"),
            ({"BASE": "main", "BRANCH": "hotfix/200-critical-security"}, "docs"),
            ({"EVENT_NAME": "push", "BRANCH": "main", "BASE": ""}, "docs"),
            ({}, "checks"),
            ({"EVENT_NAME": "workflow_dispatch", "MANUAL_MODE": "checks"}, "checks"),
            ({"EVENT_NAME": "workflow_dispatch", "MANUAL_MODE": "docs"}, "docs"),
            ({"EVENT_NAME": "workflow_dispatch", "MANUAL_MODE": "refresh"}, "refresh"),
            ({"EVENT_NAME": "workflow_dispatch"}, "docs"),
        ):
            with self.subTest(values=values):
                outputs = self.gate(**values)
                self.assertEqual(outputs["mode"], expected)
                self.assertEqual(outputs["run"], "true")
                self.assertEqual(outputs["full"], str(expected in ("docs", "refresh")).lower())

    def test_release_dependabot_and_generated_branches_remain_noops(self):
        """Lidské aktualizace a ruční výběr nemohou obejít vyloučení automatiky."""
        for values in (
            {"EVENT_NAME": "push", "BRANCH": "main", "ACTOR": "aiscr-amcr-actions[bot]"},
            {"ACTOR": "github-actions[bot]", "BASE": "main"},
            {"PR_AUTHOR": "dependabot[bot]", "BASE": "main"},
            {"BRANCH": "dependabot/pip/example", "BASE": "main"},
            {"BRANCH": "pre-commit-fixes/4400", "BASE": "main"},
            {"BRANCH": "deps/python-pins-refresh", "BASE": "test"},
            {"EVENT_NAME": "workflow_dispatch", "BRANCH": "dependabot/pip/example", "MANUAL_MODE": "refresh"},
        ):
            with self.subTest(values=values):
                outputs = self.gate(**values)
                self.assertEqual(outputs, {"mode": "none", "run": "false", "full": "false"})
                self.assertIn("excluded", (self.root / "summary").read_text(encoding="utf-8").lower())
        for branch in ("dependabot/pip/example", "pre-commit-fixes/4400", "deps/python-pins-refresh"):
            for mode in ("checks", "docs", "refresh"):
                with self.subTest(branch=branch, mode=mode):
                    outputs = self.gate(EVENT_NAME="workflow_dispatch", BRANCH=branch, MANUAL_MODE=mode)
                    self.assertEqual(outputs["run"], "false")

    def test_invalid_manual_mode_fails(self):
        """Klienti CLI/API nemohou neúmyslně zvolit nedefinovaný režim."""
        result = self.run_shell(
            STEPS["gate"]["run"],
            EVENT_NAME="workflow_dispatch",
            ACTOR="human",
            PR_AUTHOR="human",
            BRANCH="test",
            BASE="",
            MANUAL_MODE="invalid",
        )
        self.assertNotEqual(result.returncode, 0)

    def test_compile_script_receives_upgrade_only_in_refresh_mode(self):
        """Ověří skutečný kompilační blok bez spouštění Dockeru či přístupu k PyPI."""
        (self.root / "scripts").mkdir()
        (self.root / "scripts/compile_requirements.sh").write_text('printf "%s" "$*" > arguments\n', encoding="utf-8")
        for mode in ("checks", "docs", "refresh"):
            completed = self.run_shell(STEPS["compile"]["run"], RUN_MODE=mode)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(
                (self.root / "arguments").read_text(encoding="utf-8"), "--upgrade" if mode == "refresh" else ""
            )

    def test_dependency_documentation_refreshes_in_every_mode(self):
        """Stránky závislostí se obnoví v každém režimu; v checks znamená kód 1 změnu, jiná chyba krok shodí."""
        step = STEPS["docs"]
        self.assertEqual(step["if"], "steps.gate.outputs.run == 'true'")
        self.assertEqual(step["env"]["FULL"], "${{ steps.gate.outputs.full }}")
        # Náhrada interpretu zapíše argumenty a vrátí zvolený kód místo skutečných generátorů.
        stub = 'python() { printf "%s\\n" "$*" >> calls; return "${STUB_EXIT:-0}"; }\n'
        commands = {
            "true": "docs/licenses/convert_to_rst.py",
            "false": "docs/generate_module_docs.py --dependency-docs-only",
        }
        for full, command in commands.items():
            for code in ("0", "1", "2"):
                with self.subTest(full=full, code=code):
                    (self.root / "calls").write_text("", encoding="utf-8")
                    completed = self.run_shell(stub + step["run"], FULL=full, STUB_EXIT=code)
                    self.assertEqual((self.root / "calls").read_text(encoding="utf-8"), command + "\n")
                    # convert_to_rst.py kód 1 generátoru sám převádí na úspěch, jeho vlastní 1 je chyba.
                    accepted = code == "0" or (code == "1" and full == "false")
                    self.assertEqual(completed.returncode == 0, accepted, completed.stderr)

    def test_workflow_order_source_ref_and_publication_guards(self):
        """Workflow používá obnovené soubory, zachytí je po hookách a znovu nestageuje."""
        order = [step.get("id", step["name"]) for step in JOB["steps"]]
        relevant = ["compile", "install", "tests", "docs", "hooks", "stage", "capture", "publish", "reports"]
        self.assertEqual([order.index(step) for step in relevant], sorted(order.index(step) for step in relevant))
        self.assertEqual(JOB["env"]["SOURCE_SHA"], "${{ github.event.pull_request.head.sha || github.sha }}")
        self.assertEqual(STEPS["checkout"]["with"]["ref"], "${{ env.SOURCE_SHA }}")
        self.assertEqual(set(WORKFLOW["jobs"]), {"pre-commit"})
        self.assertNotIn("always()", STEPS["stage"]["if"])
        self.assertNotIn("always()", STEPS["publish"]["if"])
        self.assertEqual(STEPS["publish"]["if"], "steps.capture.outputs.changed == 'true'")
        self.assertNotIn("git add", STEPS["publish"]["run"])
        self.assertIn("always()", STEPS["reports"]["if"])
        self.assertIn("SOURCE_SHA", STEPS["publish"]["run"])
        self.assertEqual(WORKFLOW["on"]["workflow_dispatch"]["inputs"]["mode"]["default"], "docs")
        inputs = WORKFLOW["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(set(inputs), {"mode", "bypass_docstring_exclusions"})
        self.assertEqual(inputs["mode"]["options"], ["checks", "docs", "refresh"])
        self.assertEqual(WORKFLOW["on"]["pull_request"]["types"], ["opened", "reopened", "synchronize"])
        self.assertEqual(WORKFLOW["on"]["pull_request"]["branches"], ["main", "test"])
        self.assertEqual(WORKFLOW["on"]["push"]["branches"], ["main"])
        self.assertEqual(STEPS["capture"]["env"]["FIX_DESTINATION"], "${{ github.head_ref || github.ref_name }}")
        self.assertEqual(STEPS["publish"]["env"]["BASE"], "${{ github.head_ref || github.ref_name }}")

    def test_hooks_still_run_after_dependency_documentation_failure(self):
        """Selhání kroku dokumentace nesmí připravit report o diagnostiku hooků."""
        condition = STEPS["hooks"]["if"]
        self.assertIn("!cancelled()", condition)
        self.assertNotIn("always()", condition)
        self.assertNotIn("docs.outcome", condition)
        for step in ("checkout", "python", "compile", "install", "tests"):
            self.assertIn(f"steps.{step}.outcome == 'success'", condition)

    def test_hook_log_tail_reaches_capture_and_keeps_last_eighty_lines(self):
        """Skutečný hook shell předá posledních osmdesát řádků i původní kód selhání."""
        self.assertEqual(STEPS["capture"]["env"]["LOG_TAIL"], "${{ steps.hooks.outputs.log_tail }}")
        stub = (
            'pre-commit() { for n in $(seq 1 100); do printf "hook line %s\\n" "$n"; done; '
            'printf "Final hook failure\\n"; return 1; }\n'
        )
        result = self.run_shell(stub + STEPS["hooks"]["run"])
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = (self.root / "outputs").read_text(encoding="utf-8")
        self.assertIn("exit_code=1\n", outputs)
        tail = outputs.split("log_tail<<", 1)[1].splitlines()
        self.assertEqual(tail[-1], tail[0])
        self.assertEqual(len(tail[1:-1]), 80)
        self.assertEqual(tail[1], "hook line 22")
        self.assertEqual(tail[-2], "Final hook failure")

    def test_permission_tests_run_and_clean_up_database(self):
        """CI spustí regresní testy s dočasnou databází a uklidí ji i při selhání."""
        (self.root / "webclient").mkdir()
        log = self.root / "calls"
        stubs = (
            'docker() { case "$1" in '
            'run) echo start >> "$CALL_LOG" ;; '
            "port) echo 127.0.0.1:49123 ;; "
            'rm) echo cleanup >> "$CALL_LOG" ;; esac; }\n'
            'python() { if [ "$1" = manage.py ]; then '
            'printf "%s\\n" "$*" >> "$CALL_LOG"; '
            '[ "$PERMISSION_TEST_DB_PORT" = 49123 ] || return 1; '
            'return "$FAIL_DJANGO"; fi; }\n'
        )
        for failure in ("0", "1"):
            with self.subTest(failure=failure):
                log.write_text("", encoding="utf-8")
                result = self.run_shell(
                    stubs + STEPS["tests"]["run"],
                    CALL_LOG=str(log),
                    GITHUB_RUN_ID="123",
                    GITHUB_RUN_ATTEMPT="1",
                    PERMISSION_TEST_DB_PASSWORD="test-only",
                    FAIL_DJANGO=failure,
                )
                self.assertEqual(result.returncode, int(failure), result.stderr)
                output = log.read_text(encoding="utf-8")
                self.assertIn("core.tests.test_permission_import", output)
                self.assertIn("core.tests.test_permission_characterization", output)
                self.assertIn("cleanup", output)

    def publication_fixture(self, existing="", fail="0", base="test", is_pr="true"):
        """Shellové funkce zajistí, že publikace neprovede skutečný zápis do Gitu či GitHubu.

        :param existing: Číslo existujícího opravného PR nebo prázdný řetězec pro vytvoření nového.
        :param fail: Hodnota ``1`` simuluje selhání vytvoření PR; ``0`` ponechá publikaci úspěšnou.
        :param base: Cílová větev simulovaného opravného PR.
        :param is_pr: Řetězec ``true`` pro PR událost nebo ``false`` pro push či ruční běh.
        :return: Výsledek publikačního shellu se zaznamenanými voláními testovacích služeb.
        """
        stubs = (
            'git() { printf "git %s\\n" "$*" >> "$CALL_LOG"; }\n'
            'gh() { printf "gh %s\\n" "$*" >> "$CALL_LOG"\n'
            'case "$1 $2" in\n'
            '  "pr list") printf "%s" "$EXISTING_PR" ;;\n'
            '  "pr create") [ "$FAIL_CREATE" = "0" ] || exit 1 ;;\n'
            '  "pr view") echo "https://github.com/example/project/pull/456" ;;\n'
            "esac\n}\n"
        )
        return self.run_shell(
            stubs + STEPS["publish"]["run"],
            CALL_LOG=(self.root / "calls").as_posix(),
            EXISTING_PR=existing,
            FAIL_CREATE=fail,
            APP_SLUG="fixture",
            FIX_BRANCH="pre-commit-fixes/4400",
            BASE=base,
            SOURCE_SHA="a" * 40,
            IS_PR=is_pr,
            PR_NUMBER="4400",
            GITHUB_REPOSITORY="example/project",
            RUNNER_TEMP=self.root.as_posix(),
            ACTOR="human",
        )

    def test_publisher_creates_then_updates_without_new_branch_identity(self):
        """Opakované běhy upraví existující PR a předají jeho URL reportům."""
        for existing in ("", "456"):
            with self.subTest(existing=existing):
                result = self.publication_fixture(existing)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = (self.root / "calls").read_text(encoding="utf-8")
                self.assertIn("gh pr edit 456" if existing else "gh pr create --base test", calls)
                self.assertIn("--base test", calls)
                self.assertIn(
                    "url=https://github.com/example/project/pull/456",
                    (self.root / "outputs").read_text(encoding="utf-8"),
                )

    def test_publication_failure_does_not_claim_a_fix_pr_url(self):
        """Selhané vytvoření PR nesmí být hlášeno jako úspěšná publikace."""
        result = self.publication_fixture(fail="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "outputs").exists())

    def test_push_and_manual_publications_target_the_triggering_branch(self):
        """Push na main a ruční běh publikují opravu do větve svého spuštění."""
        for base in ("main", "feature/example"):
            with self.subTest(base=base):
                result = self.publication_fixture(base=base, is_pr="false")
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = (self.root / "calls").read_text(encoding="utf-8")
                self.assertIn(f"gh pr create --base {base}", calls)
                self.assertIn("Pre-commit fixes for commit aaaaaaa", calls)

    def test_sticky_comment_updates_existing_bot_comment_or_creates_one(self):
        """Spustí skutečný github-script se stránkováním komentářů a neaktivními zápisy."""
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node is required for sticky-comment regression tests")
        comment_path = self.root / "comment.md"
        comment_path.write_text("<!-- precommit-bot-comment -->\nShared staged changes", encoding="utf-8", newline="\n")
        script = STEPS["Comment on original PR (sticky)"]["with"]["script"]
        for existing in (False, True):
            comments = [{"id": 1, "user": {"type": "User"}, "body": "<!-- precommit-bot-comment -->"}]
            if existing:
                comments.append({"id": 2, "user": {"type": "Bot"}, "body": "<!-- precommit-bot-comment --> old"})
            harness = (
                "const calls = [];\n"
                "const issues = {listComments: () => {}, "
                "updateComment: async p => calls.push(['update', p]), "
                "createComment: async p => calls.push(['create', p])};\n"
                "const github = {rest: {issues}, paginate: async (method, p) => { "
                "if (method !== issues.listComments) throw Error('wrong reader'); "
                "calls.push(['paginate', p]); return " + json.dumps(comments) + "; }};\n"
                "const context = {repo: {owner: 'example', repo: 'project'}, "
                "payload: {pull_request: {number: 4400}}};\n"
                "(async () => {\n"
                + script
                + "\nconsole.log(JSON.stringify(calls)); })().catch(e => {console.error(e); process.exit(1);});\n"
            )
            completed = subprocess.run(
                [node, "-"],
                input=harness,
                env={**os.environ, "REPORT_COMMENT_FILE": str(comment_path)},
                capture_output=True,
                encoding="utf-8",
                check=True,
            )
            calls = json.loads(completed.stdout)
            self.assertEqual([call[0] for call in calls], ["paginate", "update" if existing else "create"])
            self.assertEqual(calls[-1][1]["body"], comment_path.read_text(encoding="utf-8"))
            self.assertEqual(calls[-1][1].get("comment_id", calls[-1][1].get("issue_number")), 2 if existing else 4400)


class PermissionPolicyPlacementTests(unittest.TestCase):
    """Ověří, že kontrola oprávnění běží v CI pro každé PR, ale běžný commit ji nespouští."""

    def test_hook_is_defined_once_and_only_in_the_manual_stage(self):
        """Hook je jediná definice kontroly; fáze ``manual`` ho vyřadí z běžného commitu bez nativních knihoven."""
        hooks = [
            hook for repo in PRE_COMMIT_CONFIG["repos"] for hook in repo["hooks"] if hook["id"] == "permission-policy"
        ]
        self.assertEqual(len(hooks), 1)
        hook = hooks[0]
        self.assertEqual(hook.get("stages"), ["manual"])
        self.assertIs(hook.get("always_run"), True)
        self.assertIs(hook.get("pass_filenames"), False)
        self.assertNotIn("files", hook)
        self.assertIn("check_permission_policy", hook["entry"])

    def test_ci_job_is_ungated_and_runs_the_manual_hook(self):
        """Job nemá rozhodovací krok, podmínku ani filtr cest, takže zachytí i PR automatizace."""
        self.assertEqual(set(POLICY_WORKFLOW["jobs"]), {"permission-policy"})
        self.assertEqual(POLICY_WORKFLOW["permissions"], {"contents": "read"})
        self.assertNotIn("needs", POLICY_JOB)
        self.assertNotIn("if", POLICY_JOB)
        steps = POLICY_JOB["steps"]
        self.assertEqual([step["name"] for step in steps if "if" in step], [])
        pull_request = POLICY_WORKFLOW["on"]["pull_request"]
        self.assertEqual(set(pull_request), {"types", "branches"})
        self.assertEqual(pull_request["types"], WORKFLOW["on"]["pull_request"]["types"])
        self.assertEqual(pull_request["branches"], ["main", "test"])
        self.assertEqual(POLICY_WORKFLOW["on"]["push"]["branches"], ["main"])
        self.assertIn("workflow_dispatch", POLICY_WORKFLOW["on"])
        checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
        self.assertNotIn("ref", checkout.get("with", {}), "Výchozí ref PR je sloučený commit")
        self.assertEqual(steps[-1]["run"], "pre-commit run --hook-stage manual permission-policy --all-files")
        installation = " ".join(step["run"] for step in steps if "run" in step)
        for package in ("libgdal-dev", "libgeos-dev", "libmagic1"):
            self.assertIn(package, installation)

    def test_native_libraries_are_installed_identically_in_both_workflows(self):
        """Oba běhy validace oprávnění instalují stejné nativní knihovny, aby se jejich prostředí nerozešla."""
        name = "Install native libraries for permission validation"
        policy = next(step for step in POLICY_JOB["steps"] if step["name"] == name)
        pre_commit = STEPS["native_libraries"]
        self.assertEqual(pre_commit["name"], name)
        self.assertEqual(policy["run"].split(), pre_commit["run"].split())
        for package in ("libgdal-dev", "libgeos-dev", "libmagic1"):
            self.assertIn(package, policy["run"].split())

    def test_pre_commit_version_comes_from_the_compiled_development_requirements(self):
        """Workflow nainstaluje pre-commit ve verzi z ``requirements-dev.txt`` a ta musí být právě jedna."""
        self.assertTrue(any("webclient/requirements-dev.txt" in step.get("run", "") for step in POLICY_JOB["steps"]))
        lines = (ROOT / "webclient/requirements-dev.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sum(line.startswith("pre-commit==") for line in lines), 1)

    def test_pre_commit_workflow_does_not_run_the_check_itself(self):
        """Kontrola se nespouští podruhé v jobu ``pre-commit``, jehož kroky se u automatizace přeskakují."""
        commands = "\n".join(step.get("run", "") for step in JOB["steps"])
        self.assertNotIn("permission-policy", commands)
        self.assertNotIn("--hook-stage", commands)


if __name__ == "__main__":
    unittest.main()

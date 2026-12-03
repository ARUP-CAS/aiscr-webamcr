"""Izolované testy připravenosti nasazení a předání chyb."""

import base64
import contextlib
import io
import logging
import os
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts/ci_deployment/deploy_server.sh"
DEPLOY = ROOT / "scripts/prod_deploy.sh"


def executable(path, content):
    """Vytvoří náhradní příkaz v izolovaném dočasném adresáři.

    :param path: Cesta k vytvořenému souboru.
    :param content: Tělo náhradního shellového příkazu.
    """
    path.write_text("#!/bin/sh\n" + content, encoding="utf-8")
    path.chmod(0o755)


class DeploymentReadinessTest(unittest.TestCase):
    """Spouští wrapper s náhradami všech vnějších operací."""

    def setUp(self):
        """Připraví izolovaný adresář nasazení a náhradní příkazy."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.root / "logs").mkdir()
        (self.root / "scripts").mkdir()
        (self.root / "scripts/ci_deployment").mkdir()
        self.wrapper = self.root / "scripts/ci_deployment/deploy_server.sh"
        shutil.copy(WRAPPER, self.wrapper)
        shutil.copy(ROOT / "scripts/deployment_images.sh", self.root / "scripts/deployment_images.sh")
        self.last_tag = self.root / "logs/last_deployment_tag.txt"
        self.last_tag.write_text("previous\n", encoding="utf-8")
        executable(self.bin / "sudo", 'exec "$@"\n')
        executable(self.bin / "timeout", 'shift\nshift\nexec "$@"\n')
        executable(self.bin / "git", '[ "${TEST_FAILURE:-}" != git ]\n')
        executable(
            self.root / "scripts/prod_deploy.sh",
            'if [ "${TEST_FAILURE:-}" = remove ] && [ "${1:-}" = -x ]; then exit 1; fi\n'
            'if [ "${TEST_FAILURE:-}" = deploy ] && [ "${1:-}" != -x ]; then exit 1; fi\n'
            "exit 0\n",
        )
        executable(
            self.bin / "docker",
            '[ "$1" = service ] && [ "$2" = ps ] || exit 1\n'
            'case " $* " in *" --no-trunc "*" swarm_webamcr_web ") ;; *) exit 1 ;; esac\n'
            'if [ "${TEST_SCENARIO:-}" = error ]; then echo "Cannot connect to the Docker daemon" >&2; exit 1; fi\n'
            'case " $* " in\n'
            '  *" --filter desired-state=running "*) ;;\n'
            '  *"{{.Node}}"*"{{.Error}}"*) echo "web.1 node-2 Failed 5 seconds ago task: non-zero exit (1)"; exit 0 ;;\n'
            "  *) exit 1 ;;\n"
            "esac\n"
            'image="ghcr.io/arup-cas/aiscr-webamcr:1.2.3@sha256:abc"\n'
            'case "${TEST_SCENARIO:-}" in\n'
            "  missing) exit 0 ;;\n"
            '  starting) echo "$image Starting 5 seconds ago" ;;\n'
            '  failed) echo "$image Failed 5 seconds ago" ;;\n'
            '  wrong_image) echo "other:1.2.3 Running 5 seconds ago" ;;\n'
            '  *) echo "$image Running 5 seconds ago" ;;\n'
            "esac\n",
        )

    def run_wrapper(self, scenario="healthy", failure=""):
        """Spustí wrapper s náhradami a krátkým limitem čekání.

        :param scenario: Simulovaný stav úlohy služby.
        :param failure: Případné selhání předběžného kroku.
        :return: Výsledek podprocesu s návratovým kódem a výstupem.
        """
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ.get('PATH', '')}",
            "TEST_SCENARIO": scenario,
            "TEST_FAILURE": failure,
            "WEB_HEALTH_TIMEOUT_SECONDS": "2",
            "WEB_HEALTH_INTERVAL_SECONDS": "1",
        }
        return subprocess.run(
            ["bash", str(self.wrapper), "v1.2.3", str(self.root), "GitHub"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=40,
        )

    def test_healthy_new_candidate_records_tag(self):
        """Zdravý nový kandidát se zaznamená jako poslední úspěšná verze."""
        self.last_tag.chmod(0o640)
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "1.2.3\n")
        self.assertEqual(self.last_tag.stat().st_mode & 0o777, 0o640)

    def test_missing_unready_and_wrong_candidates_preserve_tag(self):
        """Neověřený nebo nesprávný kandidát předchozí verzi nepřepíše."""
        for scenario in ("missing", "error", "starting", "failed", "wrong_image"):
            with self.subTest(scenario=scenario):
                result = self.run_wrapper(scenario=scenario)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "previous\n")

    def test_failed_readiness_reports_task_state_and_docker_error(self):
        """Neúspěšná kontrola vypíše stav úloh i chybu Dockeru na výstup a do logu nasazení."""
        for scenario, expected in (
            ("failed", "node-2 Failed 5 seconds ago task: non-zero exit (1)"),
            ("error", "Cannot connect to the Docker daemon"),
        ):
            with self.subTest(scenario=scenario):
                result = self.run_wrapper(scenario=scenario)
                logs = sorted((self.root / "logs").glob("deployment_*.log"))
                self.assertIn(expected, result.stdout)
                self.assertIn(expected, "".join(log.read_text(encoding="utf-8") for log in logs))

    def test_failed_prerequisites_preserve_tag(self):
        """Selhání předběžného kroku ponechá předchozí úspěšnou verzi."""
        for failure in ("git", "remove", "deploy"):
            with self.subTest(failure=failure):
                result = self.run_wrapper(failure=failure)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "previous\n")

    def test_checkout_cannot_replace_the_active_controller(self):
        """Starší checkout nesmí odstranit pomocníka ani nahradit nasazovací skript."""
        executable(
            self.bin / "git",
            'if [ "$1" = checkout ]; then\n'
            "  rm -f scripts/deployment_images.sh\n"
            '  printf "#!/bin/sh\\nexit 99\\n" > scripts/prod_deploy.sh\n'
            "fi\n"
            "exit 0\n",
        )
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "1.2.3\n")

    def test_release_workflow_uses_the_bundled_controller(self):
        """Workflow zachová nový controller i při přepnutí na starší release."""
        workflow = (ROOT / ".github/workflows/deployment.yml").read_text(encoding="utf-8")
        script = workflow.split("<<'EOF'\n", 1)[1].split("\n          EOF", 1)[0]
        script = textwrap.dedent(script)
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as bundle:
            for name in ("ci_deployment/deploy_server.sh", "prod_deploy.sh", "deployment_images.sh"):
                bundle.add(self.root / "scripts" / name, arcname="scripts/" + name)
        executable(self.bin / "git", 'if [ "$1" = checkout ]; then rm -f scripts/deployment_images.sh; fi\n')
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ.get('PATH', '')}",
            "WEB_HEALTH_TIMEOUT_SECONDS": "2",
            "WEB_HEALTH_INTERVAL_SECONDS": "1",
        }
        result = subprocess.run(
            ["bash", "-s", "--", base64.b64encode(archive.getvalue()).decode(), "1.2.3", str(self.root), "GitHub"],
            input=script,
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "1.2.3\n")

    def test_dev_test_workflow_uses_the_bundled_controller(self):
        """Starý controller na serveru nesmí přepsat značku úspěšného release."""
        workflow = (ROOT / ".github/workflows/run-tests.yml").read_text(encoding="utf-8")
        script = workflow.split("<<'EOF'\n", 1)[1].split("\n          EOF", 1)[0]
        substitutions = {
            "${{ env.server_deploy_root }}": str(self.root),
            "${{ env.test_script }}": "scripts/start_selenium_tests.sh",
        }
        for expression, value in substitutions.items():
            script = script.replace(expression, value)
        executable(
            self.root / "scripts/ci_deployment/deploy_test_server.sh", "echo test > logs/last_deployment_tag.txt\n"
        )
        executable(self.root / "scripts/test_deploy.sh", "exit 0\n")
        executable(self.root / "scripts/start_selenium_tests.sh", 'printf "%s\\n" "$@" > test-args\n')
        # Skutečný "docker exec -i" čte standardní vstup, kterým se do "bash -s" předává vzdálený skript.
        # "script" uvnitř kontejneru předá návratový kód příkazu jen s volbou -e.
        executable(
            self.bin / "docker",
            'if [ "$1 $2" = "exec -i" ]; then\n'
            "  cat >/dev/null\n"
            '  case " $* " in *" -e "*) exit "${CLONE_STATUS:-0}" ;; esac\n'
            "fi\n"
            "exit 0\n",
        )
        executable(self.bin / "sudo", 'if [ "$1" = tee ]; then cat >/dev/null; exit 0; fi\nexec "$@"\n')
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ.get('PATH', '')}"}
        controller = (ROOT / "scripts/ci_deployment/deploy_test_server.sh").read_bytes()

        def run_remote(deploy, mode, number):
            arguments = [controller, deploy.encode(), mode.encode(), number.encode(), b"test", b"branch"]
            return subprocess.run(
                ["bash", "-s", "--", *[base64.b64encode(value).decode() for value in arguments]],
                input=textwrap.dedent(script),
                cwd=self.root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )

        result = run_remote("true", "vsechny", "")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "previous\n")
        self.assertEqual((self.root / "logs/last_test_deployment_tag.txt").read_text(encoding="utf-8"), "test\n")
        self.assertTrue((self.root / "test-args").exists(), "Po nasazení se testy nespustily:\n" + result.stdout)
        (self.root / "test-args").unlink()
        test_marker = self.root / "logs/last_test_deployment_tag.txt"
        test_marker.unlink()
        env["CLONE_STATUS"] = "1"
        result = run_remote("true", "vsechny", "")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("cloning the test database failed", result.stdout)
        self.assertFalse((self.root / "test-args").exists(), "Testy běžely po neúspěšném klonování databáze.")
        self.assertFalse(test_marker.exists())
        del env["CLONE_STATUS"]
        executable(self.root / "scripts/test_deploy.sh", 'if [ "$1" = -q ]; then exit 1; fi\n')
        result = run_remote("true", "vsechny", "")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "test-args").exists(), "Testy běžely po neúspěšném nasazení.")
        result = run_remote("false", "konkretni", "12")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "test-args").read_text(encoding="utf-8"), "-t\n12\n")
        marker = self.root / "unexpected-command"
        result = run_remote("false", "konkretni", f"$(touch {marker})")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid test number", result.stdout)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(shutil.which("timeout"), "GNU timeout is required")
    def test_stalled_docker_command_is_killed(self):
        """Zaseknutý Docker nemůže zablokovat zdravotní kontrolu ani závěrečný výpis stavu."""
        real_timeout = shutil.which("timeout")
        executable(self.bin / "timeout", f'exec "{real_timeout}" "$@"\n')
        executable(self.bin / "docker", "trap '' TERM\nsleep 30\n")
        start = time.monotonic()
        result = self.run_wrapper()
        self.assertNotEqual(result.returncode, 0)
        # Dotaz kontroly skončí do 4 s a závěrečný výpis do 12 s; neomezený výpis by přidal 30 s.
        self.assertLess(time.monotonic() - start, 25)
        self.assertIn("docker service ps failed with exit status", result.stdout)
        self.assertEqual(self.last_tag.read_text(encoding="utf-8"), "previous\n")


class DeploymentHelperFailureTest(unittest.TestCase):
    """Ověří předání chyb nasazovacího pomocníka bez použití Dockeru."""

    def setUp(self):
        """Připraví izolovaný adresář a náhrady příkazů."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        executable(
            self.bin / "mkdir",
            'case "$*" in *translations_backup*) exit 0 ;; *) exec /bin/mkdir "$@" ;; esac\n',
        )
        executable(self.bin / "sleep", "exit 0\n")
        executable(
            self.bin / "docker",
            'case "${TEST_FAILURE:-}:$1:$2" in\n'
            "  remove:stack:rm|pull:pull:*|deploy:stack:deploy) exit 1 ;;\n"
            "  inspect:stack:ls) exit 1 ;;\n"
            "  network:network:inspect|network:network:create) exit 1 ;;\n"
            "esac\n"
            'case "${TEST_FAILURE:-}:$*" in\n'
            '  update_web:"service update "*_web | update_proxy:"service update "*_proxy) exit 1 ;;\n'
            "esac\n"
            'if [ "$1" = stack ] && [ "$2" = ls ] && [ "${TEST_FAILURE:-}" != absent ]; then echo swarm_webamcr; fi\n'
            "exit 0\n",
        )

    def run_helper(self, failure, *arguments):
        """Spustí pomocný skript s nastaveným simulovaným selháním.

        :param failure: Typ chyby, kterou má náhradní Docker vrátit.
        :param arguments: Argumenty nasazovacího skriptu.
        :return: Výsledek podprocesu s návratovým kódem a výstupem.
        """
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ.get('PATH', '')}", "TEST_FAILURE": failure}
        return subprocess.run(
            ["bash", str(DEPLOY), *arguments], cwd=self.root, env=env, capture_output=True, text=True, timeout=20
        )

    def test_remove_failure_is_nonzero(self):
        """Chyba odstranění stacku vrátí nenulový kód."""
        result = self.run_helper("remove", "-x")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_stack_inspection_failure_is_nonzero(self):
        """Chyba zjišťování stacku se nevyhodnotí jako jeho nepřítomnost."""
        result = self.run_helper("inspect", "-x")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_network_pull_and_deploy_failures_are_nonzero(self):
        """Chyby sítě, stažení a nasazení se předají volajícímu."""
        for failure in ("network", "pull", "deploy"):
            with self.subTest(failure=failure):
                result = self.run_helper(failure, "GitHub", "-t", "1.2.3")
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_success_remains_zero(self):
        """Úspěšné nasazení i aktualizace služeb zachovají nulový návratový kód."""
        for option in ("-t", "-u"):
            with self.subTest(option=option):
                result = self.run_helper("", "GitHub", option, "1.2.3")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_update_failures_are_nonzero(self):
        """Chyba aktualizace služby, chybějící stack i chyba jeho zjištění se předají volajícímu."""
        for failure in ("update_web", "update_proxy", "absent", "inspect"):
            with self.subTest(failure=failure):
                result = self.run_helper(failure, "GitHub", "-u", "1.2.3")
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_value_and_unknown_option_are_nonzero(self):
        """Chybějící tag nebo neznámá volba neskončí úspěchem."""
        for arguments in (("-u",), ("-t",), ("-z",)):
            with self.subTest(arguments=arguments):
                result = self.run_helper("", "GitHub", *arguments)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)


class TestStackDeployFailureTest(unittest.TestCase):
    """Ověří, že skript testovacího nasazení předá chybu volajícímu."""

    def setUp(self):
        """Připraví izolovaný adresář a náhrady příkazů."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.calls = self.root / "docker-calls"
        executable(self.bin / "git", "echo abcdef12\n")
        executable(self.bin / "sleep", "exit 0\n")
        executable(
            self.bin / "docker",
            'echo "$*" >> "$DOCKER_CALLS"\n'
            'case "${TEST_FAILURE:-}:$*" in\n'
            '  web:"build -t test_web "* | proxy:"build -t test_proxy "*) exit 1 ;;\n'
            '  redis:"build -t test_redis "* | deploy:"stack deploy "* | remove:"stack rm "*) exit 1 ;;\n'
            "esac\n"
            "exit 0\n",
        )

    def run_script(self, failure, option):
        """Spustí skript testovacího nasazení s nastaveným simulovaným selháním.

        :param failure: Typ chyby, kterou má náhradní Docker vrátit.
        :param option: Přepínač nasazovacího skriptu.
        :return: Výsledek podprocesu s návratovým kódem a výstupem.
        """
        self.calls.write_text("", encoding="utf-8")
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ.get('PATH', '')}",
            "HOME": str(self.root),
            "DOCKER_CALLS": str(self.calls),
            "TEST_FAILURE": failure,
        }
        return subprocess.run(
            ["bash", str(ROOT / "scripts/test_deploy.sh"), option],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_failed_build_does_not_deploy(self):
        """Neúspěšné sestavení obrazu skončí chybou a stack se nenasadí."""
        for failure in ("web", "proxy", "redis"):
            with self.subTest(failure=failure):
                result = self.run_script(failure, "-q")
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("stack deploy", self.calls.read_text(encoding="utf-8"))

    def test_deploy_and_removal_failures_are_nonzero(self):
        """Chyba nasazení i odstranění stacku se předá volajícímu."""
        for failure, option in (("deploy", "-q"), ("remove", "-x")):
            with self.subTest(failure=failure):
                result = self.run_script(failure, option)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_success_remains_zero(self):
        """Úspěšné odstranění i nasazení vrátí nulový kód."""
        for option, command in (("-x", "stack rm"), ("-q", "stack deploy")):
            with self.subTest(option=option):
                result = self.run_script("", option)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(command, self.calls.read_text(encoding="utf-8"))


class SeleniumRunnerStatusTest(unittest.TestCase):
    """Ověří, že pád spouštěče testů neskončí jako úspěšný běh."""

    def setUp(self):
        """Připraví izolovaný adresář pro výsledky a náhrady příkazů."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def run_runner(self, output, returncode):
        """Spustí ``webclient/run_tests.py`` s náhradou testů, které svůj výstup vypisují se zpožděním.

        :param output: Simulovaný výstup ``manage.py test``.
        :param returncode: Simulovaný návratový kód ``manage.py test``.
        :return: Dvojice návratového kódu spouštěče a obsahu souhrnu, nebo ``None``, pokud souhrn nevznikl.
        """

        class SlowPipe(io.StringIO):
            """Roura, ze které se řádky čtou se zpožděním, takže čtecí vlákno zaostává za koncem procesu."""

            def readline(self):
                """Vrátí další řádek až po krátké prodlevě.

                :return: Další řádek, na konci vstupu prázdný řetězec.
                """
                time.sleep(0.05)
                return super().readline()

        process = mock.Mock(stdout=SlowPipe(output), stderr=io.StringIO(), returncode=returncode)
        logstash = mock.Mock()
        logstash.TCPLogstashHandler.return_value = logging.NullHandler()
        real_open = open

        def redirected_open(path, *args, **kwargs):
            return real_open(str(path).replace("/vol/web/selenium_test", str(self.root)), *args, **kwargs)

        summary = self.root / "test_summary.env"
        summary.unlink(missing_ok=True)
        status = 0
        modules = mock.patch.dict(sys.modules, {"logstash": logstash})
        arguments = mock.patch.object(sys, "argv", ["run_tests.py"])
        processes = mock.patch.multiple(subprocess, run=mock.DEFAULT, Popen=mock.Mock(return_value=process))
        files = mock.patch.multiple("builtins", open=redirected_open, exit=sys.exit)
        with modules, arguments, processes, files, contextlib.redirect_stdout(io.StringIO()):
            try:
                runpy.run_path(str(ROOT / "webclient/run_tests.py"))
            except SystemExit as error:
                status = error.code
        return status, summary.read_text(encoding="utf-8") if summary.exists() else None

    def test_failed_tests_are_reported_by_the_summary(self):
        """Neúspěšné testy skončí nulovým kódem, aby workflow stáhl výsledky a vyhodnotil souhrn."""
        for output, returncode, expected in (
            ("Ran 3 tests in 1s\n\nOK\n", 0, "PASSED=3\nFAILED=0\n"),
            ("Ran 3 tests in 1s\n\nFAILED (failures=1, errors=1)\n", 1, "PASSED=1\nFAILED=2\n"),
        ):
            with self.subTest(returncode=returncode):
                self.assertEqual(self.run_runner(output, returncode), (0, expected))

    def test_run_without_results_is_nonzero(self):
        """Pád před vypsáním výsledků vrátí chybu a nevytvoří souhrn."""
        status, summary = self.run_runner("Traceback (most recent call last):\n", 1)
        self.assertNotIn(status, (0, None))
        self.assertIsNone(summary)

    def test_start_script_returns_the_runner_status(self):
        """Spouštěcí skript předá návratový kód spouštěče ve všech režimech na popředí."""
        # "script" uvnitř kontejneru předá návratový kód příkazu jen s volbou -e.
        executable(self.root / "docker", '[ "$1" = ps ] && exit 0\ncase " $* " in *" -e "*) exit 7 ;; esac\nexit 0\n')
        env = {**os.environ, "PATH": f"{self.root}:{os.environ.get('PATH', '')}"}
        for arguments in ((), ("-f",), ("-t", "5")):
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    ["bash", str(ROOT / "scripts/start_selenium_tests.sh"), *arguments],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(result.returncode, 7, result.stdout + result.stderr)


class WebImagePolicyGateTest(unittest.TestCase):
    """Ověří umístění kontroly matice v sestavovaném runtime obrazu."""

    def test_runtime_checks_packaged_application_before_publication(self):
        """Runtime vrstva spouští kontrolu po kopírování aplikace a před startem."""
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        runtime = dockerfile.split(" AS runtime", 1)[1]
        check = "RUN python3 manage.py check_permission_policy --settings=webclient.settings.permissions_check"
        self.assertEqual(runtime.count(check), 1)
        self.assertLess(runtime.index("COPY --from=app-builder /code /code"), runtime.index(check))
        self.assertLess(runtime.index("WORKDIR /code"), runtime.index(check))
        self.assertLess(runtime.index(check), runtime.index("USER user"))


if __name__ == "__main__":
    unittest.main()

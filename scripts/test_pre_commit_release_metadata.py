"""Ověří, že vydání zapisuje verzi do ``CITATION.cff`` a npm manifestů a pushne je jediným commitem."""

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
WORKFLOW = ROOT / ".github/workflows/new-version.yml"
RELEASE_FILES = ("CITATION.cff", "package.json", "package-lock.json")
RELEASE_STEPS = ("Update CITATION.cff", "Write package version", "Commit release metadata", "Set final SHA")
ROOT_VERSION_LINES = {"package.json": ("1", "1"), "package-lock.json": ("2", "2")}


def load_workflow():
    """Načte release workflow bez převodu hodnot, stejně jako ostatní regresní testy workflow.

    :return: Slovník workflow ``new-version.yml``.
    """
    return yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def release_steps():
    """Vrátí kroky jobu ``update_files``, který připravuje soubory vydání.

    :return: Seznam kroků jobu v pořadí workflow.
    """
    return load_workflow()["jobs"]["update_files"]["steps"]


def release_step_errors(steps):
    """Najde porušení pořadí, podmínek a pushů v krocích jobu ``update_files``.

    Zápis ``CITATION.cff`` i verze npm manifestů musí skončit dřív, než jediný krok commitne a pushne. Odmítnutý tag
    tak nezmění ``main`` a tag ukáže na commit se všemi soubory vydání.

    :param steps: Kroky jobu ``update_files``.
    :return: Popisy porušení; prázdný seznam znamená vyhovující job.
    """
    names = [step.get("name", "") for step in steps]
    errors = []
    if tuple(names[-len(RELEASE_STEPS) :]) != RELEASE_STEPS:
        errors.append(f"update_files must end with {list(RELEASE_STEPS)}; found {names}")
    pushing = [step.get("name", "") for step in steps if "git push" in step.get("run", "")]
    if pushing != ["Commit release metadata"]:
        errors.append(f"only 'Commit release metadata' may push; pushing steps: {pushing}")
    conditional = [step.get("name", "") for step in steps if step.get("name") in RELEASE_STEPS and "if" in step]
    if conditional:
        errors.append(f"release file steps must run on every release; conditional steps: {conditional}")
    return errors


def step_run(name):
    """Vrátí shellový zdroj kroku jobu ``update_files``.

    :param name: Název kroku ve workflow.
    :return: Text klíče ``run`` daného kroku.
    """
    return next(step for step in release_steps() if step.get("name") == name)["run"]


class ReleaseWorkflowTests(unittest.TestCase):
    """Statické kontroly formuláře vydání a pořadí kroků jobu ``update_files``."""

    def test_release_form_has_no_citation_switch(self):
        """Formulář vydání nenabízí vypnutí ``CITATION.cff`` a krok citace běží vždy."""
        inputs = load_workflow()["on"]["workflow_dispatch"]["inputs"]
        self.assertNotIn("citation_update", inputs)
        self.assertNotIn("citation_update", WORKFLOW.read_text(encoding="utf-8"))
        citation = next(step for step in release_steps() if step.get("name") == "Update CITATION.cff")
        self.assertNotIn("if", citation)

    def test_release_files_are_written_before_the_only_push(self):
        """Job zapíše oba druhy souborů vydání před jediným krokem, který pushuje."""
        self.assertEqual(release_step_errors(release_steps()), [])

    def test_order_check_rejects_push_before_version(self):
        """Kontrola odmítne commit před zápisem verze i push z kroku citace."""
        steps = release_steps()
        names = [step.get("name") for step in steps]
        commit = steps[names.index("Commit release metadata")]
        reordered = [step for step in steps if step is not commit]
        reordered.insert(names.index("Write package version"), commit)
        self.assertTrue(release_step_errors(reordered))
        pushing_citation = [
            (
                dict(step, run=step["run"] + "\ngit push origin main\n")
                if step.get("name") == "Update CITATION.cff"
                else step
            )
            for step in steps
        ]
        self.assertTrue(release_step_errors(pushing_citation))

    def test_release_steps_take_the_tag_from_their_environment(self):
        """Nové kroky čtou tag z ``env`` kroku a jejich shellový zdroj neobsahuje výraz GitHub Actions."""
        for name, variable in (("Write package version", "NEW_TAG"), ("Commit release metadata", "VERSION")):
            step = next(step for step in release_steps() if step.get("name") == name)
            self.assertEqual(step["env"][variable], "${{ inputs.new_tag }}")
            self.assertNotIn("${{", step["run"])


class ReleaseStepExecutionTests(unittest.TestCase):
    """Spustí skutečné kroky jobu ``update_files`` nad kopiemi souborů vydání a lokálním repozitářem."""

    def setUp(self):
        """Připraví izolovaný Git, npm a ``python3`` bez zásahu do uživatelské konfigurace."""
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT")))).resolve()
        self.bash = bash_executable()
        self.assertIsNotNone(self.bash, "Bash is required for release metadata regression tests")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        shim = self.bin / "python3"
        shim.write_text('#!/usr/bin/env bash\nexec "$PYTHON_TEST_EXE" "$@"\n', encoding="utf-8", newline="\n")
        shim.chmod(0o755)
        (self.root / "home").mkdir()
        (self.root / "gitconfig").write_text(
            "[user]\n\tname = Release Fixture\n\temail = fixture@example.invalid\n"
            "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n",
            encoding="utf-8",
        )
        self.environment = dict(
            os.environ,
            HOME=(self.root / "home").as_posix(),
            GIT_CONFIG_GLOBAL=(self.root / "gitconfig").as_posix(),
            GIT_CONFIG_NOSYSTEM="1",
            NPM_CONFIG_CACHE=(self.root / "npm-cache").as_posix(),
            NPM_CONFIG_USERCONFIG=(self.root / "npmrc").as_posix(),
            NPM_CONFIG_UPDATE_NOTIFIER="false",
            PYTHON_TEST_EXE=Path(sys.executable).as_posix(),
            TEST_BIN=self.bin.as_posix(),
        )
        for tool in ("git", "npm"):
            found = self.run_step(f"command -v {tool}", self.root)
            self.assertEqual(found.returncode, 0, f"{tool} is required for release metadata regression tests")

    def run_step(self, script, cwd, **values):
        """Spustí skutečný blok workflow v Bashi s testovacím ``python3`` na začátku ``PATH``.

        :param script: Shellový zdroj kroku nebo kontrolní příkaz.
        :param cwd: Pracovní složka, v níž krok běží.
        :param values: Proměnné prostředí kroku, například ``NEW_TAG``.
        :return: Výsledek procesu s odděleným stdout a stderr.
        """
        prefix = (
            'test_bin="$TEST_BIN"\n'
            'if command -v cygpath > /dev/null 2>&1; then test_bin="$(cygpath -u "$test_bin")"; fi\n'
            'export PATH="$test_bin:$PATH"\n'
        )
        return subprocess.run(
            [self.bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", prefix + script],
            cwd=cwd,
            env=dict(self.environment, **values),
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=180,
        )

    def git(self, cwd, *arguments):
        """Spustí Git s izolovanou konfigurací testu.

        :param cwd: Repozitář, v němž příkaz běží.
        :param arguments: Argumenty příkazu ``git``.
        :return: Standardní výstup příkazu bez okrajových bílých znaků.
        """
        result = subprocess.run(
            ["git", *arguments],
            cwd=cwd,
            env=self.environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def seed(self, path):
        """Vytvoří repozitář s kopiemi souborů vydání a pevnou výchozí verzí.

        :param path: Složka nového repozitáře.
        :return: Cesta k repozitáři s jedním commitem na větvi ``main``.
        """
        path.mkdir()
        self.git(path, "init", "-q")
        for name in RELEASE_FILES:
            content = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
            (path / name).write_bytes(content)
        initial_version = "1.0.0"
        self.write_root_versions(path, (initial_version,) * 3)
        citation = path / "CITATION.cff"
        citation_text = citation.read_text(encoding="utf-8")
        citation_text = re.sub(r"^version:.*$", f'version: "v{initial_version}"', citation_text, flags=re.MULTILINE)
        citation.write_text(citation_text, encoding="utf-8", newline="\n")
        self.git(path, "add", *RELEASE_FILES)
        self.git(path, "commit", "-q", "-m", "fixture")
        return path

    def manifest_versions(self, path):
        """Přečte všechna pole kořenové verze z npm manifestů.

        :param path: Repozitář s ``package.json`` a ``package-lock.json``.
        :return: Trojice verzí z ``package.json``, kořene a ``packages[""]`` zámku.
        """
        package = json.loads((path / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((path / "package-lock.json").read_text(encoding="utf-8"))
        return package["version"], lock["version"], lock["packages"][""]["version"]

    def write_root_versions(self, path, versions):
        """Přepíše kořenová pole verze npm manifestů bez npm, aby test určil, co kontrola kroku uvidí.

        Mění jen řádky kořenové verze a zachovává konce řádků LF, jak je zapisuje ``seed``.

        :param path: Repozitář s ``package.json`` a ``package-lock.json``.
        :param versions: Verze pro ``package.json``, kořen zámku a ``packages[""]`` zámku v tomto pořadí.
        """
        current = self.manifest_versions(path)
        package = path / "package.json"
        text = package.read_text(encoding="utf-8")
        package.write_text(
            text.replace(f'"version": "{current[0]}"', f'"version": "{versions[0]}"', 1), encoding="utf-8", newline="\n"
        )
        lock = path / "package-lock.json"
        root, separator, packages = lock.read_text(encoding="utf-8").partition('"packages"')
        root = root.replace(f'"version": "{current[1]}"', f'"version": "{versions[1]}"', 1)
        packages = packages.replace(f'"version": "{current[2]}"', f'"version": "{versions[2]}"', 1)
        lock.write_text(root + separator + packages, encoding="utf-8", newline="\n")
        self.assertEqual(self.manifest_versions(path), tuple(versions))

    def numstat(self, path, revision=None):
        """Vrátí počty změněných řádků npm manifestů.

        :param path: Repozitář, jehož změny se počítají.
        :param revision: Rozsah revizí; bez něj pracovní strom proti ``HEAD``.
        :return: Slovník ``soubor -> (přidané, odebrané)``.
        """
        arguments = ["diff", "--numstat", *([revision] if revision else []), "--", "package.json", "package-lock.json"]
        lines = self.git(path, *arguments).splitlines()
        return {name: (added, deleted) for added, deleted, name in (line.split("\t") for line in lines)}

    def test_version_step_writes_only_the_root_version_lines(self):
        """Tag ``v2.0.0-alpha.3`` změní přesně tři řádky a opakovaný běh nad commitem už nic nemění."""
        work = self.seed(self.root / "work")
        result = self.run_step(step_run("Write package version"), work, NEW_TAG="v2.0.0-alpha.3")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.manifest_versions(work), ("2.0.0-alpha.3",) * 3)
        self.assertEqual(self.numstat(work), ROOT_VERSION_LINES)

        self.git(work, "commit", "-q", "-am", "release fixture")
        repeated = self.run_step(step_run("Write package version"), work, NEW_TAG="v2.0.0-alpha.3")
        self.assertEqual(repeated.returncode, 0, repeated.stderr + repeated.stdout)
        self.assertEqual(self.git(work, "status", "--porcelain"), "")

    def test_version_step_refuses_a_tag_npm_does_not_write_as_given(self):
        """Tag, který npm přepíše nebo odmítne, krok ukončí chybou se jménem tagu.

        Test nepředpokládá, jak npm runneru tag zpracuje: ať ho normalizuje, nebo odmítne, krok skončí nenulovým kódem
        a výstup uvede tag. Zprávu kontroly hodnot nezávisle na npm ověřuje
        ``test_value_check_names_each_root_version_field_left_behind``.
        """
        for index, tag in enumerate(("v2.0.0-rc.01", "v2.0.0-rc..1")):
            with self.subTest(tag=tag):
                work = self.seed(self.root / f"work-{index}")
                result = self.run_step(step_run("Write package version"), work, NEW_TAG=tag)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertIn(tag, output)

    def test_value_check_names_each_root_version_field_left_behind(self):
        """Kontrola hodnot odmítne manifest s jedním nezapsaným kořenovým polem verze a pole i tag pojmenuje.

        Místo npm runneru běží prázdný ``npm`` z testovacího ``PATH``, takže výsledek nezávisí na verzi npm. Všechna
        tři pole mají verzi tagu kromě jednoho, které zůstane na ``1.0.0``; vypuštění kteréhokoli pole z kontroly hodnot
        tak některý běh tohoto testu odhalí.
        """
        stub = self.bin / "npm"
        stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
        stub.chmod(0o755)
        fields = ("package.json version", "package-lock.json version", 'package-lock.json packages[""].version')
        for index, field in enumerate(fields):
            with self.subTest(field=field):
                work = self.seed(self.root / f"work-{index}")
                versions = ["2.0.0-alpha.3"] * len(fields)
                versions[index] = "1.0.0"
                self.write_root_versions(work, versions)
                result = self.run_step(step_run("Write package version"), work, NEW_TAG="v2.0.0-alpha.3")
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertIn("v2.0.0-alpha.3", output)
                self.assertIn(f"{field}='1.0.0'", output)

    def test_version_step_refuses_changes_beyond_the_version_lines(self):
        """Kontrola rozdílu odmítne manifest, ve kterém se kromě kořenové verze změnil i jiný řádek."""
        work = self.seed(self.root / "work")
        package = work / "package.json"
        package.write_text(
            package.read_text(encoding="utf-8").replace('"private": true', '"private": false'), encoding="utf-8"
        )
        result = self.run_step(step_run("Write package version"), work, NEW_TAG="v2.0.0-alpha.3")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("npm changed more than the root version lines", result.stdout + result.stderr)

    def test_release_commit_carries_every_release_file_once(self):
        """Kroky jobu pushnou jeden commit se třemi soubory vydání a opakovaný běh téhož dne nic nepushne."""
        remote = self.root / "remote.git"
        self.git(self.root, "init", "-q", "--bare", remote.as_posix())
        seed = self.seed(self.root / "seed")
        self.git(seed, "push", "-q", remote.as_posix(), "main")
        before = self.git(remote, "rev-parse", "main")

        for attempt in ("first", "second"):
            work = self.root / attempt
            self.git(self.root, "clone", "-q", "--branch", "main", remote.as_posix(), work.as_posix())
            for name, variable in (
                ("Update CITATION.cff", "VERSION"),
                ("Write package version", "NEW_TAG"),
                ("Commit release metadata", "VERSION"),
            ):
                result = self.run_step(step_run(name), work, **{variable: "v2.0.0-alpha.3"})
                self.assertEqual(result.returncode, 0, f"{attempt} {name}: {result.stderr}{result.stdout}")
            if attempt == "first":
                released = self.git(remote, "rev-parse", "main")
                self.assertEqual(self.git(remote, "rev-parse", "main~1"), before)
                changed = self.git(remote, "diff", "--name-only", "main~1", "main").splitlines()
                self.assertEqual(sorted(changed), sorted(RELEASE_FILES))
                self.assertEqual(self.numstat(remote, "main~1..main"), ROOT_VERSION_LINES)
                self.assertIn('version: "v2.0.0-alpha.3"', self.git(remote, "show", "main:CITATION.cff"))
                self.assertEqual(self.manifest_versions(work), ("2.0.0-alpha.3",) * 3)
            else:
                self.assertIn("No changes to commit.", result.stdout)
                self.assertEqual(self.git(remote, "rev-parse", "main"), released)


if __name__ == "__main__":
    unittest.main()

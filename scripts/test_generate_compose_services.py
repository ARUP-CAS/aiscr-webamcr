"""Regresní testy tabulky služeb compose souborů v dokumentaci nasazení."""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))
import generate_module_docs as generator  # noqa: E402  # pylint: disable=wrong-import-position

DIGEST = "sha256:" + "a" * 64

# Ostatní kroky plného běhu, které do izolovaného projektu nepatří.
OTHER_FULL_RUN_STEPS = (
    "generate_all_modules",
    "generate_docs_scripts_docs",
    "generate_project_scripts_docs",
    "generate_url_routing_rst",
    "generate_signals_rst",
    "generate_permissions_rst",
    "generate_management_commands_rst",
    "generate_export_structure_rst",
    "generate_docker_images_rst",
    "generate_js_libraries_rst",
    "generate_github_actions_rst",
)


def table_rows(page: str) -> list:
    """Vrátí řádky generované tabulky jako seznamy buněk včetně záhlaví.

    :param page: Úplný text stránky s generovaným blokem.
    :return: Seznam řádků; každý řádek je seznam textů buněk.
    """
    block = page.split(generator.COMPOSE_SERVICES_BEGIN, 1)[1].split(generator.COMPOSE_SERVICES_END, 1)[0]
    rows = []
    for line in block.splitlines():
        if line.startswith("   * - "):
            rows.append([line[len("   * - ") :]])
        elif line.startswith("     - ") and rows:
            rows[-1].append(line[len("     - ") :])
    return rows


class ComposeServiceSourceTests(unittest.TestCase):
    """Ověří text buňky pro stažený obraz, lokální sestavení a nedefinovaný zdroj."""

    def test_cell_states_pulled_image_or_local_build(self):
        """Proměnná obrazu zůstane, tag a digest se vynechají a build uvede Dockerfile."""
        for definition, expected in (
            ({"image": "${amcr_image}"}, "obraz ``${amcr_image}``"),
            ({"image": f"grafana/grafana-enterprise:13.3@{DIGEST}"}, "obraz ``grafana/grafana-enterprise``"),
            ({"build": {"context": ".", "dockerfile": "Dockerfile-DEV"}}, "build ``Dockerfile-DEV``"),
            ({"build": {"context": "./proxy"}}, "build ``proxy/Dockerfile``"),
            ({"build": "./redis", "image": "redis:8.10.3"}, "build ``redis/Dockerfile``"),
        ):
            with self.subTest(definition=definition):
                self.assertEqual(generator.compose_service_source(definition), expected)

    def test_service_without_build_or_image_has_no_source(self):
        """Služba bez ``build`` i ``image`` nemá z čeho vzít obraz."""
        self.assertIsNone(generator.compose_service_source({"command": "true"}))


class ComposeServicesTableTests(unittest.TestCase):
    """Ověří obsah tabulky, zachování ručního textu a selhání bez přepsání stránky."""

    def setUp(self):
        """Připraví izolovaný projekt se soubory všech tří režimů nasazení."""
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TEMP_ROOT"))))
        self.docs = self.root / "docs"
        self.page = self.docs / generator.COMPOSE_SERVICES_PAGE
        self.page.parent.mkdir(parents=True)
        self.prefix = "Nasazování\n==========\n\nAutorský úvod.\n\n"
        self.suffix = "\nAutorský závěr.\n"
        self.write_page(generator.COMPOSE_SERVICES_BEGIN + "\n\n" + generator.COMPOSE_SERVICES_END + "\n")
        self.services = {
            "docker-compose.yml": {
                "web": {"image": "${amcr_image}"},
                "sidecar": {"image": f"eeacms/rsync:3.1@{DIGEST}"},
                "cadvisor": {"image": "gcr.io/cadvisor/cadvisor:v0.55.1"},
            },
            "docker-compose-proxy.yml": {"proxy": {"image": "${proxy_image}"}},
            "git_docker-compose.yml": {
                "web": {"build": {"context": ".", "dockerfile": "Dockerfile"}},
                "db": {"image": "postgis/postgis:16-3.4"},
                "redis": {"build": "./redis", "image": "redis:8.10.3"},
                "celery_worker": {"build": {"context": ".", "dockerfile": "Dockerfile-DEV"}},
            },
            "git_docker-compose-proxy.yml": {"proxy": {"build": {"context": "./proxy"}}},
            "docker-compose-dev-local-db.yml": {
                "web": {"build": {"context": ".", "dockerfile": "Dockerfile-DEV"}},
                "livereload": {"build": {"context": ".", "dockerfile": "Dockerfile-DEV"}},
            },
            # Soubor mimo popsané režimy: jeho služby se v tabulce objevit nesmějí.
            "docker-compose-dev-local-db-all-containers.yml": {"pgadmin": {"image": "dpage/pgadmin4"}},
        }
        self.descriptions = {
            name: f"Popis služby {name}."
            for name in ("web", "sidecar", "cadvisor", "proxy", "db", "redis", "celery_worker", "livereload")
        }
        self.write_inputs()
        self.enterContext(patch.object(generator, "project_root", self.root))
        self.enterContext(patch.object(generator, "docs_dir", self.docs))
        self.enterContext(patch.object(generator, "changes_detected", False))

    def write_page(self, block: str):
        """Zapíše stránku s ručním textem kolem zadaného bloku.

        :param block: Text mezi úvodem a závěrem stránky.
        """
        self.page.write_text(self.prefix + block + self.suffix, encoding="utf-8")

    def write_inputs(self):
        """Zapíše compose soubory a metadata podle aktuálních slovníků testu."""
        for filename, services in self.services.items():
            (self.root / filename).write_text(yaml.safe_dump({"services": services}, sort_keys=False), encoding="utf-8")
        (self.docs / generator.COMPOSE_SERVICES_META_FILE).write_text(
            yaml.safe_dump({"services": self.descriptions}, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )

    def generate(self):
        """Obnoví tabulku a vrátí výstup generátoru.

        :return: Dvojice (návratová hodnota kroku, vypsaný text).
        """
        output = io.StringIO()
        with redirect_stdout(output):
            result = generator.generate_compose_services_rst()
        return result, output.getvalue()

    def assert_fails_naming(self, name: str):
        """Ověří selhání, které jmenuje problém a stránku ponechá beze změny.

        :param name: Text, který musí výstup generátoru obsahovat.
        """
        before = self.page.read_bytes()
        result, output = self.generate()
        self.assertFalse(result)
        self.assertIn(name, output)
        self.assertTrue(generator.changes_detected)
        self.assertEqual(self.page.read_bytes(), before)

    def test_rows_and_cells_follow_compose_files(self):
        """Řádky jdou v pořadí prvního výskytu a buňky popisují zdroj obrazu v každém režimu."""
        result, _ = self.generate()
        self.assertTrue(result)
        rows = table_rows(self.page.read_text(encoding="utf-8"))
        self.assertEqual(
            rows[0],
            [
                "Služba",
                "Popis",
                "``docker-compose.yml`` + ``docker-compose-proxy.yml``",
                "``git_docker-compose.yml`` + ``git_docker-compose-proxy.yml``",
                "``docker-compose-dev-local-db.yml``",
            ],
        )
        cells = {row[0]: row[2:] for row in rows[1:]}
        self.assertEqual(
            [row[0] for row in rows[1:]],
            [
                f"``{name}``"
                for name in ("web", "sidecar", "cadvisor", "proxy", "db", "redis", "celery_worker", "livereload")
            ],
        )
        self.assertEqual(
            cells["``web``"], ["obraz ``${amcr_image}``", "build ``Dockerfile``", "build ``Dockerfile-DEV``"]
        )
        self.assertEqual(cells["``sidecar``"], ["obraz ``eeacms/rsync``", "—", "—"])
        self.assertEqual(cells["``proxy``"], ["obraz ``${proxy_image}``", "build ``proxy/Dockerfile``", "—"])
        self.assertEqual(cells["``redis``"], ["—", "build ``redis/Dockerfile``", "—"])
        self.assertEqual(cells["``celery_worker``"], ["—", "build ``Dockerfile-DEV``", "—"])
        self.assertEqual(rows[1][1], "Popis služby web.")
        self.assertNotIn("``pgadmin``", cells)

    def test_generation_preserves_authored_text_and_is_idempotent(self):
        """Ruční text kolem bloku zůstane a druhý běh nic nezmění."""
        self.generate()
        page = self.page.read_text(encoding="utf-8")
        self.assertTrue(page.startswith(self.prefix + generator.COMPOSE_SERVICES_BEGIN))
        self.assertTrue(page.endswith(generator.COMPOSE_SERVICES_END + "\n" + self.suffix))
        self.assertTrue(generator.changes_detected)
        generator.changes_detected = False
        self.generate()
        self.assertFalse(generator.changes_detected)
        self.assertEqual(self.page.read_text(encoding="utf-8"), page)

    def test_stale_table_is_rewritten(self):
        """Řádek služby, která už v compose není, z tabulky zmizí."""
        self.write_page(
            generator.COMPOSE_SERVICES_BEGIN + "\n\n   * - ``memcached``\n\n" + generator.COMPOSE_SERVICES_END + "\n"
        )
        self.generate()
        self.assertNotIn("memcached", self.page.read_text(encoding="utf-8"))
        self.assertTrue(generator.changes_detected)

    def test_service_without_description_fails(self):
        """Služba bez popisu v metadatech zastaví generování a je jmenována."""
        self.services["docker-compose.yml"]["grafana"] = {"image": "grafana/grafana-enterprise:13.3"}
        self.write_inputs()
        self.assert_fails_naming("služba grafana nemá popis")

    def test_description_without_service_fails(self):
        """Popis služby, kterou žádný popsaný compose soubor nedefinuje, zastaví generování."""
        self.descriptions["pgadmin"] = "Webový správce databáze."
        self.write_inputs()
        self.assert_fails_naming("popis služby pgadmin")

    def test_service_defined_twice_within_one_mode_fails(self):
        """Služba ve dvou souborech jednoho režimu by měla nejednoznačnou buňku."""
        self.services["docker-compose-proxy.yml"]["web"] = {"image": "${amcr_image}"}
        self.write_inputs()
        self.assert_fails_naming("služba web je v jednom režimu definována")

    def test_non_utf8_compose_file_fails_without_traceback(self):
        """NeUTF-8 compose soubor se ohlásí jako problém a stránku nepřepíše."""
        (self.root / "docker-compose.yml").write_bytes(
            "services:\n  web:\n    image: web:1  # Žluťoučký\n".encode("iso-8859-2")
        )
        self.assert_fails_naming("docker-compose.yml nelze načíst")

    def test_non_string_image_fails_without_traceback(self):
        """Neplatná hodnota image se ohlásí jako problém a stránku nepřepíše."""
        self.services["docker-compose.yml"]["web"] = {"image": ["redis"]}
        self.write_inputs()
        self.assert_fails_naming("služba web v docker-compose.yml má neplatnou hodnotu image")

    def test_invalid_image_with_build_fails_without_traceback(self):
        """Neplatná hodnota image selže i u služby s build."""
        self.services["docker-compose.yml"]["web"] = {"build": ".", "image": "   "}
        self.write_inputs()
        self.assert_fails_naming("služba web v docker-compose.yml má neplatnou hodnotu image")

    def test_page_without_markers_fails(self):
        """Bez značek se blok nevloží na začátek stránky, generování selže."""
        self.write_page("Bez generovaného bloku.\n")
        self.assert_fails_naming(generator.COMPOSE_SERVICES_BEGIN)

    def test_full_run_regenerates_table_and_reports_change(self):
        """Plný běh tabulku obnoví a ohlásí kódem 1, aktuální tabulka vrátí 0."""
        for name in OTHER_FULL_RUN_STEPS:
            self.enterContext(patch.object(generator, name, return_value=True))
        self.enterContext(patch.object(sys, "argv", ["docs/generate_module_docs.py"]))
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
            generator.main()
        self.assertEqual(result.exception.code, 1)
        self.assertIn("``cadvisor``", self.page.read_text(encoding="utf-8"))
        generator.changes_detected = False
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(generator.main())

    def test_dependency_docs_only_does_not_touch_the_table(self):
        """Volba pro stránky závislostí tabulku služeb nespouští."""
        for name in ("generate_docker_images_rst", "generate_js_libraries_rst", "generate_github_actions_rst"):
            self.enterContext(patch.object(generator, name, return_value=True))
        self.enterContext(
            patch.object(generator, "generate_compose_services_rst", side_effect=AssertionError("compose services"))
        )
        self.enterContext(patch.object(sys, "argv", ["docs/generate_module_docs.py", "--dependency-docs-only"]))
        before = self.page.read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(generator.main())
        self.assertEqual(self.page.read_bytes(), before)


class RepositoryComposeServicesTests(unittest.TestCase):
    """Ověří, že skutečné compose soubory repozitáře jsou úplně popsané."""

    def test_repository_services_and_descriptions_match(self):
        """Každá služba popsaných režimů má popis a žádný popis nezůstal bez služby."""
        rows, problems = generator.collect_compose_services(ROOT)
        self.assertEqual(problems, [])
        descriptions, meta_problems = generator.load_compose_service_descriptions(
            ROOT / "docs" / generator.COMPOSE_SERVICES_META_FILE
        )
        self.assertEqual(meta_problems, [])
        self.assertEqual(sorted(rows), sorted(descriptions))
        self.assertIn("cadvisor", rows)
        self.assertNotIn("pgadmin", rows)


if __name__ == "__main__":
    unittest.main()

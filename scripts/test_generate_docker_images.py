"""Regrese čtení odkazů na container image, které generátor dokumentace vypisuje v přehledu image."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))
import generate_module_docs as generator  # noqa: E402  # pylint: disable=wrong-import-position

DIGEST = "sha256:" + "a" * 64


class DockerImageReferenceTests(unittest.TestCase):
    """Ověří, že připnutý digest nezmění název image ani zobrazenou verzi."""

    def test_digest_is_ignored_for_name_and_version(self):
        """Odkaz s digestem i bez něj dá stejný název a stejnou verzi."""
        for reference, name, version in (
            ("grafana/grafana-enterprise:13.3", "grafana/grafana-enterprise", "13.3"),
            (f"grafana/grafana-enterprise:13.3@{DIGEST}", "grafana/grafana-enterprise", "13.3"),
            (f"gcr.io/cadvisor/cadvisor:v0.55.1@{DIGEST}", "gcr.io/cadvisor/cadvisor", "v0.55.1"),
            (f"eeacms/rsync@{DIGEST}", "eeacms/rsync", "latest"),
            ("redis", "redis", "latest"),
        ):
            with self.subTest(reference=reference):
                self.assertEqual(generator.DockerImageScanner._base_image(reference), name)
                self.assertEqual(generator._extract_version(reference), version)

    def test_pinned_compose_images_keep_their_metadata_key(self):
        """Připnuté image v compose souboru se spárují se záznamem metadat podle názvu bez tagu."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose.yml").write_text(
                "services:\n"
                "  rsync:\n"
                f"    image: eeacms/rsync:3.1@{DIGEST}\n"
                "  web:\n"
                "    image: ${amcr_image}\n",
                encoding="utf-8",
            )
            versions = generator.DockerImageScanner(root).collect_versions()
        self.assertEqual(versions, {"eeacms/rsync": f"eeacms/rsync:3.1@{DIGEST}"})
        self.assertEqual(generator._check_missing_meta_images(versions, [{"image": "eeacms/rsync"}]), [])

    def test_versions_of_built_images_come_from_their_dockerfiles(self):
        """Verze image služby, která má v compose jen ``build:``, se čte z ``FROM`` jejího Dockerfile."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, reference in (("redis", "redis:8.12.0"), ("fedora", "fcrepo/fcrepo:7.1.0-tomcat10")):
                (root / name).mkdir()
                (root / name / "Dockerfile").write_text(f"FROM {reference}\n", encoding="utf-8")
            (root / "docker-compose-dev.yml").write_text("services:\n  redis:\n    build: ./redis\n", encoding="utf-8")
            versions = generator.DockerImageScanner(root).collect_versions()
        self.assertEqual(versions, {"redis": "redis:8.12.0", "fcrepo/fcrepo": "fcrepo/fcrepo:7.1.0-tomcat10"})

    def test_from_syntax_variants_yield_only_external_images(self):
        """Příznaky, velikost písmen, ``scratch`` a odkazy na dřívější stage nezkreslí seznam základních image."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "redis").mkdir()
            (root / "redis" / "Dockerfile").write_text(
                "FROM --platform=linux/amd64 redis:8.12.0 AS Base\n"
                "from postgis/postgis:16-3.4 as db\n"
                "FROM base AS final\n"
                "FROM scratch\n",
                encoding="utf-8",
            )
            images = generator.DockerImageScanner(root)._dockerfile_images()
        self.assertEqual(images, ["redis:8.12.0", "postgis/postgis:16-3.4"])

    def test_wrapped_image_value_is_read_whole(self):
        """Hodnota ``image:`` zalomená na další řádek se načte celá, ne jako prázdný název."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose.yml").write_text(
                "services:\n"
                "  redis-exporter:\n"
                "    image: \n"
                f"      oliver006/redis_exporter:v1.99.0-alpine@{DIGEST}\n"
                "  build-only:\n"
                "    build: ./redis\n",
                encoding="utf-8",
            )
            versions = generator.DockerImageScanner(root).collect_versions()
        self.assertEqual(
            versions,
            {"oliver006/redis_exporter": f"oliver006/redis_exporter:v1.99.0-alpine@{DIGEST}"},
        )

    def test_unreadable_compose_file_is_skipped(self):
        """Neplatný YAML ani soubor mimo UTF-8 neshodí sběr verzí, ostatní soubory se načtou."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose.yml").write_text(
                "services:\n  redis:\n    image: redis:8.12.0\n",
                encoding="utf-8",
            )
            (root / "docker-compose-broken.yml").write_text("services: [\n", encoding="utf-8")
            (root / "docker-compose-latin2.yml").write_bytes(
                "services:\n  db:\n    image: postgres:17  # Žluťoučký\n".encode("iso-8859-2")
            )
            with redirect_stderr(io.StringIO()) as stderr:
                versions = generator.DockerImageScanner(root).collect_versions()
        self.assertEqual(versions, {"redis": "redis:8.12.0"})
        output = stderr.getvalue()
        lines = output.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.startswith("warning:") for line in lines))
        self.assertTrue(any("docker-compose-broken.yml" in line for line in lines))
        self.assertTrue(any("docker-compose-latin2.yml" in line for line in lines))
        self.assertTrue(any("line" in line and "column" in line for line in lines))
        self.assertNotIn("⚠", output)

    def test_compose_file_without_services_is_skipped(self):
        """Soubor bez mapování services se přeskočí s varováním a označí jako chyba."""
        self.enterContext(mock.patch.object(generator, "_compose_load_failed", False))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose.yml").write_text("services: []\n", encoding="utf-8")
            with redirect_stderr(io.StringIO()) as stderr:
                versions = generator._parse_compose_versions(root)
        self.assertEqual(versions, {})
        self.assertTrue(generator._compose_load_failed)
        self.assertIn("warning: docker-compose.yml nemá sekci services", stderr.getvalue())

    def test_malformed_service_definition_is_skipped(self):
        """Služba bez mapování nebo s neplatnou hodnotou image se označí jako chyba."""
        self.enterContext(mock.patch.object(generator, "_compose_load_failed", False))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose.yml").write_text(
                "services:\n"
                "  bad:\n"
                "    - item\n"
                "  worse:\n"
                "    image: [redis]\n"
                "  blank:\n"
                '    image: "   "\n'
                "  missing:\n"
                "    image:\n",
                encoding="utf-8",
            )
            with redirect_stderr(io.StringIO()) as stderr:
                versions = generator._parse_compose_versions(root)
        self.assertEqual(versions, {})
        self.assertTrue(generator._compose_load_failed)
        output = stderr.getvalue()
        self.assertIn("služba bad nemá mapování", output)
        self.assertIn("služba worse má neplatnou hodnotu image", output)
        self.assertIn("služba blank má prázdnou hodnotu image", output)
        self.assertIn("služba missing má prázdnou hodnotu image", output)

    def test_warning_components_are_single_line(self):
        """Znaky nového řádku v názvu služby nerozdělí varování do více řádků."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose.yml").write_text('services:\n  "bad\\nkey": []\n', encoding="utf-8")
            with redirect_stderr(io.StringIO()) as stderr:
                generator.DockerImageScanner(root).collect_versions()
        lines = stderr.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("warning:"))
        self.assertIn("bad key", lines[0])

    def test_parse_compose_versions_marks_read_error(self):
        """Chyba compose souboru označí běh generování závislostí jako neúspěšný."""
        self.enterContext(mock.patch.object(generator, "_compose_load_failed", False))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose-broken.yml").write_text("services: [\n", encoding="utf-8")
            with redirect_stderr(io.StringIO()):
                versions = generator._parse_compose_versions(root)
        self.assertEqual(versions, {})
        self.assertTrue(generator._compose_load_failed)

    def test_compose_read_error_exits_generation(self):
        """Nečitelný compose soubor ukončí generování závislostí nenulovým kódem."""
        self.enterContext(mock.patch.object(generator, "_compose_load_failed", False))
        self.enterContext(
            mock.patch.object(
                generator,
                "generate_docker_images_rst",
                side_effect=lambda: setattr(generator, "_compose_load_failed", True),
            )
        )
        js_docs = self.enterContext(mock.patch.object(generator, "generate_js_libraries_rst", return_value=True))
        actions_docs = self.enterContext(mock.patch.object(generator, "generate_github_actions_rst", return_value=True))
        with redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit) as result:
            generator.generate_dependency_docs()
        self.assertEqual(result.exception.code, 2)
        self.assertIn("compose", stderr.getvalue().lower())
        js_docs.assert_not_called()
        actions_docs.assert_not_called()

    def test_compose_read_error_detected_before_missing_metadata(self):
        """Chyba compose souboru se pozná i při chybějícím docker_images_meta.yaml."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docker-compose-broken.yml").write_text("services: [\n", encoding="utf-8")
            docs = root / "docs"
            docs.mkdir()
            self.enterContext(mock.patch.object(generator, "project_root", root))
            self.enterContext(mock.patch.object(generator, "docs_dir", docs))
            self.enterContext(mock.patch.object(generator, "_compose_load_failed", False))
            with redirect_stderr(io.StringIO()):
                result = generator.generate_docker_images_rst()
        self.assertFalse(result)
        self.assertTrue(generator._compose_load_failed)


if __name__ == "__main__":
    unittest.main()

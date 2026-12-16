"""Regrese čtení odkazů na container image, které generátor dokumentace vypisuje v přehledu image."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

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
        self.assertIn("docker-compose-broken.yml", stderr.getvalue())
        self.assertIn("docker-compose-latin2.yml", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()

from pathlib import Path

import pytest

from scripts.check_container_image_reference_parity import (
    apply_compose_cross_fix,
    process_compose_files,
    scan_dockerfile,
)

DEV_COMPOSE = "docker-compose-dev-local-db-all-containers.yml"


def _compose(*services):
    return {"services": {name: {"image": image} for name, image in services}}


def test_cross_fix_reports_missing_prod_literal_when_not_whitelisted():
    """Ověří chybu pro literální repo bez produkčního literálu i whitelistu."""
    consumer = _compose(("cadvisor", "gcr.io/cadvisor/cadvisor:v0.55.1"))

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        {},
        set(),
        fix=False,
        verbose=False,
    )

    assert modified is False
    assert len(errors) == 1
    assert "whitelist" in errors[0]
    assert "gcr.io/cadvisor/cadvisor" in errors[0]


def test_cross_fix_allows_whitelisted_dev_only_repo():
    """Potvrdí, že explicitně whitelisted dev-only repo nevrací chybu."""
    consumer = _compose(("pgadmin", "dpage/pgadmin4:latest"))

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db-all-containers.yml"),
        {},
        set(),
        fix=False,
        verbose=False,
    )

    assert errors == []
    assert modified is False


def test_cross_fix_updates_mismatched_repo_present_in_prod():
    """Při fix režimu přepíše pin na produkční referenci, pokud repo existuje v prod."""
    consumer = _compose(("grafana", "grafana/grafana-enterprise:11.0.0"))
    prod_map = {"grafana/grafana-enterprise": "grafana/grafana-enterprise:12.4.2"}

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        prod_map,
        set(),
        fix=True,
        verbose=False,
    )

    assert errors == []
    assert modified is True
    assert consumer["services"]["grafana"]["image"] == "grafana/grafana-enterprise:12.4.2"


def test_cross_fix_skips_non_literal_images_without_error():
    """Neliterální image musí zůstat mimo cross-file porovnání bez falešné chyby."""
    consumer = _compose(("web", "${amcr_image}"), ("redis", "redis:8.4.0"))
    prod_map = {"redis": "redis:8.4.0"}

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        prod_map,
        set(),
        fix=False,
        verbose=False,
    )

    assert errors == []
    assert modified is False


def test_cross_fix_deduplicates_missing_prod_repo_errors():
    """Stejné chybějící repo v jednom consumer compose má být nahlášeno jen jednou."""
    consumer = _compose(
        ("cadvisor-a", "gcr.io/cadvisor/cadvisor:v0.55.1"),
        ("cadvisor-b", "gcr.io/cadvisor/cadvisor:v0.55.1"),
    )

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        {},
        set(),
        fix=False,
        verbose=False,
    )

    assert modified is False
    assert len(errors) == 1


def _write_root(root, service_yaml):
    """
    Založí dočasný kořen repozitáře s ``fedora/Dockerfile`` a jednou službou v dev compose.

    :param root: Adresář, do kterého se soubory zapíší.
    :param service_yaml: Řádky definice služby ``fcrepo`` bez odsazení.
    :return: Cesta k vytvořenému dev compose.
    """
    (root / "fedora").mkdir()
    (root / "fedora" / "Dockerfile").write_text("FROM fcrepo/fcrepo:7.1.0-tomcat10\n", encoding="utf-8")
    compose_path = root / DEV_COMPOSE
    body = "".join(f"    {line}\n" for line in service_yaml)
    compose_path.write_text(f"services:\n  fcrepo:\n{body}", encoding="utf-8")
    return compose_path


@pytest.mark.parametrize("fix", [False, True])
@pytest.mark.parametrize("tag", ["7.1.0-tomcat10", "7.0.0-tomcat10"])
def test_built_service_named_after_base_image_is_reported(tmp_path, tag, fix):
    """
    Služba s ``build:`` pojmenovaná jako základní image je chyba i při shodném tagu a ``--fix`` ji nemění.

    :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
    :param tag: Tag image ``fcrepo/fcrepo`` v dev compose.
    :param fix: Zda kontrola běží v opravném režimu.
    """
    compose_path = _write_root(tmp_path, [f"image: fcrepo/fcrepo:{tag}", "build: ./fedora"])
    original = compose_path.read_text(encoding="utf-8")

    errors, modified = process_compose_files(tmp_path, fix=fix, verbose=False)

    assert modified == []
    assert len(errors) == 1
    assert "'fcrepo' má build: a zároveň image:" in errors[0]
    assert compose_path.read_text(encoding="utf-8") == original


def test_scan_dockerfile_matches_stage_names_case_insensitively():
    """Odkaz na dřívější stage s jinou velikostí písmen není externí image."""
    scan = scan_dockerfile("FROM redis:8.12.0 AS Base\nFROM base AS final\nFROM FINAL\n")

    assert dict(scan.pins_by_repo) == {"redis": {"8.12.0"}}


def test_collision_check_covers_git_proxy_compose(tmp_path):
    """
    Kolize jmen se hlásí i v ``git_docker-compose-proxy.yml``.

    :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
    """
    (tmp_path / "proxy").mkdir()
    (tmp_path / "proxy" / "Dockerfile").write_text("FROM nginxinc/nginx-unprivileged:1.27.3\n", encoding="utf-8")
    (tmp_path / "git_docker-compose-proxy.yml").write_text(
        "services:\n  proxy:\n    build: ./proxy\n    image: nginxinc/nginx-unprivileged:1.27.3\n", encoding="utf-8"
    )

    errors, modified = process_compose_files(tmp_path, fix=False, verbose=False)

    assert modified == []
    assert len(errors) == 1
    assert "'proxy' má build: a zároveň image:" in errors[0]


def test_built_service_without_image_passes(tmp_path):
    """
    Služba s ``build:`` bez ``image:`` projde bez chyby.

    :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
    """
    _write_root(tmp_path, ["build: ./fedora"])

    assert process_compose_files(tmp_path, fix=False, verbose=False) == ([], [])


def test_base_image_without_build_is_not_a_name_collision():
    """Přímé použití základního image bez ``build:`` není kolize a srovnává se s produkcí."""
    consumer = _compose(("redis", "redis:8.4.0"))

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        {"redis": "redis:8.4.0"},
        {"redis"},
        fix=False,
        verbose=False,
    )

    assert errors == []
    assert modified is False

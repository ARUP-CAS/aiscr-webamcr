from pathlib import Path

import pytest

from scripts.check_container_image_reference_parity import apply_compose_cross_fix, build_yaml, process_compose_files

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
        {},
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
        {},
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
        {},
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
        {},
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
        {},
        fix=False,
        verbose=False,
    )

    assert modified is False
    assert len(errors) == 1


def test_cross_fix_uses_dockerfile_source_for_repo_alignment():
    """Repo může být srovnáno podle lokálního Dockerfile zdroje pravdy."""
    consumer = _compose(("redis", "redis:8.4.0"))

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        {},
        {"redis": "redis:8.4.0"},
        fix=False,
        verbose=False,
    )

    assert errors == []
    assert modified is False


def test_cross_fix_reports_dockerfile_source_drift():
    """Drift vůči Dockerfile source of truth musí vrátit chybu."""
    consumer = _compose(("redis", "redis:8.6.2"))

    errors, modified = apply_compose_cross_fix(
        consumer,
        Path("docker-compose-dev-local-db.yml"),
        {},
        {"redis": "redis:8.4.0"},
        fix=False,
        verbose=False,
    )

    assert modified is False
    assert len(errors) == 1
    assert "Dockerfile source" in errors[0]


def _write_fcrepo_root(root, compose_tag, dockerfile_tag):
    """
    Založí dočasný kořen repozitáře s dev compose a ``fedora/Dockerfile``.

    :param root: Adresář, do kterého se soubory zapíší.
    :param compose_tag: Tag image ``fcrepo/fcrepo`` v dev compose.
    :param dockerfile_tag: Tag image ``fcrepo/fcrepo`` ve ``FROM`` souboru ``fedora/Dockerfile``.
    :return: Cesta k vytvořenému dev compose.
    """
    (root / "fedora").mkdir()
    (root / "fedora" / "Dockerfile").write_text(f"FROM fcrepo/fcrepo:{dockerfile_tag}\n", encoding="utf-8")
    compose_path = root / DEV_COMPOSE
    compose_path.write_text(f"services:\n  fcrepo:\n    image: fcrepo/fcrepo:{compose_tag}\n", encoding="utf-8")
    return compose_path


def test_fcrepo_drift_against_fedora_dockerfile_is_reported(tmp_path):
    """
    Rozdílný tag fcrepo v dev compose a ``fedora/Dockerfile`` je chyba a soubor se nemění.

    :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
    """
    compose_path = _write_fcrepo_root(tmp_path, "7.0.0-tomcat10", "7.1.0-tomcat10")
    original = compose_path.read_text(encoding="utf-8")

    errors, modified = process_compose_files(tmp_path, fix=False, verbose=False)

    assert modified == []
    assert len(errors) == 1
    assert "fcrepo/fcrepo:7.0.0-tomcat10" in errors[0]
    assert "Dockerfile source 'fcrepo/fcrepo:7.1.0-tomcat10'" in errors[0]
    assert compose_path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("fix", [False, True])
def test_fcrepo_matching_fedora_dockerfile_passes(tmp_path, fix):
    """
    Shodný tag fcrepo projde bez chyby a bez zápisu i v režimu ``--fix``.

    :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
    :param fix: Zda kontrola běží v opravném režimu.
    """
    _write_fcrepo_root(tmp_path, "7.1.0-tomcat10", "7.1.0-tomcat10")

    errors, modified = process_compose_files(tmp_path, fix=fix, verbose=False)

    assert errors == []
    assert modified == []


@pytest.mark.parametrize("compose_tag", ["7.0.0-tomcat10", "7.2.0-tomcat10"])
def test_fcrepo_fix_aligns_compose_to_fedora_dockerfile(tmp_path, compose_tag):
    """
    Režim ``--fix`` srovná compose na pin z Dockerfile, i když je tag v compose novější.

    :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
    :param compose_tag: Výchozí tag image ``fcrepo/fcrepo`` v dev compose.
    """
    compose_path = _write_fcrepo_root(tmp_path, compose_tag, "7.1.0-tomcat10")

    errors, modified = process_compose_files(tmp_path, fix=True, verbose=False)

    assert errors == []
    assert modified == [compose_path]
    data = build_yaml().load(compose_path.read_text(encoding="utf-8"))
    assert data["services"]["fcrepo"]["image"] == "fcrepo/fcrepo:7.1.0-tomcat10"

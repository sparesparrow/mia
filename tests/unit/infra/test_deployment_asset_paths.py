"""Guard deployment assets against paths left behind by the repository restructure."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]


def _docker_copy_sources(dockerfile: Path):
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if parts[0].upper() == "COPY":
            # All COPY instructions in this file use the simple source/destination form.
            yield from parts[1:-1]


@pytest.mark.req("REQ-DEP-002")
def test_edge_dockerfile_copy_sources_exist():
    dockerfile = ROOT / "infra/docker/Dockerfile.edge"
    missing = [source for source in _docker_copy_sources(dockerfile) if not (ROOT / source).exists()]
    assert not missing, f"Dockerfile.edge COPY sources do not exist: {missing}"


@pytest.mark.req("REQ-DEP-003")
def test_rpi_deployment_manifest_sources_exist():
    manifest = yaml.safe_load((ROOT / "infra/deploy/rpi-deploy.yml").read_text(encoding="utf-8"))
    missing = [
        component["source"]
        for component in manifest["deployment"]["components"]
        if not (ROOT / component["source"]).exists()
    ]
    assert not missing, f"Raspberry Pi deployment sources do not exist: {missing}"


@pytest.mark.req("REQ-DEP-003")
def test_deployment_manifest_does_not_reference_pre_restructure_modules():
    manifest = (ROOT / "infra/deploy/rpi-deploy.yml").read_text(encoding="utf-8")
    assert "modules/hardware-bridge/" not in manifest

"""Static deployment and monitoring asset checks (REQ-DEP-002, REQ-DEP-004, REQ-MON-001)."""

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILES = sorted(
    path
    for path in ROOT.rglob("*compose*.yml")
    if not any(part in {".git", ".venv", "venv", "node_modules"} for part in path.parts)
)


def _relative_bind_source(source: str) -> bool:
    # Compose short syntax distinguishes named volumes from host paths by path syntax.
    return source.startswith((".", "/", "~")) or "/" in source


def _volume_source(volume):
    if isinstance(volume, dict):
        if volume.get("type") == "bind":
            return volume.get("source")
        return None
    if not isinstance(volume, str):
        return None
    # Short syntax is source:target[:mode]. The target may contain colons only on
    # non-Linux hosts, which are outside this Raspberry Pi deployment contract.
    parts = volume.split(":")
    if len(parts) < 2:
        return None
    source = parts[0]
    return source if _relative_bind_source(source) else None


@pytest.mark.req("REQ-DEP-002")
def test_every_compose_manifest_parses_and_its_build_inputs_exist():
    assert COMPOSE_FILES, "No Docker Compose manifests were discovered"
    failures = []
    for compose_file in COMPOSE_FILES:
        try:
            model = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            failures.append(f"{compose_file.relative_to(ROOT)}: invalid YAML: {exc}")
            continue
        if not isinstance(model, dict) or not isinstance(model.get("services"), dict):
            failures.append(f"{compose_file.relative_to(ROOT)}: missing services mapping")
            continue

        for service_name, service in model["services"].items():
            build = service.get("build")
            if build:
                if isinstance(build, str):
                    context = (compose_file.parent / build).resolve()
                    dockerfile = context / "Dockerfile"
                else:
                    context = (compose_file.parent / build.get("context", ".")).resolve()
                    dockerfile = context / build.get("dockerfile", "Dockerfile")
                if not context.is_dir():
                    failures.append(
                        f"{compose_file.relative_to(ROOT)}:{service_name}: missing build context {context}"
                    )
                elif not dockerfile.is_file():
                    failures.append(
                        f"{compose_file.relative_to(ROOT)}:{service_name}: missing Dockerfile {dockerfile}"
                    )

    assert not failures, "\\n".join(failures)


@pytest.mark.req("REQ-DEP-002")
def test_every_compose_bind_mount_source_exists():
    failures = []
    for compose_file in COMPOSE_FILES:
        try:
            model = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue  # Reported by the manifest parsing test above.
        for service_name, service in (model.get("services") or {}).items():
            for volume in service.get("volumes") or []:
                source = _volume_source(volume)
                if not source or source.startswith("~") or source.startswith("/"):
                    continue
                path = (compose_file.parent / source).resolve()
                try:
                    relative = path.relative_to(ROOT)
                except ValueError:
                    # Absolute host paths are runtime dependencies (for example DBus or Docker socket).
                    continue
                # Docker creates mutable data/log directories on first start. Project-owned files and
                # build inputs must be committed; runtime state directories are provisioned by Compose.
                if any(part in {"volumes", "logs", "passwords", "certs"} for part in relative.parts):
                    continue
                if not path.exists():
                    failures.append(
                        f"{compose_file.relative_to(ROOT)}:{service_name}: missing bind source {source}"
                    )
    assert not failures, "\\n".join(failures)


@pytest.mark.req("REQ-DEP-004")
def test_avahi_service_definition_is_well_formed():
    service_file = ROOT / "infra/deploy/avahi-mia-api.service"
    root = ET.parse(service_file).getroot()
    assert root.tag == "service-group"
    service = root.find("service")
    assert service is not None
    assert service.findtext("type") == "_mia-api._tcp"
    assert service.findtext("port") == "8000"


@pytest.mark.req("REQ-MON-001")
def test_automotive_prometheus_alert_rules_have_valid_yaml_structure():
    rules_file = ROOT / "infra/monitoring/rules/automotive-alerts.yml"
    document = yaml.safe_load(rules_file.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    groups = document.get("groups")
    assert isinstance(groups, list) and groups

    names = set()
    for group in groups:
        assert group.get("name"), f"Rule group has no name: {group}"
        assert isinstance(group.get("rules"), list) and group["rules"]
        for rule in group["rules"]:
            assert rule.get("alert") or rule.get("record"), f"Unnamed rule in {group['name']}"
            assert isinstance(rule.get("expr"), (str, int, float)), (
                f"Rule in {group['name']} has no expression"
            )
            if rule.get("alert"):
                assert rule["alert"] not in names, f"Duplicate alert name: {rule['alert']}"
                names.add(rule["alert"])

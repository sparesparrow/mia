"""Tests for the protected, atomic MIA device configuration composer (REQ-ONB-013)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.req("REQ-ONB-013")
ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "bin" / "mia-compose-device-config"


@pytest.fixture
def world(tmp_path):
    etc = tmp_path / "etc" / "mia"
    config_d = etc / "config.d"
    config_d.mkdir(parents=True)
    settings = config_d / "50-phone.json"
    settings.write_text(json.dumps({"version": 1, "device_name": "Audi A4", "logging": {"level": "debug"},
                                   "network": {"mia_car_hotspot": False}}))
    environment = etc / "environment"
    environment.write_text("MIA_API_KEY=unit-test-api-secret\n")
    environment.chmod(0o600)
    billing = config_d / "60-billing.json"
    billing.write_text(json.dumps({"account_id": "acc-1", "plan": "pro", "entitlement_exp": 1800000000}))
    state = tmp_path / "var" / "lib" / "mia-enroll"
    state.mkdir(parents=True)
    (state / "pending.json").write_text(json.dumps({"device_fp": "SHA256:" + "A" * 43}))
    (state / "pending.json").chmod(0o600)
    target = etc / "device-config.json"
    env = {
        **os.environ,
        "MIA_COMPOSE_SKIP_ROOT_CHECK": "1",
        "MIA_CONFIG_D": str(config_d),
        "MIA_ENV_FILE": str(environment),
        "MIA_ENROLL_DIR": str(state),
        "MIA_DEVICE_CONFIG": str(target),
    }
    return {"etc": etc, "config_d": config_d, "settings": settings, "environment": environment,
            "billing": billing, "state": state, "target": target, "env": env}


def run(world, *args, extra_env=None):
    return subprocess.run([sys.executable, str(TOOL), *args], env={**world["env"], **(extra_env or {})},
                          capture_output=True, text=True, timeout=20)


def test_composes_validated_settings_and_pi_owned_data_with_private_permissions(world):
    done = run(world)
    assert done.returncode == 0 and done.stdout.strip() == '{"ok":true}'
    value = json.loads(world["target"].read_text())
    assert value["settings"]["device_name"] == "Audi A4"
    assert value["auth"]["api_key"] == "unit-test-api-secret"
    assert value["billing"]["account_id"] == "acc-1"
    assert value["device"]["fingerprint"].startswith("SHA256:")
    assert stat.S_IMODE(world["target"].stat().st_mode) == 0o600
    assert "unit-test-api-secret" not in done.stdout + done.stderr


def test_composes_hotspot_credentials_only_for_explicit_opt_in(world, tmp_path):
    psk = tmp_path / "hotspot.psk"
    psk.write_text("test-hotspot-password\n")
    psk.chmod(0o600)
    world["settings"].write_text(json.dumps({"version": 1, "network": {"mia_car_hotspot": True}}))
    done = run(world, extra_env={"MIA_HOTSPOT_PSK_FILE": str(psk), "MIA_BLUETOOTH_ADDRESS": "AA:BB:CC:DD:EE:FF"})
    assert done.returncode == 0
    pairing = json.loads(world["target"].read_text())["pairing"]
    assert pairing == {"bluetooth_address": "AA:BB:CC:DD:EE:FF", "wifi_host": "192.168.4.1",
                       "wifi_password": "test-hotspot-password", "wifi_ssid": "MIA-Car"}
    assert "test-hotspot-password" not in done.stdout + done.stderr


@pytest.mark.parametrize("settings", [
    {"version": 2},
    {"version": 1, "network": {"mia_car_hotspot": "yes"}},
    {"version": 1, "extra": "must be rejected"},
])
def test_invalid_settings_leave_the_previous_composed_file_intact(world, settings):
    previous = b'{"version":1,"auth":{"api_key":"previous"}}\n'
    world["target"].write_bytes(previous)
    world["settings"].write_text(json.dumps(settings))

    done = run(world)

    assert done.returncode == 1
    assert world["target"].read_bytes() == previous
    assert "unit-test-api-secret" not in done.stdout + done.stderr


def test_opted_in_hotspot_requires_credentials_when_bootstrap_requests_them(world):
    world["settings"].write_text(json.dumps({"version": 1, "network": {"mia_car_hotspot": True}}))
    world["target"].write_text('{"version":1,"auth":{"api_key":"previous"}}\n')
    previous = world["target"].read_bytes()

    done = run(world, "--require-pairing")

    assert done.returncode == 1
    assert world["target"].read_bytes() == previous


def test_hotspot_secret_symlink_is_rejected_without_replacing_existing_output(world, tmp_path):
    world["settings"].write_text(json.dumps({"version": 1, "network": {"mia_car_hotspot": True}}))
    psk = tmp_path / "psk-link"
    secret = tmp_path / "secret"
    secret.write_text("test-hotspot-password")
    secret.chmod(0o600)
    psk.symlink_to(secret)
    world["target"].write_text('{"version":1}\n')
    previous = world["target"].read_bytes()

    done = run(world, extra_env={"MIA_HOTSPOT_PSK_FILE": str(psk)})

    assert done.returncode == 1
    assert world["target"].read_bytes() == previous

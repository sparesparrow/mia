"""The SD card image overlay, tools/image (REQ-DEP-009): no credentials in it, provisioning and first-boot secrets.

The image itself is built by the release workflow (tools/image/build-sd-image.sh); these tests cover what that
build puts into it and the gate that keeps credentials out.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.req("REQ-DEP-009")

REPO_ROOT = Path(__file__).resolve().parents[3]
IMAGE = REPO_ROOT / "tools" / "image"
OVERLAY = IMAGE / "overlay"
SCAN = IMAGE / "scan-secrets.sh"
PROVISION = OVERLAY / "mia-provision.py"
needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def scan(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCAN), str(path)], capture_output=True, text=True)


def provision(tmp_path: Path, conf_text: str) -> subprocess.CompletedProcess:
    conf = tmp_path / "boot" / "mia-provision.conf"
    conf.parent.mkdir(exist_ok=True)
    conf.write_text(conf_text)
    env = {**os.environ, "MIA_PROVISION_ROOT": str(tmp_path / "root")}
    return subprocess.run([sys.executable, str(PROVISION), str(conf)], capture_output=True, text=True, env=env)


@needs_bash
def test_overlay_carries_no_credentials():
    result = scan(OVERLAY)
    assert result.returncode == 0, result.stdout


@needs_bash
@pytest.mark.parametrize(
    "line",
    [
        "WIFI_PSK=correct horse battery",
        "psk: hunter2hunter2",
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        "MIA_API_KEY=mia_api_0123456789abcdef",
        "MIA_SESSION_SECRET=0123456789abcdef0123",
        "tskey-auth-kABC123",
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIexample user@host",
        "passwd: $6$saltsalt$abcdefghijklmnopqrstuvwxyz0123456789",
    ],
)
def test_scan_catches_each_kind_of_credential(tmp_path, line):
    (tmp_path / "leak").write_text(line + "\n")
    assert scan(tmp_path).returncode == 1


@needs_bash
def test_scan_accepts_the_blank_example():
    assert scan(OVERLAY / "mia-provision.conf.example").returncode == 0


def test_provision_writes_root_only_config_and_deletes_the_file(tmp_path):
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest customer@laptop"
    conf = f'SSH_AUTHORIZED_KEY="{key}"\nWIFI_SSID=Garage\nWIFI_PSK=s3cret pass\nWIFI_COUNTRY=CZ\n'
    result = provision(tmp_path, conf)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "boot" / "mia-provision.conf").exists()
    cfg = tmp_path / "root/etc/cloud/cloud.cfg.d/99-mia-provision.cfg"
    data = yaml.safe_load(cfg.read_text())
    assert data["user"]["name"] == "mia"
    assert data["user"]["ssh_authorized_keys"] == [key]
    assert data["user"]["lock_passwd"] is True and data["ssh_pwauth"] is False
    nm = tmp_path / "root/etc/NetworkManager/system-connections/mia-wifi.nmconnection"
    text = nm.read_text()
    assert "ssid=Garage" in text and "psk=s3cret pass" in text
    assert text.index("[wifi-security]") < text.index("[ipv4]")
    for path in (cfg, nm):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_provision_password_needs_a_crypt_hash(tmp_path):
    bad = provision(tmp_path, "PASSWORD_HASH=plaintext\n")
    assert bad.returncode != 0 and "hash" in bad.stderr
    good = provision(tmp_path, "PASSWORD_HASH=$6$salt$abcdefghijklmnopqrstuvwxyz\n")
    assert good.returncode == 0, good.stderr
    data = yaml.safe_load((tmp_path / "root/etc/cloud/cloud.cfg.d/99-mia-provision.cfg").read_text())
    assert data["user"]["lock_passwd"] is False and data["ssh_pwauth"] is True


def test_provision_refuses_a_file_that_leaves_no_login(tmp_path):
    result = provision(tmp_path, "WIFI_SSID=Garage\n")
    assert result.returncode != 0 and "no login" in result.stderr
    assert (tmp_path / "boot" / "mia-provision.conf").exists()


def test_installer_makes_its_secrets_and_gates_tailscale():
    text = (OVERLAY / "mia-install.sh").read_text()
    assert "MIA_API_KEY=mia_api_" in text and "MIA_SESSION_SECRET=" in text and "token_hex" in text
    assert 'if [ -s "$SRC/tailscale.key" ]; then\n  setup_tailscale' in text


def test_release_workflow_builds_and_publishes_the_image():
    wf = yaml.safe_load((REPO_ROOT / ".github/workflows/release.yml").read_text())
    jobs = wf["jobs"]
    assert "sd-image" in jobs and "sd-image" in jobs["publish"]["needs"]
    steps = " ".join(str(s.get("run", "")) for s in jobs["sd-image"]["steps"])
    assert "tools/image/build-sd-image.sh" in steps
    publish = " ".join(str(s.get("run", "")) for s in jobs["publish"]["steps"])
    assert "mia-rpi-sd-image" in publish and "*.img.xz" in publish

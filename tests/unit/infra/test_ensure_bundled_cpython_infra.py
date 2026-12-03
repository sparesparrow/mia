"""Regression tests for ensure-bundled-cpython.sh environment preservation."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "tools" / "scripts" / "ensure-bundled-cpython.sh"


def _run(tmp_path: Path, *, fail_read: bool = False):
    install = tmp_path / "opt" / "mia" / "rpi"
    (install / "bin").mkdir(parents=True, exist_ok=True)
    python = install / "bin" / "python3"
    if not python.exists():
        python.symlink_to(sys.executable)

    env_file = tmp_path / "etc" / "mia" / "environment"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    if not env_file.exists():
        env_file.write_text(
            "MIA_API_KEY=secret-test-key\n"
            "MIA_VEHICLE_VIN=WVWZZZ1JZXW000001\n"
            "MIA_VEHICLE_MODEL=Audi A4 Cabriolet 8H\n"
            "CUSTOM_SETTING=keep-me\n"
            "PYTHONHOME=/old/python\n"
            "PATH=/old/bin\n"
            "MIA_INSTALL_DIR=/old/install\n"
            "MIA_PYTHON=/old/python/bin/python\n"
            "MIA_PYTHON_VERSION=0.0.0\n"
        )

    wrapper = tmp_path / "usr" / "local" / "bin" / "mia-python"
    systemd = tmp_path / "systemd"
    systemd.mkdir(exist_ok=True)
    run_path = os.environ.get("PATH", "")
    if fail_read:
        shim_dir = tmp_path / "shim"
        shim_dir.mkdir(exist_ok=True)
        cat = shim_dir / "cat"
        cat.write_text(
            f'#!/bin/bash\nif [[ "$1" == "{env_file}" ]]; then echo "permission denied" >&2; exit 1; fi\n'
            'exec /bin/cat "$@"\n'
        )
        cat.chmod(0o755)
        run_path = f"{shim_dir}:{run_path}"

    run_env = {
        "PATH": run_path,
        "MIA_USE_SUDO": "0",
        "MIA_INSTALL_DIR": str(install),
        "MIA_ENV_FILE": str(env_file),
        "MIA_PYTHON_WRAPPER": str(wrapper),
        "MIA_SYSTEMD_DIR": str(systemd),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=run_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, env_file, wrapper


@pytest.mark.req("REQ-DEP-008")
def test_environment_update_preserves_credentials_and_vehicle_identity(tmp_path):
    result, env_file, wrapper = _run(tmp_path)
    assert result.returncode == 0, result.stderr[-2000:]
    lines = env_file.read_text().splitlines()
    assert "MIA_API_KEY=secret-test-key" in lines
    assert "MIA_VEHICLE_VIN=WVWZZZ1JZXW000001" in lines
    assert "MIA_VEHICLE_MODEL=Audi A4 Cabriolet 8H" in lines
    assert "CUSTOM_SETTING=keep-me" in lines
    assert "PYTHONHOME=/old/python" not in lines
    assert "PATH=/old/bin" not in lines
    assert "MIA_INSTALL_DIR=/old/install" not in lines
    assert [line for line in lines if line.startswith("MIA_PYTHON=")] == [
        f"MIA_PYTHON={env_file.parent.parent.parent / 'opt' / 'mia' / 'rpi' / 'bin' / 'python3'}"
    ]
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    assert wrapper.is_file()


@pytest.mark.req("REQ-DEP-008")
def test_failed_environment_read_does_not_replace_existing_file(tmp_path):
    _, env_file, _ = _run(tmp_path)
    before = env_file.read_text()
    failed, _, _ = _run(tmp_path, fail_read=True)
    assert failed.returncode != 0
    assert "permission denied" in failed.stderr
    assert env_file.read_text() == before

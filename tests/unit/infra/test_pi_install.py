"""The on-Pi install, tools/scripts/deploy-raspberry-pi.sh, run in a temporary directory (REQ-DEP-008).

Shims on PATH stand in for apt-get, systemctl, useradd, usermod and chown and log their arguments. The venv is
real: the script creates it from this interpreter, with a requirements file that names nothing, so nothing is
downloaded. The script runs twice, as a re-deploy would, then a third time with a `cat` that cannot read the
environment file.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytestmark = [
    pytest.mark.req("REQ-DEP-008"),
    pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash"),
]

REPO_ROOT = Path(__file__).resolve().parents[3]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
SCRIPTS = REPO_ROOT / "tools" / "scripts"
INSTALL_SCRIPT = SCRIPTS / "deploy-raspberry-pi.sh"
ON_PI_SCRIPTS = [
    INSTALL_SCRIPT,
    SCRIPTS / "deploy-production-rpi.sh",
    SCRIPTS / "setup-ble-service.sh",
    SCRIPTS / "mia-update-checkout.sh",
]
SHIMMED = ("apt-get", "systemctl", "useradd", "usermod", "chown")
CORE_UNITS = (
    "zmq-broker.service",
    "mia-api.service",
    "mia-gpio-worker.service",
    "mia-serial-bridge.service",
    "mia-obd-worker.service",
)
API_KEY = "MIA_API_KEY=mia_api_0123456789abcdef"
STALE_UNIT = "mia-tts.service"
NOT_INSTALLED_UNIT = "mia-power-monitor.service"
PRODUCTION_SCRIPT = SCRIPTS / "deploy-production-rpi.sh"
BLE_SCRIPT = SCRIPTS / "setup-ble-service.sh"


@pytest.fixture(scope="module")
def pi(tmp_path_factory):
    root = tmp_path_factory.mktemp("pi")
    shim_dir = root / "shims"
    shim_dir.mkdir()
    calls = root / "calls.log"
    for name in SHIMMED:
        shim = shim_dir / name
        shim.write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\n')
        shim.chmod(0o755)

    requirements = root / "requirements.txt"
    requirements.write_text("# nothing to download\n")
    env_file = root / "etc" / "mia" / "environment"
    env_file.parent.mkdir(parents=True)
    # What step 2 of the install page writes, plus what an earlier bundled-CPython run left behind.
    env_file.write_text(
        f"{API_KEY}\nPYTHONHOME=/opt/mia/rpi\nMIA_PYTHON=/opt/mia/rpi/bin/python3\n"
    )

    # The script's work directory, which holds a copy of the environment file, lands here and must not stay.
    tmpdir = root / "tmp"
    tmpdir.mkdir()

    install_dir = root / "opt" / "mia"
    systemd_dir = root / "systemd"
    # A voice unit an earlier install put in place, now stale; the update must refresh it without enabling it.
    systemd_dir.mkdir()
    (systemd_dir / STALE_UNIT).write_text("[Service]\nExecStart=/bin/false stale\n")
    wrapper = root / "usr" / "local" / "bin" / "mia-python"
    env = {
        "PATH": f"{shim_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "HOME": str(root),
        "TMPDIR": str(tmpdir),
        "MIA_USE_SUDO": "0",
        "MIA_INSTALL_DIR": str(install_dir),
        "MIA_SYSTEMD_DIR": str(systemd_dir),
        "MIA_ENV_FILE": str(env_file),
        "MIA_PYTHON_WRAPPER": str(wrapper),
        "MIA_BASE_PYTHON": sys.executable,
        "MIA_PY_REQUIREMENTS": str(requirements),
        "MIA_USER": "mia-install-test",
        "MIA_TTS_DATA_DIR": str(root / "var" / "lib" / "mia-tts" / "piper"),
    }

    def install(run_env):
        return subprocess.run(
            ["bash", str(INSTALL_SCRIPT)],
            input="y\n",  # "designed for Raspberry Pi, continue anyway?"
            env=run_env,
            capture_output=True,
            text=True,
            timeout=300,
        )

    runs = [install(env), install({**env, "MIA_SKIP_CLAUDE_TOOLING": "1"})]
    leftovers_after_success = sorted(p.name for p in tmpdir.iterdir())

    # A read of the environment file that fails, as an unreadable file or a refused sudo would.
    failing_dir = root / "failing-cat"
    failing_dir.mkdir()
    failing_cat = failing_dir / "cat"
    failing_cat.write_text(
        f'#!/bin/bash\n[ "$1" = "{env_file}" ] && {{ echo "cat: permission denied" >&2; exit 1; }}\n'
        'exec /bin/cat "$@"\n'
    )
    failing_cat.chmod(0o755)
    env_before_failure = env_file.read_text()
    failed = install({**env, "PATH": f"{failing_dir}{os.pathsep}{env['PATH']}"})

    return SimpleNamespace(
        runs=runs,
        failed=failed,
        env_before_failure=env_before_failure,
        leftovers_after_success=leftovers_after_success,
        leftovers_after_failure=sorted(p.name for p in tmpdir.iterdir()),
        install=install_dir,
        venv=install_dir / "venv",
        systemd=systemd_dir,
        env_file=env_file,
        wrapper=wrapper,
        calls=calls.read_text() if calls.exists() else "",
    )


def _on_pi(path: str, pi) -> Path:
    """A path as a unit names it (under /opt/mia), moved into the temporary install."""
    return Path(path.replace("/opt/mia", str(pi.install), 1))


def _unit_fields(unit: Path):
    fields = {}
    for line in unit.read_text().splitlines():
        if "=" in line and not line.startswith(("#", ";")):
            key, value = line.split("=", 1)
            fields.setdefault(key.strip(), []).append(value.strip())
    return fields


def test_install_and_reinstall_succeed(pi):
    for number, run in enumerate(pi.runs, 1):
        assert (
            run.returncode == 0
        ), f"run {number}:\n{run.stdout[-3000:]}\n{run.stderr[-3000:]}"


def test_a_reinstall_keeps_the_venv(pi):
    assert "Creating" in pi.runs[0].stdout
    assert "Creating" not in pi.runs[1].stdout


@pytest.mark.parametrize("unit", CORE_UNITS)
def test_every_path_an_installed_unit_names_exists(pi, unit):
    installed = pi.systemd / unit
    assert installed.is_file(), f"{unit} was not installed"
    fields = _unit_fields(installed)
    workdir = _on_pi(fields["WorkingDirectory"][0], pi)
    assert workdir.is_dir(), workdir

    for env in fields.get("Environment", []):
        if env.startswith("PYTHONPATH="):
            for entry in env.split("=", 1)[1].split(":"):
                assert _on_pi(entry, pi).is_dir(), entry

    exec_start = fields["ExecStart"][0]
    scripts = re.findall(r"(\S+\.py)\b", exec_start)
    modules = re.findall(r"-m uvicorn (\S+):", exec_start)
    assert scripts or modules, exec_start
    for script in scripts:
        target = _on_pi(script, pi) if script.startswith("/") else workdir / script
        assert target.is_file(), f"{unit}: {script}"
    for module in modules:
        assert (
            workdir / (module.replace(".", "/") + ".py")
        ).is_file(), f"{unit}: {module}"


def test_the_generated_bindings_are_where_the_code_looks(pi):
    assert (pi.install / "schemas" / "generated" / "python" / "MiaVoice").is_dir()


def test_the_installed_api_imports_under_the_unit_pythonpath(pi):
    """The copied tree is complete: api.main and its generated bindings load from the install, not the checkout."""
    py_api = pi.install / "apps" / "rpi-backend" / "py-api"
    code = (
        "import api.main as m; "
        "print(m.__file__); "
        "print(m.parse_citroen_telemetry is not None, m.validate_cycle1_envelope is not None)"
    )
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "PYTHONPATH": str(py_api),
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=py_api,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    lines = result.stdout.strip().splitlines()
    assert Path(lines[-2]).resolve().is_relative_to(pi.install.resolve())
    assert lines[-1] == "True True", result.stderr[-2000:]


def test_the_wrapper_and_mia_python_run_the_venv(pi):
    mode = pi.wrapper.stat().st_mode
    assert mode & stat.S_IXUSR
    prefix = subprocess.run(
        [str(pi.wrapper), "-c", "import sys; print(sys.prefix)"],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": os.environ.get("PATH", "")},
    )
    assert prefix.returncode == 0, prefix.stderr
    assert Path(prefix.stdout.strip()).resolve() == pi.venv.resolve()

    lines = pi.env_file.read_text().splitlines()
    assert lines.count(f"MIA_PYTHON={pi.venv}/bin/python") == 1
    assert Path(f"{pi.venv}/bin/python").is_file()


def test_the_environment_file_keeps_the_api_key_and_drops_pythonhome(pi):
    lines = pi.env_file.read_text().splitlines()
    assert API_KEY in lines
    assert not any(line.startswith("PYTHONHOME=") for line in lines)
    assert [line for line in lines if line.startswith("MIA_PYTHON=")] == [
        f"MIA_PYTHON={pi.venv}/bin/python"
    ]
    assert stat.S_IMODE(pi.env_file.stat().st_mode) == 0o600


def test_the_core_units_are_enabled_and_systemd_reloaded(pi):
    assert "systemctl daemon-reload" in pi.calls
    assert f"systemctl enable {' '.join(CORE_UNITS)}" in pi.calls


def test_the_service_user_is_created_and_owns_the_data_directory(pi):
    # A login shell, as setup-ble-service.sh gives it: the repo's tools SSH in as mia@<pi> and run sudo.
    assert re.search(
        r"^useradd -r -m -s /bin/bash .*mia-install-test$", pi.calls, re.MULTILINE
    )
    assert f"chown mia-install-test:mia-install-test {pi.install}/data" in pi.calls


@pytest.mark.parametrize("script", ON_PI_SCRIPTS, ids=lambda p: p.name)
def test_on_pi_scripts_parse(script):
    result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("script", ON_PI_SCRIPTS, ids=lambda p: p.name)
def test_no_on_pi_script_installs_into_the_system_python(script):
    text = script.read_text()
    assert "--break-system-packages" not in text
    for line in text.splitlines():
        if re.search(r"\bpip3? install", line):
            assert (
                '"$VENV_DIR/bin/python" -m pip install' in line
            ), f"packages go into the venv: {line.strip()}"


def test_the_install_takes_the_apis_own_requirements():
    text = INSTALL_SCRIPT.read_text()
    assert (
        "MIA_PY_REQUIREMENTS:-$PROJECT_ROOT/apps/rpi-backend/py-api/requirements.txt"
        in text
    )
    assert "$PROJECT_ROOT/requirements.txt" not in text


def test_a_failed_read_of_the_environment_file_stops_the_install_and_keeps_the_key(pi):
    assert pi.failed.returncode != 0, pi.failed.stdout[-2000:]
    assert "permission denied" in pi.failed.stderr
    assert pi.env_file.read_text() == pi.env_before_failure
    assert API_KEY in pi.env_file.read_text().splitlines()


def test_no_copy_of_the_environment_file_is_left_behind(pi):
    assert pi.leftovers_after_success == []
    assert pi.leftovers_after_failure == []


def test_ci_keeps_the_aarch64_install_check_this_requirement_cites():
    """REQ-DEP-008 cites the "Pi Python (aarch64)" job; this keeps the job, not its result, which CI shows."""
    job = yaml.safe_load(CI_WORKFLOW.read_text())["jobs"]["pi-python"]
    assert job["runs-on"] == "ubuntu-24.04-arm"
    assert {"3.11", "3.13"} <= set(job["strategy"]["matrix"]["python"])
    script = "\n".join(step.get("run", "") for step in job["steps"])
    assert "-r apps/rpi-backend/py-api/requirements.txt" in script
    assert "pip check" in script
    assert "import api.main" in script


def test_installed_units_outside_the_core_set_are_refreshed_not_enabled(pi):
    repo_unit = REPO_ROOT / "infra" / "systemd" / STALE_UNIT
    assert (pi.systemd / STALE_UNIT).read_bytes() == repo_unit.read_bytes()
    assert not (pi.systemd / NOT_INSTALLED_UNIT).exists()
    assert STALE_UNIT not in "".join(line for line in pi.calls.splitlines(True) if line.startswith("systemctl enable"))


def test_every_installed_code_tree_is_root_owned_and_not_group_or_world_writable(pi):
    """Root-run services import these paths; the checkout owner's UID/GID must never survive the copy."""
    text = INSTALL_SCRIPT.read_text()
    assert "INSTALL_PATHS=(" in text
    block = text.split("INSTALL_PATHS=(", 1)[1].split(")", 1)[0]
    paths = [line.strip() for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert paths
    for path in paths:
        assert f"chown -R root:root {pi.install}/{path}" in pi.calls
    assert "--no-preserve=ownership" in text
    assert 'run_privileged chmod -R go-w "$INSTALL_DIR/$path"' in text


def test_the_python_venv_is_root_owned_even_when_package_install_is_skipped(pi):
    assert f"chown -R root:root {pi.venv}" in pi.calls
    assert 'run_privileged chmod -R go-w "$VENV_DIR"' in INSTALL_SCRIPT.read_text()
    assert pi.calls.index(f"chown -R root:root {pi.venv}") > pi.calls.index(
        f"chown root:root {pi.install}"
    )


def test_root_run_tts_models_live_outside_the_service_users_writable_data(pi):
    tts_dir = pi.install.parent.parent / "var" / "lib" / "mia-tts" / "piper"
    parent = tts_dir.parent
    assert f"chown root:root {parent}" in pi.calls
    assert f"chown -R root:root {tts_dir}" in pi.calls
    text = INSTALL_SCRIPT.read_text()
    assert 'run_privileged chmod 755 "$tts_parent"' in text
    assert 'run_privileged chmod -R go-w "$TTS_DATA_DIR"' in text
    unit = (REPO_ROOT / "infra" / "systemd" / "mia-tts.service").read_text()
    assert "Environment=PIPER_DATA_DIR=/var/lib/mia-tts/piper" in unit
    assert "/opt/mia/data/piper" not in unit


def test_install_refuses_to_execute_a_service_user_owned_source_checkout():
    text = INSTALL_SCRIPT.read_text()
    assert "Refusing to let root-run services execute code from a service-user-owned checkout" in text
    assert "Deploy from a separate source checkout" in text


def test_the_update_tool_directory_is_root_owned(pi):
    """ADR-0023: whoever can write bin/ can replace the tool the phone's sudo rule runs as root."""
    assert f"chown root:root {pi.install}/bin" in pi.calls


def test_the_install_directory_itself_is_root_owned(pi):
    """An earlier `chown -R mia /opt/mia` left /opt/mia mia-owned: mia could rename bin/ and plant its own tool."""
    calls = pi.calls.splitlines()
    assert f"chown root:root {pi.install}" in calls
    assert stat.S_IMODE(pi.install.stat().st_mode) == 0o755
    # The run-time data stays the service user's, and is chowned after the directory that holds it.
    data = f"chown mia-install-test:mia-install-test {pi.install}/data"
    assert calls.index(f"chown root:root {pi.install}") < calls.index(data)


def test_the_claude_tooling_update_can_be_skipped(pi):
    assert "MIA_SKIP_CLAUDE_TOOLING=1" not in pi.runs[0].stdout
    assert "MIA_SKIP_CLAUDE_TOOLING=1: leaving the Claude Code CLI" in pi.runs[1].stdout


def test_the_ble_setup_neither_chowns_the_install_nor_opens_bluetooth():
    text = BLE_SCRIPT.read_text()
    assert 'chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"' not in text
    # ADR-0025: discoverable only during the enrollment pairing window, which mia-bt-agent.service opens.
    assert "piscan" not in [word for line in text.splitlines() if not line.lstrip().startswith("#") for word in line.split()]


def test_the_production_deploy_updates_the_checkout_and_restarts_the_broker_first():
    text = PRODUCTION_SCRIPT.read_text()
    assert 'bash "$SCRIPT_DIR/mia-update-checkout.sh" "$PROJECT_ROOT" "$DEPLOY_REF"' in text
    # The updated copy of the script continues after the checkout.
    assert "exec env MIA_DEPLOY_CHECKOUT_DONE=1 bash" in text
    assert "git pull" not in text
    broker = text.index("systemctl restart zmq-broker.service")
    others = text.index('systemctl restart "${restart_units[@]}"')
    assert broker < others
    assert "deployed.json" in text


# The production deploy needs root and systemd, so CI checks its text; test_production_deploy.py runs it with
# stubbed systemctl and curl where the tests run as root.


def _code_lines(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text().splitlines() if not line.lstrip().startswith("#")]


def test_the_production_deploy_judges_restarted_units_by_state_and_restart_count():
    """A unit crashing on import sits in `activating (auto-restart)` between attempts, never `failed`."""
    code = "\n".join(_code_lines(PRODUCTION_SCRIPT))
    assert 'systemctl is-active "$unit"' in code
    assert 'systemctl show -p NRestarts --value "$unit"' in code
    # The broker and what this deploy restarted are judged; a unit left alone is only reported.
    assert "judged_units=(zmq-broker.service)" in code
    assert 'judged_units+=("${restart_units[@]}")' in code
    assert "not restarted by this deploy" in code


def test_the_production_deploy_waits_longer_than_any_units_restart_delay():
    match = re.search(r'MIA_DEPLOY_SETTLE_SECONDS:-(\d+)', PRODUCTION_SCRIPT.read_text())
    assert match, "the settle time must be overridable"
    delays = [
        int(value)
        for unit in (REPO_ROOT / "infra" / "systemd").glob("*.service")
        for value in _unit_fields(unit).get("RestartSec", [])
    ]
    assert delays and int(match.group(1)) > max(delays)


def test_the_production_deploy_runs_only_an_updated_copy_that_has_the_safe_step_one():
    """A rollback to a commit before #298 must not exec that commit's script (git pull as root, no restart)."""
    text = PRODUCTION_SCRIPT.read_text()
    marker_check = text.index('grep -q MIA_DEPLOY_CHECKOUT_DONE "$SCRIPT_DIR/deploy-production-rpi.sh"')
    assert marker_check < text.index("exec env MIA_DEPLOY_CHECKOUT_DONE=1 bash")
    assert '[ -f "$SCRIPT_DIR/deploy-production-rpi.sh" ]' in text
    assert "predates the safe deploy" in text
    # bash parses a { } group whole before running it, so going on after the checkout replaced the file is safe.
    code = [line for line in _code_lines(PRODUCTION_SCRIPT) if line]
    assert code.index("{") < code.index('if [ "${MIA_DEPLOY_CHECKOUT_DONE:-0}" != "1" ]; then')
    assert code[-2:] == ["exit 0", "}"]


def test_the_production_deploy_survives_a_failed_broker_restart_and_unit_listing():
    code = _code_lines(PRODUCTION_SCRIPT)
    assert "if ! systemctl restart zmq-broker.service; then" in code
    assert any(
        line.startswith("if ! enabled_units=") and "systemctl list-unit-files" in line for line in code
    ), "a failed listing must fail the deploy, not restart only the broker"
    assert not any(line.startswith("done < <(systemctl list-unit-files") for line in code)


def test_the_production_deploy_keeps_the_api_key_off_the_command_line():
    text = PRODUCTION_SCRIPT.read_text()
    assert "printf 'X-API-Key: %s\\n' \"$api_key\" | curl" in text
    assert "-H @-" in text
    assert '-H "X-API-Key: $api_key"' not in text


def test_the_production_deploy_records_only_a_verified_deploy_as_json():
    text = PRODUCTION_SCRIPT.read_text()
    assert "json.dumps" in text
    assert "printf '{\"ref\"" not in text
    assert 'deployed_ref="checkout"' in text

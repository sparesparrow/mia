#!/bin/bash
# On-Pi install (REQ-DEP-008). Run on the Raspberry Pi, from a checkout of this repository, as root; it is
# step 3 of tools/scripts/deploy-production-rpi.sh.
#
# - copies what the systemd units and the code read into $INSTALL_DIR (default /opt/mia), mirroring the repo;
# - installs the Pi API's own requirements (apps/rpi-backend/py-api/requirements.txt) into $INSTALL_DIR/venv;
# - points /usr/local/bin/mia-python and MIA_PYTHON in /etc/mia/environment at that venv;
# - installs and enables the core units, and copies mia-bt-agent.service next to them without enabling it;
# - installs bin/mia-apply-update, mia-update-pair, mia-enroll and mia-phone-registry to $INSTALL_DIR/bin
#   (--skip-packages leaves apt and pip alone), root-owned in a root-owned directory, and makes $INSTALL_DIR itself
#   root-owned (data/ stays the service user's);
# - refreshes every other unit of infra/systemd that is already installed, without enabling it;
# - updates the Claude Code CLI and mcp-prompts for the service user unless MIA_SKIP_CLAUDE_TOOLING=1.
#
# Running it again is safe: the venv and $INSTALL_DIR/data are kept, nothing is deleted, and the environment file
# keeps every line it does not own, MIA_API_KEY included.
#
# The MIA_* overrides let tests/unit/infra/test_pi_install.py run it in a temporary directory.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

SKIP_PACKAGES=0
for arg in "$@"; do
    case "$arg" in
        # bin/mia-apply-update (ADR-0023) updates an installed Pi without apt or pip; it checks the requirements
        # file is unchanged before it passes this flag.
        --skip-packages) SKIP_PACKAGES=1 ;;
        *) echo "Unknown option: $arg (supported: --skip-packages)" >&2; exit 2 ;;
    esac
done

INSTALL_DIR="${MIA_INSTALL_DIR:-/opt/mia}"
SYSTEMD_DIR="${MIA_SYSTEMD_DIR:-/etc/systemd/system}"
ENV_FILE="${MIA_ENV_FILE:-/etc/mia/environment}"
PYTHON_WRAPPER="${MIA_PYTHON_WRAPPER:-/usr/local/bin/mia-python}"
BASE_PYTHON="${MIA_BASE_PYTHON:-python3}"
PY_REQUIREMENTS="${MIA_PY_REQUIREMENTS:-$PROJECT_ROOT/apps/rpi-backend/py-api/requirements.txt}"
SERVICE_USER="${MIA_USER:-mia}"
USE_SUDO="${MIA_USE_SUDO:-auto}"
VENV_DIR="$INSTALL_DIR/venv"
TTS_DATA_DIR="${MIA_TTS_DATA_DIR:-/var/lib/mia-tts/piper}"

# What the units and the code read under $INSTALL_DIR: api/main.py and the voice codec load
# schemas/generated/python, the VAG and Citroen bridges run from orchestration/, mia-selftest runs infra/deploy/rpi.
INSTALL_PATHS=(
    apps/rpi-backend/py-api
    apps/rpi-backend/shared
    schemas/generated/python
    orchestration/mcp/modules
    infra/systemd
    infra/deploy/rpi
    .claude/agents
)

# The broker starts first; the units order themselves after it (REQ-DEP-001).
CORE_UNITS=(
    zmq-broker.service
    mia-api.service
    mia-gpio-worker.service
    mia-serial-bridge.service
    mia-obd-worker.service
)

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

run_privileged() {
    if [[ "$USE_SUDO" == "0" || "$USE_SUDO" == "false" || "$USE_SUDO" == "no" ]]; then
        "$@"
    elif [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
        "$@"
    else
        if ! command -v sudo >/dev/null 2>&1; then
            echo -e "${RED}sudo is required for deployment actions${NC}" >&2
            exit 1
        fi
        sudo "$@"
    fi
}

install_system_packages() {
    echo "Installing system packages..."
    run_privileged env DEBIAN_FRONTEND=noninteractive apt-get update
    # python3-dev and build-essential: RPi.GPIO has no wheels and builds on the Pi.
    # python3-dbus and python3-gi: the BLE services; the venv sees them through --system-site-packages.
    # espeak-ng: the speech fallback when piper is missing.
    # bluez-tools: bt-agent, which mia-bt-agent.service (ADR-0025) runs as the Bluetooth pairing agent.
    run_privileged env DEBIAN_FRONTEND=noninteractive apt-get install -y \
        python3 \
        python3-venv \
        python3-dev \
        build-essential \
        python3-dbus \
        python3-gi \
        espeak-ng \
        bluez-tools \
        mosquitto \
        mosquitto-clients
}

# The same login shell as setup-ble-service.sh gives mia: the repo's tools SSH in as mia@<pi> and run sudo.
ensure_service_user() {
    local groups=() group joined
    for group in gpio dialout bluetooth audio i2c spi; do
        if getent group "$group" >/dev/null 2>&1; then
            groups+=("$group")
        fi
    done
    joined="$(IFS=,; echo "${groups[*]}")"

    if id "$SERVICE_USER" >/dev/null 2>&1; then
        if [[ -n "$joined" ]]; then
            run_privileged usermod -a -G "$joined" "$SERVICE_USER"
        fi
    elif [[ -n "$joined" ]]; then
        run_privileged useradd -r -m -s /bin/bash -G "$joined" "$SERVICE_USER"
    else
        run_privileged useradd -r -m -s /bin/bash "$SERVICE_USER"
    fi
}

install_code() {
    local path
    run_privileged mkdir -p "$INSTALL_DIR"
    if [[ "$(cd "$PROJECT_ROOT" && pwd -P)" == "$(cd "$INSTALL_DIR" && pwd -P)" ]]; then
        echo "The checkout is also $INSTALL_DIR. Refusing to let root-run services execute code from a service-user-owned checkout." >&2
        echo "Deploy from a separate source checkout so the installed runtime can be root-owned (ADR-0023)." >&2
        exit 1
    else
        # The install directory itself is root's: an earlier `chown -R mia /opt/mia` left it to the service user, who
        # could then rename bin/ and put a bin/mia-apply-update of their own in its place (ADR-0023).
        run_privileged chown root:root "$INSTALL_DIR"
        run_privileged chmod 755 "$INSTALL_DIR"
        echo "Copying the code to $INSTALL_DIR..."
        for path in "${INSTALL_PATHS[@]}"; do
            run_privileged mkdir -p "$INSTALL_DIR/$path"
            # Preserve modes and symlinks, but never preserve the checkout owner's UID/GID.
            run_privileged cp -a --no-preserve=ownership "$PROJECT_ROOT/$path/." "$INSTALL_DIR/$path/"
            # Root-run services must not import code writable by the unprivileged service account.
            run_privileged chown -R root:root "$INSTALL_DIR/$path"
            run_privileged chmod -R go-w "$INSTALL_DIR/$path"
        done
        # The MCP server config (mcp-prompts) that the Claude agents under
        # .claude/agents rely on when `claude` runs from $INSTALL_DIR.
        if [[ -f "$PROJECT_ROOT/.mcp.json" ]]; then
            run_privileged cp "$PROJECT_ROOT/.mcp.json" "$INSTALL_DIR/.mcp.json"
            run_privileged chown root:root "$INSTALL_DIR/.mcp.json"
            run_privileged chmod go-w "$INSTALL_DIR/.mcp.json"
        fi
    fi
    # Mutable application data remains owned by the service user; privileged TTS assets live separately below /var/lib.
    run_privileged mkdir -p "$INSTALL_DIR/data"
    run_privileged chown "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR/data"

    # Root-run TTS loads ONNX models. Keep them outside mia's writable data directory, including
    # the parent directory, so mia cannot replace a trusted model directory with a symlink.
    local tts_parent
    tts_parent="$(dirname "$TTS_DATA_DIR")"
    run_privileged mkdir -p "$tts_parent"
    run_privileged chown root:root "$tts_parent"
    run_privileged chmod 755 "$tts_parent"
    run_privileged mkdir -p "$TTS_DATA_DIR"
    run_privileged chown -R root:root "$TTS_DATA_DIR"
    run_privileged chmod -R go-w "$TTS_DATA_DIR"
}

# The phone's SSH key may run only `sudo /opt/mia/bin/mia-apply-update` (ADR-0023). The target must not be
# replaceable by the service user, so it is installed root-owned and not writable by anyone else.
install_update_tool() {
    local tool="$PROJECT_ROOT/bin/mia-apply-update"
    [[ -f "$tool" ]] || return 0
    if [[ "$(cd "$PROJECT_ROOT" && pwd -P)" == "$(cd "$INSTALL_DIR" && pwd -P)" ]]; then
        # install(1) refuses to copy a file onto itself, and a checkout's bin/ belongs to the checkout's owner.
        echo -e "${YELLOW}The checkout is $INSTALL_DIR: bin/ cannot be made root-owned there. Deploy from a separate checkout (ADR-0023).${NC}"
        return 0
    fi
    run_privileged mkdir -p "$INSTALL_DIR/bin"
    # The directory too: whoever can write it can replace the tool that the phone's sudo rule runs as root.
    run_privileged chown root:root "$INSTALL_DIR/bin"
    run_privileged chmod 755 "$INSTALL_DIR/bin"
    run_privileged install -m 755 "$tool" "$INSTALL_DIR/bin/mia-apply-update"
    # The administrator's pairing tool (root only, writes the root-owned key list), the enrollment command the
    # sudoers rule of install-enroll-access.sh names, and the phone registry that both call as a sibling file
    # (ADR-0025). All root-owned and not writable by anyone else, like mia-apply-update.
    local name
    for name in mia-update-pair mia-enroll mia-phone-registry; do
        if [[ -f "$PROJECT_ROOT/bin/$name" ]]; then
            run_privileged install -m 755 "$PROJECT_ROOT/bin/$name" "$INSTALL_DIR/bin/$name"
        fi
    done
}

install_python_packages() {
    if [[ ! -x "$VENV_DIR/bin/python" ]]; then
        echo "Creating $VENV_DIR..."
        run_privileged "$BASE_PYTHON" -m venv --system-site-packages "$VENV_DIR"
    fi
    echo "Installing $PY_REQUIREMENTS into $VENV_DIR..."
    run_privileged "$VENV_DIR/bin/python" -m pip install --disable-pip-version-check -r "$PY_REQUIREMENTS"
}

secure_python_runtime() {
    # The venv is executable code too. This also repairs an older venv that was created while /opt/mia
    # was service-user-owned, and runs with --skip-packages as well.
    if [[ ! -d "$VENV_DIR" ]]; then
        echo "Python venv is missing at $VENV_DIR; rerun without --skip-packages to create it." >&2
        exit 1
    fi
    run_privileged chown -R root:root "$VENV_DIR"
    run_privileged chmod -R go-w "$VENV_DIR"
}

point_units_at_venv() {
    local wrapper="$WORK_DIR/mia-python" previous="$WORK_DIR/environment.in" updated="$WORK_DIR/environment"
    echo "Pointing $PYTHON_WRAPPER and MIA_PYTHON at $VENV_DIR..."
    printf '#!/bin/bash\n# MIA Python: the venv tools/scripts/deploy-raspberry-pi.sh installs.\nexec "%s" "$@"\n' \
        "$VENV_DIR/bin/python" > "$wrapper"
    run_privileged mkdir -p "$(dirname "$PYTHON_WRAPPER")"
    run_privileged install -m 755 "$wrapper" "$PYTHON_WRAPPER"

    # Keep every line this script does not own, MIA_API_KEY included. A failed read stops the install here, before
    # the file is replaced. A PYTHONHOME left by ensure-bundled-cpython.sh would make the venv's Python load that
    # other interpreter's standard library, so it goes.
    : > "$previous"
    if run_privileged test -f "$ENV_FILE"; then
        run_privileged cat "$ENV_FILE" > "$previous"
    fi
    # grep exits 1 when no line is left; that is the only failure tolerated.
    grep -v -e '^MIA_PYTHON=' -e '^PYTHONHOME=' "$previous" > "$updated" || [ $? -eq 1 ]
    printf 'MIA_PYTHON=%s\n' "$VENV_DIR/bin/python" >> "$updated"
    run_privileged mkdir -p "$(dirname "$ENV_FILE")"
    run_privileged install -m 600 "$updated" "$ENV_FILE"
}

update_claude_tooling() {
    if [[ "${MIA_SKIP_CLAUDE_TOOLING:-0}" == "1" ]]; then
        echo "MIA_SKIP_CLAUDE_TOOLING=1: leaving the Claude Code CLI and mcp-prompts as they are."
        return 0
    fi
    # Keeps the Pi's Claude Code CLI, and the mcp-prompts server the
    # .claude/agents files (e.g. mia-car.md) depend on, current. Best-effort:
    # a failure here must not fail the whole install — the voice/telemetry
    # stack doesn't depend on it, only the Claude Agent Bridge path
    # (CLAUDE_AGENT_BRIDGE=1, ADR-0022) does.
    #
    # Claude Code is a per-user native install (SERVICE_USER's own
    # ~/.local/bin), not a system package — this whole script runs under
    # sudo/root (see run_privileged), so `claude` must be run explicitly as
    # SERVICE_USER, not root, or it misdetects a broken root-level install
    # and tries to repair one that was never there. A timeout is a safety
    # net regardless: network tooling must never hang the whole install.
    if ! sudo -u "$SERVICE_USER" -H bash -lc 'command -v claude' >/dev/null 2>&1; then
        echo "claude CLI not found for $SERVICE_USER on this Pi; skipping Claude tooling update (ADR-0022 bridge path won't work without it)."
        return 0
    fi
    echo "Updating Claude Code CLI (as $SERVICE_USER)..."
    timeout 60 sudo -u "$SERVICE_USER" -H bash -lc 'claude update' || \
        echo -e "${YELLOW}claude update failed or timed out; continuing (non-fatal)${NC}"
    if sudo -u "$SERVICE_USER" -H bash -lc 'command -v npm' >/dev/null 2>&1; then
        echo "Updating mcp-prompts server (as $SERVICE_USER)..."
        timeout 60 sudo -u "$SERVICE_USER" -H bash -lc 'npm update -g @sparesparrow/mcp-prompts' 2>&1 || \
            echo -e "${YELLOW}mcp-prompts update failed or timed out (may need npm login for GitHub Packages, read:packages scope); continuing (non-fatal)${NC}"
    fi
}

install_units() {
    local unit
    echo "Installing systemd units..."
    run_privileged mkdir -p "$SYSTEMD_DIR"
    for unit in "${CORE_UNITS[@]}"; do
        run_privileged cp "$PROJECT_ROOT/infra/systemd/$unit" "$SYSTEMD_DIR/"
        echo "  - Installed $unit"
    done
    # The Bluetooth pairing agent is copied but NOT enabled here: enabling it is the job of the factory image or the
    # enrollment installer, because the adapter must stay closed until a verified enrollment opens the window.
    run_privileged cp "$PROJECT_ROOT/infra/systemd/mia-bt-agent.service" "$SYSTEMD_DIR/"
    echo "  - Installed mia-bt-agent.service (not enabled)"
    # Every other unit of this repository that an earlier install or an operator put in place (voice, BLE, bridges)
    # gets this version's file too, so an update never runs new code under an old unit. None is enabled here.
    local source name
    for source in "$PROJECT_ROOT"/infra/systemd/*.service; do
        name="$(basename "$source")"
        [[ " ${CORE_UNITS[*]} mia-bt-agent.service " == *" $name "* ]] && continue
        if run_privileged test -f "$SYSTEMD_DIR/$name"; then
            run_privileged cp "$source" "$SYSTEMD_DIR/"
            echo "  - Updated $name"
        fi
    done
    run_privileged systemctl daemon-reload
    run_privileged systemctl enable "${CORE_UNITS[@]}"
}

# One work directory per run, removed on every exit: it holds a copy of the environment file, API key included.
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "========================================"
echo "  MIA Raspberry Pi install"
echo "========================================"
echo ""

if [ ! -f /proc/device-tree/model ] || ! grep -q "Raspberry Pi" /proc/device-tree/model 2>/dev/null; then
    echo -e "${YELLOW}Warning: This script is designed for Raspberry Pi${NC}"
    read -p "Continue anyway? (y/n) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

if [[ "$SKIP_PACKAGES" -eq 1 ]]; then
    echo "--skip-packages: leaving the system packages and the venv's Python packages as they are."
else
    install_system_packages
fi
ensure_service_user
install_code
install_update_tool
if [[ "$SKIP_PACKAGES" -eq 0 ]]; then
    install_python_packages
fi
secure_python_runtime
point_units_at_venv
install_units
update_claude_tooling

echo ""
echo -e "${GREEN}Install complete.${NC}"
echo ""
echo "Python: $VENV_DIR (run by the units through MIA_PYTHON, by hand through mia-python)"
echo "Units enabled: ${CORE_UNITS[*]}"
echo ""
echo "Set the API key in $ENV_FILE if you have not yet (docs/install/pi-gateway.md, step 2), then start the"
echo "broker first:"
echo "  sudo systemctl start zmq-broker"
echo "  sudo systemctl start mia-api mia-gpio-worker mia-serial-bridge mia-obd-worker"
echo ""
echo "Check:"
echo "  systemctl status zmq-broker mia-api"
echo "  curl -H \"X-API-Key: <key>\" http://localhost:8000/status"
echo "  sudo journalctl -u mia-api -f"
echo ""

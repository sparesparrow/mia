#!/usr/bin/env bash
# Prepare a Raspberry Pi OS device for the phone-led first MIA install.
# This installs the constrained enrollment endpoint and discovery record, not the MIA application or its services.
# Run on the Pi as root after registering its existing SSH host key with the MIA auth service:
#   sudo bash infra/deploy/rpi/prepare-vehicle-bootstrap.sh /path/to/mia-grant-allowed-signers

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "Run this bootstrap preparation as root." >&2
    exit 1
fi
if [[ $# -ne 1 || ! -s "$1" ]]; then
    echo "Usage: $0 <grant-allowed-signers-file>" >&2
    exit 2
fi

INSTALL_DIR="${MIA_INSTALL_DIR:-/opt/mia}"
ETC_DIR="${MIA_ETC_DIR:-/etc/mia}"
SSH_DIR="${MIA_SSH_DIR:-/etc/ssh}"
AVAHI_DIR="${MIA_AVAHI_SERVICE_DIR:-/etc/avahi/services}"
BOOTSTRAP_MARKER="${MIA_BOOTSTRAP_MARKER:-$ETC_DIR/bootstrap-ready}"
ENROLL_TOOL="$INSTALL_DIR/bin/mia-enroll"

for command in install ssh-keygen sshd systemctl visudo; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "Required command not found: $command" >&2
        exit 1
    fi
done

if [[ -e "$INSTALL_DIR/apps/rpi-backend/py-api/requirements.txt" \
    || -e "$INSTALL_DIR/apps/rpi-backend/py-api/api/main.py" \
    || -e "$INSTALL_DIR/VERSION.txt" \
    || -e "$INSTALL_DIR/venv" ]]; then
    echo "MIA application files already exist at $INSTALL_DIR; use the phone updater instead." >&2
    exit 1
fi
if [[ ! -s "$SSH_DIR/ssh_host_ed25519_key" || ! -s "$SSH_DIR/ssh_host_ed25519_key.pub" ]]; then
    echo "An ed25519 SSH host key must exist and be registered before phone onboarding." >&2
    exit 1
fi
if ! ssh-keygen -lf "$SSH_DIR/ssh_host_ed25519_key.pub" >/dev/null 2>&1; then
    echo "The ed25519 SSH host key is invalid." >&2
    exit 1
fi
if ! command -v avahi-daemon >/dev/null 2>&1; then
    echo "Install avahi-daemon in the bootstrap OS image before preparing phone discovery." >&2
    exit 1
fi

install -d -o root -g root -m 755 "$INSTALL_DIR/bin" "$ETC_DIR" "$AVAHI_DIR"
for name in mia-apply-update mia-apply-bootstrap mia-enroll mia-phone-registry mia-update-pair mia-compose-device-config; do
    install -o root -g root -m 755 "$PROJECT_ROOT/bin/$name" "$INSTALL_DIR/bin/$name"
done
install -o root -g root -m 644 "$1" "$ETC_DIR/allowed_signers"
install -o root -g root -m 644 "$PROJECT_ROOT/infra/deploy/avahi-mia-bootstrap.service" "$AVAHI_DIR/mia-bootstrap.service"

export MIA_ENROLL_TOOL="$ENROLL_TOOL"
export MIA_ENROLL_SUDOERS_FILE="${MIA_ENROLL_SUDOERS_FILE:-/etc/sudoers.d/mia-enroll}"
export MIA_ENROLL_SSHD_DROPIN="${MIA_ENROLL_SSHD_DROPIN:-/etc/ssh/sshd_config.d/mia-enroll.conf}"
export MIA_ENROLL_KEYS_CMD="${MIA_ENROLL_KEYS_CMD:-/usr/local/sbin/mia-enroll-authkeys}"
bash "$SCRIPT_DIR/install-enroll-access.sh"

systemctl enable --now ssh avahi-daemon
systemctl reload ssh
systemctl restart avahi-daemon
install -o root -g root -m 600 /dev/null "$BOOTSTRAP_MARKER"
echo "MIA phone bootstrap is ready. No MIA application code or services are installed yet."

#!/bin/bash
# MIA installer for Raspberry Pi OS (Tailscale only when a key is provided). First boot: mia-firstboot.service (journalctl -u mia-firstboot).
# Over SSH: sudo bash mia-install.sh <dir> [--tailscale-only]   (dir: SOURCE mia.env [mia-src.tar.gz] [tailscale.key])
set -Eeuo pipefail
SRC=${1:-/var/lib/mia-setup}
MODE=${2:-full}
SERVICES="zmq-broker mia-api mia-gpio-worker mia-serial-bridge mia-obd-worker"
log() { echo "[mia-install] $*"; }
trap 'log "failed (line $LINENO): $BASH_COMMAND"' ERR
REPO=https://github.com/sparesparrow/mia; BRANCH=main; COMMIT=
if [ -r "$SRC/SOURCE" ]; then read -r REPO BRANCH COMMIT < "$SRC/SOURCE" || true; fi   # file may lack a final newline

log "waiting for network + clock"
for _ in $(seq 1 120); do getent hosts deb.debian.org >/dev/null 2>&1 && break; sleep 5; done
for _ in $(seq 1 24); do
  s=$(timedatectl show -p NTPSynchronized --value 2>/dev/null) || break
  [ "$s" = yes ] && break; sleep 5
done

export DEBIAN_FRONTEND=noninteractive
setup_tailscale() {   # runs before MIA, so the Pi is reachable remotely even if the MIA part needs a retry
  local os codename
  if ! command -v tailscale >/dev/null 2>&1; then
    os=$(. /etc/os-release && echo "$ID"); codename=$(. /etc/os-release && echo "$VERSION_CODENAME")
    case $os in debian|ubuntu|raspbian) ;; *) os=debian ;; esac
    curl -fsSL "https://pkgs.tailscale.com/stable/$os/$codename.noarmor.gpg" -o /usr/share/keyrings/tailscale-archive-keyring.gpg || return 1
    curl -fsSL "https://pkgs.tailscale.com/stable/$os/$codename.tailscale-keyring.list" -o /etc/apt/sources.list.d/tailscale.list || return 1
    apt-get update || return 1
    apt-get install -y tailscale || return 1
  fi
  systemctl enable --now tailscaled || return 1
  if [ -s "$SRC/tailscale.key" ] && ! tailscale status >/dev/null 2>&1; then
    tailscale up --auth-key="file:$SRC/tailscale.key" --hostname="$(hostname)" --timeout=120s || { rm -f "$SRC/tailscale.key"; return 1; }
  fi
  rm -f "$SRC/tailscale.key"
}
ts_ip() { local t; t=$(tailscale ip -4 2>/dev/null | head -1 || true); echo "${t:-not logged in}"; }
if [ "$MODE" = --tailscale-only ]; then setup_tailscale; log "tailscale: $(ts_ip)"; exit 0; fi

apt-get update
apt-get install -y --no-install-recommends git ca-certificates curl python3 python3-venv python3-pip python3-dev build-essential avahi-daemon
apt-get install -y --no-install-recommends libzmq3-dev python3-gpiozero python3-lgpio || true
apt-get install -y --no-install-recommends python3-rpi-lgpio || apt-get install -y --no-install-recommends python3-rpi.gpio || true

if [ -s "$SRC/tailscale.key" ]; then
  setup_tailscale || log "Tailscale setup failed - continuing (finish later with: sudo tailscale up)"
fi

log "source: $REPO ${COMMIT:-$BRANCH}"
rm -rf /opt/mia.new; mkdir -p /opt/mia.new
if [ -s "$SRC/mia-src.tar.gz" ]; then
  tar -xzf "$SRC/mia-src.tar.gz" -C /opt/mia.new
else
  git clone --depth 1 -b "$BRANCH" "$REPO" /opt/mia.new
fi
[ -d /opt/mia/venv ] && mv /opt/mia/venv /opt/mia.new/venv
rm -rf /opt/mia; mv /opt/mia.new /opt/mia

id mia >/dev/null 2>&1 || useradd -m -s /bin/bash -U mia
for g in gpio dialout i2c spi bluetooth audio video plugdev netdev; do
  getent group "$g" >/dev/null && usermod -aG "$g" mia || true
done

log "python venv"
[ -x /opt/mia/venv/bin/python ] || python3 -m venv --system-site-packages /opt/mia/venv
/opt/mia/venv/bin/pip install --upgrade pip wheel
# pyyaml + python-multipart: imported by api/main.py but missing from py-api/requirements.txt
/opt/mia/venv/bin/pip install -r /opt/mia/apps/rpi-backend/py-api/requirements.txt pyyaml python-multipart
ln -sf /opt/mia/venv/bin/python /usr/local/bin/mia-python

install -d -m 0750 -o root -g mia /etc/mia
if [ -s "$SRC/mia.env" ]; then
  install -m 0640 -o root -g mia "$SRC/mia.env" /etc/mia/environment
  rm -f "$SRC/mia.env"
fi
touch /etc/mia/environment; chgrp mia /etc/mia/environment; chmod 0640 /etc/mia/environment
# secrets are made on the device; none ship in the image (REQ-DEP-009)
grep -q '^MIA_API_KEY=' /etc/mia/environment || echo "MIA_API_KEY=mia_api_$(python3 -c 'import secrets; print(secrets.token_hex(16))')" >> /etc/mia/environment
grep -q '^MIA_SESSION_SECRET=' /etc/mia/environment || echo "MIA_SESSION_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> /etc/mia/environment
grep -q '^MIA_PYTHON=' /etc/mia/environment || echo 'MIA_PYTHON=/opt/mia/venv/bin/python' >> /etc/mia/environment
install -d -o mia -g mia /var/lib/mia /var/log/mia /opt/mia/logs
chown -R mia:mia /opt/mia /var/lib/mia /var/log/mia

log "systemd units"
for s in $SERVICES; do install -m 0644 "/opt/mia/infra/systemd/$s.service" /etc/systemd/system/; done
install -d /etc/avahi/services
install -m 0644 /opt/mia/infra/deploy/avahi-mia-api.service /etc/avahi/services/mia-api.service
systemctl daemon-reload
systemctl enable --now avahi-daemon || true
# shellcheck disable=SC2086
systemctl enable $SERVICES
# shellcheck disable=SC2086
systemctl restart $SERVICES
touch /var/lib/mia/.installed
systemctl disable mia-firstboot.service 2>/dev/null || true
# the cloud-init user-data on the FAT boot partition is world-readable: blank the secrets it carried
if [ -w /boot/firmware/user-data ]; then
  sed -i -e 's/^\( *MIA_API_KEY=\).*/\1(moved to \/etc\/mia\/environment)/' -e 's/^\( *MIA_SESSION_SECRET=\).*/\1(moved)/' \
    -e 's/tskey-[A-Za-z0-9_-]*/(used)/g' /boot/firmware/user-data || true
fi

set -a; . /etc/mia/environment; set +a
for _ in $(seq 1 30); do
  if curl -fs -o /dev/null -H "X-API-Key: ${MIA_API_KEY:-}" http://127.0.0.1:8000/status; then log "API up on :8000"; break; fi
  sleep 2
done
# shellcheck disable=SC2086
systemctl --no-pager --lines=0 status $SERVICES || true
log "tailscale: $(ts_ip)"
log "done"

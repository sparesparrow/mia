#!/usr/bin/env bash
# Remote convenience wrapper. The on-Pi production installer is the single
# deployment implementation: tools/scripts/deploy-production-rpi.sh.
# Usage: ./tools/scripts/deploy-mia-rpi.sh [RPI_HOST] [RPI_USER]

set -euo pipefail

RPI_HOST="${1:-${RPI_HOST:-}}"
RPI_USER="${2:-${RPI_USER:-sparrow}}"
RPI_PORT="${RPI_PORT:-22}"
SSH_KEY="${SSH_KEY:-}"
REMOTE_SOURCE="${MIA_REMOTE_SOURCE:-mia-src}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if [[ -z "$RPI_HOST" ]]; then
    echo "Usage: $0 RPI_HOST [RPI_USER]" >&2
    echo "Or set RPI_HOST in the environment." >&2
    exit 2
fi

ssh_opts=(-p "$RPI_PORT" -o ConnectTimeout=10)
rsync_ssh=(ssh -p "$RPI_PORT" -o ConnectTimeout=10)
if [[ -n "$SSH_KEY" ]]; then
    ssh_opts+=(-i "$SSH_KEY")
    rsync_ssh+=(-i "$SSH_KEY")
fi
target="$RPI_USER@$RPI_HOST"
remote_dir="~/$REMOTE_SOURCE"

echo "Syncing repository to $target:$remote_dir ..."
ssh "${ssh_opts[@]}" "$target" "mkdir -p \"\$HOME/$REMOTE_SOURCE\""
rsync -az --delete \
    --exclude='.git' \
    --exclude='.worktrees' \
    --exclude='.buildenv' \
    --exclude='node_modules' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='.pytest_cache' \
    --exclude='web/dist' \
    -e "$(printf '%q ' "${rsync_ssh[@]}")" \
    "$REPO_DIR/" "$target:$remote_dir/"

echo "Running the supported production installer on $target ..."
ssh -t "${ssh_opts[@]}" "$target" \
    "sudo env MIA_DEPLOY_SKIP_FETCH=1 \"\$HOME/$REMOTE_SOURCE/tools/scripts/deploy-production-rpi.sh\""

echo "Deployment finished. Check /var/lib/mia/deployed.json and systemd status on the Pi."

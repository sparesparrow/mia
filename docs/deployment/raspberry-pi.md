# Raspberry Pi: deploy, update and operate

The production installer is `tools/scripts/deploy-production-rpi.sh`. It is the
single implementation that installs and verifies the MIA runtime on the Pi.

## First install or deploy from a workstation

On the Pi, use a separate source checkout and run:

```bash
sudo ~/mia-src/tools/scripts/deploy-production-rpi.sh
```

From a workstation, the convenience wrapper syncs the current working tree to
`~/mia-src` on the Pi and invokes that same installer:

```bash
./tools/scripts/deploy-mia-rpi.sh <pi-host> [ssh-user]
```

It does not implement a second bootstrap or install path. SSH key and port can be
provided with `SSH_KEY` and `RPI_PORT`. The remote user must be able to run
`sudo`. The wrapper deploys the current local tree as-is, so commit or otherwise
review the tree before using it on a production vehicle.

## Layout on the Pi

| Path | What it is |
|---|---|
| `~/mia-src` | Source checkout / synchronized source, owned by the SSH user. |
| `/opt/mia` | Installed runtime, root-owned; `data/` remains writable by `mia`. |
| `/opt/mia/venv` | Production Python virtual environment. |
| `/etc/mia/environment` | Service environment, including `MIA_API_KEY`; mode 600. |
| `/var/lib/mia/deployed.json` | Last verified deployment reference and commit. |

Do not deploy from a checkout at `/opt/mia`: root-run services must not execute
code writable by the service account.

## Update

From the Pi:

```bash
sudo ~/mia-src/tools/scripts/deploy-production-rpi.sh
```

Or from a workstation, rerun `deploy-mia-rpi.sh`. The production installer
brings a Git checkout to `origin/main` by default, installs the runtime, starts
the broker before dependent units, checks the API and restarted services, and
records the deployed commit. The workstation wrapper uses
`MIA_DEPLOY_SKIP_FETCH=1` because it has just synchronized the local tree.

Useful overrides (passed after `sudo` on the Pi):

| Variable | Effect |
|---|---|
| `MIA_DEPLOY_REF=<tag-or-sha>` | Deploy a specific ref. |
| `MIA_DEPLOY_SKIP_FETCH=1` | Deploy the checkout as-is. |
| `MIA_NO_RESTART=1` | Install without restarting or recording verification. |
| `MIA_DEPLOY_SETTLE_SECONDS=30` | Wait longer before judging restarted units. |
| `MIA_SKIP_CLAUDE_TOOLING=1` | Skip optional developer tooling updates. |

## Rollback

Deploy the previous commit recorded in `/var/lib/mia/deployed.json`:

```bash
sudo MIA_DEPLOY_REF=<previous-sha> ~/mia-src/tools/scripts/deploy-production-rpi.sh
```

## Check and troubleshoot

```bash
systemctl list-units 'mia-*' zmq-broker --no-pager
systemctl --failed
cat /var/lib/mia/deployed.json
journalctl -u mia-api -n 50 --no-pager
```

For installation prerequisites and the complete first-install procedure, see
[ Raspberry Pi install (supported) ](../install/pi-gateway.md).

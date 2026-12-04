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

## SD card image (release asset)

Each release carries `mia-rpi-sd-<version>.img.xz`: Raspberry Pi OS Lite (arm64, Debian 13) with MIA's first-boot
installer on it. It holds no credentials. `tools/image/build-sd-image.sh` builds it in the `sd-image` job of
`release.yml` and fails when the overlay or the files it adds contain a key, password or API key (REQ-DEP-009).

1. Flash it to the card (Raspberry Pi Imager "Use custom", or `xz -dc ... | sudo dd of=/dev/sdX bs=4M`). Do not use
   Imager's OS customisation: it replaces the image's `user-data`.
2. On the card's boot partition, copy `mia-provision.conf.example` to `mia-provision.conf` and fill in
   `SSH_AUTHORIZED_KEY` or `PASSWORD_HASH`, plus `WIFI_SSID` and `WIFI_PSK` if the Pi has no Ethernet.
3. Boot the Pi with internet access. `mia-provision` moves those values into root-only files and deletes the file,
   then `mia-firstboot` installs the release the image names in `/var/lib/mia-setup/SOURCE`. It makes the API key and
   session secret on the Pi (`/etc/mia/environment`, root-readable). Follow it with `journalctl -u mia-firstboot`.

Tailscale is installed only when a `tailscale.key` is placed in `/var/lib/mia-setup/`. The image has not been booted on
a Pi yet; see `not_proven` on REQ-DEP-009.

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

# Raspberry Pi deployment

The production deployment implementation is
[ `tools/scripts/deploy-production-rpi.sh` ](../../tools/scripts/deploy-production-rpi.sh).
Run it on the Pi from a source checkout outside `/opt/mia`:

```bash
sudo ~/mia-src/tools/scripts/deploy-production-rpi.sh
```

To deploy from a workstation, use
[ `tools/scripts/deploy-mia-rpi.sh` ](../../tools/scripts/deploy-mia-rpi.sh).
That script only synchronizes the working tree and invokes the production
installer. It contains no independent package, service or permission setup.

See [ Raspberry Pi install (supported) ](../../docs/install/pi-gateway.md) for
first install and [ Raspberry Pi: deploy, update and operate
](../../docs/deployment/raspberry-pi.md) for updates and troubleshooting.

The targeted Arduino component manifest is retained at
`infra/deploy/rpi-deploy.yml`; its source paths are repository-root-relative.
It is not a production system installer.

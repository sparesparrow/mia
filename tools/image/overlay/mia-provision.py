#!/usr/bin/env python3
"""Turn /boot/firmware/mia-provision.conf into cloud-init and NetworkManager config, then delete the file.

The image carries no credentials. The customer supplies them in this file (see mia-provision.conf.example).
Runs before cloud-init-local and NetworkManager. The file is parsed, never executed.
"""
import json
import os
import re
import sys

ROOT = os.environ.get("MIA_PROVISION_ROOT", "")  # tests point this at a temp dir
CLOUD_CFG = ROOT + "/etc/cloud/cloud.cfg.d/99-mia-provision.cfg"
NM_DIR = ROOT + "/etc/NetworkManager/system-connections"


def parse(path):
    conf = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            conf[key.strip()] = value
    return conf


def write(path, text, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, mode)


def main(path):
    conf = parse(path)
    user = {
        "name": "mia",
        "shell": "/bin/bash",
        "groups": "sudo,adm,dialout,gpio,i2c,spi,audio,video,plugdev,netdev",
        "sudo": "ALL=(ALL) NOPASSWD:ALL",
    }
    key = conf.get("SSH_AUTHORIZED_KEY", "")
    if key:
        user["ssh_authorized_keys"] = [key]
    pw = conf.get("PASSWORD_HASH", "")
    if pw and not re.match(r"^\$[0-9a-z]+\$", pw):
        sys.exit("mia-provision: PASSWORD_HASH must be a crypt hash ($6$... from 'openssl passwd -6')")
    if pw:
        user["passwd"] = pw
        user["lock_passwd"] = False
    else:
        user["lock_passwd"] = True
    if not key and not pw:
        sys.exit("mia-provision: set SSH_AUTHORIZED_KEY or PASSWORD_HASH, or the Pi has no login")
    cfg = {"user": user, "ssh_pwauth": bool(pw), "timezone": conf.get("TIMEZONE", "Europe/Prague")}
    os.makedirs(os.path.dirname(CLOUD_CFG), exist_ok=True)
    write(CLOUD_CFG, "#cloud-config\n" + json.dumps(cfg, indent=2) + "\n", 0o600)

    ssid = conf.get("WIFI_SSID", "")
    if ssid:
        psk = conf.get("WIFI_PSK", "")
        lines = ["[connection]", "id=mia-wifi", "type=wifi", "autoconnect=true", "",
                 "[wifi]", "mode=infrastructure", "ssid=" + ssid, "",
                 "[ipv4]", "method=auto", "", "[ipv6]", "method=auto"]
        if psk:
            lines[9:9] = ["[wifi-security]", "key-mgmt=wpa-psk", "psk=" + psk, ""]
        os.makedirs(NM_DIR, exist_ok=True)
        write(os.path.join(NM_DIR, "mia-wifi.nmconnection"), "\n".join(lines) + "\n", 0o600)
        country = conf.get("WIFI_COUNTRY", "")
        if country:
            os.makedirs(ROOT + "/etc/default", exist_ok=True)
            write(ROOT + "/etc/default/crda", "REGDOMAIN=" + country + "\n", 0o644)
    # the credentials now live in root-only files: remove the world-readable copy
    os.remove(path)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/boot/firmware/mia-provision.conf")

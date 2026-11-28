"""Read the root-composed, systemd-provided MIA device configuration."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path


class DeviceConfigError(RuntimeError):
    """The supplied systemd credential is present but unsafe or malformed."""


def load_device_config() -> dict:
    """Load only systemd's private credential copy; never read the root-only source file directly."""
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if not directory:
        return {}
    path = Path(directory) / "device-config"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise DeviceConfigError("device configuration credential cannot be opened") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise DeviceConfigError("device configuration credential is not a bounded regular file")
        raw = os.read(fd, 65537)
        if len(raw) > 65536:
            raise DeviceConfigError("device configuration credential is too large")
    finally:
        os.close(fd)
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, ValueError) as exc:
        raise DeviceConfigError("device configuration credential is invalid JSON") from exc
    if not isinstance(value, dict) or value.get("version") != 1:
        raise DeviceConfigError("device configuration credential has an unsupported format")
    return value


def configured_api_key() -> str | None:
    auth = load_device_config().get("auth", {})
    key = auth.get("api_key") if isinstance(auth, dict) else None
    if key is None:
        return None
    if not isinstance(key, str) or not key or "\n" in key or "\r" in key:
        raise DeviceConfigError("device configuration API key is invalid")
    return key

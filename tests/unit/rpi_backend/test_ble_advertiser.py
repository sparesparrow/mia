"""The BLE advertiser must not bypass the enrollment pairing window (ADR-0025)."""

import subprocess

import pytest

from services.ble_advertiser import BLEAdvertiser

pytestmark = pytest.mark.req("REQ-ONB-009")


def test_legacy_advertising_does_not_make_adapter_discoverable(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(tuple(args))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)

    advertiser = BLEAdvertiser.__new__(BLEAdvertiser)
    advertiser.device_name = "MIA OBD-II Adapter"
    advertiser.running = False

    assert advertiser._start_legacy_advertising() is True
    assert advertiser.running is True
    assert calls == [
        ("hciconfig", "hci0", "name", "MIA OBD-II Adapter"),
        ("hciconfig", "hci0", "class", "0x002540"),
    ]
    assert all("piscan" not in call for call in calls)

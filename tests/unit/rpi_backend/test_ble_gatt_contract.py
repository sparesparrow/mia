"""BlueZ BLE advertisement and GATT contract tests without a host Bluetooth adapter."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PY_API = ROOT / "apps/rpi-backend" / "py-api"
ADVERTISER = PY_API / "services" / "ble_advertiser.py"
GATT_SERVICE = PY_API / "services" / "ble_obd_service.py"
CONTRACT = ROOT / "spec" / "interfaces" / "ble-gatt.md"

def _load_gatt_module(monkeypatch):
    """Load the real service classes against a small in-memory dbus/GLib shim."""
    dbus = types.ModuleType("dbus")
    service = types.ModuleType("dbus.service")

    class DBusObject:
        def __init__(self, bus, path):
            self._bus = bus
            self.path = path

    def decorator(*args, **kwargs):
        return lambda function: function

    service.Object = DBusObject
    service.method = decorator
    service.signal = decorator
    dbus.service = service
    dbus.Array = lambda values, signature=None: list(values)
    dbus.ObjectPath = str
    dbus.Boolean = bool
    dbus.Byte = int
    dbus.Dictionary = dict
    dbus.Interface = lambda obj, interface: obj
    dbus.exceptions = types.SimpleNamespace(DBusException=type("DBusException", (Exception,), {}))

    mainloop = types.ModuleType("dbus.mainloop")
    glib = types.ModuleType("dbus.mainloop.glib")
    glib.DBusGMainLoop = lambda **kwargs: None
    mainloop.glib = glib
    dbus.mainloop = mainloop

    gi = types.ModuleType("gi")
    repository = types.ModuleType("gi.repository")

    class MainLoop:
        def run(self):
            pass

        def quit(self):
            pass

    repository.GLib = types.SimpleNamespace(MainLoop=MainLoop)
    gi.repository = repository

    for name, module in {
        "dbus": dbus,
        "dbus.service": service,
        "dbus.mainloop": mainloop,
        "dbus.mainloop.glib": glib,
        "gi": gi,
        "gi.repository": repository,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    spec = importlib.util.spec_from_file_location("mia_test_ble_obd_service", GATT_SERVICE)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module, dbus


@pytest.mark.req("REQ-NET-004")
def test_advertisement_registers_the_contract_service_uuids(monkeypatch):
    from services import ble_advertiser

    captured = {}

    class AdvertisingManager:
        def RegisterAdvertisement(self, path, properties):
            captured["path"] = path
            captured["properties"] = properties

    fake_dbus = types.SimpleNamespace(
        Array=lambda values, signature=None: list(values),
        Boolean=bool,
    )
    monkeypatch.setattr(ble_advertiser, "dbus", fake_dbus, raising=False)

    advertiser = ble_advertiser.BLEAdvertiser.__new__(ble_advertiser.BLEAdvertiser)
    advertiser.device_name = ble_advertiser.DEVICE_NAME
    advertiser.advertising_manager = AdvertisingManager()
    advertiser._register_advertisement()

    props = captured["properties"]
    assert captured["path"] == "/org/bluez/mia/obd_advertisement"
    assert props["Type"] == "peripheral"
    assert props["LocalName"] == "MIA OBD-II Adapter"
    assert props["ServiceUUIDs"] == [
        ble_advertiser.SPP_SERVICE_UUID,
        ble_advertiser.NUS_SERVICE_UUID,
    ]
    contract = CONTRACT.read_text(encoding="utf-8")
    for uuid in props["ServiceUUIDs"]:
        assert uuid in contract


@pytest.mark.req("REQ-NET-005")
def test_gatt_application_exposes_service_and_characteristics_through_dbus(monkeypatch):
    module, _fake_dbus = _load_gatt_module(monkeypatch)

    class Bus:
        pass

    service = module.BLEOBDService.__new__(module.BLEOBDService)
    service.bus = Bus()
    service._setup_gatt_service()

    assert service.nus_service.uuid == module.SERVICE_UUID
    assert service.tx_char.uuid == module.TX_CHAR_UUID
    assert service.tx_char.flags == ["write", "write-without-response"]
    assert service.rx_char.uuid == module.RX_CHAR_UUID
    assert service.rx_char.flags == ["notify", "read"]

    managed = service.gatt_app.GetManagedObjects()
    service_props = managed[service.nus_service.path]["org.bluez.GattService1"]
    tx_props = managed[service.tx_char.path]["org.bluez.GattCharacteristic1"]
    rx_props = managed[service.rx_char.path]["org.bluez.GattCharacteristic1"]

    assert service_props["UUID"] == module.SERVICE_UUID
    assert service_props["Primary"] is True
    assert tx_props["UUID"] == module.TX_CHAR_UUID
    assert tx_props["Flags"] == ["write", "write-without-response"]
    assert rx_props["UUID"] == module.RX_CHAR_UUID
    assert rx_props["Flags"] == ["notify", "read"]


@pytest.mark.req("REQ-NET-005")
def test_gatt_uuid_and_characteristic_permissions_match_the_written_contract(monkeypatch):
    module, _fake_dbus = _load_gatt_module(monkeypatch)
    contract = CONTRACT.read_text(encoding="utf-8")

    assert module.SERVICE_UUID in contract
    assert module.TX_CHAR_UUID in contract
    assert module.RX_CHAR_UUID in contract
    assert "write-without-response" in contract
    assert "notify" in contract

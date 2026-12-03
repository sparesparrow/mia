"""The legacy OTA HTTP surface must never mutate the root-owned install."""

import asyncio

from api.routers import ota


def test_ota_router_exposes_status_only():
    routes = {
        (route.path, method)
        for route in ota.router.routes
        for method in getattr(route, "methods", set())
    }

    assert routes == {("/ota/status", "GET")}


def test_status_is_read_only_and_reports_verified_update_method(monkeypatch, tmp_path):
    version_file = tmp_path / "VERSION"
    version_file.write_text("1.2.3\n", encoding="utf-8")
    monkeypatch.setattr(ota, "VERSION_FILE", version_file)
    monkeypatch.setattr(ota, "MIA_BASE", tmp_path)

    response = asyncio.run(ota.ota_status())

    assert response == {
        "current_version": "1.2.3",
        "update_method": "verified-ssh-package",
        "staging_ready": False,
        "rollback_available": False,
        "live_dir": str(tmp_path / "apps"),
    }
    assert list(tmp_path.iterdir()) == [version_file]


def test_status_handles_unreadable_or_missing_version(monkeypatch, tmp_path):
    monkeypatch.setattr(ota, "VERSION_FILE", tmp_path / "missing-version")
    assert ota._current_version() == "unknown"

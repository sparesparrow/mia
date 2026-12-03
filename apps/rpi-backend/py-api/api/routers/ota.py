"""Read-only status endpoint for the legacy OTA interface.

Code updates are applied only by the verified, root-owned mia-apply-update
command (ADR-0023). The former HTTP upload/apply/rollback handlers ran inside
the unprivileged API process and attempted to mutate the root-owned install.
They are intentionally not exposed here.
"""

import os
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter

router = APIRouter(prefix="/ota", tags=["OTA"])

MIA_BASE = Path(os.environ.get("MIA_BASE_DIR", "/opt/mia"))
VERSION_FILE = MIA_BASE / "VERSION"


def _current_version() -> str:
    """Return the installed version without attempting to mutate the install."""
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "unknown"
    except (FileNotFoundError, PermissionError, OSError):
        return "unknown"


@router.get("/status", response_model=Dict[str, Any])
async def ota_status():
    """Report the installed version; update staging is private to mia-apply-update."""
    return {
        "current_version": _current_version(),
        "update_method": "verified-ssh-package",
        "staging_ready": False,
        "rollback_available": False,
        "live_dir": str(MIA_BASE / "apps"),
    }

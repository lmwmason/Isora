"""Platform-appropriate cache locations."""

from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = ["cache_dir"]


def cache_dir() -> Path:
    """Return Isora's cache root (``ISORA_CACHE_DIR`` overrides the platform default)."""
    override = os.environ.get("ISORA_CACHE_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
            / "isora"
            / "Cache"
        )
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "isora"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "isora"

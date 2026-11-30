"""Versioned JSON schemas for every ``--json`` report (``isora.<kind>/<version>``)."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

__all__ = ["NAMES", "load"]

NAMES = ("check", "diff", "impact", "matrix", "partition", "repair-plan", "verify")


def load(name: str) -> dict[str, Any]:
    """Return the JSON Schema (draft 2020-12) for report ``name``."""
    if name not in NAMES:
        raise KeyError(f"unknown schema {name!r}; available: {', '.join(NAMES)}")
    text = resources.files(__package__).joinpath(f"{name}.json").read_text(encoding="utf-8")
    return json.loads(text)  # type: ignore[no-any-return]

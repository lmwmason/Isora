"""Shared result vocabulary and JSON schema identifiers.

Every report serializes with a ``schema`` field (``isora.<kind>/<int>``) so
consumers can detect format changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

__all__ = ["EVIDENCE_LEVELS", "Finding", "dumps", "schema_id"]

EVIDENCE_LEVELS = (
    "verified",  # an executed check passed
    "metadata-conflict",  # package metadata proves a conflict
    "inferred",  # predicted from metadata, not proven
    "unknown",
    "unsupported",
    "infrastructure-failure",
)


def schema_id(kind: str, version: int = 1) -> str:
    """Return the schema identifier string for a report ``kind``."""
    return f"isora.{kind}/{version}"


@dataclass(frozen=True, order=True)
class Finding:
    """One observation about a dependency set.

    Attributes:
        kind: Machine-readable category (``conflict``, ``missing``, ``python``, ...).
        package: Normalized package name the finding is about.
        message: Human-readable explanation.
        level: One of :data:`EVIDENCE_LEVELS`; says how strong the evidence is.
    """

    kind: str
    package: str
    message: str
    level: str = "metadata-conflict"

    def to_dict(self) -> dict[str, str]:
        """JSON-safe representation."""
        return {
            "kind": self.kind,
            "package": self.package,
            "message": self.message,
            "level": self.level,
        }


def dumps(data: Any) -> str:
    """Deterministic JSON text for reports."""
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)

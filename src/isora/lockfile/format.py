"""Deterministic JSON lockfile (schema version 1)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .. import __version__
from ..exceptions import LockfileError
from ..partitioning.plan import EnvironmentSpec, Plan, Separation
from ..resolver.base import IndexConfig, resolution_from_dict, resolution_to_dict

__all__ = ["SCHEMA_VERSION", "read_lockfile", "write_lockfile"]

SCHEMA_VERSION = 1


def plan_to_dict(plan: Plan) -> dict[str, object]:
    """Serialize ``plan``; credentials are stripped from index URLs and sources."""
    return {
        "schema_version": SCHEMA_VERSION,
        "generator": f"isora {__version__}",
        "python": plan.python,
        "platform": plan.platform,
        "index": plan.index.sanitized(),
        "strategy": plan.strategy,
        "optimal": plan.optimal,
        "requirements": list(plan.requirements),
        "environments": [
            {
                "name": e.name,
                "fingerprint": e.fingerprint,
                "roots": list(e.roots),
                "resolution": resolution_to_dict(e.resolution),
            }
            for e in plan.environments
        ],
        "separations": [
            {
                "between": [s.env_a, s.env_b],
                "core": list(s.core),
                "higher_order": s.higher_order,
                "evidence": list(s.evidence),
                "message": s.message,
            }
            for s in plan.separations
        ],
    }


def write_lockfile(plan: Plan, path: str | Path) -> Path:
    """Atomically write ``plan`` to ``path``."""
    target = Path(path)
    text = json.dumps(plan_to_dict(plan), indent=2, sort_keys=True) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, target)
    return target


def read_lockfile(path: str | Path) -> Plan:
    """Load a plan.

    Raises:
        LockfileError: If the file is unreadable, malformed or has an unsupported schema.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LockfileError(f"cannot read lockfile {path}: {exc}") from exc
    found = data.get("schema_version") if isinstance(data, dict) else None
    if found != SCHEMA_VERSION:
        raise LockfileError(
            f"unsupported lockfile schema {found!r}; this Isora reads schema {SCHEMA_VERSION}"
        )
    try:
        idx = data["index"]
        envs = tuple(
            EnvironmentSpec(
                e["name"],
                tuple(e["roots"]),
                resolution_from_dict(e["resolution"]),
                e["fingerprint"],
            )
            for e in data["environments"]
        )
        seps = tuple(
            Separation(
                s["between"][0],
                s["between"][1],
                tuple(s["core"]),
                bool(s["higher_order"]),
                tuple(s["evidence"]),
                s["message"],
            )
            for s in data["separations"]
        )
        return Plan(
            tuple(data["requirements"]),
            envs,
            data["strategy"],
            bool(data["optimal"]),
            seps,
            IndexConfig(
                idx["index_url"],
                tuple(idx["extra_index_urls"]),
                tuple(idx["find_links"]),
                bool(idx["no_index"]),
            ),
            data["python"],
            data["platform"],
        )
    except (KeyError, TypeError, IndexError) as exc:
        raise LockfileError(f"malformed lockfile {path}: {exc!r}") from exc

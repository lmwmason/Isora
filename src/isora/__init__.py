"""Isora: the dependency intelligence and compatibility engine for Python.

Public names are imported lazily so that ``import isora`` and the CLI start fast.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.1.0.dev0"

if TYPE_CHECKING:
    from .config import Config
    from .diff import DependencyDiff
    from .exceptions import IsoraError
    from .graph import DependencyGraph
    from .impact import ImpactReport
    from .partitioning import Plan, partition
    from .project import CheckReport, Project
    from .repair import RepairPlan
    from .session import Session

    resolve = partition

_LAZY = {
    "CheckReport": "project",
    "Config": "config",
    "DependencyDiff": "diff",
    "DependencyGraph": "graph",
    "ImpactReport": "impact",
    "IsoraError": "exceptions",
    "Plan": "partitioning",
    "Project": "project",
    "RepairPlan": "repair",
    "Session": "session",
    "partition": "partitioning",
}

__all__ = ["__version__", "resolve", *_LAZY]


def __getattr__(name: str) -> Any:
    if name == "resolve":
        return __getattr__("partition")
    if name in _LAZY:
        value = getattr(importlib.import_module(f".{_LAZY[name]}", __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module 'isora' has no attribute {name!r}")

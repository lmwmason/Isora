"""Isora: the dependency intelligence and compatibility engine for Python."""

from __future__ import annotations

__version__ = "0.1.0.dev0"

from .config import Config
from .diff import DependencyDiff
from .exceptions import IsoraError
from .graph import DependencyGraph
from .impact import ImpactReport
from .partition import Plan, partition
from .project import CheckReport, Project
from .repair import RepairPlan

resolve = partition

__all__ = [
    "CheckReport",
    "Config",
    "DependencyDiff",
    "DependencyGraph",
    "ImpactReport",
    "IsoraError",
    "Plan",
    "Project",
    "RepairPlan",
    "__version__",
    "partition",
    "resolve",
]

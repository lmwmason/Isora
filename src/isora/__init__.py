"""Isora: the dependency intelligence and compatibility engine for Python."""

from __future__ import annotations

__version__ = "0.1.0.dev0"

from .exceptions import IsoraError
from .partition import Plan, partition

resolve = partition

__all__ = ["IsoraError", "Plan", "__version__", "partition", "resolve"]

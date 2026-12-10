"""Dependency resolution backends."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

from .base import (
    IndexConfig,
    Resolution,
    ResolvedPackage,
    Resolver,
    fingerprint,
    resolution_from_dict,
    resolution_to_dict,
    sanitize_url,
)

if TYPE_CHECKING:
    from .cache import CachedResolver
    from .forks import Fork, marker_environment, resolve_forks
    from .index import IndexResolver, SyntheticIndex
    from .pip import PipResolver, merge_requirements
    from .remote import RemoteResolver
    from .wheelhouse import WheelhouseResolver

_LAZY = {
    "CachedResolver": "cache",
    "Fork": "forks",
    "IndexResolver": "index",
    "marker_environment": "forks",
    "resolve_forks": "forks",
    "PipResolver": "pip",
    "RemoteResolver": "remote",
    "SyntheticIndex": "index",
    "merge_requirements": "pip",
    "WheelhouseResolver": "wheelhouse",
}

__all__ = [
    "CachedResolver",
    "Fork",
    "IndexConfig",
    "IndexResolver",
    "PipResolver",
    "RemoteResolver",
    "Resolution",
    "ResolvedPackage",
    "Resolver",
    "SyntheticIndex",
    "WheelhouseResolver",
    "fingerprint",
    "marker_environment",
    "merge_requirements",
    "resolution_from_dict",
    "resolution_to_dict",
    "resolve_forks",
    "sanitize_url",
]


def __getattr__(name: str) -> Any:
    if name not in _LAZY:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_LAZY[name]}", __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | _LAZY.keys())

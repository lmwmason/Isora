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
    from .index import IndexResolver, SyntheticIndex
    from .pip import PipResolver, merge_requirements
    from .remote import RemoteResolver
    from .wheelhouse import WheelhouseResolver

_LAZY = {
    "CachedResolver": "cache",
    "IndexResolver": "index",
    "PipResolver": "pip",
    "RemoteResolver": "remote",
    "SyntheticIndex": "index",
    "merge_requirements": "pip",
    "WheelhouseResolver": "wheelhouse",
}

__all__ = [
    "CachedResolver",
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
    "merge_requirements",
    "resolution_from_dict",
    "resolution_to_dict",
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

"""Dependency resolution backends."""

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
from .cache import CachedResolver
from .index import IndexResolver, SyntheticIndex
from .pip import PipResolver, merge_requirements

__all__ = [
    "CachedResolver",
    "IndexConfig",
    "IndexResolver",
    "PipResolver",
    "Resolution",
    "ResolvedPackage",
    "Resolver",
    "SyntheticIndex",
    "fingerprint",
    "merge_requirements",
    "resolution_from_dict",
    "resolution_to_dict",
    "sanitize_url",
]

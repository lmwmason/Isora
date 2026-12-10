"""Resolution data model and resolver protocol."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit, urlunsplit

from ..metadata import normalize_name

__all__ = [
    "IndexConfig",
    "Resolution",
    "ResolvedPackage",
    "Resolver",
    "fingerprint",
    "package_from_dict",
    "package_to_dict",
    "resolution_from_dict",
    "resolution_to_dict",
    "sanitize_url",
]


def sanitize_url(url: str) -> str:
    """Remove credentials and query strings from ``url``; reduce file URLs to a basename."""
    parts = urlsplit(url)
    if parts.scheme in ("", "file"):
        return parts.path.rstrip("/").rsplit("/", 1)[-1]
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


@dataclass(frozen=True)
class IndexConfig:
    """Where packages come from. Credentials are never persisted by Isora."""

    index_url: str | None = None
    extra_index_urls: tuple[str, ...] = ()
    find_links: tuple[str, ...] = ()
    no_index: bool = False

    def uses_local_wheelhouse(self) -> bool:
        """Whether all configured package sources are local find-links directories."""
        return (
            self.no_index
            and not self.extra_index_urls
            and bool(self.find_links)
            and all(Path(link).is_dir() for link in self.find_links)
        )

    def pip_args(self) -> list[str]:
        """Command-line options for pip."""
        args: list[str] = []
        if self.no_index:
            args.append("--no-index")
        elif self.index_url:
            args += ["--index-url", self.index_url]
        for url in self.extra_index_urls:
            args += ["--extra-index-url", url]
        for link in self.find_links:
            args += ["--find-links", link]
        return args

    def sanitized(self) -> dict[str, object]:
        """A JSON-safe description without credentials."""
        return {
            "index_url": sanitize_url(self.index_url) if self.index_url else None,
            "extra_index_urls": [sanitize_url(u) for u in self.extra_index_urls],
            "find_links": [sanitize_url(u) for u in self.find_links],
            "no_index": self.no_index,
        }

    def digest(self) -> str:
        """Stable hash of the full configuration (including credentials) for cache keys."""
        raw = json.dumps(
            [self.index_url, list(self.extra_index_urls), list(self.find_links), self.no_index]
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class ResolvedPackage:
    """One pinned distribution in a resolution."""

    name: str
    version: str
    requires: tuple[str, ...] = ()
    requires_python: str | None = None
    extras: tuple[str, ...] = ()
    requested: bool = False
    hashes: tuple[str, ...] = ()
    source: str | None = None

    @property
    def pin(self) -> str:
        """``name==version`` spelling."""
        return f"{self.name}=={self.version}"


@dataclass(frozen=True)
class Resolution:
    """A complete, pinned dependency set that satisfies ``requirements``."""

    requirements: tuple[str, ...]
    packages: tuple[ResolvedPackage, ...]
    marker_environment: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "packages", tuple(sorted(self.packages, key=lambda p: p.name)))

    def get(self, name: str) -> ResolvedPackage | None:
        """Return the package called ``name`` (any spelling) or ``None``."""
        key = normalize_name(name)
        return next((p for p in self.packages if p.name == key), None)

    def pins(self) -> list[str]:
        """Sorted ``name==version`` strings."""
        return [p.pin for p in self.packages]


@runtime_checkable
class Resolver(Protocol):
    """Anything that can turn requirements into a pinned :class:`Resolution`.

    Implementations must be deterministic for identical inputs and must raise
    :class:`~isora.exceptions.ResolutionImpossible` *only* for genuine conflicts.
    Environmental failures (network, missing distributions) use other
    :class:`~isora.exceptions.ResolutionError` subclasses.
    """

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve ``requirements`` into one consistent set of pins."""
        ...


def package_to_dict(pkg: ResolvedPackage) -> dict[str, object]:
    """JSON-safe representation of a package."""
    return {
        "name": pkg.name,
        "version": pkg.version,
        "requires": list(pkg.requires),
        "requires_python": pkg.requires_python,
        "extras": list(pkg.extras),
        "requested": pkg.requested,
        "hashes": list(pkg.hashes),
        "source": pkg.source,
    }


def package_from_dict(data: Mapping[str, Any]) -> ResolvedPackage:
    """Inverse of :func:`package_to_dict`."""
    return ResolvedPackage(
        name=str(data["name"]),
        version=str(data["version"]),
        requires=tuple(data.get("requires", ())),
        requires_python=data.get("requires_python"),
        extras=tuple(data.get("extras", ())),
        requested=bool(data.get("requested", False)),
        hashes=tuple(data.get("hashes", ())),
        source=data.get("source"),
    )


def resolution_to_dict(res: Resolution) -> dict[str, object]:
    """JSON-safe representation of a resolution."""
    return {
        "requirements": list(res.requirements),
        "marker_environment": dict(sorted(res.marker_environment.items())),
        "packages": [package_to_dict(p) for p in res.packages],
    }


def resolution_from_dict(data: Mapping[str, Any]) -> Resolution:
    """Inverse of :func:`resolution_to_dict`."""
    return Resolution(
        requirements=tuple(data["requirements"]),
        packages=tuple(package_from_dict(p) for p in data["packages"]),
        marker_environment=dict(data.get("marker_environment", {})),
    )


def fingerprint(res: Resolution, python_tag: str, platform_tag: str) -> str:
    """Stable identity of the environment a resolution would produce.

    Depends on pinned names and versions, the interpreter ``major.minor`` and
    implementation (``python_tag``) and the platform. Hashes are verified at
    install time but are not part of the identity.
    """
    raw = json.dumps(
        {"python": python_tag, "platform": platform_tag, "pins": res.pins()}, sort_keys=True
    )
    return hashlib.sha256(raw.encode()).hexdigest()

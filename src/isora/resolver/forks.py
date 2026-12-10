"""Resolve one requirement set for several target environments and group equal results."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..exceptions import ResolutionError
from .base import Resolution, Resolver

__all__ = ["Fork", "marker_environment", "resolve_forks"]

_PLATFORMS = {
    "linux": ("posix", "Linux", "x86_64"),
    "win32": ("nt", "Windows", "AMD64"),
    "darwin": ("posix", "Darwin", "arm64"),
}


def marker_environment(python: str = "3.12", platform: str = "linux") -> dict[str, str]:
    """PEP 508 marker values for CPython ``python`` (``"3.9"`` or ``"3.9.7"``) on ``platform``."""
    if platform not in _PLATFORMS:
        raise ValueError(f"unknown platform {platform!r}; use one of {sorted(_PLATFORMS)}")
    parts = python.split(".")
    if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
        raise ValueError(f"expected a version such as 3.12 or 3.12.1, got {python!r}")
    full = python if len(parts) == 3 else f"{python}.0"
    os_name, system, machine = _PLATFORMS[platform]
    return {
        "implementation_name": "cpython",
        "implementation_version": full,
        "os_name": os_name,
        "platform_machine": machine,
        "platform_python_implementation": "CPython",
        "platform_release": "",
        "platform_system": system,
        "platform_version": "",
        "python_full_version": full,
        "python_version": ".".join(parts[:2]),
        "sys_platform": platform,
    }


@dataclass(frozen=True)
class Fork:
    """Environments that share one outcome: the same pins, or the same kind of failure."""

    environments: tuple[str, ...]
    resolution: Resolution | None
    error: str | None = None


def resolve_forks(
    requirements: Sequence[str],
    environments: Mapping[str, Mapping[str, str]],
    make: Callable[[Mapping[str, str]], Resolver],
) -> list[Fork]:
    """Resolve ``requirements`` once per environment and merge environments with equal pins.

    ``make`` builds a resolver for a marker environment, for example
    ``lambda env: WheelhouseResolver(wheels, environment=env)``. Environments where
    resolution fails are grouped by the failure type. More than one returned fork means the
    result depends on the environment.
    """
    groups: dict[tuple[object, ...], list[str]] = {}
    outcomes: dict[tuple[object, ...], Fork] = {}
    for label, env in environments.items():
        try:
            resolution = make(env).resolve(requirements)
        except ResolutionError as exc:
            key: tuple[object, ...] = ("error", type(exc).__name__)
            fork = Fork((), None, str(exc))
        else:
            key = ("ok", tuple(resolution.pins()))
            fork = Fork((), resolution)
        groups.setdefault(key, []).append(label)
        outcomes.setdefault(key, fork)
    return [
        Fork(tuple(labels), outcomes[key].resolution, outcomes[key].error)
        for key, labels in groups.items()
    ]

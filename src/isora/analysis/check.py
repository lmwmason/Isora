"""Consistency checks over a resolution (installed set, lockfile, or resolver output)."""

from __future__ import annotations

from typing import Literal

from packaging.requirements import Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from ..graph.model import find_cycles
from ..metadata import normalize_name, parse_requirement
from ..reporting import Finding
from ..resolver.base import Resolution, ResolvedPackage

__all__ = ["check_resolution"]

_Edge = tuple[Requirement, str, ResolvedPackage | None, bool] | Literal[False]


def check_resolution(res: Resolution, python_version: str | None = None) -> list[Finding]:
    """Find unmet, conflicting, Python-incompatible and cyclic dependencies.

    Everything reported here is derived from package metadata
    (``metadata-conflict`` level); it is evidence about declared constraints,
    not about whether the code runs.
    """
    pins = {p.name: p for p in res.packages}
    adjacency: dict[str, set[str]] = {}
    edges: dict[str | tuple[str, tuple[str, ...]], _Edge] = {}
    py = python_version or res.marker_environment.get("python_full_version")
    out: list[Finding] = []
    base_environment = {**res.marker_environment, "extra": ""}

    def check_edge(text: str, extras: tuple[str, ...]) -> _Edge:
        req = parse_requirement(text)
        marker = req.marker
        if (
            marker is not None
            and not marker.evaluate(base_environment)
            and not (
                extras
                and "extra" in str(marker)
                and any(marker.evaluate({**base_environment, "extra": extra}) for extra in extras)
            )
        ):
            return False
        child = normalize_name(req.name)
        have = pins.get(child)
        matches = have is not None and req.specifier.contains(have.version, prereleases=True)
        return req, child, have, matches

    for pkg in res.packages:
        for text in pkg.requires:
            key = (text, pkg.extras) if pkg.extras else text
            edge = edges.get(key)
            if edge is None:
                edge = edges[key] = check_edge(text, pkg.extras)
            if edge is False:
                continue
            req, child, have, matches = edge
            if have is None:
                out.append(
                    Finding("missing", child, f"{pkg.pin} requires {text} but it is not present")
                )
                continue
            adjacency.setdefault(pkg.name, set()).add(child)
            if not matches:
                out.append(
                    Finding(
                        "conflict",
                        child,
                        f"{pkg.pin} requires {child}{req.specifier} but {have.pin} is present",
                    )
                )
        if pkg.requires_python and py:
            try:
                ok = SpecifierSet(pkg.requires_python).contains(Version(py), prereleases=True)
            except (InvalidSpecifier, ValueError):
                out.append(
                    Finding(
                        "metadata",
                        pkg.name,
                        f"{pkg.pin} has unreadable Requires-Python {pkg.requires_python!r}",
                        "unknown",
                    )
                )
                continue
            if not ok:
                out.append(
                    Finding(
                        "python",
                        pkg.name,
                        f"{pkg.pin} requires Python {pkg.requires_python} but target is {py}",
                    )
                )
    for text in res.requirements:
        parse_requirement(text)
    for cyc in find_cycles(adjacency):
        out.append(
            Finding("cycle", cyc[0], "circular dependency: " + " <-> ".join(cyc), "inferred")
        )
    return sorted(set(out))

"""Consistency checks over a resolution (installed set, lockfile, or resolver output)."""

from __future__ import annotations

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from ..graph.model import find_cycles
from ..metadata import normalize_name, parse_requirement
from ..reporting import Finding
from ..resolver.base import Resolution

__all__ = ["check_resolution"]


def check_resolution(res: Resolution, python_version: str | None = None) -> list[Finding]:
    """Find unmet, conflicting, Python-incompatible and cyclic dependencies.

    Everything reported here is derived from package metadata
    (``metadata-conflict`` level); it is evidence about declared constraints,
    not about whether the code runs.
    """
    pins = {p.name: p for p in res.packages}
    adjacency: dict[str, set[str]] = {name: set() for name in pins}
    py = python_version or res.marker_environment.get("python_full_version")
    out: list[Finding] = []
    for pkg in res.packages:
        for extra in ("", *pkg.extras):
            for text in pkg.requires:
                req = parse_requirement(text)
                if req.marker is not None and not req.marker.evaluate(
                    {**res.marker_environment, "extra": extra}
                ):
                    continue
                if extra and not (req.marker and "extra" in str(req.marker)):
                    continue
                child = normalize_name(req.name)
                have = pins.get(child)
                if have is None:
                    out.append(
                        Finding(
                            "missing", child, f"{pkg.pin} requires {text} but it is not present"
                        )
                    )
                    continue
                adjacency[pkg.name].add(child)
                if not req.specifier.contains(have.version, prereleases=True):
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

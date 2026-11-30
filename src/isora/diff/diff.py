"""Dependency-aware comparison of two project states."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from packaging.version import InvalidVersion, Version

from ..analysis.check import check_resolution
from ..metadata import normalize_name, parse_requirement
from ..reporting import Finding, schema_id

if TYPE_CHECKING:
    from ..project.manifests import Manifest

__all__ = ["DependencyDiff", "PinChange", "diff_manifests"]


@dataclass(frozen=True)
class PinChange:
    """A package whose pin differs between the two states."""

    name: str
    status: str  # added | removed | upgraded | downgraded
    before: str | None
    after: str | None

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return {
            "name": self.name,
            "status": self.status,
            "before": self.before,
            "after": self.after,
        }


@dataclass(frozen=True)
class DependencyDiff:
    """Result of comparing ``old`` with ``new``."""

    old_label: str
    new_label: str
    pin_changes: tuple[PinChange, ...]
    requirements_added: tuple[str, ...]
    requirements_removed: tuple[str, ...]
    constraints_changed: tuple[tuple[str, str, str], ...]
    group_changes: tuple[str, ...]
    requires_python: tuple[str | None, str | None]
    new_conflicts: tuple[Finding, ...]
    resolved_conflicts: tuple[Finding, ...]
    notes: tuple[str, ...]

    @property
    def changed(self) -> bool:
        """``True`` if anything differs."""
        return bool(
            self.pin_changes
            or self.requirements_added
            or self.requirements_removed
            or self.constraints_changed
            or self.group_changes
            or self.requires_python[0] != self.requires_python[1]
        )

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation (schema ``isora.diff/1``)."""
        return {
            "schema": schema_id("diff"),
            "old": self.old_label,
            "new": self.new_label,
            "changed": self.changed,
            "pin_changes": [c.to_dict() for c in self.pin_changes],
            "requirements_added": list(self.requirements_added),
            "requirements_removed": list(self.requirements_removed),
            "constraints_changed": [
                {"package": p, "old": a, "new": b} for p, a, b in self.constraints_changed
            ],
            "group_changes": list(self.group_changes),
            "requires_python": {"old": self.requires_python[0], "new": self.requires_python[1]},
            "new_conflicts": [f.to_dict() for f in self.new_conflicts],
            "resolved_conflicts": [f.to_dict() for f in self.resolved_conflicts],
            "notes": list(self.notes),
        }

    def render(self) -> str:
        """Human-readable summary."""
        if not self.changed:
            return f"No dependency changes between {self.old_label} and {self.new_label}."
        lines = [f"{self.old_label} -> {self.new_label}"]
        lines += [f"  + requirement {r}" for r in self.requirements_added]
        lines += [f"  - requirement {r}" for r in self.requirements_removed]
        lines += [
            f"  ~ constraint {p}: {a or '(any)'} -> {b or '(any)'}"
            for p, a, b in self.constraints_changed
        ]
        lines += [f"  ~ {g}" for g in self.group_changes]
        if self.requires_python[0] != self.requires_python[1]:
            lines.append(
                f"  ~ requires-python: {self.requires_python[0]} -> {self.requires_python[1]}"
            )
        for c in self.pin_changes:
            lines.append(f"  {c.status:<10} {c.name} {c.before or '-'} -> {c.after or '-'}")
        lines += [f"  NEW CONFLICT [{f.level}] {f.message}" for f in self.new_conflicts]
        lines += [f"  resolved conflict: {f.message}" for f in self.resolved_conflicts]
        lines += [f"note: {n}" for n in self.notes]
        return "\n".join(lines)


def _by_name(reqs: list[str]) -> dict[str, str]:
    out = {}
    for r in reqs:
        p = parse_requirement(r)
        out[normalize_name(p.name)] = ",".join(sorted(str(s) for s in p.specifier))
    return out


def diff_manifests(
    old: Manifest, new: Manifest, old_label: str = "old", new_label: str = "new"
) -> DependencyDiff:
    """Compare declared requirements, groups and (when both have them) pins."""
    a, b = _by_name(old.requirements), _by_name(new.requirements)
    added = tuple(sorted(n + b[n] for n in b.keys() - a.keys()))
    removed = tuple(sorted(n + a[n] for n in a.keys() - b.keys()))
    changed = tuple(sorted((n, a[n], b[n]) for n in a.keys() & b.keys() if a[n] != b[n]))
    groups = []
    for g in sorted(set(old.groups) | set(new.groups)):
        ga, gb = _by_name(old.groups.get(g, [])), _by_name(new.groups.get(g, []))
        if g not in old.groups:
            groups.append(f"group {g} added")
        elif g not in new.groups:
            groups.append(f"group {g} removed")
        elif ga != gb:
            groups.append(
                f"group {g} changed: "
                + ", ".join(sorted(f"{k}{v}" for k, v in (gb.items() ^ ga.items())))
            )
    notes = [*old.diagnostics, *new.diagnostics]
    pin_changes: list[PinChange] = []
    new_c: list[Finding] = []
    gone: list[Finding] = []
    if old.resolution is not None and new.resolution is not None:
        pa = {p.name: p.version for p in old.resolution.packages}
        pb = {p.name: p.version for p in new.resolution.packages}
        for n in sorted(pa.keys() | pb.keys()):
            x, y = pa.get(n), pb.get(n)
            if x == y:
                continue
            if x is None:
                st = "added"
            elif y is None:
                st = "removed"
            else:
                try:
                    st = "upgraded" if Version(y) > Version(x) else "downgraded"
                except InvalidVersion:
                    st = "upgraded" if y > x else "downgraded"
            pin_changes.append(PinChange(n, st, x, y))
        fa, fb = set(check_resolution(old.resolution)), set(check_resolution(new.resolution))
        new_c, gone = sorted(fb - fa), sorted(fa - fb)
    else:
        notes.append(
            "pins unavailable on at least one side (no lockfile): "
            "transitive changes and conflicts were not compared"
        )
    return DependencyDiff(
        old_label,
        new_label,
        tuple(pin_changes),
        added,
        removed,
        changed,
        tuple(groups),
        (old.requires_python, new.requires_python),
        tuple(new_c),
        tuple(gone),
        tuple(dict.fromkeys(notes)),
    )

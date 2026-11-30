"""Impact analysis: what would change if the requirements changed?

Read-only: nothing is installed and no project file is modified. All results
come from package metadata, so the strongest claim impact analysis can make is
``metadata-conflict``; whether the code still works is ``unknown`` until
``isora verify`` runs your tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from packaging.version import InvalidVersion, Version

from ..analysis.check import check_resolution
from ..analysis.conflict import explain_conflict
from ..exceptions import IsoraError, ResolutionError, ResolutionImpossible
from ..graph.model import DependencyGraph
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from ..reporting import Finding, schema_id
from ..resolver.base import Resolution, Resolver

__all__ = ["Change", "ImpactReport", "PackageChange", "analyze_impact", "parse_change"]


@dataclass(frozen=True)
class Change:
    """A proposed edit to the declared requirements.

    ``kind`` is ``"set"`` (add, upgrade, downgrade or change a constraint),
    ``"remove"`` or ``"python"`` (change the target Python version).
    """

    kind: str
    value: str


def parse_change(text: str) -> Change:
    """Parse ``numpy==2.2.0``, ``-numpy`` / ``remove:numpy`` or ``python:3.11``."""
    t = text.strip()
    if t.startswith("python:"):
        return Change("python", t.split(":", 1)[1].strip())
    if t.startswith("remove:"):
        return Change("remove", normalize_name(t.split(":", 1)[1].strip()))
    if t.startswith("-") and not t.startswith("--"):
        return Change("remove", normalize_name(t[1:].strip()))
    parse_requirement(t)
    return Change("set", canonical_requirement(t))


@dataclass(frozen=True)
class PackageChange:
    """How one package differs between baseline and candidate."""

    name: str
    status: str  # added | removed | upgraded | downgraded
    before: str | None
    after: str | None
    direct: bool

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return {
            "name": self.name,
            "status": self.status,
            "before": self.before,
            "after": self.after,
            "direct": self.direct,
        }


@dataclass(frozen=True)
class ImpactReport:
    """Predicted effect of ``changes`` on the resolved dependency set.

    Attributes:
        resolvable: Whether the changed requirements resolve together.
        changes: Package-level differences (empty if not resolvable).
        new_conflicts: Findings present after the change but not before.
        resolved_conflicts: Findings present before the change but not after.
        affected_packages: Changed packages plus everything that depends on them.
        findings: Everything noteworthy, each tagged with an evidence level.
        runtime_compatibility: Always ``"unknown"``: metadata cannot prove runtime behaviour.
    """

    requested: tuple[Change, ...]
    baseline_requirements: tuple[str, ...]
    candidate_requirements: tuple[str, ...]
    resolvable: bool
    changes: tuple[PackageChange, ...] = ()
    new_conflicts: tuple[Finding, ...] = ()
    resolved_conflicts: tuple[Finding, ...] = ()
    affected_packages: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    conflict_message: str = ""
    runtime_compatibility: str = "unknown"

    @property
    def conflicts(self) -> tuple[Finding, ...]:
        """Conflicts the change would introduce (confirmed by metadata)."""
        return self.new_conflicts

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation (schema ``isora.impact/1``)."""
        return {
            "schema": schema_id("impact"),
            "requested": [{"kind": c.kind, "value": c.value} for c in self.requested],
            "baseline_requirements": list(self.baseline_requirements),
            "candidate_requirements": list(self.candidate_requirements),
            "resolvable": self.resolvable,
            "changes": [c.to_dict() for c in self.changes],
            "new_conflicts": [f.to_dict() for f in self.new_conflicts],
            "resolved_conflicts": [f.to_dict() for f in self.resolved_conflicts],
            "affected_packages": list(self.affected_packages),
            "findings": [f.to_dict() for f in self.findings],
            "conflict_message": self.conflict_message,
            "runtime_compatibility": self.runtime_compatibility,
        }

    def render(self) -> str:
        """Human-readable summary."""
        lines = []
        if not self.resolvable:
            lines.append("NOT RESOLVABLE (metadata conflict): " + self.conflict_message)
        for c in self.changes:
            arrow = f"{c.before or '-'} -> {c.after or '-'}"
            lines.append(f"  {c.status:<10} {c.name} {arrow}{'  (direct)' if c.direct else ''}")
        if self.changes and not self.new_conflicts:
            lines.append("No new metadata conflicts.")
        for f in self.findings:
            if f.kind == "conflict" and not self.resolvable:
                continue
            lines.append(
                f"  {f.message}" if f.kind == "evidence" else f"  [{f.level}] {f.kind}: {f.message}"
            )
        if self.affected_packages:
            lines.append("Affected packages: " + ", ".join(self.affected_packages))
        lines.append("Runtime compatibility: unknown (run `isora verify` to test)")
        return "\n".join(lines)


def _apply(declared: Sequence[str], changes: Sequence[Change]) -> list[str]:
    out = list(declared)
    for ch in changes:
        if ch.kind == "python":
            continue
        name = normalize_name(parse_requirement(ch.value).name) if ch.kind == "set" else ch.value
        present = any(normalize_name(parse_requirement(r).name) == name for r in out)
        if ch.kind == "remove" and not present:
            raise IsoraError(f"{name} is not a declared dependency; nothing to remove")
        out = [r for r in out if normalize_name(parse_requirement(r).name) != name]
        if ch.kind == "set":
            out.append(ch.value)
    return sorted(out)


def _status(a: str, b: str) -> str:
    try:
        return "upgraded" if Version(b) > Version(a) else "downgraded"
    except InvalidVersion:
        return "upgraded" if b > a else "downgraded"


def analyze_impact(
    resolver: Resolver,
    declared: Sequence[str],
    changes: Sequence[Change],
    *,
    baseline: Resolution | None = None,
    python_version: str | None = None,
) -> ImpactReport:
    """Predict the effect of ``changes`` on ``declared``.

    Args:
        resolver: Resolution backend.
        declared: Current direct requirements.
        changes: Proposed changes.
        baseline: Pre-computed baseline resolution of ``declared`` (resolved if omitted).
        python_version: Target Python for ``python:`` changes and Requires-Python checks.

    Raises:
        IsoraError: A removal names something that is not declared.
    """
    declared = sorted(canonical_requirement(r) for r in declared)
    candidate = _apply(declared, changes)
    target_py = next((c.value for c in changes if c.kind == "python"), None)
    base_broken = ""
    if baseline is None and declared:
        try:
            baseline = resolver.resolve(declared)
        except ResolutionImpossible as exc:
            expl = explain_conflict(resolver, declared)
            base_broken = expl.message if expl else str(exc)
    base_findings = set(check_resolution(baseline)) if baseline else set()
    if base_broken:
        base_findings.add(Finding("conflict", "", base_broken))
    base_pins = {p.name: p.version for p in baseline.packages} if baseline else {}
    try:
        after = resolver.resolve(candidate) if candidate else Resolution((), ())
    except ResolutionImpossible as exc:
        expl = explain_conflict(resolver, candidate)
        msg = expl.message if expl else str(exc)
        found = [Finding("conflict", "", msg)]
        if expl:
            found += [Finding("evidence", "", e, "metadata-conflict") for e in expl.evidence]
        return ImpactReport(
            tuple(changes),
            tuple(declared),
            tuple(candidate),
            False,
            new_conflicts=tuple(found[:1]),
            findings=tuple(found),
            conflict_message=msg,
        )
    except ResolutionError:
        raise
    new_pins = {p.name: p.version for p in after.packages}
    roots = {normalize_name(parse_requirement(r).name) for r in candidate}
    pkg_changes = []
    for n in sorted(set(base_pins) | set(new_pins)) if not base_broken else []:
        a, b = base_pins.get(n), new_pins.get(n)
        if a == b:
            continue
        status = "added" if a is None else "removed" if b is None else _status(a, b)
        pkg_changes.append(
            PackageChange(n, status, a, b, n in roots or n in {c.value for c in changes})
        )
    graph = DependencyGraph.from_resolution(after)
    affected = set()
    for c in pkg_changes:
        if c.after is not None:
            affected.add(c.name)
            affected.update(graph.reverse_dependencies(c.name))
    after_findings = set(check_resolution(after, target_py))
    findings: list[Finding] = []
    for c in pkg_changes:
        if c.status in ("upgraded", "downgraded") and c.before and c.after:
            try:
                crossing = Version(c.before).major != Version(c.after).major
            except InvalidVersion:
                crossing = False
            deps = graph.reverse_dependencies(c.name, transitive=False)
            if crossing and deps:
                findings.append(
                    Finding(
                        "api-risk",
                        c.name,
                        f"major version change {c.before} -> {c.after}; used by {', '.join(deps)}. "
                        "Metadata cannot show whether they rely on removed APIs.",
                        "inferred",
                    )
                )
    if target_py:
        findings.append(
            Finding(
                "python",
                "",
                f"Python {target_py} checked against Requires-Python metadata of the current "
                "pins only; the set was not re-resolved for that interpreter",
                "inferred",
            )
        )
    if base_broken:
        findings.append(
            Finding(
                "baseline",
                "",
                "the current requirements do not resolve, so package-level changes cannot be "
                "computed; the candidate set resolves to: "
                + ", ".join(sorted(f"{n}=={v}" for n, v in new_pins.items())),
                "inferred",
            )
        )
    new_c = sorted(after_findings - base_findings)
    gone = sorted(base_findings - after_findings)
    findings += new_c
    return ImpactReport(
        tuple(changes),
        tuple(declared),
        tuple(candidate),
        True,
        tuple(pkg_changes),
        tuple(new_c),
        tuple(gone),
        tuple(sorted(affected)),
        tuple(sorted(findings)),
    )

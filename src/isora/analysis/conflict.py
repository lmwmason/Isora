"""Minimal conflicting cores and their explanations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..exceptions import ResolutionError, ResolutionImpossible
from ..resolver.base import Resolver

__all__ = ["ConflictExplanation", "explain_conflict", "minimal_core"]


@dataclass(frozen=True)
class ConflictExplanation:
    """Why ``roots`` cannot be resolved together.

    Attributes:
        core: A minimal set of roots that is still unresolvable (removing any
            one of them makes the rest resolvable). One of possibly several.
        higher_order: ``True`` if every proper pair of ``core`` resolves.
        evidence: Chains showing which pinned versions the other roots reject.
        message: Short summary.
    """

    core: tuple[str, ...]
    higher_order: bool
    evidence: tuple[str, ...]
    message: str


def _conflicts(resolver: Resolver, roots: Sequence[str]) -> bool:
    try:
        resolver.resolve(list(roots))
    except ResolutionImpossible:
        return True
    return False


def minimal_core(resolver: Resolver, roots: Sequence[str]) -> list[str]:
    """Deletion-based minimal unresolvable subset of ``roots`` (deterministic).

    Raises:
        ResolutionError: Environmental failures other than conflicts propagate.
    """
    core = sorted(roots)
    for r in sorted(roots):
        rest = [x for x in core if x != r]
        if rest and _conflicts(resolver, rest):
            core = rest
    return core


def explain_conflict(resolver: Resolver, roots: Sequence[str]) -> ConflictExplanation | None:
    """Explain a conflict among ``roots``; ``None`` when they resolve."""
    if not _conflicts(resolver, roots):
        return None
    core = minimal_core(resolver, roots)
    higher = len(core) > 2 and all(
        not _conflicts(resolver, [a, b]) for i, a in enumerate(core) for b in core[i + 1 :]
    )
    evidence = clash_lines(resolver, core) if len(core) > 1 else []
    if len(core) == 1:
        msg = f"{core[0]} conflicts with itself (its own dependencies are unsatisfiable)"
    elif higher:
        msg = (
            f"higher-order conflict: {', '.join(core)} cannot be installed together "
            "although every pair of them can"
        )
    else:
        msg = f"{', '.join(core)} cannot be installed together"
    return ConflictExplanation(tuple(core), higher, tuple(evidence), msg)


def clash_lines(resolver: Resolver, core: Sequence[str]) -> list[str]:
    """Causal chains for the packages that no version can satisfy for all of ``core``.

    Each member of ``core`` is resolved on its own; every requirement any of
    them places on a package is collected together with its provenance chain.
    A package is reported when no known version satisfies all those
    requirements at once (known versions: the resolver's index listing if it
    has one, otherwise the pins chosen for the members).
    """
    from packaging.specifiers import SpecifierSet

    from ..graph.model import ROOT, DependencyGraph

    by_pkg: dict[str, list[tuple[str, str, str]]] = {}
    pins: dict[str, set[str]] = {}
    for member in core:
        try:
            res = resolver.resolve([member])
        except ResolutionError:
            continue
        graph = DependencyGraph.from_resolution(res)
        for p in res.packages:
            pins.setdefault(p.name, set()).add(p.version)
        for edge in graph.edges:
            if edge.specifier:
                chain = " -> ".join(graph.provenance(edge.child)) or ROOT
                by_pkg.setdefault(edge.child, []).append((member, edge.specifier, chain))
    lines: list[str] = []
    lister = getattr(resolver, "versions", None)
    for pkg in sorted(by_pkg):
        items = by_pkg[pkg]
        if len({m for m, _, _ in items}) < 2:
            continue
        known: list[str] = []
        if callable(lister):
            try:
                known = list(lister(pkg))
            except (ResolutionError, AttributeError):
                known = []
        known = known or sorted(pins.get(pkg, ()))
        specs = [SpecifierSet(spec) for _, spec, _ in items]
        if any(all(s.contains(v, prereleases=True) for s in specs) for v in known):
            continue
        lines.append(f"{pkg}: no version satisfies all of")
        seen: set[tuple[str, str]] = set()
        for member, spec, chain in items:
            if (member, spec) in seen:
                continue
            seen.add((member, spec))
            lines.append(f"    {spec:<10} {chain}")
        if known:
            lines.append(f"    (versions considered: {', '.join(known)})")
    return lines

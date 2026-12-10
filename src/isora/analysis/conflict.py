"""Minimal conflicting cores and their explanations."""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass

from ..exceptions import (
    NoMatchingDistribution,
    PythonIncompatible,
    ResolutionError,
    ResolutionImpossible,
)
from ..resolver.base import Resolution, Resolver
from ..resolver.cache import CachedResolver

__all__ = ["ConflictExplanation", "explain_conflict", "minimal_core"]


@dataclass(frozen=True)
class ConflictExplanation:
    """Why ``roots`` cannot be resolved together.

    Attributes:
        core: An unresolvable set of roots that is *inclusion-minimal*: removing any
            one member makes the rest resolvable.
        minimum: ``True`` only if a bounded exhaustive search proved no smaller
            (fewer roots) unresolvable subset exists, i.e. ``core`` also has minimum
            cardinality. ``False`` means the search budget ran out; a smaller core
            may exist.
        higher_order: ``True`` if every proper pair of ``core`` resolves.
        evidence: Chains showing which requirements clash.
        message: Short summary.
    """

    core: tuple[str, ...]
    higher_order: bool
    evidence: tuple[str, ...]
    message: str
    minimum: bool = False


class _Probe:
    """Counts resolver calls; definitive failures count as 'unsatisfiable'."""

    def __init__(self, resolver: Resolver) -> None:
        self.resolver = resolver
        self.calls = 0
        self.memo: dict[tuple[str, ...], bool] = {}
        self.prefetched: dict[tuple[str, ...], Resolution | ResolutionError] = {}

    def prefetch(self, sets: Sequence[Sequence[str]], limit: int = 4) -> None:
        if not (isinstance(self.resolver, CachedResolver) and self.resolver.batches_local_pip):
            return
        keys = dict.fromkeys(tuple(sorted(reqs)) for reqs in sets)
        pending = [key for key in keys if key not in self.memo and key not in self.prefetched][
            :limit
        ]
        if len(pending) > 1:
            self.prefetched.update(
                zip(pending, self.resolver.resolve_local_batch(pending), strict=True)
            )

    def unsat(self, roots: Sequence[str]) -> bool:
        key = tuple(sorted(roots))
        if key not in self.memo:
            self.calls += 1
            try:
                prefetched = self.prefetched.get(key)
                if isinstance(prefetched, ResolutionError):
                    raise prefetched
                if prefetched is None:
                    self.resolver.resolve(list(key))
                self.memo[key] = False
            except _DEFINITIVE:
                self.memo[key] = True
        return self.memo[key]


_DEFINITIVE = (ResolutionImpossible, NoMatchingDistribution, PythonIncompatible)


def _conflicts(resolver: Resolver, roots: Sequence[str]) -> bool:
    return _Probe(resolver).unsat(roots)


def _deletion_core(probe: _Probe, roots: Sequence[str]) -> list[str]:
    core = sorted(roots)
    unique = len(set(core)) == len(core)
    if 2 <= len(core) <= 4 and unique:
        probe.prefetch([[req for req in core if req != root] for root in core])
    if len(core) < 8 or not unique:
        for root in sorted(roots):
            rest = [req for req in core if req != root]
            if rest and probe.unsat(rest):
                core = rest
        return core

    start, width = 0, 1
    while start < len(core):
        end = min(start + width, len(core))
        rest = core[:start] + core[end:]
        if rest and probe.unsat(rest):
            # An unsatisfiable remainder also witnesses the intermediate
            # deletions, so the whole block can be treated as removed in order.
            core = rest
            width *= 2
        elif width > 1:
            width //= 2
        else:
            start += 1
    return core


def minimal_core(resolver: Resolver, roots: Sequence[str]) -> list[str]:
    """Inclusion-minimal unresolvable subset of ``roots`` (deterministic deletion filter).

    Inclusion-minimal is weaker than minimum-cardinality: a smaller disjoint core
    may exist. See :func:`explain_conflict` for the bounded search that checks.

    Raises:
        ResolutionError: Environmental failures (network, pip) propagate.
    """
    return _deletion_core(_Probe(resolver), roots)


def explain_conflict(
    resolver: Resolver, roots: Sequence[str], *, max_calls: int = 60
) -> ConflictExplanation | None:
    """Explain a conflict among ``roots``; ``None`` when they resolve.

    Computes an inclusion-minimal core, then searches subsets of increasing size
    (up to ``max_calls`` resolver calls) for a core with fewer roots.
    """
    probe = _Probe(resolver)
    if not probe.unsat(roots):
        return None
    core = _deletion_core(probe, roots)
    minimum = True
    if len(core) > 1:
        found: list[str] | None = None
        pool = sorted(roots)
        if 2 <= len(pool) <= 4:
            probe.prefetch([(r,) for r in pool], limit=max(0, max_calls - probe.calls))
        for k in range(1, len(core)):
            for sub in itertools.combinations(pool, k):
                if tuple(sorted(sub)) not in probe.memo and probe.calls >= max_calls:
                    minimum = False
                    break
                if probe.unsat(sub):
                    found = sorted(sub)
                    break
            if found or not minimum:
                break
        if found:
            core = found
    higher = len(core) > 2 and all(
        not probe.unsat([a, b]) for i, a in enumerate(core) for b in core[i + 1 :]
    )
    evidence = clash_lines(resolver, core) if len(core) > 1 else []
    if len(core) == 1:
        msg = f"{core[0]} cannot be satisfied on its own (no consistent set of versions exists)"
    elif higher:
        msg = (
            f"higher-order conflict: {', '.join(core)} cannot be installed together "
            "although every pair of them can"
        )
    else:
        msg = f"{', '.join(core)} cannot be installed together"
    return ConflictExplanation(tuple(core), higher, tuple(evidence), msg, minimum)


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

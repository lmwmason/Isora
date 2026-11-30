"""Minimal conflicting cores and their explanations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..exceptions import ResolutionError, ResolutionImpossible
from ..graph.explain import find_evidence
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
    evidence: list[str] = []
    if len(core) == 2:
        try:
            ra, rb = resolver.resolve([core[0]]), resolver.resolve([core[1]])
            evidence = [e.describe() for e in find_evidence(ra, rb, core[0], core[1])][:6]
        except ResolutionError:
            pass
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

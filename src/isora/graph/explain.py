"""Explain why two resolutions cannot share one environment."""

from __future__ import annotations

from dataclasses import dataclass

from packaging.specifiers import SpecifierSet

from ..resolver.base import Resolution
from .model import ROOT, DependencyGraph

__all__ = ["ConflictEvidence", "find_evidence"]


@dataclass(frozen=True)
class ConflictEvidence:
    """One package whose version in one resolution is rejected by the other.

    ``chain`` explains how the rejecting requirement was reached.
    """

    package: str
    pinned_in: str
    pinned_version: str
    rejected_by: str
    requirer: str
    specifier: str
    chain: tuple[str, ...]

    def describe(self) -> str:
        """One-paragraph human-readable explanation."""
        who = "a root requirement" if self.requirer == ROOT else self.requirer
        text = (
            f"{self.package}=={self.pinned_version} (chosen for {self.pinned_in}) violates "
            f"{self.package}{self.specifier} required by {who} in {self.rejected_by}"
        )
        if self.chain:
            text += " [" + " -> ".join(self.chain) + "]"
        return text


def find_evidence(
    a: Resolution, b: Resolution, label_a: str, label_b: str
) -> list[ConflictEvidence]:
    """Find packages pinned in one resolution that the other resolution's requirements reject.

    This is evidence derived from the two stand-alone resolutions, not a proof
    of minimality; the proof is the resolver rejecting the combined set.
    """
    out: list[ConflictEvidence] = []
    for pinned, other, pl, ol in ((a, b, label_a, label_b), (b, a, label_b, label_a)):
        graph = DependencyGraph.from_resolution(other)
        for pkg in pinned.packages:
            for edge in graph.edges:
                if edge.child != pkg.name or not edge.specifier:
                    continue
                if SpecifierSet(edge.specifier).contains(pkg.version, prereleases=True):
                    continue
                out.append(
                    ConflictEvidence(
                        package=pkg.name,
                        pinned_in=pl,
                        pinned_version=pkg.version,
                        rejected_by=ol,
                        requirer=edge.parent,
                        specifier=edge.specifier,
                        chain=tuple(graph.provenance(edge.child)),
                    )
                )
    return sorted(out, key=lambda e: (e.package, e.pinned_in, e.requirer, e.specifier))

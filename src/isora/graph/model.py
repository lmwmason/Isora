"""Explicit dependency graph built from a resolution."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from packaging.specifiers import SpecifierSet

from ..metadata import normalize_name, parse_requirement
from ..resolver.base import Resolution

__all__ = ["ConflictRelation", "DependencyGraph", "Edge", "Node"]

ROOT = "<root>"


@dataclass(frozen=True, order=True)
class Node:
    """A pinned package."""

    name: str
    version: str


@dataclass(frozen=True, order=True)
class Edge:
    """A requirement from ``parent`` (or ``<root>``) on ``child``."""

    parent: str
    child: str
    specifier: str
    marker: str | None = None
    extras: tuple[str, ...] = ()


@dataclass(frozen=True, order=True)
class ConflictRelation:
    """An edge whose specifier excludes the version pinned for its child."""

    child: str
    pinned: str
    edge: Edge


class DependencyGraph:
    """Pinned packages, requirement edges and root requirements.

    Construction is deterministic: nodes and edges are always stored sorted.
    """

    def __init__(self, nodes: Iterable[Node], edges: Iterable[Edge], roots: Iterable[str]) -> None:
        self.nodes: dict[str, Node] = {n.name: n for n in sorted(nodes)}
        self.edges: tuple[Edge, ...] = tuple(sorted(set(edges)))
        self.roots: tuple[str, ...] = tuple(sorted(set(roots)))
        out: dict[str, list[Edge]] = {}
        inc: dict[str, list[Edge]] = {}
        for e in self.edges:
            out.setdefault(e.parent, []).append(e)
            inc.setdefault(e.child, []).append(e)
        self._out, self._in = out, inc  # adjacency indexes: queries are O(degree), not O(edges)

    @classmethod
    def from_resolution(cls, res: Resolution) -> DependencyGraph:
        """Build the graph of ``res``, evaluating markers against its environment."""
        nodes = [Node(p.name, p.version) for p in res.packages]
        names = {n.name for n in nodes}
        edges: list[Edge] = []
        for text in res.requirements:
            req = parse_requirement(text)
            edges.append(_edge(ROOT, req))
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
                    if normalize_name(req.name) in names:
                        edges.append(_edge(pkg.name, req))
        return cls(nodes, edges, res.requirements)

    def dependencies_of(self, name: str) -> list[str]:
        """Direct dependencies of ``name`` (sorted)."""
        key = normalize_name(name)
        return sorted({e.child for e in self._out.get(key, ())})

    def dependents_of(self, name: str) -> list[str]:
        """Packages (or ``<root>``) that directly require ``name``."""
        key = normalize_name(name)
        return sorted({e.parent for e in self._in.get(key, ())})

    def transitive(self, name: str) -> list[str]:
        """All packages reachable from ``name`` (excluding itself), sorted."""
        seen: set[str] = set()
        queue = deque([normalize_name(name)])
        while queue:
            for child in self.dependencies_of(queue.popleft()):
                if child not in seen:
                    seen.add(child)
                    queue.append(child)
        return sorted(seen)

    def reverse_dependencies(self, name: str, *, transitive: bool = True) -> list[str]:
        """Packages that depend on ``name`` (all of them by default), sorted, excluding roots."""
        seen: set[str] = set()
        queue = deque([normalize_name(name)])
        while queue:
            for parent in self.dependents_of(queue.popleft()):
                if parent != ROOT and parent not in seen:
                    seen.add(parent)
                    if transitive:
                        queue.append(parent)
        return sorted(seen)

    def cycles(self) -> list[list[str]]:
        """Dependency cycles, each as a sorted list of package names (strongly connected sets)."""
        return find_cycles({name: self.dependencies_of(name) for name in self.nodes})

    def explain(self, name: str) -> str:
        """Why ``name`` is present: version, provenance, requirers and dependencies."""
        key = normalize_name(name)
        node = self.nodes.get(key)
        if node is None:
            return f"{key} is not in the dependency graph"
        lines = [f"{key}=={node.version}"]
        chain = self.provenance(key)
        lines.append(
            "  reached via: " + (" -> ".join(chain) if chain else "(not reachable from a root)")
        )
        direct = list(self._in.get(key, ()))
        for e in direct:
            who = "root requirement" if e.parent == ROOT else self._label(e.parent)
            lines.append(f"  required by {who}{': ' + key + e.specifier if e.specifier else ''}")
        deps = self.dependencies_of(key)
        if deps:
            lines.append("  depends on: " + ", ".join(deps))
        return "\n".join(lines)

    def provenance(self, name: str) -> list[str]:
        """Shortest requirement chain from a root to ``name`` as readable steps."""
        target = normalize_name(name)
        prev: dict[str, Edge] = {}
        queue = deque([ROOT])
        seen = {ROOT}
        while queue:
            cur = queue.popleft()
            for edge in self._out.get(cur, ()):
                if edge.child not in seen:
                    seen.add(edge.child)
                    prev[edge.child] = edge
                    queue.append(edge.child)
        if target not in prev:
            return []
        chain: list[Edge] = []
        node = target
        while node != ROOT:
            chain.append(prev[node])
            node = prev[node].parent
        steps = []
        for e in reversed(chain):
            who = "root requirement" if e.parent == ROOT else self._label(e.parent)
            steps.append(f"{who} requires {e.child}{e.specifier or ''}")
        return steps

    def _label(self, name: str) -> str:
        node = self.nodes.get(name)
        return f"{name}=={node.version}" if node else name

    def conflicts(self) -> list[ConflictRelation]:
        """Edges whose specifier does not admit the pinned child version."""
        out = []
        for edge in self.edges:
            node = self.nodes.get(edge.child)
            if (
                node
                and edge.specifier
                and not SpecifierSet(edge.specifier).contains(node.version, prereleases=True)
            ):
                out.append(ConflictRelation(edge.child, node.version, edge))
        return sorted(out)

    def to_dict(self) -> dict[str, object]:
        """JSON-safe, deterministic representation."""
        return {
            "nodes": [{"name": n.name, "version": n.version} for n in self.nodes.values()],
            "edges": [
                {
                    "parent": e.parent,
                    "child": e.child,
                    "specifier": e.specifier,
                    "marker": e.marker,
                    "extras": list(e.extras),
                }
                for e in self.edges
            ],
            "roots": list(self.roots),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DependencyGraph:
        """Inverse of :meth:`to_dict`."""
        return cls(
            (Node(n["name"], n["version"]) for n in data["nodes"]),
            (
                Edge(e["parent"], e["child"], e["specifier"], e["marker"], tuple(e["extras"]))
                for e in data["edges"]
            ),
            data["roots"],
        )

    def to_json(self) -> str:
        """Deterministic JSON text."""
        return json.dumps(self.to_dict(), sort_keys=True, indent=2)


def find_cycles(adjacency: Mapping[str, Collection[str]]) -> list[list[str]]:
    """Find strongly connected sets using an iterative Tarjan traversal."""
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    active: set[str] = set()
    component_stack: list[str] = []
    cycles = []
    for root in adjacency:
        if root in indices:
            continue
        indices[root] = low[root] = len(indices)
        active.add(root)
        component_stack.append(root)
        frames = [(root, iter(adjacency[root]))]
        while frames:
            node, children = frames[-1]
            child = next(children, None)
            if child is not None:
                if child not in indices:
                    indices[child] = low[child] = len(indices)
                    active.add(child)
                    component_stack.append(child)
                    frames.append((child, iter(adjacency.get(child, ()))))
                elif child in active:
                    low[node] = min(low[node], indices[child])
                continue
            frames.pop()
            if frames:
                parent, _ = frames[-1]
                low[parent] = min(low[parent], low[node])
            if low[node] == indices[node]:
                component = []
                while True:
                    member = component_stack.pop()
                    active.remove(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1 or node in adjacency.get(node, ()):
                    cycles.append(sorted(component))
    return sorted(cycles)


def _edge(parent: str, req: object) -> Edge:
    from packaging.requirements import Requirement

    assert isinstance(req, Requirement)
    return Edge(
        parent=parent,
        child=normalize_name(req.name),
        specifier=",".join(sorted(str(s) for s in req.specifier)),
        marker=str(req.marker) if req.marker else None,
        extras=tuple(sorted(normalize_name(e) for e in req.extras)),
    )

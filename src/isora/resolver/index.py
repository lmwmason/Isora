"""A small in-memory resolver over a synthetic package index.

Used for tests, benchmarks and the exhaustive reference comparisons. It is
not intended to resolve against real indexes; use :class:`PipResolver` for that.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from packaging.markers import default_environment
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from ..exceptions import NoMatchingDistribution, ResolutionImpossible
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from .base import Resolution, ResolvedPackage

__all__ = ["IndexResolver", "SyntheticIndex"]

SyntheticIndex = Mapping[str, Mapping[str, Sequence[str]]]


@dataclass
class _State:
    pins: dict[str, str] = field(default_factory=dict)
    constraints: dict[str, list[tuple[SpecifierSet, str]]] = field(default_factory=dict)
    extras: dict[str, set[str]] = field(default_factory=dict)
    expanded: dict[str, set[str]] = field(default_factory=dict)

    def copy(self) -> _State:
        return _State(
            dict(self.pins),
            {k: list(v) for k, v in self.constraints.items()},
            {k: set(v) for k, v in self.extras.items()},
            {k: set(v) for k, v in self.expanded.items()},
        )


class IndexResolver:
    """Deterministic backtracking resolver (highest compatible version first).

    Args:
        index: ``{name: {version: [requires_dist, ...]}}``.
        environment: Marker environment; defaults to the running interpreter.
    """

    def __init__(
        self,
        index: SyntheticIndex,
        environment: Mapping[str, str] | None = None,
        constraints: Sequence[str] = (),
    ) -> None:
        self._constraints: dict[str, SpecifierSet] = {}
        for text in constraints:
            c = parse_requirement(text)
            key = normalize_name(c.name)
            self._constraints[key] = self._constraints.get(key, SpecifierSet()) & c.specifier
        self._index = {
            normalize_name(n): {v: tuple(r) for v, r in vs.items()} for n, vs in index.items()
        }
        self._env: dict[str, str] = {
            k: str(v) for k, v in (environment or default_environment()).items()
        }
        self.calls = 0

    def versions(self, name: str) -> list[str]:
        """Available versions of ``name``, newest first."""
        return sorted(self._index.get(normalize_name(name), {}), key=Version, reverse=True)

    def _candidates(self, name: str, state: _State) -> list[str]:
        specs = [s for s, _ in state.constraints.get(name, [])]
        if name in self._constraints:
            specs.append(self._constraints[name])
        versions = self._index.get(name, {})
        ok = [v for v in versions if all(s.contains(v, prereleases=None) for s in specs)]
        return sorted(ok, key=Version, reverse=True)

    def _add(self, state: _State, req_text: str, parent: str) -> bool:
        req = parse_requirement(req_text)
        name = normalize_name(req.name)
        state.constraints.setdefault(name, []).append((req.specifier, parent))
        state.extras.setdefault(name, set()).update(normalize_name(e) for e in req.extras)
        pinned = state.pins.get(name)
        if pinned is None:
            return True
        if not req.specifier.contains(pinned, prereleases=True):
            self._combo = True
            return False
        return self._expand(state, name)

    def _expand(self, state: _State, name: str) -> bool:
        wanted = {""} | state.extras.get(name, set())
        done = state.expanded.setdefault(name, set())
        version = state.pins[name]
        for extra in sorted(wanted - done):
            done.add(extra)
            for text in self._index[name][version]:
                req = parse_requirement(text)
                if req.marker is not None and not req.marker.evaluate(
                    {**self._env, "extra": extra}
                ):
                    continue
                if extra and not (req.marker and "extra" in str(req.marker)):
                    continue
                if not self._add(state, text, f"{name}=={version}"):
                    return False
        return True

    def _search(self, state: _State) -> _State | None:
        todo = sorted(n for n in state.constraints if n not in state.pins)
        if not todo:
            return state
        cands = {n: self._candidates(n, state) for n in todo}
        name = min(todo, key=lambda n: (len(cands[n]), n))
        if not cands[name]:
            self._failed.append(name)
            specs = state.constraints[name]
            known = self._index.get(name, {})
            alone = all(any(s.contains(v, prereleases=None) for v in known) for s, _ in specs)
            if known and alone:
                self._combo = True
            return None
        for version in cands[name]:
            nxt = state.copy()
            nxt.pins[name] = version
            if self._expand(nxt, name):
                found = self._search(nxt)
                if found is not None:
                    return found
        return None

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve ``requirements`` against the synthetic index."""
        self.calls += 1
        canon = tuple(sorted(canonical_requirement(r) for r in requirements))
        state = _State()
        self._failed: list[str] = []
        self._combo = False
        ok = True
        for text in requirements:
            req = parse_requirement(text)
            if req.marker is not None and not req.marker.evaluate({**self._env, "extra": ""}):
                continue
            ok = self._add(state, text, "<root>") and ok
        found = self._search(state) if ok else None
        if found is None:
            names = ", ".join(sorted(set(self._failed))) or "requirements"
            if self._combo:
                raise ResolutionImpossible(f"conflicting requirements for {names}", canon)
            raise NoMatchingDistribution(f"no matching distribution for {names}", canon)
        roots = {normalize_name(parse_requirement(r).name) for r in requirements}
        packages = [
            ResolvedPackage(
                name=n,
                version=v,
                requires=tuple(self._index[n][v]),
                extras=tuple(sorted(e for e in found.extras.get(n, set()) if e)),
                requested=n in roots,
            )
            for n, v in found.pins.items()
        ]
        return Resolution(canon, tuple(packages), self._env)

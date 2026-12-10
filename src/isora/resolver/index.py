"""A small in-memory resolver over a synthetic package index.

Used for tests, benchmarks and the exhaustive reference comparisons. It is
not intended to resolve against real indexes; use :class:`PipResolver` for that.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from heapq import heappop, heappush

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

from ..exceptions import NoMatchingDistribution, ResolutionError, ResolutionImpossible
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from .base import Resolution, ResolvedPackage

__all__ = ["IndexResolver", "SyntheticIndex"]

SyntheticIndex = Mapping[str, Mapping[str, Sequence[str]]]
_EMPTY_CAUSE: frozenset[str] = frozenset()


@dataclass(eq=False)
class _Domain:
    versions: list[str]


@dataclass
class _State:
    pins: dict[str, str] = field(default_factory=dict)
    pending: dict[str, _Domain] = field(default_factory=dict)
    frontier: list[tuple[int, str]] = field(default_factory=list)
    constraints: dict[str, set[SpecifierSet]] = field(default_factory=dict)
    extras: dict[str, dict[str, frozenset[str]]] = field(default_factory=dict)
    expanded: dict[str, set[str]] = field(default_factory=dict)
    causes: dict[str, frozenset[str]] = field(default_factory=dict)

    def copy(self) -> _State:
        return _State(
            dict(self.pins),
            self.pending.copy(),
            self.frontier.copy(),
            {k: v.copy() for k, v in self.constraints.items()},
            {k: v.copy() for k, v in self.extras.items()},
            {k: set(v) for k, v in self.expanded.items()},
            self.causes.copy(),
        )


@dataclass
class _Decision:
    state: _State
    name: str
    remaining: Iterator[str]
    failures: frozenset[str] = _EMPTY_CAUSE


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
        *,
        _parsed_requirements: Mapping[str, Requirement] | None = None,
        _provided_extras: Mapping[tuple[str, str], frozenset[str]] | None = None,
        _stable_versions: Mapping[str, Version] | None = None,
        _package_factory: Callable[[str, str, tuple[str, ...], bool], ResolvedPackage]
        | None = None,
    ) -> None:
        self._package_factory = _package_factory or self._make_package
        self._provided_extras = _provided_extras
        self._stable_versions = _stable_versions
        self._version_key = Version if _stable_versions is None else _stable_versions.__getitem__
        self._parsed_requirements = _parsed_requirements or {}
        self._parse_requirement = lru_cache(maxsize=1024)(parse_requirement)
        self._constraints: dict[str, SpecifierSet] = {}
        for text in constraints:
            c = self._requirement(text)
            key = normalize_name(c.name)
            self._constraints[key] = self._constraints.get(key, SpecifierSet()) & c.specifier
        self._index = {
            normalize_name(n): {v: tuple(r) for v, r in vs.items()} for n, vs in index.items()
        }
        self._env: dict[str, str] = {
            k: str(v) for k, v in (environment or default_environment()).items()
        }
        self.calls = 0
        self._conflict = _EMPTY_CAUSE
        self._public_versions = lru_cache(maxsize=128)(self._parse_public_versions)
        self._snapshot_candidates = lru_cache(maxsize=512)(self._filter_candidates)
        self._active_requirement = lru_cache(maxsize=2048)(self._evaluate_requirement)

    def _requirement(self, text: str) -> Requirement:
        parsed = self._parsed_requirements.get(text)
        return parsed if parsed is not None else self._parse_requirement(text)

    def _evaluate_requirement(self, text: str, extra: str) -> tuple[str, Requirement] | None:
        req = self._requirement(text)
        marker = req.marker
        if marker is not None and not marker.evaluate({**self._env, "extra": extra}):
            return None
        if extra and (marker is None or "extra" not in str(marker)):
            return None
        return normalize_name(req.name), req

    def versions(self, name: str) -> list[str]:
        """Available versions of ``name``, newest first."""
        releases = self._index.get(normalize_name(name), {})
        return sorted(releases, key=self._version_key, reverse=True)

    def _parse_public_versions(self, name: str) -> dict[str, Version] | None:
        try:
            versions = {text: self._version_key(text) for text in self._index.get(name, {})}
        except InvalidVersion:
            return None
        if any(v.is_prerelease or v.local is not None for v in versions.values()):
            return None
        return versions

    def _narrow(self, name: str, previous: list[str], spec: SpecifierSet) -> list[str]:
        # Inclusive PEP 440 bounds on stable public versions are ordinary
        # version comparisons. Other specifiers keep packaging's full semantics.
        if len(previous) >= 32 and spec and all(s.operator in (">=", "<=") for s in spec):
            versions = self._public_versions(name)
            if versions is not None:
                ascending = previous[::-1]
                version_key = versions.__getitem__
                start, stop = 0, len(ascending)
                for bound in spec:
                    version = Version(bound.version)
                    if bound.operator == ">=":
                        start = max(start, bisect_left(ascending, version, key=version_key))
                    else:
                        stop = min(stop, bisect_right(ascending, version, key=version_key))
                return ascending[start:stop][::-1]
        return [v for v in previous if spec.contains(v, prereleases=None)]

    def _candidates(self, name: str, spec: SpecifierSet, previous: _Domain | None) -> _Domain:
        # Domain identity represents the already-filtered prefix of constraints.
        # Keep large candidate lists scoped to a single search.
        if len(self._index.get(name, ())) <= 2048:
            return self._snapshot_candidates(name, spec, previous)
        key = name, previous, spec
        cached = self._candidate_cache.get(key)
        if cached is None:
            cached = self._candidate_cache[key] = self._filter_candidates(name, spec, previous)
        return cached

    def _filter_candidates(
        self, name: str, spec: SpecifierSet, previous: _Domain | None
    ) -> _Domain:
        if previous is None:
            constraint = self._constraints.get(name)
            releases = self._index.get(name, {})
            if self._stable_versions is not None and not spec and constraint is None:
                ordered = list(releases)
                if len(ordered) > 1:
                    ordered.sort(key=self._version_key, reverse=True)
                return _Domain(ordered)
            candidates = sorted(
                (
                    v
                    for v in releases
                    if spec.contains(v, prereleases=None)
                    and (constraint is None or constraint.contains(v, prereleases=None))
                ),
                key=self._version_key,
                reverse=True,
            )
        else:
            candidates = self._narrow(name, previous.versions, spec)
        return _Domain(candidates)

    def _add(
        self, state: _State, name: str, req: Requirement, cause: frozenset[str] = _EMPTY_CAUSE
    ) -> bool:
        if req.url:
            raise ResolutionError(f"direct URL cannot be resolved from index metadata: {req}")
        if req.extras:
            extras = state.extras.setdefault(name, {})
            for extra in req.extras:
                # The first request is sufficient to reproduce this activation.
                extras.setdefault(normalize_name(extra), cause)
        pinned = state.pins.get(name)
        if pinned is None:
            if cause:
                state.causes[name] = state.causes.get(name, _EMPTY_CAUSE) | cause
            previous = state.pending.get(name)
            if previous is None:
                state.constraints[name] = {req.specifier}
            else:
                specs = state.constraints[name]
                count = len(specs)
                specs.add(req.specifier)
                if len(specs) == count:
                    return True
            domain = self._candidates(name, req.specifier, previous)
            state.pending[name] = domain
            count = len(domain.versions)
            if previous is None or len(previous.versions) != count:
                heappush(state.frontier, (count, name))
        elif not req.specifier.contains(pinned, prereleases=True):
            self._combo = True
            self._conflict = state.causes.get(name, _EMPTY_CAUSE) | cause
            return False
        return True

    def _extras(self, state: _State, name: str) -> frozenset[str]:
        requested = state.extras.get(name)
        if not requested:
            return _EMPTY_CAUSE
        if self._provided_extras is None:
            return frozenset(requested)
        return self._provided_extras.get((name, state.pins[name]), _EMPTY_CAUSE).intersection(
            requested
        )

    def _dependencies(
        self, state: _State, name: str
    ) -> Iterator[tuple[str, Requirement, frozenset[str]]]:
        extras = self._extras(state, name)
        done = state.expanded.setdefault(name, set())
        version = state.pins[name]
        pin_cause = state.causes.get(name, _EMPTY_CAUSE)
        for extra in ("", *sorted(extras)) if extras else ("",):
            if extra in done:
                continue
            done.add(extra)
            cause = pin_cause | state.extras[name][extra] if extra else pin_cause
            for text in self._index[name][version]:
                active = self._active_requirement(text, extra)
                if active is not None:
                    child, req = active
                    yield child, req, cause

    def _expand(self, state: _State, name: str) -> bool:
        pending = [self._dependencies(state, name)]
        while pending:
            deps = pending[-1]
            dependency = next(deps, None)
            if dependency is None:
                pending.pop()
                continue
            child, req, cause = dependency
            if not self._add(state, child, req, cause):
                return False
            if child in state.pins:
                pending.append(self._dependencies(state, child))
        return True

    def _pin(self, state: _State, name: str, version: str) -> bool:
        state.pins[name] = version
        del state.pending[name]
        return self._expand(state, name)

    def _search(self, state: _State) -> _State | None:
        decisions: list[_Decision] = []
        while True:
            if not state.pending:
                return state
            # Older priorities can remain after a new constraint shrinks a list.
            while True:
                count, name = heappop(state.frontier)
                domain = state.pending.get(name)
                if domain is not None and count == len(domain.versions):
                    break
            candidates = domain.versions
            if len(candidates) == 1:
                # Only real choices need to save a state for backtracking.
                if self._pin(state, name, candidates[0]):
                    continue
            elif candidates:
                decision = _Decision(state, name, iter(candidates))
                decisions.append(decision)
                state = state.copy()
                state.causes[name] = frozenset({name})
                if self._pin(state, name, next(decision.remaining)):
                    continue
            else:
                self._failed.append(name)
                known = self._index.get(name, {})
                if known and all(
                    any(spec.contains(v, prereleases=None) for v in known)
                    for spec in state.constraints[name]
                ):
                    self._combo = True
                self._conflict = state.causes.get(name, _EMPTY_CAUSE)

            while decisions:
                decision = decisions[-1]
                conflict = self._conflict
                if decision.name not in conflict:
                    # This pin cannot change the constraints that proved failure.
                    decisions.pop()
                    continue
                decision.failures |= conflict - {decision.name}

                version = next(decision.remaining, None)
                if version is None:
                    decisions.pop()
                    # The earlier decisions also determine the candidate domain.
                    self._conflict = decision.failures | decision.state.causes.get(
                        decision.name, _EMPTY_CAUSE
                    )
                    continue
                state = decision.state.copy()
                state.causes[decision.name] = frozenset({decision.name})
                if self._pin(state, decision.name, version):
                    break
            else:
                return None

    def _make_package(
        self, name: str, version: str, extras: tuple[str, ...], requested: bool
    ) -> ResolvedPackage:
        return ResolvedPackage(
            name, version, self._index[name][version], extras=extras, requested=requested
        )

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve ``requirements`` against the synthetic index."""
        self.calls += 1
        canon = tuple(sorted(canonical_requirement(self._requirement(r)) for r in requirements))
        self._candidate_cache: dict[tuple[str, _Domain | None, SpecifierSet], _Domain] = {}
        state = _State()
        self._failed: list[str] = []
        self._combo = False
        self._conflict = _EMPTY_CAUSE
        ok = True
        roots = set()
        for text in requirements:
            active = self._active_requirement(text, "")
            if active is None:
                continue
            name, req = active
            roots.add(name)
            ok = self._add(state, name, req) and ok
        found = self._search(state) if ok else None
        if found is None:
            names = ", ".join(sorted(set(self._failed))) or "requirements"
            if self._combo:
                raise ResolutionImpossible(f"conflicting requirements for {names}", canon)
            raise NoMatchingDistribution(f"no matching distribution for {names}", canon)
        packages = tuple(
            self._package_factory(
                name, version, tuple(sorted(self._extras(found, name))), name in roots
            )
            for name, version in found.pins.items()
        )
        return Resolution(canon, packages, self._env.copy())

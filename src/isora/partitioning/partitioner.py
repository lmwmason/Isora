"""Partition root requirements into independently resolvable environments.

Formulation
-----------
Let ``R`` be the set of root requirement *units* (roots merged by ``together``
constraints). A subset ``S`` is *feasible* when the resolver finds one pin set
satisfying every root in ``S`` and no ``apart`` constraint is violated.
Feasibility is monotone: every subset of a feasible set is feasible.

A partition of ``R`` into feasible blocks is *valid*. The objective is
lexicographic: minimize the number of blocks, then the total number of pinned
packages summed over blocks (redundant installations).

Minimizing the block count is NP-hard in general (it contains graph colouring
when feasibility is pairwise). ``greedy`` is a heuristic (best of three deterministic
orderings) with no optimality guarantee; ``exact`` uses branch-and-bound over restricted-growth
partitions, so it is limited to small ``n``.

Every block is verified by a complete resolver call; pairwise tests are only
used to prune, never to accept.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Sequence

from ..analysis.conflict import clash_lines
from ..exceptions import PartitionError, ResolutionImpossible
from ..metadata import canonical_requirement, interpreter_info, normalize_name, parse_requirement
from ..resolver.base import IndexConfig, Resolution, Resolver, fingerprint
from .plan import EnvironmentSpec, Plan, Separation

__all__ = ["EXACT_LIMIT", "partition"]

EXACT_LIMIT = 16


class _Oracle:
    """Memoized, monotone feasibility checks over sets of unit indices."""

    def __init__(
        self, resolver: Resolver, units: list[tuple[str, ...]], apart: set[frozenset[int]]
    ) -> None:
        self.resolver = resolver
        self.units = units
        self.apart = apart
        self.ok: dict[frozenset[int], Resolution] = {}
        self.bad: list[frozenset[int]] = []
        self.calls = 0

    def roots(self, group: Iterable[int]) -> list[str]:
        return sorted(r for i in group for r in self.units[i])

    def resolution(self, group: frozenset[int]) -> Resolution | None:
        if group in self.ok:
            return self.ok[group]
        if any(b <= group for b in self.bad):
            return None
        if any(pair <= group for pair in self.apart):
            self.bad.append(group)
            return None
        self.calls += 1
        try:
            res = self.resolver.resolve(self.roots(group))
        except ResolutionImpossible:
            self.bad.append(group)
            return None
        self.ok[group] = res
        return res

    def feasible(self, group: frozenset[int]) -> bool:
        return self.resolution(group) is not None

    def cost(self, group: frozenset[int]) -> int:
        res = self.resolution(group)
        assert res is not None
        return len(res.packages)


def _greedy(oracle: _Oracle, order: list[int]) -> list[frozenset[int]]:
    groups: list[frozenset[int]] = []
    for u in order:
        best: tuple[int, int] | None = None
        for gi, g in enumerate(groups):
            if oracle.feasible(g | {u}):
                delta = oracle.cost(g | {u}) - oracle.cost(g)
                if best is None or delta < best[0]:
                    best = (delta, gi)
        if best is None:
            groups.append(frozenset({u}))
        else:
            groups[best[1]] = groups[best[1]] | {u}
    return _improve(oracle, groups)


def _improve(oracle: _Oracle, groups: list[frozenset[int]]) -> list[frozenset[int]]:
    """Merge whole groups, then try to dissolve small groups into the others."""
    changed = True
    while changed:
        changed = False
        for i, j in itertools.combinations(range(len(groups)), 2):
            if oracle.feasible(groups[i] | groups[j]):
                groups[i] = groups[i] | groups[j]
                del groups[j]
                changed = True
                break
        if changed:
            continue
        for gi in sorted(range(len(groups)), key=lambda k: (len(groups[k]), sorted(groups[k]))):
            targets = [k for k in range(len(groups)) if k != gi]
            placed: dict[int, int] = {}
            trial = {k: groups[k] for k in targets}
            for u in sorted(groups[gi]):
                for k in targets:
                    if oracle.feasible(trial[k] | {u}):
                        trial[k] = trial[k] | {u}
                        placed[u] = k
                        break
                else:
                    break
            if len(placed) == len(groups[gi]):
                groups = [trial[k] for k in targets]
                changed = True
                break
    return groups


def _exact(oracle: _Oracle, order: list[int]) -> list[frozenset[int]]:
    best = [frozenset({unit}) for unit in order]
    best_key = len(best), sum(oracle.cost(group) for group in best)
    groups: list[frozenset[int]] = []

    def search(k: int) -> None:
        nonlocal best, best_key
        if k == len(order):
            key = len(groups), sum(oracle.cost(group) for group in groups)
            if key < best_key:
                best, best_key = groups.copy(), key
            return
        unit = order[k]
        for i, group in enumerate(groups):
            extended = group | {unit}
            if oracle.feasible(extended):
                groups[i] = extended
                search(k + 1)
                groups[i] = group
        if len(groups) < best_key[0]:
            groups.append(frozenset({unit}))
            search(k + 1)
            groups.pop()

    search(0)
    return best


def _core(oracle: _Oracle, group: frozenset[int]) -> frozenset[int]:
    """Deletion-based minimal infeasible subset of an infeasible ``group``."""
    core = set(group)
    for u in sorted(group):
        if oracle.feasible(frozenset(core - {u})):
            continue
        core.discard(u)
    return frozenset(core)


def _separations(
    oracle: _Oracle, groups: list[frozenset[int]], names: list[str], explain: bool
) -> tuple[Separation, ...]:
    out = []
    for (i, a), (j, b) in itertools.combinations(enumerate(groups), 2):
        union = a | b
        if oracle.feasible(union):
            out.append(Separation(names[i], names[j], (), False, (), "kept apart (heuristic)"))
            continue
        core = _core(oracle, union) if explain else union
        flat = tuple(oracle.roots(core))
        pairs_ok = len(core) > 2 and all(
            oracle.feasible(frozenset(p)) for p in itertools.combinations(core, 2)
        )
        if any(p <= core for p in oracle.apart) and not explain:
            msg = "user constraint"
        else:
            msg = (
                f"higher-order conflict: {', '.join(flat)} cannot be installed together "
                "although every pair of them can"
                if pairs_ok
                else f"{', '.join(flat)} cannot be installed together"
            )
        evidence = clash_lines(oracle.resolver, flat) if explain and len(core) > 1 else []
        if any(p <= core for p in oracle.apart) and core and len(core) == 2:
            for p in oracle.apart:
                if p <= core:
                    msg = f"user constraint keeps {', '.join(flat)} apart"
        out.append(Separation(names[i], names[j], flat, pairs_ok, tuple(evidence), msg))
    return tuple(out)


def _match(token: str, root: str) -> bool:
    try:
        return canonical_requirement(token) == root or normalize_name(token) == normalize_name(
            parse_requirement(root).name
        )
    except ValueError:
        return False


def partition(
    requirements: Sequence[str],
    resolver: Resolver | None = None,
    *,
    strategy: str = "greedy",
    together: Sequence[Sequence[str]] = (),
    apart: Sequence[Sequence[str]] = (),
    explain: bool = True,
    restarts: int = 3,
    index: IndexConfig | None = None,
    python: str | None = None,
) -> Plan:
    """Partition ``requirements`` into the fewest practical consistent environments.

    One environment is returned whenever the whole set resolves together.

    Args:
        requirements: Root PEP 508 requirements.
        resolver: Resolution backend (default: :class:`~isora.resolver.PipResolver`).
        strategy: ``"greedy"`` (heuristic) or ``"exact"`` (optimal, small inputs only).
        together: Groups of requirements (or names) that must share an environment.
        apart: Groups whose members must never share an environment.
        explain: Compute minimal conflicting cores and evidence for every separation.
        restarts: Greedy only: number of deterministic orderings tried (1-3); best result wins.
        index: Package index configuration (used when ``resolver`` is not given).
        python: Target interpreter executable (default: the running one).

    Raises:
        PartitionError: Invalid constraints, or ``exact`` requested for too many roots.
        ResolutionError: A requirement (or a ``together`` group) cannot be resolved at all.
    """
    from ..resolver.pip import PipResolver

    if strategy not in ("greedy", "exact"):
        raise PartitionError(f"unknown strategy {strategy!r}; use 'greedy' or 'exact'")
    index = index or IndexConfig()
    resolver = resolver or PipResolver(index, python=python)
    roots = sorted({canonical_requirement(r) for r in requirements})
    if not roots:
        raise PartitionError("no requirements given")

    parent = {r: r for r in roots}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for group in together:
        members = [r for tok in group for r in roots if _match(tok, r)]
        if len(members) < len(group):
            raise PartitionError(f"'together' group {list(group)} names unknown requirements")
        for m in members[1:]:
            parent[find(m)] = find(members[0])
    clusters: dict[str, list[str]] = {}
    for r in roots:
        clusters.setdefault(find(r), []).append(r)
    units = sorted((tuple(sorted(v)) for v in clusters.values()), key=lambda t: t[0])
    apart_pairs: set[frozenset[int]] = set()
    for group in apart:
        idx = sorted(
            {i for tok in group for i, u in enumerate(units) if any(_match(tok, r) for r in u)}
        )
        if len(idx) < len(group):
            raise PartitionError(
                f"'apart' group {list(group)} names unknown or merged requirements"
            )
        apart_pairs.update(frozenset(p) for p in itertools.combinations(idx, 2))
    oracle = _Oracle(resolver, units, apart_pairs)

    if strategy == "exact" and len(units) > EXACT_LIMIT:
        raise PartitionError(f"'exact' supports at most {EXACT_LIMIT} units, got {len(units)}")

    full = frozenset(range(len(units)))
    if oracle.feasible(full):
        groups = [full]
    else:
        solo = {}
        for i, unit in enumerate(units):
            res = oracle.resolution(frozenset({i}))
            if res is None:
                if len(unit) == 1:
                    raise ResolutionImpossible(
                        f"{unit[0]} cannot be satisfied on its own; partitioning cannot help", unit
                    )
                raise PartitionError(
                    f"requirements {list(unit)} cannot be installed together although they were "
                    "marked 'together'"
                )
            solo[i] = res
        order = sorted(range(len(units)), key=lambda i: (-len(solo[i].packages), units[i]))

        if strategy == "exact":
            groups = _exact(oracle, order)
        else:
            orders = [order, order[::-1], sorted(order, key=lambda i: units[i])][: max(1, restarts)]
            candidates = [_greedy(oracle, list(o)) for o in dict.fromkeys(map(tuple, orders))]
            groups = min(candidates, key=lambda gs: (len(gs), sum(oracle.cost(g) for g in gs)))
    groups.sort(key=lambda g: min(oracle.roots(g)))

    info = interpreter_info(python)
    names = [f"env{i + 1}" for i in range(len(groups))]
    envs = []
    for name, g in zip(names, groups, strict=True):
        res = oracle.resolution(g)
        if res is None:
            raise PartitionError("internal error: unverified group")
        fp = fingerprint(res, f"{info.implementation}-{info.short_version}", info.platform_tag)
        envs.append(EnvironmentSpec(name, tuple(oracle.roots(g)), res, fp))
    covered = sorted(r for e in envs for r in e.roots)
    if covered != roots:
        raise PartitionError("internal error: partition does not cover the requirements")
    seps = _separations(oracle, groups, names, explain) if len(groups) > 1 else ()
    return Plan(
        tuple(roots),
        tuple(envs),
        strategy,
        strategy == "exact",
        seps,
        index,
        f"{info.implementation}-{info.version}",
        info.platform_tag,
        python,
    )

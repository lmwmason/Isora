"""Independent brute-force reference solvers. Deliberately share no code with isora's solvers."""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence

from packaging.requirements import Requirement
from packaging.version import Version


def _deps(index: Mapping, name: str, version: str) -> list[Requirement]:
    return [Requirement(r) for r in index[name][version]]


def satisfiable(index: Mapping[str, Mapping[str, Sequence[str]]], roots: Sequence[str]) -> bool:
    """Exists an assignment (version or absent per package) meeting roots and all pinned deps?

    Markers and extras are not supported (use indexes without them).
    """
    names = sorted(index)
    reqs = [Requirement(r) for r in roots]
    options = [[None, *sorted(index[n], key=Version)] for n in names]
    for combo in itertools.product(*options):
        pins = dict(zip(names, combo, strict=True))
        if any(
            pins.get(r.name) is None or not r.specifier.contains(pins[r.name], prereleases=True)
            for r in reqs
        ):
            continue
        ok = True
        for n, v in pins.items():
            if v is None:
                continue
            for d in _deps(index, n, v):
                if pins.get(d.name) is None or not d.specifier.contains(
                    pins[d.name], prereleases=True
                ):
                    ok = False
                    break
            if not ok:
                break
        if ok:
            return True
    return False


def set_partitions(items: Sequence[int]):
    """All set partitions of ``items`` (as lists of lists)."""
    if not items:
        yield []
        return
    first, rest = items[0], items[1:]
    for part in set_partitions(rest):
        for i in range(len(part)):
            yield [*part[:i], [first, *part[i]], *part[i + 1 :]]
        yield [[first], *part]


def min_blocks(index, roots: Sequence[str]) -> int | None:
    """Minimum number of feasible blocks, or None if some root is infeasible alone."""
    best = None
    for part in set_partitions(list(range(len(roots)))):
        if best is not None and len(part) >= best:
            continue
        if all(satisfiable(index, [roots[i] for i in block]) for block in part):
            best = len(part)
    return best


def min_core_size(index, roots: Sequence[str]) -> int | None:
    """Smallest unsatisfiable subset size (None if the whole set is satisfiable)."""
    for k in range(1, len(roots) + 1):
        for sub in itertools.combinations(roots, k):
            if not satisfiable(index, list(sub)):
                return k
    return None

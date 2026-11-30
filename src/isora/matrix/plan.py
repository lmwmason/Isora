"""Compatibility matrix planning: dimensions, reduction strategies, interpreter discovery.

Reduction strategies and what they guarantee (assuming every cell is runnable):

``full``      every combination; covers all interactions.
``pairwise``  every pair of values from two different dimensions appears in at least one
              cell (all-pairs covering array, greedy; not guaranteed minimum). Covers
              two-factor interactions, not three-factor ones.
``boundary``  one baseline cell (first value of every dimension) plus, for each dimension,
              the cells with its first and last value while the others stay at baseline.
              Covers each dimension's extremes in isolation, no interactions.
"""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..exceptions import IsoraError
from ..metadata import normalize_name, parse_requirement

__all__ = [
    "STRATEGIES",
    "Cell",
    "MatrixPlan",
    "find_interpreter",
    "parse_vary",
    "plan_matrix",
    "select_cells",
]

STRATEGIES = ("full", "pairwise", "boundary")
_BARE = re.compile(r"^[0-9][\w.!+*-]*$")


@dataclass(frozen=True)
class Cell:
    """One combination: a Python version and one value per dependency dimension."""

    python: str
    values: tuple[tuple[str, str], ...]  # (dimension, requirement)

    @property
    def label(self) -> str:
        """Short human-readable label."""
        return " ".join([f"py{self.python}", *(v for _, v in self.values)])


@dataclass
class MatrixPlan:
    """What a matrix run would do, computed without executing anything."""

    strategy: str
    full_size: int
    cells: list[Cell]
    skipped: list[tuple[Cell, str]] = field(default_factory=list)
    interpreters: dict[str, str | None] = field(default_factory=dict)

    @property
    def runnable(self) -> list[Cell]:
        """Cells that have an interpreter and are within the selection."""
        return self.cells

    def to_dict(self) -> dict[str, object]:
        """JSON-safe plan summary (planning mode output)."""
        return {
            "strategy": self.strategy,
            "full_size": self.full_size,
            "selected": len(self.cells) + len(self.skipped),
            "runnable": len(self.cells),
            "skipped": [{"cell": c.label, "reason": r} for c, r in self.skipped],
            "interpreters": self.interpreters,
            "max_environments": len(self.cells),
            "estimated_work": f"{len(self.cells)} environment(s) to create/reuse and verify",
        }


def parse_vary(text: str) -> tuple[str, list[str]]:
    """Parse ``numpy==1.26.4,2.2.0`` or ``numpy>=1,<2|numpy==2.2.0``.

    Returns ``(normalized name, requirement alternatives)``.
    """
    if "|" in text:
        reqs = [t.strip() for t in text.split("|") if t.strip()]
    else:
        toks = [t.strip() for t in text.split(",") if t.strip()]
        reqs = [toks[0]]
        for t in toks[1:]:
            if _BARE.match(t):
                reqs.append(f"{parse_requirement(toks[0]).name}=={t}")
            else:  # a specifier fragment such as "<2": keep the whole text as one requirement
                reqs = [text.strip()]
                break
    names = {normalize_name(parse_requirement(r).name) for r in reqs}
    if len(names) != 1:
        raise IsoraError(f"--vary {text!r} mixes different packages: {sorted(names)}")
    return names.pop(), reqs


def find_interpreter(version: str) -> str | None:
    """Locate an installed ``major.minor`` interpreter. Never downloads anything."""
    if f"{sys.version_info.major}.{sys.version_info.minor}" == version:
        return sys.executable
    for name in (f"python{version}", f"python{version}.exe"):
        found = shutil.which(name)
        if found:
            return found
    uv = shutil.which("uv")
    if uv:
        out = subprocess.run(
            [uv, "python", "find", version, "--no-project"], capture_output=True, text=True
        )
        path = out.stdout.strip()
        if out.returncode == 0 and path:
            return path
    return None


def _pairwise(dims: Sequence[Sequence[str]]) -> list[tuple[str, ...]]:
    """Greedy all-pairs covering array over ``dims`` (deterministic)."""
    all_rows = list(itertools.product(*dims))
    uncovered = {
        (i, a, j, b)
        for i, j in itertools.combinations(range(len(dims)), 2)
        for a in dims[i]
        for b in dims[j]
    }
    chosen: list[tuple[str, ...]] = []
    while uncovered:
        best, best_gain = None, -1
        for row in all_rows:
            gain = sum(
                (i, row[i], j, row[j]) in uncovered
                for i, j in itertools.combinations(range(len(dims)), 2)
            )
            if gain > best_gain:
                best, best_gain = row, gain
        assert best is not None
        chosen.append(best)
        for i, j in itertools.combinations(range(len(dims)), 2):
            uncovered.discard((i, best[i], j, best[j]))
    return chosen


def select_cells(
    pythons: Sequence[str], dims: Mapping[str, Sequence[str]], strategy: str
) -> tuple[int, list[Cell]]:
    """Return ``(full_size, selected cells)`` for ``strategy``."""
    if strategy not in STRATEGIES:
        raise IsoraError(f"unknown matrix strategy {strategy!r}; choose from {STRATEGIES}")
    names = list(dims)
    axes: list[Sequence[str]] = [list(pythons), *(list(dims[n]) for n in names)]
    full = 1
    for a in axes:
        full *= max(1, len(a))
    if not all(axes):
        raise IsoraError("every dimension needs at least one value (and at least one Python)")
    if strategy == "full":
        rows: list[tuple[str, ...]] = list(itertools.product(*axes))
    elif strategy == "pairwise":
        rows = _pairwise(axes) if len(axes) > 1 else [(v,) for v in axes[0]]
    else:
        base = tuple(a[0] for a in axes)
        rows = [base]
        for i, a in enumerate(axes):
            for v in dict.fromkeys([a[0], a[-1]]):
                row = (*base[:i], v, *base[i + 1 :])
                if row not in rows:
                    rows.append(row)
    cells = [Cell(r[0], tuple(zip(names, r[1:], strict=True))) for r in rows]
    return full, sorted(set(cells), key=lambda c: (c.python, c.values))


def plan_matrix(
    pythons: Sequence[str], dims: Mapping[str, Sequence[str]], strategy: str = "full"
) -> MatrixPlan:
    """Plan a matrix: select cells, resolve interpreters, mark cells without one as skipped."""
    full, cells = select_cells(pythons, dims, strategy)
    interps = {p: find_interpreter(p) for p in pythons}
    run, skipped = [], []
    for c in cells:
        if interps[c.python] is None:
            skipped.append(
                (c, f"no Python {c.python} interpreter found (Isora never downloads one)")
            )
        else:
            run.append(c)
    return MatrixPlan(strategy, full, run, skipped, interps)

"""Measure repair coverage as conflict size or minimum edit count increases."""

from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

from packaging.requirements import Requirement

from isora.analysis.conflict import explain_conflict
from isora.partitioning import partition
from isora.repair import repair_roots
from isora.resolver import CachedResolver, IndexResolver, Resolution, ResolvedPackage


def higher_order(size: int) -> tuple[dict, list[str], tuple[str, ...]]:
    """Each root excludes a unique version; all strict subsets can resolve."""
    versions = {str(i): [] for i in range(1, size + 1)}
    metadata = {"shared": versions}
    roots = []
    for i in range(1, size + 1):
        name = f"plugin-{i:02}"
        metadata[name] = {"1": [f"shared!={i}"], "2": ["shared"]}
        roots.append(f"{name}==1")
    return metadata, roots, ()


def independent(size: int) -> tuple[dict, list[str], tuple[str, ...]]:
    """Every disconnected pair requires changing one unprotected root."""
    metadata = {}
    roots = []
    protected = []
    for i in range(1, size + 1):
        shared, editable, fixed = (f"group-{i:02}-{suffix}" for suffix in ("shared", "a", "b"))
        metadata[shared] = {"1": [], "2": []}
        metadata[editable] = {"1": [f"{shared}==1"], "2": [f"{shared}==2"]}
        metadata[fixed] = {"1": [f"{shared}==2"]}
        roots.extend([f"{editable}==1", f"{fixed}==1"])
        protected.append(fixed)
    return metadata, roots, tuple(protected)


def repair_sample(
    metadata: dict, roots: list[str], protected: tuple[str, ...], limit: int, *, fast: bool = False
) -> dict:
    backend = IndexResolver(metadata)
    resolver = CachedResolver(backend)
    current = Resolution(
        (),
        tuple(ResolvedPackage(r.name, next(iter(r.specifier)).version)
              for r in map(Requirement, roots)),
        {},
    ) if fast else None  # fmt: skip
    before = time.perf_counter()
    plans = repair_roots(
        resolver, roots, protected=protected, include_partition=False, max_changes=limit,
        first_valid=fast, current=current,
    )  # fmt: skip
    seconds = time.perf_counter() - before
    calls = backend.calls
    for plan in plans:
        assert plan.resolution is not None
        assert backend.resolve(plan.requirements).pins() == plan.resolution.pins()
        assert not set(protected).intersection(change.package for change in plan.changes)
    return {
        "seconds": seconds,
        "resolver_calls": calls,
        "valid_plans": len(plans),
        "top_plan_edits": len(plans[0].changes) if plans else None,
    }


def evaluate(family: str, size: int, reps: int, include_fast: bool = False) -> dict:
    is_higher = family == "higher-order"
    metadata, roots, protected = higher_order(size) if is_higher else independent(size)
    oracle_edits, oracle_core = (1, size) if is_higher else (size, 2)
    backend = IndexResolver(metadata)
    start = time.perf_counter()
    explanation = explain_conflict(CachedResolver(backend), roots)
    diagnose_s = time.perf_counter() - start
    assert explanation is not None and len(explanation.core) == oracle_core
    assert explanation.higher_order == (oracle_core > 2)
    start = time.perf_counter()
    isolated = partition(roots, CachedResolver(backend))
    partition_s = time.perf_counter() - start
    isolated.validate(backend)
    default = [repair_sample(metadata, roots, protected, 2) for _ in range(reps)]
    expanded = [
        repair_sample(metadata, roots, protected, oracle_edits) for _ in range(reps)
    ] if 2 < oracle_edits <= 6 else []  # fmt: skip
    fast = [
        repair_sample(metadata, roots, protected, oracle_edits, fast=True) for _ in range(reps)
    ] if include_fast else []  # fmt: skip
    for row in default + expanded + fast:
        if row["top_plan_edits"] is not None:
            assert row["top_plan_edits"] >= oracle_edits
    return {
        "family": family, "size": size, "roots": len(roots), "oracle_min_edits": oracle_edits,
        "oracle_core_size": oracle_core, "reported_core_size": len(explanation.core),
        "minimum_core_certified": explanation.minimum, "higher_order": explanation.higher_order,
        "diagnose_seconds": diagnose_s, "partition_seconds": partition_s,
        "partition_envs": len(isolated.environments), "default": default, "expanded": expanded,
        **({"first_valid": fast} if include_fast else {}),
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--include-fast", action="store_true")
    args = parser.parse_args()
    if args.reps < 1:
        parser.error("--reps must be positive")
    sizes = {"higher-order": (2, 3, 4, 6, 8, 10, 12, 16), "independent": (1, 2, 3, 4, 5, 6)}
    if args.include_fast:
        sizes["independent"] += (8, 12, 16)
    data = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "repetitions": args.reps,
        "cases": [
            evaluate(family, size, args.reps, args.include_fast)
            for family, values in sizes.items()
            for size in values
        ],
    }
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

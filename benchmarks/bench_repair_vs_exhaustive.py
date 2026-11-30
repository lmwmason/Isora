"""Repair vs an exhaustive reference on small synthetic indexes (no network).

Reproduce:  python benchmarks/bench_repair_vs_exhaustive.py [--instances 300] [--seed 7]

For each conflicting instance the reference (tests/reference.py, independent brute force)
enumerates every way of changing the roots: each root is kept or pinned to any available
version. It reports the minimum number of changed roots, ``ref_min``, over all satisfiable
combinations. Isora's candidate generation is limited (single-root rewrites first, pairs only
if no single rewrite works), so we measure:

  completeness  Isora returned a constraint-change plan whenever ref_min <= 2
  optimality    Isora's top plan changes exactly ref_min roots
  validity      every returned plan re-resolves (always checked)

Instances where ref_min >= 3 test the documented limitation (not found by design).
"""

from __future__ import annotations

import argparse
import collections
import itertools
import json
import platform
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.reference import satisfiable

from isora.exceptions import ResolutionError
from isora.repair import repair_roots
from isora.resolver import IndexResolver

SPECS = ["", ">=2", "<2", "==1", "!=2", ">=3", "<3"]


def instance(rng: random.Random):
    shared = ["s0", "s1"]
    idx = {s: {str(v): [] for v in range(1, 5)} for s in shared}
    n_roots = rng.randint(2, 4)
    roots = []
    for i in range(n_roots):
        name = f"r{i}"
        idx[name] = {
            str(v): [f"{d}{rng.choice(SPECS)}" for d in rng.sample(shared, rng.choice([1, 2]))]
            for v in range(1, rng.randint(2, 4))
        }
        roots.append(name + rng.choice(["", ">=2", "==1", "<3"]))
    return idx, roots


def reference_min_changes(idx, roots) -> int | None:
    names = [r.split(">")[0].split("=")[0].split("<")[0] for r in roots]
    options = [[None, *idx[n]] for n in names]  # None = keep the user's constraint
    best = None
    for combo in itertools.product(*options):
        changed = sum(c is not None for c in combo)
        if best is not None and changed >= best:
            continue
        new = [r if c is None else f"{n}=={c}" for r, n, c in zip(roots, names, combo, strict=True)]
        if satisfiable(idx, new):
            best = changed
    return best


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--instances", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    stats = collections.Counter()
    rows = []
    for _ in range(args.instances):
        idx, roots = instance(rng)
        if satisfiable(idx, roots):
            stats["already_satisfiable"] += 1
            continue
        ref = reference_min_changes(idx, roots)
        r = IndexResolver(idx)
        try:
            plans = repair_roots(r, roots, include_partition=False, versions_per_root=10, limit=50)
        except ResolutionError:
            stats["root_unsatisfiable_alone_or_error"] += 1
            continue
        cc = [p for p in plans if p.kind == "constraint-change"]
        valid = all(satisfiable(idx, list(p.requirements)) for p in cc)
        stats["conflicting"] += 1
        stats["plans_all_valid"] += valid
        top = len(cc[0].changes) if cc else None
        row = {"roots": roots, "ref_min": ref, "isora_top": top, "n_plans": len(cc)}
        rows.append(row)
        if ref is None:
            stats["no_repair_exists"] += 1
            stats["no_repair_and_none_returned"] += not cc
        elif ref <= 2:
            stats["ref_le2"] += 1
            stats["complete_le2"] += bool(cc)
            stats["optimal_le2"] += top == ref
        else:
            stats["ref_ge3"] += 1
            stats["found_when_ge3"] += bool(cc)
    print(json.dumps(dict(stats), indent=1))
    meta = {"seed": args.seed, "instances": args.instances, "python": sys.version.split()[0],
            "platform": platform.platform(), "versions_per_root": 10}  # fmt: skip
    out = Path(__file__).parent / "results" / f"repair_vs_exhaustive_seed{args.seed}.json"
    out.write_text(json.dumps({"meta": meta, "stats": dict(stats), "rows": rows}, indent=1))


if __name__ == "__main__":
    main()

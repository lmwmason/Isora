"""Greedy (1 and 3 orderings) vs exhaustive partitioning on seeded synthetic indexes.

Reproduce:  python benchmarks/partition_vs_exact.py [--per-size 100] [--seed 1234]

Generators
  shallow  each root depends on 1-2 of 3 shared packages with random constraints
  deep     roots depend on a chain of 3 intermediate packages (conflicts propagate
           transitively), 4 shared leaves, denser constraints
Instances for sizes N in (4, 6, 8, 10); no network. Raw rows: benchmarks/results/.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import sys
import time
import tracemalloc
from pathlib import Path

from isora import __version__
from isora.partitioning import partition
from isora.resolver import IndexResolver

SPECS = ["", ">=2", "<2", "==1", "!=2", ">=3", "<3", ">=2,<4"]
SIZES = (4, 6, 8, 10)
CONFIGS = {"greedy1": ("greedy", 1), "greedy3": ("greedy", 3), "exact": ("exact", 1)}


def shallow(rng: random.Random, n: int):
    shared = ["s0", "s1", "s2"]
    idx = {s: {str(v): [] for v in range(1, 5)} for s in shared}
    for i in range(n):
        deps = rng.sample(shared, rng.choice([1, 2]))
        idx[f"p{i}"] = {"1": [f"{d}{rng.choice(SPECS)}" for d in deps]}
    return idx, [f"p{i}" for i in range(n)]


def deep(rng: random.Random, n: int):
    leaves = ["l0", "l1", "l2", "l3"]
    idx = {s: {str(v): [] for v in range(1, 5)} for s in leaves}
    for m in range(3):
        idx[f"m{m}"] = {str(v): [f"{rng.choice(leaves)}{rng.choice(SPECS)}"] for v in range(1, 4)}
    for i in range(n):
        deps = [f"m{m}{rng.choice(['', '>=2', '<3', '==1'])}" for m in rng.sample(range(3), 2)]
        deps.append(f"{rng.choice(leaves)}{rng.choice(SPECS)}")
        idx[f"p{i}"] = {"1": deps}
    return idx, [f"p{i}" for i in range(n)]


GENERATORS = {"shallow": shallow, "deep": deep}


def avg(rows, key):
    return sum(r[key] for r in rows) / len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-size", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1234)
    args = ap.parse_args()
    rows = []
    for gname, gen in GENERATORS.items():
        for n in SIZES:
            rng = random.Random(f"{args.seed}/{gname}/{n}")
            for k in range(args.per_size):
                idx, roots = gen(rng, n)
                rec = {"generator": gname, "n": n, "instance": k}
                for cname, (strat, restarts) in CONFIGS.items():
                    r = IndexResolver(idx)
                    tracemalloc.start()
                    t0 = time.perf_counter()
                    try:
                        plan = partition(roots, r, strategy=strat, restarts=restarts, explain=False)
                        rec[f"{cname}_envs"], rec[f"{cname}_packages"] = plan.objective
                    except Exception as exc:
                        rec[f"{cname}_envs"] = rec[f"{cname}_packages"] = None
                        rec[f"{cname}_error"] = type(exc).__name__
                    rec[f"{cname}_seconds"] = time.perf_counter() - t0
                    rec[f"{cname}_peak_kib"] = tracemalloc.get_traced_memory()[1] / 1024
                    tracemalloc.stop()
                    rec[f"{cname}_resolver_calls"] = r.calls
                rows.append(rec)
    meta = {
        "isora": __version__, "python": sys.version.split()[0], "platform": platform.platform(),
        "machine": platform.machine(), "seed": args.seed, "per_size": args.per_size,
        "configs": {k: {"strategy": s, "restarts": r} for k, (s, r) in CONFIGS.items()},
    }  # fmt: skip
    out = Path(__file__).parent / "results" / "partition_vs_exact.json"
    out.write_text(json.dumps({"meta": meta, "rows": rows}, indent=1))
    solvable = [r for r in rows if r["exact_envs"] is not None]
    print(f"instances: {len(rows)} ({len(solvable)} solvable; unsolvable roots are skipped)")
    hdr = f"{'gen':<8}{'N':>3}{'inst':>5} | " + " | ".join(
        f"{c}: envs=opt objective=opt maxgap" for c in ("greedy1", "greedy3")
    )
    print(hdr)
    for gname in GENERATORS:
        for n in SIZES:
            sub = [r for r in solvable if r["generator"] == gname and r["n"] == n]
            cells = []
            for c in ("greedy1", "greedy3"):
                e = sum(r[f"{c}_envs"] == r["exact_envs"] for r in sub)
                o = sum(
                    (r[f"{c}_envs"], r[f"{c}_packages"]) == (r["exact_envs"], r["exact_packages"])
                    for r in sub
                )
                g = max(r[f"{c}_envs"] - r["exact_envs"] for r in sub)
                cells.append(f"{e:>4}/{len(sub):<4} {o:>4}/{len(sub):<4} {g:>3}")
            print(f"{gname:<8}{n:>3}{len(sub):>5} | " + " | ".join(cells))
    for c in CONFIGS:
        print(f"{c}: mean resolver calls {avg(solvable, c + '_resolver_calls'):.1f}, "
              f"mean seconds {avg(solvable, c + '_seconds'):.4f}")  # fmt: skip


if __name__ == "__main__":
    main()

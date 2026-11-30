"""Greedy vs exact partitioning on seeded random synthetic indexes (no network).

Each instance has N roots; each root depends on one or two shared packages with
random version constraints. Reports, per size, how often greedy matches the exact
optimum (environment count, then total packages), the worst gap, runtime and
resolver calls. Writes raw per-instance rows to benchmarks/results/.
"""

from __future__ import annotations

import json
import platform
import random
import sys
import time
import tracemalloc
from pathlib import Path

from isora.partitioning import partition
from isora.resolver import IndexResolver

SPECS = ["", ">=2", "<2", "==1", "!=2", ">=3", "<3", ">=2,<4"]
SHARED = ["s0", "s1", "s2"]


def instance(rng: random.Random, n: int):
    idx = {s: {str(v): [] for v in range(1, 5)} for s in SHARED}
    roots = []
    for i in range(n):
        deps = rng.sample(SHARED, rng.choice([1, 2]))
        idx[f"p{i}"] = {"1": [f"{d}{rng.choice(SPECS)}" for d in deps]}
        roots.append(f"p{i}")
    return idx, roots


def _avg(rows: list[dict], key: str) -> float:
    return sum(r[key] for r in rows) / len(rows)


def main(seed: int = 1234, per_size: int = 40) -> None:
    rows = []
    for n in (4, 6, 8, 10):
        rng = random.Random(seed + n)
        for k in range(per_size):
            idx, roots = instance(rng, n)
            rec = {"n": n, "instance": k}
            for strat in ("greedy", "exact"):
                r = IndexResolver(idx)
                tracemalloc.start()
                t0 = time.perf_counter()
                plan = partition(roots, r, strategy=strat, explain=False)
                rec[f"{strat}_seconds"] = time.perf_counter() - t0
                rec[f"{strat}_peak_kib"] = tracemalloc.get_traced_memory()[1] / 1024
                tracemalloc.stop()
                rec[f"{strat}_envs"], rec[f"{strat}_packages"] = plan.objective
                rec[f"{strat}_resolver_calls"] = r.calls
            rows.append(rec)
    out = Path(__file__).parent / "results" / "partition_vs_exact.json"
    meta = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "seed": seed,
        "per_size": per_size,
    }
    out.write_text(json.dumps({"meta": meta, "rows": rows}, indent=1))
    print(
        f"{'N':>3} {'inst':>4} {'envs=opt':>9} {'pkgs=opt':>9} {'max env gap':>11} "
        f"{'greedy s':>9} {'exact s':>9} {'g calls':>8} {'e calls':>8}"
    )
    for n in (4, 6, 8, 10):
        sub = [r for r in rows if r["n"] == n]
        same_env = sum(r["greedy_envs"] == r["exact_envs"] for r in sub)
        same_obj = sum(
            (r["greedy_envs"], r["greedy_packages"]) == (r["exact_envs"], r["exact_packages"])
            for r in sub
        )
        gap = max(r["greedy_envs"] - r["exact_envs"] for r in sub)
        print(
            f"{n:>3} {len(sub):>4} {same_env:>4}/{len(sub):<4} "
            f"{same_obj:>4}/{len(sub):<4} {gap:>11} "
            f"{_avg(sub, 'greedy_seconds'):>9.4f} {_avg(sub, 'exact_seconds'):>9.4f} "
            f"{_avg(sub, 'greedy_resolver_calls'):>8.1f} {_avg(sub, 'exact_resolver_calls'):>8.1f}"
        )


if __name__ == "__main__":
    main()

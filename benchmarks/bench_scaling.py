"""Scalability of Isora's own analysis on synthetic dependency graphs (no network).

Reproduce:  python benchmarks/bench_scaling.py [--label NAME] [--sizes 10 100 1000 10000]

Workload: layered DAGs. N packages in L layers (depth); each package depends on K packages of
the next layer with version constraints that are satisfied by the pinned versions ("sat") or,
with conflict density D, violated on a fraction D of edges ("unsat"). Measured per size:
graph construction, reverse-dependency/provenance queries, check (conflict detection), impact
analysis (one change) and diff of two resolutions, with wall time (best of 3) and tracemalloc
peak. Separately, IndexResolver (the in-memory backtracking resolver) is timed on sat/unsat
indexes up to the largest size it completes within 60 s.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import signal
import sys
import time
import tracemalloc
from pathlib import Path

from isora import __version__
from isora.analysis.check import check_resolution
from isora.diff.diff import diff_manifests
from isora.graph import DependencyGraph
from isora.project.manifests import Manifest
from isora.resolver.base import Resolution, ResolvedPackage


def layered(n: int, layers: int, k: int, conflict_density: float, seed: int) -> Resolution:
    rng = random.Random(seed)
    per = max(1, n // layers)
    names = [[f"p{layer}x{i}" for i in range(per)] for layer in range(layers)]
    pkgs = []
    for layer, row in enumerate(names):
        for name in row:
            deps = []
            if layer + 1 < layers:
                for child in rng.sample(names[layer + 1], min(k, per)):
                    spec = ">=1,<2" if rng.random() >= conflict_density else ">=2"
                    deps.append(f"{child}{spec}")
            pkgs.append(ResolvedPackage(name, "1.0", tuple(deps)))
    roots = tuple(names[0][: max(1, min(5, per))])
    return Resolution(roots, tuple(pkgs), {"python_full_version": "3.13.0"})


def timed(fn, repeat: int = 3):
    best = float("inf")
    result = None
    for _ in range(repeat):
        t0 = time.perf_counter()
        result = fn()
        best = min(best, time.perf_counter() - t0)
    tracemalloc.start()
    fn()
    peak = tracemalloc.get_traced_memory()[1] / 2**20
    tracemalloc.stop()
    return best, peak, result


def run_size(n: int, layers: int, k: int, density: float) -> dict:
    res = layered(n, layers, k, density, seed=n)
    row = {"n": len(res.packages), "layers": layers, "fanout": k, "conflict_density": density}
    t, m, graph = timed(lambda: DependencyGraph.from_resolution(res), repeat=1 if n >= 10000 else 3)
    row["graph_build_s"], row["graph_build_mib"] = t, m
    leaf = res.packages[-1].name
    t, _, _ = timed(lambda: graph.reverse_dependencies(leaf), repeat=1 if n >= 10000 else 3)
    row["reverse_deps_s"] = t
    t, _, _ = timed(lambda: graph.provenance(leaf), repeat=1 if n >= 10000 else 3)
    row["provenance_s"] = t
    t, _, _ = timed(lambda: graph.cycles(), repeat=1)
    row["cycles_s"] = t
    t, m, findings = timed(lambda: check_resolution(res), repeat=1 if n >= 10000 else 3)
    row["check_s"], row["check_mib"], row["findings"] = t, m, len(findings)
    other = Resolution(
        res.requirements,
        tuple(
            ResolvedPackage(p.name, "1.1" if i % 50 == 0 else p.version, p.requires)
            for i, p in enumerate(res.packages)
        ),
        res.marker_environment,
    )
    a, b = Manifest("a", resolution=res), Manifest("b", resolution=other)
    t, m, d = timed(lambda: diff_manifests(a, b), repeat=1 if n >= 10000 else 3)
    row["diff_s"], row["diff_mib"], row["diff_changes"] = t, m, len(d.pin_changes)
    return row


def run_resolver(n: int, density: float) -> dict:
    """In-memory backtracking resolver on layered indexes.

    Every package has versions 1..3. Edges constrain the next layer with ``<3`` (always
    satisfiable) or, with probability ``density``, with ``>=2`` / ``<2`` chosen at random:
    two parents imposing opposite constraints on one child make a genuine conflict.
    All layer-0 packages are roots, so the solve touches most of the index.
    """
    from isora.resolver import IndexResolver

    rng = random.Random(n)
    layers, per = 5, max(1, n // 5)
    idx = {}
    for layer in range(layers):
        for i in range(per):
            deps = []
            if layer + 1 < layers:
                for c in rng.sample(range(per), min(2, per)):
                    spec = "<3" if rng.random() >= density else rng.choice([">=2", "<2"])
                    deps.append(f"q{layer + 1}x{c}{spec}")
            idx[f"q{layer}x{i}"] = {str(v): deps for v in (1, 2, 3)}
    roots = [f"q0x{i}" for i in range(per)]
    r = IndexResolver(idx)
    t0 = time.perf_counter()

    def on_alarm(*_: object) -> None:
        raise TimeoutError

    signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(20)  # per-instance limit; the naive backtracker can be exponential
    try:
        res = r.resolve(roots)
        status, size = "resolved", len(res.packages)
    except TimeoutError:
        status, size = "timeout-20s", None
    except RecursionError:
        status, size = "recursion-limit", None
    except Exception as exc:
        status, size = type(exc).__name__, None
    finally:
        signal.alarm(0)
    return {"n_index": layers * per, "roots": len(roots), "conflict_density": density,
            "status": status, "pins": size, "seconds": time.perf_counter() - t0}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[10, 100, 1000, 10000])
    ap.add_argument("--label", default="scaling")
    ap.add_argument("--skip-analysis", action="store_true", help="only the resolver section")
    ap.add_argument(
        "--skip-analysis-resolver", action="store_true", help="skip the resolver section"
    )
    args = ap.parse_args()
    rows = []
    for n in [] if args.skip_analysis else args.sizes:
        for layers, k, dens in ((3, 2, 0.0), (10, 3, 0.0), (10, 3, 0.05)):
            if n // layers < 1:
                continue
            row = run_size(n, layers, k, dens)
            rows.append(row)
            print(
                {k2: (round(v, 4) if isinstance(v, float) else v) for k2, v in row.items()},
                flush=True,
            )
    resolver_rows = [
        run_resolver(n, d)
        for n in ([] if args.skip_analysis_resolver else args.sizes)
        if n <= 1000
        for d in (0.0, 0.1, 0.3)
    ]
    for r in resolver_rows:
        print(r, flush=True)
    meta = {"isora": __version__, "python": sys.version.split()[0], "platform": platform.platform(),
            "machine": platform.machine(), "label": args.label, "repeat": "best of 3 (1 for n>=10000)"}  # fmt: skip
    out = Path(__file__).parent / "results" / f"{args.label}.json"
    out.write_text(
        json.dumps({"meta": meta, "analysis": rows, "resolver": resolver_rows}, indent=1)
    )
    print("wrote", out)


if __name__ == "__main__":
    main()

"""Environment creation/caching and isolation-runtime overhead (no network; local wheels).

Reproduce:  python benchmarks/bench_runtime.py [--calls 2000]

Sections
  env      cold creation vs cache reuse of an environment with N local wheels (pip backend and,
           if installed, uv), vs a manual `venv + pip install` baseline.
  startup  worker start (cold interpreter) latency.
  calls    round-trip latency of a trivial remote call (median/p99) vs a hand-written
           subprocess JSON-lines RPC baseline and an in-process call.
  arrays   NumPy array transfer throughput through the pipe vs shared-memory hand-off (one
           copy, NOT zero-copy), vs the baseline of pickling over multiprocessing.Pipe.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import pickle
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures.wheels import build_wheel

from isora import __version__
from isora.environment import EnvironmentManager
from isora.partitioning import partition
from isora.resolver import IndexConfig, PipResolver
from isora.runtime import Worker


def pct(xs, q):
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


def bench_env(root: Path, n_pkgs: int) -> dict:
    w = root / "wheels"
    for i in range(n_pkgs):
        build_wheel(w, f"pkg-{i}", "1.0", [f"pkg-{i + 1}"] if i + 1 < n_pkgs else [])
    index = IndexConfig(find_links=(str(w),), no_index=True)
    plan = partition(["pkg-0"], PipResolver(index))
    spec = plan.environments[0]
    out = {"packages": n_pkgs}
    for backend in ("pip", "uv"):
        if backend == "uv" and shutil.which("uv") is None:
            continue
        mgr = EnvironmentManager(root / f"cache-{backend}", backend=backend, index=index)
        t0 = time.perf_counter()
        mgr.ensure(spec, authorize_install=True)
        cold = time.perf_counter() - t0
        reuse = []
        for _ in range(20):
            t0 = time.perf_counter()
            mgr.ensure(spec)
            reuse.append(time.perf_counter() - t0)
        out[backend] = {
            "cold_create_s": cold,
            "reuse_median_s": statistics.median(reuse),
            "reuse_p99_s": pct(reuse, 0.99),
        }
    t0 = time.perf_counter()
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(root / "manual")], check=True
    )
    subprocess.run([sys.executable, "-m", "pip", "--python", str(root / "manual/bin/python"), "install", "-q", "--no-index",
                    "--find-links", str(w), "--no-deps", *[f"pkg-{i}" for i in range(n_pkgs)]], check=True)  # fmt: skip
    out["manual_venv_pip_s"] = time.perf_counter() - t0
    return out


def bench_calls(n: int, py: str) -> dict:
    w = Worker(py, "bench", forward_output=False).start()
    t0 = time.perf_counter()
    w2 = Worker(py, "startup", forward_output=False).start()
    startup = time.perf_counter() - t0
    w2.close()
    builtins = w.request("import", module="builtins")
    ab = builtins.abs
    lat = []
    for i in range(n):
        t0 = time.perf_counter()
        ab(-i)
        lat.append(time.perf_counter() - t0)
    payload = {"k": list(range(100)), "s": "x" * 100}
    lat_p = []
    ident = w.request("import", module="copy").copy
    for _ in range(n // 4):
        t0 = time.perf_counter()
        ident(payload)
        lat_p.append(time.perf_counter() - t0)
    w.close()
    # baseline: hand-rolled JSON-lines RPC to a subprocess
    code = "import sys,json\nfor l in sys.stdin:\n    d=json.loads(l)\n    sys.stdout.write(json.dumps(abs(d))+'\\n');sys.stdout.flush()\n"
    p = subprocess.Popen(
        [py, "-I", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    base = []
    for i in range(n):
        t0 = time.perf_counter()
        p.stdin.write(json.dumps(-i) + "\n")
        p.stdin.flush()
        p.stdout.readline()
        base.append(time.perf_counter() - t0)
    p.stdin.close()
    p.wait()
    inproc = []
    for i in range(n):
        t0 = time.perf_counter()
        abs(-i)
        inproc.append(time.perf_counter() - t0)
    f = lambda xs: {"median_us": statistics.median(xs) * 1e6, "p99_us": pct(xs, 0.99) * 1e6}  # noqa: E731
    return {"calls": n, "worker_startup_s": startup, "isora_small_int": f(lat), "isora_100_int_dict": f(lat_p),
            "baseline_subprocess_jsonlines_small_int": f(base), "in_process": f(inproc)}  # fmt: skip


def _echo_proc(conn):
    while True:
        try:
            obj = conn.recv_bytes()
        except EOFError:
            return
        conn.send_bytes(obj)


def bench_arrays() -> dict:
    import numpy as np

    out = {}
    for mib in (1, 16, 128):
        a = np.ones(mib * 1024 * 1024 // 8)
        row = {}
        for label, thr in (("pipe", None), ("shm", 1 << 16)):
            w = Worker(sys.executable, "arr", forward_output=False, shm_threshold=thr).start()
            npm = w.request("import", module="numpy")
            asc = npm.ascontiguousarray
            asc(a)  # warm
            ts = []
            for _ in range(5):
                t0 = time.perf_counter()
                r = asc(a)
                ts.append(time.perf_counter() - t0)
            assert r.shape == a.shape
            w.close()
            row[label] = {
                "round_trip_median_s": statistics.median(ts),
                "MiB_per_s_each_way": 2 * mib / statistics.median(ts) / 2,
            }
        parent, child = multiprocessing.Pipe()
        proc = multiprocessing.Process(target=_echo_proc, args=(child,), daemon=True)
        proc.start()
        ts = []
        for _ in range(5):
            t0 = time.perf_counter()
            parent.send_bytes(pickle.dumps(a, protocol=5))
            pickle.loads(parent.recv_bytes())
            ts.append(time.perf_counter() - t0)
        proc.terminate()
        row["baseline_multiprocessing_pipe_pickle"] = {
            "round_trip_median_s": statistics.median(ts),
            "MiB_per_s_each_way": mib / statistics.median(ts),
        }
        out[f"{mib}MiB"] = row
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--calls", type=int, default=2000)
    ap.add_argument("--pkgs", type=int, nargs="+", default=[5, 25])
    ap.add_argument("--label", default="runtime")
    args = ap.parse_args()
    scratch = Path(__file__).resolve().parents[1] / ".bench-tmp"
    scratch.mkdir(exist_ok=True)
    res: dict = {}
    with tempfile.TemporaryDirectory(dir=scratch) as td:
        res["env"] = [bench_env(Path(td) / f"e{n}", n) for n in args.pkgs]
    res["calls"] = bench_calls(args.calls, sys.executable)
    try:
        res["arrays"] = bench_arrays()
    except ImportError:
        res["arrays"] = "numpy not installed"
    meta = {
        "isora": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpus": os.cpu_count(),
    }
    path = Path(__file__).parent / "results" / f"{args.label}.json"
    path.write_text(json.dumps({"meta": meta, **res}, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

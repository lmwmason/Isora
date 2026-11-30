"""CLI startup time and peak memory: isora vs related tools (each measured as a fresh process).

Reproduce:  python benchmarks/bench_cli_startup.py --tools /tmp/competitors --runs 25

"first" = the first invocation after the previous command (OS file cache effects are not
dropped: that needs root); "median/p90" are over all runs. Memory is the child's peak RSS
from wait4(). Startup is not a like-for-like capability comparison (tools do different work);
it shows the cost of merely launching each.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path


def one(cmd: list[str]) -> tuple[float, float, int]:
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _, status, ru = os.wait4(p.pid, 0)
    return time.perf_counter() - t0, ru.ru_maxrss / 1024, os.waitstatus_to_exitcode(status)


def summarize(cmd: list[str], samples: list[tuple[float, float, int]]) -> dict:
    times = [t for t, _, _ in samples]
    s = sorted(times)
    return {"cmd": " ".join(cmd[-3:]), "first_s": times[0], "median_s": statistics.median(times),
            "p90_s": s[min(len(s) - 1, int(0.9 * len(s)))], "min_s": s[0],
            "peak_rss_mib_median": statistics.median(r for _, r, _ in samples), "runs": len(samples),
            "exit": samples[-1][2]}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", default="/tmp/competitors")
    ap.add_argument("--runs", type=int, default=25)
    ap.add_argument("--label", default="cli_startup")
    args = ap.parse_args()
    t = Path(args.tools) / "bin"
    isora = str(Path(sys.executable).parent / "isora")
    cases = {
        "python -c pass (floor)": [sys.executable, "-c", "pass"],
        "python -S -c pass (floor, no site)": [sys.executable, "-S", "-c", "pass"],
        "isora --version": [isora, "--version"],
        "isora --help": [isora, "--help"],
        "isora doctor --json": [isora, "doctor", "--json"],
        "isora check --source installed": [isora, "check", "--source", "installed", "--json"],
        "pip --version": [str(t / "python"), "-m", "pip", "--version"],
        "uv --version": ["uv", "--version"],
        "pipdeptree --version": [str(t / "pipdeptree"), "--version"],
        "pip-compile --version": [str(t / "pip-compile"), "--version"],
        "poetry --version": [str(t / "poetry"), "--version"],
        "tox --version": [str(t / "tox"), "--version"],
        "nox --version": [str(t / "nox"), "--version"],
    }
    raw: dict[str, list[tuple[float, float, int]]] = {n: [] for n in cases}
    for _ in range(args.runs):  # round-robin so machine drift affects every tool equally
        for name, cmd in cases.items():
            raw[name].append(one(cmd))
    out = {name: summarize(cases[name], samples) for name, samples in raw.items()}
    for name, r in out.items():
        print(
            f"{name:<36} median {r['median_s'] * 1000:7.1f} ms  p90 {r['p90_s'] * 1000:7.1f} ms  rss {r['peak_rss_mib_median']:6.1f} MiB  exit {r['exit']}"
        )
    meta = {"python": sys.version.split()[0], "platform": platform.platform(), "runs": args.runs,
            "cpus": os.cpu_count(), "note": "OS file cache not dropped; round-robin interleaved sampling", "loadavg": os.getloadavg()}  # fmt: skip
    path = Path(__file__).parent / "results" / f"{args.label}.json"
    path.write_text(json.dumps({"meta": meta, "results": out}, indent=1))


if __name__ == "__main__":
    main()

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


def measure(cmd: list[str], runs: int) -> dict:
    times, rss = [], []
    for _ in range(runs):
        t0 = time.perf_counter()
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _, status, ru = os.wait4(p.pid, 0)
        times.append(time.perf_counter() - t0)
        rss.append(ru.ru_maxrss / 1024)
    s = sorted(times)
    return {"cmd": " ".join(cmd[-3:]), "first_s": times[0], "median_s": statistics.median(times),
            "p90_s": s[min(len(s) - 1, int(0.9 * len(s)))], "min_s": s[0],
            "peak_rss_mib_median": statistics.median(rss), "runs": runs, "exit": os.waitstatus_to_exitcode(status)}  # fmt: skip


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
    out = {name: measure(cmd, args.runs) for name, cmd in cases.items()}
    for name, r in out.items():
        print(
            f"{name:<36} median {r['median_s'] * 1000:7.1f} ms  p90 {r['p90_s'] * 1000:7.1f} ms  rss {r['peak_rss_mib_median']:6.1f} MiB  exit {r['exit']}"
        )
    meta = {"python": sys.version.split()[0], "platform": platform.platform(), "runs": args.runs,
            "cpus": os.cpu_count(), "note": "OS file cache not dropped; warm after first run"}  # fmt: skip
    path = Path(__file__).parent / "results" / f"{args.label}.json"
    path.write_text(json.dumps({"meta": meta, "results": out}, indent=1))


if __name__ == "__main__":
    main()

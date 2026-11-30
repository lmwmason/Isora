"""Run the corpus evaluation: one process per case, in parallel, with a per-case timeout.

Reproduce:
    python benchmarks/corpus/run_corpus.py --split dev --jobs 6
    python benchmarks/corpus/run_corpus.py --split heldout --jobs 6     # run once, at the end

Failures, errors and timeouts are recorded in the results, never dropped.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[1]


def sh(*cmd: str) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, cwd=ROOT, timeout=30
        ).stdout.strip()
    except Exception:
        return ""


def run_one(case_id: str, outdir: Path, timeout: int) -> dict:
    out = outdir / (case_id.replace("/", "__").replace("#", "_") + ".json")
    scratch = ROOT / ".bench-tmp"
    scratch.mkdir(exist_ok=True)
    env = {**os.environ, "TMPDIR": str(scratch)}  # pip may download whole wheels; /tmp can be tmpfs
    t0 = time.perf_counter()
    try:
        subprocess.run([sys.executable, str(HERE / "run_case.py"), str(HERE / "cases.json"), case_id, str(out)],
                       capture_output=True, text=True, timeout=timeout, env=env)  # fmt: skip
        data = (
            json.loads(out.read_text()) if out.exists() else {"id": case_id, "fatal": "no output"}
        )
    except subprocess.TimeoutExpired:
        data = {"id": case_id, "timeout": True, "wall_seconds": time.perf_counter() - t0}
    return data


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "heldout", "all"], required=True)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--limit", type=int, help="first N cases only (smoke runs)")
    ap.add_argument("--label", default="")
    args = ap.parse_args()
    cases = json.loads((HERE / "cases.json").read_text())["cases"]
    ids = [c["id"] for c in cases if args.split == "all" or c["split"] == args.split]
    if args.limit:
        ids = ids[: args.limit]
    label = args.label or args.split
    outdir = HERE.parent / "results" / f"corpus_{label}_cases"
    outdir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda i: run_one(i, outdir, args.timeout), ids))
    pip_v = sh(sys.executable, "-m", "pip", "--version")
    meta = {
        "split": args.split, "cases": len(ids), "jobs": args.jobs, "timeout_s": args.timeout,
        "git_commit": sh("git", "rev-parse", "HEAD"), "git_dirty": bool(sh("git", "status", "--porcelain")),
        "python": sys.version.split()[0], "pip": pip_v, "platform": platform.platform(),
        "cpus": __import__("os").cpu_count(), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
        "wall_seconds": round(time.time() - t0, 1),
        "conditions": "cold Isora resolution cache; shared warm pip HTTP cache; live PyPI; Linux x86_64 tags",
    }  # fmt: skip
    path = HERE.parent / "results" / f"corpus_{label}.json"
    path.write_text(json.dumps({"meta": meta, "results": results}, indent=1))
    print(f"wrote {path} ({len(results)} cases, {meta['wall_seconds']}s)")


if __name__ == "__main__":
    main()

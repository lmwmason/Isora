"""Summarize corpus results (Wilson 95% intervals, medians, p90). Usage: analyze.py RESULTS.json"""

from __future__ import annotations

import collections
import json
import math
import statistics
import sys
from pathlib import Path


def wilson(k: int, n: int) -> str:
    if n == 0:
        return "n/a"
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{k}/{n} = {100 * p:.0f}% (95% CI {100 * (c - h):.0f}-{100 * (c + h):.0f}%)"


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")


def main(path: str) -> None:
    d = json.loads(Path(path).read_text())
    rs = d["results"]
    m = d["meta"]
    print(f"{path}: {len(rs)} cases, commit {m['git_commit'][:10]}, {m['platform']}, {m['pip']}")
    for label, pick in (("ALL", lambda r: True),
                        ("high-confidence roots", lambda r: r.get("roots_source") != "low-confidence-first-listed-version"),
                        ("low-confidence roots", lambda r: r.get("roots_source") == "low-confidence-first-listed-version")):  # fmt: skip
        sub = [r for r in rs if pick(r)]
        print(f"\n== {label}: {len(sub)} cases")
        dated = collections.Counter(r.get("dated", {}).get("verdict", "fatal/timeout") for r in sub)
        cur = collections.Counter(r.get("current", {}).get("verdict", "-") for r in sub)
        print("verdict at issue date:", dict(dated), "| today:", dict(cur))
        repro = [r for r in sub if r.get("dated", {}).get("verdict") == "conflict"]
        print("conflict reproduced at date:", wilson(len(repro), len(sub)))
        both = [r for r in repro if r.get("current", {}).get("verdict") == "conflict"]
        print("  of which still conflicting today:", wilson(len(both), len(repro)))
        ex = [r["explain"] for r in repro if r.get("explain", {}).get("core")]
        print("explain produced a core:", wilson(len(ex), len(repro)))
        print("  core re-verified unsat:", wilson(sum(e["core_is_unsat"] for e in ex), len(ex)))
        print(
            "  core re-verified inclusion-minimal:",
            wilson(sum(e["core_inclusion_minimal"] for e in ex), len(ex)),
        )
        print(
            "  proven minimum-cardinality:",
            wilson(sum(e["minimum_cardinality"] for e in ex), len(ex)),
        )
        print(
            "  higher-order cores:",
            sum(e["higher_order"] for e in ex),
            "| mean core size:",
            round(statistics.mean(e["core_size"] for e in ex), 2) if ex else "n/a",
        )
        ag = [
            e["culprit_agrees_with_report"]
            for e in ex
            if e["culprit_agrees_with_report"] is not None
        ]
        print("  culprit package named in report:", wilson(sum(ag), len(ag)))
        rp = [r["repair"] for r in repro if r.get("repair") and not r["repair"].get("error")]
        print(
            "valid constraint-change repair found:",
            wilson(sum(x["any_constraint_repair"] for x in rp), len(rp)),
        )
        print(
            "  partition offered:",
            wilson(sum(x["partition_offered"] for x in rp), len(rp)),
            "| budget exhausted:",
            sum(x["budget_exhausted"] for x in rp),
        )
        top = [x for x in rp if x["top_kind"] == "constraint-change"]
        print(
            "  top plan has minimum #changes among candidates:",
            wilson(sum(x["unnecessary_changes_top"] == 0 for x in top), len(top)),
            "| top plan relaxes a user constraint:",
            sum(bool(x["top_relaxes_user_constraint"]) for x in top),
            "/",
            len(top),
        )
        pa = [
            r["partition"] for r in repro if r.get("partition") and not r["partition"].get("error")
        ]
        print(
            "partition succeeded:",
            wilson(len(pa), len(repro)),
            "| env counts:",
            dict(collections.Counter(p["environments"] for p in pa)),
        )
        ex4 = [p for p in pa if p.get("exact_environments") is not None]
        print(
            "  greedy == exact env count (<=4 roots):",
            wilson(sum(p["environments"] == p["exact_environments"] for p in ex4), len(ex4)),
        )
        errs = [r for r in sub if r.get("fatal") or r.get("timeout")]
        print(
            "fatal/timeouts:",
            len(errs),
            "| phase errors:",
            sum(
                1
                for r in repro
                for k in ("explain", "repair", "partition")
                if r.get(k, {}).get("error")
            ),
        )
    walls = [r["wall_seconds"] for r in rs if "wall_seconds" in r]
    rss = [r["peak_rss_mib_self"] for r in rs if "peak_rss_mib_self" in r]
    rsc = [r["peak_rss_mib_children"] for r in rs if "peak_rss_mib_children" in r]
    print(
        f"\nper-case wall s: median {statistics.median(walls):.1f} p90 {pct(walls, 0.9):.1f} max {max(walls):.1f}"
    )
    print(
        f"peak RSS MiB: isora process median {statistics.median(rss):.0f} p90 {pct(rss, 0.9):.0f}; largest pip child median {statistics.median(rsc):.0f} p90 {pct(rsc, 0.9):.0f}"
    )
    for ph in ("explain", "repair", "partition"):
        xs = [r[ph]["seconds"] for r in rs if r.get(ph) and "seconds" in r[ph]]
        if xs:
            print(
                f"{ph} s: median {statistics.median(xs):.1f} p90 {pct(xs, 0.9):.1f} (n={len(xs)})"
            )


if __name__ == "__main__":
    main(sys.argv[1])

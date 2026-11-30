"""Generate docs/benchmark-results.md from the raw result files (no hand-copied numbers).

Usage: python benchmarks/summarize.py
Sections whose input files are missing are reported as "not run".
"""

from __future__ import annotations

import collections
import json
import math
import statistics
from pathlib import Path

RES = Path(__file__).parent / "results"
OUT = Path(__file__).resolve().parents[1] / "docs" / "benchmark-results.md"


def load(name: str):
    f = RES / name
    return json.loads(f.read_text()) if f.exists() else None


def wilson(k: int, n: int) -> str:
    if n == 0:
        return "n/a"
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{k}/{n} ({100 * p:.0f}%, CI {100 * (c - h):.0f}-{100 * (c + h):.0f}%)"


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def partition_section(out: list[str]) -> None:
    d = load("partition_vs_exact.json")
    out.append("## Partitioning: greedy vs exhaustive (synthetic)\n")
    if not d:
        out.append("not run\n")
        return
    m = d["meta"]
    out.append(
        f"Seed `{m['seed']}`, {m['per_size']} instances per (generator, size); configs {m['configs']}.\n"
    )
    out.append(
        "| generator | N roots | solvable | greedy1 env-opt | greedy1 objective-opt | greedy3 env-opt | greedy3 objective-opt |"
    )
    out.append("|---|---|---|---|---|---|---|")
    rows = [r for r in d["rows"] if r["exact_envs"] is not None]
    tot = collections.Counter()
    for g in ("shallow", "deep"):
        for n in (4, 6, 8, 10):
            sub = [r for r in rows if r["generator"] == g and r["n"] == n]
            cells = []
            for c in ("greedy1", "greedy3"):
                e = sum(r[f"{c}_envs"] == r["exact_envs"] for r in sub)
                o = sum(
                    (r[f"{c}_envs"], r[f"{c}_packages"]) == (r["exact_envs"], r["exact_packages"])
                    for r in sub
                )
                tot[c + "_e"] += e
                tot[c + "_o"] += o
                cells += [f"{e}/{len(sub)}", f"{o}/{len(sub)}"]
            out.append(f"| {g} | {n} | {len(sub)} | " + " | ".join(cells) + " |")
    n = len(rows)
    out.append(
        f"| **all** | | {n} | {tot['greedy1_e']}/{n} | {tot['greedy1_o']}/{n} | {tot['greedy3_e']}/{n} | {tot['greedy3_o']}/{n} |"
    )
    for c in ("greedy1", "greedy3", "exact"):
        out.append(
            f"\n{c}: mean resolver calls {statistics.mean(r[c + '_resolver_calls'] for r in rows):.1f}, mean {statistics.mean(r[c + '_seconds'] for r in rows) * 1000:.0f} ms"
        )
    out.append("")


def repair_section(out: list[str]) -> None:
    out.append("## Repair vs exhaustive reference (synthetic)\n")
    files = sorted(RES.glob("repair_vs_exhaustive_seed*.json"))
    if not files:
        out.append("not run\n")
        return
    out.append(
        "| seed | instances | conflicting | no repair exists (none returned) | repair exists with <=2 changes | complete | top plan optimal | needs >=3 changes (found) | all plans re-validated |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|")
    for f in files:
        d = json.loads(f.read_text())
        s = d["stats"]
        out.append(
            f"| {d['meta']['seed']} | {d['meta']['instances']} | {s.get('conflicting', 0)} | {s.get('no_repair_exists', 0)} ({s.get('no_repair_and_none_returned', 0)}) | "
            f"{s.get('ref_le2', 0)} | {s.get('complete_le2', 0)} | {s.get('optimal_le2', 0)} | {s.get('ref_ge3', 0)} ({s.get('found_when_ge3', 0)}) | {s.get('plans_all_valid', 0)}/{s.get('conflicting', 0)} |"
        )
    out.append(
        "\nSeed 7 was used while fixing a completeness bug; seeds 101 and 102 were run afterwards with no further changes.\n"
    )


def corpus_section(out: list[str]) -> None:
    out.append("## Real-world corpus (v3: pip under real interpreters)\n")
    for label, name in (("dev", "corpus_dev_v3.json"), ("held-out", "corpus_heldout_v3.json")):
        d = load(name)
        if not d:
            out.append(f"{label}: not run\n")
            continue
        rs, meta = d["results"], d["meta"]
        out.append(
            f"### {label}: {len(rs)} cases (commit `{meta['git_commit'][:10]}`, {meta['wall_seconds']} s wall, {meta['jobs']} parallel jobs)\n"
        )
        out.append(
            "| group | cases | conflict reproduced at issue date | explained (core found) | core re-verified (unsat, inclusion-minimal) | valid single-env repair | partition succeeded | greedy = exact env count |"
        )
        out.append("|---|---|---|---|---|---|---|---|")
        for gname, pick in (
            ("all", lambda r: True),
            (
                "high-confidence roots",
                lambda r: r.get("roots_source") != "low-confidence-first-listed-version",
            ),
            (
                "low-confidence roots",
                lambda r: r.get("roots_source") == "low-confidence-first-listed-version",
            ),
        ):
            sub = [r for r in rs if pick(r)]
            rep = [r for r in sub if r.get("dated", {}).get("verdict") == "conflict"]
            ex = [r["explain"] for r in rep if r.get("explain", {}).get("core")]
            ver = sum(e["core_is_unsat"] and e["core_inclusion_minimal"] for e in ex)
            rp = [r["repair"] for r in rep if r.get("repair") and not r["repair"].get("error")]
            pa = [
                r["partition"]
                for r in rep
                if r.get("partition") and not r["partition"].get("error")
            ]
            e4 = [p for p in pa if p.get("exact_environments") is not None]
            out.append(
                f"| {gname} | {len(sub)} | {wilson(len(rep), len(sub))} | {wilson(len(ex), len(rep))} | {wilson(ver, len(ex))} | "
                f"{wilson(sum(x['any_constraint_repair'] for x in rp), len(rp))} | {wilson(len(pa), len(rep))} | {wilson(sum(p['environments'] == p['exact_environments'] for p in e4), len(e4))} |"
            )
        verdicts = collections.Counter(
            r.get("dated", {}).get("verdict", "fatal/timeout") for r in rs
        )
        reasons = collections.Counter(
            r["dated"].get("reason")
            for r in rs
            if r.get("dated", {}).get("verdict") == "unsupported"
        )
        out.append(
            f"\nVerdicts at issue date: {dict(verdicts)}. Unsupported reasons: {dict(reasons)}."
        )
        rep = [r for r in rs if r.get("dated", {}).get("verdict") == "conflict"]
        ex = [r["explain"] for r in rep if r.get("explain", {}).get("core")]
        if ex:
            sizes = collections.Counter(e["core_size"] for e in ex)
            ag = [
                e["culprit_agrees_with_report"]
                for e in ex
                if e["culprit_agrees_with_report"] is not None
            ]
            out.append(
                f"Core sizes: {dict(sizes)}; higher-order cores: {sum(e['higher_order'] for e in ex)}; proven minimum-cardinality: {sum(e['minimum_cardinality'] for e in ex)}/{len(ex)}; culprit package named in the report: {wilson(sum(ag), len(ag))}."
            )
        rp = [r["repair"] for r in rep if r.get("repair") and not r["repair"].get("error")]
        top = [x for x in rp if x["top_kind"] == "constraint-change"]
        if top:
            out.append(
                f"Top repair plan changes {collections.Counter(x['top_changes'] for x in top)} roots; has the minimum number of changes among its own candidates in {sum(x['unnecessary_changes_top'] == 0 for x in top)}/{len(top)}; rewrites a user constraint in {sum(bool(x['top_relaxes_user_constraint']) for x in top)}/{len(top)} (roots are exact pins, so any repair changes a pin)."
            )
        walls = [r["wall_seconds"] for r in rs if "wall_seconds" in r]
        rss = [r["peak_rss_mib_self"] for r in rs if "peak_rss_mib_self" in r]
        rsc = [r["peak_rss_mib_children"] for r in rs if "peak_rss_mib_children" in r]
        out.append(
            f"Per-case wall s: median {statistics.median(walls):.1f}, p90 {pct(walls, 0.9):.1f}, max {max(walls):.0f}. Peak RSS MiB: Isora process median {statistics.median(rss):.0f} (p90 {pct(rss, 0.9):.0f}); largest pip child median {statistics.median(rsc):.0f} (p90 {pct(rsc, 0.9):.0f})."
        )
        for ph in ("explain", "repair", "partition"):
            xs = [r[ph]["seconds"] for r in rs if r.get(ph) and "seconds" in r[ph]]
            if xs:
                out.append(
                    f"- {ph}: median {statistics.median(xs):.1f} s, p90 {pct(xs, 0.9):.1f} s (n={len(xs)})"
                )
        errs = [r for r in rs if r.get("fatal") or r.get("timeout")]
        out.append(f"- fatal/timeouts (kept in all denominators): {len(errs)}\n")


def scaling_section(out: list[str]) -> None:
    out.append("## Scalability of Isora's analysis (synthetic layered graphs)\n")
    b, a = load("scaling_baseline.json"), load("scaling_after_adjacency.json")
    if not (b and a):
        out.append("not run\n")
        return
    out.append(
        "Before = O(edges) adjacency scans; after = adjacency indexes (commit `perf: adjacency indexes`). Same workloads, same machine, shared with unrelated load.\n"
    )
    out.append(
        "| packages | layers | conflict density | check before -> after | cycles before -> after | diff before -> after | findings (same) |"
    )
    out.append("|---|---|---|---|---|---|---|")
    for x, y in zip(b["analysis"], a["analysis"], strict=True):
        out.append(
            f"| {x['n']} | {x['layers']} | {x['conflict_density']} | {x['check_s']:.4f} -> {y['check_s']:.4f} s | {x['cycles_s']:.4f} -> {y['cycles_s']:.4f} s | {x['diff_s']:.3f} -> {y['diff_s']:.3f} s | {x['findings']} = {y['findings']} |"
        )
    r = load("scaling_resolver.json")
    if r:
        out.append(
            "\nIn-memory backtracking resolver (test/benchmark substrate, not the production path), 20 s limit per instance:\n"
        )
        out.append("| index packages | roots | conflict density | status | pins | seconds |")
        out.append("|---|---|---|---|---|---|")
        for x in r["resolver"]:
            out.append(
                f"| {x['n_index']} | {x['roots']} | {x['conflict_density']} | {x['status']} | {x['pins']} | {x['seconds']:.2f} |"
            )
    out.append("")


def timing_section(out: list[str]) -> None:
    out.append("## Startup, environments, runtime, matrix (timing; shared machine)\n")
    lg = RES / "timing_loadavg.log"
    if lg.exists():
        out.append(
            "Load average (1/5/15 min) recorded around each suite:\n```\n"
            + lg.read_text().strip()
            + "\n```\n"
        )
    d = load("cli_startup.json")
    if d:
        out.append(f"### CLI startup ({d['meta']['runs']} interleaved runs each)\n")
        out.append("| command | median ms | p90 ms | min ms | peak RSS MiB |")
        out.append("|---|---|---|---|---|")
        for k, v in d["results"].items():
            out.append(
                f"| {k} | {v['median_s'] * 1000:.0f} | {v['p90_s'] * 1000:.0f} | {v['min_s'] * 1000:.0f} | {v['peak_rss_mib_median']:.0f} |"
            )
        out.append("")
    for lab, title in (
        ("runtime_baseline", "before optimizations (load unknown, noisy)"),
        ("runtime", "final"),
    ):
        d = load(f"{lab}.json")
        if not d:
            continue
        out.append(f"### Environments and runtime: {title}\n")
        out.append(
            "| packages | manual venv+pip | Isora pip cold | Isora uv cold | cache reuse (median) |"
        )
        out.append("|---|---|---|---|---|")
        for e in d["env"]:
            out.append(
                f"| {e['packages']} | {e['manual_venv_pip_s']:.2f} s | {e['pip']['cold_create_s']:.2f} s | {e.get('uv', {}).get('cold_create_s', float('nan')):.2f} s | {e['pip']['reuse_median_s'] * 1e6:.0f} us |"
            )
        c = d["calls"]
        out.append(
            f"\nWorker start {c['worker_startup_s'] * 1000:.0f} ms. Call latency (median / p99, microseconds), {c['calls']} calls:\n"
        )
        out.append("| path | median us | p99 us |")
        out.append("|---|---|---|")
        for k in (
            "isora_small_int",
            "isora_100_int_dict",
            "baseline_subprocess_jsonlines_small_int",
            "in_process",
        ):
            out.append(f"| {k} | {c[k]['median_us']:.1f} | {c[k]['p99_us']:.0f} |")
        if isinstance(d.get("arrays"), dict):
            out.append("\nNumPy array round trip (copy to worker and back), MiB/s each way:\n")
            out.append("| size | pipe | shared-memory hand-off | multiprocessing.Pipe + pickle |")
            out.append("|---|---|---|---|")
            for k, v in d["arrays"].items():
                out.append(
                    f"| {k} | {v['pipe']['MiB_per_s_each_way']:.0f} | {v['shm']['MiB_per_s_each_way']:.0f} | {v['baseline_multiprocessing_pipe_pickle']['MiB_per_s_each_way']:.0f} |"
                )
        out.append("")
    for lab in ("matrix_tools_baseline", "matrix_tools"):
        d = load(f"{lab}.json")
        if not d:
            continue
        out.append(
            f"### Matrix execution vs tox ({lab}; 2 cells; medians of {d['meta']['reps']} reps)\n"
        )
        out.append("| tool | cold | warm (envs reused) | warm (envs + results cached) |")
        out.append("|---|---|---|---|")
        for t, m in d["summary"].items():
            out.append(
                f"| {t} | {m['cold']['median_s']:.2f} s | {m.get('warm_envs', {}).get('median_s', float('nan')):.2f} s | {m.get('warm_envs_and_results', {}).get('median_s', float('nan')):.2f} s |"
            )
        out.append("")


def competitive_section(out: list[str]) -> None:
    out.append("## Competitive verdict comparison (overlapping capability only)\n")
    found = False
    for split in ("dev", "heldout"):
        d = load(f"competitive_verdicts_{split}_v3.json")
        if not d:
            continue
        found = True
        rows = d["rows"]
        out.append(
            f"### {split}: {len(rows)} cases where Isora's verdict at the issue date was conflict or resolvable\n"
        )
        out.append(
            "| tool | compared against | agree | disagree | skipped | error/timeout | median s/case |"
        )
        out.append("|---|---|---|---|---|---|---|")
        for tool in ("pip", "uv", "pip-compile", "poetry"):
            ref = "isora_today" if tool == "poetry" else "isora_dated"
            c = collections.Counter()
            for r in rows:
                v = r[tool]["verdict"]
                c[
                    "skip"
                    if v == "skipped"
                    else "err"
                    if v in ("error", "timeout")
                    else "agree"
                    if v == r[ref]
                    else "dis"
                ] += 1
            secs = [r[tool]["seconds"] for r in rows if "seconds" in r[tool]]
            out.append(
                f"| {'pip 26.3 with --python-version flags (target-Python markers NOT evaluated)' if tool == 'pip' else tool + ' (' + d['tools'].get(tool, '') + ')'} | Isora {'today' if tool == 'poetry' else 'at issue date'} | {c['agree']} | {c['dis']} | {c['skip']} | {c['err']} | {statistics.median(secs):.1f} |"
                if secs
                else f"| {tool} | | {c['agree']} | {c['dis']} | {c['skip']} | {c['err']} | n/a |"
            )
        out.append("")
    if found:
        out.append(
            "Isora (which drives pip under a real interpreter) is the reference, so this table measures how often other tool configurations reach the same verdict, not accuracy against ground truth. The `pip` row differs from Isora only through its `--python-version` flag limitation (markers evaluated for the host Python); it is not Isora's own backend configuration. Disagreements between Isora and uv/Poetry that remain after that (dev: `DavisPL/PCCC#26`; held-out: `jupyter/nbgrader#1948`) were **not resolved**: for nbgrader pip reports a conflict and notes that `jupyterlab` has no matching distribution available while uv and Poetry resolve the same roots; the cause (date-cutoff semantics, yanked files, or a tool difference) was not determined, so these may be Isora/pip false positives. pip-compile was skipped when the case's Python differs from its own and errored when run with the date cutoff.\n"
        )
    if not found:
        out.append(
            "not run on the v3 protocol (v2 results are superseded; see benchmarks/results/superseded_v2_invalid_markers)\n"
        )


def main() -> None:
    out = [
        "# Benchmark results (generated)\n",
        "Generated by `python benchmarks/summarize.py` from the raw files in `benchmarks/results/`. Do not edit by hand. Interpretation and caveats: `docs/benchmarks.md`.\n",
    ]
    for fn in (
        corpus_section,
        competitive_section,
        partition_section,
        repair_section,
        scaling_section,
        timing_section,
    ):
        fn(out)
    OUT.write_text("\n".join(out), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()

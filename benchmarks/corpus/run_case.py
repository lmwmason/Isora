"""Evaluate Isora on ONE corpus case in a fresh process (so memory is measured per case).

Reproduction environment: pip (run under a real interpreter) resolves against PyPI *as of the
issue date* (``--uploaded-prior-to``), for the issue's Python if installed (else the first
installed of 3.12/3.13/3.14), wheels only, host platform tags (Linux x86_64). Roots are the reconstructed
pinned requirements stored in cases.json.

Usage: python run_case.py CASES_JSON CASE_ID OUT_JSON
"""

from __future__ import annotations

import json
import re
import resource
import sys
import tempfile
import time
import traceback
from pathlib import Path

from isora.analysis.conflict import explain_conflict
from isora.exceptions import (
    NoMatchingDistribution,
    PythonIncompatible,
    ResolutionError,
    ResolutionImpossible,
)
from isora.matrix import find_interpreter
from isora.partitioning import partition
from isora.repair import repair_roots
from isora.resolver import CachedResolver, IndexConfig, PipResolver


class Counting:
    def __init__(self, inner):
        self.inner, self.calls = inner, 0
        self.versions = inner.versions

    def resolve(self, reqs):
        self.calls += 1
        return self.inner.resolve(reqs)


def verdict(resolver, roots) -> tuple[str, str]:
    try:
        resolver.resolve(roots)
        return "resolvable", ""
    except ResolutionImpossible as exc:
        return "conflict", str(exc)[:300]
    except (NoMatchingDistribution, PythonIncompatible) as exc:
        return "unsupported", str(exc)[:300]
    except ResolutionError as exc:
        return "error", str(exc)[:300]


PY_FALLBACKS = ["3.12", "3.13", "3.14", "3.11", "3.10", "3.9"]  # only installed ones are used


def reason(message: str) -> str:
    low = message.lower()
    if "different python" in low or "requires a different python" in low:
        return "python-version"
    return "no-installable-wheel (sdist-only, yanked or absent)"


def make_resolver(case, dated: bool, python: str):
    """Resolve under a REAL interpreter (``pip --python``) so environment markers are right.

    pip's ``--python-version`` flag changes wheel tags and Requires-Python but NOT marker
    evaluation, which produced false conflicts in an earlier protocol (v2, superseded).
    """
    exe = find_interpreter(python)
    assert exe is not None
    inner = PipResolver(
        IndexConfig(),
        python=exe,
        extra_args=["--only-binary=:all:"],
        uploaded_prior_to=case["created_at"] if dated else None,
        timeout=240,
    )
    return Counting(CachedResolver(inner, f"{case['id']}|{dated}|{exe}"))


def timed(fn):
    t0 = time.perf_counter()
    try:
        return fn(), time.perf_counter() - t0, None
    except Exception as exc:
        return None, time.perf_counter() - t0, f"{type(exc).__name__}: {str(exc)[:300]}"


def evaluate(case: dict) -> dict:
    roots = case["roots"]
    out: dict = {"id": case["id"], "split": case["split"], "ecosystem": case["ecosystem"],
                 "roots_source": case["roots_source"], "n_roots": len(roots)}  # fmt: skip
    # Fixed protocol: the reported/contemporary Python first, then 3.12..3.9; the first Python
    # on which the reported conflict reproduces wins, else the first non-"unsupported" verdict.
    pythons = [
        p for p in dict.fromkeys([case["python_used"], *PY_FALLBACKS]) if find_interpreter(p)
    ]
    out["python_unavailable"] = case["python_used"] not in pythons
    tried: dict[str, str] = {}
    chosen = None
    for py in pythons:
        res = make_resolver(case, True, py)
        (v, msg), secs, err = timed(lambda res=res: verdict(res, roots))
        verdict_name = v if err is None else "error"
        tried[py] = verdict_name
        better = (
            chosen is None
            or (verdict_name == "conflict" and chosen[1] != "conflict")
            or (chosen[1] in ("unsupported", "error") and verdict_name == "resolvable")
        )
        if better:
            chosen = (py, verdict_name, msg or err, secs, res)
        if verdict_name == "conflict":
            break
    assert chosen is not None
    py, v, msg, secs, dated = chosen
    out["python_search"] = tried
    out["python_evaluated"] = py
    out["dated"] = {"verdict": v, "seconds": secs, "message": msg}
    if v == "unsupported":
        out["dated"]["reason"] = reason(msg or "")
    now = make_resolver(case, False, py)
    (v2, msg2), secs2, err2 = timed(lambda: verdict(now, roots))
    out["current"] = {
        "verdict": v2 if err2 is None else "error",
        "seconds": secs2,
        "message": msg2 or err2,
    }
    if out["dated"]["verdict"] != "conflict":
        out["note"] = (
            "reported conflict not reproduced at the issue date; explain/repair/partition skipped"
        )
        return out

    expl, secs, err = timed(lambda: explain_conflict(dated, roots, max_calls=40))
    e: dict = {"seconds": secs, "error": err}
    if expl is not None:
        e |= {"core": list(expl.core), "core_size": len(expl.core), "minimum_cardinality": expl.minimum,
              "higher_order": expl.higher_order, "evidence_lines": len(expl.evidence)}  # fmt: skip
        e["core_is_unsat"] = verdict(dated, list(expl.core))[0] in ("conflict", "unsupported")
        e["core_inclusion_minimal"] = (
            all(
                verdict(dated, [x for x in expl.core if x != r])[0] == "resolvable"
                for r in expl.core
            )
            if len(expl.core) > 1
            else True
        )
        culprits = {
            m.group(1).lower()
            for ln in expl.evidence
            if (m := re.match(r"\s*([A-Za-z0-9._-]+): no version", ln))
        }
        reported = {
            m.group(1).lower().replace("_", "-")
            for ln in case["conflict_lines"]
            if (m := re.search(r"depends on ([A-Za-z0-9._-]+)", ln))
        }
        e["culprit_packages"] = sorted(culprits)
        e["culprit_agrees_with_report"] = (
            bool(culprits & reported) if culprits and reported else None
        )
    out["explain"] = e

    plans, secs, err = timed(lambda: repair_roots(
        dated, roots, strategy="minimal-change", versions_per_root=8, max_resolves=40, limit=8))  # fmt: skip
    r: dict = {"seconds": secs, "error": err}
    if plans is not None:
        cc = [p for p in plans if p.kind == "constraint-change"]
        r |= {"n_plans": len(plans), "n_constraint_plans": len(cc), "any_constraint_repair": bool(cc),
              "partition_offered": any(p.kind == "partition" for p in plans),
              "top_kind": plans[0].kind if plans else None,
              "top_changes": len(plans[0].changes) if plans else None,
              "min_changes_among_candidates": min((len(p.changes) for p in cc), default=None),
              "top_relaxes_user_constraint": any(c.relaxes for c in plans[0].changes) if plans else None,
              "top_cost": plans[0].cost if plans else None,
              "budget_exhausted": any("budget" in n for p in plans for n in p.notes),
              "validated_all": all(p.validated for p in plans)}  # fmt: skip
        r["unnecessary_changes_top"] = (
            r["top_changes"] - r["min_changes_among_candidates"]
            if r["top_kind"] == "constraint-change"
            and r["min_changes_among_candidates"] is not None
            else None
        )
    out["repair"] = r

    plan, secs, err = timed(lambda: partition(roots, dated, strategy="greedy"))
    out["partition"] = {"seconds": secs, "error": err,
                        "environments": len(plan.environments) if plan else None}  # fmt: skip
    if len(roots) <= 4:
        plan, secs, err = timed(lambda: partition(roots, dated, strategy="exact"))
        out["partition"] |= {"exact_environments": len(plan.environments) if plan else None,
                             "exact_seconds": secs}  # fmt: skip
    out["resolver_calls"] = dated.calls + now.calls
    return out


def main() -> None:
    cases_path, case_id, out_path = sys.argv[1:4]
    case = next(c for c in json.loads(Path(cases_path).read_text())["cases"] if c["id"] == case_id)
    t0 = time.perf_counter()
    try:
        result = evaluate(case)
    except Exception:
        result = {
            "id": case_id,
            "split": case["split"],
            "ecosystem": case["ecosystem"],
            "fatal": traceback.format_exc()[-800:],
        }
    result["wall_seconds"] = time.perf_counter() - t0
    result["peak_rss_mib_self"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    result["peak_rss_mib_children"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    Path(out_path).write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as cache:
        import os

        os.environ["ISORA_CACHE_DIR"] = cache
        main()

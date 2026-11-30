"""Summarize competitive_verdicts_*.json: agreement with Isora's verdict, per tool."""

from __future__ import annotations

import collections
import json
import statistics
import sys
from pathlib import Path


def main(path: str) -> None:
    d = json.loads(Path(path).read_text())
    rows = d["rows"]
    print(
        f"{path}: {len(rows)} evaluable cases (Isora verdict conflict/resolvable at issue date); tools: {d['tools']}"
    )
    for tool in ("pip", "uv", "pip-compile", "poetry"):
        ref_key = "isora_today" if tool == "poetry" else "isora_dated"
        c = collections.Counter()
        mism = []
        for r in rows:
            v = r[tool]["verdict"]
            ref = r[ref_key]
            if v in ("skipped", "timeout", "error"):
                c[v] += 1
            elif v == ref:
                c["agree"] += 1
            else:
                c["disagree"] += 1
                mism.append((r["id"], f"{tool}={v}", f"isora={ref}"))
        ran = c["agree"] + c["disagree"]
        print(f"\n{tool} (vs Isora {'today' if tool == 'poetry' else 'at date'}): {dict(c)}"
              + (f"  agreement on {ran} comparable cases: {100 * c['agree'] / ran:.0f}%" if ran else ""))  # fmt: skip
        for m in mism[:6]:
            print("   ", *m)
        secs = [r[tool]["seconds"] for r in rows if "seconds" in r[tool]]
        if secs:
            print(
                f"   time per case: median {statistics.median(secs):.1f}s p90 {sorted(secs)[int(0.9 * len(secs)) - 1]:.1f}s"
            )
    conf = [r for r in rows if r["isora_dated"] == "conflict" and r["pip"]["verdict"] == "conflict"]
    pl = [r["pip"]["explanation_lines"] for r in conf if r["pip"].get("explanation_lines")]
    ul = [r["uv"]["explanation_lines"] for r in conf if r["uv"].get("explanation_lines")]
    print(
        f"\nconflict-message size over {len(conf)} reproduced conflicts: pip 'conflict is caused by' lines median {statistics.median(pl) if pl else 'n/a'}, uv message lines median {statistics.median(ul) if ul else 'n/a'}"
    )


if __name__ == "__main__":
    main(sys.argv[1])

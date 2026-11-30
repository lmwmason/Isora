"""Render charts (pure-Python SVG, no dependencies) from raw result files.

Usage: python benchmarks/make_charts.py     -> docs/charts/*.svg
Charts are skipped (with a message) when their input result file does not exist.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

RES = Path(__file__).parent / "results"
OUT = Path(__file__).resolve().parents[1] / "docs" / "charts"
W, H, ML, MB, MT = 720, 360, 190, 40, 36


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;")


def hbar(
    title: str, rows: list[tuple[str, float]], unit: str, path: Path, log: bool = False
) -> None:
    vals = [v for _, v in rows]
    top = max(vals) if vals else 1
    h = MT + 28 * len(rows) + 30
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" font-family="sans-serif" font-size="12">',
           f'<rect width="{W}" height="{h}" fill="white"/>', f'<text x="10" y="22" font-size="14" font-weight="bold">{esc(title)}</text>']  # fmt: skip
    for i, (label, v) in enumerate(rows):
        y = MT + i * 28
        width = (
            (math.log10(max(v, 1e-9) / (min(vals) / 2)) / math.log10(top / (min(vals) / 2)))
            if log
            else v / top
        )
        svg.append(f'<text x="{ML - 8}" y="{y + 16}" text-anchor="end">{esc(label)}</text>')
        svg.append(
            f'<rect x="{ML}" y="{y + 3}" width="{max(1.0, width * (W - ML - 120)):.1f}" height="18" fill="#3b6ea5"/>'
        )
        svg.append(
            f'<text x="{ML + max(1.0, width * (W - ML - 120)) + 6:.1f}" y="{y + 17}">{v:.3g} {unit}</text>'
        )
    svg.append(
        f'<text x="10" y="{h - 8}" fill="#555">{"log scale; " if log else ""}source: {esc(path.stem)} raw results</text></svg>'
    )
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(svg))
    print("wrote", path)


def main() -> None:
    f = RES / "cli_startup.json"
    if f.exists():
        r = json.loads(f.read_text())["results"]
        hbar("CLI startup: median wall time (lower is better)",
             sorted(((k, v["median_s"] * 1000) for k, v in r.items()), key=lambda x: x[1]), "ms", OUT / "cli_startup.svg", log=True)  # fmt: skip
        hbar("CLI startup: median peak RSS", sorted(((k, v["peak_rss_mib_median"]) for k, v in r.items()), key=lambda x: x[1]), "MiB", OUT / "cli_memory.svg")  # fmt: skip
    f = RES / "corpus_heldout_v3.json"
    if f.exists():
        rs = json.loads(f.read_text())["results"]
        n = len(rs)
        rep = [x for x in rs if x.get("dated", {}).get("verdict") == "conflict"]
        ex = [x for x in rep if x.get("explain", {}).get("core")]
        rp = [x for x in rep if x.get("repair", {}).get("any_constraint_repair")]
        pa = [x for x in rep if x.get("partition", {}).get("environments")]
        hbar(f"Held-out corpus funnel ({n} real cases)",
             [("cases", n), ("conflict reproduced", len(rep)), ("explained (verified core)", len(ex)),
              ("valid single-env repair", len(rp)), ("partition into 2 envs", len(pa))], "cases", OUT / "corpus_funnel.svg")  # fmt: skip
    f = RES / "scaling_after_adjacency.json"
    if f.exists():
        rows = [
            r
            for r in json.loads(f.read_text())["analysis"]
            if r["layers"] == 10 and r["conflict_density"] == 0.0
        ]
        hbar("check_resolution time vs package count (10 layers)", [(f"{r['n']} packages", r["check_s"] * 1000) for r in rows], "ms", OUT / "scaling_check.svg", log=True)  # fmt: skip


if __name__ == "__main__":
    main()

"""Measure cold first-valid search before and after reusing a pip solution."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from repair_search_comparison import fixtures, trial


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-python", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--probe", nargs=3, metavar=("WHEELS", "EDITS", "UNRELATED"))
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None:
        parser.error("uv is required for the comparison control")
    if args.probe:
        path, edits, neutral = args.probe
        with tempfile.TemporaryDirectory(prefix="isora-speed-reference-") as scratch:
            roots, protected = fixtures(Path(scratch), int(edits), int(neutral))
        print(json.dumps(trial("isora", uv, Path(path), roots, protected, int(edits))))
        return
    if args.baseline_python is None or args.out is None or args.reps < 1:
        parser.error("--baseline-python, --out, and positive --reps are required")

    cases = {}
    with tempfile.TemporaryDirectory(prefix="isora-first-valid-") as tmp:
        for edits, neutral in ((1, 0), (3, 4), (4, 6)):
            label = f"{edits}-edits-{neutral}-unrelated"
            wheels = Path(tmp) / label
            roots, protected = fixtures(wheels, edits, neutral)
            runs = []
            for i in range(args.reps):
                python = {"before": str(args.baseline_python.absolute()), "after": sys.executable}
                order = ("before", "after") if i % 2 == 0 else ("after", "before")
                pair = {}
                for key in order:
                    cmd = [python[key], __file__, "--probe", str(wheels), str(edits), str(neutral)]
                    pair[key] = json.loads(subprocess.check_output(cmd, text=True, timeout=60))
                pair["uv_same_shortcut"] = trial(
                    "uv_relax_once", uv, wheels, roots, protected, edits
                )
                assert all(
                    row["pins"] == pair["before"]["pins"]
                    and row["changes"] == pair["before"]["changes"]
                    for row in pair.values()
                )
                runs.append(pair)
            cases[label] = runs

    data = {
        "baseline_commit": "96294df",
        "repetitions": args.reps,
        "uv": subprocess.check_output([uv, "--version"], text=True).strip(),
        "cases": cases,
    }
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

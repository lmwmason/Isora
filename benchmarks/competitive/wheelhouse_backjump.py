"""Measure how quickly a resolver recovers from a late, localized conflict."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from repair_search_comparison import Uv, build_wheel

from isora.resolver import IndexResolver, WheelhouseResolver


def fixture(size: int) -> tuple[dict[str, dict[str, list[str]]], list[str]]:
    noise = [f"m-noise-{i:02d}" for i in range(size)]
    index = {name: {"1": [], "2": []} for name in noise}
    index.update(
        {
            "a-root": {"1": [], "2": ["z-a", "z-b"]},
            "z-a": {v: ["z-b>=2"] for v in ("1", "2", "3")},
            "z-b": {"1": ["z-a==1"], "2": ["z-a==4"], "3": ["z-a==4"]},
        }
    )
    return index, ["a-root", *noise]


class CountingResolver(IndexResolver):
    attempts = 0

    def _expand(self, state, name):
        self.attempts += 1
        return super()._expand(state, name)


def run(size: int, reps: int, uv: str, wheels: Path, *, extras: bool = False) -> dict:
    index, roots = fixture(size)
    expected = {"a-root": "1", **dict.fromkeys(roots[1:], "2")}
    if extras:
        index["a-root"]["2"] = ["feature[bad]"]
        index["feature"] = {"1": ['z-a; extra == "bad"', 'z-b; extra == "bad"']}
        roots.append("feature")
        expected["feature"] = "1"
    for name, versions in index.items():
        for version, requires in versions.items():
            build_wheel(wheels, name, version, requires)
    attempts = []
    samples: dict[str, list[float]] = {"isora": [], "uv": []}
    for repeat in range(reps):
        for label in ("isora", "uv") if repeat % 2 == 0 else ("uv", "isora"):
            start = perf_counter()
            if label == "isora":
                result = WheelhouseResolver(wheels).resolve(roots)
                pins = {package.name: package.version for package in result.packages}
            else:
                pins = Uv(uv, wheels).resolve(roots)
            samples[label].append((perf_counter() - start) * 1000)
            if pins != expected:
                raise RuntimeError(f"{label} chose unexpected pins: {pins}")
        counted = CountingResolver(index)
        assert counted.resolve(roots).pins() == sorted(f"{n}=={v}" for n, v in expected.items())
        attempts.append(counted.attempts)
    return {
        "attempts": attempts,
        "samples_ms": samples,
        "median_ms": {label: median(values) for label, values in samples.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--noise", type=int, nargs="+", default=[8, 12])
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--extras", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None or args.reps < 1 or min(args.noise) < 0:
        parser.error("uv, positive repetitions, and non-negative branch counts are required")
    with TemporaryDirectory(prefix="isora-backjump-") as tmp:
        results = {
            size: run(size, args.reps, uv, Path(tmp) / str(size), extras=args.extras)
            for size in args.noise
        }
    args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

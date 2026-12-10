"""Compare cold wheelhouse resolution with the Python reader, the native reader and uv."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from repair_search_comparison import Uv
from wheelhouse_constraints import fixture

from isora.resolver import IndexConfig, PipResolver, WheelhouseResolver


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelscan", required=True, type=Path)
    parser.add_argument("--consumers", type=int, nargs="+", default=[32, 96, 192])
    parser.add_argument("--reps", type=int, default=31)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None or not args.wheelscan.is_file():
        parser.error("uv and the built wheelscan program are required")
    results = {}
    with TemporaryDirectory(prefix="isora-native-scan-") as tmp:
        for count in args.consumers:
            wheels = Path(tmp) / str(count)
            roots = fixture(wheels, count)
            expected = {**dict.fromkeys(roots, "1"), "shared": str(count * 3)}
            labels = ("Isora Python", "Isora native", "uv")
            runs: dict[str, list[float]] = {label: [] for label in labels}
            digests: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
            for i in range(args.reps):
                for label in labels[i % 3 :] + labels[: i % 3]:
                    start = perf_counter()
                    if label == "uv":
                        pins = Uv(uv, wheels).resolve(roots)
                    else:
                        if label == "Isora native":
                            os.environ["ISORA_WHEELSCAN"] = str(args.wheelscan)
                        else:
                            os.environ.pop("ISORA_WHEELSCAN", None)
                        result = WheelhouseResolver(wheels).resolve(roots)
                        pins = {p.name: p.version for p in result.packages}
                        digests[label] = sorted((p.name, p.hashes) for p in result.packages)
                    runs[label].append((perf_counter() - start) * 1000)
                    if pins != expected:
                        raise RuntimeError(f"{label} selected unexpected versions")
            if digests["Isora Python"] != digests["Isora native"]:
                raise RuntimeError("native and Python scans disagree on hashes")
            pip = PipResolver(IndexConfig(no_index=True, find_links=(str(wheels),)))
            pinned = [f"{name}=={version}" for name, version in expected.items()]
            if pip.resolve([*roots, *pinned]).pins() != sorted(pinned):
                raise RuntimeError("pip selected unexpected versions")
            results[count * 5] = {label: median(values) for label, values in runs.items()}
            print(count * 5, "wheels", {k: round(v, 2) for k, v in results[count * 5].items()})
    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

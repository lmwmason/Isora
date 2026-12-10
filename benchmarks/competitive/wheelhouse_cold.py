"""Compare cold local wheelhouse resolution with uv on cyclic dependency chains."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import shutil
from itertools import pairwise
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZIP_DEFLATED, ZipFile

from packaging.tags import sys_tags
from repair_search_comparison import Uv, build_wheel

from isora.resolver import WheelhouseResolver


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reps", default=7, type=int)
    parser.add_argument("--workers", default=4, type=int)
    parser.add_argument(
        "--start-method", choices=multiprocessing.get_all_start_methods(), default="spawn"
    )
    parser.add_argument("--deflated", action="store_true", help="compress fixture wheel entries")
    parser.add_argument("--wide", action="store_true", help="use wide fan-out and a late conflict")
    parser.add_argument(
        "--platform-wheels", action="store_true", help="add native wheels alongside universal ones"
    )
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None or args.reps < 1 or args.workers < 2:
        parser.error("uv, positive repetitions and at least two workers are required")
    ctx = multiprocessing.get_context(args.start_method)
    platform_tag = next((str(tag) for tag in sys_tags() if tag.platform != "any"), None)
    if args.platform_wheels and platform_tag is None:
        parser.error("this interpreter does not expose a platform-specific wheel tag")

    def write_wheels(wheels: Path, name: str, version: str, dependencies: tuple[str, ...]) -> None:
        build_wheel(wheels, name, version, dependencies)
        if args.platform_wheels and platform_tag is not None:
            build_wheel(wheels, name, version, dependencies, tag=platform_tag, purelib=False)

    results = {}
    with TemporaryDirectory(prefix="isora-cold-wheelhouse-") as tmp:
        for size in (300, 1500):
            wheels = Path(tmp) / str(size)
            names = [f"node-{i:04}" for i in range(size)]
            if args.wide:
                for name in names[1:-1]:
                    write_wheels(wheels, name, "1", ())
                write_wheels(wheels, names[-1], "1", (f"{names[0]}==1",))
                for version in ("1", "2"):
                    write_wheels(wheels, names[0], version, tuple(names[1:]))
            else:
                for name, child in pairwise(names):
                    write_wheels(wheels, name, "1", (child,))
                write_wheels(wheels, names[-1], "1", (f"{names[0]}==1",))
                write_wheels(wheels, names[0], "2", (names[1],))
            if args.deflated:
                for path in wheels.glob("*.whl"):
                    with ZipFile(path) as archive:
                        contents = [(name, archive.read(name)) for name in archive.namelist()]
                    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
                        for name, payload in contents:
                            archive.writestr(name, payload)
            expected = dict.fromkeys(names, "1")
            runs: dict[str, list[float]] = {"serial": [], "parallel": [], "uv": []}
            labels = tuple(runs)
            for i in range(args.reps):
                offset = i % len(labels)
                for label in labels[offset:] + labels[:offset]:
                    started = perf_counter()
                    if label == "uv":
                        pins = Uv(uv, wheels).resolve([names[0]])
                        elapsed = perf_counter() - started
                    else:
                        resolver = WheelhouseResolver(
                            wheels,
                            workers=args.workers if label == "parallel" else 1,
                            mp_context=ctx,
                        )
                        resolution = resolver.resolve([names[0]])
                        elapsed = perf_counter() - started
                        pins = {package.name: package.version for package in resolution.packages}
                        assert all(package.hashes for package in resolution.packages)
                    if pins != expected:
                        raise RuntimeError(
                            f"{label} chose unexpected pins on the {size}-wheel chain"
                        )
                    runs[label].append(elapsed)
            results[size] = {
                "runs_seconds": runs,
                "median_ms": {label: 1000 * median(values) for label, values in runs.items()},
            }
    args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

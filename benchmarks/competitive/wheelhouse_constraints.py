"""Compare cold wheelhouse resolution as many roots constrain one package."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from repair_search_comparison import Uv, build_wheel

from isora.resolver import IndexConfig, PipResolver, WheelhouseResolver


def fixture(wheels: Path, count: int, *, markers: bool = False) -> list[str]:
    versions = count * 4
    for version in range(1, versions + 1):
        build_wheel(wheels, "shared", str(version))
    if markers:
        build_wheel(wheels, "leaf", "1", ['addon; extra == "flag" and python_version >= "3.10"'])
        build_wheel(wheels, "addon", "1")
    roots = [f"consumer-{i:04}" for i in range(1, count + 1)]
    for i, root in enumerate(roots, 1):
        shared = f"shared>={i},<={versions - i}"
        requires = [shared]
        if markers:
            requires = [
                f'{shared}; python_version >= "3.10"',
                'leaf[flag]; python_version >= "3.10" and os_name != "nonexistent"',
                'missing; python_version < "3.10"',
            ]
        build_wheel(wheels, root, "1", requires)
    return roots


def measure(wheels: Path, count: int, repeats: int, uv: str) -> None:
    roots = fixture(wheels, count)
    versions = count * 4
    expected = {**dict.fromkeys(roots, "1"), "shared": str(versions - count)}
    samples: dict[str, list[float]] = {"Isora": [], "uv": []}
    for repeat in range(repeats):
        labels = ("Isora", "uv") if repeat % 2 == 0 else ("uv", "Isora")
        for label in labels:
            start = perf_counter()
            if label == "Isora":
                result = WheelhouseResolver(wheels).resolve(roots)
                pins = {pkg.name: pkg.version for pkg in result.packages}
            else:
                pins = Uv(uv, wheels).resolve(roots)
            samples[label].append((perf_counter() - start) * 1000)
            if pins != expected:
                raise RuntimeError(f"{label} selected unexpected versions")
    pip = PipResolver(IndexConfig(no_index=True, find_links=(str(wheels),)))
    pins_to_verify = [f"{name}=={version}" for name, version in expected.items()]
    if pip.resolve([*roots, *pins_to_verify]).pins() != sorted(pins_to_verify):
        raise RuntimeError("pip selected unexpected versions")
    for label, values in samples.items():
        print(f"{count} consumers, {versions} shared releases, {label}: {median(values):.2f} ms")


def measure_repeated(wheels: Path, repeats: int, uv: str, *, markers: bool = False) -> None:
    roots = fixture(wheels, 96, markers=markers)
    queries = [
        roots[:-6] + [root for bit, root in enumerate(roots[-6:]) if mask & (1 << bit)]
        for mask in range(64)
    ]
    extra_pins = {"leaf": "1", "addon": "1"} if markers else {}
    expected = [
        {
            **dict.fromkeys(query, "1"),
            **extra_pins,
            "shared": str(384 - roots.index(query[-1]) - 1),
        }
        for query in queries
    ]
    samples: dict[str, list[float]] = {"Isora": [], "uv": []}
    for repeat in range(repeats):
        labels = ("Isora", "uv") if repeat % 2 == 0 else ("uv", "Isora")
        for label in labels:
            resolver = WheelhouseResolver(wheels) if label == "Isora" else Uv(uv, wheels)
            start = perf_counter()
            for query, expected_pins in zip(queries, expected, strict=True):
                if isinstance(resolver, WheelhouseResolver):
                    result = resolver.resolve(query)
                    pins = {pkg.name: pkg.version for pkg in result.packages}
                else:
                    pins = resolver.resolve(query)
                if pins != expected_pins:
                    raise RuntimeError(f"{label} selected unexpected versions")
            samples[label].append((perf_counter() - start) * 1000)
    pip = PipResolver(IndexConfig(no_index=True, find_links=(str(wheels),)))
    for query, expected_pins in zip(queries[::15], expected[::15], strict=True):
        pinned = [f"{name}=={version}" for name, version in expected_pins.items()]
        if pip.resolve([*query, *pinned]).pins() != sorted(pinned):
            raise RuntimeError("pip selected unexpected versions")
    for label, values in samples.items():
        print(f"64 distinct queries, {label}: {median(values):.2f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consumers", type=int, nargs="+", default=[32, 96])
    parser.add_argument("--reps", type=int, default=7)
    parser.add_argument("--repeated", action="store_true", help="run 64 distinct queries")
    parser.add_argument(
        "--markers", action="store_true", help="include markers in repeated queries"
    )
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None or args.reps < 1 or min(args.consumers) < 1:
        parser.error("uv and positive consumer and repetition counts are required")
    if args.markers and not args.repeated:
        parser.error("--markers requires --repeated")
    with TemporaryDirectory(prefix="isora-constraints-") as tmp:
        if args.repeated:
            measure_repeated(Path(tmp), args.reps, uv, markers=args.markers)
            return
        for count in args.consumers:
            measure(Path(tmp) / str(count), count, args.reps, uv)


if __name__ == "__main__":
    main()

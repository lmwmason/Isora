"""Compare validated repair searches over the same offline wheelhouse."""

from __future__ import annotations

import argparse
import itertools
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import venv
from pathlib import Path
from statistics import median

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from isora.repair import repair_roots
from isora.resolver import CachedResolver, IndexConfig, PipResolver, Resolution, ResolvedPackage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installed_repair import checked, execute, install, inventory, pip_cmd  # noqa: E402
from repair_complexity import independent  # noqa: E402
from tests.fixtures.wheels import build_wheel  # noqa: E402


def fixtures(path: Path, conflicts: int, neutral: int) -> tuple[list[str], tuple[str, ...]]:
    metadata, roots, protected = independent(conflicts)
    for i in range(neutral):
        name = f"addon-{i:02}"
        metadata[name] = {"1": []}
        roots.append(f"{name}==1")
    for name, versions in metadata.items():
        for version, requires in versions.items():
            build_wheel(path, name, version, requires)
    return sorted(roots), protected


class Uv:
    def __init__(self, executable: str, path: Path) -> None:
        self.command = [
            executable, "--no-config", "--offline", "pip", "compile",
            "--no-index", "--no-build", "--no-header", "--no-annotate", "--find-links",
            str(path), "--python", sys.executable, "-",
        ]  # fmt: skip
        self.calls = 0

    def resolve(self, reqs: list[str]) -> dict[str, str] | None:
        self.calls += 1
        out = subprocess.run(
            self.command, input="\n".join(reqs) + "\n", text=True, capture_output=True, timeout=30
        )
        if out.returncode == 0:
            pins = [Requirement(line) for line in out.stdout.splitlines() if line.strip()]
            return {canonicalize_name(req.name): next(iter(req.specifier)).version for req in pins}
        if "No solution found" in out.stderr:
            return None
        raise RuntimeError(out.stderr)


def uv_search(
    resolver: Uv, roots: list[str], protected: tuple[str, ...], limit: int, *, shared: bool
) -> tuple[list[str], dict[str, str]]:
    initial = resolver.resolve(roots)
    if initial is not None:
        return roots, initial
    editable = {
        i: req.name
        for i, root in enumerate(roots)
        if (req := Requirement(root)).name not in protected
    }
    if shared:
        relaxed = resolver.resolve([editable.get(i, r) for i, r in enumerate(roots)])
        if relaxed is not None:
            changes = {
                i: name
                for i, name in editable.items()
                if not Requirement(roots[i]).specifier.contains(relaxed[name], prereleases=True)
            }
            result = [changes.get(i, r) for i, r in enumerate(roots)]
            if 0 < len(changes) <= limit:
                validated = resolver.resolve(result)
                if validated is not None:
                    return result, validated
    else:
        for size in range(1, limit + 1):
            for indices in itertools.combinations(editable, size):
                chosen = set(indices)
                candidate = [editable[i] if i in chosen else r for i, r in enumerate(roots)]
                validated = resolver.resolve(candidate)
                if validated is not None:
                    return candidate, validated
    raise RuntimeError("no repair within configured edit limit")


def trial(
    label: str,
    uv: str,
    wheels: Path,
    roots: list[str],
    protected: tuple[str, ...],
    edits: int,
    target: str | None = None,
) -> dict:
    index = IndexConfig(no_index=True, find_links=(str(wheels),))
    if label in {"isora", "isora_wheelhouse"}:
        # Direct roots are already known; protected roots in these fixtures have no alternatives.
        # Supply their pinned versions as the starting reference, as the installed workflow does.
        current = Resolution(
            (),
            tuple(ResolvedPackage(r.name, next(iter(r.specifier)).version)
                  for r in map(Requirement, roots)),
            {},
        )  # fmt: skip
        if label == "isora_wheelhouse":
            from isora.resolver import WheelhouseResolver

        start = time.perf_counter()
        backend = WheelhouseResolver(wheels) if label == "isora_wheelhouse" else PipResolver(index)
        cached = CachedResolver(backend)
        plans = repair_roots(
            cached, roots, current=current, protected=protected,
            include_partition=False, max_changes=edits, first_valid=True,
        )  # fmt: skip
        elapsed, calls = time.perf_counter() - start, cached.misses
        if not plans:
            raise RuntimeError("Isora did not find the fixture repair")
        result = list(plans[0].requirements)
        assert plans[0].resolution is not None
        pins = plans[0].resolution.pins()
    else:
        resolver = Uv(uv, wheels)
        start = time.perf_counter()
        result, uv_pins = uv_search(
            resolver, roots, protected, edits, shared=label == "uv_relax_once"
        )
        pins = [f"{name}=={version}" for name, version in sorted(uv_pins.items())]
        elapsed, calls = time.perf_counter() - start, resolver.calls
    after = {canonicalize_name(r.name): str(r.specifier) for r in map(Requirement, result)}
    changed = [r.name for r in map(Requirement, roots) if after[r.name] != str(r.specifier)]
    if len(changed) != edits or set(changed) & set(protected):
        raise RuntimeError(f"invalid edit count or protected change: {changed}")
    data = {"seconds": elapsed, "calls": calls, "changes": changed, "pins": pins}
    if target is None:
        reference_pins = PipResolver(index).resolve(result).pins()
        if reference_pins != pins:
            raise RuntimeError(
                f"{label} and pip selected different pins: "
                f"only {label}={sorted(set(pins) - set(reference_pins))}; "
                f"only pip={sorted(set(reference_pins) - set(pins))}"
            )
    else:
        start = time.perf_counter()
        install("pip" if label.startswith("isora") else "uv", target, wheels, pins, no_deps=True)
        checked(execute([*pip_cmd(target), "check"]))
        code = (
            "from importlib import import_module; "
            f"assert all(import_module(n.replace('-', '_')).__version__ == '2' for n in {changed!r})"
        )
        checked(execute([target, "-c", code]))
        data["verified_wall_seconds"] = elapsed + time.perf_counter() - start
        after = inventory(target)
        if any(
            after[req.name] != next(iter(req.specifier)).version for req in map(Requirement, pins)
        ):
            raise RuntimeError("verified environment did not contain the expected pins")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reps", default=3, type=int)
    parser.add_argument(
        "--pip-wheel", type=Path, help="also run the hard workload with preinstalled packages"
    )
    parser.add_argument(
        "--wheelhouse-resolver", action="store_true", help="also time the in-process wheelhouse"
    )
    parser.add_argument(
        "--wheelhouse-only",
        action="store_true",
        help="compare in-process Isora with the same uv strategy through 16 edits",
    )
    args = parser.parse_args()
    uv = shutil.which("uv")
    if not uv or args.reps < 1:
        parser.error("uv and at least one repetition are required")
    workloads = ((1, 0), (3, 4), (4, 6))
    labels = ("isora", "uv_enumeration", "uv_relax_once")
    if args.wheelhouse_only:
        workloads += ((8, 8), (16, 8))
        labels = ("isora_wheelhouse", "uv_relax_once")
    elif args.wheelhouse_resolver:
        labels += ("isora_wheelhouse",)
    cases = {}
    with tempfile.TemporaryDirectory(prefix="isora-search-") as tmp:
        if args.pip_wheel is not None:
            args.pip_wheel = args.pip_wheel.resolve()
        for edits, neutral in workloads:
            name = f"{edits}-edits-{neutral}-unrelated"
            wheels = Path(tmp) / name
            roots, protected = fixtures(wheels, edits, neutral)
            runs = []
            for repetition in range(args.reps):
                offset = repetition % len(labels)
                order = labels[offset:] + labels[:offset]
                row = {}
                for label in order:
                    target = None
                    if args.pip_wheel and edits == 4:
                        environment = Path(tmp) / f"target-{repetition}-{label}"
                        venv.EnvBuilder(with_pip=False).create(environment)
                        target = str(
                            environment
                            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                        )
                        install("uv", target, wheels, [str(args.pip_wheel)], no_deps=True)
                        shared = [f"group-{i:02}-shared==2" for i in range(1, edits + 1)]
                        install("uv", target, wheels, [*roots, *shared], no_deps=True)
                    row[label] = trial(label, uv, wheels, roots, protected, edits, target)
                if any(row[label]["pins"] != row[labels[0]]["pins"] for label in labels):
                    raise RuntimeError("competitors did not obtain the same verified pins")
                runs.append(row)
            cases[name] = {
                "direct_roots": len(roots), "min_edits": edits, "runs": runs,
                "median_seconds": {
                    label: median(row[label]["seconds"] for row in runs) for label in labels
                },
            }  # fmt: skip
    data = {
        "python": platform.python_version(), "platform": platform.platform(),
        "uv": subprocess.check_output([uv, "--version"], text=True).strip(),
        "cases": cases,
    }  # fmt: skip
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

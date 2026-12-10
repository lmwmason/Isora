"""Compare four installed-package health checks against known wheel metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import time
import venv
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.fixtures.wheels import build_wheel  # noqa: E402

# Each expected result follows from the active Requires-Dist entries below.
CASES = {
    "compatible-range": (("range", "lib1"), "healthy"),
    "incompatible-range": (("range", "lib2"), "broken"),
    "missing-direct": (("range",), "broken"),
    "exact-match": (("exact", "lib2"), "healthy"),
    "exact-mismatch": (("exact", "lib1"), "broken"),
    "inactive-marker": (("inactive",), "healthy"),
    "active-marker-missing": (("active",), "broken"),
    "inactive-extra": (("optional",), "healthy"),
    "transitive-compatible": (("top", "range", "lib1"), "healthy"),
    "transitive-incompatible": (("top", "range", "lib2"), "broken"),
    "incompatible-consumers": (("range", "exact", "lib2"), "broken"),
    "standalone": (("lib2",), "healthy"),
}
FIXTURES = {
    "lib1": ("bench-lib", "1.5", ()),
    "lib2": ("bench-lib", "2.0", ()),
    "range": ("bench-range", "1.0", ("bench-lib>=1,<2",)),
    "exact": ("bench-exact", "1.0", ("bench-lib==2",)),
    "inactive": ("bench-inactive", "1.0", ("bench-lib; python_version < '3.0'",)),
    "active": ("bench-active", "1.0", ("bench-lib; python_version >= '3.0'",)),
    "optional": ("bench-optional", "1.0", ('bench-lib; extra == "fast"',)),
    "top": ("bench-top", "1.0", ("bench-range==1",)),
}


def measure(command: list[str], root: Path, env: dict[str, str]) -> dict:
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            command, cwd=root, env=env, check=False, capture_output=True, text=True, timeout=30
        )
    except subprocess.TimeoutExpired:
        return {"verdict": "timeout", "seconds": time.perf_counter() - start}
    seconds = time.perf_counter() - start
    output = (proc.stdout + "\n" + proc.stderr).strip()
    if proc.returncode == 0:
        verdict = "healthy"
    elif proc.returncode == 1 and "bench-lib" in output.lower():
        verdict = "broken"
    else:
        verdict = "error"
    return {"verdict": verdict, "seconds": seconds, "exit_code": proc.returncode, "output": output}


def prepare_python(
    target: Path,
    uv: str,
    support: Path,
    fixtures: list[Path],
    env: dict[str, str],
    *,
    symlinks: bool = False,
) -> str:
    venv.EnvBuilder(with_pip=False, symlinks=symlinks).create(target)
    python = str(target / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    command = [
        uv, "pip", "install", "--python", python, "--no-index", "--no-deps",
        *map(str, sorted(support.glob("*.whl"))), *map(str, fixtures),
    ]  # fmt: skip
    subprocess.run(command, check=True, capture_output=True, env=env)
    return python


def run_suite(root: Path, support: Path, reps: int, baseline: Path | None = None) -> dict:
    wheels = {key: build_wheel(root / "wheels", *args) for key, args in FIXTURES.items()}
    py = Path(sys.executable).parent
    uv = str(py / "uv")
    pipdeptree = str(py / "pipdeptree")
    versions = {
        tool: subprocess.check_output(args, text=True).strip()
        for tool, args in {
            "isora": [str(py / "isora"), "--version"],
            "uv": [uv, "--version"],
            "pipdeptree": [pipdeptree, "--version"],
        }.items()
    }
    versions["pip"] = version("pip")
    env = {**os.environ, "PYTHONNOUSERSITE": "1"}
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    rand = random.Random(1234)
    cases = []
    for name, (packages, expected) in CASES.items():
        work = root / name
        fixtures = [wheels[p] for p in packages]
        python = prepare_python(work / "venv", uv, support, fixtures, env)
        (work / "pyproject.toml").write_text(
            '[project]\nname = "check-bench"\nversion = "0"\n', encoding="utf-8"
        )
        commands = {
            "isora": [python, "-m", "isora", "check", "--source", "installed", "--json"],
            "pip": [python, "-m", "pip", "check"],
            "uv": [uv, "pip", "check", "--python", python],
            "pipdeptree": [pipdeptree, "--python", python, "--warn", "fail", "--output", "text"],
        }
        if baseline is not None:
            base_python = prepare_python(work / "baseline", uv, baseline, fixtures, env)
            commands["isora_baseline"] = [base_python, *commands["isora"][1:]]
        runs = []
        for rep in range(reps):
            order = list(commands)
            rand.shuffle(order)
            run = {tool: measure(commands[tool], work, env) for tool in order}
            if baseline is not None:
                current = run["isora"]
                before = run["isora_baseline"]
                current["matches_baseline_report"] = all(
                    current.get(key) == before.get(key) and key in current
                    for key in ("exit_code", "output")
                )
            if rep > 0:
                for result in run.values():
                    if result["verdict"] == expected:
                        result.pop("output", None)
            runs.append(run)
        cases.append({"case": name, "packages": packages, "expected": expected, "runs": runs})
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "tools": versions,
        "fixtures": FIXTURES,
        "repetitions": reps,
        "order_seed": 1234,
        "cases": cases,
        "isora_wheel_sha256": {
            label: hashlib.sha256(next(folder.glob("isora-*.whl")).read_bytes()).hexdigest()
            for label, folder in (("isora", support), ("isora_baseline", baseline))
            if folder is not None
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--support-wheels", required=True, type=Path, help="Isora, packaging and pip wheels"
    )
    parser.add_argument("--baseline-wheels", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reps", type=int, default=5)
    args = parser.parse_args()
    support = args.support_wheels.resolve()
    baseline = args.baseline_wheels.resolve() if args.baseline_wheels else None
    for directory in (support, baseline):
        if directory is not None and any(
            len(list(directory.glob(f"{name}-*.whl"))) != 1
            for name in ("isora", "packaging", "pip")
        ):
            parser.error(f"{directory} must contain one wheel each for Isora, packaging and pip")
    if args.reps < 1:
        parser.error("--reps must be positive")
    with tempfile.TemporaryDirectory(prefix="isora-checks-") as tmp:
        result = run_suite(Path(tmp), support, args.reps, baseline)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

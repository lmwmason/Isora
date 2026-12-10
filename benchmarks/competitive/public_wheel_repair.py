"""Compare one-edit repairs on public wheels and verify application behavior."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from repair_search_comparison import trial
from repair_workloads import FASTAPI_TEST, WORKLOADS
from verified_repair import ROOTS, TEST

CASES = {
    "boto": (ROOTS, ("botocore",), TEST),
    "fastapi": (WORKLOADS["pydantic-v2-upgrade"]["roots"], ("pydantic",), FASTAPI_TEST),
}
METHODS = ("isora_wheelhouse", "isora", "uv_relax_once")


def run(case: str, wheels: Path, uv: str, reps: int) -> dict:
    roots, protected, probe = CASES[case]
    samples: dict[str, list[dict]] = {method: [] for method in METHODS}
    for i in range(reps):
        offset = i % len(METHODS)
        for method in METHODS[offset:] + METHODS[:offset]:
            samples[method].append(trial(method, uv, wheels, roots, protected, 1))
    pins = samples[METHODS[0]][0]["pins"]
    changes = samples[METHODS[0]][0]["changes"]
    if any(
        sample["pins"] != pins or sample["changes"] != changes
        for series in samples.values()
        for sample in series
    ):
        raise RuntimeError("methods chose different pins or edited different roots")
    with TemporaryDirectory(prefix="isora-public-repair-") as tmp:
        env = {**os.environ, "AWS_EC2_METADATA_DISABLED": "true"}
        target = Path(tmp) / "probe"
        subprocess.run(
            [uv, "--offline", "venv", "--python", sys.executable, str(target)], check=True
        )
        python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run(
            [
                uv,
                "--offline",
                "pip",
                "install",
                "--python",
                str(python),
                "--no-index",
                "--no-build",
                "--find-links",
                str(wheels),
                *pins,
            ],
            check=True,
        )
        subprocess.run([uv, "--offline", "pip", "check", "--python", str(python)], check=True)
        result = subprocess.check_output([str(python), "-c", probe], env=env, text=True).strip()
    return {
        "roots": roots,
        "protected": protected,
        "pins": pins,
        "edited_roots": changes,
        "application_probe": result,
        "wheel_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(wheels.glob("*.whl"))
        },
        "median_ms": {
            method: median(item["seconds"] for item in series) * 1000
            for method, series in samples.items()
        },
        "samples": samples,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, choices=CASES)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    parser.add_argument("--reps", type=int, default=9)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None or args.reps < 1 or not args.wheelhouse.is_dir():
        parser.error("uv, a local wheelhouse directory, and positive repetitions are required")
    data = {
        "case": args.case,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "uv": subprocess.check_output([uv, "--version"], text=True).strip(),
        **run(args.case, args.wheelhouse.resolve(), uv, args.reps),
    }
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

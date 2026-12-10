"""Compare pins and time for live-PyPI resolution: Isora's pip backend against uv."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
from pathlib import Path
from statistics import median
from tempfile import mkdtemp
from time import perf_counter

from packaging.markers import default_environment
from packaging.tags import sys_tags

from isora.resolver import PipResolver

CASES = {
    "requests": ["requests"],
    "flask": ["flask"],
    "fastapi+httpx": ["fastapi", "httpx"],
    "boto3": ["boto3"],
    "pandas+scikit-learn": ["pandas", "scikit-learn"],
    "uvicorn[standard]": ["uvicorn[standard]"],
    "django+drf": ["django", "djangorestframework"],
    "jupyterlab": ["jupyterlab"],
    "tensorflow": ["tensorflow"],
    "sqlalchemy+alembic": ["sqlalchemy", "alembic"],
    "pytest-plugins": ["pytest", "pytest-cov", "pytest-xdist", "hypothesis"],
}


def native_pins(program: Path, roots: list[str], cache: Path | None = None) -> list[str]:
    request = {
        "roots": roots,
        "env": default_environment(),
        "tags": [str(tag) for tag in sys_tags()],
        "python": platform.python_version(),
        "index": "https://pypi.org/simple",
        "cache": str(cache) if cache else None,
    }
    done = subprocess.run(
        [str(program)], input=json.dumps(request), capture_output=True, text=True, check=True
    )
    return sorted(f"{p['name']}=={p['version']}" for p in json.loads(done.stdout)["pins"])


def uv_pins(uv: str, roots: list[str], *, cached: bool = False) -> list[str]:
    done = subprocess.run(
        [uv, "pip", "compile", "-", "--no-header", "--no-annotate", "--quiet", "--only-binary", ":all:"]
        + ([] if cached else ["--no-cache"]),
        input="\n".join(roots), capture_output=True, text=True, check=True,
    )  # fmt: skip
    return sorted(line.strip().lower() for line in done.stdout.splitlines() if "==" in line)


def norm(pins: list[str]) -> list[str]:
    return sorted(pin.lower().replace("_", "-") for pin in pins)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--native", type=Path, help="built isora-remote-resolve program")
    parser.add_argument("--warm", action="store_true", help="let uv and the prototype keep caches")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None:
        parser.error("uv is required")
    pip = PipResolver()
    resolvers = {
        "Isora (pip)": lambda roots: pip.resolve(roots).pins(),
        "uv": lambda roots: uv_pins(uv, roots, cached=args.warm),
    }
    cache_dir = Path(mkdtemp(prefix="isora-remote-cache-")) if args.warm else None
    if args.native:
        resolvers["Isora native"] = lambda roots: native_pins(args.native, roots, cache_dir)
    labels = tuple(resolvers)
    results = {}
    for case, roots in CASES.items():
        if args.warm:  # one untimed pass fills every cache
            for label in labels:
                resolvers[label](roots)
        runs: dict[str, list[float]] = {label: [] for label in labels}
        pins: dict[str, list[str]] = {}
        agree = True
        for i in range(args.reps):
            for label in labels[i % len(labels) :] + labels[: i % len(labels)]:
                start = perf_counter()
                found = norm(resolvers[label](roots))
                runs[label].append((perf_counter() - start) * 1000)
                agree &= pins.setdefault(label, found) == found
        agree &= all(found == pins["uv"] for found in pins.values())
        results[case] = {"median_ms": {k: median(v) for k, v in runs.items()}, "same_pins": agree}
        print(case, {k: round(median(v)) for k, v in runs.items()}, "same pins:", agree)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

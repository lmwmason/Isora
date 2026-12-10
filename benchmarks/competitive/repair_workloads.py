"""Paired repair and verification timings on routine and higher-order projects."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from verified_repair import run

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.fixtures.wheels import build_wheel  # noqa: E402

FASTAPI_TEST = """import asyncio
import fastapi
import httpx
import pydantic

app = fastapi.FastAPI()
class Health(pydantic.BaseModel):
    status: str

@app.get("/health", response_model=Health)
async def health():
    return {"status": "ok"}

async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local") as client:
        response = await client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert "/health" in app.openapi()["paths"]
    print(fastapi.__version__, pydantic.__version__, httpx.__version__)

asyncio.run(main())
"""
WORKLOADS = {
    "add-httpx": {
        "roots": ["fastapi==0.100.0", "httpx==0.28.1", "pydantic==2.0.3"],
        "imports": ["fastapi", "pydantic", "httpx"],
        "test": FASTAPI_TEST,
        "expect_conflict": False,
    },
    "pydantic-v2-upgrade": {
        "roots": ["fastapi==0.99.1", "httpx==0.28.1", "pydantic==2.0.3"],
        "expected_core": ("fastapi==0.99.1", "pydantic==2.0.3"),
        "imports": ["fastapi", "pydantic", "httpx"],
        "test": FASTAPI_TEST,
        "protected": ("pydantic",),
    },
    "higher-order-plugins": {
        "roots": ["bench-plugin-a==1.0", "bench-plugin-b==1.0", "bench-plugin-c==1.0"],
        "imports": ["bench_plugin_a", "bench_plugin_b", "bench_plugin_c"],
        "test": (
            "import bench_plugin_a, bench_plugin_b, bench_plugin_c, bench_shared; "
            "assert bench_shared.__version__ == '3.0'; print(bench_shared.__version__)"
        ),
        "protected": ("bench-plugin-b", "bench-plugin-c"),
        "higher_order": True,
    },
}


def prepare(wheelhouse: Path, destination: Path) -> None:
    shutil.copytree(wheelhouse, destination)
    for number in (1, 2, 3):
        build_wheel(destination, "bench-shared", f"{number}.0")
    for suffix, excluded in (("a", 3), ("b", 2), ("c", 1)):
        build_wheel(destination, f"bench-plugin-{suffix}", "1.0", [f"bench-shared!={excluded}.0"])
    build_wheel(destination, "bench-plugin-a", "2.0", ["bench-shared>=3"])


def uv_verdict(uv: str, python: str, wheels: Path, roots: list[str], root: Path) -> dict:
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        command = [
            uv, "--no-config", "--offline", "pip", "compile", "--no-index", "--find-links",
            str(wheels), "--no-build", "--python", python, "-",
        ]  # fmt: skip
        start = time.perf_counter()
        result = subprocess.run(
            command, input="\n".join(roots) + "\n", capture_output=True, text=True,
            timeout=30, env={**os.environ, "UV_CACHE_DIR": tmp},
        )  # fmt: skip
        elapsed = time.perf_counter() - start
    output = (
        (result.stdout + result.stderr)
        .replace(str(wheels), "<wheelhouse>")
        .replace(python, "<python>")
    )
    return {
        "seconds": elapsed,
        "exit_code": result.returncode,
        "initial_verdict": "resolved" if result.returncode == 0 else "conflict"
        if "No solution found" in output else "error",
        "output": output,
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--baseline-python", type=Path)
    parser.add_argument("--probe", choices=WORKLOADS)
    parser.add_argument("--backend", choices=("auto", "uv"), default="auto")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--reps", default=3, type=int)
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(run(args.wheelhouse, backend=args.backend, **WORKLOADS[args.probe])))
        return
    if args.baseline_python is None or args.out is None or args.reps < 1:
        parser.error("--baseline-python, --out and at least one repetition are required")
    uv = shutil.which("uv")
    if uv is None:
        parser.error("uv must be on PATH")

    inputs = {}
    for wheel in sorted(args.wheelhouse.glob("*.whl")):
        with wheel.open("rb") as handle:
            inputs[wheel.name] = hashlib.file_digest(handle, "sha256").hexdigest()
    cases = {}
    with tempfile.TemporaryDirectory(prefix="isora-workloads-") as tmp:
        root = Path(tmp)
        wheels = root / "wheels"
        prepare(args.wheelhouse, wheels)
        for name, options in WORKLOADS.items():
            runs = []
            for rep in range(args.reps):
                labels = ("baseline", "optimized", "uv_install")
                offset = rep % len(labels)
                order = labels[offset:] + labels[:offset]
                pair = {"order": order}
                for label in order:
                    python = (
                        str(args.baseline_python.absolute())
                        if label == "baseline"
                        else sys.executable
                    )
                    backend = "uv" if label == "uv_install" else "auto"
                    command = [
                        python, __file__, "--probe", name, "--wheelhouse", str(wheels),
                        "--backend", backend,
                    ]  # fmt: skip
                    output = subprocess.check_output(command, text=True, cwd=root, timeout=120)
                    pair[label] = json.loads(output)
                pair["uv_resolve_only"] = uv_verdict(
                    uv, sys.executable, wheels, options["roots"], root
                )
                runs.append(pair)
            cases[name] = runs

    data = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "uv": subprocess.check_output([uv, "--version"], text=True).strip(),
        "baseline_commit": "c959c0a",
        "input_wheel_sha256": inputs,
        "cases": cases,
    }
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

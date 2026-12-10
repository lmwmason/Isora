"""Compare warm scalar RPC with two incompatible local package versions."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from pyisolate import ExtensionConfig, ExtensionManager, SandboxMode, SealedNodeExtension

from isora import Session
from isora.resolver import IndexConfig

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures.wheels import build_wheel

VERSIONS = ("1.0", "2.0")
REQUIREMENTS = [f"isora-bench-probe=={number}" for number in VERSIONS]
PROBE = "def probe(value):\n    return [__version__, abs(value)]\n"
EXTENSION = """from isora_bench_probe import probe

class ProbeNode:
    async def execute(self, value):
        return tuple(probe(value))

NODE_CLASS_MAPPINGS = {"Probe": ProbeNode}
"""


def measure_isora(root: Path, wheels: Path, calls: int, warmup: int) -> list[int]:
    samples = []
    index = IndexConfig(find_links=(str(wheels),), no_index=True)
    with Session(authorize_install=True, index=index, backend="uv",
                 cache_dir=root / "envs", call_timeout=30) as session:  # fmt: skip
        session.prepare(REQUIREMENTS)
        probes = [session.load(req, module="isora_bench_probe").probe for req in REQUIREMENTS]
        for i in range(warmup + calls):
            probe = probes[i % 2]
            start = time.perf_counter_ns()
            result = probe(-i)
            elapsed = time.perf_counter_ns() - start
            if result != [VERSIONS[i % 2], i]:
                raise RuntimeError(f"unexpected Isora result: {result!r}")
            if i >= warmup:
                samples.append(elapsed)
    return samples


async def measure_pyisolate(root: Path, calls: int, warmup: int) -> list[int]:
    manager = ExtensionManager(SealedNodeExtension, {"venv_root_path": str(root / "envs")})
    samples = []
    extensions = []
    try:
        for i, req in enumerate(REQUIREMENTS):
            name = f"bench_ext_{i}"
            module = root / name
            module.mkdir(parents=True)
            (module / "__init__.py").write_text(EXTENSION, encoding="utf-8")
            config = ExtensionConfig(
                name=name, module_path=str(module), isolated=True, dependencies=[req],
                apis=[], share_torch=False, share_cuda_ipc=False,
                sandbox_mode=SandboxMode.DISABLED, execution_model="sealed_worker",
            )  # fmt: skip
            extensions.append(manager.load_extension(config))
        probes = [extension.execute_node for extension in extensions]
        for i in range(warmup + calls):
            probe = probes[i % 2]
            start = time.perf_counter_ns()
            result = await probe("Probe", value=-i)
            elapsed = time.perf_counter_ns() - start
            if list(result) != [VERSIONS[i % 2], i]:
                raise RuntimeError(f"unexpected pyisolate result: {result!r}")
            if i >= warmup:
                samples.append(elapsed)
    finally:
        manager.stop_all_extensions()
    return samples


def summarize(samples: list[int]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "median_us": statistics.median(ordered) / 1000,
        "p99_us": ordered[min(len(ordered) - 1, len(ordered) * 99 // 100)] / 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=2000)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--seed-wheels", type=Path, required=True, help="wheelhouse for pyisolate")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.calls < 2 or args.warmup < 2 or args.reps < 1:
        parser.error("use at least two calls, two warm-up calls and one repetition")
    runs = []
    uv = subprocess.check_output(["uv", "--version"], text=True).strip()
    with tempfile.TemporaryDirectory(prefix="isora-pyisolate-") as tmp:
        root = Path(tmp)
        wheels = root / "wheels"
        for number in VERSIONS:
            build_wheel(wheels, "isora-bench-probe", number, body=PROBE)
        for wheel in args.seed_wheels.glob("*.whl"):
            shutil.copy(wheel, wheels)
        os.environ.update(UV_OFFLINE="1", UV_NO_INDEX="1", UV_FIND_LINKS=str(wheels))
        for rep in range(args.reps):
            run_root = root / str(rep)
            order = ["isora", "pyisolate"] if rep % 2 == 0 else ["pyisolate", "isora"]
            row = {}
            for tool in order:
                if tool == "isora":
                    samples = measure_isora(run_root / tool, wheels, args.calls, args.warmup)
                else:
                    samples = asyncio.run(
                        measure_pyisolate(run_root / tool, args.calls, args.warmup)
                    )
                row[tool] = summarize(samples)
            runs.append({"order": order, **row})
    data = {
        "isora": version("isora"),
        "pyisolate": version("pyisolate"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "uv": uv,
        "calls_per_tool": args.calls,
        "warmup_per_tool": args.warmup,
        "runs": runs,
    }
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

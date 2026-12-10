"""Time in-place repair after the same packages have already been installed."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import venv
from pathlib import Path

from packaging.requirements import Requirement
from repair_workloads import WORKLOADS, prepare

TOOLS = ("pip", "uv", "isora")
SEEDS = {
    "add-httpx": (None, None),
    "pydantic-v2-upgrade": ("fastapi==0.99.1", "fastapi==0.100.0"),
    "higher-order-plugins": ("bench-plugin-a==1.0", "bench-plugin-a==2.0"),
}


def execute(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, input=input_text, timeout=60)


def checked(result: subprocess.CompletedProcess) -> str:
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return result.stdout


def pip_cmd(python: str) -> list[str]:
    return [python, "-m", "pip", "--disable-pip-version-check"]


def install(backend: str, python: str, wheels: Path, roots: list[str], *, no_deps=False) -> None:
    if backend == "uv":
        cmd = ["uv", "--no-config", "--offline", "pip", "install", "--python", python, "--no-build"]
    else:
        cmd = [*pip_cmd(python), "install", "--no-compile", "--only-binary=:all:"]
    if no_deps:
        cmd.append("--no-deps")
    checked(execute([*cmd, "--no-index", "--find-links", str(wheels), "--quiet", *roots]))


def inventory(python: str) -> dict[str, str]:
    return json.loads(checked(execute([
        python, "-I", "-c",
        "import json; from importlib.metadata import distributions; "
        "print(json.dumps({d.metadata['Name'].lower(): d.version for d in distributions()}))",
    ])))  # fmt: skip


def detect(tool: str, python: str, directory: Path) -> bool:
    if tool == "isora":
        result = execute([
            python, "-m", "isora", "check", "--project", str(directory),
            "--source", "installed", "--json",
        ])  # fmt: skip
        if result.returncode in (0, 1):
            return bool(json.loads(result.stdout)["has_conflicts"])
    elif tool == "uv":
        result = execute(["uv", "--no-config", "pip", "check", "--python", python])
        if result.returncode in (0, 1):
            return result.returncode == 1
    else:
        result = execute([*pip_cmd(python), "check"])
        if result.returncode in (0, 1):
            return result.returncode == 1
    raise RuntimeError(result.stderr or result.stdout)


def resolve(tool: str, python: str, wheels: Path, roots: list[str]) -> list[str] | None:
    index = ["--no-index", "--find-links", str(wheels)]
    if tool == "uv":
        result = execute([
            "uv", "--no-config", "--offline", "pip", "compile", "--no-build",
            "--no-header", "--no-annotate", "--python", python, *index, "-",
        ], input_text="\n".join(roots) + "\n")  # fmt: skip
        if result.returncode == 0:
            return [str(Requirement(line)) for line in result.stdout.splitlines() if line.strip()]
        if "No solution found" in result.stderr:
            return None
    else:
        result = execute([
            *pip_cmd(python), "install", "--dry-run", "--ignore-installed", "--quiet",
            "--report", "-", "--only-binary=:all:", *index, *roots,
        ])  # fmt: skip
        if result.returncode == 0:
            return [
                f"{item['metadata']['name']}=={item['metadata']['version']}"
                for item in json.loads(result.stdout)["install"]
            ]
        if "ResolutionImpossible" in result.stderr:
            return None
    raise RuntimeError(result.stderr or result.stdout)


def write_manifest(path: Path, roots: list[str], protected: tuple[str, ...], wheels: Path) -> None:
    path.write_text(
        '[project]\nname = "installed-repair-bench"\nversion = "0"\n'
        f"dependencies = {json.dumps(roots)}\n"
        "[tool.isora]\noffline = true\n"
        f"protected = {json.dumps(protected)}\n"
        f"find-links = {json.dumps([wheels.as_posix()])}\n",
        encoding="utf-8",
    )


def probe(case: str, tool: str, directory: Path, wheels: Path) -> dict:
    options = WORKLOADS[case]
    roots = list(options["roots"])
    protected = tuple(options.get("protected", ()))
    manifest = directory / "pyproject.toml"
    python = sys.executable
    seconds = {}
    attempts = None
    total = start = time.perf_counter()
    broken = detect(tool, python, directory)
    seconds["detect"] = time.perf_counter() - start
    if broken != options.get("expect_conflict", True):
        raise RuntimeError(f"unexpected starting health verdict for {case}: {broken}")

    start = time.perf_counter()
    pins = []
    if broken and tool == "isora":
        from isora import Project

        project = Project(directory)
        current, _ = project.snapshot("installed")
        repair = next(p for p in project.repair(current=current) if p.kind == "constraint-change")
        assert repair.resolution is not None
        pins = repair.resolution.pins()
        roots = list(repair.requirements)
    elif broken:
        attempts = 0
        for index, root in enumerate(roots):
            req = Requirement(root)
            if req.name in protected or not req.specifier:
                continue
            candidate = list(roots)
            candidate[index] = req.name
            attempts += 1
            result = resolve(tool, python, wheels, candidate)
            if result is not None:
                roots, pins = candidate, result
                break
        if not pins:
            raise RuntimeError(f"no one-constraint repair for {case}")
    seconds["find_repair"] = time.perf_counter() - start

    start = time.perf_counter()
    if broken:
        install(tool, python, wheels, pins, no_deps=True)
        write_manifest(manifest, roots, protected, wheels)
    seconds["apply"] = time.perf_counter() - start

    start = time.perf_counter()
    checked(execute([*pip_cmd(python), "check"]))
    output = checked(execute([python, "-c", options["test"]])).strip()
    seconds["verify"] = time.perf_counter() - start
    wall = time.perf_counter() - total
    return {
        "initially_broken": broken, "applied_roots": sorted(roots), "candidate_attempts": attempts,
        "seconds": seconds, "wall_seconds": wall, "smoke_test_output": output,
        "installed_after": inventory(python),
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--support-wheels", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--probe", choices=WORKLOADS)
    parser.add_argument("--tool", choices=TOOLS)
    args = parser.parse_args()
    if args.probe and args.tool:
        print(json.dumps(probe(args.probe, args.tool, Path.cwd(), args.wheelhouse)))
        return
    if not args.support_wheels or not args.out or args.reps < 1:
        parser.error("--support-wheels, --out, and at least one repetition are required")

    support = sorted(args.support_wheels.glob("*.whl"))
    for name in ("isora", "packaging", "pip"):
        if len(list(args.support_wheels.glob(f"{name}-*.whl"))) != 1:
            parser.error(f"--support-wheels must contain one {name} wheel")
    cases = {}
    with tempfile.TemporaryDirectory(prefix="isora-installed-repair-") as tmp:
        root = Path(tmp)
        wheels = root / "wheels"
        prepare(args.wheelhouse, wheels)
        for name, options in WORKLOADS.items():
            starts = None
            runs = []
            for rep in range(args.reps):
                pair = {"order": TOOLS[rep % 3 :] + TOOLS[: rep % 3]}
                for tool in pair["order"]:
                    work = root / f"{name}-{rep}-{tool}"
                    target = work / "venv"
                    venv.EnvBuilder(with_pip=False).create(target)
                    python = str(
                        target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                    )
                    install("uv", python, wheels, list(map(str, support)), no_deps=True)
                    old, replacement = SEEDS[name]
                    seed = [replacement if req == old else req for req in options["roots"]]
                    install("uv", python, wheels, seed)
                    if old:
                        install("uv", python, wheels, [old], no_deps=True)
                    initial = inventory(python)
                    if starts is None:
                        starts = initial
                    if initial != starts:
                        raise RuntimeError(f"initial installed state differed for {name}")
                    write_manifest(
                        work / "pyproject.toml",
                        options["roots"],
                        tuple(options.get("protected", ())),
                        wheels,
                    )
                    cmd = [
                        python, __file__, "--probe", name, "--tool", tool, "--wheelhouse", str(wheels),
                    ]  # fmt: skip
                    output = subprocess.check_output(
                        cmd, cwd=work, text=True, timeout=120,
                        env={**os.environ, "ISORA_CACHE_DIR": str(work / "cache"),
                             "UV_CACHE_DIR": str(work / "uv-cache")},
                    )  # fmt: skip
                    pair[tool] = json.loads(output)
                runs.append(pair)
            cases[name] = {"installed_before": starts, "runs": runs}

    data = {
        "platform": platform.platform(), "python": platform.python_version(), "repetitions": args.reps,
        "uv": checked(execute(["uv", "--version"])).strip(),
        "support_wheel_sha256": {
            wheel.name: hashlib.sha256(wheel.read_bytes()).hexdigest() for wheel in support
        },
        "cases": cases,
    }  # fmt: skip
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

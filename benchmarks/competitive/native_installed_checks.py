"""Compare the native installed-wheel check with Isora and uv on shared fixtures."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from installed_checks import CASES, FIXTURES, ROOT, build_wheel, prepare_python

CHECK_ARGS = ["check", "--source", "installed", "--json"]


def run(
    binary: Path | None,
    support: Path,
    reps: int,
    uv: str,
    root: Path,
    *,
    discover: bool = False,
    launcher: bool = False,
    native_wheel: bool = False,
) -> dict:
    fixtures = {key: build_wheel(root / "wheels", *args) for key, args in FIXTURES.items()}
    dense = [
        build_wheel(
            root / "wheels",
            f"consumer-{i}",
            "1",
            ('bench-lib>=1,<2; python_version >= "3.10" and os_name != "nonexistent"',),
        )
        for i in range(500)
    ]
    cases = [
        (name, [fixtures[key] for key in keys], verdict) for name, (keys, verdict) in CASES.items()
    ]
    cases.append(("dense", [fixtures["lib1"], *dense], "healthy"))
    cycle = [
        build_wheel(root / "wheels", "cycle-a", "1", ("cycle-b",)),
        build_wheel(root / "wheels", "cycle-b", "1", ("cycle-a",)),
        build_wheel(root / "wheels", "cycle-self", "1", ("cycle-self",)),
    ]
    cases.append(("cycles", cycle, "healthy"))
    env = dict(os.environ)
    if discover:
        env = {key: value for key, value in env.items() if not key.startswith("PYTHON")}
    else:
        env["PYTHONPATH"] = str(ROOT / "src")
    data = {}
    for name, wheels, verdict in cases:
        work = root / name
        python = prepare_python(work / "venv", uv, support, wheels, env, symlinks=discover)
        (work / "pyproject.toml").write_text(
            '[project]\nname = "check-bench"\nversion = "0"\n', encoding="utf-8"
        )
        if launcher:
            installed = Path(python).with_name("isora.exe" if os.name == "nt" else "isora")
            if not native_wheel:
                assert binary is not None
                # This is a disposable benchmark environment.
                shutil.copyfile(binary, installed)
                shutil.copymode(binary, installed)
            native = [str(installed), *CHECK_ARGS]
        elif discover:
            native = [str(binary), "--python", python]
        else:
            context = subprocess.check_output(
                [
                    python,
                    "-c",
                    "import json,sysconfig; from packaging.markers import default_environment; "
                    "print(json.dumps([sysconfig.get_path('purelib'), default_environment()]))",
                ],
                env=env,
                text=True,
            )
            site, markers = json.loads(context)
            marker_file = work / "markers.json"
            marker_file.write_text(json.dumps(markers), encoding="utf-8")
            native = [str(binary), site, str(marker_file)]
        commands = {
            "native": native,
            "isora": [python, "-m", "isora", *CHECK_ARGS],
            "uv": [uv, "pip", "check", "--python", python],
        }
        samples: dict[str, list[float]] = {method: [] for method in commands}
        reference = None
        for i in range(reps):
            methods = list(commands)
            offset = i % len(methods)
            row = {}
            for method in methods[offset:] + methods[:offset]:
                start = perf_counter()
                result = subprocess.run(
                    commands[method],
                    cwd=work,
                    env={**env, "ISORA_BENCH_REQUIRE_NATIVE": "1"} if method == "native" else env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                samples[method].append((perf_counter() - start) * 1000)
                if result.returncode != (0 if verdict == "healthy" else 1):
                    raise RuntimeError(f"{name}/{method}: {result.stdout}\n{result.stderr}")
                row[method] = result.stdout
            reference = json.loads(row["isora"])
            if json.loads(row["native"]) != reference or (
                launcher and row["native"] != row["isora"]
            ):
                raise RuntimeError(f"{name}: native findings differ from {reference}")
            if name == "cycles" and [
                (item["kind"], item["package"]) for item in reference["findings"]
            ] != [("cycle", "cycle-a"), ("cycle", "cycle-self")]:
                raise RuntimeError("expected a two-package cycle and a self-cycle")
        data[name] = {"verdict": verdict, "report": reference, "samples_ms": samples}
    groups = {"health_fixtures": list(CASES), "dense": ["dense"]}
    return {
        "discover": discover,
        "launcher": launcher,
        "native_wheel": native_wheel,
        "uv": subprocess.check_output([uv, "--version"], text=True).strip(),
        "repetitions": reps,
        "cases": data,
        "median_ms": {
            group: {
                method: median(
                    value for case in names for value in data[case]["samples_ms"][method]
                )
                for method in ("native", "isora", "uv")
            }
            for group, names in groups.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument(
        "--support", required=True, type=Path, help="wheel directory with packaging"
    )
    parser.add_argument("--reps", type=int, default=9)
    parser.add_argument("--discover", action="store_true", help="discover the target venv in Rust")
    parser.add_argument("--launcher", action="store_true", help="benchmark the isora command")
    parser.add_argument(
        "--native-wheel", action="store_true", help="use the installed wheel launcher"
    )
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None or not args.support.is_dir() or args.reps < 1:
        parser.error("uv, a support wheel directory, and positive repetitions are required")
    if not args.native_wheel and (args.binary is None or not args.binary.is_file()):
        parser.error("provide a compiled --binary or use --native-wheel")
    launcher = args.launcher or args.native_wheel
    discover = args.discover or launcher
    if discover and not any(args.support.glob("isora-*.whl")):
        parser.error("--discover and --launcher require an Isora wheel in the support directory")
    with TemporaryDirectory(prefix="isora-native-check-") as tmp:
        data = run(
            args.binary.resolve() if args.binary else None,
            args.support.resolve(),
            args.reps,
            uv,
            Path(tmp),
            discover=discover,
            launcher=launcher,
            native_wheel=args.native_wheel,
        )
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

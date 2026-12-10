"""Matrix execution: isora matrix vs tox vs nox vs a manual venv loop (local wheels, no network).

Workload: 2 dependency versions (lib-x 1.0 / 2.0) x 1 Python, test = import the package.
Overlapping capability only (create isolated env per cell, install pins, run a command).
tox and nox are general automation tools and do far more; this measures only that overlap.

Reproduce:  python benchmarks/bench_matrix_tools.py --tools /tmp/competitors --reps 3
cold = no environments exist; warm = environments from the previous run are reused
(isora: environment cache; tox: .tox; nox: -r reuse).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures.wheels import build_wheel

PY = f"{sys.version_info.major}.{sys.version_info.minor}"


def timed(cmd, cwd, env) -> tuple[float, int]:
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    return time.perf_counter() - t0, p.returncode


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", default="/tmp/competitors")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--label", default="matrix_tools")
    args = ap.parse_args()
    tools = Path(args.tools) / "bin"
    scratch = Path(__file__).resolve().parents[1] / ".bench-tmp"
    scratch.mkdir(exist_ok=True)
    results: dict[str, dict[str, list[float]]] = {}
    isora = str(Path(sys.executable).parent / "isora")
    with tempfile.TemporaryDirectory(dir=scratch) as td:
        root = Path(td)
        wheels = root / "wheels"
        for v in ("1.0", "2.0"):
            build_wheel(wheels, "lib-x", v)
        base_env = {
            **os.environ,
            "PIP_NO_INDEX": "1",
            "PIP_FIND_LINKS": str(wheels),
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        }
        for rep in range(args.reps):
            proj = root / f"p{rep}"
            proj.mkdir()
            (proj / "pyproject.toml").write_text(
                f'[project]\nname="p"\nversion="0"\ndependencies=["lib-x"]\n[tool.isora]\noffline=true\nfind-links=["{wheels.as_posix()}"]\n'
            )
            (proj / "tox.ini").write_text(
                "[tox]\nskipsdist=true\nenvlist=lx1,lx2\n[testenv]\nskip_install=true\ndeps=\n    lx1: lib-x==1.0\n    lx2: lib-x==2.0\n"
                "commands=python -c 'import lib_x'\n"
            )
            env = {**base_env, "ISORA_CACHE_DIR": str(root / f"icache{rep}")}
            # isora
            cmd = [
                isora,
                "matrix",
                "--project",
                str(proj),
                "--python",
                PY,
                "--vary",
                "lib-x==1.0,2.0",
                "--import",
                "lib_x",
                "--allow-install",
                "--no-cache",
                "--json",
            ]
            c, rc = timed(cmd, proj, env)
            w, _ = timed(cmd, proj, env)
            cmd_cached = [c for c in cmd if c != "--no-cache"]
            timed(
                cmd_cached, proj, env
            )  # first run WITH caches populates resolution + result caches
            cached, _ = timed(cmd_cached, proj, env)  # second run is a true cache hit
            results.setdefault(
                "isora matrix", {"cold": [], "warm_envs": [], "warm_envs_and_results": []}
            )
            results["isora matrix"]["cold"].append(c)
            results["isora matrix"]["warm_envs"].append(w)
            results["isora matrix"]["warm_envs_and_results"].append(cached)
            # tox
            c, rc2 = timed([str(tools / "tox"), "-q"], proj, env)
            assert rc2 == 0 and rc == 0, (
                f"isora/tox failed (exit {rc}/{rc2}); timing would be invalid"
            )
            w, _ = timed([str(tools / "tox"), "-q"], proj, env)
            results.setdefault("tox", {"cold": [], "warm_envs": []})
            results["tox"]["cold"].append(c)
            results["tox"]["warm_envs"].append(w)
            # nox (same two cells; -R reuses venvs on the warm run)
            (proj / "noxfile.py").write_text(
                "import nox\n\n@nox.session(venv_backend='venv')\n"
                "@nox.parametrize('v', ['1.0', '2.0'])\ndef t(session, v):\n"
                "    session.install(f'lib-x=={v}')\n    session.run('python', '-c', 'import lib_x')\n"
            )
            nox_cmd = [str(tools / "nox"), "-s", "t", "-f", str(proj / "noxfile.py")]
            c, rc3 = timed(nox_cmd, proj, env)
            w, rc4 = timed([*nox_cmd, "-R"], proj, env)
            assert rc3 == 0 and rc4 == 0, f"nox failed (exit {rc3}/{rc4}); timing would be invalid"
            results.setdefault("nox", {"cold": [], "warm_envs": []})
            results["nox"]["cold"].append(c)
            results["nox"]["warm_envs"].append(w)
            # manual venv loop (what a script author would write)
            t0 = time.perf_counter()
            for v in ("1.0", "2.0"):
                d = proj / f"venv{v}"
                subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(d)], check=True)
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pip",
                        "--python",
                        str(d / "bin/python"),
                        "install",
                        "-q",
                        f"lib-x=={v}",
                    ],
                    check=True,
                    env=base_env,
                )
                subprocess.run([str(d / "bin/python"), "-c", "import lib_x"], check=True)
            results.setdefault("manual venv+pip loop", {"cold": []})["cold"].append(
                time.perf_counter() - t0
            )
            print(
                rep,
                {k: {kk: round(v[-1], 2) for kk, v in d.items()} for k, d in results.items()},
                "exit isora/tox",
                rc,
                rc2,
                flush=True,
            )
    summary = {
        t: {
            m: {"median_s": statistics.median(v), "min_s": min(v), "max_s": max(v), "n": len(v)}
            for m, v in d.items()
        }
        for t, d in results.items()
    }
    meta = {"python": sys.version.split()[0], "platform": platform.platform(), "reps": args.reps,
            "tox": subprocess.run([str(tools / "tox"), "--version"], capture_output=True, text=True).stdout.split()[0],
            "note": "nox sessions use venv_backend=venv, one parametrized session per cell"}  # fmt: skip
    path = Path(__file__).parent / "results" / f"{args.label}.json"
    path.write_text(json.dumps({"meta": meta, "raw": results, "summary": summary}, indent=1))
    print(json.dumps(summary, indent=1))
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()

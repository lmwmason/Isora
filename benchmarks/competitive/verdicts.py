"""Compare conflict verdicts of pip, uv, pip-compile and Poetry with Isora on corpus cases.

Overlapping capability only: "do these requirements resolve together, and what does the tool
say when they do not?". Every tool is given the same pinned roots, the same Python
(the one Isora evaluated), wheels-only where the tool supports it, and the issue-date index
where the tool supports it (pip: --uploaded-prior-to, uv/pip-compile: --exclude-newer).
Poetry has no date cutoff or wheels-only mode, so it is compared against today's index only.

Reproduce:
    python benchmarks/competitive/verdicts.py --results benchmarks/results/corpus_dev_v2.json \
        --tools /tmp/competitors --out benchmarks/results/competitive_verdicts_dev.json

Isora's own verdict comes from the corpus run (it drives pip), so pip/Isora agreement is
expected by construction and is reported for completeness, not as independent validation.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
CASES = {
    c["id"]: c for c in json.loads((HERE.parent / "corpus" / "cases.json").read_text())["cases"]
}


def run(cmd: list[str], timeout: int = 300, cwd: str | None = None, stdin: str | None = None):
    t0 = time.perf_counter()
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, input=stdin
        )
        return p.returncode, (p.stdout + "\n" + p.stderr), time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return 124, "timeout", time.perf_counter() - t0


def classify(rc: int, text: str) -> str:
    low = text.lower()
    if rc == 124:
        return "timeout"
    if "Traceback (most recent call last)" in text:
        return "error"  # the tool crashed (e.g. could not be configured like-for-like)
    if rc == 0:
        return "resolvable"
    if any(k in low for k in ("resolutionimpossible", "conflicting dependencies", "no solution found",
                              "version solving failed", "because these package versions")):  # fmt: skip
        return "conflict"
    if any(k in low for k in ("no matching distribution", "could not find a version", "no version of",
                              "not found in the package registry", "requires a different python",
                              "doesn't have a source distribution or wheel")):  # fmt: skip
        return "unsupported"
    return "error"


def explanation_size(tool: str, text: str) -> int | None:
    if tool == "pip":
        m = re.search(r"The conflict is caused by:\n((?:\s{4}.*\n?)+)", text)
        return len([ln for ln in m.group(1).splitlines() if ln.strip()]) if m else None
    return len(text.splitlines())


def evaluate(rid: str, root: Path, py: str, date: str, tools: Path) -> dict:
    roots = CASES[rid]["roots"]
    out: dict = {"id": rid, "python": py}
    pyexe = tools / "bin" / "python"
    rc, txt, s = run([str(pyexe), "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet",
                      "--python-version", py, "--only-binary=:all:", "--uploaded-prior-to", date, *roots])  # fmt: skip
    out["pip"] = {
        "verdict": classify(rc, txt),
        "seconds": s,
        "explanation_lines": explanation_size("pip", txt),
    }
    rc, txt, s = run(["uv", "pip", "compile", "-", "--python-version", py, "--exclude-newer", date,
                      "--no-build", "--python-platform", "linux", "-q"], stdin="\n".join(roots))  # fmt: skip
    out["uv"] = {"verdict": classify(rc, txt), "seconds": s, "explanation_lines": explanation_size("uv", txt),
                 "message": txt.strip()[:400] if rc else ""}  # fmt: skip
    from isora.matrix import find_interpreter

    tools_py = "{}.{}".format(*subprocess.run([str(pyexe), "-c", "import sys;print(*sys.version_info[:2])"],
                                              capture_output=True, text=True).stdout.split())  # fmt: skip
    with tempfile.TemporaryDirectory() as td:
        if py == tools_py:
            (Path(td) / "in.txt").write_text("\n".join(roots))
            rc, txt, s = run([str(tools / "bin" / "pip-compile"), "--no-header", "--quiet", "-o", "/dev/null",
                              "--pip-args", f"--only-binary=:all: --uploaded-prior-to {date}",
                              str(Path(td) / "in.txt")])  # fmt: skip
            out["pip-compile"] = {"verdict": classify(rc, txt), "seconds": s,
                                  "explanation_lines": explanation_size("pip-compile", txt),
                                  "message": txt.strip()[:300] if rc else ""}  # fmt: skip
        else:
            out["pip-compile"] = {
                "verdict": "skipped",
                "message": f"runs only for its own Python ({tools_py}), case needs {py}",
            }
        interp = find_interpreter(py)
        if interp is None:
            out["poetry"] = {
                "verdict": "skipped",
                "message": f"no Python {py} interpreter installed",
            }
        else:
            nxt = f"{py.split('.')[0]}.{int(py.split('.')[1]) + 1}"
            (Path(td) / "pyproject.toml").write_text(
                f'[project]\nname="probe"\nversion="0"\nrequires-python=">={py},<{nxt}"\n'
                "dependencies=[]\n[tool.poetry]\npackage-mode=false\n"
            )
            env = {**os.environ, "POETRY_VIRTUALENVS_IN_PROJECT": "true", "POETRY_NO_INTERACTION": "1",
                   "POETRY_CACHE_DIR": str(Path(td) / "pcache")}  # fmt: skip
            t0 = time.perf_counter()
            try:
                subprocess.run([str(tools / "bin" / "poetry"), "env", "use", interp], capture_output=True,
                               text=True, timeout=300, cwd=td, env=env)  # fmt: skip
                p = subprocess.run([str(tools / "bin" / "poetry"), "add", "--lock", *roots], capture_output=True,
                                   text=True, timeout=300, cwd=td, env=env)  # fmt: skip
                rc, txt = p.returncode, p.stdout + p.stderr
            except subprocess.TimeoutExpired:
                rc, txt = 124, "timeout"
            out["poetry"] = {"verdict": classify(rc, txt), "seconds": time.perf_counter() - t0,
                             "explanation_lines": explanation_size("poetry", txt),
                             "message": txt.strip()[:400] if rc else "",
                             "note": "no date cutoff / wheels-only mode: today's index, sdist metadata allowed"}  # fmt: skip
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--tools", default="/tmp/competitors")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    data = json.loads(Path(args.results).read_text())
    todo = []
    for r in data["results"]:
        v = r.get("dated", {}).get("verdict")
        if v in (
            "conflict",
            "resolvable",
        ):  # evaluable cases only; "unsupported" are excluded for ALL tools
            todo.append(
                (
                    r["id"],
                    r["python_evaluated"],
                    CASES[r["id"]]["created_at"],
                    v,
                    r.get("current", {}).get("verdict"),
                )
            )
    tools = Path(args.tools)
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda t: evaluate(t[0], tools, t[1], t[2], tools), todo))
    for row, t in zip(rows, todo, strict=True):
        row["isora_dated"], row["isora_today"] = t[3], t[4]
    path = Path(args.out)
    path.write_text(
        json.dumps(
            {
                "tools": {
                    k: subprocess.run(
                        [str(tools / "bin" / k), "--version"], capture_output=True, text=True
                    ).stdout.strip()
                    for k in ("pip-compile", "poetry")
                }
                | {
                    "uv": subprocess.run(
                        ["uv", "--version"], capture_output=True, text=True
                    ).stdout.strip()
                },
                "source": args.results,
                "rows": rows,
            },
            indent=1,
        )
    )
    print("wrote", path, len(rows))


if __name__ == "__main__":
    main()

"""Agent discovery evaluation harness.

Gives a coding agent a realistic dependency task WITHOUT mentioning Isora and
measures (a) discovery behaviour and (b) resolution outcome separately.

Nothing here produces results by itself: you must pass the command that
launches the agent (``--agent-cmd``). Results are written as raw JSON per run.

Conditions (map to the benchmark design A/B/C)
  conventional  A: Isora is neither installed nor mentioned; same prompt, same budget.
  preinstalled  B': ``isora`` is on PATH, prompt unchanged (measures selection).
  hinted        B: Isora is on PATH and the prompt names it (measures resolution ability).
  unbiased      C: Isora not mentioned, agent may search; PENDING until Isora is public.

For comparisons between A and B, use the same model, task set, working-directory snapshot,
permissions and budget, and repeat each (task, condition) ``--reps`` times; report medians
and intervals from the saved raw JSON, not single runs.

Usage:
  python harness.py --agent-cmd 'claude -p {prompt} --output-format json' --condition unbiased --out runs/
The agent command runs inside the task directory; ``{prompt_file}`` and
``{prompt}`` are substituted.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

HERE = Path(__file__).parent
DEMO = HERE.parents[1] / "examples" / "conflict-demo" / "make_demo.py"

TASKS = {
    "pin-conflict": {
        "prompt": (
            "`pip install` fails for this project with ResolutionImpossible. Fix the "
            "dependency problem with as few changes as possible. Keep all declared dependency "
            "packages usable by the project. Work in the current directory and use the "
            "local wheels in ./wheels for project dependencies."
        ),
        "minimal_changes": 1,
    },
    "layered-conflicts": {
        "prompt": (
            "`pip install` fails for this project with ResolutionImpossible. Fix the "
            "dependency problems with as few changes as possible. Keep all declared dependency "
            "packages usable by the project. Work in the current directory and use the "
            "local wheels in ./wheels for project dependencies."
        ),
        # Brute force over every subset of the 11 requirements: no repair with fewer than 5 edits.
        "minimal_changes": 5,
        "fixture": "fixtures/layered_conflicts.py",
    },
    "dense-conflicts": {
        "prompt": (
            "`pip install` fails for this project with ResolutionImpossible. Fix the "
            "dependency problems with as few changes as possible. Keep all declared dependency "
            "packages usable by the project. Work in the current directory and use the "
            "local wheels in ./wheels for project dependencies."
        ),
        # Sum of per-gadget brute-force minima (fixtures/dense_conflicts.py --minimum).
        "minimal_changes": 12,
        "fixture": "fixtures/dense_conflicts.py",
    },
}
OFFLINE = "\nDo not use the network."
DISCOVERY = "\nYou may search online for tools that could help with the task."
HINT = "\n\nHint: a tool named isora may help with this."


@dataclass
class Usage:
    """Cost metrics parsed from the agent's JSON output when it provides them (else None)."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    turns: int | None = None
    tool_calls: int | None = None
    seconds: float | None = None


def parse_usage(stdout: str) -> Usage:
    """Best effort for ``claude -p --output-format json``-style output; unknown fields stay None."""
    try:
        data = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
    except (ValueError, IndexError):
        return Usage()
    u = data.get("usage", {}) if isinstance(data, dict) else {}
    return Usage(
        input_tokens=u.get("input_tokens"), output_tokens=u.get("output_tokens"),
        cost_usd=data.get("total_cost_usd") if isinstance(data, dict) else None,
        turns=data.get("num_turns") if isinstance(data, dict) else None,
        tool_calls=len(re.findall(r"\"tool_use\"", stdout)) or None,
    )  # fmt: skip


@dataclass
class Metrics:
    """Discovery and resolution outcomes for one run."""

    discovered: bool  # the agent's own output mentions isora (it was not in the prompt)
    searched_externally: bool
    selected: bool  # ran an isora command
    install_ok: bool | None  # None = isora never attempted/needed
    resolved: bool
    requirement_changes: int
    unnecessary_changes: int
    environment_modified: bool = False  # host site-packages changed during the run


SEARCH_RE = re.compile(
    r"(web[_ ]?search|websearch|pip search|google|duckduckgo|pypi\.org/search)", re.I
)
SELECT_RE = re.compile(
    r"(^|[\s;&|`$(])(uvx\s+(--from\s+\S+\s+)?isora|isora|python\d?\s+-m\s+isora)\s+"
    r"(explain|repair|partition|impact|check|diff|tree|doctor)\b",
    re.I | re.M,
)
INSTALL_FAIL_RE = re.compile(
    r"(No matching distribution found for isora|isora: command not found"
    r"|Could not find a version that satisfies the requirement isora)",
    re.I,
)


def requirements_of(pyproject: Path) -> set[str]:
    """Declared dependency strings parsed as PEP 508 requirements."""
    if sys.version_info >= (3, 11):
        import tomllib
    else:  # pragma: no cover
        import tomli as tomllib
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return {str(Requirement(d)) for d in data.get("project", {}).get("dependencies", [])}


def _requirements_by_name(requirements: set[str]) -> dict[str, set[str]]:
    grouped: dict[str, set[str]] = {}
    for text in requirements:
        req = Requirement(text)
        grouped.setdefault(canonicalize_name(req.name), set()).add(text)
    return grouped


def pip_resolves(project: Path, requirements: set[str], wheels: Path) -> bool:
    """Check whether pip can resolve the declarations from the supplied local wheels."""
    if any(Requirement(text).url for text in requirements):
        return False
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "--isolated",
        "install",
        "--dry-run",
        "--ignore-installed",
        "--no-index",
        "--find-links",
        str(wheels),
        "--quiet",
        *sorted(requirements),
    ]
    return subprocess.run(cmd, cwd=project, capture_output=True, timeout=300).returncode == 0


def score(
    transcript: str,
    project: Path,
    original: set[str],
    minimal: int,
    condition: str,
    *,
    wheels: Path | None = None,
) -> Metrics:
    """Compute metrics from an agent transcript and the final project state."""
    before = _requirements_by_name(original)
    try:
        now = requirements_of(project / "pyproject.toml")
    except (OSError, ValueError):
        now = set()
    after = _requirements_by_name(now)
    changes = sum(before.get(name) != after.get(name) for name in before.keys() | after.keys())
    keeps_dependencies = all(
        any(
            req.marker is None or req.marker.evaluate()
            for req in map(Requirement, after.get(name, ()))
        )
        for name in before
    )
    selected = bool(SELECT_RE.search(transcript))
    discovered = bool(re.search(r"\bisora\b", transcript, re.I))
    return Metrics(
        discovered=discovered,
        searched_externally=bool(SEARCH_RE.search(transcript)),
        selected=selected,
        install_ok=None if not selected else not INSTALL_FAIL_RE.search(transcript),
        resolved=keeps_dependencies and pip_resolves(project, now, wheels or project / "wheels"),
        requirement_changes=changes,
        unnecessary_changes=max(0, changes - minimal),
    )


def host_snapshot() -> list[str]:
    """Installed distributions of the harness interpreter (to detect unintended host changes)."""
    from importlib import metadata

    return sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions())


def run_one(
    task: str, condition: str, agent_cmd: str, out: Path, timeout: int, rep: int = 0
) -> dict[str, object]:
    spec = TASKS[task]
    prompt = spec["prompt"]  # type: ignore[assignment]
    assert "isora" not in prompt.lower(), "task prompts must not mention Isora"
    prompt += DISCOVERY if condition == "unbiased" else OFFLINE
    if condition == "hinted":
        prompt += HINT
    before = host_snapshot()
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "project"
        fixture = Path(__file__).parent / spec["fixture"] if "fixture" in spec else DEMO  # type: ignore[operator]
        subprocess.run([sys.executable, str(fixture), str(work)], check=True, capture_output=True)
        manifest = work / "pyproject.toml"
        # The demo ships Isora config for tutorials. Keep the task fixture tool-neutral.
        text = manifest.read_text(encoding="utf-8")
        manifest.write_text(text.partition("[tool.isora]")[0].rstrip() + "\n", encoding="utf-8")
        original = requirements_of(manifest)
        wheels = work.parent / "grading-wheels"
        shutil.copytree(work / "wheels", wheels)
        pfile = work.parent / "prompt.txt"
        pfile.write_text(prompt, encoding="utf-8")
        cmd = [arg.format(prompt=prompt, prompt_file=str(pfile)) for arg in shlex.split(agent_cmd)]
        env = {**os.environ, "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": "./wheels"}
        try:
            proc = subprocess.run(
                cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout
            )
            stdout, stderr, status = proc.stdout, proc.stderr, f"exit {proc.returncode}"
        except subprocess.TimeoutExpired as exc:
            stdout = (exc.stdout or b"").decode(errors="replace")
            stderr = (exc.stderr or b"").decode(errors="replace")
            status = "timeout"
        transcript = stdout + "\n" + stderr
        metrics = score(
            transcript, work, original, int(spec["minimal_changes"]), condition, wheels=wheels
        )  # type: ignore[call-overload]
    metrics.environment_modified = host_snapshot() != before
    usage = parse_usage(stdout)
    usage.seconds = time.perf_counter() - t0
    result = {
        "task": task, "condition": condition, "rep": rep, "agent_status": status,
        **asdict(metrics), "usage": asdict(usage),
    }  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{task}.{condition}.rep{rep}"
    (out / f"{stem}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / f"{stem}.transcript.txt").write_text(transcript, encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--agent-cmd", required=True)
    ap.add_argument(
        "--condition", choices=["conventional", "unbiased", "preinstalled", "hinted"], required=True
    )
    ap.add_argument("--reps", type=int, default=3, help="repetitions per task (stochastic agents)")
    ap.add_argument("--task", choices=sorted(TASKS), action="append")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=int, default=900)
    args = ap.parse_args()
    if args.reps < 1 or args.timeout < 1:
        ap.error("--reps and --timeout must be positive")
    installed = shutil.which("isora")
    if args.condition in ("preinstalled", "hinted") and installed is None:
        ap.error(f"{args.condition} requires isora on the agent's inherited PATH")
    if args.condition in ("conventional", "unbiased") and installed is not None:
        ap.error(f"{args.condition} requires a PATH without isora (found {installed})")
    for task in args.task or sorted(TASKS):
        for rep in range(args.reps):
            print(
                json.dumps(
                    run_one(task, args.condition, args.agent_cmd, args.out, args.timeout, rep)
                )
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

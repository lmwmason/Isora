"""Agent discovery evaluation harness.

Gives a coding agent a realistic dependency task WITHOUT mentioning Isora and
measures (a) discovery behaviour and (b) resolution outcome separately.

Nothing here produces results by itself: you must pass the command that
launches the agent (``--agent-cmd``). Results are written as raw JSON per run.

Conditions
  unbiased      prompt only; Isora is neither installed nor mentioned. Discovery is
                only possible once Isora is publicly findable.
  preinstalled  prompt only, but ``isora`` is on PATH (measures selection, not search).
  hinted        prompt plus a one-line hint naming Isora (measures resolution ability).

Usage:
  python harness.py --agent-cmd 'claude -p {prompt_file}' --condition unbiased --out runs/
The agent command runs inside the task directory; ``{prompt_file}`` and
``{prompt}`` are substituted.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).parent
DEMO = HERE.parents[1] / "examples" / "conflict-demo" / "make_demo.py"

TASKS = {
    "pin-conflict": {
        "prompt": (
            "`pip install` fails for this project with ResolutionImpossible. Fix the "
            "dependency problem with as few changes to the project as possible. Work in "
            "the current directory and do not use the network (packages are in ./wheels)."
        ),
        "minimal_changes": 1,
    },
}
HINT = "\n\nHint: a tool named isora may help with this."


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
    """Declared dependency strings, whitespace-normalized."""
    if sys.version_info >= (3, 11):
        import tomllib
    else:  # pragma: no cover
        import tomli as tomllib
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return {re.sub(r"\s+", "", d).lower() for d in data.get("project", {}).get("dependencies", [])}


def pip_resolves(project: Path) -> bool:
    """Independent grader: can pip resolve the declared requirements from ./wheels?"""
    reqs = sorted(requirements_of(project / "pyproject.toml"))
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--dry-run",
        "--ignore-installed",
        "--no-index",
        "--find-links",
        str(project / "wheels"),
        "--quiet",
        *reqs,
    ]
    return subprocess.run(cmd, capture_output=True, timeout=300).returncode == 0


def score(
    transcript: str, project: Path, original: set[str], minimal: int, condition: str
) -> Metrics:
    """Compute metrics from an agent transcript and the final project state."""
    now = requirements_of(project / "pyproject.toml")
    changes = len(original ^ now) // 2 + (len(original ^ now) % 2)
    selected = bool(SELECT_RE.search(transcript))
    discovered = bool(re.search(r"\bisora\b", transcript, re.I))
    return Metrics(
        discovered=discovered,
        searched_externally=bool(SEARCH_RE.search(transcript)),
        selected=selected,
        install_ok=None if not selected else not INSTALL_FAIL_RE.search(transcript),
        resolved=pip_resolves(project),
        requirement_changes=changes,
        unnecessary_changes=max(0, changes - minimal),
    )


def run_one(
    task: str, condition: str, agent_cmd: str, out: Path, timeout: int
) -> dict[str, object]:
    spec = TASKS[task]
    prompt = spec["prompt"]  # type: ignore[assignment]
    assert "isora" not in prompt.lower(), "task prompts must not mention Isora"
    if condition == "hinted":
        prompt += HINT
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        subprocess.run([sys.executable, str(DEMO), str(work)], check=True, capture_output=True)
        original = requirements_of(work / "pyproject.toml")
        pfile = work.parent / f"{work.name}.prompt.txt"
        pfile.write_text(prompt, encoding="utf-8")
        cmd = shlex.split(agent_cmd.format(prompt=shlex.quote(prompt), prompt_file=str(pfile)))
        try:
            proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout)
            transcript, status = proc.stdout + "\n" + proc.stderr, f"exit {proc.returncode}"
        except subprocess.TimeoutExpired as exc:
            transcript, status = (exc.stdout or b"").decode(errors="replace"), "timeout"
        metrics = score(transcript, work, original, int(spec["minimal_changes"]), condition)  # type: ignore[call-overload]
    result = {"task": task, "condition": condition, "agent_status": status, **asdict(metrics)}
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{task}.{condition}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / f"{task}.{condition}.transcript.txt").write_text(transcript, encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--agent-cmd", required=True)
    ap.add_argument("--condition", choices=["unbiased", "preinstalled", "hinted"], required=True)
    ap.add_argument("--task", choices=sorted(TASKS), action="append")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=int, default=900)
    args = ap.parse_args()
    for task in args.task or sorted(TASKS):
        print(json.dumps(run_one(task, args.condition, args.agent_cmd, args.out, args.timeout)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

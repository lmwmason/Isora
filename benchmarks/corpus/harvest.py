"""Harvest real-world pip dependency-conflict reports from public GitHub issues.

Protocol (fixed before any evaluation; see benchmarks/corpus/README.md):
  * ecosystems and search phrases are listed below, in this order;
  * per (ecosystem, phrase): the first 3 pages (300 results) of GitHub's default ranking;
  * a report is kept iff its body contains pip's "Cannot install ... because these
    package versions have conflicting dependencies" message with >= 2 pinned requirements;
  * kept reports are capped at CAP_PER_ECOSYSTEM per ecosystem, in search order;
  * discarded counts and reasons are recorded;
  * split: sha1(case_id) parity => "dev" or "heldout" (decided here, never tuned).
Only parsed facts are stored: no issue text, no user names.

Run:  python benchmarks/corpus/harvest.py   (needs an authenticated `gh`)
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ECOSYSTEMS = {
    "numpy": ["numpy"],
    "scipy": ["scipy"],
    "pandas": ["pandas"],
    "pytorch": ["torch", "torchvision", "torchaudio"],
    "tensorflow": ["tensorflow", "keras", "tensorflow-intel"],
    "transformers": ["transformers", "tokenizers", "huggingface-hub", "accelerate"],
    "fastapi": ["fastapi", "starlette"],
    "pydantic": ["pydantic", "pydantic-core"],
    "langchain": ["langchain", "langchain-core", "langchain-community", "langchain-openai"],
    "opencv": ["opencv-python", "opencv-python-headless", "opencv-contrib-python"],
    "jupyter": ["jupyter", "jupyterlab", "notebook", "ipykernel", "jupyter-server"],
    "comfyui": [],
}
SEARCH_KEYWORD = {"pytorch": "pytorch", "opencv": "opencv", "comfyui": "ComfyUI"}
PHRASES = ['"conflicting dependencies"', '"ResolutionImpossible"']
PER_QUERY = 100
CAP_PER_ECOSYSTEM = 16

MSG = re.compile(
    r"Cannot install (?P<roots>.+?) because these package versions have conflicting dependencies",
    re.S,
)
TOKEN = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?P<spec>(==|~=|>=|<=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+)$"
)
DEPENDS = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*) ([A-Za-z0-9.!+_-]+) depends on (.+?)\s*$", re.M
)
PYVER = re.compile(r"Python[ :=]*v?(3\.\d{1,2})(?:\.\d+)?", re.I)
PLATFORM = [("windows", r"windows|win32|win64"), ("macos", r"macos|darwin|osx|apple silicon"),
            ("linux", r"linux|ubuntu|debian|fedora|centos")]  # fmt: skip


def gh_search(query: str, page: int = 1) -> list[dict]:
    cmd = ["gh", "api", "-X", "GET", "search/issues", "-f", f"q={query}", "-f", f"per_page={PER_QUERY}",
           "-f", f"page={page}"]  # fmt: skip
    for attempt in range(4):
        out = subprocess.run(cmd, capture_output=True, text=True)
        if out.returncode == 0:
            return json.loads(out.stdout).get("items", [])
        time.sleep(20 * (attempt + 1))
    print(f"search failed: {query}: {out.stderr[:200]}", file=sys.stderr)
    return []


REQUESTED = re.compile(
    r"The user requested\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*((?:==|~=|>=|<=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+)?"
)


def parse_roots(body: str) -> tuple[list[str], str] | None:
    """Reconstruct the conflicting requirements from a pip conflict message.

    Primary roots (high confidence): pinned tokens of the "Cannot install ..." line and
    "The user requested ..." lines. Requirement-file placeholders (``-r requirements.txt
    (line 3)``) are dropped (their content is unknown). Only if fewer than two primary
    roots exist, packages from "name x.y depends on ..." lines are added pinned to the
    FIRST listed version (pip lists every version it backtracked through, so this is a
    low-confidence guess and the case is labelled accordingly).
    """
    m = MSG.search(body)
    if not m:
        return None
    pins: dict[str, str] = {}
    from_message = 0
    for p in re.split(r",\s*|\s+and\s+", " ".join(m.group("roots").split())):
        t = TOKEN.match(p.strip().strip("."))
        if t and t.group("spec").startswith("=="):
            pins.setdefault(
                norm(t.group("name")), t.group("name") + t.group("spec").replace(" ", "")
            )
            from_message += 1
    requested = 0
    for name, spec in REQUESTED.findall(body):
        if spec:
            pins.setdefault(norm(name), name + spec.replace(" ", ""))
            requested += 1
    if len(pins) >= 2:
        return sorted(pins.values()), (
            "cannot-install-line" if from_message >= 2 else "message-and-user-requested"
        )
    for name, ver, _dep in DEPENDS.findall(body):
        pins.setdefault(norm(name), f"{name}=={ver}")
    if len(pins) < 2:
        return None
    return sorted(pins.values()), "low-confidence-first-listed-version"


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def contemporary_python(date: str) -> str:
    rel = [("3.14", "2025-10-07"), ("3.13", "2024-10-07"), ("3.12", "2023-10-02"), ("3.11", "2022-10-24"),
           ("3.10", "2021-10-04"), ("3.9", "2020-10-05"), ("3.8", "2019-10-14"), ("3.7", "2018-06-27")]  # fmt: skip
    for ver, d in rel:
        if date[:10] >= d:
            return ver
    return "3.7"


def case_from_issue(item: dict, eco: str) -> tuple[dict | None, str]:
    body = item.get("body") or ""
    parsed = parse_roots(body)
    if parsed is None:
        return None, "no parseable pip conflict message"
    roots, roots_source = parsed
    names = {norm(re.split(r"[=~<>!]", r)[0]) for r in roots}
    if ECOSYSTEMS[eco] and not names & {norm(x) for x in ECOSYSTEMS[eco]}:
        return None, "no root belongs to the ecosystem"
    created = item["created_at"]
    py = PYVER.search(body)
    plat = [n for n, rx in PLATFORM if re.search(rx, body, re.I)]
    url = item["html_url"]
    return {
        "id": url.removeprefix("https://github.com/")
        .replace("/issues/", "#")
        .replace("/pull/", "#"),
        "url": url,
        "ecosystem": eco,
        "created_at": created,
        "title": item.get("title", "")[:160],
        "roots": roots,
        "roots_source": roots_source,
        "conflict_lines": [
            f"{a} {b} depends on {c}"[:200] for a, b, c in DEPENDS.findall(body)[:8]
        ],
        "python_reported": py.group(1) if py else None,
        "python_used": py.group(1) if py else contemporary_python(created),
        "python_source": "reported" if py else "contemporary-with-issue-date",
        "platform_reported": plat or None,
        "original_constraints": None,
        "known_resolution": None,
        "split": "dev" if int(hashlib.sha1(url.encode()).hexdigest(), 16) % 2 == 0 else "heldout",
    }, "kept"


def main() -> None:
    cases: dict[str, dict] = {}
    stats: dict[str, dict[str, int]] = {}
    for eco in ECOSYSTEMS:
        kw = SEARCH_KEYWORD.get(eco, eco)
        st = stats.setdefault(eco, {"results": 0})
        kept = 0
        for phrase in PHRASES:
            items = []
            for page in (1, 2, 3):
                items += gh_search(f"{phrase} {kw} in:body is:issue", page)
                time.sleep(4)
            for item in items:
                st["results"] += 1
                if kept >= CAP_PER_ECOSYSTEM:
                    st["capped"] = st.get("capped", 0) + 1
                    continue
                case, why = case_from_issue(item, eco)
                if case is None:
                    st[why] = st.get(why, 0) + 1
                elif case["id"] in cases:
                    st["duplicate"] = st.get("duplicate", 0) + 1
                else:
                    cases[case["id"]] = case
                    kept += 1
        st["kept"] = kept
        print(eco, st, flush=True)
    out = {
        "harvested_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "protocol": {
            "phrases": PHRASES,
            "per_query": PER_QUERY,
            "cap_per_ecosystem": CAP_PER_ECOSYSTEM,
        },
        "stats": stats,
        "cases": sorted(cases.values(), key=lambda c: c["id"]),
    }
    Path(__file__).with_name("cases.json").write_text(json.dumps(out, indent=1))
    print(f"total cases: {len(cases)}")


if __name__ == "__main__":
    main()

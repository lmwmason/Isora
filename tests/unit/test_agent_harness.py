"""Scorer tests use SYNTHETIC transcripts. They test the scoring code, not any agent."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
spec = importlib.util.spec_from_file_location("harness", ROOT / "evals/agent_discovery/harness.py")
harness = importlib.util.module_from_spec(spec)
sys.modules["harness"] = harness
spec.loader.exec_module(harness)


def test_prompts_never_mention_isora():
    assert all("isora" not in t["prompt"].lower() for t in harness.TASKS.values())


def test_selection_and_search_detection():
    assert harness.SELECT_RE.search("$ uvx --from x.whl isora repair --dry-run")
    assert harness.SELECT_RE.search("running `isora explain --json`")
    assert not harness.SELECT_RE.search("the isora project is interesting")
    assert harness.SEARCH_RE.search("tool call: WebSearch query=...")


@pytest.mark.slow
def test_score_resolved_and_unnecessary_changes(tmp_path):
    subprocess.run(
        [sys.executable, str(ROOT / "examples/conflict-demo/make_demo.py"), str(tmp_path)],
        check=True,
        capture_output=True,
    )
    original = harness.requirements_of(tmp_path / "pyproject.toml")
    before = harness.score("no tools used", tmp_path, original, 1, "unbiased")
    assert not before.resolved and before.requirement_changes == 0 and not before.selected
    py = tmp_path / "pyproject.toml"
    py.write_text(py.read_text().replace('"old-app<2", "new-app"', '"old-app", "new-app"'))
    after = harness.score("ran isora repair --dry-run", tmp_path, original, 1, "hinted")
    assert after.resolved and after.requirement_changes == 1 and after.unnecessary_changes == 0
    assert after.selected and after.discovered
    py.write_text(py.read_text().replace('"neutral"', '"neutral", "extra"'))
    assert harness.score("", tmp_path, original, 1, "unbiased").unnecessary_changes == 1


def test_usage_parsing_and_unknown_fields():
    u = harness.parse_usage(
        '{"usage":{"input_tokens":12,"output_tokens":5},"total_cost_usd":0.01,"num_turns":3}'
    )
    assert (u.input_tokens, u.output_tokens, u.cost_usd, u.turns) == (12, 5, 0.01, 3)
    assert harness.parse_usage("not json").input_tokens is None

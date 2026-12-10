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


@pytest.mark.slow
def test_run_preserves_prompt_arguments_and_parses_stdout(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch path"
    scratch.mkdir()
    monkeypatch.setattr(harness.tempfile, "tempdir", str(scratch))
    script = tmp_path / "stub agent.py"
    script.write_text(
        "from pathlib import Path\n"
        "import os, sys\n"
        "assert Path(sys.argv[1]).read_text() == sys.argv[2]\n"
        "assert 'Do not use the network.' in sys.argv[2]\n"
        "assert 'Hint:' in sys.argv[2]\n"
        "assert os.environ['PIP_NO_INDEX'] == '1'\n"
        "assert os.environ['PIP_FIND_LINKS'] == './wheels'\n"
        "project = Path('pyproject.toml')\n"
        "assert 'isora' not in project.read_text()\n"
        "project.write_text(project.read_text().replace('old-app<2', 'old-app'))\n"
        "print('ran isora repair')\n"
        'print(\'{"total_cost_usd": 0.0, "num_turns": 1}\')\n'
        "print('diagnostic', file=sys.stderr)\n",
        encoding="utf-8",
    )
    out = tmp_path / "results"
    import shlex

    cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(script))} {{prompt_file}} {{prompt}}"
    result = harness.run_one("pin-conflict", "hinted", cmd, out, 30)
    assert result["agent_status"] == "exit 0"
    assert result["resolved"] and result["selected"]
    assert result["usage"]["turns"] == 1
    assert "diagnostic" in next(out.glob("*.transcript.txt")).read_text(encoding="utf-8")
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("condition,executable", [("conventional", "isora"), ("hinted", None)])
def test_preflight_rejects_wrong_path(tmp_path, monkeypatch, capsys, condition, executable):
    monkeypatch.setattr(harness.shutil, "which", lambda _: executable)
    monkeypatch.setattr(
        sys,
        "argv",
        ["harness", "--condition", condition, "--agent-cmd", "unused", "--out", str(tmp_path)],
    )
    with pytest.raises(SystemExit) as exc:
        harness.main()
    assert exc.value.code == 2
    assert "PATH" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_grader_rejects_deleted_or_disabled_dependencies(tmp_path, monkeypatch):
    def unexpected_pip_call(*args):
        pytest.fail("missing active dependencies should fail before pip")

    monkeypatch.setattr(harness, "pip_resolves", unexpected_pip_call)
    py = tmp_path / "pyproject.toml"
    original = {"old-app<2", "new-app", "neutral"}
    py.write_text('[project]\ndependencies = ["old-app", "neutral"]\n')
    result = harness.score("", tmp_path, original, 1, "conventional")
    assert not result.resolved and result.requirement_changes == 2
    py.write_text("""[project]
dependencies = ["old-app", "new-app; python_version < '1'", "neutral"]
""")
    result = harness.score("", tmp_path, original, 1, "conventional")
    assert not result.resolved and result.requirement_changes == 2

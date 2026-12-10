import json
import subprocess
import sys

import pytest

import isora.cli.main  # noqa: F401
from isora.cli import main

cli_main = sys.modules["isora.cli.main"]


@pytest.fixture
def proj(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["numpy==1.26.4"]\n'
        '[tool.isora]\nprotected=["numpy"]\n'
    )
    return tmp_path


def run(capsys, *argv):
    code = main(list(argv))
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_version_and_help(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0
    assert "isora" in capsys.readouterr().out
    code, out, _ = run(capsys)
    assert code == cli_main.EXIT_USAGE and "COMMAND" in out


def test_commands_with_injected_resolver(proj, rich, monkeypatch, capsys):
    import isora.project.project as pp

    original = pp.Project.__init__

    def init(self, *a, **kw):
        kw["resolver"] = rich
        original(self, *a, **kw)

    monkeypatch.setattr(pp.Project, "__init__", init)
    code, out, _ = run(capsys, "check", "--project", str(proj), "--source", "resolve", "--json")
    assert code == 0 and json.loads(out)["schema"] == "isora.check/1"
    code, out, _ = run(capsys, "impact", "scipy==1.0", "--project", str(proj), "--json")
    data = json.loads(out)
    assert code == 0 and data["resolvable"] and data["changes"]
    code, out, _ = run(capsys, "impact", "scipy==1.0", "numpy==2.2.0", "--project", str(proj))
    assert code == 3 and "NOT RESOLVABLE" in out
    code, out, _ = run(capsys, "tree", "--project", str(proj), "--source", "resolve")
    assert "numpy==1.26.4" in out
    code, out, _ = run(capsys, "explain", "numpy", "--project", str(proj), "--source", "resolve")
    assert code == 0 and "root requirement" in out
    code, out, _ = run(capsys, "partition", "app-lib>=2", "other", "--project", str(proj))
    assert code == 0 and "2 environment" in out
    code, out, _ = run(capsys, "repair", "--project", str(proj), "--json")
    assert code == 0 and json.loads(out)["conflict"] is False


def test_repair_cli_with_conflict(tmp_path, rich, monkeypatch, capsys):
    import isora.project.project as pp

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["app-lib>=2","other"]\n'
    )
    original = pp.Project.__init__
    monkeypatch.setattr(
        pp.Project, "__init__", lambda s, *a, **k: original(s, *a, **{**k, "resolver": rich})
    )
    code, out, _ = run(
        capsys, "repair", "--project", str(tmp_path), "--json", "--strategy", "minimal-change"
    )
    data = json.loads(out)
    assert code == 0 and data["conflict"] and data["plans"][0]["validated"]
    code, out, _ = run(capsys, "check", "--project", str(tmp_path), "--source", "resolve", "--ci")
    assert code == 1


def test_errors_map_to_exit_codes(tmp_path, capsys):
    code, _, err = run(capsys, "check", "--project", str(tmp_path))
    assert code == cli_main.EXIT_ENVIRONMENT and "no supported manifest" in err
    (tmp_path / "pyproject.toml").write_text('[project]\nname="d"\n[tool.isora]\nbogus=1\n')
    code, _, err = run(capsys, "check", "--project", str(tmp_path))
    assert code == cli_main.EXIT_INPUT
    code, out, _ = run(capsys, "check", "--project", str(tmp_path), "--json")
    assert json.loads(out)["exit_code"] == cli_main.EXIT_INPUT


def test_doctor(proj, capsys):
    code, out, _ = run(capsys, "doctor", "--project", str(proj))
    assert "pip" in out and code in (0, 4)


@pytest.mark.parametrize("old,new", [("", '"boto3>=1.34"'), ('"boto3>=1.34"', "")])
def test_diff_ci_protects_names_ending_in_digits(tmp_path, capsys, old, new):
    manifest = tmp_path / "pyproject.toml"
    template = (
        '[project]\nname="d"\nversion="0"\ndependencies=[{}]\n'
        '[tool.isora]\nprotected=["boto3"]\n'
        "[tool.isora.ci]\nfail-on-protected-change=true\n"
    )
    manifest.write_text(template.format(old), encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "pyproject.toml"], cwd=tmp_path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "initial",
        ],
        cwd=tmp_path,
        check=True,
    )
    manifest.write_text(template.format(new), encoding="utf-8")
    code, out, _ = run(capsys, "diff", "HEAD", "--project", str(tmp_path), "--ci", "--json")
    assert json.loads(out)["changed"]
    assert code == cli_main.EXIT_FINDINGS

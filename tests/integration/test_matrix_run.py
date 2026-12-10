import json
import sys

import pytest

from isora.cli import main

from ..fixtures.wheels import build_wheel

pytestmark = pytest.mark.slow
PY = f"{sys.version_info.major}.{sys.version_info.minor}"


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setenv("ISORA_CACHE_DIR", str(tmp_path / "cache"))
    w = tmp_path / "wheels"
    for v in ("1.0", "2.0"):
        build_wheel(w, "lib-x", v, body=f"V = {v!r}\n")
    build_wheel(w, "needs-old", "1.0", ["lib-x<2"])
    build_wheel(w, "future", "1.0", requires_python=">=99")
    root = tmp_path / "p"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname="p"\nversion="0"\ndependencies=["lib-x","needs-old"]\n'
        f'[tool.isora]\noffline=true\nfind-links=["{w.as_posix()}"]\n'
    )
    return root


def test_planning_mode_does_nothing(proj, capsys, tmp_path):
    code = main(
        [
            "matrix",
            "--project",
            str(proj),
            "--python",
            f"{PY},2.6",
            "--vary",
            "lib-x==1.0,2.0",
            "--json",
        ]
    )
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["mode"] == "plan" and data["full_size"] == 4
    assert data["runnable"] == 2 and len(data["skipped"]) == 2
    assert not (tmp_path / "cache" / "envs").exists()


def test_execution_statuses_cache_and_limits(proj, capsys, tmp_path):
    report = tmp_path / "r.json"
    args = ["matrix", "--project", str(proj), "--python", PY, "--vary", "lib-x==1.0,2.0", "--import", "lib_x",
            "--allow-install", "--jobs", "2", "--report", str(report), "--json"]  # fmt: skip
    code = main(args)
    data = json.loads(capsys.readouterr().out)
    by = {c["values"]["lib-x"]: c for c in data["cells"]}
    assert by["lib-x==1.0"]["status"] == "import-verified"
    assert by["lib-x==2.0"]["status"] == "unresolvable"
    assert (
        "needs-old" in by["lib-x==2.0"]["detail"]["message"]
        or "lib-x" in by["lib-x==2.0"]["detail"]["message"]
    )
    assert code == 1 and data["schema"] == "isora.matrix/1" and report.exists()
    main(args)
    again = json.loads(capsys.readouterr().out)
    assert {c["cached"] for c in again["cells"] if c["status"] == "import-verified"} == {True}
    code = main([*args[:-3], "--max-envs", "1", "--vary", "needs-old==1.0,1.0", "--json"])
    assert code == 4 and "max-envs" in capsys.readouterr().out
    main([*args[:-3], "--no-cache", "--json"])
    nocache = json.loads(capsys.readouterr().out)
    assert not any(c["cached"] for c in nocache["cells"])


def test_unsupported_python_requirement_is_not_a_failure_of_isora(proj, capsys):
    (proj / "pyproject.toml").write_text(
        (proj / "pyproject.toml").read_text().replace('"lib-x","needs-old"', '"future"')
    )
    main(["matrix", "--project", str(proj), "--python", PY, "--allow-install", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["cells"][0]["status"] == "unsupported"


def test_tests_run_only_when_authorized(proj, capsys):
    base = ["matrix", "--project", str(proj), "--python", PY, "--allow-install", "--json",
            "--vary", "lib-x==1.0", "--test", "python -c 'import lib_x'"]  # fmt: skip
    main(base)
    denied = json.loads(capsys.readouterr().out)["cells"][0]
    assert denied["detail"]["tests"] == "not-authorized" and denied["evidence"] != "test-verified"
    main([*base, "--allow-tests", "--no-cache"])
    ok = json.loads(capsys.readouterr().out)["cells"][0]
    assert ok["status"] == "test-verified"


def test_timeout_is_not_cached_and_retry_uses_new_limit(proj, capsys):
    base = [
        "matrix",
        "--project",
        str(proj),
        "--python",
        PY,
        "--allow-install",
        "--json",
        "--vary",
        "lib-x==1.0",
        "--test",
        "python -c 'import time; time.sleep(0.6)'",
        "--allow-tests",
    ]
    for _ in range(2):
        assert main([*base, "--timeout", "0.2"]) == 1
        cell = json.loads(capsys.readouterr().out)["cells"][0]
        assert cell["detail"]["tests"] == "timeout" and not cell["cached"]
    assert main([*base, "--timeout", "10"]) == 0
    cell = json.loads(capsys.readouterr().out)["cells"][0]
    assert cell["status"] == "test-verified" and not cell["cached"]
    assert main([*base, "--timeout", "0.2"]) == 1
    cell = json.loads(capsys.readouterr().out)["cells"][0]
    assert cell["detail"]["tests"] == "timeout" and not cell["cached"]


def test_parallel_jobs_reject_memory_limit(proj, capsys):
    args = [
        "matrix",
        "--project",
        str(proj),
        "--python",
        PY,
        "--allow-install",
        "--jobs",
        "2",
        "--memory-mb",
        "256",
        "--json",
    ]
    assert main(args) == 4
    assert "--memory-mb requires --jobs 1" in capsys.readouterr().out

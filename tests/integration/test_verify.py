import json
import sys

import pytest
from jsonschema import Draft202012Validator

from isora import Project, schemas
from isora.cli import main

from ..fixtures.wheels import build_wheel

pytestmark = pytest.mark.slow


@pytest.fixture
def proj(tmp_path):
    w = tmp_path / "wheels"
    build_wheel(w, "base-lib", "1.0")
    build_wheel(w, "base-lib", "2.0")
    build_wheel(w, "old-app", "1.0", ["base-lib<2"])
    build_wheel(w, "old-app", "2.0", ["base-lib>=2"])
    build_wheel(w, "new-app", "1.0", ["base-lib>=2"])
    root = tmp_path / "p"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname="p"\nversion="0"\ndependencies=["old-app<2","new-app"]\n'
        f'[tool.isora]\noffline=true\nfind-links=["{w.as_posix()}"]\n'
    )
    (root / "test_ok.py").write_text("def test_a():\n    import old_app\n    assert old_app\n")
    return root


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("ISORA_CACHE_DIR", str(tmp_path / "cache"))


def test_unauthorized_install_stays_metadata_validated(proj):
    rec = Project(proj).verify(Project(proj).repair()[0])
    assert rec.evidence == "metadata-validated"
    assert rec.environments[0].installation == "not-authorized"


def test_repair_plan_staged_evidence(proj):
    p = Project(proj)
    plan = next(x for x in p.repair() if x.kind == "constraint-change")
    rec = p.verify(plan, imports=["base_lib", "new_app"], authorize_install=True)
    e = rec.environments[0]
    assert (e.installation, e.consistency, e.imports, e.tests) == ("ok", "ok", "ok", "skipped")
    assert rec.evidence == "import-verified"
    bad = p.verify(plan, imports=["definitely_not_a_module"], authorize_install=True)
    assert bad.evidence == "failed" and bad.environments[0].imports == "failed"
    Draft202012Validator(schemas.load("verify")).validate(json.loads(json.dumps(rec.to_dict())))


def test_tests_need_authorization_and_run_in_isolated_env(proj):
    p = Project(proj)
    plan = next(x for x in p.repair() if x.kind == "constraint-change")
    cmd = [sys.executable, "-c", "print('host python must not be used')"]
    denied = p.verify(plan, test=cmd, authorize_install=True)
    assert denied.environments[0].tests == "not-authorized"
    code = ["python", "-c", "import base_lib, sys; print(sys.prefix); assert base_lib.__version__"]
    ok = p.verify(plan, test=code, authorize_install=True, authorize_tests=True)
    assert ok.evidence == "test-verified"
    assert "venv" in ok.environments[0].details["test"]["output_tail"]
    fail = p.verify(
        plan,
        test=["python", "-c", "raise SystemExit(3)"],
        authorize_install=True,
        authorize_tests=True,
    )
    assert fail.evidence == "failed" and fail.environments[0].details["test"]["returncode"] == 3
    slow = p.verify(plan, test=["python", "-c", "import time; time.sleep(30)"], authorize_install=True,
                    authorize_tests=True, timeout=1)  # fmt: skip
    assert slow.environments[0].tests == "timeout" and slow.evidence == "failed"


def test_partition_plan_verifies_every_environment_and_host_untouched(proj):
    p = Project(proj)
    plan = next(x for x in p.repair() if x.kind == "partition")
    rec = p.verify(plan, imports=["base_lib"], authorize_install=True)
    assert len(rec.environments) == 2 and rec.evidence == "import-verified"
    import importlib.util

    assert importlib.util.find_spec("base_lib") is None


def test_apply_gate_requires_evidence(proj, capsys, tmp_path):
    rec = tmp_path / "rec.json"
    base = ["--project", str(proj), "--json"]
    verify = ["verify", *base, "--plan", "1", "--import", "base_lib", "--allow-install"]
    assert main([*verify, "--record", str(rec)]) == 0
    capsys.readouterr()
    apply = ["repair", *base, "--apply", "1", "--yes"]
    assert main([*apply, "--min-evidence", "installed"]) == 4
    assert "evidence record is required" in capsys.readouterr().out
    assert main([*apply, "--evidence", str(rec), "--min-evidence", "test-verified"]) == 4
    capsys.readouterr()
    assert "old-app<2" in (proj / "pyproject.toml").read_text()
    assert main([*apply, "--evidence", str(rec), "--min-evidence", "import-verified"]) == 0
    assert "old-app<2" not in (proj / "pyproject.toml").read_text()

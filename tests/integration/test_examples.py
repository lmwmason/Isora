import json
import subprocess
import sys
from pathlib import Path

import pytest

from isora.cli import main

pytestmark = pytest.mark.slow
DEMO = Path(__file__).parents[2] / "examples" / "conflict-demo" / "make_demo.py"


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    subprocess.run([sys.executable, str(DEMO), str(d)], check=True, capture_output=True)
    return d


def test_demo_explain_repair_partition(demo, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("ISORA_CACHE_DIR", str(tmp_path / "cache"))
    assert main(["explain", "--json", "--project", str(demo)]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["explanation"]["core"] == ["new-app", "old-app<2"]
    assert main(["repair", "--dry-run", "--json", "--project", str(demo)]) == 0
    plans = json.loads(capsys.readouterr().out)["plans"]
    assert [p["kind"] for p in plans][-1] == "partition"
    assert main(["partition", "--json", "--project", str(demo)]) == 0
    assert json.loads(capsys.readouterr().out)["environment_count"] == 2


def test_readme_python_api_snippet(demo, tmp_path, monkeypatch):
    monkeypatch.setenv("ISORA_CACHE_DIR", str(tmp_path / "cache"))
    import isora

    project = isora.Project(demo)
    report = project.check("resolve")
    assert report.has_conflicts
    plans = [p.to_dict() for p in report.repair(strategy="minimal-change")]
    assert plans and plans[0]["validated"]
    assert len(project.partition().environments) == 2


def test_fresh_wheel_install(tmp_path):
    import shutil

    root = Path(__file__).parents[2]
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv not available")
    dist = tmp_path / "dist"
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(dist), str(root)],
        check=True,
        capture_output=True,
    )
    wheel = next(dist.glob("isora-*.whl"))
    venv = tmp_path / "v"
    subprocess.run([uv, "venv", "-q", str(venv)], check=True)
    py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    subprocess.run([uv, "pip", "install", "-q", "--python", str(py), str(wheel)], check=True)
    out = subprocess.run([str(py), "-m", "isora", "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.startswith("isora ")
    code = "import isora.schemas as s; print(s.load('check')['title'])"
    out = subprocess.run([str(py), "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "isora.check/1"

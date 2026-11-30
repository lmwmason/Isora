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

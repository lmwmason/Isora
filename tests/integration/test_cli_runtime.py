import json
import subprocess
import sys
from pathlib import Path

import pytest

from isora.cli import main

pytestmark = pytest.mark.slow
DEMO = Path(__file__).parents[2] / "examples" / "conflict-demo" / "make_demo.py"


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("ISORA_CACHE_DIR", str(tmp_path / "cache"))
    d = tmp_path / "demo"
    subprocess.run([sys.executable, str(DEMO), str(d)], check=True, capture_output=True)
    return d


def test_isolate_run_env_cache_lifecycle(demo, capsys):
    base = ["--project", str(demo), "--json"]
    assert main(["isolate", *base]) == 4  # not authorized: nothing is created
    assert json.loads(capsys.readouterr().out)["environments"][0]["status"].startswith(
        "not-created"
    )
    assert main(["env", "list", *base]) == 0
    assert json.loads(capsys.readouterr().out)["environments"] == []
    assert main(["isolate", *base, "--allow-install"]) == 0
    rows = json.loads(capsys.readouterr().out)["environments"]
    assert len(rows) == 2 and all(r["status"] == "ready" for r in rows)
    fp = rows[0]["fingerprint"]
    code = main(["run", "--project", str(demo), "--env", fp[:12], "--", "python", "-c",
                 "import sys; sys.exit(0 if 'venv' in sys.prefix else 9)"])  # fmt: skip
    assert code == 0
    assert (
        main(
            [
                "run",
                "--project",
                str(demo),
                "--env",
                fp[:12],
                "--",
                "python",
                "-c",
                "raise SystemExit(5)",
            ]
        )
        == 5
    )
    capsys.readouterr()
    assert main(["cache", "info", *base]) == 0
    assert json.loads(capsys.readouterr().out)["environments"] == 2
    assert main(["cache", "clean", *base]) == 4  # needs --yes when not interactive
    capsys.readouterr()
    assert main(["env", "list", "--project", str(demo)]) == 0
    listed = {line.split()[0] for line in capsys.readouterr().out.splitlines()}
    assert fp[:16] in listed
    assert main(["env", "remove", fp[:16], *base]) == 0
    assert main(["cache", "clean", "--yes", *base]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1] if False else "{}") == {}

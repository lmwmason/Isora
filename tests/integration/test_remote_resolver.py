"""RemoteResolver uses the native program when eligible and pip otherwise."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from isora.resolver import IndexConfig, PipResolver, RemoteResolver

from ..fixtures.wheels import build_wheel


def test_falls_back_to_pip_when_the_program_is_unavailable(tmp_path, monkeypatch):
    build_wheel(tmp_path, "app", "1.0")
    index = IndexConfig(no_index=True, find_links=(str(tmp_path),))
    monkeypatch.setenv("ISORA_REMOTE_RESOLVE", str(tmp_path / "missing"))
    result = RemoteResolver(index).resolve(["app"])
    assert result.pins() == PipResolver(index).resolve(["app"]).pins()


def test_failing_program_falls_back_to_pip(tmp_path, monkeypatch):
    build_wheel(tmp_path, "app", "1.0")
    script = tmp_path.parent / "fail.sh"
    script.write_text("#!/bin/sh\nexit 2\n")
    script.chmod(0o755)
    monkeypatch.setenv("ISORA_REMOTE_RESOLVE", str(script))
    index = IndexConfig()  # eligible, so the program runs and fails
    monkeypatch.setattr(PipResolver, "resolve", lambda self, reqs: "pip-result")
    assert RemoteResolver(index).resolve(["requests"]) == "pip-result"


@pytest.fixture(scope="session")
def program():
    if sys.platform != "linux" or shutil.which("cargo") is None:
        pytest.skip("needs Linux and cargo")
    crate = Path(__file__).parents[2] / "benchmarks/competitive/native_remote"
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=crate, check=True)
    return crate / "target/release/isora-remote-resolve"


@pytest.mark.network
@pytest.mark.parametrize("roots", [["requests"], ["pytest", "pluggy<1.0"], ["uvicorn[standard]"]])
def test_native_pins_match_pip_on_pypi(program, monkeypatch, tmp_path, roots):
    monkeypatch.setenv("ISORA_REMOTE_RESOLVE", str(program))
    native = RemoteResolver(cache=tmp_path).resolve(roots)
    expected = PipResolver().resolve(roots)
    assert native.pins() == expected.pins()
    assert all(pkg.hashes and pkg.source for pkg in native.packages)
    assert {p.name for p in native.packages if p.requested} == {
        p.name for p in expected.packages if p.requested
    }

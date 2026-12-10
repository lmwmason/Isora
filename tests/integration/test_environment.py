import sys
import threading

import pytest

from isora import partition
from isora.environment import AuthorizationRequired, EnvironmentManager
from isora.exceptions import EnvironmentCreationError
from isora.resolver import IndexConfig, PipResolver

from ..fixtures.wheels import build_wheel

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    wheels = tmp_path_factory.mktemp("w")
    build_wheel(wheels, "base-lib", "1.0", body="NAME = 'old'\n")
    build_wheel(wheels, "base-lib", "2.0", body="NAME = 'new'\n")
    build_wheel(wheels, "old-app", "1.0", ["base-lib<2"])
    build_wheel(wheels, "new-app", "1.0", ["base-lib>=2"])
    index = IndexConfig(find_links=(str(wheels),), no_index=True)
    plan = partition(["old-app", "new-app"], PipResolver(index), strategy="exact")
    return index, plan


@pytest.fixture
def mgr(setup, tmp_path):
    return EnvironmentManager(tmp_path / "cache", index=setup[0])


def test_requires_authorization_then_creates_and_reuses(setup, mgr):
    spec = setup[1].environments[0]
    with pytest.raises(AuthorizationRequired):
        mgr.ensure(spec)
    env = mgr.ensure(spec, authorize_install=True)
    assert env.python.exists() and env.fingerprint == spec.fingerprint
    again = mgr.ensure(spec)
    assert again.path == env.path
    inst = {i["name"]: i["version"] for i in mgr.installed(env.python)}
    assert inst["base-lib"] in ("1.0", "2.0")
    assert mgr.inspect(env).get("base-lib") is not None


def test_environments_differ_and_do_not_touch_host(setup, mgr):
    a, b = (mgr.ensure(e, authorize_install=True) for e in setup[1].environments)
    assert a.path != b.path
    versions = {mgr.inspect(e).get("base-lib").version for e in (a, b)}
    assert versions == {"1.0", "2.0"}
    import importlib.util

    assert importlib.util.find_spec("base_lib") is None


def test_incomplete_environment_is_recovered(setup, mgr):
    spec = setup[1].environments[0]
    d = mgr._dir(spec.fingerprint)
    (d / "venv").mkdir(parents=True)
    (d / "junk").write_text("partial")
    assert mgr.environments() == [] and mgr.info()["incomplete"] == [d.name]
    env = mgr.ensure(spec, authorize_install=True)
    assert not (d / "junk").exists() and env.python.exists()


def test_concurrent_creation_builds_once(setup, mgr):
    spec = setup[1].environments[0]
    results, errors = [], []

    def go():
        try:
            results.append(mgr.ensure(spec, authorize_install=True).path)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(set(results)) == 1 and len(mgr.environments()) == 1


def test_failed_install_leaves_no_partial_environment(setup, tmp_path):
    from isora.resolver import Resolution, ResolvedPackage

    bad = Resolution((), (ResolvedPackage("ghost-pkg", "9.9", ()),))
    m = EnvironmentManager(tmp_path / "c", index=setup[0])
    fp = "ab" * 16
    with pytest.raises(EnvironmentCreationError):
        m.ensure_resolution(bad, fp, authorize_install=True)
    assert m.environments() == [] and not list((tmp_path / "c" / "envs").glob("ab*"))


def test_remove_and_clean(setup, mgr):
    spec = setup[1].environments[0]
    mgr.ensure(spec, authorize_install=True)
    assert mgr.remove(spec.fingerprint) and not mgr.remove(spec.fingerprint)
    mgr.ensure(spec, authorize_install=True)
    assert mgr.clean() == 1 and mgr.environments() == []


def test_hostile_metadata_is_rejected(tmp_path):
    from isora.environment.manager import requirements_lines
    from isora.resolver import ResolvedPackage

    with pytest.raises(Exception):
        requirements_lines((ResolvedPackage("evil", "1.0 --index-url http://x", ()),))
    assert sys.executable


def test_auto_uses_pip_even_if_uv_is_available(setup, tmp_path, monkeypatch):
    index, plan = setup
    monkeypatch.setattr("isora.environment.manager.shutil.which", lambda _: "uv")
    env = EnvironmentManager(tmp_path, index=index).ensure(
        plan.environments[0], authorize_install=True
    )
    assert env.backend == "pip"


def test_uv_rejects_wheel_that_does_not_match_plan_hash(setup, tmp_path):
    import shutil
    from dataclasses import replace

    if shutil.which("uv") is None:
        pytest.skip("uv executable is required")
    index, plan = setup
    spec = plan.environments[0]
    packages = list(spec.resolution.packages)
    packages[0] = replace(packages[0], hashes=("sha256:" + "0" * 64,))
    resolution = replace(spec.resolution, packages=tuple(packages))
    manager = EnvironmentManager(tmp_path, index=index, backend="uv")
    with pytest.raises(EnvironmentCreationError, match=r"(?i)hash"):
        manager.ensure_resolution(resolution, spec.fingerprint, authorize_install=True)
    assert manager.environments() == []

"""Resolving for several environments: forks by Python version and platform, checked against uv."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from isora.exceptions import NoMatchingDistribution, ResolutionImpossible
from isora.resolver import WheelhouseResolver, marker_environment, resolve_forks

from ..fixtures.wheels import build_wheel

ENVIRONMENTS = {
    "py39-linux": marker_environment("3.9", "linux"),
    "py39-darwin": marker_environment("3.9", "darwin"),
    "py312-linux": marker_environment("3.12", "linux"),
    "py312-win32": marker_environment("3.12", "win32"),
}


def test_forks_group_environments_with_equal_pins(tmp_path):
    build_wheel(tmp_path, "lib", "1.0")
    build_wheel(tmp_path, "lib", "2.0", requires_python=">=3.10")
    build_wheel(tmp_path, "winonly", "1.0")
    build_wheel(tmp_path, "app", "1.0", ["lib", 'winonly; sys_platform == "win32"'])

    forks = resolve_forks(
        ["app"], ENVIRONMENTS, lambda env: WheelhouseResolver(tmp_path, environment=env)
    )

    by_envs = {fork.environments: fork.resolution.pins() for fork in forks if fork.resolution}
    assert by_envs == {
        ("py39-linux", "py39-darwin"): ["app==1.0", "lib==1.0"],
        ("py312-linux",): ["app==1.0", "lib==2.0"],
        ("py312-win32",): ["app==1.0", "lib==2.0", "winonly==1.0"],
    }


def test_environment_failure_is_reported_per_fork(tmp_path):
    build_wheel(tmp_path, "lib", "2.0", requires_python=">=3.10")
    forks = resolve_forks(
        ["lib"], ENVIRONMENTS, lambda env: WheelhouseResolver(tmp_path, environment=env)
    )
    failed = [fork for fork in forks if fork.error]
    assert [fork.environments for fork in failed] == [("py39-linux", "py39-darwin")]
    assert [fork.environments for fork in forks if fork.resolution] == [
        ("py312-linux", "py312-win32")
    ]


def test_platform_wheels_are_ignored_only_when_an_environment_is_given(tmp_path):
    from packaging.tags import sys_tags

    tag = str(next(t for t in sys_tags() if t.platform != "any"))
    build_wheel(tmp_path, "native", "1", tag=tag, purelib=False)
    assert WheelhouseResolver(tmp_path).resolve(["native"]).pins() == ["native==1"]
    with pytest.raises(NoMatchingDistribution):
        WheelhouseResolver(tmp_path, environment=ENVIRONMENTS["py312-linux"]).resolve(["native"])


def test_marker_environment_rejects_unknown_input():
    with pytest.raises(ValueError):
        marker_environment("3.12", "plan9")
    with pytest.raises(ValueError):
        marker_environment("three")


NAMES = ["pa", "pb", "pc", "pd"]
SPECS = ["", ">=1", ">=2", "<3", "==1", "!=2"]
MARKERS = [
    "",
    '; python_version >= "3.10"',
    '; python_version < "3.10"',
    '; sys_platform == "win32"',
    '; sys_platform != "win32" and python_version >= "3.11"',
]
UV_PLATFORM = {"linux": "linux", "darwin": "macos", "win32": "windows"}


@st.composite
def case(draw):
    index = {}
    for name in NAMES:
        for version in draw(st.lists(st.sampled_from("123"), unique=True, max_size=3)):
            deps = draw(
                st.lists(
                    st.tuples(
                        st.sampled_from([n for n in NAMES if n != name]),
                        st.sampled_from(SPECS),
                        st.sampled_from(MARKERS),
                    ),
                    max_size=2,
                )
            )
            # uv ignores a wheel's Requires-Python in a find-links directory (0.12.19), so
            # Requires-Python is checked against pip in test_resolver_differential.py
            index[name, version] = (None, [f"{n}{s}{m}" for n, s, m in deps])
    roots = draw(
        st.lists(st.sampled_from([f"{n}{s}" for n in NAMES for s in SPECS]), min_size=1, max_size=2)
    )
    return index, roots


def uv_pins(wheels: Path, roots: list[str], env: dict[str, str]) -> list[str] | None:
    python = ".".join(env["python_full_version"].split(".")[:2])
    done = subprocess.run(
        ["uv", "--no-config", "--offline", "pip", "compile", "--no-index", "--no-build",
         "--no-header", "--no-annotate", "--find-links", str(wheels), "--python-version", python,
         "--python-platform", UV_PLATFORM[env["sys_platform"]], "-"],
        input="\n".join(roots) + "\n", text=True, capture_output=True, timeout=60,
    )  # fmt: skip
    if done.returncode == 0:
        return sorted(line.strip() for line in done.stdout.splitlines() if "==" in line)
    if "No solution found" in done.stderr or "not found in the package registry" in done.stderr:
        return None
    raise RuntimeError(done.stderr)


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
@settings(
    max_examples=int(os.environ.get("ISORA_DIFF_EXAMPLES", "40")),
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(case())
def test_each_environment_matches_uv(example):
    index, roots = example
    if not index:
        return
    with tempfile.TemporaryDirectory() as tmp:
        wheels = Path(tmp)
        for (name, version), (python, deps) in index.items():
            build_wheel(wheels, name, version, deps, requires_python=python)
        for label, env in ENVIRONMENTS.items():
            try:
                ours = WheelhouseResolver(wheels, environment=env).resolve(roots).pins()
            except (ResolutionImpossible, NoMatchingDistribution):
                ours = None
            theirs = uv_pins(wheels, roots, env)
            assert (ours is None) == (theirs is None), (label, index, roots, ours, theirs)
            if ours is not None:
                # uv must accept exactly the versions Isora chose for this environment
                assert uv_pins(wheels, [*roots, *ours], env) == ours, (label, index, roots)

"""Generated wheelhouses: Isora's verdict must match pip's and uv's, and its pins must install."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from isora.exceptions import NoMatchingDistribution, PythonIncompatible, ResolutionImpossible
from isora.resolver import IndexConfig, PipResolver, WheelhouseResolver

from ..fixtures.wheels import build_wheel

NAMES = ["pa", "pb", "pc", "pd", "pe"]
SPECS = ["", ">=1", ">=2", "<3", "<2", "==1", "==2", "!=2", ">=1,<3"]
MARKERS = ["", '; python_version >= "3.8"', '; python_version < "3.8"', '; sys_platform == "win32"']


@st.composite
def requirement(draw, extras=True):
    name = draw(st.sampled_from(NAMES))
    extra = "[x]" if extras and draw(st.booleans()) and draw(st.booleans()) else ""
    return f"{name}{extra}{draw(st.sampled_from(SPECS))}{draw(st.sampled_from(MARKERS))}"


@st.composite
def case(draw):
    index = {}
    for name in NAMES:
        for version in draw(st.lists(st.sampled_from("123"), unique=True, max_size=3)):
            requires = draw(st.lists(requirement(), max_size=2))
            if draw(st.booleans()):
                requires.append(f'{draw(st.sampled_from(NAMES))}; extra == "x"')
            python = draw(st.sampled_from([None, None, ">=3.10", "<3.10", ">=99"]))
            index[name, version] = (python, [r for r in requires if not r.startswith(name)])
    roots = draw(st.lists(requirement(extras=False), min_size=1, max_size=2))
    return index, roots


def uv_solvable(wheels: Path, roots: list[str]) -> bool:
    done = subprocess.run(
        ["uv", "--no-config", "--offline", "pip", "compile", "--no-index", "--no-build",
         "--no-header", "--find-links", str(wheels), "--python", sys.executable, "-"],
        input="\n".join(roots) + "\n", text=True, capture_output=True, timeout=60,
    )  # fmt: skip
    if done.returncode and "No solution found" not in done.stderr:
        raise RuntimeError(done.stderr)
    return done.returncode == 0


@settings(
    max_examples=int(os.environ.get("ISORA_DIFF_EXAMPLES", "40")),
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(case())
def test_verdict_and_pins_match_pip_and_uv(example):
    index, roots = example
    if not index:
        return
    with tempfile.TemporaryDirectory() as tmp:
        wheels = Path(tmp)
        for (name, version), (python, requires) in index.items():
            build_wheel(wheels, name, version, requires, requires_python=python)
        pip = PipResolver(IndexConfig(no_index=True, find_links=(str(wheels),)), timeout=60)
        try:
            expected = pip.resolve(roots)
        except (ResolutionImpossible, NoMatchingDistribution, PythonIncompatible):
            expected = None
        try:
            ours = WheelhouseResolver(wheels).resolve(roots)
        except (ResolutionImpossible, NoMatchingDistribution, PythonIncompatible):
            ours = None
        assert (ours is not None) == (expected is not None), (index, roots)
        if shutil.which("uv") and not any(python for python, _ in index.values()):
            # uv does not enforce a wheel's Requires-Python in a find-links directory
            assert uv_solvable(wheels, roots) == (ours is not None), (index, roots)
        if ours is not None:
            # pip must accept exactly the versions Isora chose
            pins = ours.pins()
            assert pip.resolve([*roots, *pins]).pins() == sorted(pins), (index, roots)

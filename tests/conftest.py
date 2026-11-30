from __future__ import annotations

import pytest

from isora.resolver import IndexResolver

INDEX = {
    "a": {"1": ["dep>=2"]},
    "b": {"1": ["dep<2"]},
    "c": {"1": []},
    "dep": {"1": [], "2": []},
    # higher-order: x,y,z pairwise compatible but not all three
    "x": {"1": ["s<3"]},
    "y": {"1": ["s>=2"]},
    "z": {"1": ["s!=2"]},
    "s": {"1": [], "2": [], "3": []},
    "lib": {"1": [], "2": ["sub>=1"]},
    "sub": {"1": []},
    "ext": {"1": ["extradep"], "2": []},
    "extradep": {"1": []},
}


@pytest.fixture
def resolver() -> IndexResolver:
    return IndexResolver(INDEX)


RICH_INDEX = {
    "app-lib": {"1": ["core>=1,<2"], "2": ["core>=2"]},
    "other": {"1": ["core<2"]},
    "core": {"1": [], "1.5": [], "2": []},
    "extra-user": {"1": ["core>=1.5"]},
    "numpy": {"1.26.4": [], "2.2.0": []},
    "scipy": {"1.0": ["numpy<2"], "2.0": ["numpy>=2"]},
}


@pytest.fixture
def rich() -> IndexResolver:
    return IndexResolver(RICH_INDEX)


@pytest.fixture
def make_project(tmp_path):
    from isora import Project

    def make(deps, resolver, extra_files=None, **kw):
        body = (
            "[project]\nname='demo'\nversion='0'\ndependencies=["
            + ",".join(repr(d) for d in deps)
            + "]\n"
        )
        (tmp_path / "pyproject.toml").write_text(body)
        for name, text in (extra_files or {}).items():
            (tmp_path / name).write_text(text)
        return Project(tmp_path, resolver=resolver, **kw)

    return make

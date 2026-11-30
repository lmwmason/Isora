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

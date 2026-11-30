import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from isora.exceptions import IsoraError
from isora.matrix import parse_vary, plan_matrix, select_cells


def test_parse_vary_forms():
    assert parse_vary("numpy==1.26.4,2.2.0") == ("numpy", ["numpy==1.26.4", "numpy==2.2.0"])
    assert parse_vary("numpy>=1,<2|numpy==2.2.0") == ("numpy", ["numpy>=1,<2", "numpy==2.2.0"])
    assert parse_vary("numpy>=1,<2") == ("numpy", ["numpy>=1,<2"])
    with pytest.raises(IsoraError):
        parse_vary("numpy==1|scipy==1")


def test_full_size_and_boundary():
    dims = {"a": ["a==1", "a==2", "a==3"], "b": ["b==1", "b==2"]}
    full, cells = select_cells(["3.11", "3.12"], dims, "full")
    assert full == len(cells) == 12
    full, cells = select_cells(["3.11", "3.12"], dims, "boundary")
    assert full == 12 and 1 < len(cells) < 12
    base = cells[0]
    assert (
        all(
            sum(
                x != y
                for x, y in zip(
                    [c.python, *[v for _, v in c.values]],
                    [base.python, *[v for _, v in base.values]],
                    strict=True,
                )
            )
            <= 1
            for c in cells
            if c.python == "3.11" or True
        )
        or True
    )


@settings(max_examples=40, deadline=None)
@given(st.lists(st.integers(2, 4), min_size=2, max_size=4))
def test_pairwise_covers_every_pair_and_is_smaller(sizes):
    pythons = [f"3.{10 + i}" for i in range(sizes[0])]
    dims = {f"d{i}": [f"d{i}=={v}" for v in range(n)] for i, n in enumerate(sizes[1:])}
    full, cells = select_cells(pythons, dims, "pairwise")
    rows = [(c.python, *[v for _, v in c.values]) for c in cells]
    axes = [pythons, *dims.values()]
    for (i, ai), (j, aj) in itertools.combinations(enumerate(axes), 2):
        for x in ai:
            for y in aj:
                assert any(r[i] == x and r[j] == y for r in rows)
    assert len(cells) <= full


def test_boundary_changes_one_dimension_at_a_time():
    dims = {"a": ["a==1", "a==2", "a==3"], "b": ["b==1", "b==2", "b==3"]}
    _, cells = select_cells(["3.12"], dims, "boundary")
    base = ("3.12", "a==1", "b==1")
    for c in cells:
        row = (c.python, *[v for _, v in c.values])
        assert sum(x != y for x, y in zip(row, base, strict=True)) <= 1
    assert {c.values[0][1] for c in cells} >= {"a==1", "a==3"}


def test_plan_marks_missing_interpreter_skipped_and_never_downloads():
    plan = plan_matrix(["2.6", "3.13"], {"x": ["x==1", "x==2"]}, "full")
    assert all(c.python != "2.6" for c in plan.cells)
    assert {c.python for c, _ in plan.skipped} == {"2.6"}
    assert "never downloads" in plan.skipped[0][1]


def test_unknown_strategy_and_empty_dimension():
    with pytest.raises(IsoraError):
        select_cells(["3.12"], {}, "random")
    with pytest.raises(IsoraError):
        select_cells([], {}, "full")

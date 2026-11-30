import itertools
import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from isora import partition
from isora.exceptions import PartitionError
from isora.resolver import IndexResolver


def test_single_environment_when_compatible(resolver):
    plan = partition(["a", "c"], resolver)
    assert len(plan.environments) == 1


def test_conflict_splits_and_explains(resolver):
    plan = partition(["a", "b", "c"], resolver)
    assert len(plan.environments) == 2
    text = plan.explain()
    assert "cannot be installed together" in text and "dep" in text


def test_higher_order_conflict(resolver):
    for pair in itertools.combinations(["x", "y", "z"], 2):
        assert len(partition(list(pair), resolver).environments) == 1
    plan = partition(["x", "y", "z"], resolver)
    assert len(plan.environments) == 2
    assert any(s.higher_order for s in plan.separations)


def test_deterministic(resolver):
    one = partition(["z", "y", "x", "a", "b"], resolver).summary()
    two = partition(["a", "b", "x", "y", "z"], IndexResolver(resolver._index)).summary()
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)


def test_together_and_apart(resolver):
    plan = partition(["a", "c"], resolver, apart=[["a", "c"]])
    assert len(plan.environments) == 2
    assert "user constraint" in plan.explain()
    with pytest.raises(PartitionError):
        partition(["a", "b"], resolver, together=[["a", "b"]])


def test_unresolvable_root_is_error(resolver):
    from isora.exceptions import ResolutionError

    with pytest.raises(ResolutionError):
        partition(["nope"], resolver)


def test_plan_validate_and_lockfile_roundtrip(resolver, tmp_path):
    plan = partition(["a", "b", "c"], resolver)
    plan.validate(resolver)
    path = plan.save(tmp_path / "isora.lock")
    again = type(plan).load(path)
    assert again.summary() == plan.summary()
    assert path.read_text() == again.save(tmp_path / "second.lock").read_text()
    again.validate(resolver)


def test_lockfile_rejects_unknown_schema(tmp_path):
    from isora.exceptions import LockfileError
    from isora.lockfile import read_lockfile

    bad = tmp_path / "x.lock"
    bad.write_text('{"schema_version": 99}')
    with pytest.raises(LockfileError):
        read_lockfile(bad)


NAMES = ["p0", "p1", "p2", "p3", "p4", "p5"]


@st.composite
def synthetic(draw):
    shared = ["s0", "s1"]
    idx = {s: {str(v): [] for v in range(1, 4)} for s in shared}
    specs = ["", ">=2", "<2", "==1", "!=2", ">=3"]
    for n in NAMES:
        idx[n] = {"1": [f"{draw(st.sampled_from(shared))}{draw(st.sampled_from(specs))}"]}
    k = draw(st.integers(2, 5))
    return idx, NAMES[:k]


@settings(max_examples=60, deadline=None)
@given(synthetic())
def test_greedy_valid_and_close_to_exact(case):
    idx, roots = case
    plan_g = partition(roots, IndexResolver(idx), explain=False)
    plan_e = partition(roots, IndexResolver(idx), strategy="exact", explain=False)
    plan_g.validate(IndexResolver(idx))
    plan_e.validate(IndexResolver(idx))
    assert len(plan_e.environments) <= len(plan_g.environments)
    assert plan_e.objective <= plan_g.objective
    # every partition is a cover and each env resolves together
    assert sorted(r for e in plan_g.environments for r in e.roots) == sorted(roots)

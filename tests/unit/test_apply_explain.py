import pytest

from isora import Project
from isora.analysis.conflict import clash_lines, explain_conflict
from isora.exceptions import IsoraError


@pytest.fixture
def conflicted(tmp_path, rich):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["app-lib>=2", "other", "numpy"]\n'
    )
    return Project(tmp_path, resolver=rich)


def test_explain_gives_causal_chain(rich):
    expl = explain_conflict(rich, ["app-lib>=2", "other"])
    text = "\n".join(expl.evidence)
    assert "core: no version satisfies all of" in text
    assert "app-lib==2 requires core>=2" in text and "other==1 requires core<2" in text


def test_higher_order_clash_names_all_members(rich):
    from isora.resolver import IndexResolver

    idx = {
        "x": {"1": ["s<3"]}, "y": {"1": ["s>=2"]}, "z": {"1": ["s!=2"]},
        "s": {"1": [], "2": [], "3": []},
    }  # fmt: skip
    r = IndexResolver(idx)
    lines = clash_lines(r, ["x", "y", "z"])
    assert any("<3" in line for line in lines) and any("!=2" in line for line in lines)


def test_apply_preview_then_write_with_backup(conflicted):
    plans = conflicted.repair("minimal-change")
    plan = next(p for p in plans if p.kind == "constraint-change")
    path = conflicted.root / "pyproject.toml"
    before = path.read_text()
    preview = conflicted.apply_repair(plan)
    assert preview and path.read_text() == before
    conflicted.apply_repair(plan, confirm=True)
    assert path.read_text() != before
    assert (conflicted.root / "pyproject.toml.isora-bak").read_text() == before
    assert not conflicted.check("resolve").has_conflicts


def test_apply_refuses_stale_plan_and_partition(conflicted):
    plans = conflicted.repair("minimal-change")
    plan = next(p for p in plans if p.kind == "constraint-change")
    part = next(p for p in plans if p.kind == "partition")
    with pytest.raises(IsoraError, match="only constraint-change"):
        conflicted.apply_repair(part, confirm=True)
    path = conflicted.root / "pyproject.toml"
    path.write_text(path.read_text() + "\n# edited\n")
    with pytest.raises(IsoraError, match="changed since"):
        conflicted.apply_repair(plan, confirm=True)

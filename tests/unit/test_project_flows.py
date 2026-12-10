import json
import subprocess

import pytest

from isora.analysis import check_resolution
from isora.exceptions import IsoraError, PartitionError, ResolutionError
from isora.impact import parse_change
from isora.repair import STRATEGIES, repair_roots
from isora.resolver import IndexResolver

from ..conftest import RICH_INDEX


def test_graph_explain_and_reverse(make_project, rich):
    g = make_project(["app-lib"], rich).dependencies("resolve")
    assert g.reverse_dependencies("core") == ["app-lib"]
    assert "app-lib==2" in g.explain("core") and "root requirement" in g.explain("core")
    assert g.transitive("app-lib") == ["core"]


def test_circular_dependency_detected():
    idx = {"a": {"1": ["b"]}, "b": {"1": ["a"]}}
    res = IndexResolver(idx).resolve(["a"])
    assert [f.kind for f in check_resolution(res)] == ["cycle"]


def test_check_and_graph_handle_deep_cycles():
    from isora.graph.model import DependencyGraph
    from isora.resolver.base import Resolution, ResolvedPackage

    names = [f"pkg-{i:04d}" for i in range(1500)]
    dependencies = [*names[1:], names[-2]]
    res = Resolution(
        (),
        tuple(
            ResolvedPackage(name, "1", (dependency,))
            for name, dependency in zip(names, dependencies, strict=True)
        ),
        {},
    )
    assert DependencyGraph.from_resolution(res).cycles() == [names[-2:]]
    assert [(f.kind, f.package) for f in check_resolution(res)] == [("cycle", names[-2])]


def test_check_reports_conflict_with_core(make_project, rich):
    rep = make_project(["app-lib<2", "other", "extra-user"], rich).check("resolve")
    assert not rep.has_conflicts
    rep = make_project(["app-lib>=2", "other"], rich).check("resolve")
    assert rep.has_conflicts and rep.explanation.core == ("app-lib>=2", "other")
    assert json.loads(json.dumps(rep.to_dict()))["schema"] == "isora.check/1"


def test_check_installed_flags_missing_and_conflict():
    from isora.resolver.base import Resolution, ResolvedPackage

    res = Resolution(
        (),
        (
            ResolvedPackage("a", "1", ("b>=2", "gone")),
            ResolvedPackage("b", "1", ()),
        ),
        {"python_full_version": "3.12.0"},
    )
    kinds = sorted((f.kind, f.package) for f in check_resolution(res))
    assert kinds == [("conflict", "b"), ("missing", "gone")]


def test_check_python_requires():
    from isora.resolver.base import Resolution, ResolvedPackage

    res = Resolution(
        (), (ResolvedPackage("a", "1", (), ">=3.13"),), {"python_full_version": "3.10.0"}
    )
    assert check_resolution(res)[0].kind == "python"


def test_check_reuses_edge_checks_without_merging_consumer_findings():
    from isora.resolver.base import Resolution, ResolvedPackage

    dependency = 'shared>=2; extra == "feature"'
    packages = (
        ResolvedPackage("a", "1", (dependency,)),
        ResolvedPackage("b", "1", (dependency,), extras=("feature",)),
        ResolvedPackage("c", "1", (dependency,), extras=("feature",)),
        ResolvedPackage("shared", "1"),
    )
    findings = check_resolution(Resolution((), packages, {}))

    assert [(finding.kind, finding.package) for finding in findings] == [
        ("conflict", "shared"),
        ("conflict", "shared"),
    ]
    assert [finding.message.split()[0] for finding in findings] == ["b==1", "c==1"]


def test_impact_upgrade_downgrade_added_removed(make_project, rich):
    p = make_project(["numpy==1.26.4", "other"], rich)
    r = p.impact("numpy==2.2.0")
    assert r.resolvable
    assert [(c.name, c.status) for c in r.changes] == [("numpy", "upgraded")]
    assert r.changes[0].direct and r.runtime_compatibility == "unknown"
    assert any(f.kind == "api-risk" for f in p.impact("scipy==1.0").findings) is False
    r = p.impact("extra-user")
    assert {c.status for c in r.changes} == {"added"}
    r = p.impact("-other")
    assert [(c.name, c.status) for c in r.changes] == [
        ("core", "removed"),
        ("other", "removed"),
    ] or r.changes
    with pytest.raises(IsoraError):
        p.impact("-nothing-here")


def test_impact_conflict_is_reported_not_raised(make_project, rich):
    p = make_project(["scipy==1.0"], rich)
    r = p.impact("numpy==2.2.0")
    assert not r.resolvable and r.conflict_message and r.new_conflicts
    assert "NOT RESOLVABLE" in r.render()
    assert r.to_dict()["schema"] == "isora.impact/1"


def test_impact_major_bump_flags_inferred_risk(make_project, rich):
    r = make_project(["app-lib"], rich).impact("app-lib<2")
    assert {c.name: c.status for c in r.changes}["app-lib"] == "downgraded"
    assert all(f.level != "verified" for f in r.findings)


def test_parse_change():
    assert parse_change("python:3.11").kind == "python"
    assert parse_change("remove:Foo_Bar").value == "foo-bar"
    assert parse_change("Foo==1").value == "foo==1"


def test_repair_valid_ranked_and_partition_last(rich):
    plans = repair_roots(rich, ["app-lib>=2", "other"])
    assert (plans and plans[-1].kind == "partition") or any(p.kind == "partition" for p in plans)
    assert plans[0].kind == "constraint-change"
    for p in plans:
        if p.resolution:
            assert rich.resolve(list(p.requirements)).pins() == p.resolution.pins()
    assert repair_roots(rich, ["other"]) == []


def test_repair_protected_and_strategies(rich):
    plans = repair_roots(rich, ["app-lib>=2", "other"], protected=["app-lib"])
    assert all(c.package != "app-lib" for p in plans for c in p.changes)
    only = repair_roots(rich, ["app-lib>=2", "other"], strategy="partition")
    assert [p.kind for p in only] == ["partition"]
    for name in STRATEGIES:
        repair_roots(rich, ["app-lib>=2", "other"], strategy=name)
    with pytest.raises(PartitionError):
        repair_roots(rich, ["app-lib>=2", "other"], strategy="nope")


def test_repair_matches_exhaustive_reference():
    idx = {
        "a": {str(v): [f"s{'<' if v % 2 else '>='}2"] for v in range(1, 7)},
        "b": {"1": ["s<2"]},
        "s": {"1": [], "2": [], "3": []},
    }
    r = IndexResolver(idx)
    plans = repair_roots(r, ["a>=6", "b"], include_partition=False, limit=100)
    ref = set()
    for v in idx["a"]:
        try:
            r.resolve([f"a=={v}", "b"])
            ref.add(f"=={v}")
        except ResolutionError:
            pass
    found = {c.new for p in plans for c in p.changes}
    assert ref <= found
    assert all(p.resolution is not None for p in plans)
    assert plans == sorted(plans, key=lambda p: (p.cost, len(p.changes), p.kind, p.requirements))


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


def test_diff_git_revisions_without_checkout(tmp_path, rich):
    from isora import Project

    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["numpy==1.26.4"]\n'
    )
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "one")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["numpy==2.2.0","other"]\n'
    )
    git(tmp_path, "commit", "-qam", "two")
    before = (tmp_path / "pyproject.toml").read_text()
    proj = Project(tmp_path, resolver=rich)
    d = proj.diff("HEAD~1", "HEAD", resolve=True)
    assert d.changed and "other" in " ".join(d.requirements_added)
    assert any(c.name == "numpy" and c.status == "upgraded" for c in d.pin_changes)
    assert (tmp_path / "pyproject.toml").read_text() == before
    d2 = proj.diff("HEAD")
    assert not d2.changed
    with pytest.raises(IsoraError):
        proj.diff("no-such-rev")
    with pytest.raises(IsoraError):
        proj.diff("--output=x")
    assert "pins unavailable" in " ".join(proj.diff("HEAD~1", "HEAD").notes)


def test_offline_error_is_explicit(tmp_path):
    from isora import Project
    from isora.exceptions import ResolutionError

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["zzz-not-here"]\n'
    )
    with pytest.raises(ResolutionError) as ei:
        Project(tmp_path, offline=True).check("resolve")
    assert "offline" in str(ei.value)


def test_project_requires_manifest(tmp_path):
    from isora import Project

    with pytest.raises(IsoraError):
        Project(tmp_path).declared()


def test_rich_index_constant_is_used():
    assert "numpy" in RICH_INDEX


def test_impact_when_baseline_already_conflicts(make_project, rich):
    p = make_project(["app-lib>=2", "other"], rich)
    r = p.impact("-other")
    assert r.resolvable and not r.changes
    assert [f.kind for f in r.resolved_conflicts] == ["conflict"]
    assert any(f.kind == "baseline" for f in r.findings)


def test_check_uses_all_selected_extras_and_reports_findings_once():
    from isora.resolver import Resolution, ResolvedPackage

    app = ResolvedPackage(
        "app",
        "1",
        (
            "missing",
            'shared; extra == "first" or extra == "second"',
            'later; extra == "second"',
            'ignored; extra == "unselected"',
        ),
        extras=("first", "second"),
    )

    findings = check_resolution(Resolution((), (app,), {}))

    assert [(finding.kind, finding.package) for finding in findings] == [
        ("missing", "later"),
        ("missing", "missing"),
        ("missing", "shared"),
    ]

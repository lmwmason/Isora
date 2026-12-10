"""Correctness audit: Isora's algorithms against independent brute-force references."""

import itertools
import os

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from isora.analysis.conflict import minimal_core
from isora.exceptions import ResolutionError, ResolutionImpossible
from isora.partitioning import partition
from isora.resolver import IndexResolver

from ..reference import min_blocks, min_core_size, satisfiable

PKGS = ["a", "b", "c", "d"]
SPECS = ["", ">=2", "<2", "==1", "!=2", ">=3", "<3", "==2"]
FAST = settings(
    max_examples=120,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)


@st.composite
def indexes(draw, n_pkgs=4, n_ver=3):
    idx = {}
    for p in PKGS[:n_pkgs]:
        idx[p] = {}
        for v in range(1, draw(st.integers(1, n_ver)) + 1):
            others = [q for q in PKGS[:n_pkgs] if q != p]
            deps = draw(st.lists(st.sampled_from(others), max_size=2, unique=True))
            idx[p][str(v)] = [f"{d}{draw(st.sampled_from(SPECS))}" for d in deps]
    roots = draw(st.lists(st.sampled_from(PKGS[:n_pkgs]), min_size=1, max_size=3, unique=True))
    roots = [f"{r}{draw(st.sampled_from(SPECS))}" for r in roots]
    return idx, roots


def resolvable(idx, roots):
    try:
        IndexResolver(idx).resolve(roots)
        return True
    except ResolutionError:
        return False


@FAST
@given(indexes())
def test_resolver_is_sound_and_complete_vs_bruteforce(case):
    idx, roots = case
    assert resolvable(idx, roots) == satisfiable(idx, roots)


@FAST
@given(indexes(n_pkgs=4), st.integers(0, 3))
def test_resolution_result_satisfies_everything(case, _):
    idx, roots = case
    try:
        res = IndexResolver(idx).resolve(roots)
    except ResolutionError:
        return
    pins = {p.name: p.version for p in res.packages}
    from packaging.requirements import Requirement

    for r in roots:
        q = Requirement(r)
        assert q.name in pins and q.specifier.contains(pins[q.name], prereleases=True)
    for p in res.packages:
        for dep in idx[p.name][p.version]:
            q = Requirement(dep)
            assert q.name in pins and q.specifier.contains(pins[q.name], prereleases=True)


@FAST
@given(indexes(n_pkgs=4), st.lists(st.sampled_from(PKGS), min_size=2, max_size=4, unique=True))
def test_core_is_inclusion_minimal(case, extra):
    idx, roots = case
    roots = sorted({*roots, *extra})
    r = IndexResolver(idx)
    if resolvable(idx, roots):
        return
    core = minimal_core(r, roots)
    assert set(core) <= set(roots)
    assert not resolvable(idx, core)
    for i in range(len(core)):
        smaller = core[:i] + core[i + 1 :]
        if smaller:
            assert resolvable(idx, smaller), "core is not inclusion-minimal"


SPLIT = {
    "s": {"1": [], "2": [], "3": []},
    "a": {"1": ["s>=3"]},
    "b": {"1": ["s<3"]},  # {a, b}: a 2-core
    "c": {"1": ["s<3"]},
    "d": {"1": ["s>=2"]},
    "e": {"1": ["s!=2"]},  # {c, d, e}: a 3-core whose pairs are all fine
}


def test_inclusion_minimal_is_not_minimum_cardinality():
    """Deletion filtering returns *a* minimal core; here it is not the smallest."""
    from isora.analysis.conflict import explain_conflict

    roots = ["a", "b", "c", "d", "e"]
    r = IndexResolver(SPLIT)
    assert minimal_core(r, roots) == ["c", "d", "e"]
    assert min_core_size(SPLIT, roots) == 2
    ex = explain_conflict(r, roots)
    assert ex.core == ("a", "b") and ex.minimum is True and not ex.higher_order


def test_budget_exhaustion_is_reported_not_hidden():
    from isora.analysis.conflict import explain_conflict

    ex = explain_conflict(IndexResolver(SPLIT), ["a", "b", "c", "d", "e"], max_calls=1)
    assert ex.minimum is False and ex.core == ("c", "d", "e") and ex.higher_order


def test_single_root_core_found_even_if_listed_late():
    from isora.analysis.conflict import explain_conflict

    idx = {"s": {"1": [], "2": []}, "x": {"1": ["s<2"]}, "y": {"1": ["s>=2"]}, "z": {"1": ["s>=9"]}}
    ex = explain_conflict(IndexResolver(idx), ["x", "y", "z"])
    assert ex.core == ("z",) and ex.minimum


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(indexes(n_pkgs=4), st.lists(st.sampled_from(PKGS), min_size=2, max_size=4, unique=True))
def test_explained_core_is_minimum_when_claimed(case, extra):
    from isora.analysis.conflict import explain_conflict

    idx, roots = case
    roots = sorted({*roots, *extra})
    r = IndexResolver(idx)
    try:
        ex = explain_conflict(r, roots)
    except ResolutionError:
        return
    if ex is None or not ex.minimum:
        return
    assert len(ex.core) == min_core_size(idx, roots)


@settings(max_examples=80, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    indexes(n_pkgs=4, n_ver=3), st.lists(st.sampled_from(PKGS), min_size=2, max_size=4, unique=True)
)
def test_exact_partition_matches_bruteforce_block_count(case, extra):
    idx, roots = case
    roots = sorted(
        {r.split("=")[0].split(">")[0].split("<")[0].split("!")[0] for r in roots} | set(extra)
    )
    ref = min_blocks(idx, roots)
    try:
        plan = partition(roots, IndexResolver(idx), strategy="exact", explain=False)
    except ResolutionError:
        assert ref is None
        return
    assert ref == len(plan.environments)
    greedy = partition(roots, IndexResolver(idx), explain=False)
    assert len(greedy.environments) >= ref
    for env in greedy.environments:
        assert satisfiable(idx, list(env.roots))


def test_deterministic_across_hash_seeds(tmp_path):
    import subprocess
    import sys

    code = (
        "import json,sys;sys.path.insert(0,'tests');"
        "from conftest import RICH_INDEX;from isora.resolver import IndexResolver;"
        "from isora import partition;from isora.repair import repair_roots;"
        "r=IndexResolver(RICH_INDEX);"
        "p=partition(['app-lib>=2','other','extra-user','scipy'],r).summary();"
        "q=[x.to_dict() for x in repair_roots(r,['app-lib>=2','other'])];"
        "print(json.dumps([p,q],sort_keys=True))"
    )
    outs = {
        subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={
                **{k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "TEMP", "TMP")},
                "PYTHONHASHSEED": seed,
                "PATH": "",
            },
        ).stdout
        for seed in ("0", "1", "42", "random")
    }
    assert len(outs) == 1


def test_repair_candidates_complete_for_single_root_changes(rich):
    from isora.repair import repair_roots

    roots = ["app-lib>=2", "other"]
    plans = repair_roots(rich, roots, include_partition=False, limit=1000)
    got = {tuple(p.requirements) for p in plans}
    names = {"app-lib": rich.versions("app-lib"), "other": rich.versions("other")}
    expected = set()
    for victim, vers in names.items():
        for v in vers:
            new = sorted([f"{victim}=={v}" if x.startswith(victim) else x for x in roots])
            if resolvable_set(rich, new):
                expected.add(tuple(new))
    assert expected <= got


def resolvable_set(r, roots):
    try:
        r.resolve(roots)
        return True
    except ResolutionError:
        return False


def test_repair_ranking_is_sorted_by_documented_cost(rich):
    from isora.repair import STRATEGIES, repair_roots

    for name in STRATEGIES:
        plans = repair_roots(rich, ["app-lib>=2", "other"], strategy=name, limit=50)
        w = STRATEGIES[name].weights
        for p in plans:
            assert p.cost == pytest.approx(sum(getattr(w, k) * v for k, v in p.breakdown.items()))
        non_part = [p for p in plans if p.kind != "partition"] if name != "partition" else plans
        assert [p.cost for p in non_part] == sorted(p.cost for p in non_part)


def test_protected_constraints_never_violated(rich):
    from isora.repair import repair_roots

    for prot in (["app-lib"], ["other"], ["app-lib", "other"]):
        for p in repair_roots(rich, ["app-lib>=2", "other"], protected=prot, limit=50):
            assert all(c.package not in prot for c in p.changes)


def test_unrelated_roots_never_modified(rich):
    from isora.repair import repair_roots

    roots = ["app-lib>=2", "other", "numpy==1.26.4"]
    for p in repair_roots(rich, roots, limit=50):
        assert "numpy==1.26.4" in p.requirements
    assert itertools is not None


def _manifest(tmp_path, newline):
    body = '[project]\nname="d"\nversion="0"\ndependencies=[\n  "app-lib>=2",\n  "other",\n]\n'
    (tmp_path / "pyproject.toml").write_bytes(body.replace("\n", newline).encode())
    return tmp_path / "pyproject.toml"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_apply_preserves_line_endings_and_is_atomic(tmp_path, rich, newline):
    from isora import Project

    path = _manifest(tmp_path, newline)
    proj = Project(tmp_path, resolver=rich)
    plan = next(p for p in proj.repair() if p.kind == "constraint-change")
    proj.apply_repair(plan, confirm=True)
    data = path.read_bytes()
    assert data.count(b"\r\n") == (data.count(b"\n") if newline == "\r\n" else 0)
    assert not list(tmp_path.glob("*.tmp"))


def test_second_apply_keeps_first_backup(tmp_path, rich):
    from isora import Project

    path = _manifest(tmp_path, "\n")
    first = path.read_bytes()
    for _ in range(2):
        proj = Project(tmp_path, resolver=rich)
        plans = [p for p in proj.repair() if p.kind == "constraint-change"]
        if not plans:
            break
        proj.apply_repair(plans[0], confirm=True)
    assert (tmp_path / "pyproject.toml.isora-bak").read_bytes() == first


def test_failed_validation_restores_exact_bytes(tmp_path, rich, monkeypatch):
    from isora import Project
    from isora.exceptions import IsoraError

    path = _manifest(tmp_path, "\r\n")
    before = path.read_bytes()
    proj = Project(tmp_path, resolver=rich)
    plan = next(p for p in proj.repair() if p.kind == "constraint-change")
    real = rich.resolve
    state = {"n": 0}

    def flaky(reqs):
        state["n"] += 1
        raise ResolutionImpossible("forced", reqs)

    monkeypatch.setattr(rich, "resolve", flaky)
    with pytest.raises(IsoraError, match="restored"):
        proj.apply_repair(plan, confirm=True)
    monkeypatch.setattr(rich, "resolve", real)
    assert path.read_bytes() == before


def test_behind_rank_reflects_resolved_version(rich):
    from isora.repair import repair_roots

    plans = repair_roots(
        rich, ["app-lib>=2", "other"], strategy="prefer-newer", include_partition=False, limit=20
    )
    by_new = {tuple(p.requirements): p.breakdown["behind"] for p in plans}
    assert by_new[("app-lib==1", "other")] == 1.0  # app-lib versions: 2 (rank 0), 1 (rank 1)


def test_repair_finds_two_change_fix_needing_a_second_core():
    """Regression: fixing the first core exposed a different conflict (found by the benchmark)."""
    idx = {
        "s0": {"1": [], "2": [], "3": [], "4": []},
        "s1": {"1": [], "2": [], "3": [], "4": []},
        "r0": {"1": ["s0", "s1<2"], "2": ["s1<2"], "3": ["s0"]},
        "r1": {"1": ["s1==1", "s0!=2"], "2": ["s0"]},
        "r2": {"1": ["s0>=2", "s1==1"], "2": ["s0>=2", "s1>=3"], "3": ["s1==1", "s0"]},
        "r3": {"1": ["s1>=2", "s0"], "2": ["s0==1", "s1>=2"], "3": ["s0==1", "s1>=2"]},
    }
    from isora.repair import repair_roots

    roots = ["r0==1", "r1<3", "r2==1", "r3==1"]
    assert not satisfiable(idx, roots)
    plans = [p for p in repair_roots(IndexResolver(idx), roots, include_partition=False, limit=50)
             if p.kind == "constraint-change"]  # fmt: skip
    assert plans and len(plans[0].changes) == 2
    assert all(satisfiable(idx, list(p.requirements)) for p in plans)


def test_resolve_command_uses_child_path_not_parent_path(tmp_path):
    """Regression (found on Windows CI): `python` must resolve against the environment's PATH."""
    import stat
    import sys

    from isora.verification.verify import resolve_command

    name = "isora-probe-tool.exe" if sys.platform == "win32" else "isora-probe-tool"
    tool = tmp_path / name
    tool.write_text("")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    out = resolve_command(["isora-probe-tool", "--x"], {"PATH": str(tmp_path)})
    assert out[1:] == ["--x"] and os.path.samefile(out[0], tool)
    assert (
        resolve_command(["definitely-missing-tool"], {"PATH": str(tmp_path)})[0]
        == "definitely-missing-tool"
    )


def test_first_valid_repairs_multiple_independent_conflicts_with_protected_pins():
    from isora.repair import repair_roots
    from isora.resolver import CachedResolver

    index = {}
    roots = []
    fixed = []
    for number in range(4):
        shared, a, b = f"shared-{number}", f"plugin-a-{number}", f"plugin-b-{number}"
        index[shared] = {"1": [], "2": []}
        index[a] = {"1": [f"{shared}==1"], "2": [f"{shared}==2"]}
        index[b] = {"1": [f"{shared}==2"]}
        roots.extend((f"{a}==1", f"{b}==1"))
        fixed.append(b)
    resolver = CachedResolver(IndexResolver(index))
    plans = repair_roots(
        resolver, roots, protected=fixed, first_valid=True, max_changes=4, include_partition=False
    )
    assert len(plans) == 1 and len(plans[0].changes) == 4
    assert not set(fixed).intersection(change.package for change in plans[0].changes)
    assert resolver.resolve(plans[0].requirements) == plans[0].resolution
    assert not repair_roots(
        resolver, roots, protected=fixed, first_valid=True, max_changes=3, include_partition=False
    )


def test_first_valid_falls_back_when_broad_relaxation_would_exceed_limit():
    from isora.repair import repair_roots

    index = {
        "shared": {"1": [], "2": []},
        "a": {"1": ["shared==1"], "2": ["shared==2"]},
        "b": {"1": ["shared==2"], "2": ["shared==2"]},
        "unrelated": {"1": [], "2": []},
    }
    roots = ["a==1", "b==1", "unrelated==1"]
    quick_resolver = IndexResolver(index)
    plans = repair_roots(
        quick_resolver, roots, first_valid=True, max_changes=1, include_partition=False
    )
    ranked_resolver = IndexResolver(index)
    ranked = repair_roots(ranked_resolver, roots, max_changes=1, include_partition=False)

    assert len(plans) == 1
    assert len(plans[0].changes) == 1 and plans[0].changes[0].package == "a"
    assert plans[0].notes == ("first validated repair",)
    assert len(ranked) > 1
    assert quick_resolver.calls < ranked_resolver.calls


def test_first_valid_falls_back_to_guided_multi_edit_search():
    from isora.repair import repair_roots

    index = {
        "a": {"1": ["shared==1"], "2": ["shared==2"]},
        "b": {"1": ["shared==2"]},
        "c": {"1": ["other==1"], "2": ["other==2"]},
        "d": {"1": ["other==2"]},
        "shared": {"1": [], "2": []},
        "other": {"1": [], "2": []},
        "unrelated": {"1": [], "2": []},
    }
    roots = ["a==1", "b", "c==1", "d", "unrelated==1"]
    resolver = IndexResolver(index)
    plans = repair_roots(resolver, roots, first_valid=True, max_changes=2, include_partition=False)
    ranked_resolver = IndexResolver(index)
    ranked = repair_roots(ranked_resolver, roots, max_changes=2, include_partition=False)

    assert len(plans) == 1 and len(ranked) > 1
    assert {change.package for change in plans[0].changes} == {"a", "c"}
    assert plans[0].notes == ("first validated repair",)
    assert resolver.calls < ranked_resolver.calls
    assert resolver.resolve(plans[0].requirements) == plans[0].resolution


def test_ranked_repair_reuses_confirmed_cores_across_branches():
    from itertools import product

    from isora.repair import repair_roots
    from isora.resolver import CachedResolver

    index = {}
    roots = []
    protected = []
    choices = []
    for i in range(3):
        a, b, shared = (f"group-{i}-{suffix}" for suffix in ("a", "b", "shared"))
        index[a] = {"1": [f"{shared}==1"], "2": [f"{shared}==2"]}
        index[b] = {"1": [f"{shared}==2"]}
        index[shared] = {"1": [], "2": []}
        roots.extend((f"{a}==1", f"{b}==1"))
        protected.append(b)
        choices.append((a, f"{a}==2"))

    backend = IndexResolver(index)
    plans = repair_roots(
        CachedResolver(backend),
        roots,
        protected=protected,
        max_changes=3,
        limit=8,
        include_partition=False,
    )

    assert backend.calls <= 40  # The previous search used 49 actual resolver calls.
    assert {plan.requirements for plan in plans} == {
        tuple(sorted((*changed, *(f"{name}==1" for name in protected))))
        for changed in product(*choices)
    }
    for plan in plans:
        assert len(plan.changes) == 3
        assert backend.resolve(plan.requirements) == plan.resolution


def test_core_trimming_skips_irrelevant_roots_without_changing_core_order():
    # There are two disjoint conflicts. Sorted deletion should keep the later pair.
    index = {
        "a-left": {"1": ["early==1"]},
        "b-right": {"1": ["early==2"]},
        "early": {"1": [], "2": []},
        "y-left": {"1": ["late==1"]},
        "z-right": {"1": ["late==2"]},
        "late": {"1": [], "2": []},
    }
    unrelated = [f"neutral-{i:03}" for i in range(96)]
    index.update({name: {"1": []} for name in unrelated})
    roots = ["z-right", "b-right", *reversed(unrelated), "a-left", "y-left"]
    resolver = IndexResolver(index)

    assert minimal_core(resolver, roots) == ["y-left", "z-right"]
    assert resolver.calls < 24


def test_core_trimming_keeps_every_member_of_dense_higher_order_conflict():
    roots = [f"plugin-{i:02}" for i in range(1, 13)]
    index = {name: {"1": [f"shared!={i}"]} for i, name in enumerate(roots, 1)}
    index["shared"] = {str(i): [] for i in range(1, 13)}
    resolver = IndexResolver(index)

    assert minimal_core(resolver, roots) == roots
    assert resolver.calls == len(roots)

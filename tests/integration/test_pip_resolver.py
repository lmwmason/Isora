"""PipResolver against a local wheel directory: no network needed."""

import pytest

from isora import partition
from isora.exceptions import NoMatchingDistribution, ResolutionImpossible
from isora.resolver import IndexConfig, PipResolver

from ..fixtures.wheels import build_wheel

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def wheels(tmp_path_factory):
    d = tmp_path_factory.mktemp("wheels")
    build_wheel(d, "base-lib", "1.0")
    build_wheel(d, "base-lib", "2.0")
    build_wheel(d, "old-app", "1.0", ["base-lib<2"])
    build_wheel(d, "old-app", "2.0", ["base-lib>=2"])
    build_wheel(d, "new-app", "1.0", ["base-lib>=2"])
    build_wheel(d, "neutral", "1.0", ["base-lib"])
    build_wheel(d, "extras", "1.0", ['neutral ; extra == "more"'])
    return d


@pytest.fixture
def pip(wheels):
    return PipResolver(IndexConfig(find_links=(str(wheels),), no_index=True))


def test_resolve_transitive_with_hashes(pip):
    res = pip.resolve(["neutral"])
    assert res.pins() == ["base-lib==2.0", "neutral==1.0"]
    assert all(p.hashes for p in res.packages)
    assert all("/" not in (p.source or "") for p in res.packages)


def test_conflict_is_classified(pip):
    with pytest.raises(ResolutionImpossible):
        pip.resolve(["old-app<2", "new-app"])
    with pytest.raises(ResolutionImpossible):
        pip.resolve(["base-lib==1.0", "base-lib==2.0"])


def test_missing_is_not_a_conflict(pip):
    with pytest.raises(NoMatchingDistribution):
        pip.resolve(["does-not-exist"])


def test_extras(pip):
    assert "neutral" in {p.name for p in pip.resolve(["extras[more]"]).packages}


def test_versions_listing(pip):
    assert pip.versions("base-lib") == ["2.0", "1.0"]


def test_partition_and_repair_with_real_pip(pip):
    plan = partition(["old-app<2", "new-app", "neutral"], pip, strategy="exact")
    assert len(plan.environments) == 2
    plan.validate(pip)
    from isora.repair import repair_roots

    plans = repair_roots(pip, ["old-app<2", "new-app"], limit=10)
    assert plans[0].kind == "constraint-change" and plans[0].resolution is not None
    assert any(p.kind == "partition" for p in plans)


def test_cached_resolver_with_constraints(wheels):
    r = PipResolver(
        IndexConfig(find_links=(str(wheels),), no_index=True), constraints=["base-lib<2"]
    )
    assert r.resolve(["neutral"]).get("base-lib").version == "1.0"


def test_python_incompatible_is_classified(wheels):
    from isora.exceptions import PythonIncompatible

    build_wheel(wheels, "future-only", "1.0", requires_python=">=99")
    r = PipResolver(IndexConfig(find_links=(str(wheels),), no_index=True))
    with pytest.raises(PythonIncompatible):
        r.resolve(["future-only"])


def test_several_python_incompatible_candidates_are_classified(wheels):
    from isora.exceptions import PythonIncompatible

    for version in ("1.0", "2.0"):  # pip words this case "Packages require a different Python"
        build_wheel(wheels, "future-only", version, requires_python=">=99")
    r = PipResolver(IndexConfig(find_links=(str(wheels),), no_index=True))
    with pytest.raises(PythonIncompatible):
        r.resolve(["future-only>=1"])


def test_local_batch_preserves_order_findings_and_cache(pip, tmp_path):
    from isora.resolver import CachedResolver

    cached = CachedResolver(pip, cache_dir=tmp_path)
    requests = [
        ["neutral"],
        ["old-app<2", "new-app"],
        ["does-not-exist"],
        ["neutral"],
    ]
    results = cached.resolve_local_batch(requests)
    assert results[0].pins() == ["base-lib==2.0", "neutral==1.0"]
    assert isinstance(results[1], ResolutionImpossible)
    assert isinstance(results[2], NoMatchingDistribution)
    assert results[3] == results[0]
    assert cached.misses == 3 and cached.resolve(["neutral"]) == results[0]
    with pytest.raises(ResolutionImpossible):
        cached.resolve(["new-app", "old-app<2"])
    assert cached.misses == 3


@pytest.mark.parametrize(("neutral", "expected_calls"), [("neutral==1.0", 2), ("neutral>=1", 3)])
def test_first_valid_only_reuses_pip_solution_for_safe_exact_pins(
    pip, monkeypatch, neutral, expected_calls
):
    from isora.repair import repair_roots
    from isora.resolver import CachedResolver, Resolution, ResolvedPackage

    roots = ["old-app==1.0", "new-app==1.0", neutral]
    current = Resolution((), (ResolvedPackage("new-app", "1.0"),), {})
    actual_resolve = pip.resolve
    calls = []

    def count(requirements):
        calls.append(tuple(sorted(requirements)))
        return actual_resolve(requirements)

    monkeypatch.setattr(pip, "resolve", count)
    plans = repair_roots(
        CachedResolver(pip), roots, protected=["new-app"], current=current,
        first_valid=True, include_partition=False,
    )  # fmt: skip
    assert len(plans) == 1 and len(calls) == expected_calls
    assert plans[0].requirements == ("neutral==1.0" if expected_calls == 2 else neutral,
                                      "new-app==1.0", "old-app")  # fmt: skip
    assert plans[0].resolution == actual_resolve(plans[0].requirements)


def test_repair_batches_local_baseline_and_preserves_cost(pip, monkeypatch):
    from isora.repair import repair_roots
    from isora.resolver import CachedResolver

    roots = ["new-app==1.0", "old-app==1.0", "neutral==1.0"]
    expected = repair_roots(pip, roots, first_valid=True, include_partition=False)
    resolver = CachedResolver(pip)
    actual_batch = resolver.resolve_local_batch
    batches = []

    def capture(sets):
        batches.append([tuple(reqs) for reqs in sets])
        return actual_batch(sets)

    monkeypatch.setattr(resolver, "resolve_local_batch", capture)
    plans = repair_roots(resolver, roots, first_valid=True, include_partition=False)

    assert plans == expected
    assert [(root,) for root in sorted(roots)] in batches


def test_repair_skips_baseline_when_no_candidate_needs_scoring(pip, monkeypatch):
    from isora.repair import repair_roots
    from isora.resolver import CachedResolver

    roots = ["new-app==1.0", "old-app==1.0", "neutral==1.0"]
    resolver = CachedResolver(pip)
    actual_resolve = pip.resolve
    calls = []

    def capture(requirements):
        calls.append(tuple(requirements))
        return actual_resolve(requirements)

    monkeypatch.setattr(pip, "resolve", capture)
    plans = repair_roots(
        resolver,
        roots,
        core=roots[:2],
        protected=["old-app", "new-app", "neutral"],
        first_valid=True,
        include_partition=False,
    )

    assert plans == []
    assert calls == [tuple(sorted(roots))]

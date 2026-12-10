import itertools

import pytest

from isora.exceptions import NoMatchingDistribution, ResolutionImpossible
from isora.resolver import CachedResolver, IndexResolver, merge_requirements


def test_resolves_transitive(resolver):
    res = resolver.resolve(["lib"])
    assert res.pins() == ["lib==2", "sub==1"]


def test_conflict_is_impossible(resolver):
    with pytest.raises(ResolutionImpossible):
        resolver.resolve(["a", "b"])


def test_missing_distribution(resolver):
    with pytest.raises(NoMatchingDistribution):
        resolver.resolve(["nope"])


def test_marker_cache_uses_resolver_environment_and_active_extras():
    resolver = IndexResolver(
        {
            "app": {"1": ['child; extra == "feature" and python_version >= "3.10"']},
            "child": {"1": []},
        },
        environment={"python_version": "3.12"},
    )
    first = resolver.resolve(["app[feature]"])
    assert first.pins() == ["app==1", "child==1"]
    first.marker_environment["python_version"] = "3.8"

    assert resolver.resolve(["app"]).pins() == ["app==1"]
    again = resolver.resolve(["app[feature]"])
    assert again.pins() == ["app==1", "child==1"]
    assert again.marker_environment["python_version"] == "3.12"


def test_conflict_traces_transitive_extra_to_its_requesting_version():
    index = {
        "a-root": {"1": [], "2": ["feature[bad]"]},
        "feature": {"1": ['bridge[late]; extra == "bad"']},
        "bridge": {"1": ['missing; extra == "late"']},
    }
    result = IndexResolver(index).resolve(["a-root", "feature", "bridge"])
    assert result.pins() == ["a-root==1", "bridge==1", "feature==1"]
    assert result.get("feature").extras == ()
    assert result.get("bridge").extras == ()


def test_extras_activate_dependencies():
    idx = {"p": {"1": ['q ; extra == "fast"']}, "q": {"1": []}}
    r = IndexResolver(idx)
    assert r.resolve(["p"]).pins() == ["p==1"]
    assert r.resolve(["p[fast]"]).pins() == ["p==1", "q==1"]


def test_markers_filter():
    idx = {"p": {"1": ['q ; python_version < "3"']}, "q": {"1": []}}
    assert IndexResolver(idx).resolve(["p"]).pins() == ["p==1"]


def test_cache_hits_and_conflicts(resolver):
    cached = CachedResolver(resolver)
    cached.resolve(["c"])
    cached.resolve(["c"])
    assert (cached.hits, cached.misses) == (1, 1)
    for _ in range(2):
        with pytest.raises(ResolutionImpossible):
            cached.resolve(["a", "b"])
    assert resolver.calls == 2


def test_disk_cache_roundtrip(resolver, tmp_path):
    CachedResolver(resolver, cache_dir=tmp_path).resolve(["lib"])
    second = CachedResolver(IndexResolver({}), cache_dir=tmp_path)
    assert second.resolve(["lib"]).pins() == ["lib==2", "sub==1"]


def test_merge_requirements_combines_same_name():
    env = {"python_version": "3.12"}
    assert merge_requirements(["Numpy>=1", "numpy<3", 'x ; python_version<"3"'], env) == [
        "numpy<3,>=1"
    ]


def test_pip_resolver_passes_extra_args_and_date_cutoff():
    from isora.resolver import PipResolver

    r = PipResolver(
        extra_args=["--python-version", "3.12", "--only-binary=:all:"],
        uploaded_prior_to="2023-10-26T14:25:58Z",
    )
    cmd = r._command(["numpy==1.23.3"])
    assert cmd[-1] == "numpy==1.23.3"
    for flag in ("--python-version", "3.12", "--only-binary=:all:", "--uploaded-prior-to"):
        assert flag in cmd
    assert cmd[cmd.index("--uploaded-prior-to") + 1] == "2023-10-26T14:25:58Z"


def test_pip_lists_cutoff_versions_from_configured_index(monkeypatch):
    import subprocess

    from isora.resolver import IndexConfig, PipResolver

    index = IndexConfig(index_url="https://packages.example.org/simple")
    cutoff = "2023-10-26T14:25:58Z"
    calls = []

    def pip_index(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "Available versions: 2, 1\n", "")

    monkeypatch.setattr("isora.resolver.pip.pip_base_command", lambda python: ("pip",))
    monkeypatch.setattr("isora.resolver.pip.subprocess.run", pip_index)
    assert PipResolver(index, uploaded_prior_to=cutoff).versions("demo") == ["2", "1"]
    assert calls == [
        [
            "pip",
            "index",
            "versions",
            "demo",
            "--disable-pip-version-check",
            "--index-url",
            index.index_url,
            "--uploaded-prior-to",
            cutoff,
        ]
    ]


def test_resolver_backtracks_after_a_deep_chain_with_a_cycle():
    names = [f"node-{i:04}" for i in range(1500)]
    index = {name: {"1": [dependency]} for name, dependency in itertools.pairwise(names)}
    # The newest root version fails after traversing the entire chain.
    # The older version closes a compatible cycle instead.
    index[names[0]]["2"] = [names[1]]
    index[names[-1]] = {"1": [f"{names[0]}==1"]}
    result = IndexResolver(index).resolve([names[0]])

    assert len(result.packages) == len(names)
    assert result.get(names[0]).version == "1"
    assert result.get(names[-1]).requires == (f"{names[0]}==1",)


def test_resolver_expands_extras_added_to_already_pinned_cycle_members():
    index = {
        "a": {"1": ['b[late]; extra == "more"', 'd; extra == "again"']},
        "b": {"1": ['a[again]; extra == "late"']},
        "c": {"1": ["b", "a[more]"]},
        "d": {"1": []},
    }
    result = IndexResolver(index).resolve(["a", "b", "c"])

    assert result.pins() == ["a==1", "b==1", "c==1", "d==1"]
    assert result.get("a").extras == ("again", "more")
    assert result.get("b").extras == ("late",)


def test_candidate_priority_changes_and_backtracking_restore_pending_versions():
    index = {
        "a": {"2": ["c==2"], "1": ["c==1"]},
        "b": {"3": ["c==1"], "2": ["c==1"], "1": ["c==1"]},
        "c": {"3": [], "2": [], "1": []},
    }
    # Choosing a==2 narrows c to a single candidate and eventually fails.
    # Restoring that branch must let a==1 select a different c candidate.
    result = IndexResolver(index).resolve(["b", "c", "a"])

    assert result.pins() == ["a==1", "b==3", "c==1"]


def test_reused_domains_keep_conflict_causes_local_to_each_resolution():
    resolver = IndexResolver(
        {
            "a": {"2": ["shared<=1"], "1": []},
            "b": {"2": ["shared>=2"], "1": []},
            "shared": {"1": [], "2": []},
        }
    )
    assert resolver.resolve(["a", "shared>=2"]).pins() == ["a==1", "shared==2"]
    assert resolver.resolve(["a", "b"]).pins() == ["a==2", "b==1", "shared==1"]
    assert resolver.resolve(["b", "shared<=1"]).pins() == ["b==1", "shared==1"]


@pytest.mark.parametrize("with_local", [False, True])
def test_range_narrowing_preserves_inclusive_bounds_and_local_versions(with_local):
    index = {
        "a": {"1": ["shared>=10"]},
        "b": {"1": ["shared<=40"]},
        "shared": {str(version): [] for version in range(1, 101)},
    }
    expected = "40"
    if with_local:
        expected = "40+vendor"
        index["shared"][expected] = []
    resolver = IndexResolver(index, constraints=["shared<=90"])
    assert resolver.resolve(["a", "b"]).get("shared").version == expected


@pytest.mark.parametrize("with_extra", [False, True])
def test_late_conflict_jumps_over_unrelated_version_choices(monkeypatch, with_extra):
    noise = [f"m-noise-{i:02d}" for i in range(12)]
    index = {name: {"1": [], "2": []} for name in noise}
    index.update(
        {
            "a-root": {"1": [], "2": ["z-a", "z-b"]},
            "z-a": {version: ["z-b>=2"] for version in ("1", "2", "3")},
            "z-b": {"1": ["z-a==1"], "2": ["z-a==4"], "3": ["z-a==4"]},
        }
    )
    roots = ["a-root", *noise]
    expected = ["a-root==1", *(f"{name}==2" for name in noise)]
    if with_extra:
        index["a-root"]["2"] = ["feature[bad]"]
        index["feature"] = {"1": ['z-a; extra == "bad"', 'z-b; extra == "bad"']}
        roots.append("feature")
        expected.append("feature==1")
    resolver = IndexResolver(index)
    expand = resolver._expand
    attempts = 0

    def count(state, name):
        nonlocal attempts
        attempts += 1
        return expand(state, name)

    monkeypatch.setattr(resolver, "_expand", count)

    result = resolver.resolve(roots)

    assert result.pins() == sorted(expected)
    assert attempts < 50


def test_extra_failure_backtracks_to_the_requesting_version():
    index = {
        "app": {"2": ["plugin[compat]"], "1": ["plugin"]},
        "plugin": {"1": ['shared==2; extra == "compat"']},
        "shared": {"1": [], "2": []},
    }

    result = IndexResolver(index).resolve(["app", "shared==1"])

    assert result.pins() == ["app==1", "plugin==1", "shared==1"]
    assert result.get("plugin").extras == ()

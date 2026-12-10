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

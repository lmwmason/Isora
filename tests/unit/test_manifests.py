import pytest

from isora.config import parse_config
from isora.exceptions import ConfigError
from isora.project.manifests import (
    poetry_constraint_to_pep440,
    read_poetry_lock,
    read_pyproject,
    read_requirements,
    read_uv_lock,
)


def test_pyproject_project_groups_and_extras():
    m = read_pyproject(
        """
[project]
name="x"
requires-python=">=3.10"
dependencies=["Requests>=2", "numpy"]
[project.optional-dependencies]
fast=["orjson"]
[dependency-groups]
test=["pytest"]
dev=[{include-group="test"}, "ruff"]
"""
    )
    assert m.requirements == ["numpy", "requests>=2"]
    assert m.groups["extra:fast"] == ["orjson"]
    assert m.groups["group:dev"] == ["pytest", "ruff"]
    assert m.requires_python == ">=3.10"


def test_pyproject_invalid_toml_and_requirement_are_diagnostics():
    assert "invalid TOML" in read_pyproject("[[[").diagnostics[0]
    m = read_pyproject('[project]\ndependencies=["not valid!!"]')
    assert m.requirements == [] and "skipped invalid" in m.diagnostics[0]


@pytest.mark.parametrize(
    ("spec", "want"),
    [
        ("^1.2.3", ">=1.2.3,<2"),
        ("^0.2.3", ">=0.2.3,<0.3"),
        ("^0.0.3", ">=0.0.3,<0.0.4"),
        ("~1.2.3", ">=1.2.3,<1.3"),
        ("*", ""),
        ("1.2.3", "==1.2.3"),
        (">=1,<3", ">=1,<3"),
        ("^1 || ^2", None),
    ],
)
def test_poetry_constraints(spec, want):
    assert poetry_constraint_to_pep440(spec) == want


def test_poetry_pyproject():
    m = read_pyproject(
        '[tool.poetry.dependencies]\npython="^3.10"\nrequests="^2.0"\n'
        'gitdep={git="https://x/y.git"}\n[tool.poetry.group.dev.dependencies]\npytest="*"\n'
    )
    assert m.requirements == ["requests<3,>=2.0"]
    assert m.groups["group:dev"] == ["pytest"]
    assert any("git/path/url" in d for d in m.diagnostics)


FILES = {
    "requirements.txt": "# c\nflask>=2 \\\n   --hash=sha256:abc\n-r base.txt\n-c cons.txt\n"
    "-e .\n--index-url https://x\nweird line here!\n",
    "base.txt": "click\n",
    "cons.txt": "click<9\n",
}


def test_requirements_includes_constraints_and_diagnostics():
    m = read_requirements("requirements.txt", FILES.get)
    assert m.requirements == ["click", "flask>=2"]
    assert m.constraints == ["click<9"]
    text = " ".join(m.diagnostics)
    assert "unsupported option" in text and "not applied" in text and "unsupported line" in text


def test_requirements_cycle_and_missing():
    files = {
        "a.txt": "-r b.txt\n",
        "b.txt": "-r a.txt\nx\n",
    }
    m = read_requirements("a.txt", files.get)
    assert "circular" in " ".join(m.diagnostics) and m.requirements == ["x"]
    assert "not found" in read_requirements("zzz.txt", files.get).diagnostics[0]


UV = """
requires-python = ">=3.10"
[[package]]
name = "demo"
version = "0"
source = { virtual = "." }
dependencies = [{ name = "a" }]
[package.metadata]
requires-dist = [{ name = "a", specifier = ">=1" }]
[[package]]
name = "a"
version = "1.2"
dependencies = [{ name = "b" }, { name = "win-only", marker = "sys_platform == 'win32-never'" }]
[[package]]
name = "b"
version = "3.0"
[[package]]
name = "win-only"
version = "9"
[[package]]
name = "orphan"
version = "1"
"""


def test_uv_lock():
    m = read_uv_lock(UV)
    assert m.requirements == ["a>=1"]
    assert m.resolution.pins() == ["a==1.2", "b==3.0"]


def test_poetry_lock():
    text = (
        '[[package]]\nname="a"\nversion="1.0"\npython-versions=">=3.8"\n'
        '[package.dependencies]\nb="^2.0"\n[[package]]\nname="b"\nversion="2.1"\n'
        '[metadata]\npython-versions="^3.10"\n'
    )
    m = read_poetry_lock(text, ["a"])
    assert m.resolution.pins() == ["a==1.0", "b==2.1"]
    assert m.requires_python == ">=3.10,<4"


def test_config_validation():
    assert parse_config({"protected": ["numpy"]}).protected == ("numpy",)
    with pytest.raises(ConfigError):
        parse_config({"bogus": 1})
    with pytest.raises(ConfigError):
        parse_config({"strategy": "nope"})
    with pytest.raises(ConfigError):
        parse_config({"verify": {"timeout": -1}})


def test_installed_metadata_preserves_legacy_dependencies(tmp_path, monkeypatch):
    from importlib import metadata

    from isora.project import read_installed

    wheel = tmp_path / "wheel_demo-1.0.dist-info"
    wheel.mkdir()
    (wheel / "METADATA").write_text("Name: wheel-demo\nVersion: 1.0\n")
    egg = tmp_path / "legacy_demo-1.0.egg-info"
    egg.mkdir()
    (egg / "PKG-INFO").write_text("Name: legacy-demo\nVersion: 1.0\n")
    (egg / "requires.txt").write_text("wheel-demo>=1\n")
    monkeypatch.setattr(
        metadata, "distributions", lambda: metadata.Distribution.discover(path=[str(tmp_path)])
    )

    resolution = read_installed().resolution

    assert resolution is not None
    assert resolution.get("wheel-demo").requires == ()
    assert resolution.get("legacy-demo").requires == ("wheel-demo>=1",)


@pytest.mark.parametrize("summary", ["Plain summary", "A résumé", "A folded\n summary"])
def test_installed_metadata_matches_standard_parser(tmp_path, monkeypatch, summary):
    from importlib import metadata

    from isora.project import read_installed

    info = tmp_path / "sample-1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nnAmE: sample\nVersion: 1\n"
        f"Summary: {summary}\n"
        'Requires-Dist: shared>=1; python_version >= "3.10"\n'
        "Requires-Dist: second\nRequires-Python: >=3.10\n\n"
        "Requires-Dist: description-text\n",
        encoding="utf-8",
    )
    dist = next(metadata.Distribution.discover(path=[str(tmp_path)]))
    monkeypatch.setattr(metadata, "distributions", lambda: iter((dist,)))

    resolution = read_installed().resolution
    assert resolution is not None
    package = resolution.get("sample")
    assert package.version == dist.version
    assert package.requires == tuple(dist.requires or ())
    assert package.requires_python == dist.metadata["Requires-Python"]


def test_uv_lock_reports_forked_versions_instead_of_hiding_them():
    text = (
        '[[package]]\nname="app"\nversion="0.1"\nsource={virtual="."}\n'
        '[package.metadata]\nrequires-dist=[{name="lib"}]\n'
        '[[package]]\nname="lib"\nversion="2.0"\n'
        '[[package]]\nname="lib"\nversion="1.0"\n'
    )
    m = read_uv_lock(text)
    assert any("apply to this environment" in d and "lib" in d for d in m.diagnostics)


# Written by ``uv lock`` (uv 0.12.19) for a project that needs lib<2 before Python 3.10 and lib>=2
# from 3.10 on, so the lock forks on the interpreter version.
FORKED_UV_LOCK = 'version = 1\nrevision = 3\nrequires-python = ">=3.9"\nresolution-markers = [\n    "python_full_version >= \'3.10\'",\n    "python_full_version < \'3.10\'",\n]\n\n[[package]]\nname = "demo"\nversion = "0.1"\nsource = { virtual = "." }\ndependencies = [\n    { name = "lib", version = "1.0", source = { registry = "wheels" }, marker = "python_full_version < \'3.10\'" },\n    { name = "lib", version = "2.0", source = { registry = "wheels" }, marker = "python_full_version >= \'3.10\'" },\n]\n\n[package.metadata]\nrequires-dist = [\n    { name = "lib", marker = "python_full_version < \'3.10\'", specifier = "<2" },\n    { name = "lib", marker = "python_full_version >= \'3.10\'", specifier = ">=2" },\n]\n\n[[package]]\nname = "lib"\nversion = "1.0"\nsource = { registry = "wheels" }\nresolution-markers = [\n    "python_full_version < \'3.10\'",\n]\nwheels = [\n    { path = "lib-1.0-py3-none-any.whl" },\n]\n\n[[package]]\nname = "lib"\nversion = "2.0"\nsource = { registry = "wheels" }\nresolution-markers = [\n    "python_full_version >= \'3.10\'",\n]\nwheels = [\n    { path = "lib-2.0-py3-none-any.whl" },\n]\n'


def test_forked_uv_lock_picks_the_entry_for_each_environment():
    from isora.resolver import marker_environment

    old = read_uv_lock(FORKED_UV_LOCK, environment=marker_environment("3.9"))
    new = read_uv_lock(FORKED_UV_LOCK, environment=marker_environment("3.12"))
    assert old.resolution.pins() == ["lib==1.0"]
    assert new.resolution.pins() == ["lib==2.0"]
    assert not any("apply to this environment" in d for d in old.diagnostics + new.diagnostics)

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

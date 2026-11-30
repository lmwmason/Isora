import json

import pytest
from jsonschema import Draft202012Validator

from isora import partition, schemas
from isora.cli import main


@pytest.mark.parametrize("name", schemas.NAMES)
def test_schemas_are_valid(name):
    Draft202012Validator.check_schema(schemas.load(name))


def validate(name, data):
    Draft202012Validator(schemas.load(name)).validate(json.loads(json.dumps(data)))


def test_reports_conform(make_project, rich):
    p = make_project(["app-lib>=2", "other"], rich)
    validate("check", p.check("resolve").to_dict())
    validate("impact", p.impact("numpy==2.2.0").to_dict())
    validate("impact", p.impact("scipy==9").to_dict() if False else p.impact("-other").to_dict())
    for plan in p.repair():
        validate("repair-plan", plan.to_dict())
    validate("partition", partition(["app-lib>=2", "other"], rich).summary())
    ok = make_project(["numpy"], rich)
    validate("check", ok.check("resolve").to_dict())


def test_unknown_schema():
    with pytest.raises(KeyError):
        schemas.load("nope")


def test_cli_json_is_stable(tmp_path, capsys, rich, monkeypatch):
    import isora.project.project as pp

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="d"\nversion="0"\ndependencies=["app-lib>=2","other"]\n'
    )
    orig = pp.Project.__init__
    monkeypatch.setattr(
        pp.Project, "__init__", lambda s, *a, **k: orig(s, *a, **{**k, "resolver": rich})
    )
    runs = []
    for _ in range(2):
        main(["repair", "--project", str(tmp_path), "--json"])
        runs.append(capsys.readouterr().out)
    assert runs[0] == runs[1]

import pytest

from isora.exceptions import RequirementError
from isora.metadata import canonical_requirement, import_names, normalize_name, parse_requirement


def test_normalize():
    assert normalize_name("Foo_Bar.baz") == "foo-bar-baz"


def test_canonical_is_order_insensitive():
    a = canonical_requirement("Foo[B,a]>=1,<2")
    assert a == canonical_requirement("foo[a,b] <2, >=1")


def test_invalid_requirement():
    with pytest.raises(RequirementError):
        parse_requirement("not a requirement!!")


def test_import_names_differs_from_distribution():
    assert "packaging" in import_names("packaging")
    assert "pytest" in import_names("pytest")

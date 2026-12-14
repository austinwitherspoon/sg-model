"""Tests for expression filters and their translation to Shotgun syntax."""

from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from shotgun_api3.shotgun import Shotgun, _translate_filters

from sg_model import Filter, FilterField, Mapped, SGModel, SGModelError, mapped_field


class Project(SGModel):
    """A linked project."""

    name: str


class Shot(SGModel):
    """A shot with filterable fields."""

    code: Mapped[str]
    sg_cut_in: Mapped[int | None] = mapped_field(default=None)
    project: Mapped[Project | None] = mapped_field(default=None)


class ExtendedShot(Shot):
    """An inherited model."""

    description: str | None = None


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        (Shot.id == 5, ["id", "is", 5]),
        (Shot.code == "SH010", ["code", "is", "SH010"]),
        (Shot.code != "SH010", ["code", "is_not", "SH010"]),
        (Shot.sg_cut_in < 1001, ["sg_cut_in", "less_than", 1001]),
        (Shot.sg_cut_in > 1001, ["sg_cut_in", "greater_than", 1001]),
        (Shot.code.in_(["SH010", "SH020"]), ["code", "in", ["SH010", "SH020"]]),
        (Shot.code.not_in(["SH010"]), ["code", "not_in", ["SH010"]]),
        (Shot.sg_cut_in.between(1, 10), ["sg_cut_in", "between", 1, 10]),
        (Shot.code.contains("SH"), ["code", "contains", "SH"]),
        (Shot.code.starts_with("SH"), ["code", "starts_with", "SH"]),
        (Shot.code.ends_with("010"), ["code", "ends_with", "010"]),
        (Shot.code.op("not_contains", "test"), ["code", "not_contains", "test"]),
        (FilterField("created_at").op("in_last", 2, "DAY"), ["created_at", "in_last", 2, "DAY"]),
    ],
)
def test_expressions_emit_shotgun_conditions(expression: Filter, expected: list[object]) -> None:
    assert expression.to_shotgun() == expected


def test_nested_expression_is_translated_by_official_client() -> None:
    expression = ((Shot.code == "SH010") | (Shot.code == "SH020")) & (Shot.sg_cut_in > 1000)
    translated = _translate_filters([expression.to_shotgun()], None)
    group = translated["conditions"][0]
    assert group == {
        "logical_operator": "and",
        "conditions": [
            {
                "logical_operator": "or",
                "conditions": [
                    {"path": "code", "relation": "is", "values": ["SH010"]},
                    {"path": "code", "relation": "is", "values": ["SH020"]},
                ],
            },
            {"path": "sg_cut_in", "relation": "greater_than", "values": [1000]},
        ],
    }


@pytest.mark.parametrize(
    ("relation", "arguments"),
    [
        ("is", [None]),
        ("is_not", [None]),
        ("less_than", [1]),
        ("greater_than", [1]),
        ("contains", ["test"]),
        ("not_contains", ["test"]),
        ("starts_with", ["test"]),
        ("ends_with", ["test"]),
        ("between", [1, 2]),
        ("not_between", [1, 2]),
        ("in_last", [1, "DAY"]),
        ("not_in_last", [1, "WEEK"]),
        ("in_next", [1, "MONTH"]),
        ("not_in_next", [1, "YEAR"]),
        ("in", [[1, 2]]),
        ("not_in", [[1, 2]]),
        ("type_is", ["Shot"]),
        ("type_is_not", ["Asset"]),
        ("in_calendar_day", [0]),
        ("in_calendar_week", [0]),
        ("in_calendar_month", [0]),
        ("in_calendar_year", [0]),
        ("name_contains", ["test"]),
        ("name_not_contains", ["test"]),
        ("name_is", ["test"]),
        ("name_starts_with", ["test"]),
        ("name_ends_with", ["test"]),
    ],
)
def test_every_documented_relation_passes_through_client(relation: str, arguments: list[object]) -> None:
    condition = FilterField("field").op(relation, *arguments).to_shotgun()
    translated = _translate_filters([condition], None)
    expected_values = arguments[0] if relation in {"in", "not_in"} else arguments
    assert translated["conditions"] == [{"path": "field", "relation": relation, "values": expected_values}]


@pytest.mark.parametrize(
    ("relation", "arguments"),
    [
        ("not_between", [1, 2]),
        ("not_contains", ["x"]),
        ("in_last", [1, "DAY"]),
        ("not_in_last", [1, "WEEK"]),
        ("in_next", [1, "MONTH"]),
        ("not_in_next", [1, "YEAR"]),
        ("in_calendar_day", [0]),
        ("in_calendar_week", [0]),
        ("in_calendar_month", [0]),
        ("in_calendar_year", [0]),
        ("type_is", ["Shot"]),
        ("type_is_not", ["Asset"]),
        ("name_contains", ["a"]),
        ("name_not_contains", ["a"]),
        ("name_is", ["a"]),
        ("name_starts_with", ["a"]),
        ("name_ends_with", ["a"]),
    ],
)
def test_named_shotgun_relations(relation: str, arguments: list[object]) -> None:
    expression = getattr(FilterField("field"), relation)(*arguments)
    assert expression.to_shotgun() == ["field", relation, *arguments]


@pytest.mark.parametrize("method", ["in_", "not_in"])
def test_in_rejects_a_string_instead_of_a_sequence_of_values(method: str) -> None:
    with pytest.raises(TypeError, match="sequence of values"):
        getattr(Shot.code, method)("SH010")


@pytest.mark.parametrize(("operator", "relation"), [("le", "less_than"), ("ge", "greater_than")])
def test_inclusive_comparisons_use_equality_or_strict_comparison(operator: str, relation: str) -> None:
    expression = Shot.sg_cut_in <= 100 if operator == "le" else Shot.sg_cut_in >= 100
    assert expression.to_shotgun() == {
        "filter_operator": "any",
        "filters": [["sg_cut_in", relation, 100], ["sg_cut_in", "is", 100]],
    }


@pytest.mark.usefixtures("operation_mode")
def test_find_and_find_one_convert_link_values_inside_expressions() -> None:
    sg = Mock(spec=Shotgun)
    sg.find.return_value = []
    project = Project(id=12, name="Test")
    expression = (Shot.project == project) & (Shot.code == "SH010")

    assert Shot.find(sg, expression) == []
    assert Shot.find_one(sg, expression) is None
    expected = [
        {
            "filter_operator": "all",
            "filters": [["project", "is", {"type": "Project", "id": 12}], ["code", "is", "SH010"]],
        }
    ]
    assert sg.find.call_count == 2
    assert all(call.args[1] == expected for call in sg.find.call_args_list)


@pytest.mark.usefixtures("operation_mode")
def test_find_accepts_expressions_among_raw_filters() -> None:
    sg = Mock(spec=Shotgun)
    sg.find.return_value = []
    Shot.find(sg, [["sg_cut_in", "is", 1001], Shot.code == "SH010"])
    assert sg.find.call_args.args[1] == [["sg_cut_in", "is", 1001], ["code", "is", "SH010"]]


@pytest.mark.usefixtures("operation_mode")
def test_unsaved_link_in_expression_raises() -> None:
    sg = Mock(spec=Shotgun)
    with pytest.raises(SGModelError, match="no id"):
        Shot.find(sg, Shot.project == Project(name="Unsaved"))
    sg.find.assert_not_called()


def test_python_boolean_operators_fail_loudly() -> None:
    with pytest.raises(TypeError, match="use '&' or"):
        bool(Shot.code == "SH010")


def test_model_defaults_inheritance_and_validation_are_preserved() -> None:
    shot = ExtendedShot(code="SH010")
    assert shot.id is None
    assert shot.code == "SH010"
    assert shot.sg_cut_in is None
    assert (ExtendedShot.code == "SH010").to_shotgun() == ["code", "is", "SH010"]
    with pytest.raises(ValidationError):
        ExtendedShot(code="SH010", sg_cut_in="invalid")


def test_pydantic_schema_can_be_rebuilt() -> None:
    Shot.model_rebuild(force=True)
    assert Shot(code="SH010").sg_cut_in is None
    assert (Shot.code == "SH010").to_shotgun() == ["code", "is", "SH010"]


def test_unknown_class_attribute_still_raises() -> None:
    name = "nonexistent_field"
    with pytest.raises(AttributeError):
        getattr(Shot, name)


def test_forward_references_are_rebuilt_before_class_field_access() -> None:
    class Parent(SGModel):
        """A model with a forward link."""

        code: Mapped[str]
        child: Mapped["Child | None"] = mapped_field(default=None)

    class Child(SGModel):
        """The target of the forward link."""

        name: str

    assert (Parent.code == "test").to_shotgun() == ["code", "is", "test"]
    child = Parent(code="test", child=Child(name="child")).child
    assert child is not None
    assert child.name == "child"


def test_mapped_field_default_factory() -> None:
    class Group(SGModel):
        """A model with a collection default."""

        users: Mapped[list[str]] = mapped_field(default_factory=list)

    assert Group().users == []
    assert Group().users is not Group().users

"""Unit tests for :class:`sg_model.SGModel`."""

import pytest
from pydantic import ValidationError

from sg_model import SGModel


class Shot(SGModel, entity_type="Shot"):
    """A minimal Shot model used by these tests."""

    code: str
    sg_cut_in: int | None = None


def test_entity_type_comes_from_class_argument() -> None:
    class MyCustomThing(SGModel, entity_type="CustomEntity01"):
        """A model whose class name differs from its entity type."""

    assert MyCustomThing.__entity_type__ == "CustomEntity01"


def test_entity_type_defaults_to_class_name() -> None:
    class Asset(SGModel):
        """A model without an explicit entity type."""

    assert Asset.__entity_type__ == "Asset"


def test_subclass_inherits_parent_entity_type() -> None:
    class ShotWithDescription(Shot):
        """A Shot model extended with an extra field."""

        description: str | None = None

    assert ShotWithDescription.__entity_type__ == "Shot"


def test_subclass_can_override_parent_entity_type() -> None:
    class Other(Shot, entity_type="Sequence"):
        """A subclass that maps to a different entity type."""

    assert Other.__entity_type__ == "Sequence"


def test_id_defaults_to_none() -> None:
    assert Shot(code="SH010").id is None


def test_fields_are_validated_on_init() -> None:
    with pytest.raises(ValidationError):
        Shot(code="SH010", sg_cut_in="not a number")


def test_fields_are_validated_on_assignment() -> None:
    shot = Shot(code="SH010")
    with pytest.raises(ValidationError):
        shot.sg_cut_in = "not a number"  # ty: ignore[invalid-assignment]


def test_unknown_fields_from_shotgun_are_ignored() -> None:
    shot = Shot.model_validate({"type": "Shot", "id": 5, "code": "SH010", "sg_cut_out": 1050})
    assert shot.id == 5
    assert shot.code == "SH010"
    assert not hasattr(shot, "sg_cut_out")

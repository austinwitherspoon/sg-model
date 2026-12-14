"""Unit tests for :class:`sg_model.SGModel` definition, validation, equality, and serialization."""

import json
from datetime import date
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_serializer
from pydantic_core import PydanticSerializationError

from sg_model import SGModel


class Shot(SGModel, entity_type="Shot"):
    """A minimal Shot model used by these tests."""

    code: str
    sg_cut_in: int | None = None


def test_entity_type_comes_from_class_argument() -> None:
    class MyCustomThing(SGModel, entity_type="CustomEntity01"):
        """A model whose Python class name differs from its Shotgun entity type."""

    assert MyCustomThing.__entity_type__ == "CustomEntity01"


def test_entity_type_defaults_to_class_name() -> None:
    class Asset(SGModel):
        """A model without an explicit entity_type class argument."""

    assert Asset.__entity_type__ == "Asset"


def test_subclass_inherits_parent_entity_type() -> None:
    class ShotWithDescription(Shot):
        """A Shot model extended with an extra field."""

        description: str | None = None

    assert ShotWithDescription.__entity_type__ == "Shot"


def test_subclass_can_override_parent_entity_type() -> None:
    class OtherEntity(Shot, entity_type="Sequence"):
        """A subclass that maps to a different Shotgun entity type."""

    assert OtherEntity.__entity_type__ == "Sequence"


def test_id_defaults_to_none() -> None:
    new_shot = Shot(code="SH010")
    assert new_shot.id is None


def test_fields_are_validated_on_init() -> None:
    with pytest.raises(ValidationError):
        Shot(code="SH010", sg_cut_in="not a number")


def test_fields_are_validated_on_assignment() -> None:
    shot = Shot(code="SH010")
    with pytest.raises(ValidationError):
        shot.sg_cut_in = "not a number"  # ty: ignore[invalid-assignment]


def test_unknown_fields_from_shotgun_are_ignored() -> None:
    raw_shot_data = {"type": "Shot", "id": 5, "code": "SH010", "sg_cut_out": 1050}
    shot = Shot.model_validate(raw_shot_data)
    assert shot.id == 5
    assert shot.code == "SH010"
    assert not hasattr(shot, "sg_cut_out")


def test_update_changed_fields_only_defaults_to_true() -> None:
    assert Shot.__update_changed_fields_only__ is True


def test_update_changed_fields_only_comes_from_class_argument() -> None:
    class ShotUpdatingAllFields(SGModel, entity_type="Shot", update_changed_fields_only=False):
        """A model configured to send every field on update."""

    assert ShotUpdatingAllFields.__update_changed_fields_only__ is False


def test_subclass_inherits_parent_update_changed_fields_only() -> None:
    class ShotUpdatingAllFields(SGModel, entity_type="Shot", update_changed_fields_only=False):
        """A model configured to send every field on update."""

    class ExtendedShot(ShotUpdatingAllFields):
        """A subclass that does not set ``update_changed_fields_only`` itself."""

    assert ExtendedShot.__update_changed_fields_only__ is False


class Project(SGModel):
    """A project with circular user links."""

    name: str
    users: list["HumanUser"] = Field(default_factory=list)


class HumanUser(SGModel):
    """A user that links back to its projects."""

    name: str
    projects: list[Project] = Field(default_factory=list)


def build_project_with_circular_user_link(user_name: str = "Alice") -> Project:
    """Create a fresh Project and HumanUser that link back to each other."""
    project = Project(id=1, name="Big Buck Bunny")
    user = HumanUser(id=2, name=user_name, projects=[project])
    project.users.append(user)
    return project


def test_equality_compares_circular_links_by_entity_identity_only() -> None:
    first_project = build_project_with_circular_user_link("Alice")
    second_project = build_project_with_circular_user_link("Bob")

    assert first_project == build_project_with_circular_user_link("Alice")
    assert first_project == second_project
    assert first_project.users[0] != second_project.users[0]

    second_project.name = "Changed project"
    assert first_project != second_project


@pytest.mark.parametrize("different_user_id", [3, None])
def test_equality_detects_different_link_ids(different_user_id: int | None) -> None:
    first_project = build_project_with_circular_user_link()
    second_project = build_project_with_circular_user_link()
    second_project.users[0].id = different_user_id

    assert first_project != second_project


def test_equality_compares_link_list_length_and_order() -> None:
    first_project = build_project_with_circular_user_link()
    second_project = build_project_with_circular_user_link()
    second_project.users.append(HumanUser(id=3, name="Bob"))

    assert first_project != second_project

    first_project.users.append(HumanUser(id=3, name="Other display name"))
    assert first_project == second_project

    second_project.users.reverse()
    assert first_project != second_project


def test_equality_ignores_saved_state_but_compares_own_values_and_model_type() -> None:
    first_shot = Shot(id=1, code="SH010")
    second_shot = Shot(id=1, code="SH010")
    first_shot._remember_saved_state()

    assert first_shot == second_shot
    assert first_shot != first_shot.model_dump()
    assert first_shot != Shot(id=2, code="SH010")
    assert first_shot != Shot(id=1, code="SH020")

    class Asset(SGModel):
        """A different entity model with the exact same field names."""

        code: str
        sg_cut_in: int | None = None

    assert first_shot != Asset(id=1, code="SH010")


def test_equality_compares_links_in_nested_containers_by_shotgun_type_and_id() -> None:
    class Version(SGModel):
        """A model holding links nested inside plain dicts, lists, and tuples."""

        data: dict[str, Any]

    class ExtendedShot(Shot):
        """Another Python model class representing the same Shotgun entity type."""

        description: str | None = None

    class Asset(SGModel):
        """A different Shotgun entity type with the same numeric ID."""

        code: str

    original_version = Version(data={"links": [({"entity": Shot(id=1, code="SH010")},)]})
    same_link_version = Version(data={"links": [({"entity": ExtendedShot(id=1, code="Changed")},)]})
    different_link_version = Version(data={"links": [({"entity": Asset(id=1, code="SH010")},)]})

    assert original_version == same_link_version
    assert original_version != different_link_version

    same_link_version.data["other"] = "Changed own value"
    assert original_version != same_link_version


def test_model_dump_serializes_circular_links_without_mutating_models() -> None:
    project = build_project_with_circular_user_link()
    expected_dump = {
        "id": 1,
        "name": "Big Buck Bunny",
        "users": [{"type": "HumanUser", "id": 2, "name": "Alice"}],
    }

    assert project.model_dump() == expected_dump
    assert project.model_dump(mode="json") == expected_dump
    assert json.loads(project.model_dump_json()) == expected_dump
    assert project.users[0].projects[0] is project
    assert project.users[0].model_dump()["projects"] == [
        {"type": "Project", "id": 1, "name": "Big Buck Bunny"},
    ]


def test_model_dump_serializes_direct_self_links() -> None:
    class Task(SGModel):
        """An entity that can link directly to itself."""

        content: str
        parent: "Task | None" = None

    task = Task(id=1, content="Animation")
    # Hydration attaches links before validation; normal attribute assignment rejects a direct self-link.
    task.__dict__["parent"] = task

    assert task.model_dump() == {
        "id": 1,
        "content": "Animation",
        "parent": {"type": "Task", "id": 1, "name": "Animation"},
    }


@pytest.mark.parametrize(
    ("display_field_values", "expected_name_entry"),
    [
        ({"name": "Display", "code": "SH010", "content": "Animation"}, {"name": "Display"}),
        ({"name": None, "code": "SH010", "content": "Animation"}, {"name": "SH010"}),
        ({"content": "Animation"}, {"name": "Animation"}),
        ({"name": "", "code": "SH010"}, {"name": ""}),
        ({}, {}),
    ],
)
def test_model_dump_uses_first_available_link_name(
    display_field_values: dict[str, str | None],
    expected_name_entry: dict[str, str],
) -> None:
    class Task(SGModel):
        """An entity with all three supported display name fields."""

        name: str | None = None
        code: str | None = None
        content: str | None = None

    class Version(SGModel):
        """A model with a link to a Task."""

        entity: Task

    version = Version(entity=Task(id=2, **display_field_values))

    assert version.model_dump()["entity"] == {"type": "Task", "id": 2, **expected_name_entry}


def test_model_dump_replaces_models_in_nested_containers_and_allows_unsaved_links() -> None:
    class Version(SGModel):
        """A model containing nested models and a raw Shotgun link dictionary."""

        data: dict[str, Any]

    raw_shotgun_link = {"type": "Shot", "id": 9, "name": "Raw"}
    version = Version(
        data={
            "links": [Shot(code="SH010"), ({"project": build_project_with_circular_user_link()},)],
            "raw": raw_shotgun_link,
        }
    )
    expected_data = {
        "links": [
            {"type": "Shot", "id": None, "name": "SH010"},
            ({"project": {"type": "Project", "id": 1, "name": "Big Buck Bunny"}},),
        ],
        "raw": raw_shotgun_link,
    }

    assert version.model_dump() == {"id": None, "data": expected_data}
    parsed_json = json.loads(version.model_dump_json())
    assert parsed_json["data"]["links"][1] == [{"project": {"type": "Project", "id": 1, "name": "Big Buck Bunny"}}]


def test_model_dump_omits_name_when_link_has_no_display_fields() -> None:
    class HumanUser(SGModel):
        """A user model with no name, code, or content field."""

        login: str

    class Project(SGModel):
        """A project linking to that user model."""

        users: list[HumanUser]

    project = Project(users=[HumanUser(id=2, login="alice")])

    assert project.model_dump()["users"] == [{"type": "HumanUser", "id": 2}]


def test_nested_pydantic_models_do_not_leak_or_deep_compare_entity_links() -> None:
    class Details(BaseModel):
        """An ordinary Pydantic model containing a linked SGModel."""

        entity: Project

    class Version(SGModel):
        """An entity containing a regular Pydantic model."""

        details: Details

    first_version = Version(details=Details(entity=build_project_with_circular_user_link("Alice")))
    second_version = Version(details=Details(entity=build_project_with_circular_user_link("Bob")))

    assert first_version == second_version
    assert first_version.model_dump() == {
        "id": None,
        "details": {"entity": {"type": "Project", "id": 1, "name": "Big Buck Bunny"}},
    }


def test_model_dump_preserves_pydantic_options_and_field_serializers() -> None:
    class Version(SGModel):
        """A model with standard Pydantic serialization options."""

        code: str = Field(serialization_alias="label")
        project: Project
        created: date
        description: str | None = None

        @field_serializer("code")
        def serialize_code(self, code_value: str) -> str:
            """Prefix the version code with a studio label."""
            return f"studio:{code_value}"

    version = Version(code="v001", project=build_project_with_circular_user_link(), created=date(2026, 1, 2))

    assert version.model_dump(by_alias=True, exclude_none=True, mode="json") == {
        "label": "studio:v001",
        "project": {"type": "Project", "id": 1, "name": "Big Buck Bunny"},
        "created": "2026-01-02",
    }
    assert version.model_dump(include={"project": {"id", "type"}}) == {"project": {"type": "Project", "id": 1}}
    assert version.model_dump(exclude={"project": {"name"}, "created": True, "description": True, "id": True}) == {
        "code": "studio:v001",
        "project": {"type": "Project", "id": 1},
    }
    assert version.model_dump(exclude_unset=True) == {
        "code": "studio:v001",
        "project": {"type": "Project", "id": 1, "name": "Big Buck Bunny"},
        "created": date(2026, 1, 2),
    }


def test_extra_fields_compare_and_serialize_links_without_changing_originals() -> None:
    class Details(BaseModel):
        """An ordinary Pydantic model that allows extra fields."""

        model_config = ConfigDict(extra="allow")

    class Version(SGModel):
        """An entity model that allows extra fields."""

        model_config = ConfigDict(extra="allow")

    project = build_project_with_circular_user_link("Alice")
    first_version = Version(entity=project, details=Details(entity=project))
    second_version = Version(
        entity=build_project_with_circular_user_link("Bob"),
        details=Details(entity=build_project_with_circular_user_link("Bob")),
    )
    expected_project_link = {"type": "Project", "id": 1, "name": "Big Buck Bunny"}

    assert first_version == second_version
    assert first_version.model_dump() == {
        "id": None,
        "entity": expected_project_link,
        "details": {"entity": expected_project_link},
    }
    assert first_version.model_extra is not None
    assert first_version.model_extra["entity"] is project
    assert second_version.model_extra is not None
    second_version.model_extra["description"] = "Changed extra field"
    assert first_version != second_version


def test_serialization_errors_do_not_leave_later_dumps_in_link_mode() -> None:
    class Version(SGModel):
        """An entity whose custom field serializer raises an error."""

        code: str

        @field_serializer("code")
        def serialize_code(self, code_value: str) -> str:
            """Always fail during serialization."""
            raise ValueError(f"Cannot serialize {code_value}")

    with pytest.raises(PydanticSerializationError, match="Cannot serialize v001"):
        Version(code="v001").model_dump()

    assert Shot(id=1, code="SH010").model_dump() == {"id": 1, "code": "SH010", "sg_cut_in": None}

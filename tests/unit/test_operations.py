"""Unit tests for model operations and :func:`sg_model.batch` that do not need a Shotgun server.

The ``shotgun_api3.Shotgun`` connection is replaced with a mock so these tests can check what sg-model sends to
Shotgun and how it handles errors and replies.
"""

import asyncio
import gc
import warnings
from typing import Annotated, Any, Literal
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import AliasChoices, Field, ValidationError, field_validator, model_validator
from sg_utils import AsyncShotgun
from shotgun_api3.shotgun import Shotgun

from sg_model import Mapped, SGModel, SGModelError, batch, mapped_field
from sg_model import _entity_loader as entity_loader_module

pytestmark = pytest.mark.usefixtures("operation_mode")


class Project(SGModel, entity_type="Project"):
    """A Project."""

    name: str


class Sequence(SGModel, entity_type="Sequence"):
    """A Sequence."""

    code: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot that links to a Project."""

    code: str
    project: Project | None = None


class Task(SGModel, entity_type="Task"):
    """A Task whose ``entity`` field can link to a Shot or a Sequence."""

    content: str
    entity: Shot | Sequence | None = None


@pytest.fixture
def sg() -> Mock:
    """Return a mock ``shotgun_api3`` connection."""
    return Mock(spec=Shotgun)


def test_create_raises_when_the_entity_already_has_an_id(sg: Mock) -> None:
    existing_shot = Shot(id=5, code="SH010")

    with pytest.raises(SGModelError, match=r"Shot 5 already exists"):
        existing_shot.create(sg)

    sg.create.assert_not_called()


def test_create_raises_when_a_linked_entity_has_not_been_created(sg: Mock) -> None:
    unsaved_project = Project(name="Big Buck Bunny")
    shot = Shot(code="SH010", project=unsaved_project)

    with pytest.raises(SGModelError, match=r"'project'.*Project.*no id"):
        shot.create(sg)

    sg.create.assert_not_called()


@pytest.mark.parametrize("operation_name", ["update", "delete", "revive"])
def test_operations_on_an_entity_without_an_id_raise(sg: Mock, operation_name: str) -> None:
    unsaved_shot = Shot(code="SH010")

    with pytest.raises(SGModelError, match=r"Shot has no id"):
        getattr(unsaved_shot, operation_name)(sg)

    assert sg.method_calls == []


def test_find_raises_when_a_linked_entity_cannot_be_loaded(sg: Mock) -> None:
    sg.find.side_effect = [
        [{"type": "Shot", "id": 1, "code": "SH010", "project": {"type": "Project", "id": 99, "name": "Gone"}}],
        [],
    ]

    with pytest.raises(SGModelError, match=r"Project 99"):
        Shot.find(sg)


def test_find_does_not_convert_links_to_entity_types_without_a_model(sg: Mock) -> None:
    sg.find.return_value = [
        {"type": "Task", "id": 1, "content": "model", "entity": {"type": "Asset", "id": 3, "name": "Bunny"}},
    ]

    with pytest.raises(ValidationError, match="entity"):
        Task.find(sg)

    sg.find.assert_called_once()


def test_find_rejects_mismatched_entity_type_for_id_only_model(sg: Mock) -> None:
    class IdOnlyShot(SGModel, entity_type="Shot"):
        """A Shot model with only the inherited ``id`` field."""

    class TaskWithIdOnlyShot(SGModel, entity_type="Task"):
        """A Task linking to an id-only Shot model."""

        content: str
        entity: IdOnlyShot | None = None

    sg.find.return_value = [
        {"type": "Task", "id": 1, "content": "model", "entity": {"type": "Asset", "id": 3, "name": "Bunny"}},
    ]

    with pytest.raises(ValidationError, match=r"Expected a Shot entity, got 'Asset'"):
        TaskWithIdOnlyShot.find(sg)


def test_find_retains_unmatched_link_dict_when_union_accepts_dict(sg: Mock) -> None:
    class IdOnlyShot(SGModel, entity_type="Shot"):
        """A Shot model with only the inherited ``id`` field."""

    class FlexibleTask(SGModel, entity_type="Task"):
        """A Task whose ``entity`` can be a Shot model or a raw Shotgun link dict."""

        content: str
        entity: IdOnlyShot | dict[str, Any] | None = None

    asset_link = {"type": "Asset", "id": 3, "name": "Bunny"}
    sg.find.side_effect = [
        [
            {"type": "Task", "id": 1, "content": "model", "entity": asset_link},
            {"type": "Task", "id": 2, "content": "anim", "entity": {"type": "Shot", "id": 7, "name": "SH010"}},
        ],
        [{"type": "Shot", "id": 7}],
    ]

    tasks = FlexibleTask.find(sg)

    assert tasks[0].entity == asset_link
    assert tasks[1].entity == IdOnlyShot(id=7)


def test_find_one_returns_none_without_loading_links_when_nothing_matches(sg: Mock) -> None:
    sg.find.return_value = []

    assert Shot.find_one(sg, [["code", "is", "SH999"]]) is None
    sg.find.assert_called_once()


def test_find_converts_models_inside_tuple_filter_values(sg: Mock) -> None:
    sg.find.return_value = []
    project_a = Project(id=1, name="Project A")
    project_b = Project(id=2, name="Project B")

    Shot.find(sg, [["project", "in", (project_a, project_b)]])

    sg.find.assert_called_once_with(
        "Shot",
        [["project", "in", ({"type": "Project", "id": 1}, {"type": "Project", "id": 2})]],
        ["code", "project"],
        order=None,
        limit=0,
    )


def test_find_raises_when_tuple_filter_contains_unsaved_model(sg: Mock) -> None:
    unsaved_project = Project(name="Unsaved")

    with pytest.raises(SGModelError, match=r"Project.*no id"):
        Shot.find(sg, [["project", "in", (unsaved_project,)]])

    sg.find.assert_not_called()


def test_find_handles_literal_and_annotated_string_metadata(sg: Mock) -> None:
    class StatusShot(SGModel, entity_type="Shot"):
        """A Shot using Literal and Annotated with string metadata."""

        code: Annotated[str, "not a type name"]
        sg_status_list: Literal["ip", "fin"] = "ip"
        project: Annotated[Project | None, "project link metadata"] = None

    sg.find.side_effect = [
        [
            {
                "type": "Shot",
                "id": 1,
                "code": "SH010",
                "sg_status_list": "fin",
                "project": {"type": "Project", "id": 10, "name": "Demo"},
            }
        ],
        [{"type": "Project", "id": 10, "name": "Demo"}],
    ]

    shots = StatusShot.find(sg)

    assert len(shots) == 1
    assert shots[0].sg_status_list == "fin"
    assert shots[0].project == Project(id=10, name="Demo")


def test_find_resolves_forward_references_for_models_defined_inside_a_function(sg: Mock, operation_mode: str) -> None:
    class LocalShot(SGModel, entity_type="Shot"):
        """A function-scoped model referencing a class defined later in the same function."""

        code: str
        project: "LocalProject | None" = None

    class LocalProject(SGModel, entity_type="Project"):
        """A function-scoped linked model defined after LocalShot."""

        name: str

    sg.find.side_effect = [
        [{"type": "Shot", "id": 1, "code": "SH010", "project": {"type": "Project", "id": 10, "name": "Demo"}}],
        [{"type": "Project", "id": 10, "name": "Demo"}],
    ]

    if operation_mode == "async":
        async_sg = AsyncMock(spec=AsyncShotgun)
        async_sg.find.side_effect = sg.find.side_effect

        async def find_with_local_models() -> list[LocalShot]:
            _ = LocalProject
            return await LocalShot.find_async(async_sg)

        shots = asyncio.run(find_with_local_models())
    else:
        shots = LocalShot.find(sg)

    assert len(shots) == 1
    assert shots[0].project == LocalProject(id=10, name="Demo")


@pytest.mark.parametrize("operation", ["find_async", "find_one_async"])
@pytest.mark.parametrize("scheduler", ["create_task", "gather"])
def test_scheduled_first_query_resolves_function_local_forward_references(operation: str, scheduler: str) -> None:
    async def workflow() -> None:
        class LocalShot(SGModel, entity_type="Shot"):
            code: str
            project: "LocalProject | None" = None

        class LocalProject(SGModel, entity_type="Project"):
            name: str
            lead: "LocalUser | None" = None

        class LocalUser(SGModel, entity_type="HumanUser"):
            name: str

        sg = AsyncMock(spec=AsyncShotgun)
        sg.find.side_effect = [
            [{"type": "Shot", "id": 1, "code": "SH010", "project": {"type": "Project", "id": 10}}],
            [{"type": "Project", "id": 10, "name": "Demo", "lead": {"type": "HumanUser", "id": 20}}],
            [{"type": "HumanUser", "id": 20, "name": "Artist"}],
        ]

        query = LocalShot.find_async(sg) if operation == "find_async" else LocalShot.find_one_async(sg)
        sg.find.assert_not_called()
        if scheduler == "create_task":
            result = await asyncio.create_task(query)
        else:
            (result,) = await asyncio.gather(query)

        shot = result[0] if isinstance(result, list) else result
        assert shot is not None
        assert isinstance(shot.project, LocalProject)
        assert shot.project.lead == LocalUser(id=20, name="Artist")

    asyncio.run(workflow())


def test_find_one_async_does_not_start_or_create_inner_query_until_awaited() -> None:
    class TrackedShot(SGModel, entity_type="Shot"):
        @classmethod
        async def find_async(cls, *args: Any, **kwargs: Any) -> list["TrackedShot"]:
            raise AssertionError("The query should not run")

    sg = AsyncMock(spec=AsyncShotgun)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        query = TrackedShot.find_one_async(sg)
        sg.find.assert_not_called()
        query.close()
        gc.collect()

    assert not [warning for warning in caught if "was never awaited" in str(warning.message)]


def test_find_and_create_validate_aliased_fields_by_field_name(sg: Mock) -> None:
    class AliasedShot(SGModel, entity_type="Shot"):
        """A Shot whose Shotgun ``code`` field is aliased as ``label``."""

        code: Mapped[str] = mapped_field(alias="label")

    sg.find.return_value = [{"type": "Shot", "id": 1, "code": "SH010"}]
    found_shots = AliasedShot.find(sg)
    assert len(found_shots) == 1
    assert found_shots[0].id == 1
    assert found_shots[0].code == "SH010"

    shot = AliasedShot.model_validate({"label": "SH020"})
    sg.create.return_value = {"type": "Shot", "id": 2, "code": "SH020"}
    shot.create(sg)
    assert shot.id == 2
    assert shot.code == "SH020"


def test_find_validates_aliased_fields_with_legacy_pydantic_fallback(
    sg: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class AliasedShot(SGModel, entity_type="Shot"):
        """A Shot with both a string alias and AliasChoices."""

        code: Mapped[str] = mapped_field(alias="label")
        description: Mapped[str | None] = mapped_field(
            default=None,
            validation_alias=AliasChoices("desc", "summary"),
        )

    monkeypatch.setattr(entity_loader_module, "_VALIDATE_PYTHON_SUPPORTS_BY_NAME", False)
    sg.find.return_value = [{"type": "Shot", "id": 1, "code": "SH010", "description": "Opening shot"}]

    found_shots = AliasedShot.find(sg)

    assert len(found_shots) == 1
    assert found_shots[0].code == "SH010"
    assert found_shots[0].description == "Opening shot"


def test_delete_raises_when_shotgun_does_not_delete_the_entity(sg: Mock) -> None:
    sg.delete.return_value = False

    with pytest.raises(SGModelError, match=r"Shot 5.*already deleted"):
        Shot(id=5, code="SH010").delete(sg)


def test_batch_with_nothing_to_do_does_not_contact_shotgun(sg: Mock) -> None:
    batch(sg)

    assert sg.method_calls == []


def test_batch_raises_when_deleting_an_already_deleted_entity(sg: Mock) -> None:
    sg.batch.return_value = [False]

    with pytest.raises(SGModelError, match=r"Shot 5.*already deleted"):
        batch(sg, delete=[Shot(id=5, code="SH010")])


def test_batch_raises_when_creating_an_entity_that_already_has_an_id(sg: Mock) -> None:
    with pytest.raises(SGModelError, match=r"Shot 5 already exists"):
        batch(sg, create=[Shot(id=5, code="SH010")])

    assert sg.method_calls == []


@pytest.mark.parametrize("operation_name", ["update", "delete", "revive"])
def test_batch_raises_for_entities_without_an_id(sg: Mock, operation_name: str) -> None:
    with pytest.raises(SGModelError, match=r"Shot has no id"):
        batch(sg, **{operation_name: [Shot(code="SH010")]})

    assert sg.method_calls == []


def test_batch_raises_when_a_linked_entity_has_not_been_created(sg: Mock) -> None:
    unsaved_project = Project(name="Big Buck Bunny")

    with pytest.raises(SGModelError, match=r"'project'.*Project.*no id"):
        batch(sg, create=[unsaved_project, Shot(code="SH010", project=unsaved_project)])

    assert sg.method_calls == []


def test_create_retains_returned_id_when_loading_new_link_fails(sg: Mock) -> None:
    shot = Shot(code="SH010")
    sg.create.return_value = {
        "type": "Shot",
        "id": 42,
        "code": "SH010",
        "project": {"type": "Project", "id": 99, "name": "Missing"},
    }
    sg.find.return_value = []

    with pytest.raises(SGModelError, match=r"Project 99"):
        shot.create(sg)

    assert shot.id == 42


def test_batch_create_retains_all_returned_ids_when_loading_new_link_fails(sg: Mock) -> None:
    first_shot = Shot(code="SH010")
    second_shot = Shot(code="SH020")
    sg.batch.return_value = [
        {"type": "Shot", "id": 42, "code": "SH010", "project": {"type": "Project", "id": 99, "name": "Missing"}},
        {"type": "Shot", "id": 43, "code": "SH020", "project": None},
    ]
    sg.find.return_value = []

    with pytest.raises(SGModelError, match=r"Project 99"):
        batch(sg, create=[first_shot, second_shot])

    assert first_shot.id == 42
    assert second_shot.id == 43


def test_create_preserves_subclass_instance_for_parent_declared_link(sg: Mock) -> None:
    class StudioProject(Project):
        """A Project subclass with an extra studio-specific field."""

        studio_code: str

    studio_project = StudioProject(id=10, name="Big Buck Bunny", studio_code="BBB")
    shot = Shot(code="SH010", project=studio_project)
    sg.create.return_value = {
        "type": "Shot",
        "id": 1,
        "code": "SH010",
        "project": {"type": "Project", "id": 10, "name": "Big Buck Bunny"},
    }

    shot.create(sg)

    sg.find.assert_not_called()
    assert shot.project is studio_project
    assert isinstance(shot.project, StudioProject)
    assert shot.project.studio_code == "BBB"


def test_find_validates_linked_entities_before_parent_validators_run(sg: Mock) -> None:
    seen_project_names: list[str] = []

    class ValidatedProject(SGModel, entity_type="Project"):
        """A Project whose name is normalized during validation."""

        name: str

        @field_validator("name")
        @classmethod
        def normalize_name(cls, value: str) -> str:
            return value.strip().upper()

    class ValidatedShot(SGModel, entity_type="Shot"):
        """A Shot linked to a ValidatedProject."""

        code: str
        project: ValidatedProject | None = None

    class ValidatedTask(SGModel, entity_type="Task"):
        """A Task whose validator inspects its linked Shot's Project."""

        content: str
        entity: ValidatedShot | None = None

        @model_validator(mode="after")
        def check_project_name(self) -> "ValidatedTask":
            assert self.entity is not None
            assert self.entity.project is not None
            seen_project_names.append(self.entity.project.name)
            return self

    sg.find.side_effect = [
        [{"type": "Task", "id": 1, "content": "anim", "entity": {"type": "Shot", "id": 2, "name": "SH010"}}],
        [{"type": "Shot", "id": 2, "code": "SH010", "project": {"type": "Project", "id": 3, "name": "  bbb  "}}],
        [{"type": "Project", "id": 3, "name": "  bbb  "}],
    ]

    tasks = ValidatedTask.find(sg)

    assert len(tasks) == 1
    assert seen_project_names == ["BBB"]


def test_find_resolves_circular_links_before_validators_run(sg: Mock, operation_mode: str) -> None:
    class CircularProject(SGModel, entity_type="Project"):
        """A Project with a circular link to CircularUser."""

        name: str
        users: list["CircularUser"] = Field(default_factory=list)

        @model_validator(mode="after")
        def check_users_are_models(self) -> "CircularProject":
            for user in self.users:
                assert isinstance(user, CircularUser)
                assert all(isinstance(project, CircularProject) for project in user.projects)
            return self

    class CircularUser(SGModel, entity_type="HumanUser"):
        """A HumanUser linking back to CircularProject."""

        name: str
        projects: list[CircularProject] = Field(default_factory=list)

    sg.find.side_effect = [
        [{"type": "Project", "id": 1, "name": "Demo", "users": [{"type": "HumanUser", "id": 2, "name": "Alice"}]}],
        [{"type": "HumanUser", "id": 2, "name": "Alice", "projects": [{"type": "Project", "id": 1, "name": "Demo"}]}],
    ]

    if operation_mode == "async":
        async_sg = AsyncMock(spec=AsyncShotgun)
        async_sg.find.side_effect = sg.find.side_effect

        async def find_with_local_models() -> list[CircularProject]:
            _ = CircularUser
            return await CircularProject.find_async(async_sg)

        projects = asyncio.run(find_with_local_models())
    else:
        projects = CircularProject.find(sg)

    assert len(projects) == 1
    assert projects[0].users[0].projects == [projects[0]]


def test_partial_update_does_not_snapshot_unsent_defaults_as_saved(sg: Mock) -> None:
    class CutShot(SGModel, entity_type="Shot"):
        """A Shot with an optional cut-in field."""

        code: str
        sg_cut_in: int | None = None

    shot = CutShot(id=1, code="SH020")
    sg.update.side_effect = [
        {"type": "Shot", "id": 1, "code": "SH020"},
        {"type": "Shot", "id": 1, "sg_cut_in": None},
    ]

    shot.update(sg)
    sg.update.assert_called_once_with("Shot", 1, {"code": "SH020"})

    # No fields changed since the partial update, so Shotgun should not be contacted.
    shot.update(sg)
    assert sg.update.call_count == 1

    # Explicitly setting an unsent default field to None must still be sent to clear any remote value.
    shot.sg_cut_in = None
    shot.update(sg)
    assert sg.update.call_count == 2
    assert sg.update.call_args.args == ("Shot", 1, {"sg_cut_in": None})

    # Once confirmed by Shotgun, calling update again sends nothing.
    shot.update(sg)
    assert sg.update.call_count == 2


def test_update_tracks_in_place_mutations_to_mutable_defaults_on_manual_models(sg: Mock) -> None:
    class HumanUser(SGModel, entity_type="HumanUser"):
        """A HumanUser."""

        name: str

    class ProjectWithUsers(SGModel, entity_type="Project"):
        """A Project with a mutable default users list."""

        name: str
        users: list[HumanUser] = Field(default_factory=list)

    alice = HumanUser(id=2, name="Alice")
    bob = HumanUser(id=3, name="Bob")
    project = ProjectWithUsers(id=1, name="P")
    project.users.append(alice)

    sg.update.side_effect = [
        {"type": "Project", "id": 1, "name": "P", "users": [{"type": "HumanUser", "id": 2, "name": "Alice"}]},
        {"type": "Project", "id": 1, "name": "P2"},
        {"type": "Project", "id": 1, "users": [{"type": "HumanUser", "id": 3, "name": "Bob"}]},
    ]

    project.update(sg)
    sg.update.assert_called_once_with("Project", 1, {"name": "P", "users": [{"type": "HumanUser", "id": 2}]})

    # Also verify in-place mutation to an unsent mutable default after an earlier partial update.
    other_project = ProjectWithUsers(id=1, name="P2")
    other_project.update(sg)
    assert sg.update.call_args.args == ("Project", 1, {"name": "P2"})

    other_project.users.append(bob)
    other_project.update(sg)
    assert sg.update.call_args.args == ("Project", 1, {"users": [{"type": "HumanUser", "id": 3}]})

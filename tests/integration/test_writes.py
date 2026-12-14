"""End-to-end tests of ``create``, ``update``, ``delete``, and ``revive`` on models against fake-sg."""

from typing import Any
from unittest.mock import patch

import pytest
from pydantic import Field
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel, SGModelError

pytestmark = pytest.mark.usefixtures("operation_mode")


class ApiUser(SGModel, entity_type="ApiUser"):
    """An API script user. Shotgun sets ``created_by`` to this when a script creates an entity."""

    firstname: str


class Project(SGModel, entity_type="Project"):
    """A Project along with the users assigned to it."""

    name: str
    users: list["HumanUser"] = Field(default_factory=list)


class HumanUser(SGModel, entity_type="HumanUser"):
    """A HumanUser."""

    login: str
    name: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot whose ``sg_status_list`` and ``created_by`` are filled in automatically by Shotgun on create."""

    code: str
    description: str | None = None
    sg_cut_in: int | None = None
    sg_status_list: str | None = None
    project: Project | None = None
    created_by: ApiUser | None = None


class ShotUpdatingAllFields(SGModel, entity_type="Shot", update_changed_fields_only=False):
    """A Shot configured to send every field on update, not just the changed ones."""

    code: str
    description: str | None = None
    sg_cut_in: int | None = None


def fetch_raw_shot_from_shotgun(sg: Shotgun, shot_id: int | None) -> Any:
    """Read a Shot directly from Shotgun without going through sg-model."""
    return sg.find_one("Shot", [["id", "is", shot_id]], ["code", "description", "sg_cut_in", "project"])


@pytest.fixture
def existing_project(sg: Shotgun) -> Project:
    """Create a Project in Shotgun and return it as a model."""
    created_project_data = sg.create("Project", {"name": "Big Buck Bunny"})
    return Project(id=created_project_data["id"], name="Big Buck Bunny")


@pytest.fixture
def existing_shot(sg: Shotgun, existing_project: Project) -> Shot:
    """Create a Shot directly in Shotgun and load it back using ``Shot.find_one``."""
    project_link = {"type": "Project", "id": existing_project.id}
    created_shot_data = sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project_link})
    loaded_shot = Shot.find_one(sg, [["id", "is", created_shot_data["id"]]])
    assert loaded_shot is not None
    return loaded_shot


def test_create_gives_the_model_its_new_id(sg: Shotgun, existing_project: Project) -> None:
    new_shot = Shot(code="SH010", project=existing_project)

    new_shot.create(sg)

    assert new_shot.id is not None
    assert fetch_raw_shot_from_shotgun(sg, new_shot.id) is not None


def test_create_saves_the_fields_to_shotgun(sg: Shotgun, existing_project: Project) -> None:
    new_shot = Shot(code="SH010", description="Opening shot", sg_cut_in=1001, project=existing_project)

    new_shot.create(sg)

    saved_shot_data = fetch_raw_shot_from_shotgun(sg, new_shot.id)
    assert saved_shot_data is not None
    assert (saved_shot_data["code"], saved_shot_data["description"], saved_shot_data["sg_cut_in"]) == (
        "SH010",
        "Opening shot",
        1001,
    )
    assert saved_shot_data["project"]["id"] == existing_project.id


def test_create_updates_the_model_with_values_shotgun_filled_in(sg: Shotgun, existing_project: Project) -> None:
    new_shot = Shot(code="SH010", project=existing_project)

    new_shot.create(sg)

    assert new_shot.sg_status_list == "wtg"
    assert isinstance(new_shot.created_by, ApiUser)
    assert new_shot.created_by.id is not None
    # Shotgun's raw link dict only contains the user's display name, so having ``firstname`` proves ApiUser was loaded.
    assert new_shot.created_by.firstname == "fake-sg"


def test_create_sends_every_field_with_a_value_and_requests_every_field_back(
    sg: Shotgun,
    existing_project: Project,
) -> None:
    new_shot = Shot(code="SH010", sg_cut_in=0, project=existing_project)

    with patch.object(sg, "create", wraps=sg.create) as create_spy:
        new_shot.create(sg)

    entity_type, sent_field_data, requested_return_fields = create_spy.call_args.args
    assert entity_type == "Shot"
    assert sent_field_data == {
        "code": "SH010",
        "sg_cut_in": 0,
        "project": {"type": "Project", "id": existing_project.id},
    }
    assert sorted(requested_return_fields) == [
        "code",
        "created_by",
        "description",
        "project",
        "sg_cut_in",
        "sg_status_list",
    ]


def test_create_keeps_the_linked_model_instances(sg: Shotgun, existing_project: Project) -> None:
    new_shot = Shot(code="SH010", project=existing_project)

    new_shot.create(sg)

    assert new_shot.project is existing_project


def test_update_saves_changed_fields_to_shotgun(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = 1010
    existing_shot.description = "Now with more explosions"

    existing_shot.update(sg)

    saved_shot_data = fetch_raw_shot_from_shotgun(sg, existing_shot.id)
    assert saved_shot_data is not None
    assert (saved_shot_data["sg_cut_in"], saved_shot_data["description"]) == (1010, "Now with more explosions")


def test_update_sends_only_the_changed_fields(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = 1010

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        existing_shot.update(sg)

    update_spy.assert_called_once()
    assert update_spy.call_args.args[:3] == ("Shot", existing_shot.id, {"sg_cut_in": 1010})


def test_update_without_changes_does_not_contact_shotgun(sg: Shotgun, existing_shot: Shot) -> None:
    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        existing_shot.update(sg)

    update_spy.assert_not_called()


def test_update_ignores_a_change_that_was_reverted(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = 1010
    existing_shot.sg_cut_in = 1001

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        existing_shot.update(sg)

    update_spy.assert_not_called()


def test_update_saves_a_field_cleared_to_none(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = None

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        existing_shot.update(sg)

    assert update_spy.call_args.args[2] == {"sg_cut_in": None}
    saved_shot_data = fetch_raw_shot_from_shotgun(sg, existing_shot.id)
    assert saved_shot_data is not None
    assert saved_shot_data["sg_cut_in"] is None


def test_update_twice_only_sends_the_newest_changes(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = 1010
    existing_shot.update(sg)
    existing_shot.description = "Second change"

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        existing_shot.update(sg)

    assert update_spy.call_args.args[2] == {"description": "Second change"}


def test_update_after_create_only_sends_the_newest_changes(sg: Shotgun, existing_project: Project) -> None:
    shot = Shot(code="SH010", sg_cut_in=1001, project=existing_project)
    shot.create(sg)
    shot.code = "SH010A"

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        shot.update(sg)

    assert update_spy.call_args.args[2] == {"code": "SH010A"}


def test_update_detects_changes_made_inside_a_list(sg: Shotgun) -> None:
    created_user_data = sg.create("HumanUser", {"login": "alice", "name": "Alice"})
    project = Project(name="Big Buck Bunny")
    project.create(sg)
    project.users.append(HumanUser(id=created_user_data["id"], login="alice", name="Alice"))

    with patch.object(sg, "update", wraps=sg.update) as first_update_spy:
        project.update(sg)

    assert first_update_spy.call_args.args[2] == {"users": [{"type": "HumanUser", "id": created_user_data["id"]}]}
    saved_project_data: Any = sg.find_one("Project", [["id", "is", project.id]], ["users"])
    assert saved_project_data is not None
    assert [linked_user["id"] for linked_user in saved_project_data["users"]] == [created_user_data["id"]]

    with patch.object(sg, "update", wraps=sg.update) as second_update_spy:
        project.update(sg)

    second_update_spy.assert_not_called()


def test_update_saves_a_changed_link(sg: Shotgun, existing_shot: Shot) -> None:
    other_project_data = sg.create("Project", {"name": "Sintel"})
    other_project = Project(id=other_project_data["id"], name="Sintel")
    existing_shot.project = other_project

    existing_shot.update(sg)

    saved_shot_data = fetch_raw_shot_from_shotgun(sg, existing_shot.id)
    assert saved_shot_data is not None
    assert saved_shot_data["project"]["id"] == other_project.id
    assert existing_shot.project is other_project


def test_update_on_a_model_built_with_an_id_sends_the_fields_that_were_set(
    sg: Shotgun,
    existing_shot: Shot,
) -> None:
    manually_built_shot = Shot(id=existing_shot.id, code="SH010A", sg_cut_in=None)

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        manually_built_shot.update(sg)

    assert update_spy.call_args.args[2] == {"code": "SH010A", "sg_cut_in": None}
    saved_shot_data = fetch_raw_shot_from_shotgun(sg, existing_shot.id)
    assert saved_shot_data is not None
    assert (saved_shot_data["code"], saved_shot_data["sg_cut_in"]) == ("SH010A", None)


def test_update_sends_every_field_when_the_model_is_configured_to(
    sg: Shotgun,
    existing_project: Project,
) -> None:
    project_link = {"type": "Project", "id": existing_project.id}
    created_shot_data = sg.create(
        "Shot", {"code": "SH010", "description": "Opening shot", "sg_cut_in": 1001, "project": project_link}
    )
    loaded_shot = ShotUpdatingAllFields.find_one(sg, [["id", "is", created_shot_data["id"]]])
    assert loaded_shot is not None
    loaded_shot.sg_cut_in = 1010

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        loaded_shot.update(sg)

    assert update_spy.call_args.args[2] == {"code": "SH010", "description": "Opening shot", "sg_cut_in": 1010}


def test_delete_retires_the_entity_and_keeps_its_id(sg: Shotgun, existing_shot: Shot) -> None:
    original_shot_id = existing_shot.id

    existing_shot.delete(sg)

    assert existing_shot.id == original_shot_id
    assert fetch_raw_shot_from_shotgun(sg, original_shot_id) is None


def test_delete_raises_when_the_entity_is_already_deleted(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.delete(sg)

    with pytest.raises(SGModelError, match="already deleted"):
        existing_shot.delete(sg)


def test_revive_restores_a_deleted_entity_and_keeps_its_id(sg: Shotgun, existing_shot: Shot) -> None:
    original_shot_id = existing_shot.id
    existing_shot.delete(sg)

    existing_shot.revive(sg)

    assert existing_shot.id == original_shot_id
    restored_shot_data = fetch_raw_shot_from_shotgun(sg, original_shot_id)
    assert restored_shot_data is not None
    assert restored_shot_data["code"] == "SH010"


def test_revive_raises_when_the_entity_is_not_deleted(sg: Shotgun, existing_shot: Shot) -> None:
    with pytest.raises(SGModelError, match="not deleted"):
        existing_shot.revive(sg)

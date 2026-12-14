"""End-to-end tests of ``create``, ``update``, ``delete``, and ``revive`` on models against fake-sg."""

from typing import Any
from unittest.mock import patch

import pytest
from pydantic import Field
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel, SGModelError


class ApiUser(SGModel, entity_type="ApiUser"):
    """An API script user. Shotgun records one as ``created_by`` when a script creates an entity."""

    firstname: str


class Project(SGModel, entity_type="Project"):
    """A Project, with the users who work on it."""

    name: str
    users: list["HumanUser"] = Field(default_factory=list)


class HumanUser(SGModel, entity_type="HumanUser"):
    """A HumanUser."""

    login: str
    name: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot. ``sg_status_list`` and ``created_by`` are filled in by Shotgun on create."""

    code: str
    description: str | None = None
    sg_cut_in: int | None = None
    sg_status_list: str | None = None
    project: Project | None = None
    created_by: ApiUser | None = None


class ShotUpdatingAllFields(SGModel, entity_type="Shot", update_changed_fields_only=False):
    """A Shot that sends every field on update, not just the changed ones."""

    code: str
    description: str | None = None
    sg_cut_in: int | None = None


def read_shot(sg: Shotgun, shot_id: int | None) -> Any:
    """Read a Shot straight from Shotgun, bypassing sg-model."""
    return sg.find_one("Shot", [["id", "is", shot_id]], ["code", "description", "sg_cut_in", "project"])


@pytest.fixture
def project(sg: Shotgun) -> Project:
    """A Project that already exists in Shotgun."""
    created = sg.create("Project", {"name": "Big Buck Bunny"})
    return Project(id=created["id"], name="Big Buck Bunny")


@pytest.fixture
def existing_shot(sg: Shotgun, project: Project) -> Shot:
    """A Shot that already exists in Shotgun, loaded with ``find_one``."""
    project_link = {"type": "Project", "id": project.id}
    created = sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project_link})
    shot = Shot.find_one(sg, [["id", "is", created["id"]]])
    assert shot is not None
    return shot


def test_create_gives_the_model_its_new_id(sg: Shotgun, project: Project) -> None:
    shot = Shot(code="SH010", project=project)

    shot.create(sg)

    assert shot.id is not None
    assert read_shot(sg, shot.id) is not None


def test_create_saves_the_fields_to_shotgun(sg: Shotgun, project: Project) -> None:
    shot = Shot(code="SH010", description="Opening shot", sg_cut_in=1001, project=project)

    shot.create(sg)

    saved = read_shot(sg, shot.id)
    assert saved is not None
    assert (saved["code"], saved["description"], saved["sg_cut_in"]) == ("SH010", "Opening shot", 1001)
    assert saved["project"]["id"] == project.id


def test_create_updates_the_model_with_values_shotgun_filled_in(sg: Shotgun, project: Project) -> None:
    shot = Shot(code="SH010", project=project)

    shot.create(sg)

    assert shot.sg_status_list == "wtg"
    assert isinstance(shot.created_by, ApiUser)
    assert shot.created_by.id is not None
    # Shotgun's link dict only has the user's display name, so this proves the ApiUser was loaded.
    assert shot.created_by.firstname == "fake-sg"


def test_create_sends_every_field_with_a_value_and_requests_every_field_back(sg: Shotgun, project: Project) -> None:
    shot = Shot(code="SH010", sg_cut_in=0, project=project)

    with patch.object(sg, "create", wraps=sg.create) as create_spy:
        shot.create(sg)

    entity_type, data, return_fields = create_spy.call_args.args
    assert entity_type == "Shot"
    assert data == {"code": "SH010", "sg_cut_in": 0, "project": {"type": "Project", "id": project.id}}
    assert sorted(return_fields) == ["code", "created_by", "description", "project", "sg_cut_in", "sg_status_list"]


def test_create_keeps_the_linked_model_instances(sg: Shotgun, project: Project) -> None:
    shot = Shot(code="SH010", project=project)

    shot.create(sg)

    assert shot.project is project


def test_update_saves_changed_fields_to_shotgun(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = 1010
    existing_shot.description = "Now with more explosions"

    existing_shot.update(sg)

    saved = read_shot(sg, existing_shot.id)
    assert saved is not None
    assert (saved["sg_cut_in"], saved["description"]) == (1010, "Now with more explosions")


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
    saved = read_shot(sg, existing_shot.id)
    assert saved is not None
    assert saved["sg_cut_in"] is None


def test_update_twice_only_sends_the_newest_changes(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.sg_cut_in = 1010
    existing_shot.update(sg)
    existing_shot.description = "Second change"

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        existing_shot.update(sg)

    assert update_spy.call_args.args[2] == {"description": "Second change"}


def test_update_after_create_only_sends_the_newest_changes(sg: Shotgun, project: Project) -> None:
    shot = Shot(code="SH010", sg_cut_in=1001, project=project)
    shot.create(sg)
    shot.code = "SH010A"

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        shot.update(sg)

    assert update_spy.call_args.args[2] == {"code": "SH010A"}


def test_update_detects_changes_made_inside_a_list(sg: Shotgun) -> None:
    user = sg.create("HumanUser", {"login": "alice", "name": "Alice"})
    project = Project(name="Big Buck Bunny")
    project.create(sg)
    project.users.append(HumanUser(id=user["id"], login="alice", name="Alice"))

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        project.update(sg)

    assert update_spy.call_args.args[2] == {"users": [{"type": "HumanUser", "id": user["id"]}]}
    saved: Any = sg.find_one("Project", [["id", "is", project.id]], ["users"])
    assert saved is not None
    assert [linked_user["id"] for linked_user in saved["users"]] == [user["id"]]

    with patch.object(sg, "update", wraps=sg.update) as second_update_spy:
        project.update(sg)

    second_update_spy.assert_not_called()


def test_update_saves_a_changed_link(sg: Shotgun, existing_shot: Shot) -> None:
    other_project_data = sg.create("Project", {"name": "Sintel"})
    other_project = Project(id=other_project_data["id"], name="Sintel")
    existing_shot.project = other_project

    existing_shot.update(sg)

    saved = read_shot(sg, existing_shot.id)
    assert saved is not None
    assert saved["project"]["id"] == other_project.id
    assert existing_shot.project is other_project


def test_update_on_a_model_built_with_an_id_sends_the_fields_that_were_set(sg: Shotgun, existing_shot: Shot) -> None:
    shot = Shot(id=existing_shot.id, code="SH010A", sg_cut_in=None)

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        shot.update(sg)

    assert update_spy.call_args.args[2] == {"code": "SH010A", "sg_cut_in": None}
    saved = read_shot(sg, existing_shot.id)
    assert saved is not None
    assert (saved["code"], saved["sg_cut_in"]) == ("SH010A", None)


def test_update_sends_every_field_when_the_model_is_configured_to(sg: Shotgun, project: Project) -> None:
    project_link = {"type": "Project", "id": project.id}
    created = sg.create(
        "Shot", {"code": "SH010", "description": "Opening shot", "sg_cut_in": 1001, "project": project_link}
    )
    shot = ShotUpdatingAllFields.find_one(sg, [["id", "is", created["id"]]])
    assert shot is not None
    shot.sg_cut_in = 1010

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        shot.update(sg)

    assert update_spy.call_args.args[2] == {"code": "SH010", "description": "Opening shot", "sg_cut_in": 1010}


def test_delete_retires_the_entity_and_keeps_its_id(sg: Shotgun, existing_shot: Shot) -> None:
    shot_id = existing_shot.id

    existing_shot.delete(sg)

    assert existing_shot.id == shot_id
    assert read_shot(sg, shot_id) is None


def test_delete_raises_when_the_entity_is_already_deleted(sg: Shotgun, existing_shot: Shot) -> None:
    existing_shot.delete(sg)

    with pytest.raises(SGModelError, match="already deleted"):
        existing_shot.delete(sg)


def test_revive_restores_a_deleted_entity_and_keeps_its_id(sg: Shotgun, existing_shot: Shot) -> None:
    shot_id = existing_shot.id
    existing_shot.delete(sg)

    existing_shot.revive(sg)

    assert existing_shot.id == shot_id
    saved = read_shot(sg, shot_id)
    assert saved is not None
    assert saved["code"] == "SH010"


def test_revive_raises_when_the_entity_is_not_deleted(sg: Shotgun, existing_shot: Shot) -> None:
    with pytest.raises(SGModelError, match="not deleted"):
        existing_shot.revive(sg)

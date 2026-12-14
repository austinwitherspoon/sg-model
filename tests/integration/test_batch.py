"""End-to-end tests of :func:`sg_model.batch` against fake-sg."""

from typing import Any
from unittest.mock import patch

import pytest
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel, batch

pytestmark = pytest.mark.usefixtures("operation_mode")


class Project(SGModel, entity_type="Project"):
    """A Project."""

    name: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot whose ``sg_status_list`` is filled in automatically by Shotgun on create."""

    code: str
    sg_cut_in: int | None = None
    sg_status_list: str | None = None
    project: Project | None = None


def fetch_raw_shot_from_shotgun(sg: Shotgun, shot_id: int | None) -> Any:
    """Read a Shot directly from Shotgun without going through sg-model."""
    return sg.find_one("Shot", [["id", "is", shot_id]], ["code", "sg_cut_in", "project"])


@pytest.fixture
def existing_project(sg: Shotgun) -> Project:
    """Create a Project in Shotgun and return it as a model."""
    created_project_data = sg.create("Project", {"name": "Big Buck Bunny"})
    return Project(id=created_project_data["id"], name="Big Buck Bunny")


def create_and_load_shot(sg: Shotgun, project: Project, shot_code: str) -> Shot:
    """Create a Shot directly in Shotgun and load it back using ``Shot.find_one``."""
    project_link = {"type": "Project", "id": project.id}
    created_shot_data = sg.create("Shot", {"code": shot_code, "sg_cut_in": 1001, "project": project_link})
    loaded_shot = Shot.find_one(sg, [["id", "is", created_shot_data["id"]]])
    assert loaded_shot is not None
    return loaded_shot


def test_batch_creates_updates_and_deletes_in_a_single_request(sg: Shotgun, existing_project: Project) -> None:
    new_shot = Shot(code="SH030", project=existing_project)
    shot_to_update = create_and_load_shot(sg, existing_project, "SH010")
    shot_to_update.sg_cut_in = 1010
    shot_to_delete = create_and_load_shot(sg, existing_project, "SH020")
    deleted_shot_id = shot_to_delete.id

    with (
        patch.object(sg, "batch", wraps=sg.batch) as batch_spy,
        patch.object(sg, "create", wraps=sg.create) as create_spy,
        patch.object(sg, "update", wraps=sg.update) as update_spy,
        patch.object(sg, "delete", wraps=sg.delete) as delete_spy,
    ):
        batch(sg, create=[new_shot], update=[shot_to_update], delete=[shot_to_delete])

    batch_spy.assert_called_once()
    sent_request_types = [(request["request_type"], request["entity_type"]) for request in batch_spy.call_args.args[0]]
    assert sent_request_types == [("create", "Shot"), ("update", "Shot"), ("delete", "Shot")]
    create_spy.assert_not_called()
    update_spy.assert_not_called()
    delete_spy.assert_not_called()

    assert new_shot.id is not None
    created_shot_data = fetch_raw_shot_from_shotgun(sg, new_shot.id)
    assert created_shot_data is not None
    assert (created_shot_data["code"], created_shot_data["project"]["id"]) == ("SH030", existing_project.id)

    updated_shot_data = fetch_raw_shot_from_shotgun(sg, shot_to_update.id)
    assert updated_shot_data is not None
    assert updated_shot_data["sg_cut_in"] == 1010

    assert shot_to_delete.id == deleted_shot_id
    assert fetch_raw_shot_from_shotgun(sg, deleted_shot_id) is None


def test_batch_create_updates_the_models_with_values_shotgun_filled_in(
    sg: Shotgun,
    existing_project: Project,
) -> None:
    first_shot = Shot(code="SH010", project=existing_project)
    second_shot = Shot(code="SH020", project=existing_project)

    batch(sg, create=[first_shot, second_shot])

    assert first_shot.id is not None
    assert second_shot.id is not None
    assert first_shot.id != second_shot.id
    assert (first_shot.sg_status_list, second_shot.sg_status_list) == ("wtg", "wtg")
    assert first_shot.project is existing_project
    assert second_shot.project is existing_project


def test_batch_update_sends_only_the_changed_fields(sg: Shotgun, existing_project: Project) -> None:
    shot = create_and_load_shot(sg, existing_project, "SH010")
    shot.sg_cut_in = 1010

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, update=[shot])

    [sent_request] = batch_spy.call_args.args[0]
    assert sent_request == {
        "request_type": "update",
        "entity_type": "Shot",
        "entity_id": shot.id,
        "data": {"sg_cut_in": 1010},
    }


def test_batch_update_tracks_changes_from_the_new_values(sg: Shotgun, existing_project: Project) -> None:
    shot = create_and_load_shot(sg, existing_project, "SH010")
    shot.sg_cut_in = 1010
    batch(sg, update=[shot])

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        shot.update(sg)

    update_spy.assert_not_called()


def test_batch_skips_updates_without_changes(sg: Shotgun, existing_project: Project) -> None:
    unchanged_shot = create_and_load_shot(sg, existing_project, "SH010")

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, update=[unchanged_shot])

    batch_spy.assert_not_called()


def test_batch_applies_results_to_the_right_models_when_some_updates_are_skipped(
    sg: Shotgun,
    existing_project: Project,
) -> None:
    unchanged_shot = create_and_load_shot(sg, existing_project, "SH010")
    changed_shot = create_and_load_shot(sg, existing_project, "SH020")
    changed_shot.sg_cut_in = 1010
    new_shot = Shot(code="SH030", project=existing_project)

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, create=[new_shot], update=[unchanged_shot, changed_shot])

    sent_requests = batch_spy.call_args.args[0]
    assert [(request["request_type"], request.get("entity_id")) for request in sent_requests] == [
        ("create", None),
        ("update", changed_shot.id),
    ]
    assert (unchanged_shot.code, unchanged_shot.sg_cut_in) == ("SH010", 1001)
    assert (changed_shot.code, changed_shot.sg_cut_in) == ("SH020", 1010)
    assert (new_shot.code, new_shot.sg_status_list) == ("SH030", "wtg")
    assert new_shot.id not in (unchanged_shot.id, changed_shot.id, None)


def test_batch_revives_deleted_entities_and_keeps_their_ids(sg: Shotgun, existing_project: Project) -> None:
    shot = create_and_load_shot(sg, existing_project, "SH010")
    original_shot_id = shot.id
    shot.delete(sg)

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, revive=[shot])

    batch_spy.assert_not_called()
    assert shot.id == original_shot_id
    assert fetch_raw_shot_from_shotgun(sg, original_shot_id) is not None


def test_batch_revives_before_updating(sg: Shotgun, existing_project: Project) -> None:
    shot = create_and_load_shot(sg, existing_project, "SH010")
    shot.delete(sg)
    shot.sg_cut_in = 1010

    batch(sg, revive=[shot], update=[shot])

    saved_shot_data = fetch_raw_shot_from_shotgun(sg, shot.id)
    assert saved_shot_data is not None
    assert saved_shot_data["sg_cut_in"] == 1010

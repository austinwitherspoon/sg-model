"""End-to-end tests of :func:`sg_model.batch` against fake-sg."""

from typing import Any
from unittest.mock import patch

import pytest
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel, batch


class Project(SGModel, entity_type="Project"):
    """A Project."""

    name: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot. ``sg_status_list`` is filled in by Shotgun on create."""

    code: str
    sg_cut_in: int | None = None
    sg_status_list: str | None = None
    project: Project | None = None


def read_shot(sg: Shotgun, shot_id: int | None) -> Any:
    """Read a Shot straight from Shotgun, bypassing sg-model."""
    return sg.find_one("Shot", [["id", "is", shot_id]], ["code", "sg_cut_in", "project"])


@pytest.fixture
def project(sg: Shotgun) -> Project:
    """A Project that already exists in Shotgun."""
    created = sg.create("Project", {"name": "Big Buck Bunny"})
    return Project(id=created["id"], name="Big Buck Bunny")


def create_existing_shot(sg: Shotgun, project: Project, code: str) -> Shot:
    """Create a Shot directly in Shotgun and load it with ``find_one``."""
    created = sg.create("Shot", {"code": code, "sg_cut_in": 1001, "project": {"type": "Project", "id": project.id}})
    shot = Shot.find_one(sg, [["id", "is", created["id"]]])
    assert shot is not None
    return shot


def test_batch_creates_updates_and_deletes_in_a_single_request(sg: Shotgun, project: Project) -> None:
    new_shot = Shot(code="SH030", project=project)
    shot_to_update = create_existing_shot(sg, project, "SH010")
    shot_to_update.sg_cut_in = 1010
    shot_to_delete = create_existing_shot(sg, project, "SH020")
    deleted_shot_id = shot_to_delete.id

    with (
        patch.object(sg, "batch", wraps=sg.batch) as batch_spy,
        patch.object(sg, "create", wraps=sg.create) as create_spy,
        patch.object(sg, "update", wraps=sg.update) as update_spy,
        patch.object(sg, "delete", wraps=sg.delete) as delete_spy,
    ):
        batch(sg, create=[new_shot], update=[shot_to_update], delete=[shot_to_delete])

    batch_spy.assert_called_once()
    sent_requests = [(request["request_type"], request["entity_type"]) for request in batch_spy.call_args.args[0]]
    assert sent_requests == [("create", "Shot"), ("update", "Shot"), ("delete", "Shot")]
    create_spy.assert_not_called()
    update_spy.assert_not_called()
    delete_spy.assert_not_called()
    assert new_shot.id is not None
    created = read_shot(sg, new_shot.id)
    assert created is not None
    assert (created["code"], created["project"]["id"]) == ("SH030", project.id)
    updated = read_shot(sg, shot_to_update.id)
    assert updated is not None
    assert updated["sg_cut_in"] == 1010
    assert shot_to_delete.id == deleted_shot_id
    assert read_shot(sg, deleted_shot_id) is None


def test_batch_create_updates_the_models_with_values_shotgun_filled_in(sg: Shotgun, project: Project) -> None:
    first_shot = Shot(code="SH010", project=project)
    second_shot = Shot(code="SH020", project=project)

    batch(sg, create=[first_shot, second_shot])

    assert first_shot.id is not None
    assert second_shot.id is not None
    assert first_shot.id != second_shot.id
    assert (first_shot.sg_status_list, second_shot.sg_status_list) == ("wtg", "wtg")
    assert first_shot.project is project
    assert second_shot.project is project


def test_batch_update_sends_only_the_changed_fields(sg: Shotgun, project: Project) -> None:
    shot = create_existing_shot(sg, project, "SH010")
    shot.sg_cut_in = 1010

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, update=[shot])

    [request] = batch_spy.call_args.args[0]
    assert request == {
        "request_type": "update",
        "entity_type": "Shot",
        "entity_id": shot.id,
        "data": {"sg_cut_in": 1010},
    }


def test_batch_update_tracks_changes_from_the_new_values(sg: Shotgun, project: Project) -> None:
    shot = create_existing_shot(sg, project, "SH010")
    shot.sg_cut_in = 1010
    batch(sg, update=[shot])

    with patch.object(sg, "update", wraps=sg.update) as update_spy:
        shot.update(sg)

    update_spy.assert_not_called()


def test_batch_skips_updates_without_changes(sg: Shotgun, project: Project) -> None:
    unchanged_shot = create_existing_shot(sg, project, "SH010")

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, update=[unchanged_shot])

    batch_spy.assert_not_called()


def test_batch_applies_results_to_the_right_models_when_some_updates_are_skipped(sg: Shotgun, project: Project) -> None:
    unchanged_shot = create_existing_shot(sg, project, "SH010")
    changed_shot = create_existing_shot(sg, project, "SH020")
    changed_shot.sg_cut_in = 1010
    new_shot = Shot(code="SH030", project=project)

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


def test_batch_revives_deleted_entities_and_keeps_their_ids(sg: Shotgun, project: Project) -> None:
    shot = create_existing_shot(sg, project, "SH010")
    shot_id = shot.id
    shot.delete(sg)

    with patch.object(sg, "batch", wraps=sg.batch) as batch_spy:
        batch(sg, revive=[shot])

    batch_spy.assert_not_called()
    assert shot.id == shot_id
    assert read_shot(sg, shot_id) is not None


def test_batch_revives_before_updating(sg: Shotgun, project: Project) -> None:
    shot = create_existing_shot(sg, project, "SH010")
    shot.delete(sg)
    shot.sg_cut_in = 1010

    batch(sg, revive=[shot], update=[shot])

    saved = read_shot(sg, shot.id)
    assert saved is not None
    assert saved["sg_cut_in"] == 1010

"""End-to-end tests of ``SGModel.find`` and ``SGModel.find_one`` against fake-sg, including linked entity hydration."""

from typing import Any
from unittest.mock import patch

import pytest
from pydantic import Field, ValidationError
from shotgun_api3.shotgun import Shotgun

from sg_model import Mapped, SGModel

pytestmark = pytest.mark.usefixtures("operation_mode")


class Project(SGModel, entity_type="Project"):
    """A Project linking to its users. Users link back to projects, creating a circular link."""

    name: str
    users: list["HumanUser"] = Field(default_factory=list)


class HumanUser(SGModel, entity_type="HumanUser"):
    """A HumanUser linking back to their projects."""

    login: str
    projects: list[Project] = Field(default_factory=list)


class Sequence(SGModel, entity_type="Sequence"):
    """A Sequence inside a project."""

    code: str
    project: Project | None = None


class Shot(SGModel, entity_type="Shot"):
    """A Shot linking to its project and sequence."""

    code: str
    sg_cut_in: int | None = None
    project: Project | None = None
    sg_sequence: Sequence | None = None


class Task(SGModel, entity_type="Task"):
    """A Task whose ``entity`` link can point to either a Shot or a Sequence."""

    content: str
    entity: Shot | Sequence | None = None


class ShotWithRawProject(SGModel, entity_type="Shot"):
    """A Shot whose project link is typed as a plain dict so it stays as Shotgun's raw link dict."""

    code: str
    project: dict[str, Any] | None = None


class FilterableShot(SGModel, entity_type="Shot"):
    """A Shot with typed expression fields."""

    code: Mapped[str]


class ShotWithTextCutIn(SGModel, entity_type="Shot"):
    """A Shot whose ``sg_cut_in`` type does not match Shotgun's integer field."""

    code: str
    sg_cut_in: str | None = None


class ProjectWithNumericName(SGModel, entity_type="Project"):
    """A Project whose ``name`` type does not match Shotgun's text field."""

    name: int


class ShotLinkingToInvalidProject(SGModel, entity_type="Shot"):
    """A Shot that links to a Project model whose validation will fail."""

    code: str
    project: ProjectWithNumericName | None = None


@pytest.fixture
def project_data(sg: Shotgun) -> dict[str, Any]:
    """Create a Project named 'Big Buck Bunny' directly in Shotgun (required before creating Shots)."""
    return sg.create("Project", {"name": "Big Buck Bunny"})


def test_find_returns_a_model_for_each_matching_entity(sg: Shotgun, project_data: dict[str, Any]) -> None:
    first_shot_data = sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project_data})
    second_shot_data = sg.create("Shot", {"code": "SH020", "sg_cut_in": 1001, "project": project_data})
    sg.create("Shot", {"code": "SH030", "sg_cut_in": 2001, "project": project_data})

    matching_shots = Shot.find(sg, [["sg_cut_in", "is", 1001]])

    assert all(isinstance(shot, Shot) for shot in matching_shots)
    assert sorted((shot.id, shot.code, shot.sg_cut_in) for shot in matching_shots) == [
        (first_shot_data["id"], "SH010", 1001),
        (second_shot_data["id"], "SH020", 1001),
    ]


def test_find_with_nested_expression_filters(sg: Shotgun, project_data: dict[str, Any]) -> None:
    for code in ("SH010", "SH020", "XX030"):
        sg.create("Shot", {"code": code, "project": project_data})

    expression = ((FilterableShot.code == "SH010") | (FilterableShot.code == "SH020")) & (
        FilterableShot.code.starts_with("SH")
    )
    shots = FilterableShot.find(sg, expression)

    assert sorted(shot.code for shot in shots) == ["SH010", "SH020"]


def test_find_without_filters_returns_every_entity(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})
    sg.create("Shot", {"code": "SH020", "project": project_data})

    all_shots = Shot.find(sg)

    assert sorted(shot.code for shot in all_shots) == ["SH010", "SH020"]


def test_find_returns_an_empty_list_when_nothing_matches(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    assert Shot.find(sg, [["code", "is", "SH999"]]) == []


def test_find_applies_order_and_limit(sg: Shotgun, project_data: dict[str, Any]) -> None:
    for shot_code in ("SH020", "SH030", "SH010"):
        sg.create("Shot", {"code": shot_code, "project": project_data})

    ordered_shots = Shot.find(sg, order=[{"field_name": "code", "direction": "desc"}], limit=2)

    assert [shot.code for shot in ordered_shots] == ["SH030", "SH020"]


def test_find_accepts_models_as_filter_values(sg: Shotgun) -> None:
    project_a_data = sg.create("Project", {"name": "Project A"})
    project_b_data = sg.create("Project", {"name": "Project B"})
    sg.create("Shot", {"code": "SH010", "project": project_a_data})
    sg.create("Shot", {"code": "SH020", "project": project_b_data})
    project_a_model = Project(id=project_a_data["id"], name="Project A")

    matching_shots = Shot.find(sg, [["project", "is", project_a_model]])

    assert [shot.code for shot in matching_shots] == ["SH010"]


def test_find_one_returns_the_matching_entity(sg: Shotgun, project_data: dict[str, Any]) -> None:
    created_shot_data = sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project_data})
    sg.create("Shot", {"code": "SH020", "sg_cut_in": 2001, "project": project_data})

    found_shot = Shot.find_one(sg, [["code", "is", "SH010"]])

    assert isinstance(found_shot, Shot)
    assert (found_shot.id, found_shot.code, found_shot.sg_cut_in) == (created_shot_data["id"], "SH010", 1001)


def test_find_one_returns_none_when_nothing_matches(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    assert Shot.find_one(sg, [["code", "is", "SH999"]]) is None


def test_find_one_applies_order(sg: Shotgun, project_data: dict[str, Any]) -> None:
    for shot_code in ("SH020", "SH030", "SH010"):
        sg.create("Shot", {"code": shot_code, "project": project_data})

    last_shot_alphabetically = Shot.find_one(sg, order=[{"field_name": "code", "direction": "desc"}])

    assert last_shot_alphabetically is not None
    assert last_shot_alphabetically.code == "SH030"


def test_find_loads_a_linked_entity_as_its_model(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    found_shot = Shot.find_one(sg, [["code", "is", "SH010"]])

    assert found_shot is not None
    assert isinstance(found_shot.project, Project)
    assert found_shot.project.id == project_data["id"]
    assert found_shot.project.name == "Big Buck Bunny"


def test_find_leaves_an_empty_link_as_none(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    found_shot = Shot.find_one(sg, [["code", "is", "SH010"]])

    assert found_shot is not None
    assert found_shot.sg_sequence is None


def test_find_loads_links_of_linked_entities(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sequence_data = sg.create("Sequence", {"code": "SEQ01", "project": project_data})
    shot_data = sg.create("Shot", {"code": "SH010", "project": project_data, "sg_sequence": sequence_data})
    sg.create("Task", {"content": "comp", "project": project_data, "entity": shot_data})

    found_task = Task.find_one(sg, [["content", "is", "comp"]])

    assert found_task is not None
    assert isinstance(found_task.entity, Shot)
    assert found_task.entity.code == "SH010"
    assert isinstance(found_task.entity.sg_sequence, Sequence)
    assert found_task.entity.sg_sequence.code == "SEQ01"
    assert isinstance(found_task.entity.sg_sequence.project, Project)
    assert found_task.entity.sg_sequence.project.name == "Big Buck Bunny"


def test_find_picks_the_model_matching_a_links_entity_type(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sequence_data = sg.create("Sequence", {"code": "SEQ01", "project": project_data})
    shot_data = sg.create("Shot", {"code": "SH010", "project": project_data})
    sg.create("Task", {"content": "layout", "project": project_data, "entity": sequence_data})
    sg.create("Task", {"content": "comp", "project": project_data, "entity": shot_data})

    tasks_by_content = {task.content: task for task in Task.find(sg)}

    assert isinstance(tasks_by_content["layout"].entity, Sequence)
    assert tasks_by_content["layout"].entity.code == "SEQ01"
    assert isinstance(tasks_by_content["comp"].entity, Shot)
    assert tasks_by_content["comp"].entity.code == "SH010"


def test_find_loads_multi_entity_links_as_lists_of_models(sg: Shotgun) -> None:
    alice_data = sg.create("HumanUser", {"login": "alice", "name": "Alice"})
    bob_data = sg.create("HumanUser", {"login": "bob", "name": "Bob"})
    created_project_data = sg.create("Project", {"name": "Big Buck Bunny", "users": [alice_data, bob_data]})

    loaded_project = Project.find_one(sg, [["id", "is", created_project_data["id"]]])

    assert loaded_project is not None
    assert all(isinstance(user, HumanUser) for user in loaded_project.users)
    assert sorted(user.login for user in loaded_project.users) == ["alice", "bob"]


def test_find_resolves_circular_links_to_the_same_instances(sg: Shotgun) -> None:
    created_project_data = sg.create("Project", {"name": "Big Buck Bunny"})
    created_user_data = sg.create("HumanUser", {"login": "alice", "name": "Alice", "projects": [created_project_data]})
    sg.update("Project", created_project_data["id"], {"users": [created_user_data]})

    loaded_project = Project.find_one(sg, [["id", "is", created_project_data["id"]]])

    assert loaded_project is not None
    [loaded_user] = loaded_project.users
    assert loaded_user.login == "alice"
    assert len(loaded_user.projects) == 1
    assert loaded_user.projects[0] is loaded_project
    assert loaded_project == Project.find_one(sg, [["id", "is", created_project_data["id"]]])
    assert loaded_project.model_dump() == {
        "id": created_project_data["id"],
        "name": "Big Buck Bunny",
        "users": [{"type": "HumanUser", "id": created_user_data["id"]}],
    }
    assert loaded_user.model_dump()["projects"] == [
        {"type": "Project", "id": created_project_data["id"], "name": "Big Buck Bunny"},
    ]


def test_find_shares_one_instance_per_linked_entity(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})
    sg.create("Shot", {"code": "SH020", "project": project_data})

    first_shot, second_shot = Shot.find(sg)

    assert first_shot.project is not None
    assert first_shot.project is second_shot.project


def test_find_queries_each_linked_entity_only_once(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sequence_data = sg.create("Sequence", {"code": "SEQ01", "project": project_data})
    sg.create("Shot", {"code": "SH010", "project": project_data, "sg_sequence": sequence_data})
    sg.create("Shot", {"code": "SH020", "project": project_data, "sg_sequence": sequence_data})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        loaded_shots = Shot.find(sg)

    assert len(loaded_shots) == 2
    # One query for the shots, then the shared project and sequence (which also links to the project) are each
    # queried exactly once.
    queried_entity_types = sorted(call.args[0] for call in find_spy.call_args_list)
    assert queried_entity_types == ["Project", "Sequence", "Shot"]


def test_find_loads_linked_entities_with_one_query_per_entity_type(sg: Shotgun, project_data: dict[str, Any]) -> None:
    created_sequences = [
        sg.create("Sequence", {"code": sequence_code, "project": project_data})
        for sequence_code in ("SEQ01", "SEQ02", "SEQ03")
    ]
    for sequence_index, sequence_data in enumerate(created_sequences):
        sg.create("Shot", {"code": f"SH0{sequence_index}0", "project": project_data, "sg_sequence": sequence_data})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        Shot.find(sg)

    sequence_queries = [call for call in find_spy.call_args_list if call.args[0] == "Sequence"]
    assert len(sequence_queries) == 1
    [[filter_field_name, filter_operator, queried_sequence_ids]] = sequence_queries[0].args[1]
    assert (filter_field_name, filter_operator) == ("id", "in")
    assert sorted(queried_sequence_ids) == sorted(sequence_data["id"] for sequence_data in created_sequences)


def test_find_loads_fresh_data_on_every_call(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})
    first_loaded_shot = Shot.find_one(sg)
    sg.update("Project", project_data["id"], {"name": "Renamed"})

    second_loaded_shot = Shot.find_one(sg)

    assert first_loaded_shot is not None
    assert second_loaded_shot is not None
    assert second_loaded_shot.project is not None
    assert second_loaded_shot.project.name == "Renamed"
    assert second_loaded_shot.project is not first_loaded_shot.project


def test_find_requests_only_the_fields_declared_on_the_model(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        Shot.find(sg)

    requested_fields = find_spy.call_args_list[0].args[2]
    assert sorted(requested_fields) == ["code", "project", "sg_cut_in", "sg_sequence"]


def test_find_leaves_links_declared_as_dicts_unchanged(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        found_shot = ShotWithRawProject.find_one(sg, [["code", "is", "SH010"]])

    assert found_shot is not None
    assert found_shot.project == {"type": "Project", "id": project_data["id"], "name": "Big Buck Bunny"}
    assert [call.args[0] for call in find_spy.call_args_list] == ["Shot"]


def test_find_raises_when_an_entity_does_not_match_its_model(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project_data})

    with pytest.raises(ValidationError, match="sg_cut_in"):
        ShotWithTextCutIn.find(sg)


def test_find_raises_when_a_linked_entity_does_not_match_its_model(sg: Shotgun, project_data: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project_data})

    with pytest.raises(ValidationError, match="name"):
        ShotLinkingToInvalidProject.find(sg)

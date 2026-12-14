"""End-to-end tests of ``SGModel.find`` and ``SGModel.find_one`` against fake-sg, including linked entity loading."""

from typing import Any
from unittest.mock import patch

import pytest
from pydantic import Field, ValidationError
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel


class Project(SGModel, entity_type="Project"):
    """A Project, linking to its users. Users link back to their projects, so the two models form a cycle."""

    name: str
    users: list["HumanUser"] = Field(default_factory=list)


class HumanUser(SGModel, entity_type="HumanUser"):
    """A HumanUser, linking back to their projects."""

    login: str
    projects: list[Project] = Field(default_factory=list)


class Sequence(SGModel, entity_type="Sequence"):
    """A Sequence in a project."""

    code: str
    project: Project | None = None


class Shot(SGModel, entity_type="Shot"):
    """A Shot, linking to its project and sequence."""

    code: str
    sg_cut_in: int | None = None
    project: Project | None = None
    sg_sequence: Sequence | None = None


class Task(SGModel, entity_type="Task"):
    """A Task whose ``entity`` link can point at a Shot or a Sequence."""

    content: str
    entity: Shot | Sequence | None = None


class ShotWithRawProject(SGModel, entity_type="Shot"):
    """A Shot whose project link is declared as a plain dict, so it is not loaded as a model."""

    code: str
    project: dict[str, Any] | None = None


class ShotWithTextCutIn(SGModel, entity_type="Shot"):
    """A Shot whose ``sg_cut_in`` type does not match Shotgun's number field."""

    code: str
    sg_cut_in: str | None = None


class ProjectWithNumericName(SGModel, entity_type="Project"):
    """A Project whose ``name`` type does not match Shotgun's text field."""

    name: int


class ShotLinkingToInvalidProject(SGModel, entity_type="Shot"):
    """A Shot that links to a Project model which fails validation."""

    code: str
    project: ProjectWithNumericName | None = None


@pytest.fixture
def project(sg: Shotgun) -> dict[str, Any]:
    """A Project named "Big Buck Bunny", created directly in Shotgun. Shotgun needs one to create Shots."""
    return sg.create("Project", {"name": "Big Buck Bunny"})


def test_find_returns_a_model_for_each_matching_entity(sg: Shotgun, project: dict[str, Any]) -> None:
    sh010 = sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project})
    sh020 = sg.create("Shot", {"code": "SH020", "sg_cut_in": 1001, "project": project})
    sg.create("Shot", {"code": "SH030", "sg_cut_in": 2001, "project": project})

    shots = Shot.find(sg, [["sg_cut_in", "is", 1001]])

    assert all(isinstance(shot, Shot) for shot in shots)
    assert sorted((shot.id, shot.code, shot.sg_cut_in) for shot in shots) == [
        (sh010["id"], "SH010", 1001),
        (sh020["id"], "SH020", 1001),
    ]


def test_find_without_filters_returns_every_entity(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})
    sg.create("Shot", {"code": "SH020", "project": project})

    shots = Shot.find(sg)

    assert sorted(shot.code for shot in shots) == ["SH010", "SH020"]


def test_find_returns_an_empty_list_when_nothing_matches(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    assert Shot.find(sg, [["code", "is", "SH999"]]) == []


def test_find_applies_order_and_limit(sg: Shotgun, project: dict[str, Any]) -> None:
    for code in ("SH020", "SH030", "SH010"):
        sg.create("Shot", {"code": code, "project": project})

    shots = Shot.find(sg, order=[{"field_name": "code", "direction": "desc"}], limit=2)

    assert [shot.code for shot in shots] == ["SH030", "SH020"]


def test_find_accepts_models_as_filter_values(sg: Shotgun) -> None:
    project_a = sg.create("Project", {"name": "Project A"})
    project_b = sg.create("Project", {"name": "Project B"})
    sg.create("Shot", {"code": "SH010", "project": project_a})
    sg.create("Shot", {"code": "SH020", "project": project_b})
    project_a_model = Project(id=project_a["id"], name="Project A")

    shots = Shot.find(sg, [["project", "is", project_a_model]])

    assert [shot.code for shot in shots] == ["SH010"]


def test_find_one_returns_the_matching_entity(sg: Shotgun, project: dict[str, Any]) -> None:
    created = sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project})
    sg.create("Shot", {"code": "SH020", "sg_cut_in": 2001, "project": project})

    shot = Shot.find_one(sg, [["code", "is", "SH010"]])

    assert isinstance(shot, Shot)
    assert (shot.id, shot.code, shot.sg_cut_in) == (created["id"], "SH010", 1001)


def test_find_one_returns_none_when_nothing_matches(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    assert Shot.find_one(sg, [["code", "is", "SH999"]]) is None


def test_find_one_applies_order(sg: Shotgun, project: dict[str, Any]) -> None:
    for code in ("SH020", "SH030", "SH010"):
        sg.create("Shot", {"code": code, "project": project})

    shot = Shot.find_one(sg, order=[{"field_name": "code", "direction": "desc"}])

    assert shot is not None
    assert shot.code == "SH030"


def test_find_loads_a_linked_entity_as_its_model(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    shot = Shot.find_one(sg, [["code", "is", "SH010"]])

    assert shot is not None
    assert isinstance(shot.project, Project)
    assert shot.project.id == project["id"]
    assert shot.project.name == "Big Buck Bunny"


def test_find_leaves_an_empty_link_as_none(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    shot = Shot.find_one(sg, [["code", "is", "SH010"]])

    assert shot is not None
    assert shot.sg_sequence is None


def test_find_loads_links_of_linked_entities(sg: Shotgun, project: dict[str, Any]) -> None:
    sequence = sg.create("Sequence", {"code": "SEQ01", "project": project})
    shot = sg.create("Shot", {"code": "SH010", "project": project, "sg_sequence": sequence})
    sg.create("Task", {"content": "comp", "project": project, "entity": shot})

    task = Task.find_one(sg, [["content", "is", "comp"]])

    assert task is not None
    assert isinstance(task.entity, Shot)
    assert task.entity.code == "SH010"
    assert isinstance(task.entity.sg_sequence, Sequence)
    assert task.entity.sg_sequence.code == "SEQ01"
    assert isinstance(task.entity.sg_sequence.project, Project)
    assert task.entity.sg_sequence.project.name == "Big Buck Bunny"


def test_find_picks_the_model_matching_a_links_entity_type(sg: Shotgun, project: dict[str, Any]) -> None:
    sequence = sg.create("Sequence", {"code": "SEQ01", "project": project})
    shot = sg.create("Shot", {"code": "SH010", "project": project})
    sg.create("Task", {"content": "layout", "project": project, "entity": sequence})
    sg.create("Task", {"content": "comp", "project": project, "entity": shot})

    tasks = {task.content: task for task in Task.find(sg)}

    assert isinstance(tasks["layout"].entity, Sequence)
    assert tasks["layout"].entity.code == "SEQ01"
    assert isinstance(tasks["comp"].entity, Shot)
    assert tasks["comp"].entity.code == "SH010"


def test_find_loads_multi_entity_links_as_lists_of_models(sg: Shotgun) -> None:
    alice = sg.create("HumanUser", {"login": "alice", "name": "Alice"})
    bob = sg.create("HumanUser", {"login": "bob", "name": "Bob"})
    created = sg.create("Project", {"name": "Big Buck Bunny", "users": [alice, bob]})

    project = Project.find_one(sg, [["id", "is", created["id"]]])

    assert project is not None
    assert all(isinstance(user, HumanUser) for user in project.users)
    assert sorted(user.login for user in project.users) == ["alice", "bob"]


def test_find_resolves_cyclic_links_to_the_same_instances(sg: Shotgun) -> None:
    created_project = sg.create("Project", {"name": "Big Buck Bunny"})
    created_user = sg.create("HumanUser", {"login": "alice", "name": "Alice", "projects": [created_project]})
    sg.update("Project", created_project["id"], {"users": [created_user]})

    project = Project.find_one(sg, [["id", "is", created_project["id"]]])

    assert project is not None
    [user] = project.users
    assert user.login == "alice"
    assert len(user.projects) == 1
    assert user.projects[0] is project
    assert project == Project.find_one(sg, [["id", "is", created_project["id"]]])
    assert project.model_dump() == {
        "id": created_project["id"],
        "name": "Big Buck Bunny",
        "users": [{"type": "HumanUser", "id": created_user["id"]}],
    }
    assert user.model_dump()["projects"] == [
        {"type": "Project", "id": created_project["id"], "name": "Big Buck Bunny"},
    ]


def test_find_shares_one_instance_per_linked_entity(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})
    sg.create("Shot", {"code": "SH020", "project": project})

    first_shot, second_shot = Shot.find(sg)

    assert first_shot.project is not None
    assert first_shot.project is second_shot.project


def test_find_queries_each_linked_entity_only_once(sg: Shotgun, project: dict[str, Any]) -> None:
    sequence = sg.create("Sequence", {"code": "SEQ01", "project": project})
    sg.create("Shot", {"code": "SH010", "project": project, "sg_sequence": sequence})
    sg.create("Shot", {"code": "SH020", "project": project, "sg_sequence": sequence})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        shots = Shot.find(sg)

    assert len(shots) == 2
    # One query for the shots, then the project and sequence they share (which also links to the project) are each
    # requested exactly once.
    queried_entity_types = sorted(call.args[0] for call in find_spy.call_args_list)
    assert queried_entity_types == ["Project", "Sequence", "Shot"]


def test_find_loads_linked_entities_with_one_query_per_entity_type(sg: Shotgun, project: dict[str, Any]) -> None:
    sequences = [sg.create("Sequence", {"code": code, "project": project}) for code in ("SEQ01", "SEQ02", "SEQ03")]
    for number, sequence in enumerate(sequences):
        sg.create("Shot", {"code": f"SH0{number}0", "project": project, "sg_sequence": sequence})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        Shot.find(sg)

    sequence_queries = [call for call in find_spy.call_args_list if call.args[0] == "Sequence"]
    assert len(sequence_queries) == 1
    [[field_name, operator, sequence_ids]] = sequence_queries[0].args[1]
    assert (field_name, operator) == ("id", "in")
    assert sorted(sequence_ids) == sorted(sequence["id"] for sequence in sequences)


def test_find_loads_fresh_data_on_every_call(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})
    first_shot = Shot.find_one(sg)
    sg.update("Project", project["id"], {"name": "Renamed"})

    second_shot = Shot.find_one(sg)

    assert first_shot is not None
    assert second_shot is not None
    assert second_shot.project is not None
    assert second_shot.project.name == "Renamed"
    assert second_shot.project is not first_shot.project


def test_find_requests_only_the_fields_declared_on_the_model(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        Shot.find(sg)

    requested_fields = find_spy.call_args_list[0].args[2]
    assert sorted(requested_fields) == ["code", "project", "sg_cut_in", "sg_sequence"]


def test_find_leaves_links_declared_as_dicts_unchanged(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    with patch.object(sg, "find", wraps=sg.find) as find_spy:
        shot = ShotWithRawProject.find_one(sg, [["code", "is", "SH010"]])

    assert shot is not None
    assert shot.project == {"type": "Project", "id": project["id"], "name": "Big Buck Bunny"}
    assert [call.args[0] for call in find_spy.call_args_list] == ["Shot"]


def test_find_raises_when_an_entity_does_not_match_its_model(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "sg_cut_in": 1001, "project": project})

    with pytest.raises(ValidationError, match="sg_cut_in"):
        ShotWithTextCutIn.find(sg)


def test_find_raises_when_a_linked_entity_does_not_match_its_model(sg: Shotgun, project: dict[str, Any]) -> None:
    sg.create("Shot", {"code": "SH010", "project": project})

    with pytest.raises(ValidationError, match="name"):
        ShotLinkingToInvalidProject.find(sg)

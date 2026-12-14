"""Unit tests for model operations and :func:`sg_model.batch` that don't need a Shotgun server.

The ``shotgun_api3.Shotgun`` connection is replaced with a mock, so these tests check what sg-model sends to Shotgun
and how it handles the replies.
"""

from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel, SGModelError, batch


class Project(SGModel, entity_type="Project"):
    """A Project."""

    name: str


class Sequence(SGModel, entity_type="Sequence"):
    """A Sequence."""

    code: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot that links to a project."""

    code: str
    project: Project | None = None


class Task(SGModel, entity_type="Task"):
    """A Task whose ``entity`` can be a Shot or a Sequence."""

    content: str
    entity: Shot | Sequence | None = None


@pytest.fixture
def sg() -> Mock:
    """A mock ``shotgun_api3`` connection."""
    return Mock(spec=Shotgun)


def test_create_raises_when_the_entity_already_has_an_id(sg: Mock) -> None:
    shot = Shot(id=5, code="SH010")

    with pytest.raises(SGModelError, match=r"Shot 5 already exists"):
        shot.create(sg)

    sg.create.assert_not_called()


def test_create_raises_when_a_linked_entity_has_not_been_created(sg: Mock) -> None:
    shot = Shot(code="SH010", project=Project(name="Big Buck Bunny"))

    with pytest.raises(SGModelError, match=r"'project'.*Project.*no id"):
        shot.create(sg)

    sg.create.assert_not_called()


@pytest.mark.parametrize("operation", ["update", "delete", "revive"])
def test_operations_on_an_entity_without_an_id_raise(sg: Mock, operation: str) -> None:
    shot = Shot(code="SH010")

    with pytest.raises(SGModelError, match=r"Shot has no id"):
        getattr(shot, operation)(sg)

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


def test_find_one_returns_none_without_loading_links_when_nothing_matches(sg: Mock) -> None:
    sg.find.return_value = []

    assert Shot.find_one(sg, [["code", "is", "SH999"]]) is None
    sg.find.assert_called_once()


def test_delete_raises_when_shotgun_does_not_delete_the_entity(sg: Mock) -> None:
    sg.delete.return_value = False

    with pytest.raises(SGModelError, match=r"Shot 5.*already deleted"):
        Shot(id=5, code="SH010").delete(sg)


def test_batch_with_nothing_to_do_does_not_contact_shotgun(sg: Mock) -> None:
    batch(sg)

    assert sg.method_calls == []


def test_batch_raises_when_creating_an_entity_that_already_has_an_id(sg: Mock) -> None:
    with pytest.raises(SGModelError, match=r"Shot 5 already exists"):
        batch(sg, create=[Shot(id=5, code="SH010")])

    assert sg.method_calls == []


@pytest.mark.parametrize("operation", ["update", "delete", "revive"])
def test_batch_raises_for_entities_without_an_id(sg: Mock, operation: str) -> None:
    with pytest.raises(SGModelError, match=r"Shot has no id"):
        batch(sg, **{operation: [Shot(code="SH010")]})

    assert sg.method_calls == []


def test_batch_raises_when_a_linked_entity_has_not_been_created(sg: Mock) -> None:
    project = Project(name="Big Buck Bunny")

    with pytest.raises(SGModelError, match=r"'project'.*Project.*no id"):
        batch(sg, create=[project, Shot(code="SH010", project=project)])

    assert sg.method_calls == []

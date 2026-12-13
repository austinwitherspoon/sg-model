"""End-to-end tests of sg-model models and sessions against a fake-sg server."""

from shotgun_api3.shotgun import Shotgun

from sg_model import Session, SGModel


class Project(SGModel, entity_type="Project"):
    """A minimal Project model."""

    name: str


class Shot(SGModel, entity_type="Shot"):
    """A Shot model with a link to its project."""

    code: str
    sg_cut_in: int | None = None
    sg_cut_out: int | None = None


def test_session_uses_given_connection(session: Session, sg: Shotgun) -> None:
    assert session.connection is sg


def test_each_test_starts_with_an_empty_site(session: Session) -> None:
    assert session.connection.find("Shot", [], ["code"]) == []


def test_models_validate_entities_read_from_shotgun(session: Session) -> None:
    project = session.connection.create("Project", {"name": "Big Buck Bunny"})
    session.connection.create(
        "Shot",
        {"code": "SH010", "sg_cut_in": 1001, "sg_cut_out": 1050, "project": project},
    )

    data = session.connection.find_one(
        Shot.__entity_type__,
        [["code", "is", "SH010"]],
        ["code", "sg_cut_in", "sg_cut_out"],
    )
    assert data is not None
    shot = Shot.model_validate(data)

    assert shot.id is not None
    assert shot.code == "SH010"
    assert (shot.sg_cut_in, shot.sg_cut_out) == (1001, 1050)


def test_models_can_be_written_to_shotgun(session: Session) -> None:
    project = Project(name="Big Buck Bunny")

    created = session.connection.create(Project.__entity_type__, project.model_dump(exclude={"id"}))
    project.id = created["id"]

    found = session.connection.find_one("Project", [["id", "is", project.id]], ["name"])
    assert found is not None
    assert Project.model_validate(found) == project

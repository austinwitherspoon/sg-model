"""Tests using the real async Shotgun client against fake-sg."""

import asyncio

from sg_utils import AsyncShotgun

from sg_model import SGModel, batch_async


def test_async_operations_and_link_loading(fake_sg_url: str) -> None:
    async def workflow() -> None:
        class Shot(SGModel):
            code: str
            project: "Project | None" = None

        class Project(SGModel):
            name: str

        async with AsyncShotgun(fake_sg_url, script_name="fake-sg", api_key="secret") as sg:
            project = Project(name="Async Project")
            await project.create_async(sg)
            first = Shot(code="SH010", project=project)
            await first.create_async(sg)
            assert first.project is project

            second = Shot(code="SH020", project=project)
            await batch_async(sg, create=[second])
            shots = await Shot.find_async(sg, order=[{"field_name": "code", "direction": "asc"}])
            assert [shot.code for shot in shots] == ["SH010", "SH020"]
            assert shots[0].project is shots[1].project
            assert shots[0].project is not None
            assert shots[0].project.name == "Async Project"
            assert await Shot.find_one_async(sg, [["code", "is", "missing"]]) is None

            first.code = "SH011"
            await first.update_async(sg)
            await second.delete_async(sg)
            await batch_async(sg, revive=[second])
            second.code = "SH021"
            await batch_async(sg, update=[second], delete=[first])
            await first.revive_async(sg)
            assert [shot.code for shot in await Shot.find_async(sg)] == ["SH011", "SH021"]

    asyncio.run(workflow())


def test_scheduled_first_query_loads_function_local_forward_references(fake_sg_url: str) -> None:
    async def workflow() -> None:
        class LocalShot(SGModel, entity_type="Shot"):
            code: str
            project: "LocalProject | None" = None

        class LocalProject(SGModel, entity_type="Project"):
            name: str

        async with AsyncShotgun(fake_sg_url, script_name="fake-sg", api_key="secret") as sg:
            project = await sg.create("Project", {"name": "Async Project"})
            await sg.create("Shot", {"code": "SH010", "project": project})

            shots = await asyncio.create_task(LocalShot.find_async(sg))

            assert len(shots) == 1
            assert isinstance(shots[0].project, LocalProject)
            assert shots[0].project.name == "Async Project"

    asyncio.run(workflow())

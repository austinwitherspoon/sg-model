"""Shared pytest configuration for the whole test suite."""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from sg_utils import AsyncShotgun
from shotgun_api3.shotgun import Shotgun

from sg_model import SGModel, batch_async


class _AsyncConnectionAdapter(AsyncShotgun):
    """Run async model operations against the same boundary used by the synchronous tests."""

    def __init__(self, connection: Shotgun) -> None:
        self.connection = connection

    async def find(self, *args: Any, **kwargs: Any) -> Any:
        return self.connection.find(*args, **kwargs)

    async def create(self, *args: Any, **kwargs: Any) -> Any:
        return self.connection.create(*args, **kwargs)

    async def update(self, *args: Any, **kwargs: Any) -> Any:
        return self.connection.update(*args, **kwargs)

    async def delete(self, *args: Any, **kwargs: Any) -> Any:
        return self.connection.delete(*args, **kwargs)

    async def revive(self, *args: Any, **kwargs: Any) -> Any:
        return self.connection.revive(*args, **kwargs)

    async def batch(self, *args: Any, **kwargs: Any) -> Any:
        return self.connection.batch(*args, **kwargs)


@pytest.fixture(params=["sync", "async"])
def operation_mode(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run operation tests against both model APIs while preserving their connection spies."""
    if request.param == "async":

        def class_operation(name: str) -> classmethod:
            def invoke(cls: type[SGModel], sg: Shotgun, *args: Any, **kwargs: Any) -> Any:
                return asyncio.run(getattr(cls, f"{name}_async")(_AsyncConnectionAdapter(sg), *args, **kwargs))

            return classmethod(invoke)

        def instance_operation(name: str) -> Callable[..., Any]:
            def invoke(model: SGModel, sg: Shotgun, *args: Any, **kwargs: Any) -> Any:
                return asyncio.run(getattr(model, f"{name}_async")(_AsyncConnectionAdapter(sg), *args, **kwargs))

            return invoke

        for name in ("find", "find_one"):
            monkeypatch.setattr(SGModel, name, class_operation(name))
        for name in ("create", "update", "delete", "revive"):
            monkeypatch.setattr(SGModel, name, instance_operation(name))

        if hasattr(request.module, "batch"):

            def invoke_batch(sg: Shotgun, **kwargs: Any) -> None:
                asyncio.run(batch_async(_AsyncConnectionAdapter(sg), **kwargs))

            monkeypatch.setattr(request.module, "batch", invoke_batch)
    return str(request.param)

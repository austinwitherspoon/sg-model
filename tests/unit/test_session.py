"""Unit tests for :class:`sg_model.Session`.

The ``shotgun_api3.Shotgun`` class is replaced with a fake so no network access happens.
"""

from typing import Any, cast

import pytest
from shotgun_api3.shotgun import Shotgun

from sg_model import Session
from sg_model import session as session_module


class FakeShotgun:
    """Records the arguments it was constructed with instead of connecting."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.args = args
        self.kwargs = kwargs


@pytest.fixture
def fake_shotgun(monkeypatch: pytest.MonkeyPatch) -> type[FakeShotgun]:
    monkeypatch.setattr(session_module, "Shotgun", FakeShotgun)
    return FakeShotgun


def test_init_connects_with_script_credentials(fake_shotgun: type[FakeShotgun]) -> None:
    session = Session("https://example.shotgrid.autodesk.com", script_name="tool", api_key="secret")

    connection = session.connection
    assert isinstance(connection, fake_shotgun)
    assert connection.args == ("https://example.shotgrid.autodesk.com",)
    assert connection.kwargs == {"script_name": "tool", "api_key": "secret"}


def test_init_passes_extra_arguments_to_shotgun(fake_shotgun: type[FakeShotgun]) -> None:
    session = Session("https://example.shotgrid.autodesk.com", login="artist", password="pw")

    connection = cast(FakeShotgun, session.connection)
    assert connection.kwargs == {"script_name": None, "api_key": None, "login": "artist", "password": "pw"}


def test_from_connection_uses_given_connection() -> None:
    connection = cast(Shotgun, object())

    session = Session.from_connection(connection)

    assert session.connection is connection

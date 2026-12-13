"""Fixtures for integration tests.

Integration tests run against `fake-sg <https://github.com/austinwitherspoon/fake-sg>`_, a local Shotgun server. The
real ``shotgun_api3`` client talks to it over HTTP, exactly as it would to a real site. Each test gets its own empty
site with Shotgun's standard schema, so tests never affect each other.

Tests marked ``live`` use the ``live_session`` fixture instead, which connects to a real site and is skipped unless the
``SG_TEST_URL``, ``SG_TEST_SCRIPT_NAME`` and ``SG_TEST_API_KEY`` environment variables are set.
"""

import os

import pytest
from fake_sg import start_server
from shotgun_api3.shotgun import Shotgun

from sg_model import Session

FAKE_SG_SCRIPT_NAME = "fake-sg"
"""The API script that exists on every empty fake-sg site."""

FAKE_SG_API_KEY = "secret"
"""The API key of :data:`FAKE_SG_SCRIPT_NAME`."""


@pytest.fixture
def fake_sg_url() -> str:
    """Start a fresh, empty fake-sg site and return its URL."""
    port = start_server()
    return f"http://127.0.0.1:{port}"


@pytest.fixture
def sg(fake_sg_url: str) -> Shotgun:
    """A ``shotgun_api3`` connection to a fresh, empty fake-sg site."""
    return Shotgun(fake_sg_url, script_name=FAKE_SG_SCRIPT_NAME, api_key=FAKE_SG_API_KEY)


@pytest.fixture
def session(sg: Shotgun) -> Session:
    """A session connected to a fresh, empty fake-sg site."""
    return Session.from_connection(sg)


@pytest.fixture
def live_session() -> Session:
    """A session connected to a real Shotgun site, or skip the test if none is configured."""
    names = ("SG_TEST_URL", "SG_TEST_SCRIPT_NAME", "SG_TEST_API_KEY")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        pytest.skip(f"Live Shotgun tests need these environment variables: {', '.join(missing)}")
    return Session(
        os.environ["SG_TEST_URL"],
        script_name=os.environ["SG_TEST_SCRIPT_NAME"],
        api_key=os.environ["SG_TEST_API_KEY"],
    )

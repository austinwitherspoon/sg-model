"""Shared fixtures for integration tests.

Integration tests run against `fake-sg <https://github.com/austinwitherspoon/fake-sg>`_, a local Shotgun server. The
real ``shotgun_api3`` client talks to it over HTTP, just like it talks to a real site. Each test gets its own fresh,
empty site with Shotgun's standard schema, so tests never affect each other.

Tests marked ``live`` use the ``live_sg`` fixture instead, which connects to a real Shotgun site and is skipped unless
the ``SG_TEST_URL``, ``SG_TEST_SCRIPT_NAME``, and ``SG_TEST_API_KEY`` environment variables are set.
"""

import os

import pytest
from fake_sg import start_server
from shotgun_api3.shotgun import Shotgun

FAKE_SG_SCRIPT_NAME = "fake-sg"
"""The default API script name that exists on every empty fake-sg site."""

FAKE_SG_API_KEY = "secret"
"""The default API key for :data:`FAKE_SG_SCRIPT_NAME`."""


@pytest.fixture
def fake_sg_url() -> str:
    """Start a fresh, empty fake-sg server and return its local URL."""
    server_port = start_server()
    return f"http://127.0.0.1:{server_port}"


@pytest.fixture
def sg(fake_sg_url: str) -> Shotgun:
    """Return a ``shotgun_api3`` connection to a fresh, empty fake-sg site."""
    return Shotgun(fake_sg_url, script_name=FAKE_SG_SCRIPT_NAME, api_key=FAKE_SG_API_KEY)


@pytest.fixture
def live_sg() -> Shotgun:
    """Return a ``shotgun_api3`` connection to a real Shotgun site, or skip if credentials are not configured."""
    required_env_var_names = ("SG_TEST_URL", "SG_TEST_SCRIPT_NAME", "SG_TEST_API_KEY")
    missing_env_var_names = [
        env_var_name for env_var_name in required_env_var_names if not os.environ.get(env_var_name)
    ]
    if missing_env_var_names:
        pytest.skip(f"Live Shotgun tests need these environment variables: {', '.join(missing_env_var_names)}")
    return Shotgun(
        os.environ["SG_TEST_URL"],
        script_name=os.environ["SG_TEST_SCRIPT_NAME"],
        api_key=os.environ["SG_TEST_API_KEY"],
    )

"""Tests against a real Shotgun site.

Skipped unless ``SG_TEST_URL``, ``SG_TEST_SCRIPT_NAME`` and ``SG_TEST_API_KEY`` are set. Only touch a dedicated test
project, and clean up everything a test creates.
"""

import pytest

from sg_model import Session

pytestmark = pytest.mark.live


def test_live_session_can_reach_the_server(live_session: Session) -> None:
    info = live_session.connection.info()
    assert "version" in info

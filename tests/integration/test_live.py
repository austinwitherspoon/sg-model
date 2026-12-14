"""Tests against a real Shotgun site.

These tests are skipped unless ``SG_TEST_URL``, ``SG_TEST_SCRIPT_NAME``, and ``SG_TEST_API_KEY`` are set. Live tests
must only touch a dedicated test project and must clean up everything they create.
"""

import pytest
from shotgun_api3.shotgun import Shotgun

pytestmark = pytest.mark.live


def test_live_site_can_be_reached(live_sg: Shotgun) -> None:
    server_info = live_sg.info()
    assert "version" in server_info

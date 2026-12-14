"""Tests against a real Shotgun site.

These tests are skipped unless ``SG_URL``, ``SG_SCRIPT_NAME``, and ``SG_API_KEY`` are set. Live tests
must only touch a dedicated test project and must clean up everything they create.
"""

import pytest
from shotgun_api3.shotgun import Shotgun

pytestmark = pytest.mark.integration


def test_live_site_can_be_reached(live_sg: Shotgun) -> None:
    server_info = live_sg.info()
    assert "version" in server_info

"""Tests against a real Shotgun site.

Skipped unless ``SG_TEST_URL``, ``SG_TEST_SCRIPT_NAME`` and ``SG_TEST_API_KEY`` are set. Only touch a dedicated test
project, and clean up everything a test creates.
"""

import pytest
from shotgun_api3.shotgun import Shotgun

pytestmark = pytest.mark.live


def test_live_site_can_be_reached(live_sg: Shotgun) -> None:
    info = live_sg.info()
    assert "version" in info

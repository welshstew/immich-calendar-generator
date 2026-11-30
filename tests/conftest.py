import os
import sys

import pytest

# Tests use quick drawn placeholders; the AI-generated family photos are for
# demos and screenshots (test_family_photos.py checks they are served).
os.environ.setdefault("MOCK_PHOTOS", "synthetic")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mock_immich import API_KEY, MockImmich  # noqa: E402

from immichcal.client import Immich  # noqa: E402


@pytest.fixture
def mock():
    with MockImmich() as m:
        yield m


@pytest.fixture
def api(mock):
    return Immich(mock.url, API_KEY)


@pytest.fixture
def by_name(mock):
    return {p["name"]: p for p in mock.world.people}

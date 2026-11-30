"""The committed AI-generated test family: manifest, files, and the mock serving them."""
import io
import json
import os
import urllib.request

import pytest
from PIL import Image

import mock_immich
from mock_immich import API_KEY, FAMILY, MockImmich

manifest_path = os.path.join(FAMILY, "manifest.json")
pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(FAMILY, "photos")),
                                reason="family photos not present (e.g. in the image build)")


def test_manifest_matches_files_and_cast():
    m = json.load(open(manifest_path, encoding="utf-8"))
    cast = json.load(open(os.path.join(FAMILY, "cast.json"), encoding="utf-8"))
    assert {p["key"] for p in m["people"]} == {p["key"] for p in cast["people"]}
    for a in m["assets"]:
        assert os.path.exists(os.path.join(FAMILY, a["file"])), a["file"]
    for p in m["people"]:
        assert os.path.exists(os.path.join(FAMILY, p["portrait"]))
    # same keys the mock uses for its assets
    w = mock_immich.World()
    assert {a["_label"] for a in w.assets if a["type"] == "IMAGE"} <= {a["key"] for a in m["assets"]}


def test_mock_serves_family_photos(monkeypatch):
    monkeypatch.setenv("MOCK_PHOTOS", "family")
    with MockImmich() as m:
        alice = next(a for a in m.world.assets if a["_label"] == "Alice Smith-0")
        person = next(p for p in m.world.people if p["name"] == "Alice Smith")
        for path in (f"/api/assets/{alice['id']}/thumbnail?size=preview", f"/api/people/{person['id']}/thumbnail"):
            req = urllib.request.Request(m.url + path, headers={"x-api-key": API_KEY})
            img = Image.open(io.BytesIO(urllib.request.urlopen(req).read()))
            assert img.size[0] > 200 and img.getextrema()[0][1] - img.getextrema()[0][0] > 100  # a real photo, not a flat square

"""Real AI edits on a local GPU server (deploy/local-gpu). Skipped unless LOCAL_AI_URL is set:

    podman compose -f deploy/local-gpu/compose.yml up -d sd-server
    LOCAL_AI_URL=http://127.0.0.1:1234 python -m pytest -q tests/test_local_gpu.py

Each edit takes about two minutes on an RTX 5090 Laptop GPU. The tests check the plumbing and
that a real edit came back; whether the family's faces stayed the same is checked by eye: each
test saves a before/after picture to GPU_TEST_OUT (default: pytest's temp dir). A pixel-by-pixel
check can't judge it, because the model often reframes the photo to fit what it adds.

The prompts add original characters only: never real, named people (see docs/ai-guide.md).
"""
import io
import os

import pytest
from PIL import Image, ImageChops, ImageStat

from immichcal.ai.providers import make

URL = os.environ.get("LOCAL_AI_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL, reason="set LOCAL_AI_URL to a running local image server")

FAMILY = os.path.join(os.path.dirname(__file__), "assets", "family", "photos")

# Original rock-star characters in the spirit of different eras. No real person is named or
# described closely enough to be one.
ROCK_LEGENDS = (
    "Add three original rock-star characters standing behind the people, as if backstage at a "
    "stadium concert: a wild-haired 70s heavy-metal frontman in a black sequinned jumpsuit, a "
    "lanky 60s rock singer in a patterned silk scarf and skinny jeans, and an 80s pop idol in a "
    "red military-style jacket with one sparkly glove. Add warm stage lights and electric "
    "guitars on stands. The characters are invented and look like nobody real. Keep every "
    "person's face, hair, clothes and expression exactly as they are."
)


@pytest.fixture
def out_dir(tmp_path):
    d = os.environ.get("GPU_TEST_OUT") or str(tmp_path)
    os.makedirs(d, exist_ok=True)
    return d


def changed_share(before, after, cols=16, rows=12):
    """Share of the picture (8x8 blocks on a cols x rows grid) that is clearly different."""
    size = (cols * 8, rows * 8)
    a = Image.open(io.BytesIO(before)).convert("L").resize(size)
    b = Image.open(io.BytesIO(after)).convert("L").resize(size)
    d = ImageChops.difference(a, b)
    means = [ImageStat.Stat(d.crop((x * 8, y * 8, x * 8 + 8, y * 8 + 8))).mean[0]
             for y in range(rows) for x in range(cols)]
    return sum(m > 40 for m in means) / len(means)


def check_edit(before, after, out_dir, name):
    """A real edit came back: a valid image, the same shape, visibly changed. Saves
    <name>.jpg and <name>-before-after.jpg for a person to judge the faces."""
    with open(os.path.join(out_dir, f"{name}.jpg"), "wb") as f:
        f.write(after)
    Image.open(io.BytesIO(after)).verify()
    a, b = Image.open(io.BytesIO(before)).convert("RGB"), Image.open(io.BytesIO(after)).convert("RGB")
    assert abs(b.width / b.height - a.width / a.height) < 0.05, "the edit changed the photo's shape"
    h = 480
    a, b = a.resize((round(a.width * h / a.height), h)), b.resize((round(b.width * h / b.height), h))
    pair = Image.new("RGB", (a.width + b.width + 16, h), "white")
    pair.paste(a, (0, 0))
    pair.paste(b, (a.width + 16, 0))
    pair.save(os.path.join(out_dir, f"{name}-before-after.jpg"), quality=85)
    changed = changed_share(before, after)
    assert changed >= 0.03, f"only {changed:.0%} of the picture changed: nothing was added"
    print(f"{name}: {changed:.0%} changed -> {out_dir}/{name}-before-after.jpg")


def test_server_answers():
    assert make("local", {"base_url": URL}).test().startswith("Connected")


def test_rock_legends_added_to_a_group_photo(out_dir):
    before = open(os.path.join(FAMILY, "alice-bob-group-0.jpg"), "rb").read()
    after = make("local", {"base_url": URL}).edit(before, ROCK_LEGENDS)
    check_edit(before, after, out_dir, "rock-legends-group")


@pytest.fixture
def family_mock(monkeypatch):
    """The mock Immich serving the real (fictional, AI-generated) family photos."""
    monkeypatch.setenv("MOCK_PHOTOS", "family")
    from mock_immich import MockImmich
    from test_web import KEY
    with MockImmich(key=KEY) as m:
        yield m


def test_rock_legends_through_the_app(family_mock, tmp_path, out_dir):
    """The whole app path: a set using the Local server provider, generated on the GPU, chosen,
    and used in the month's page."""
    from test_web import YEAR, make_client, run_job

    from immichcal.web.config import Paths

    paths = Paths(str(tmp_path / "config"), str(tmp_path / "output"))
    paths.ensure()
    c, svc = make_client(paths, family_mock, environ={"LOCAL_AI_URL": URL})
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/generate")
    assert res["status"] == "done", res["error"]
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True})
    march = [p["id"] for p in c.get(f"/api/calendars/{YEAR}/months/3").json()["photos"]]
    groups = [a for a in march if len(family_mock.world.by_id[a]["people"]) == 2]
    photo = (groups or march)[0]

    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "Rock legends", "prompt": ROCK_LEGENDS, "provider": "local",
        "photos": [photo], "variants": 1}).json()
    set_id = s.get("id") or c.get(f"/api/calendars/{YEAR}/ai").json()["sets"][-1]["id"]
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{set_id}/generate")
    assert res["status"] == "done" and res["result"]["made"] == 1, res

    variant = c.get(f"/api/calendars/{YEAR}/ai").json()["variants"][photo][0]
    c.post(f"/api/calendars/{YEAR}/ai/choose", json={"asset_id": photo, "variant_id": variant["id"]})
    after = c.get(variant["url"]).content
    before = c.get(f"/img/preview/{photo}").content
    check_edit(before, after, out_dir, "rock-legends-app")

    view = c.get(f"/api/calendars/{YEAR}/months/3").json()
    assert [p["ai"] for p in view["photos"] if p["id"] == photo] == [variant["id"]]
    assert f"/img/ai/{YEAR}/{variant['id']}" in c.get(f"/calendar/{YEAR}/month/3").text

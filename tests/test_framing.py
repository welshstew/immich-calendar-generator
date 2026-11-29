"""Moving and zooming a photo within its collage cell."""
import os
import re

import pytest
from test_web import KEY, YEAR, app, finalize, generated, mock, paths, run_job  # noqa: F401

from immichcal.pdf import find_browser
from immichcal.render import crop_style, photo_img


def test_crop_style_maths():
    assert crop_style() == "object-position:50% 50%"
    css = crop_style(20, 30, 2)
    assert "transform:scale(2)" in css and "transform-origin:20% 30%" in css
    # clip insets keep exactly the cell visible after scaling around (20%, 30%)
    t, r, b, l = map(float, re.search(r"inset\(([\d.]+)% ([\d.]+)% ([\d.]+)% ([\d.]+)%\)", css).groups())
    assert (t, r, b, l) == (15, 40, 35, 10)
    for edge_in, origin in ((l, 20), (100 - r, 20), (t, 30), (100 - b, 30)):
        assert abs(origin + 2 * (edge_in - origin) - (0 if edge_in < origin else 100)) < 1e-9
    assert photo_img("a.jpg") == "<img src='a.jpg' alt=''>"  # unchanged markup without framing


def test_crop_saved_rendered_and_pinned(generated):  # noqa: F811
    c, _, _ = generated
    finalize(c)
    m = c.get(f"/api/calendars/{YEAR}/months/3").json()
    aid = m["photos"][2]["id"]
    view = c.post(f"/api/calendars/{YEAR}/months/3/crop",
                  json={"asset_id": aid, "x": 30, "y": 20, "zoom": 1.8}).json()
    p = view["photos"][2]
    assert p["crop"] == {"x": 30.0, "y": 20.0, "zoom": 1.8} and p["pinned"]
    s = c.get(f"/api/calendars/{YEAR}").json()
    assert s["finalized_at"] is None and 3 not in s["approved"]
    page = c.get(f"/calendars/{YEAR}/page/3").text
    tag = re.search(rf"<img src='/img/preview/{aid}'[^>]*>", page).group(0)
    assert "transform:scale(1.8)" in tag and "object-position:30% 20%" in tag
    # It follows the photo through a reshuffle (pinned, so it stays put).
    view = c.post(f"/api/calendars/{YEAR}/months/3/reshuffle").json()
    assert view["photos"][2]["id"] == aid and view["photos"][2]["crop"]["zoom"] == 1.8
    # Reset removes it.
    view = c.post(f"/api/calendars/{YEAR}/months/3/crop",
                  json={"asset_id": aid, "x": 50, "y": 50, "zoom": 1}).json()
    assert view["photos"][2]["crop"] is None
    assert "scale(" not in c.get(f"/calendars/{YEAR}/page/3").text


@pytest.mark.parametrize("body,code", [({"x": -1}, 400), ({"y": 101}, 400), ({"zoom": 0.5}, 400),
                                       ({"zoom": 3.5}, 400), ({"asset_id": "nope"}, 404)])
def test_crop_validation(generated, body, code):  # noqa: F811
    c, _, _ = generated
    aid = c.get(f"/api/calendars/{YEAR}/months/3").json()["photos"][0]["id"]
    r = c.post(f"/api/calendars/{YEAR}/months/3/crop", json={"asset_id": aid, **body})
    assert r.status_code == code


def test_review_page_has_adjust_editor(generated):  # noqa: F811
    c, _, _ = generated
    html = c.get(f"/calendar/{YEAR}/month/3").text
    assert html.count("data-adjust") == 6 and 'id="adjust"' in html


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
@pytest.mark.parametrize("fmt", ["a4", "a4-double"])
def test_framing_in_exports(generated, paths, fmt):  # noqa: F811
    c, svc, _ = generated
    c.put(f"/api/calendars/{YEAR}/options", json={"format": fmt})
    aid = c.get(f"/api/calendars/{YEAR}/months/12").json()["photos"][0]["id"]
    c.post(f"/api/calendars/{YEAR}/months/12/crop", json={"asset_id": aid, "x": 40, "y": 60, "zoom": 2.5})
    finalize(c)
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/export", {"pdf": True})
    html_name = res["result"]["files"][0]
    html = open(os.path.join(paths.output, html_name), encoding="utf-8").read()
    assert html.count("transform:scale(2.5)") == 1
    assert os.path.getsize(os.path.join(paths.output, res["result"]["files"][1])) > 0

"""Interactive review: cycle photos, approve months, finalise before export."""
import pytest
from test_web import KEY, YEAR, app, finalize, generated, make_client, mock, names, paths, run_job  # noqa: F401


def month(client, m):
    return client.get(f"/api/calendars/{YEAR}/months/{m}").json()


def ids_of(view):
    return [p["id"] for p in view["photos"]]


def test_export_locked_until_finalised(generated):  # noqa: F811
    c, svc, _ = generated
    for path, body in ((f"/api/calendars/{YEAR}/export", {"pdf": False}),
                       (f"/api/calendars/{YEAR}/vistaprint", {"format": "a4-double"}),
                       (f"/api/calendars/{YEAR}/export", {"printer": "doxzoo", "format": "a4-double"})):
        r = c.post(path, json=body)
        assert r.status_code == 400 and "finalise" in r.json()["error"]
    # Finalising needs every month approved, and says which are left.
    c.post(f"/api/calendars/{YEAR}/months/1/approve", json={"approved": True})
    r = c.post(f"/api/calendars/{YEAR}/finalize", json={"finalized": True})
    assert r.status_code == 400 and "February" in r.json()["error"] and "January" not in r.json()["error"]
    state = finalize(c)
    assert state["approved_count"] == 12 and state["finalized_at"]
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/export", {"pdf": False})
    assert res["status"] == "done"


def test_cycle_follows_the_same_person(generated, mock):  # noqa: F811
    c, _, _ = generated
    ids = names(mock)
    view = month(c, 12)  # December: only Eve Brown (8 photos of her, 6 on the page)
    before = ids_of(view)
    slot = [before[1]]
    for _ in range(3):
        view = c.post(f"/api/calendars/{YEAR}/months/12/cycle", json={"index": 1}).json()
        new = ids_of(view)
        assert new[0] == before[0] and new[2:] == before[2:]  # only slot 1 changes
        slot.append(new[1])
        asset = mock.world.by_id[new[1]]
        assert ids["Eve Brown"] in {p["id"] for p in asset["people"]}
        assert view["photos"][1]["pinned"]
        assert len(set(new)) == len(new)
    # Slot 1 has 3 choices (the original + 2 unused photos): it visits each, then wraps round.
    assert len(set(slot[:3])) == 3 and slot[3] == slot[0]


def test_cycle_keeps_to_the_person_in_that_slot(generated, mock):  # noqa: F811
    c, _, _ = generated
    ids = names(mock)
    view = month(c, 3)  # March: Alice and Bob
    bob_only = next(i for i, a in enumerate(ids_of(view))
                    if {p["id"] for p in mock.world.by_id[a]["people"]} == {ids["Bob Smith"]})
    view = c.post(f"/api/calendars/{YEAR}/months/3/cycle", json={"index": bob_only}).json()
    asset = mock.world.by_id[ids_of(view)[bob_only]]
    assert ids["Bob Smith"] in {p["id"] for p in asset["people"]}


def test_cycle_album_and_filler_months(generated, mock):  # noqa: F811
    c, _, _ = generated
    album = {a["id"] for a in mock.world.albums[0]["_assets"]}
    # August's album has 5 photos and all 5 are shown: nothing to cycle to.
    r = c.post(f"/api/calendars/{YEAR}/months/8/cycle", json={"index": 0})
    assert r.status_code == 400 and "no other photos" in r.json()["error"]
    assert set(ids_of(month(c, 8))) == album
    # April has no birthdays: its slots cycle through the people it features.
    view = c.post(f"/api/calendars/{YEAR}/months/4/cycle", json={"index": 0}).json()
    featured = {p["id"] for p in view["featured"]}
    assert featured & {p["id"] for p in mock.world.by_id[ids_of(view)[0]]["people"]}


def test_cycle_bad_index(generated):  # noqa: F811
    c, _, _ = generated
    assert c.post(f"/api/calendars/{YEAR}/months/3/cycle", json={"index": 99}).status_code == 404


def test_edits_unapprove_and_unfinalise(generated):  # noqa: F811
    c, _, _ = generated
    finalize(c)
    # Pinning doesn't change how the page looks: stays approved and finalised.
    pid = ids_of(month(c, 5))[0]
    c.post(f"/api/calendars/{YEAR}/months/5/pin", json={"asset_id": pid})
    s = c.get(f"/api/calendars/{YEAR}").json()
    assert s["finalized_at"] and s["approved_count"] == 12
    # Cycling May un-approves May only, and un-finalises.
    c.post(f"/api/calendars/{YEAR}/months/5/cycle", json={"index": 1})
    s = c.get(f"/api/calendars/{YEAR}").json()
    assert s["finalized_at"] is None and s["approved"] == [m for m in range(1, 13) if m != 5]
    finalize(c)
    c.post(f"/api/calendars/{YEAR}/months/6/reshuffle")
    s = c.get(f"/api/calendars/{YEAR}").json()
    assert s["finalized_at"] is None and 6 not in s["approved"]
    finalize(c)
    # Changing an option un-finalises; changing the format also clears approvals.
    c.put(f"/api/calendars/{YEAR}/options", json={"title": "New title"})
    s = c.get(f"/api/calendars/{YEAR}").json()
    assert s["finalized_at"] is None and s["approved_count"] == 12
    c.put(f"/api/calendars/{YEAR}/options", json={"format": "a4-double"})
    assert c.get(f"/api/calendars/{YEAR}").json()["approved_count"] == 0
    # Saving the same options again changes nothing.
    finalize(c)
    c.put(f"/api/calendars/{YEAR}/options", json={"format": "a4-double"})
    assert c.get(f"/api/calendars/{YEAR}").json()["finalized_at"]


def test_regenerate_keeps_approval_of_unchanged_months(generated):  # noqa: F811
    c, svc, _ = generated
    finalize(c)
    run_job(c, svc, f"/api/calendars/{YEAR}/generate")
    s = c.get(f"/api/calendars/{YEAR}").json()
    assert s["finalized_at"] is None and s["approved_count"] == 12  # one click to re-finalise
    run_job(c, svc, f"/api/calendars/{YEAR}/generate", {"fresh": True})
    assert c.get(f"/api/calendars/{YEAR}").json()["approved_count"] == 0


def test_review_page(generated):  # noqa: F811
    c, _, _ = generated
    html = c.get(f"/calendar/{YEAR}/month/3").text
    assert "Click any photo on the page to cycle" in html and html.count("data-cycle") == 6
    assert "0 of 12 months approved" in html and 'id="finalize" disabled' in html
    assert "Approve and go to April" in html
    cal = c.get(f"/calendar/{YEAR}").text
    assert "Review &amp; finalise" in cal
    finalize(c)
    html = c.get(f"/calendar/{YEAR}/month/3").text
    assert "</svg> Finalised" in html and "Approved (undo)" in html
    assert c.get(f"/calendar/{YEAR}").text.count('class="ok-tick"') == 12

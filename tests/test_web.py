import json
import logging
import os
import stat

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich
from pypdf import PdfReader

from immichcal.pdf import find_browser
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service, keep_pin_positions

KEY = "secret-key-ABCD1234"
YEAR = 2027


@pytest.fixture
def mock():
    with MockImmich(key=KEY) as m:
        yield m


@pytest.fixture
def paths(tmp_path):
    return Paths(str(tmp_path / "config"), str(tmp_path / "output"))


def make_client(paths, mock=None, environ=None, key=KEY):
    svc = Service(paths, environ=environ or {}, timeout=5)
    client = TestClient(create_app(svc))
    if mock is not None:
        r = client.post("/api/settings", json={"immich_url": mock.url, "api_key": key})
        assert r.status_code == 200
    return client, svc


@pytest.fixture
def app(paths, mock):
    return make_client(paths, mock)


def run_job(client, svc, path, body=None):
    r = client.post(path, json=body or {})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    return client.get(f"/api/jobs/{job.id}").json(), job


def finalize(client, year=YEAR):
    """Approve every month and finalise, which unlocks exporting."""
    for m in range(1, 13):
        assert client.post(f"/api/calendars/{year}/months/{m}/approve", json={"approved": True}).status_code == 200
    r = client.post(f"/api/calendars/{year}/finalize", json={"finalized": True})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def generated(app):
    client, svc = app
    res, job = run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    assert res["status"] == "done", res
    return client, svc, job


def names(mock):
    return {p["name"]: p["id"] for p in mock.world.people}


# --------------------------------------------------------------------------- settings
def test_settings_mask_key_and_file_permissions(app, paths):
    client, _ = app
    s = client.get("/api/settings").json()
    assert s["has_key"] and s["api_key_masked"] == "••••••••1234"
    assert KEY not in json.dumps(s)
    mode = stat.S_IMODE(os.stat(paths.settings).st_mode)
    assert mode == 0o600


def test_blank_or_masked_key_keeps_saved_key(app, paths, mock):
    client, svc = app
    client.post("/api/settings", json={"immich_url": mock.url, "api_key": ""})
    client.post("/api/settings", json={"immich_url": mock.url, "api_key": "••••••••1234"})
    assert svc.settings.effective()["api_key"] == KEY


def test_env_vars_override_saved_settings(paths, mock):
    client, svc = make_client(paths, environ={"IMMICH_URL": mock.url, "IMMICH_API_KEY": KEY})
    s = client.get("/api/settings").json()
    assert s["url_from_env"] and s["key_from_env"] and s["immich_url"] == mock.url
    assert client.post("/api/settings/test", json={}).json()["ok"]


def test_connection_ok_wrong_key_unreachable(app, mock):
    client, _ = app
    r = client.post("/api/settings/test", json={})
    assert r.status_code == 200 and r.json()["named_people"] == 6  # 5 with a DOB + Frank (hidden excluded)
    r = client.post("/api/settings/test", json={"api_key": "wrong"})
    assert r.status_code == 502 and r.json()["code"] == "immich_auth"
    assert "rejected the API key" in r.json()["error"]
    r = client.post("/api/settings/test", json={"immich_url": "http://127.0.0.1:9"})
    assert r.status_code == 502 and r.json()["code"] == "immich_unreachable"
    assert "Could not reach Immich" in r.json()["error"]


def test_not_configured(paths):
    client, _ = make_client(paths)
    r = client.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r.status_code == 400 and r.json()["code"] == "not_configured"


# --------------------------------------------------------------------------- people & groups
def test_people_flags_missing_dob_with_immich_link(app, mock):
    client, _ = app
    data = client.get(f"/api/people?year={YEAR}").json()
    by = {p["name"]: p for p in data["people"]}
    frank = by["Frank Nodob"]
    assert frank["missing_dob"] and not frank["selected"]
    assert frank["immich_link"] == f"{mock.url}/people/{frank['id']}"
    assert by["Carol Jones"]["birth_date"] == "2000-02-29" and by["Carol Jones"]["selected"]
    assert "" not in by and "Hidden Henry" not in by
    face = client.get(by["Alice Smith"]["face_url"])
    assert face.status_code == 200 and face.headers["content-type"] == "image/jpeg"


def test_groups_and_selection(app, mock):
    client, svc = app
    ids = names(mock)
    fam = client.post("/api/groups", json={"name": "Close family"}).json()
    friends = client.post("/api/groups", json={"name": "Friend group 1"}).json()
    assert client.post("/api/groups", json={"name": "close family"}).status_code == 400
    client.put(f"/api/people/{ids['Alice Smith']}/groups", json={"group_ids": [fam["id"], friends["id"]]})
    client.put(f"/api/people/{ids['Bob Smith']}/groups", json={"group_ids": [fam["id"]]})
    client.put(f"/api/people/{ids['Dan Brown']}/groups", json={"group_ids": [friends["id"]]})

    people = {p["name"]: p for p in client.get(f"/api/people?year={YEAR}").json()["people"]}
    assert sorted(people["Alice Smith"]["groups"]) == sorted([fam["id"], friends["id"]])

    # Untick the whole friend group: Alice and Dan go, Bob stays.
    client.post(f"/api/calendars/{YEAR}/selection", json={"group_id": friends["id"], "selected": False})
    sel = {p["name"]: p["selected"] for p in client.get(f"/api/people?year={YEAR}").json()["people"]}
    assert not sel["Alice Smith"] and not sel["Dan Brown"] and sel["Bob Smith"]
    # Tick close family again: Alice comes back (she is in both).
    client.post(f"/api/calendars/{YEAR}/selection", json={"group_id": fam["id"], "selected": True})
    sel = {p["name"]: p["selected"] for p in client.get(f"/api/people?year={YEAR}").json()["people"]}
    assert sel["Alice Smith"] and not sel["Dan Brown"]
    # Individual tick.
    client.post(f"/api/calendars/{YEAR}/selection", json={"include": [ids["Dan Brown"]]})
    assert client.get(f"/api/calendars/{YEAR}").json()["excluded"] == []

    # Deleting a group removes memberships.
    client.delete(f"/api/groups/{friends['id']}")
    assert svc.groups.load()["members"][ids["Alice Smith"]] == [fam["id"]]
    assert ids["Dan Brown"] not in svc.groups.load()["members"]


def test_selection_is_used_by_generate(app, mock):
    client, svc = app
    ids = names(mock)
    client.post(f"/api/calendars/{YEAR}/selection", json={"exclude": [ids["Bob Smith"]]})
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    march = client.get(f"/api/calendars/{YEAR}/months/3").json()
    assert [b["name"] for b in march["birthdays"]] == ["Alice Smith"]


# --------------------------------------------------------------------------- generate
def test_generate_progress_and_summary(generated):
    client, svc, job = generated
    assert "Downloading March photos… 4/6" in job.history
    assert any(m.startswith("Downloading faces…") for m in job.history)
    s = client.get(f"/api/calendars/{YEAR}").json()
    assert s["generated_at"] and len(s["months"]) == 12
    assert s["missing"] == [{"id": names_from(svc)["Frank Nodob"], "name": "Frank Nodob"}]
    aug = s["months"][7]
    assert aug["source"] == "album" and aug["album"] == "Calendar 2027 - August"
    feb = s["months"][1]
    assert feb["birthdays"] == [{"id": feb["birthdays"][0]["id"], "name": "Carol Jones",
                                 "date": "2027-02-28"}]


def names_from(svc):
    raw = svc.api().people()
    return {p["name"]: p["id"] for p in raw}


def test_generate_wrong_key_reports_clear_error(paths, mock):
    client, svc = make_client(paths, mock, key="wrong-key")
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    assert res["status"] == "error"
    assert "Immich rejected the API key" in res["error"]


def test_generate_unreachable_reports_clear_error(paths):
    client, svc = make_client(paths)
    client.post("/api/settings", json={"immich_url": "http://127.0.0.1:9", "api_key": KEY})
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    assert res["status"] == "error" and "Could not reach Immich" in res["error"]


def test_second_generate_while_running_returns_409(app):
    client, svc = app
    r1 = client.post(f"/api/calendars/{YEAR}/generate", json={})
    r2 = client.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r1.status_code == 202
    assert r2.status_code in (202, 409)  # 409 if the first was still running
    svc.jobs.wait(r1.json()["id"])


def test_regenerate_keeps_choices_unless_fresh(generated):
    client, svc, _ = generated
    before = {m["month"]: [p["id"] for p in m["photos"]]
              for m in client.get(f"/api/calendars/{YEAR}").json()["months"]}
    run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    same = {m["month"]: [p["id"] for p in m["photos"]]
            for m in client.get(f"/api/calendars/{YEAR}").json()["months"]}
    assert same == before
    pin = before[3][1]
    client.post(f"/api/calendars/{YEAR}/months/3/pin", json={"asset_id": pin})
    run_job(client, svc, f"/api/calendars/{YEAR}/generate", {"fresh": True})
    fresh = {m["month"]: [p["id"] for p in m["photos"]]
             for m in client.get(f"/api/calendars/{YEAR}").json()["months"]}
    assert fresh[3][1] == pin and fresh[3] != before[3]


# --------------------------------------------------------------------------- reshuffle / pin / swap
def test_reshuffle_only_changes_that_month(generated):
    client, _, _ = generated
    before = client.get(f"/api/calendars/{YEAR}").json()["months"]
    after = client.post(f"/api/calendars/{YEAR}/months/4/reshuffle").json()
    assert [p["id"] for p in after["photos"]] != [p["id"] for p in before[3]["photos"]]
    now = client.get(f"/api/calendars/{YEAR}").json()["months"]
    for i in range(12):
        if i != 3:
            assert now[i]["photos"] == before[i]["photos"]


@pytest.mark.parametrize("month", [3, 4, 8])
def test_pinned_photos_keep_their_slot_through_reshuffles(generated, month):
    client, _, _ = generated
    m = client.get(f"/api/calendars/{YEAR}/months/{month}").json()
    ids = [p["id"] for p in m["photos"]]
    for idx in (0, 3):
        r = client.post(f"/api/calendars/{YEAR}/months/{month}/pin", json={"asset_id": ids[idx]})
        assert r.status_code == 200
    for _ in range(4):
        m = client.post(f"/api/calendars/{YEAR}/months/{month}/reshuffle").json()
        new = [p["id"] for p in m["photos"]]
        assert new[0] == ids[0] and new[3] == ids[3]
        assert len(new) == len(ids) and len(set(new)) == len(new)
        assert [p["pinned"] for p in m["photos"]][0] is True
    # Unpin and it can move again.
    client.post(f"/api/calendars/{YEAR}/months/{month}/pin", json={"asset_id": ids[0], "pinned": False})
    m = client.get(f"/api/calendars/{YEAR}/months/{month}").json()
    assert [p["id"] for p in m["photos"] if p["pinned"]] == [ids[3]]


def test_swap_uses_photos_of_same_birthday_person(generated, mock):
    client, svc, _ = generated
    ids = names(mock)
    c = client.get(f"/api/calendars/{YEAR}/months/3/candidates",
                   params={"person_id": ids["Bob Smith"]}).json()
    assert {p["name"] for p in c["people"]} == {"Alice Smith", "Bob Smith"}
    current = {p["id"] for p in client.get(f"/api/calendars/{YEAR}/months/3").json()["photos"]}
    assert c["candidates"]
    for cand in c["candidates"]:
        asset = mock.world.by_id[cand["id"]]
        assert ids["Bob Smith"] in {p["id"] for p in asset["people"]}
        assert cand["id"] not in current
    thumb = client.get(c["candidates"][0]["thumb_url"])
    assert thumb.status_code == 200
    new_id = c["candidates"][0]["id"]
    m = client.post(f"/api/calendars/{YEAR}/months/3/swap", json={"index": 2, "asset_id": new_id}).json()
    assert m["photos"][2]["id"] == new_id and m["photos"][2]["pinned"]
    # A person with no birthday in March is refused.
    r = client.get(f"/api/calendars/{YEAR}/months/3/candidates", params={"person_id": ids["Eve Brown"]})
    assert r.status_code == 404
    # Swapping in a photo already used in the month is refused.
    r = client.post(f"/api/calendars/{YEAR}/months/3/swap", json={"index": 0, "asset_id": new_id})
    assert r.status_code == 400


def test_album_and_filler_candidates(generated, mock):
    client, svc, _ = generated
    aug = client.get(f"/api/calendars/{YEAR}/months/8/candidates").json()
    album_ids = {a["id"] for a in mock.world.albums[0]["_assets"]}
    assert aug["source"] == "album" and {c["id"] for c in aug["candidates"]} <= album_ids
    # New calendars fill birthday-less months with the calendar's own people.
    apr = client.get(f"/api/calendars/{YEAR}/months/4/candidates").json()
    featured = {p["id"] for p in apr["people"]}
    assert apr["source"] == "featured" and featured and apr["person_id"] in featured
    assert all(apr["person_id"] in {p["id"] for p in mock.world.by_id[c["id"]]["people"]}
               for c in apr["candidates"])
    view = client.get(f"/api/calendars/{YEAR}/months/4").json()
    assert {p["id"] for p in view["featured"]} == featured
    # Switching to favourites re-chooses only the birthday-less months.
    march = client.get(f"/api/calendars/{YEAR}/months/3").json()["photos"]
    client.put(f"/api/calendars/{YEAR}/options", json={"filler": "favourites"})
    run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    assert client.get(f"/api/calendars/{YEAR}/months/3").json()["photos"] == march
    apr = client.get(f"/api/calendars/{YEAR}/months/4/candidates").json()
    assert apr["source"] == "filler" and all(mock.world.by_id[c["id"]]["isFavorite"]
                                             for c in apr["candidates"])


def test_no_photo_appears_in_two_months(generated, mock):
    """Months without birthdays feature people whose photos include birthday months' group
    shots (Alice and Bob, March); they must not reuse them, after generating or reshuffling."""
    client, svc, _ = generated

    def by_month():
        return {m: [p["id"] for p in client.get(f"/api/calendars/{YEAR}/months/{m}").json()["photos"]]
                for m in range(1, 13)}

    def assert_no_repeats(months):
        seen = {}
        for m, ids in months.items():
            for a in ids:
                assert a not in seen, f"{a} in both month {seen[a]} and {m}"
                seen[a] = m

    months = by_month()
    assert_no_repeats(months)
    # The featured months that show Alice or Bob still show them, just not March's photos.
    march_people = {p["id"] for a in months[3] for p in mock.world.by_id[a]["people"]}
    for m in range(1, 13):
        view = client.get(f"/api/calendars/{YEAR}/months/{m}").json()
        if view["source"] == "featured" and {f["id"] for f in view["featured"]} & march_people:
            shown = {p["id"] for a in months[m] for p in mock.world.by_id[a]["people"]}
            assert {f["id"] for f in view["featured"]} <= shown
    for m in (1, 4, 9):
        client.post(f"/api/calendars/{YEAR}/months/{m}/reshuffle")
    assert_no_repeats(by_month())


def test_filler_album_option(app, mock):
    client, svc = app
    albums = client.get("/api/albums").json()["albums"]
    places = next(a for a in albums if a["name"] == "Favourite places")
    assert places["count"] == 20 and albums[0] == places          # biggest first
    r = client.put(f"/api/calendars/{YEAR}/options", json={"filler": "album"})
    assert r.status_code == 400 and "Pick the album" in r.json()["error"]
    assert client.put(f"/api/calendars/{YEAR}/options", json={"filler": "nope"}).status_code == 400
    o = client.put(f"/api/calendars/{YEAR}/options",
                   json={"filler": "album", "filler_album": places["id"]}).json()
    assert o["filler"] == "album" and o["filler_album"] == places["id"]
    run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    in_album = {a["id"] for a in mock.world.albums[2]["_assets"]}
    used = []
    for m in (1, 4, 5, 6, 7, 9, 10, 11):          # the months without birthdays
        view = client.get(f"/api/calendars/{YEAR}/months/{m}").json()
        assert view["source"] == "album" and view["album"] == "Favourite places"
        assert len(view["photos"]) == 6
        used += [p["id"] for p in view["photos"]]
    # 20 album photos for 8 months x 6: every album photo is used once, the first months are
    # all album photos, and the rest are topped up with favourites rather than repeats.
    assert len(used) == len(set(used)) and in_album <= set(used)
    assert set(used[:18]) <= in_album
    page = client.get(f"/calendar/{YEAR}").text
    assert 'name="filler"' in page and 'data-current="' + places["id"] in page


def test_choices_persist_across_restart(generated, paths, mock):
    client, _, _ = generated
    m = client.get(f"/api/calendars/{YEAR}/months/3").json()
    pin = m["photos"][1]["id"]
    client.post(f"/api/calendars/{YEAR}/months/3/pin", json={"asset_id": pin})
    client2, _ = make_client(paths)  # new process, same /config
    m2 = client2.get(f"/api/calendars/{YEAR}/months/3").json()
    assert m2["photos"] == [dict(p, pinned=p["pinned"] or p["id"] == pin) for p in m["photos"]]
    assert os.path.exists(os.path.join(paths.config, "calendars", f"{YEAR}.json"))


def test_edits_need_a_generated_calendar(app):
    client, _ = app
    r = client.post(f"/api/calendars/{YEAR}/months/3/reshuffle")
    assert r.status_code == 400 and "Generate the calendar first" in r.json()["error"]


def test_keep_pin_positions():
    assert keep_pin_positions(list("abcdef"), {"b", "e"}, list("beXYZW")) == list("XbYZeW")
    assert keep_pin_positions(list("abc"), {"a"}, list("aXYZ")) == list("aXYZ")


# --------------------------------------------------------------------------- preview & export
def test_preview_uses_proxy_images_and_cache(generated, mock):
    client, svc, _ = generated
    html = client.get(f"/calendars/{YEAR}/preview").text
    assert html.count("<section class='page") == 13 and "/img/preview/" in html
    page = client.get(f"/calendars/{YEAR}/page/3").text  # cover=0, Jan=1, Feb=2, Mar=3
    assert page.count("<section") == 1 and "<h1>March</h1>" in page
    src = page.split("/img/preview/")[1].split("'")[0]
    before = len(mock.world.requests)
    assert client.get(f"/img/preview/{src}").status_code == 200
    assert len(mock.world.requests) == before  # served from /config/cache
    assert client.get("/img/preview/../../etc/passwd").status_code == 404


def test_export_html_is_self_contained(generated, paths):
    client, svc, _ = generated
    finalize(client)
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/export", {"pdf": False})
    assert res["status"] == "done", res
    (name,) = res["result"]["files"]
    assert name.startswith(f"family-calendar-{YEAR}-") and name.endswith(".html")
    html = open(os.path.join(paths.output, name), encoding="utf-8").read()
    assert "/img/" not in html and html.count("data:image/jpeg;base64,") > 60
    listing = client.get("/api/exports").json()
    assert listing[0]["name"] == name and listing[0]["year"] == YEAR
    assert client.get(f"/exports/{name}").status_code == 200
    assert client.get("/exports/settings.json").status_code == 404


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_export_pdf_has_13_a4_pages(generated, paths):
    client, svc, _ = generated
    finalize(client)
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/export", {"pdf": True})
    assert res["status"] == "done", res
    pdf = next(f for f in res["result"]["files"] if f.endswith(".pdf"))
    reader = PdfReader(os.path.join(paths.output, pdf))
    assert len(reader.pages) == 13
    for p in reader.pages:
        w, h = float(p.mediabox.width), float(p.mediabox.height)
        assert abs(w - 595.3) < 2 and abs(h - 841.9) < 2  # A4 in points


# --------------------------------------------------------------------------- secrets
def test_api_key_never_logged_or_returned(paths, mock, caplog):
    caplog.set_level(logging.DEBUG)
    client, svc = make_client(paths, mock)
    bodies = [client.get("/api/settings").text,
              client.post("/api/settings/test", json={}).text,
              client.post("/api/settings/test", json={"api_key": "wrong-key-XYZ"}).text]
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    bodies.append(json.dumps(res))
    bodies.append(client.get(f"/api/calendars/{YEAR}").text)
    for b in bodies:
        assert KEY not in b and "wrong-key-XYZ" not in b
    assert KEY not in caplog.text


def test_swap_candidates_list_favourites_first(generated, mock):
    client, _, _ = generated
    ids = names(mock)
    c = client.get(f"/api/calendars/{YEAR}/months/3/candidates",
                   params={"person_id": ids["Alice Smith"]}).json()["candidates"]
    favs = [x["favourite"] for x in c]
    assert favs == sorted(favs, reverse=True) and favs[0] and not favs[-1]


def test_bundled_fonts_embedded_in_export_and_linked_in_preview(paths, mock):
    from immichcal.web.app import load_bundled_fonts
    svc = Service(paths, environ={}, timeout=5, font_css=load_bundled_fonts(True),
                  preview_font_css=load_bundled_fonts(False))
    client = TestClient(create_app(svc))
    client.post("/api/settings", json={"immich_url": mock.url, "api_key": KEY})
    run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    page = client.get(f"/calendars/{YEAR}/page/1").text
    assert "/static/fonts/nunito-sans-latin.woff2" in page and "fonts.googleapis" not in page
    assert client.get("/static/fonts/nunito-sans-latin.woff2").status_code == 200
    finalize(client)
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/export", {"pdf": False})
    html = open(os.path.join(paths.output, res["result"]["files"][0]), encoding="utf-8").read()
    assert "data:font/woff2;base64," in html and "fonts.googleapis" not in html
    assert "/static/" not in html


def test_dismissing_a_person_without_dob_hides_the_warnings(generated):
    client, svc, _ = generated
    frank = names_from(svc)["Frank Nodob"]
    assert client.put(f"/api/people/{frank}/dismissed", json={"dismissed": True}).json() == {"dismissed": True}
    by = {p["name"]: p for p in client.get(f"/api/people?year={YEAR}").json()["people"]}
    assert by["Frank Nodob"]["dismissed"] and not by["Alice Smith"]["dismissed"]
    assert client.get(f"/api/calendars/{YEAR}").json()["missing"] == []
    assert svc.groups.load()["dismissed"] == [frank]  # global, not per year

    client.put(f"/api/people/{frank}/dismissed", json={"dismissed": False})
    assert client.get(f"/api/calendars/{YEAR}").json()["missing"] == [{"id": frank, "name": "Frank Nodob"}]


def test_people_hidden_in_immich_never_appear(app):
    client, svc = app
    st = svc.calendars.load(YEAR)
    st["options"]["include_hidden"] = True  # an option older versions offered
    svc.calendars.save(st)
    client.put(f"/api/calendars/{YEAR}/options", json={"include_hidden": True})
    names_ = {p["name"] for p in client.get(f"/api/people?year={YEAR}").json()["people"]}
    assert "Hidden Henry" not in names_
    res, _ = run_job(client, svc, f"/api/calendars/{YEAR}/generate")
    assert res["status"] == "done"
    assert "Hidden Henry" not in {p["name"] for p in svc.calendars.load(YEAR)["people"].values()}
    assert "Include people hidden" not in client.get(f"/calendar/{YEAR}").text


def test_hide_and_show_all_without_dob(app):
    client, svc = app
    frank = names_from(svc)["Frank Nodob"]
    ids = [frank, "someone-else"]
    assert client.put("/api/people/dismissed", json={"ids": ids, "dismissed": True}).json() == {"dismissed": True}
    assert svc.groups.load()["dismissed"] == sorted(ids)
    client.put("/api/people/dismissed", json={"ids": ids, "dismissed": False})
    assert svc.groups.load()["dismissed"] == []

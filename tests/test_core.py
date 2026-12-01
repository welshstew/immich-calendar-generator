import datetime as dt
import random
import re
import socket
import subprocess
import sys

import pytest
from conftest import ROOT
from mock_immich import API_KEY, MockImmich

from immichcal.builder import (Options, featured_people, fetch_faces, fetch_photos, filler_months,
                               load_people, month_birthdays,
                               plan_month, render_calendar)
from immichcal.cache import ImageCache
from immichcal.client import AuthError, Immich, UnreachableError
from immichcal.dates import birthday_in

YEAR = 2027


# --------------------------------------------------------------------------- people
def test_people_loading_pages_and_filters(api, mock):
    people, missing = load_people(api)
    names = sorted(p["name"] for p in people.values())
    assert names == ["Alice Smith", "Bob Smith", "Carol Jones", "Dan Brown", "Eve Brown"]
    assert mock.world.count("GET /api/people") >= 3  # mock caps pages at 3 -> paging used
    assert all(isinstance(p["born"], dt.date) for p in people.values())


def test_hidden_people_only_when_asked(api):
    people, _ = load_people(api)
    assert "Hidden Henry" not in {p["name"] for p in people.values()}
    people, _ = load_people(api, include_hidden=True)
    assert "Hidden Henry" in {p["name"] for p in people.values()}


def test_missing_birthdays_are_reported_not_used(api, by_name):
    people, missing = load_people(api)
    assert missing == [{"id": by_name["Frank Nodob"]["id"], "name": "Frank Nodob"}]
    assert by_name["Frank Nodob"]["id"] not in people
    # unnamed face clusters are ignored entirely
    assert by_name[""]["id"] not in people and all(m["name"] for m in missing)


def test_only_and_exclude(api):
    people, _ = load_people(api, only={"alice smith", "bob smith"})
    assert {p["name"] for p in people.values()} == {"Alice Smith", "Bob Smith"}
    people, _ = load_people(api, exclude={"alice smith"})
    assert "Alice Smith" not in {p["name"] for p in people.values()}


# --------------------------------------------------------------------------- leap day
def test_29_february_in_non_leap_year(api, by_name):
    born = dt.date(2000, 2, 29)
    assert birthday_in(2027, born) == dt.date(2027, 2, 28)
    assert birthday_in(2028, born) == dt.date(2028, 2, 29)

    people, _ = load_people(api)
    feb = month_birthdays(YEAR, people, 2)
    assert [(d, p["name"]) for d, p in feb] == [(dt.date(2027, 2, 28), "Carol Jones")]

    opts = Options(year=YEAR, cover=False)
    faces = fetch_faces(api, people)
    html = render_calendar(opts, people, faces, {})
    feb_page = html.split("<section")[2]  # no cover: [0]=head, [1]=Jan, [2]=Feb
    assert "<h1>February</h1>" in feb_page
    cell = re.search(r"<div class='day[^']*'><span class='n'>28</span>(.*?)</div></div>", feb_page)
    assert cell and by_name["Carol Jones"]["id"] in cell.group(1)
    assert "<b>Carol Jones</b> turns 27 on the 28th" in feb_page


# --------------------------------------------------------------------------- photos
def test_birthday_month_prefers_group_shots_then_everyone(api, by_name):
    people, _ = load_people(api)
    opts = Options(year=YEAR)
    plan = plan_month(api, 3, people, opts, api.albums(), random.Random(1))
    assert plan["source"] == "people" and len(plan["photo_ids"]) == 6
    assets = {a["id"]: a for a in api.search(size=1000)}
    first_two = [assets[i] for i in plan["photo_ids"][:2]]
    alice, bob = by_name["Alice Smith"]["id"], by_name["Bob Smith"]["id"]
    for a in first_two:  # n // 3 = 2 group shots first
        assert {p["id"] for p in a["people"]} == {alice, bob}
    featured = {p["id"] for i in plan["photo_ids"] for p in assets[i]["people"]}
    assert {alice, bob} <= featured
    assert all(assets[i]["type"] == "IMAGE" for i in plan["photo_ids"])


def test_month_without_birthdays_uses_favourites(api, mock):
    people, _ = load_people(api)
    plan = plan_month(api, 4, people, Options(year=YEAR), api.albums(), random.Random(1))
    assert plan["source"] == "filler" and len(plan["photo_ids"]) == 6
    assert all(mock.world.by_id[i]["isFavorite"] for i in plan["photo_ids"])


def test_filler_months_feature_the_calendars_people(api, mock):
    people, _ = load_people(api)
    opts, albums = Options(year=YEAR, filler="people"), api.albums()
    months = filler_months(opts, people, albums)
    assert months == [1, 4, 5, 6, 7, 9, 10, 11]          # no birthdays and no album
    featured = featured_people(opts, people, albums)
    assert set(featured) == set(months)
    # Everyone on the calendar turns up, as evenly as 5 people over 8 months allows.
    counts = {pid: sum(pid in f for f in featured.values()) for pid in people}
    assert len(people) == 5 and sorted(counts.values()) == [1, 1, 2, 2, 2]
    for m in months:
        plan = plan_month(api, m, people, opts, albums, random.Random(m))
        assert plan["source"] == "featured" and plan["featured"] == featured[m]
        assert plan["celebrants"] == [] and len(plan["photo_ids"]) == opts.photos
        shown = {p["id"] for i in plan["photo_ids"] for p in mock.world.by_id[i]["people"]}
        assert set(plan["featured"]) <= shown
    # Who a month features doesn't depend on the month's shuffle, so reshuffles keep it.
    again = plan_month(api, 4, people, opts, albums, random.Random("other"))
    assert again["featured"] == featured[4]


def test_featured_people_top_up_with_favourites(api, mock, by_name):
    people, _ = load_people(api)
    opts, albums = Options(year=YEAR, filler="people", photos=10), api.albums()
    # A month featuring one person with only 8 solo photos (not Alice or Bob, who share groups).
    solo = {by_name[n]["id"] for n in ("Carol Jones", "Dan Brown", "Eve Brown")}
    month = next(m for m, f in featured_people(opts, people, albums).items()
                 if len(f) == 1 and f[0] in solo)
    plan = plan_month(api, month, people, opts, albums, random.Random(1))
    assert len(plan["photo_ids"]) == 10 and len(set(plan["photo_ids"])) == 10
    assert any(mock.world.by_id[i]["isFavorite"] and not mock.world.by_id[i]["people"]
               for i in plan["photo_ids"])


def test_filler_album_is_shared_out_between_months(api, mock):
    people, _ = load_people(api)
    album = next(a for a in mock.world.albums if a["albumName"] == "Favourite places")
    opts, albums = Options(year=YEAR, filler="album", filler_album=album["id"], photos=2), api.albums()
    in_album = {a["id"] for a in album["_assets"]}
    seen = []
    for m in filler_months(opts, people, albums):
        plan = plan_month(api, m, people, opts, albums, random.Random(m))
        assert plan["source"] == "album" and plan["album"] == "Favourite places"
        assert set(plan["photo_ids"]) <= in_album
        seen += plan["photo_ids"]
    assert len(seen) == len(set(seen))                 # 8 months x 2 photos, no repeats
    # Birthday months are unaffected.
    assert plan_month(api, 3, people, opts, albums, random.Random(1))["source"] == "people"


def test_filler_falls_back_to_favourites(api, mock):
    people, _ = load_people(api)
    for opts in (Options(year=YEAR, filler="album", filler_album="missing-album"),
                 Options(year=YEAR, filler="favourites")):
        plan = plan_month(api, 4, people, opts, api.albums(), random.Random(1))
        assert plan["source"] == "filler"
        assert all(mock.world.by_id[i]["isFavorite"] for i in plan["photo_ids"])


@pytest.mark.parametrize("legacy", [False, True])
def test_album_override(legacy):
    with MockImmich(legacy_album_assets=legacy) as m:
        api = Immich(m.url, API_KEY)
        people, _ = load_people(api)
        album = next(a for a in m.world.albums if a["albumName"] == "Calendar 2027 - August")
        plan = plan_month(api, 8, people, Options(year=YEAR), api.albums(), random.Random(1))
        assert plan["source"] == "album" and plan["album"] == "Calendar 2027 - August"
        assert sorted(plan["photo_ids"]) == sorted(a["id"] for a in album["_assets"])
        # Dan's birthday is still on the grid even though the album supplies the photos.
        assert plan["celebrants"] == [m.world.people[3]["id"]]


def test_album_prefix_must_match_year(api):
    people, _ = load_people(api)
    plan = plan_month(api, 8, people, Options(year=2028), api.albums(), random.Random(1))
    assert plan["source"] == "people"


def test_reshuffle_changes_photos(api):
    people, _ = load_people(api)
    opts, albums = Options(year=YEAR), api.albums()
    a = plan_month(api, 3, people, opts, albums, random.Random("3:0"))["photo_ids"]
    b = plan_month(api, 3, people, opts, albums, random.Random("3:1"))["photo_ids"]
    same = plan_month(api, 3, people, opts, albums, random.Random("3:0"))["photo_ids"]
    assert a == same and a != b


@pytest.mark.parametrize("month", [3, 4, 8])  # people, filler, album
def test_pinned_photos_survive_reshuffle(api, month):
    people, _ = load_people(api)
    opts, albums = Options(year=YEAR), api.albums()
    first = plan_month(api, month, people, opts, albums, random.Random(1))["photo_ids"]
    pins = [first[2], first[0]]
    for seed in range(5):
        ids = plan_month(api, month, people, opts, albums, random.Random(seed), pinned=pins)["photo_ids"]
        assert ids[:2] == pins
        assert len(ids) == len(first) and len(set(ids)) == len(ids)


# --------------------------------------------------------------------------- errors
def test_wrong_key_is_auth_error(mock):
    api = Immich(mock.url, "wrong-key")
    with pytest.raises(AuthError, match="401"):
        load_people(api)
    with pytest.raises(AuthError):
        api.check()


def test_unreachable_server():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listening on this port now
    api = Immich(f"http://127.0.0.1:{port}", API_KEY, timeout=3)
    with pytest.raises(UnreachableError, match="Could not reach Immich"):
        api.check()


def test_check_returns_user(api):
    assert api.check()["name"] == "Test User"


def test_fatal_errors_not_swallowed_by_random_or_albums(mock):
    api = Immich(mock.url, "wrong-key")
    with pytest.raises(AuthError):
        api.random()
    with pytest.raises(AuthError):
        api.albums()


# --------------------------------------------------------------------------- cache
def test_cache_avoids_second_download(api, mock, tmp_path):
    people, _ = load_people(api)
    cache = ImageCache(str(tmp_path))
    ids = [a["id"] for a in api.search(size=3)]
    first = fetch_photos(api, ids, cache)
    faces1 = fetch_faces(api, people, cache)
    before = len(mock.world.requests)
    second = fetch_photos(api, ids, cache)
    faces2 = fetch_faces(api, people, cache)
    assert first == second and faces1 == faces2
    assert len(mock.world.requests) == before  # all served from disk


# --------------------------------------------------------------------------- CLI
def _run(script, mock, out, *extra):
    return subprocess.run([sys.executable, script, "--url", mock.url, "--key", API_KEY,
                           "--year", str(YEAR), "--seed", "7", "--out", str(out), *extra],
                          capture_output=True, text=True, timeout=120)


def test_cli_matches_original_script(tmp_path):
    """Against an older Immich (albums embed assets) the output is byte-identical."""
    with MockImmich(legacy_album_assets=True) as mock:
        new = _run(f"{ROOT}/immich_calendar.py", mock, tmp_path / "new.html")
        old = _run(f"{ROOT}/tests/fixtures/original_immich_calendar.py", mock, tmp_path / "old.html")
    assert new.returncode == 0, new.stderr
    assert old.returncode == 0, old.stderr
    new_html = re.sub(r" data-person='[^']*'", "", (tmp_path / "new.html").read_text())
    # CSS for 3+ people sharing a birthday (none in the mock) is the only other addition
    new_html = re.sub(r"\n/\* shared-birthdays:.*?\n\.who\.small \{[^}]*\}", "", new_html, flags=re.S)
    assert new_html == (tmp_path / "old.html").read_text()
    assert "Frank Nodob" in new.stderr


def test_cli_fixes_album_override_on_immich_v3(mock, tmp_path):
    """Immich v3 no longer embeds album assets: the original script left August empty."""
    old = _run(f"{ROOT}/tests/fixtures/original_immich_calendar.py", mock, tmp_path / "old.html")
    new = _run(f"{ROOT}/immich_calendar.py", mock, tmp_path / "new.html")
    assert "August    0 photos" in old.stderr
    assert 'August    5 photos from album "Calendar 2027 - August"' in new.stderr
    aug = (tmp_path / "new.html").read_text().split("<h1>August</h1>")[1].split("</section>")[0]
    assert "collage c5" in aug and "No photos found" not in aug


def test_cli_wrong_key_message(mock, tmp_path):
    r = subprocess.run([sys.executable, f"{ROOT}/immich_calendar.py", "--url", mock.url,
                        "--key", "nope", "--out", str(tmp_path / "x.html")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1
    assert "Error: Immich rejected the API key (HTTP 401)" in r.stderr
    assert "nope" not in r.stderr


def test_hidden_people_dropped_even_if_immich_ignores_withHidden(api, monkeypatch):
    real = api._req

    def ignores_filter(method, path, params=None, **kw):
        if params and "withHidden" in params:
            params = {**params, "withHidden": "true"}
        return real(method, path, params=params, **kw)

    monkeypatch.setattr(api, "_req", ignores_filter)
    assert "Hidden Henry" not in {p["name"] for p in api.people()}
    assert "Hidden Henry" in {p["name"] for p in api.people(with_hidden=True)}

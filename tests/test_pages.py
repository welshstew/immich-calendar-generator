from test_web import KEY, YEAR, finalize, make_client, mock, paths, run_job  # noqa: F401  (fixtures)

import pytest


@pytest.fixture
def client(paths, mock):  # noqa: F811
    c, svc = make_client(paths, mock)
    return c, svc


def test_home_redirects_to_settings_until_configured(paths):  # noqa: F811
    c, _ = make_client(paths)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings"
    page = c.get("/calendar/2027").text
    assert "Immich isn't connected yet" in page


def test_settings_page_masks_key(client):
    c, _ = client
    html = c.get("/settings").text
    assert KEY not in html and "••••••••1234" in html
    assert c.get("/", follow_redirects=False).headers["location"].startswith("/calendar/")


def test_people_page_flags_missing_dob(client, mock):  # noqa: F811
    c, _ = client
    html = c.get(f"/people?year={YEAR}").text
    frank = next(p for p in mock.world.people if p["name"] == "Frank Nodob")
    assert "1 named person has no date of birth" in html
    assert f'href="{mock.url}/people/{frank["id"]}"' in html
    assert html.count('class="person') == 5
    assert "Carol Jones" in html and "2000-02-29" in html


def test_people_page_shows_immich_errors(paths, mock):  # noqa: F811
    c, _ = make_client(paths, mock, key="wrong")
    html = c.get(f"/people?year={YEAR}").text
    assert "Immich rejected the API key" in html


def test_calendar_pages_after_generate(client):
    c, svc = client
    html = c.get(f"/calendar/{YEAR}").text
    assert "Generate calendar" in html and "thumbs" not in html
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/generate")
    html = c.get(f"/calendar/{YEAR}").text
    assert html.count("<iframe") == 13 and "Update calendar" in html
    assert "Frank Nodob" in html  # left-out warning
    month = c.get(f"/calendar/{YEAR}/month/3").text
    assert "Reshuffle all" in month and month.count("data-swap") == 6
    assert f"/calendars/{YEAR}/page/3?bare=1" in month
    bare = c.get(f"/calendars/{YEAR}/page/3?bare=1").text
    assert "box-shadow:none" in bare
    ex = c.get(f"/exports?year={YEAR}").text
    assert "Finalise the preview first" in ex and "Export HTML + PDF" not in ex
    finalize(c)
    ex = c.get(f"/exports?year={YEAR}").text
    assert "Export HTML + PDF" in ex and "Vistaprint upload pack" in ex


def test_month_page_redirects_before_generate(client):
    c, _ = client
    r = c.get(f"/calendar/{YEAR}/month/3", follow_redirects=False)
    assert r.status_code == 303


def test_static_assets(client):
    c, _ = client
    for path in ("/static/app.js", "/static/app.css", "/static/icon.svg"):
        assert c.get(path).status_code == 200


def test_people_page_moves_hidden_people_out_of_the_warning(client, mock):  # noqa: F811
    c, _ = client
    frank = next(p for p in mock.world.people if p["name"] == "Frank Nodob")
    c.put(f"/api/people/{frank['id']}/dismissed", json={"dismissed": True})
    html = c.get(f"/people?year={YEAR}").text
    assert "no date of birth</h2>" not in html
    assert "1 hidden person without a date of birth" in html and 'data-dismiss="0"' in html

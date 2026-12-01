"""AI enhancement: providers, settings, sets, generation, choosing variants, rendering."""
import io
import os
import re

import pytest
from fake_ai import KEYS, FakeAI
from PIL import Image
from test_web import (KEY, YEAR, app, finalize, generated, make_client, mock, paths,  # noqa: F401
                      run_job)

from immichcal.ai.providers import AIError, make


@pytest.fixture
def fake():
    f = FakeAI()
    yield f
    f.close()


def photo_bytes(colour=(40, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), colour).save(buf, "JPEG")
    return buf.getvalue()


def redness(blob):
    r, g, b = Image.open(io.BytesIO(blob)).convert("RGB").resize((1, 1)).getpixel((0, 0))
    return r - (g + b) / 2


# --------------------------------------------------------------------------- providers
@pytest.mark.parametrize("name,key", [("gemini", KEYS["gemini"]), ("openai", KEYS["openai"]),
                                      ("flux", KEYS["flux"]), ("grok", KEYS["grok"]), ("local", "")])
def test_each_provider_edits_tests_and_reports_refusals(fake, name, key):
    p = make(name, {"api_key": key, "base_url": fake.url})
    out = p.edit(photo_bytes(), "Add a friendly robot")
    assert redness(out) > 50                       # the fake tints edits red
    assert p.test().startswith("Connected")
    with pytest.raises(AIError) as e:
        p.edit(photo_bytes(), "REFUSE this")
    assert e.value.refused


@pytest.mark.parametrize("name", ["gemini", "openai", "flux", "grok"])
def test_wrong_key_is_reported(fake, name):
    p = make(name, {"api_key": "wrong", "base_url": fake.url})
    with pytest.raises(AIError, match="rejected the API key"):
        p.edit(photo_bytes(), "x")


def test_cloud_provider_without_key():
    with pytest.raises(AIError, match="No Gemini API key"):
        make("gemini", {}).edit(photo_bytes(), "x")


def test_requests_carry_model_and_auth(fake):
    make("openai", {"api_key": KEYS["openai"], "base_url": fake.url, "model": "gpt-image-2"}).edit(photo_bytes(), "hi")
    method, path, headers = fake.requests[-1]
    assert path == "/v1/images/edits" and headers["Authorization"] == f"Bearer {KEYS['openai']}"
    make("grok", {"api_key": KEYS["grok"], "base_url": fake.url}).edit(photo_bytes(), "hi")
    method, path, headers = fake.requests[-1]
    assert path == "/v1/images/edits" and headers["Content-Type"] == "application/json"
    make("local", {"base_url": fake.url}).edit(photo_bytes(), "hi")
    assert "Authorization" not in fake.requests[-1][2]  # no key for a local server


# --------------------------------------------------------------------------- settings
def test_ai_settings_masked_and_env_override(paths, mock):  # noqa: F811
    c, svc = make_client(paths, mock, environ={"OPENAI_API_KEY": "sk-from-env-0000"})
    r = c.put("/api/ai/providers/gemini", json={"enabled": True, "api_key": "AIzaSECRETkey9876"}).json()
    assert r["api_key_masked"] == "••••••••9876" and r["ready"]
    body = c.get("/api/ai/providers").text
    assert "AIzaSECRETkey9876" not in body and "sk-from-env-0000" not in body
    prov = c.get("/api/ai/providers").json()["providers"]
    assert prov["openai"]["key_from_env"] and prov["openai"]["ready"]
    assert not prov["local"]["ready"]  # needs a base URL
    assert c.put("/api/ai/providers/local", json={"base_url": "ftp://x"}).status_code == 400
    assert c.put("/api/ai/providers/nope", json={}).status_code == 400
    # a masked or blank key keeps the saved one
    c.put("/api/ai/providers/gemini", json={"api_key": "••••••••9876"})
    assert svc.settings.ai_config("gemini")["api_key"] == "AIzaSECRETkey9876"


def test_local_server_url_from_env(paths, mock, fake):  # noqa: F811
    c, svc = make_client(paths, mock, environ={"LOCAL_AI_URL": fake.url})
    local = c.get("/api/ai/providers").json()["providers"]["local"]
    assert local["enabled"] and local["ready"] and local["url_from_env"] and local["base_url"] == fake.url
    c.put("/api/ai/providers/local", json={"base_url": "http://elsewhere:1"})   # env still wins
    assert svc.settings.ai_config("local")["base_url"] == fake.url
    assert c.post("/api/ai/providers/local/test").json()["ok"]
    assert "Set by the LOCAL_AI_URL" in c.get("/settings").text


def test_provider_test_endpoint(generated, fake):  # noqa: F811
    c, _, _ = generated
    c.put("/api/ai/providers/flux", json={"enabled": True, "api_key": KEYS["flux"], "base_url": fake.url})
    assert c.post("/api/ai/providers/flux/test").json()["ok"]
    c.put("/api/ai/providers/flux", json={"api_key": "bad"})
    r = c.post("/api/ai/providers/flux/test").json()
    assert not r["ok"] and "rejected the API key" in r["message"]


# --------------------------------------------------------------------------- sets & generation
@pytest.fixture
def ai_cal(generated, fake):  # noqa: F811
    c, svc, _ = generated
    c.put("/api/ai/providers/gemini", json={"enabled": True, "api_key": KEYS["gemini"], "base_url": fake.url})
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True})
    return c, svc


def march(c):
    return [p["id"] for p in c.get(f"/api/calendars/{YEAR}/months/3").json()["photos"]]


def test_set_generate_choose_and_render(ai_cal, paths):  # noqa: F811
    c, svc = ai_cal
    photos = march(c)[:2]
    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "Space", "prompt": "Add a friendly robot", "provider": "gemini",
        "photos": photos, "variants": 2}).json()
    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{s['id']}/generate")
    assert res["status"] == "done" and res["result"]["made"] == 4, res
    assert any("Asking Google Gemini" in m for m in job.history)
    ov = c.get(f"/api/calendars/{YEAR}/ai").json()
    assert len(ov["variants"][photos[0]]) == 2
    v = ov["variants"][photos[0]][0]
    img = c.get(v["url"])
    assert img.status_code == 200 and redness(img.content) > 50

    finalize(c)
    r = c.post(f"/api/calendars/{YEAR}/ai/choose", json={"asset_id": photos[0], "variant_id": v["id"]})
    assert r.json()["chosen"] == v["id"]
    s_ = c.get(f"/api/calendars/{YEAR}").json()
    assert s_["finalized_at"] is None and 3 not in s_["approved"]  # a change to March
    month = c.get(f"/api/calendars/{YEAR}/months/3").json()
    assert month["photos"][0]["ai"] == v["id"] and "/img/ai/" in month["photos"][0]["thumb_url"]
    page = c.get(f"/calendars/{YEAR}/page/3").text
    assert f"/img/ai/{YEAR}/{v['id']}" in page and f"/img/preview/{photos[0]}" not in page

    # Export embeds the AI version
    finalize(c)
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/export", {"pdf": False})
    html = open(os.path.join(paths.output, res["result"]["files"][0]), encoding="utf-8").read()
    march_html = html.split("<h1>March</h1>")[1].split("</section>")[0]
    import base64
    first = re.search(r"<img src='data:image/jpeg;base64,([^']+)'", march_html).group(1)
    assert redness(base64.b64decode(first)) > 50

    # Switching AI off puts the original back; back to the original by choice too
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": False})
    assert f"/img/preview/{photos[0]}" in c.get(f"/calendars/{YEAR}/page/3").text
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True})
    c.post(f"/api/calendars/{YEAR}/ai/choose", json={"asset_id": photos[0], "variant_id": None})
    assert f"/img/preview/{photos[0]}" in c.get(f"/calendars/{YEAR}/page/3").text


def test_refusals_are_recorded_not_fatal(ai_cal):
    c, svc = ai_cal
    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "Nope", "prompt": "REFUSE please", "provider": "gemini", "photos": march(c)[:2]}).json()
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{s['id']}/generate")
    assert res["status"] == "done" and res["result"]["made"] == 0 and res["result"]["failed"] == 2
    ov = c.get(f"/api/calendars/{YEAR}/ai").json()
    assert all("declined" in m for m in ov["sets"][0]["errors"].values())


def test_bad_key_fails_the_job_clearly(ai_cal):
    c, svc = ai_cal
    c.put("/api/ai/providers/gemini", json={"api_key": "wrong-key"})
    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "x", "prompt": "Add a robot", "provider": "gemini", "photos": march(c)[:1]}).json()
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{s['id']}/generate")
    assert res["status"] == "error" and "rejected the API key" in res["error"]


def test_set_validation_and_requirements(ai_cal):
    c, _ = ai_cal
    url = f"/api/calendars/{YEAR}/ai/sets"
    good = {"name": "A", "prompt": "Add a robot", "provider": "gemini", "photos": march(c)[:1]}
    assert c.post(url, json=dict(good, photos=["not-in-calendar"])).status_code == 400
    assert c.post(url, json=dict(good, prompt="")).status_code == 400
    assert c.post(url, json=dict(good, provider="dalle")).status_code == 400
    assert c.post(url, json=dict(good, variants=5)).status_code == 400
    s = c.post(url, json=dict(good, provider="openai")).json()
    r = c.post(f"{url}/{s['id']}/generate")  # OpenAI not switched on
    assert r.status_code == 400 and "not switched on" in r.json()["error"]
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": False})
    s2 = c.post(url, json=good).json()
    r = c.post(f"{url}/{s2['id']}/generate")
    assert r.status_code == 400 and "Switch on AI" in r.json()["error"]


def test_edit_and_delete_set(ai_cal, paths):  # noqa: F811
    c, svc = ai_cal
    url = f"/api/calendars/{YEAR}/ai/sets"
    photos = march(c)
    s = c.post(url, json={"name": "A", "prompt": "Add a robot", "provider": "gemini", "photos": photos[:1]}).json()
    s = c.put(f"{url}/{s['id']}", json={"photos": photos[:3], "prompt": "Add two robots"}).json()
    assert len(s["photos"]) == 3 and s["prompt"] == "Add two robots"
    run_job(c, svc, f"{url}/{s['id']}/generate")
    ov = c.get(f"/api/calendars/{YEAR}/ai").json()
    vid = ov["variants"][photos[0]][0]["id"]
    c.post(f"/api/calendars/{YEAR}/ai/choose", json={"asset_id": photos[0], "variant_id": vid})
    assert c.delete(f"{url}/{s['id']}").json()["ok"]
    ov = c.get(f"/api/calendars/{YEAR}/ai").json()
    assert ov["sets"] == [] and ov["variants"] == {} and ov["chosen"] == {}
    assert not os.path.exists(os.path.join(paths.config, "ai", str(YEAR), f"{vid}.jpg"))
    assert c.get(f"/img/ai/{YEAR}/{vid}").status_code == 404
    assert c.get(f"/img/ai/{YEAR}/../../settings").status_code == 404


# --------------------------------------------------------------------------- pages
def test_ai_pages(ai_cal):
    c, svc = ai_cal
    settings = c.get("/settings").text
    assert settings.count('class="card provider"') == 5 and KEYS["gemini"] not in settings
    assert "Google Gemini (Nano Banana)" in settings and "Local server (OpenAI-compatible)" in settings
    guide = c.get("/help/ai").text
    assert "What they allow" in guide and "prohibited content" in guide
    assert c.get("/static/ai-example.jpg").status_code == 200
    assert "Use AI enhancements" in c.get(f"/calendar/{YEAR}").text
    page = c.get(f"/calendar/{YEAR}/ai").text
    assert page.count('class="pick"') == 71 and "No sets yet" in page and "Space adventure" in page
    photos = march(c)[:2]
    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "Robots", "prompt": "Add a robot", "provider": "gemini", "photos": photos, "variants": 1}).json()
    run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{s['id']}/generate")
    page = c.get(f"/calendar/{YEAR}/ai").text
    assert "Robots" in page and page.count("data-choose=") == 4  # 2 photos x (original + 1 version)
    assert "Generate again" in page
    month = c.get(f"/calendar/{YEAR}/month/3").text
    assert f'href="/calendar/{YEAR}/ai"' in month and "#i-sparkle" in month

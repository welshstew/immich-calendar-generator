"""Double-page (middle binding) formats and the Vistaprint upload pack."""
import io
import os
import re
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from test_web import KEY, YEAR, finalize, mock, names, paths, run_job  # noqa: F401  (fixtures)

from immichcal.pdf import find_browser
from immichcal.render_double import upload_image_size
from immichcal.web.app import create_app, load_bundled_fonts
from immichcal.web.service import Service

needs_browser = pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")


@pytest.fixture
def gen(paths, mock):  # noqa: F811
    svc = Service(paths, environ={}, timeout=5, font_css=load_bundled_fonts(True),
                  preview_font_css=load_bundled_fonts(False))
    c = TestClient(create_app(svc))
    c.post("/api/settings", json={"immich_url": mock.url, "api_key": KEY})
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/generate")
    assert res["status"] == "done"
    return c, svc


def faces_by_square(html):
    """{person_id: (month, day)} from a rendered double-format document."""
    out = {}
    for m, body in re.findall(r"<section class='page days' data-m='(\d+)'(.*?)</section>", html, re.S):
        for chunk in body.split("<div class='day")[1:]:
            num = re.match(r"[^']*'><span class='n'>(\d+)</span>", chunk)
            for pid in re.findall(r"data-person='([^']+)'", chunk):
                out[pid] = (int(m), int(num.group(1)))
    return out


def test_format_option_validated_and_saved(gen):
    c, _ = gen
    assert c.put(f"/api/calendars/{YEAR}/options", json={"format": "a5"}).status_code == 400
    assert c.put(f"/api/calendars/{YEAR}/options", json={"format": "a3-double"}).json()["format"] == "a3-double"
    assert c.get(f"/api/calendars/{YEAR}").json()["options"]["format"] == "a3-double"


def test_double_preview_shows_month_as_it_hangs(gen):
    c, _ = gen
    c.put(f"/api/calendars/{YEAR}/options", json={"format": "a4-double"})
    page = c.get(f"/calendars/{YEAR}/page/3?bare=1").text  # cover=0 -> March
    assert re.findall(r"<section class='page (\w+)' data-m='3'", page) == ["photo", "days"]
    assert "zoom:1!important" in page
    cal = c.get(f"/calendar/{YEAR}").text
    assert 'data-w="1123"' in cal and cal.count("<iframe") == 13
    assert "Vistaprint-style" in cal


@needs_browser
@pytest.mark.parametrize("fmt,size", [("a4-double", (842, 595)), ("a3-double", (1191, 842))])
def test_double_pdf_pages_and_faces(gen, paths, mock, fmt, size):  # noqa: F811
    c, svc = gen
    c.put(f"/api/calendars/{YEAR}/options", json={"format": fmt})
    finalize(c)
    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/export", {"pdf": True})
    assert res["status"] == "done", res
    html_name, pdf_name = res["result"]["files"]
    assert f"-{fmt}-" in pdf_name
    pdf = PdfReader(os.path.join(paths.output, pdf_name))
    assert len(pdf.pages) == 26  # cover + 12 x (photo, days) + back cover
    assert {(round(float(p.mediabox.width)), round(float(p.mediabox.height))) for p in pdf.pages} == {size}
    html = open(os.path.join(paths.output, html_name), encoding="utf-8").read()
    ids = names(mock)
    assert faces_by_square(html) == {ids["Carol Jones"]: (2, 28), ids["Alice Smith"]: (3, 14),
                                     ids["Bob Smith"]: (3, 22), ids["Dan Brown"]: (8, 5),
                                     ids["Eve Brown"]: (12, 25)}
    # print exports use Immich's full-size images, scaled for the format
    px = {"a4-double": 3000, "a3-double": 4200}[fmt]
    assert os.listdir(os.path.join(paths.config, "cache", f"print{px}"))
    assert any(m.startswith("Preparing March photos") for m in job.history)
    listing = {e["name"]: e for e in c.get("/api/exports").json()}
    assert listing[pdf_name]["kind"] == fmt


@needs_browser
@pytest.mark.parametrize("fmt", ["a4-double", "a3-double"])
def test_vistaprint_pack(gen, paths, fmt):  # noqa: F811
    c, svc = gen
    finalize(c)
    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/vistaprint", {"format": fmt})
    assert res["status"] == "done", res
    (name,) = res["result"]["files"]
    assert name.startswith(f"family-calendar-{YEAR}-vistaprint-{fmt}-") and name.endswith(".zip")
    css_w, css_h, scale = upload_image_size(fmt)
    want = (round(css_w * scale), round(css_h * scale))
    with zipfile.ZipFile(os.path.join(paths.output, name)) as z:
        files = z.namelist()
        jpgs = sorted(f for f in files if f.endswith(".jpg"))
        assert jpgs[0] == "00-cover.jpg" and jpgs[3] == "03-March.jpg" and len(jpgs) == 13
        img = Image.open(io.BytesIO(z.read("03-March.jpg")))
        assert abs(img.size[0] - want[0]) <= 2 and abs(img.size[1] - want[1]) <= 2
        assert round(img.info["dpi"][0]) == 300
        faces = sorted(f for f in files if f.startswith("faces/"))
        assert faces == ["faces/02-28 Carol Jones.png", "faces/03-14 Alice Smith.png",
                         "faces/03-22 Bob Smith.png", "faces/08-05 Dan Brown.png",
                         "faces/12-25 Eve Brown.png"]
        face = Image.open(io.BytesIO(z.read(faces[0])))
        assert face.mode == "RGBA" and face.getpixel((0, 0))[3] == 0  # transparent corner
        assert face.getpixel((300, 300))[3] == 255
        readme = z.read("README.txt").decode()
        assert "Start date: January 2027" in readme and "29 Feb birthday, shown on 28 Feb" in readme
        assert readme.count("[ ]") == 5
    assert any(m.startswith("Rendering March image") for m in job.history)
    assert c.get(f"/exports/{name}").status_code == 200


def test_vistaprint_rejects_bad_format(gen):
    c, _ = gen
    r = c.post(f"/api/calendars/{YEAR}/vistaprint", json={"format": "a4"})
    assert r.status_code == 400


@needs_browser
@pytest.mark.parametrize("printer", ["youloveprint", "doxzoo"])
@pytest.mark.parametrize("fmt,trim", [("a4-double", (297, 210)), ("a3-double", (420, 297))])
def test_print_service_pdf_has_bleed_and_26_pages(gen, paths, printer, fmt, trim):  # noqa: F811
    c, svc = gen
    finalize(c)
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/export", {"printer": printer, "format": fmt})
    assert res["status"] == "done", res
    (name,) = res["result"]["files"]
    assert name.startswith(f"family-calendar-{YEAR}-{printer}-{fmt}-") and name.endswith(".pdf")
    pdf = PdfReader(os.path.join(paths.output, name))
    assert len(pdf.pages) == 26
    mm = 72 / 25.4
    want = ((trim[0] + 6) * mm, (trim[1] + 6) * mm)  # 3 mm bleed each side
    for p in pdf.pages:
        assert abs(float(p.mediabox.width) - want[0]) < 1.5
        assert abs(float(p.mediabox.height) - want[1]) < 1.5
    first, last = pdf.pages[0].extract_text(), pdf.pages[-1].extract_text()
    assert "Our Family Calendar" in first and "Our Family Calendar" in last
    assert "January" in pdf.pages[2].extract_text()  # page 3 = January dates
    kinds = {e["name"]: e["kind"] for e in c.get("/api/exports").json()}
    assert kinds[name] == f"{printer}-{fmt}"


def test_print_service_needs_double_format(gen):
    c, _ = gen
    finalize(c)
    r = c.post(f"/api/calendars/{YEAR}/export", json={"printer": "doxzoo"})  # options format is a4
    assert r.status_code == 400 and "A4 Double or A3 Double" in r.json()["error"]
    r = c.post(f"/api/calendars/{YEAR}/export", json={"printer": "acme", "format": "a4-double"})
    assert r.status_code == 400

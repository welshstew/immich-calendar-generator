"""Vistaprint upload pack: images for Vistaprint's wall-calendar design studio.

Vistaprint's "A4 Double" / "A3 Double" wall calendars (middle binding) are
designed online: you upload photos for the top page of each month and
Vistaprint prints its own date grid on the bottom page. It does not accept a
finished PDF. This pack contains everything needed to build the same calendar
there:

    00-cover.jpg, 01-January.jpg ... 12-December.jpg   photo pages, 300 DPI + 3 mm bleed
    faces/MM-DD Name.png                                round face per birthday
    README.txt                                          steps + birthday checklist
"""

from __future__ import annotations

import io
import os
import re
import tempfile
import zipfile

from ..dates import MONTHS, birthday_in
from ..pdf import screenshot
from ..render import ACCENTS
from ..render_double import BLEED_MM, FORMATS, upload_image_size

FACE_PX = 600


def round_face(blob, accent_hex, size=FACE_PX):
    """Circular face with a ring in the month's accent colour, transparent corners."""
    from PIL import Image, ImageDraw, ImageOps
    img = ImageOps.fit(Image.open(io.BytesIO(blob)).convert("RGB"), (size, size), Image.LANCZOS)
    scale = 4  # supersample the mask and ring for smooth edges
    big = size * scale
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    ring = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    w = int(big * 0.035)
    # Pillow draws the outline inwards from the box, so the box is the full circle.
    ImageDraw.Draw(ring).ellipse((0, 0, big - 1, big - 1), outline=accent_hex, width=w)
    out = img.convert("RGBA")
    out.putalpha(mask.resize((size, size), Image.LANCZOS))
    out.alpha_composite(ring.resize((size, size), Image.LANCZOS))
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _safe(name):
    return re.sub(r"[^\w .&'-]", "", name).strip() or "person"


def readme(fmt, opts, people, face_names):
    label, _zoom, (pw, ph) = FORMATS[fmt]
    css_w, css_h, scale = upload_image_size(fmt)
    px = f"{round(css_w * scale)} x {round(css_h * scale)} px"
    year = opts.year
    rows = []
    for p in sorted(people.values(), key=lambda p: birthday_in(year, p["born"])):
        d = birthday_in(year, p["born"])
        age = year - p["born"].year
        note = " (29 Feb birthday, shown on 28 Feb)" if (p["born"].month, p["born"].day) == (2, 29) \
            and d.day == 28 else ""
        turns = f", turns {age}" if opts.show_ages and 0 < age < 130 else ""
        rows.append(f"  [ ] {d.day:>2} {MONTHS[d.month-1]:<9}  {p['name']}{turns}{note}"
                    f"   ->  {face_names.get(p['id'], '(no face image)')}")
    return f"""{opts.title} {year} - Vistaprint {label}
{'=' * 60}

What's in this folder
---------------------
  00-cover.jpg            the cover (title + everyone's faces)
  01-January.jpg ...      one photo page per month (the top half, above the binding)
  12-December.jpg
  faces/                  a round face for each birthday, named by date

The photo pages are {pw + 2 * BLEED_MM} x {ph + 2 * BLEED_MM} mm at 300 DPI ({px}):
the {pw} x {ph} mm page plus {BLEED_MM} mm bleed on every side. Let each one fill the
whole page; Vistaprint trims the bleed. Nothing important sits near the edges.

Making the calendar on vistaprint.co.uk
---------------------------------------
 1. Photo Gifts > Calendars > Wall Calendars, choose "{label.split(' (')[0]} - with
    Middle Binding", then Browse our templates and pick a plain template.
 2. Select the Events (calendar) icon > Start date: January {year}.
 3. Upload every .jpg in this folder (and the faces/ folder).
 4. For each page choose a single-photo layout, then drag on the matching image:
    00-cover.jpg on the cover, 01-January.jpg on January's photo page, and so on.
    Stretch it to the page edges (into the bleed).
 5. Birthdays: drag each face from faces/ onto its date in the grid and shrink
    it to fit the square. Add the name with the text tool if you like.
    Tick them off below as you go.
 6. Check every month in the preview, then Add to cart.

Birthday checklist ({len(rows)})
-------------------
""" + "\n".join(rows) + "\n"


def build_pack(path, docs, fmt, opts, people, face_blobs, progress=None):
    """Render docs ({name: html}) to JPEGs and write the ZIP at path."""
    from PIL import Image
    css_w, css_h, scale = upload_image_size(fmt)
    tmp_zip = path + ".part"
    with tempfile.TemporaryDirectory() as work, \
            zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as z:
        total = len(docs)
        for i, (name, doc) in enumerate(docs.items(), 1):
            if progress:
                progress(f"Rendering {name.split('-', 1)[1]} image… {i}/{total}", i, total)
            html_path = os.path.join(work, f"{name}.html")
            png_path = os.path.join(work, f"{name}.png")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(doc)
            errors = []
            if not screenshot(html_path, png_path, css_w, css_h, scale, log=errors.append):
                raise RuntimeError(f"Could not render {name}: " + " ".join(errors))
            img = Image.open(png_path).convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=92, dpi=(300, 300), optimize=True)
            z.writestr(f"{name}.jpg", buf.getvalue(), compress_type=zipfile.ZIP_STORED)

        face_names = {}
        year = opts.year
        for p in sorted(people.values(), key=lambda p: birthday_in(year, p["born"])):
            if p["id"] not in face_blobs:
                continue
            d = birthday_in(year, p["born"])
            fname = f"faces/{d.month:02d}-{d.day:02d} {_safe(p['name'])}.png"
            z.writestr(fname, round_face(face_blobs[p["id"]], ACCENTS[d.month - 1]))
            face_names[p["id"]] = fname
        z.writestr("README.txt", readme(fmt, opts, people, face_names))
    os.replace(tmp_zip, path)

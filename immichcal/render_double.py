"""Double-page layouts for middle-bound wall calendars (Vistaprint "A4 Double" / "A3 Double").

Each month is two landscape pages that hang one above the other, with the
spiral binding between them:

    +---------------------------+
    |   photo page (collage)    |   top half
    +----------o--o--o----------+   <- binding
    |   days page (grid+faces)  |   bottom half
    +---------------------------+

The layout is designed in A4 units (297 x 210 mm per half); A3 is the same
design scaled by sqrt(2) with CSS zoom, so both print identically.

Also renders the images for Vistaprint's own design studio (photo pages with
bleed, no text), which are screenshotted to JPEG by the exporter.
"""

from __future__ import annotations

import calendar
import datetime as dt
import html

from .dates import MONTHS, birthday_in, join_and, ordinal
from .render import ACCENTS, BASE_CSS, FONT_IMPORT

SQRT2 = 2 ** 0.5

# name -> (label, zoom from A4 units, page size in mm)
FORMATS = {
    "a4-double": ("A4 Double (middle binding)", 1.0, (297, 210)),
    "a3-double": ("A3 Double (middle binding)", SQRT2, (420, 297)),
}
BLEED_MM = 3           # bleed on every side (Vistaprint images, print-service PDFs)
BINDING_CLEAR_MM = 20  # kept free next to the binding (YouLovePrint asks 20, Doxzoo 15)

DOUBLE_CSS = r"""
@page { size: var(--pw) var(--ph); margin: 0; }
.page { width: calc(297mm + 2 * var(--b)); height: calc(210mm + 2 * var(--b)); zoom: var(--z); }
.page.photo { padding: calc(9mm + var(--b)) calc(9mm + var(--b)) calc(BINDmm + var(--b)); }
.photo .collage { height: 100%; flex: 1; }
.page.days { padding: calc(BINDmm + var(--b)) calc(10mm + var(--b)) calc(8mm + var(--b)); }
.days .head { margin-bottom: 2mm; }
.days .head h1 { font-size: 30pt; }
.days .caption { margin: 0 0 2.5mm; font-size: 10pt; min-height: 4.5mm; }
.days .grid { grid-template-rows: 6mm; }
.days .day .n { font-size: 11pt; }
/* faces top-right, leaving the rest of the square free to write in */
.days .faces { inset: 1mm 1mm auto auto; height: 62%; justify-content: flex-end; }
.days .faces.many img { height: 100%; }
.days .who { left: auto; right: 1.2mm; bottom: .8mm; font-size: 6.8pt; max-width: 90%; }
/* The cover is the front of the first sheet (binding at its top edge); the
   back cover is the back of the last sheet (binding at its bottom edge). */
.page.cover { padding: calc(BINDmm + var(--b)) calc(9mm + var(--b)) calc(9mm + var(--b)); }
.page.back { padding: calc(9mm + var(--b)) calc(9mm + var(--b)) calc(BINDmm + var(--b));
             justify-content: center; align-items: center; text-align: center; color: #9a958d; }
.back .t { font-family: 'DM Serif Display', Georgia, serif; font-size: 18pt; color: #4a4844; }
.back .y { font-size: 12pt; font-weight: 800; margin-top: 2mm; }
.cover h1 { font-size: 40pt; }
.cover .yr { margin-bottom: 8mm; }
.ring { max-width: 250mm; gap: 4mm; }
.ring figure { width: 24mm; }
.ring img { width: 24mm; height: 24mm; }
/* Vistaprint upload images: exact bleed size, edge-to-edge collage, no text */
.vp .page { margin: 0; box-shadow: none; padding: 0; width: var(--vw); height: var(--vh); }
.vp .page.photo .collage { border-radius: 0; }
.vp .page.cover { padding: 12mm; }
""".replace("BIND", str(BINDING_CLEAR_MM))


def _css(fmt, font_css, bleed=0):
    """CSS for a format. bleed (mm) is added to every page edge (print-service PDFs)."""
    label, zoom, (pw, ph) = FORMATS[fmt]
    vw, vh = (297 + 2 * BLEED_MM / zoom, 210 + 2 * BLEED_MM / zoom)
    root = (f":root{{--z:{zoom};--b:{bleed / zoom:.4f}mm;"
            f"--vw:{vw:.3f}mm;--vh:{vh:.3f}mm}}")
    # @page cannot use var(); write the size literally.
    page = f"@page {{ size: {pw + 2 * bleed}mm {ph + 2 * bleed}mm; margin: 0; }}"
    return ("\n" + (font_css if font_css is not None else FONT_IMPORT)
            + BASE_CSS.lstrip("\n") + DOUBLE_CSS + root + page)


def _collage(photos):
    n = len(photos)
    if not n:
        return "<div class='collage empty'>No photos found for this month</div>"
    cls = f"c{n}" if 1 <= n <= 6 else "cN"
    return f"<div class='collage {cls}'>" + "".join(
        f"<img src='{src}' alt=''>" for src in photos) + "</div>"


def _cover(year, title, people_by_id, faces):
    esc = html.escape
    figs = []
    for p in sorted(people_by_id.values(), key=lambda p: (p["born"].month, p["born"].day)):
        if p["id"] not in faces:
            continue
        d = birthday_in(year, p["born"])
        figs.append(
            f"<figure style='--c:{ACCENTS[d.month-1]}'><img src='{faces[p['id']]}' alt='' "
            f"data-person='{p['id']}'><figcaption>{esc(p['name'])}<small>{d.day} "
            f"{MONTHS[d.month-1][:3]}</small></figcaption></figure>")
    return (f"<section class='page cover' data-m='0'><h1>{esc(title)}</h1>"
            f"<div class='yr'>{year}</div><div class='ring'>{''.join(figs)}</div></section>")


def _days_page(year, m, info, faces, monday_first, show_ages):
    esc = html.escape
    accent = ACCENTS[m - 1]
    bds = info["birthdays"]
    caption = ""
    if bds:
        bits = []
        for d, p in bds:
            age = year - p["born"].year
            extra = f" turns {age}" if show_ages and 0 < age < 130 else ""
            bits.append(f"<b>{esc(p['name'])}</b>{extra} on the {ordinal(d.day)}")
        caption = "Happy birthday " + join_and(bits)
    by_day = {}
    for d, p in bds:
        by_day.setdefault(d.day, []).append(p)

    first_wd = 0 if monday_first else 6
    dows = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    dows = dows[first_wd:] + dows[:first_wd]
    cells = [f"<div class='dow'>{d}</div>" for d in dows]
    weeks = calendar.Calendar(firstweekday=first_wd).monthdatescalendar(year, m)
    while len(weeks) < 6:
        last = weeks[-1][-1]
        weeks.append([last + dt.timedelta(days=i + 1) for i in range(7)])
    for week in weeks:
        for d in week:
            if d.month != m:
                cells.append("<div class='day out'><span class='n'>&nbsp;</span></div>")
                continue
            classes = ["day"] + (["we"] if d.weekday() >= 5 else [])
            inner = f"<span class='n'>{d.day}</span>"
            ppl = by_day.get(d.day, [])
            if ppl:
                classes.append("bd")
                imgs = "".join(f"<img src='{faces[p['id']]}' alt='' data-person='{p['id']}'>"
                               for p in ppl if p["id"] in faces)
                if imgs:
                    inner += f"<div class='faces{' many' if len(ppl) > 1 else ''}'>{imgs}</div>"
                inner += f"<div class='who'>{esc(' & '.join(p['name'].split()[0] for p in ppl))}</div>"
            cells.append(f"<div class='{' '.join(classes)}'>{inner}</div>")
    return (f"<section class='page days' data-m='{m}' style='--accent:{accent}'>"
            f"<div class='head'><h1>{MONTHS[m-1]}</h1><span class='yr'>{year}</span></div>"
            f"<div class='caption'>{caption}</div>"
            f"<div class='grid'>{''.join(cells)}</div></section>")


def render_double(year, title, months, people_by_id, faces, monday_first, show_ages, cover,
                  fmt="a4-double", font_css=None, bleed=0):
    """Whole calendar in reading order (26 pages with the cover, 25 without):

    [front cover], photo + days page for each month, back cover.
    That is also the page order UK print services ask for (one page per PDF page).
    """
    esc = html.escape
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           "<meta name='viewport' content='width=device-width, initial-scale=1'>",
           f"<title>{esc(title)} {year}</title><style>{_css(fmt, font_css, bleed)}</style></head>"
           f"<body class='double {fmt}'>"]
    if cover:
        out.append(_cover(year, title, people_by_id, faces))
    for m in range(1, 13):
        info = months[m]
        out.append(f"<section class='page photo' data-m='{m}' style='--accent:{ACCENTS[m-1]}'>"
                   f"{_collage(info['photos'])}</section>")
        out.append(_days_page(year, m, info, faces, monday_first, show_ages))
    out.append(f"<section class='page back' data-m='13'><div class='t'>{esc(title)}</div>"
               f"<div class='y'>{year}</div></section>")
    out.append("</body></html>")
    return "".join(out)


def render_vistaprint_images(year, title, months, people_by_id, faces, fmt="a4-double",
                             font_css=None):
    """{name: html} for each upload image: 00-cover and 01-January .. 12-December."""
    docs = {}
    head = ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><style>"
            + _css(fmt, font_css)
            + "html,body{margin:0;background:#fff;overflow:hidden}</style></head>"
            f"<body class='vp {fmt}'>")
    docs["00-cover"] = head + _cover(year, title, people_by_id, faces) + "</body></html>"
    for m in range(1, 13):
        docs[f"{m:02d}-{MONTHS[m-1]}"] = (
            head + f"<section class='page photo' data-m='{m}'>{_collage(months[m]['photos'])}"
            "</section></body></html>")
    return docs


def upload_image_size(fmt, dpi=300):
    """(css_width_px, css_height_px, device_scale) for a Vistaprint upload image."""
    _label, _zoom, (pw, ph) = FORMATS[fmt]
    w_mm, h_mm = pw + 2 * BLEED_MM, ph + 2 * BLEED_MM
    css_w, css_h = round(w_mm * 96 / 25.4), round(h_mm * 96 / 25.4)
    return css_w, css_h, dpi / 96

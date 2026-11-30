"""HTML rendering of the calendar (A4 portrait pages)."""

import calendar
import datetime as dt
import html

from .dates import MONTHS, birthday_in, join_and, ordinal

# One accent colour per month (seasonal), used for headings and birthday rings.
ACCENTS = [
    "#2f6db5",  # Jan  frost blue
    "#c2386b",  # Feb  valentine rose
    "#3f8f4e",  # Mar  spring green
    "#d9902b",  # Apr  daffodil
    "#8a5cc2",  # May  lilac
    "#e0562f",  # Jun  poppy
    "#0f8f9a",  # Jul  sea
    "#c9772a",  # Aug  harvest
    "#7a6a2b",  # Sep  olive
    "#b5481f",  # Oct  rust leaf
    "#5b4b8a",  # Nov  dusk
    "#b3242f",  # Dec  holly
]


FONT_IMPORT = ("@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display"
               "&family=Nunito+Sans:wght@400;600;800&display=swap');\n")

BASE_CSS = r"""
@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; background: #e9e6e1; }
body { font-family: 'Nunito Sans', 'Segoe UI', Helvetica, Arial, sans-serif; color: #1d1d1f;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.page { width: 210mm; height: 297mm; margin: 12mm auto; background: #fff; padding: 10mm 11mm 9mm;
        display: flex; flex-direction: column; overflow: hidden; position: relative;
        box-shadow: 0 6px 30px rgba(0,0,0,.18); break-after: page; page-break-after: always; }
@media print { html, body { background: #fff; } .page { margin: 0; box-shadow: none; } }

/* header */
.head { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 4mm; }
.head h1 { font-family: 'DM Serif Display', Georgia, serif; font-weight: 400; font-size: 34pt;
           line-height: 1; margin: 0; color: var(--accent); }
.head .yr { font-size: 15pt; font-weight: 800; letter-spacing: .02em; color: #9a958d; }

/* collage */
.collage { height: 132mm; display: grid; gap: 2mm; border-radius: 3mm; overflow: hidden; }
.collage img { width: 100%; height: 100%; object-fit: cover; display: block; min-height: 0; }
.c1 { grid-template: 1fr / 1fr; }
.c2 { grid-template: 1fr / 1fr 1fr; }
.c3 { grid-template: 1fr 1fr / 2fr 1fr; } .c3 img:first-child { grid-row: span 2; }
.c4 { grid-template: 1fr 1fr / 2fr 1fr 1fr; } .c4 img:first-child { grid-row: span 2; }
          .c4 img:nth-child(4) { grid-column: span 2; }
.c5 { grid-template: 1fr 1fr / 2fr 1fr 1fr; } .c5 img:first-child { grid-row: span 2; }
.c6 { grid-template: 1fr 1fr 1fr / 1fr 1fr 1fr; } .c6 img:first-child { grid-row: span 2; grid-column: span 2; }
.cN { grid-template-columns: repeat(4, 1fr); grid-auto-rows: 1fr; }
.cN img:first-child { grid-column: span 2; grid-row: span 2; }
.empty { background: repeating-linear-gradient(45deg,#f4f1ec,#f4f1ec 8px,#efebe5 8px,#efebe5 16px);
         display: grid; place-items: center; color: #a09a90; font-size: 11pt; }

.caption { margin: 3mm 0 3.5mm; font-size: 10.5pt; color: #4a4844; min-height: 5mm; }
.caption b { color: var(--accent); font-weight: 800; }

/* month grid */
.grid { flex: 1; display: grid; grid-template-columns: repeat(7, minmax(0,1fr));
        grid-template-rows: 6mm; grid-auto-rows: 1fr; border-top: 2px solid var(--accent); }
.dow { font-size: 8pt; font-weight: 800; text-transform: uppercase; color: #7b766e;
       display: flex; align-items: center; justify-content: center; }
.day { border-right: 1px solid #e4e0da; border-bottom: 1px solid #e4e0da; padding: 1.2mm 1.4mm;
       position: relative; min-height: 0; overflow: hidden; }
.day:nth-child(7n+7) { border-right: 0; }
.day .n { font-size: 10pt; font-weight: 800; color: #2a2926; line-height: 1; }
.day.we .n { color: #9a958d; }
.day.out { background: #faf9f7; }
.day.out .n { visibility: hidden; }
.day.bd { background: color-mix(in srgb, var(--accent) 8%, #fff); }
.faces { position: absolute; inset: 3.4mm 0.5mm 3.4mm; display: flex; justify-content: center;
         align-items: center; gap: 1mm; }
.faces img { height: 100%; aspect-ratio: 1; max-width: 100%; border-radius: 50%; object-fit: cover; flex: none;
             border: 0.7mm solid var(--accent); }
.faces.many img { height: 72%; }
/* shared-birthdays: 3+ people born the same day: an overlapping stack, then a +N disc */
.faces.crowd { gap: 0; }
.faces.crowd img, .faces .more { height: 64%; box-shadow: 0 0 0 .35mm #fff; }
.faces.crowd > * + * { margin-left: -2.4mm; }
.faces .more { aspect-ratio: 1; border-radius: 50%; flex: none; display: grid; place-items: center;
               background: var(--accent); color: #fff; font-size: 6.4pt; font-weight: 800; }
.who.small { font-size: 5.6pt; }
.day .n { position: relative; z-index: 1; }
.who { position: absolute; left: 1mm; right: 1mm; bottom: .8mm; text-align: center; font-size: 6.4pt;
       font-weight: 800; color: var(--accent); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* cover */
.cover { justify-content: center; align-items: center; text-align: center; --accent: #1d1d1f; }
.cover h1 { font-family: 'DM Serif Display', Georgia, serif; font-weight: 400; font-size: 46pt;
            line-height: 1.05; margin: 0 0 4mm; }
.cover .yr { font-size: 22pt; font-weight: 800; color: #9a958d; margin-bottom: 14mm; }
.ring { display: flex; flex-wrap: wrap; justify-content: center; gap: 5mm; max-width: 170mm; }
.ring figure { margin: 0; width: 30mm; }
.ring img { width: 30mm; height: 30mm; border-radius: 50%; object-fit: cover;
            border: 1mm solid var(--c); display: block; }
.ring figcaption { font-size: 9pt; font-weight: 800; margin-top: 1.5mm; }
.ring small { display: block; font-weight: 600; color: #7b766e; font-size: 8pt; }
"""


CSS = "\n" + FONT_IMPORT + BASE_CSS.lstrip("\n")


MAX_FACES = 3  # faces drawn in one day square; more become a "+N" disc


def birthday_caption(year, bds, show_ages):
    """'Happy birthday …' for a month, naming people who share a day together.

    bds is [(date, person)] sorted by date. Same-day people are grouped:
    "<b>Tom</b> and <b>Jess</b> turn 9 on the 14th".
    """
    if not bds:
        return ""
    esc = html.escape
    days = {}
    for d, p in bds:
        days.setdefault(d, []).append(p)

    def age_of(p):
        age = year - p["born"].year
        return age if show_ages and 0 < age < 130 else None

    groups = []
    for d, ppl in days.items():
        if any(age_of(p) is None for p in ppl):
            who = join_and([f"<b>{esc(p['name'])}</b>" for p in ppl])
        else:
            by_age = {}  # twins and triplets share one "turn N"
            for p in ppl:
                by_age.setdefault(age_of(p), []).append(f"<b>{esc(p['name'])}</b>")
            who = join_and([join_and(names) + (f" turn {a}" if len(names) > 1 else f" turns {a}")
                            for a, names in by_age.items()])
        groups.append(f"{who} on the {ordinal(d.day)}")
    # with several people on one day, "and" is taken: separate the days with semicolons
    sep = "; " if any(len(v) > 1 for v in days.values()) and len(groups) > 1 else None
    return "Happy birthday " + (sep.join(groups) if sep else join_and(groups))


def short_names(ppl):
    """First names, with a surname initial where first names clash ("Sam K." and "Sam L.")."""
    firsts = [p["name"].split()[0] if p["name"].split() else p["name"] for p in ppl]
    out = []
    for p, first in zip(ppl, firsts):
        parts = p["name"].split()
        if firsts.count(first) > 1 and len(parts) > 1:
            out.append(f"{first} {parts[-1][0]}.")
        else:
            out.append(first)
    return out


def day_cell_birthdays(ppl, faces):
    """Faces and names for one day square: (html, extra css classes for the faces block)."""
    esc = html.escape
    imgs = [f"<img src='{faces[p['id']]}' alt='' data-person='{p['id']}'>" for p in ppl if p["id"] in faces]
    inner = ""
    if imgs:
        if len(imgs) > MAX_FACES:
            imgs = imgs[:MAX_FACES - 1] + [f"<span class='more'>+{len(imgs) - MAX_FACES + 1}</span>"]
        kind = " crowd" if len(imgs) > 2 else " many" if len(imgs) > 1 else ""
        inner += f"<div class='faces{kind}'>{''.join(imgs)}</div>"
    names = short_names(ppl)
    if len(names) > MAX_FACES:
        label, small = f"{len(names)} birthdays", ""
    else:
        label = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " & " + names[-1]
        small = " small" if len(names) > 2 else ""
    title = f" title='{esc(', '.join(p['name'] for p in ppl))}'" if len(ppl) > 1 else ""
    inner += f"<div class='who{small}'{title}>{esc(label)}</div>"
    return inner


def render(year, title, months, people_by_id, faces, monday_first, show_ages, cover,
           font_css=None):
    """Render the whole calendar as one HTML document.

    font_css replaces the Google Fonts @import (e.g. with bundled @font-face rules).
    """
    css = "\n" + (font_css if font_css is not None else FONT_IMPORT) + BASE_CSS.lstrip("\n")
    esc = html.escape
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           "<meta name='viewport' content='width=device-width, initial-scale=1'>",
           f"<title>{esc(title)} {year}</title><style>{css}</style></head><body>"]

    if cover:
        figs = []
        everyone = sorted(people_by_id.values(), key=lambda p: (p["born"].month, p["born"].day))
        for p in everyone:
            if p["id"] not in faces:
                continue
            d = birthday_in(year, p["born"])
            figs.append(
                f"<figure style='--c:{ACCENTS[d.month-1]}'><img src='{faces[p['id']]}' alt='' data-person='{p['id']}'>"
                f"<figcaption>{esc(p['name'])}<small>{d.day} {MONTHS[d.month-1][:3]}</small>"
                f"</figcaption></figure>")
        out.append(f"<section class='page cover'><h1>{esc(title)}</h1>"
                   f"<div class='yr'>{year}</div><div class='ring'>{''.join(figs)}</div></section>")

    first_wd = 0 if monday_first else 6
    cal = calendar.Calendar(firstweekday=first_wd)
    dows = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    dows = dows[first_wd:] + dows[:first_wd]

    for m in range(1, 13):
        info = months[m]
        accent = ACCENTS[m - 1]
        photos = info["photos"]
        n = len(photos)
        cls = f"c{n}" if 1 <= n <= 6 else "cN"
        if n:
            collage = f"<div class='collage {cls}'>" + "".join(
                photo_img(p) for p in photos) + "</div>"
        else:
            collage = "<div class='collage empty'>No photos found for this month</div>"

        bds = info["birthdays"]  # list of (date, person)
        caption = birthday_caption(year, bds, show_ages)

        by_day = {}
        for d, p in bds:
            by_day.setdefault(d.day, []).append(p)

        cells = [f"<div class='dow'>{d}</div>" for d in dows]
        weeks = cal.monthdatescalendar(year, m)
        while len(weeks) < 6:  # keep every page the same height
            last = weeks[-1][-1]
            weeks.append([last + dt.timedelta(days=i + 1) for i in range(7)])
        for week in weeks:
            for d in week:
                if d.month != m:
                    cells.append("<div class='day out'><span class='n'>&nbsp;</span></div>")
                    continue
                classes = ["day"]
                if d.weekday() >= 5:
                    classes.append("we")
                inner = f"<span class='n'>{d.day}</span>"
                ppl = by_day.get(d.day, [])
                if ppl:
                    classes.append("bd")
                    inner += day_cell_birthdays(ppl, faces)
                cells.append(f"<div class='{' '.join(classes)}'>{inner}</div>")

        out.append(
            f"<section class='page' style='--accent:{accent}'>"
            f"<div class='head'><h1>{MONTHS[m-1]}</h1><span class='yr'>{year}</span></div>"
            f"{collage}<div class='caption'>{caption}</div>"
            f"<div class='grid'>{''.join(cells)}</div></section>")

    out.append("</body></html>")
    return "".join(out)


def crop_style(x=50.0, y=50.0, zoom=1.0):
    """Inline CSS that frames a collage photo on a focus point, optionally zoomed in.

    (x, y) is the focus point in percent of the photo; zoom >= 1 scales around it.
    The scaled photo is clipped back to its own cell with clip-path (the insets are
    in the image's own coordinates, before the scale), so it never spills into the
    neighbouring photos. Works in every browser and in Chromium's PDF output.
    """
    x, y, zoom = float(x), float(y), float(zoom)
    css = f"object-position:{x:g}% {y:g}%"
    if zoom > 1.0001:
        k = 1 - 1 / zoom
        css += (f";transform-origin:{x:g}% {y:g}%;transform:scale({zoom:g})"
                f";clip-path:inset({y * k:.3f}% {(100 - x) * k:.3f}% {(100 - y) * k:.3f}% {x * k:.3f}%)")
    return css


def photo_img(photo):
    """A collage <img>. photo is a src string, or (src, inline_css) for an adjusted photo."""
    src, style = (photo, "") if isinstance(photo, str) else photo
    return f"<img src='{src}' alt=''" + (f" style='{style}'" if style else "") + ">"

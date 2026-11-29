#!/usr/bin/env python3
"""
Immich Family Birthday Calendar
================================

Builds a printable 12-month family calendar straight from your Immich server:

  * Every named person in Immich who has a date of birth set gets their face
    (Immich's own face crop) printed on their birthday square.
  * Each month's big picture is a collage of photos of everyone who has a
    birthday that month (group shots of them together are preferred).
  * Months with no birthdays get a collage of your favourite photos instead.
  * Want to hand-pick a month? Make an Immich album called
    "Calendar 2027 - March" (any month) and its photos are used instead.

Output is one self-contained HTML file (all images embedded) that you open in a
browser and print / "Save as PDF" (A4 portrait). With --pdf it also writes the
PDF directly if Chrome/Chromium/Edge is installed.

Requirements: Python 3.8+ only (no extra packages).
Run it on any computer on the same network as your NAS (or on the NAS itself).

Quick start
-----------
  1. In Immich: Account Settings -> API Keys -> New API Key (read access to
     people, assets, albums is enough; "all" also works).
  2. In Immich: People -> click a person -> set their name and Date of birth.
  3. python3 immich_calendar.py --url http://192.168.1.20:2283 --key YOUR_KEY \
        --year 2027 --title "The Smith Family" --pdf

  The key can also come from the IMMICH_API_KEY environment variable and the
  URL from IMMICH_URL.
"""

import argparse
import base64
import calendar
import datetime as dt
import html
import http.client
import json
import os
import random
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

MONTHS = list(calendar.month_name)[1:]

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


# --------------------------------------------------------------------------- #
# Immich API client
# --------------------------------------------------------------------------- #
class Immich:
    def __init__(self, url, key, insecure=False, timeout=60):
        url = url.rstrip("/")
        if not url.endswith("/api"):
            url += "/api"
        self.base = url
        self.key = key
        self.timeout = timeout
        self.ctx = None
        if insecure:
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE

    def _req(self, method, path, body=None, params=None, raw=False):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None
        headers = {"x-api-key": self.key, "Accept": "*/*" if raw else "application/json"}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:
                payload = r.read()
                ctype = r.headers.get("Content-Type", "image/jpeg")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"Could not reach Immich at {self.base}: {e.reason}") from None
        except (OSError, http.client.HTTPException) as e:
            raise RuntimeError(f"{method} {path} failed: {e}") from None
        if raw:
            return payload, ctype.split(";")[0]
        return json.loads(payload or b"null")

    # -- people ------------------------------------------------------------ #
    def people(self, with_hidden=False):
        out, page = [], 1
        while True:
            res = self._req("GET", "/people", params={
                "page": page, "size": 500, "withHidden": str(with_hidden).lower()})
            out += res.get("people", [])
            if not res.get("hasNextPage"):
                break
            page += 1
        return out

    def face(self, person_id):
        return self._req("GET", f"/people/{person_id}/thumbnail", raw=True)

    # -- assets ------------------------------------------------------------ #
    def search(self, size=200, **filters):
        body = {"size": size, "page": 1, "type": "IMAGE", **filters}
        res = self._req("POST", "/search/metadata", body=body)
        return (res.get("assets") or {}).get("items", [])

    def random(self, size=20, **filters):
        body = {"size": size, "type": "IMAGE", **filters}
        try:
            res = self._req("POST", "/search/random", body=body)
        except RuntimeError:
            return []
        return res if isinstance(res, list) else (res.get("assets") or {}).get("items", [])

    def preview(self, asset_id):
        try:
            return self._req("GET", f"/assets/{asset_id}/thumbnail",
                             params={"size": "preview"}, raw=True)
        except RuntimeError:
            return self._req("GET", f"/assets/{asset_id}/thumbnail", raw=True)

    # -- albums ------------------------------------------------------------ #
    def albums(self):
        try:
            return self._req("GET", "/albums")
        except RuntimeError:
            return []

    def album_assets(self, album_id):
        res = self._req("GET", f"/albums/{album_id}")
        return [a for a in res.get("assets", []) if a.get("type", "IMAGE") == "IMAGE"]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def data_uri(blob_and_type):
    blob, ctype = blob_and_type
    if not ctype.startswith("image/"):
        ctype = "image/jpeg"
    return f"data:{ctype};base64,{base64.b64encode(blob).decode()}"


def parse_birth(value):
    if not value:
        return None
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def birthday_in(year, born):
    """Birthday date in a given year (29 Feb -> 28 Feb in non-leap years)."""
    if born.month == 2 and born.day == 29 and not calendar.isleap(year):
        return dt.date(year, 2, 28)
    return dt.date(year, born.month, born.day)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def find_album_for_month(albums, prefix, month_idx):
    if not prefix:
        return None
    month = MONTHS[month_idx - 1].lower()
    short = month[:3]
    p = prefix.lower().strip()
    for a in albums:
        name = (a.get("albumName") or "").lower().strip()
        if not name.startswith(p):
            continue
        rest = name[len(p):].strip(" -–:_")
        if rest in (month, short, str(month_idx), f"{month_idx:02d}"):
            return a
    return None


# --------------------------------------------------------------------------- #
# Photo selection
# --------------------------------------------------------------------------- #
def pick_month_photos(api, people, n, rng, favourites_first=True):
    """Choose up to n asset ids featuring the given people."""
    chosen, seen = [], set()

    def take(items, k):
        got = 0
        for a in items:
            if got >= k:
                break
            if a["id"] in seen:
                continue
            seen.add(a["id"])
            chosen.append(a["id"])
            got += 1
        return got

    def pool(person_ids):
        favs = api.search(personIds=person_ids, isFavorite=True) if favourites_first else []
        rest = api.search(personIds=person_ids)
        rng.shuffle(favs)
        rng.shuffle(rest)
        return favs + rest

    ids = [p["id"] for p in people]

    # 1) Group shots of everyone celebrating this month together.
    if len(ids) >= 2:
        group = pool(ids)
        take(group, max(1, n // 3))

    # 2) Then round-robin each person so everyone is featured.
    pools = {pid: pool([pid]) for pid in ids}
    progress = True
    while len(chosen) < n and progress:
        progress = False
        for pid in ids:
            if len(chosen) >= n:
                break
            if take(pools[pid], 1):
                progress = True
    return chosen


def pick_filler_photos(api, n, rng):
    items = api.random(size=n * 3, isFavorite=True) or api.random(size=n * 3)
    rng.shuffle(items)
    return [a["id"] for a in items[:n]]


# --------------------------------------------------------------------------- #
# HTML rendering
# --------------------------------------------------------------------------- #
CSS = r"""
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=Nunito+Sans:wght@400;600;800&display=swap');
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


def render(year, title, months, people_by_id, faces, monday_first, show_ages, cover):
    esc = html.escape
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           "<meta name='viewport' content='width=device-width, initial-scale=1'>",
           f"<title>{esc(title)} {year}</title><style>{CSS}</style></head><body>"]

    if cover:
        figs = []
        everyone = sorted(people_by_id.values(), key=lambda p: (p["born"].month, p["born"].day))
        for p in everyone:
            if p["id"] not in faces:
                continue
            d = birthday_in(year, p["born"])
            figs.append(
                f"<figure style='--c:{ACCENTS[d.month-1]}'><img src='{faces[p['id']]}' alt=''>"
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
                f"<img src='{src}' alt=''>" for src in photos) + "</div>"
        else:
            collage = "<div class='collage empty'>No photos found for this month</div>"

        bds = info["birthdays"]  # list of (date, person)
        if bds:
            bits = []
            for d, p in bds:
                age = year - p["born"].year
                extra = f" turns {age}" if show_ages and 0 < age < 130 else ""
                bits.append(f"<b>{esc(p['name'])}</b>{extra} on the {ordinal(d.day)}")
            caption = "Happy birthday " + join_and(bits)
        else:
            caption = ""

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
                    imgs = "".join(f"<img src='{faces[p['id']]}' alt=''>"
                                   for p in ppl if p["id"] in faces)
                    many = " many" if len(ppl) > 1 else ""
                    if imgs:
                        inner += f"<div class='faces{many}'>{imgs}</div>"
                    names = " & ".join(p["name"].split()[0] for p in ppl)
                    inner += f"<div class='who'>{esc(names)}</div>"
                cells.append(f"<div class='{' '.join(classes)}'>{inner}</div>")

        out.append(
            f"<section class='page' style='--accent:{accent}'>"
            f"<div class='head'><h1>{MONTHS[m-1]}</h1><span class='yr'>{year}</span></div>"
            f"{collage}<div class='caption'>{caption}</div>"
            f"<div class='grid'>{''.join(cells)}</div></section>")

    out.append("</body></html>")
    return "".join(out)


def ordinal(n):
    suf = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def join_and(items):
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def find_browser():
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "msedge", "microsoft-edge"):
        p = shutil.which(name)
        if p:
            return p
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if os.path.exists(p):
            return p
    return None


def to_pdf(html_path, pdf_path):
    browser = find_browser()
    if not browser:
        log("  ! No Chrome/Chromium/Edge found - open the HTML and use Print > Save as PDF.")
        return False
    with tempfile.TemporaryDirectory() as profile:
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-sandbox",
               f"--user-data-dir={profile}", "--no-pdf-header-footer",
               "--virtual-time-budget=15000",
               f"--print-to-pdf={os.path.abspath(pdf_path)}",
               "file://" + os.path.abspath(html_path)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    ok = os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0
    if not ok:
        log("  ! PDF export failed: " + (r.stderr or "")[-400:])
    return ok


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    next_year = dt.date.today().year + 1
    ap = argparse.ArgumentParser(description="Build a family birthday calendar from Immich.")
    ap.add_argument("--url", default=os.environ.get("IMMICH_URL"),
                    help="Immich address, e.g. http://192.168.1.20:2283 (or IMMICH_URL)")
    ap.add_argument("--key", default=os.environ.get("IMMICH_API_KEY"),
                    help="Immich API key (or IMMICH_API_KEY)")
    ap.add_argument("--year", type=int, default=next_year, help=f"calendar year (default {next_year})")
    ap.add_argument("--title", default="Our Family Calendar", help="cover title")
    ap.add_argument("--photos", type=int, default=6, help="photos per monthly collage (default 6)")
    ap.add_argument("--only", nargs="*", default=None,
                    help="only include these people (names as in Immich)")
    ap.add_argument("--exclude", nargs="*", default=[], help="leave these people out")
    ap.add_argument("--include-hidden", action="store_true", help="include people hidden in Immich")
    ap.add_argument("--album-prefix", default=None,
                    help='hand-picked photos: albums named "<prefix> - March" etc. '
                         '(default "Calendar <year>")')
    ap.add_argument("--no-favourites-first", action="store_true",
                    help="don't prefer photos marked as favourite")
    ap.add_argument("--sunday-first", action="store_true", help="weeks start on Sunday")
    ap.add_argument("--no-ages", action="store_true", help="don't print ages")
    ap.add_argument("--no-cover", action="store_true", help="skip the cover page")
    ap.add_argument("--seed", type=int, default=None,
                    help="change to reshuffle the photo choice (same seed = same calendar)")
    ap.add_argument("--out", default=None, help="output file (default family-calendar-<year>.html)")
    ap.add_argument("--pdf", action="store_true", help="also save a PDF (needs Chrome/Chromium/Edge)")
    ap.add_argument("--insecure", action="store_true",
                    help="accept a self-signed HTTPS certificate on your NAS")
    a = ap.parse_args()

    if not a.url or not a.key:
        ap.error("--url and --key are required (or set IMMICH_URL / IMMICH_API_KEY)")

    year = a.year
    rng = random.Random(a.seed if a.seed is not None else year)
    api = Immich(a.url, a.key, insecure=a.insecure)
    out = a.out or f"family-calendar-{year}.html"
    prefix = a.album_prefix if a.album_prefix is not None else f"Calendar {year}"

    log(f"Connecting to {api.base} ...")
    raw_people = api.people(with_hidden=a.include_hidden)
    only = {n.lower() for n in a.only} if a.only else None
    excl = {n.lower() for n in a.exclude}

    people, missing_dob = {}, []
    for p in raw_people:
        name = (p.get("name") or "").strip()
        if not name:
            continue
        if only is not None and name.lower() not in only:
            continue
        if name.lower() in excl:
            continue
        born = parse_birth(p.get("birthDate"))
        if not born:
            missing_dob.append(name)
            continue
        people[p["id"]] = {"id": p["id"], "name": name, "born": born}

    log(f"Found {len(people)} named people with a date of birth.")
    if missing_dob:
        log("  Named but no date of birth (skipped): " + ", ".join(sorted(missing_dob)))
    if not people:
        sys.exit("Nobody to put on the calendar. Set dates of birth in Immich > People.")

    log("Downloading face thumbnails ...")
    faces = {}
    for pid, p in people.items():
        try:
            faces[pid] = data_uri(api.face(pid))
        except RuntimeError as e:
            log(f"  ! no face for {p['name']}: {e}")

    albums = api.albums()
    months = {}
    for m in range(1, 13):
        bds = sorted(((birthday_in(year, p["born"]), p) for p in people.values()
                      if birthday_in(year, p["born"]).month == m), key=lambda x: x[0])
        celebrants = [p for _, p in bds]
        n = max(a.photos, min(len(celebrants), 12))

        album = find_album_for_month(albums, prefix, m)
        if album:
            assets = api.album_assets(album["id"])
            rng.shuffle(assets)
            ids = [x["id"] for x in assets[:n]]
            src = f'album "{album.get("albumName")}"'
        elif celebrants:
            ids = pick_month_photos(api, celebrants, n, rng, not a.no_favourites_first)
            src = "birthday people"
        else:
            ids = pick_filler_photos(api, a.photos, rng)
            src = "favourites (no birthdays)"

        photos = []
        for aid in ids:
            try:
                photos.append(data_uri(api.preview(aid)))
            except RuntimeError as e:
                log(f"  ! skipped photo {aid}: {e}")
        names = ", ".join(p["name"] for p in celebrants) or "-"
        log(f"  {MONTHS[m-1]:<9} {len(photos)} photos from {src}; birthdays: {names}")
        months[m] = {"birthdays": bds, "photos": photos}

    page = render(year, a.title, months, people, faces, not a.sunday_first,
                  not a.no_ages, not a.no_cover)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    log(f"\nSaved {out} ({os.path.getsize(out)/1e6:.1f} MB). "
        "Open it in a browser and print to A4 (margins: none, background graphics: on).")

    if a.pdf:
        pdf = os.path.splitext(out)[0] + ".pdf"
        if to_pdf(out, pdf):
            log(f"Saved {pdf}")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(f"Error: {e}")

#!/usr/bin/env python3
"""Capture the user-guide screenshots from a running calendar app.

    python tools/docs/screenshots.py --base http://localhost:8099 --year 2027

Uses headless Chrome/Chromium (light theme, 2x scale) and writes PNGs to
docs/images/. Run it against the demo Immich (tools/testdata/seed_immich.py)
after generating the calendar, so the pictures show the fictional test family.
Screens that need a click (swap picker, move & zoom editor) are captured by hand.
"""

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from immichcal.pdf import screenshot  # noqa: E402

# name -> (path, width, height) in CSS px
SHOTS = {
    "settings": ("/settings", 1280, 560),
    "people": ("/people?year={year}", 1280, 800),
    "calendar": ("/calendar/{year}", 1280, 1880),
    "review": ("/calendar/{year}/month/3", 1280, 960),
    "exports": ("/exports?year={year}", 1280, 1180),
    "page-a4": ("/calendars/{year}/page/3?bare=1", 794, 1123),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8099")
    ap.add_argument("--year", default="2027")
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "images"))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--scale", type=float, default=1.5)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for name, (path, w, h) in SHOTS.items():
        if a.only and name not in a.only:
            continue
        url = a.base.rstrip("/") + path.format(year=a.year)
        out = os.path.join(a.out, f"{name}.png")
        ok = screenshot(url, out, w, h, a.scale)
        print(("saved " if ok else "FAILED ") + os.path.relpath(out, ROOT))


if __name__ == "__main__":
    main()

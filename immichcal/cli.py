"""Command-line interface (same flags and output as the original script)."""

import argparse
import datetime as dt
import os
import random
import sys

from .builder import (Options, describe_source, fetch_faces, fetch_photos, load_people,
                      plan_month, render_calendar)
from .client import Immich
from .dates import MONTHS
from .pdf import to_pdf


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def parse_args(argv=None):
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
    a = ap.parse_args(argv)
    if not a.url or not a.key:
        ap.error("--url and --key are required (or set IMMICH_URL / IMMICH_API_KEY)")
    return a


def main(argv=None):
    a = parse_args(argv)
    opts = Options(year=a.year, title=a.title, photos=a.photos,
                   monday_first=not a.sunday_first, show_ages=not a.no_ages,
                   cover=not a.no_cover, favourites_first=not a.no_favourites_first,
                   album_prefix=a.album_prefix, include_hidden=a.include_hidden)
    year = opts.year
    rng = random.Random(a.seed if a.seed is not None else year)
    api = Immich(a.url, a.key, insecure=a.insecure)
    cache = None
    out = a.out or f"family-calendar-{year}.html"

    log(f"Connecting to {api.base} ...")
    only = {n.lower() for n in a.only} if a.only else None
    excl = {n.lower() for n in a.exclude}
    people, missing = load_people(api, a.include_hidden, only, excl)

    log(f"Found {len(people)} named people with a date of birth.")
    if missing:
        log("  Named but no date of birth (skipped): "
            + ", ".join(sorted(p["name"] for p in missing)))
    if not people:
        sys.exit("Nobody to put on the calendar. Set dates of birth in Immich > People.")

    log("Downloading face thumbnails ...")
    faces = fetch_faces(api, people, cache,
                        on_error=lambda p, e: log(f"  ! no face for {p['name']}: {e}"))

    albums = api.albums()
    photos_by_month = {}
    for m in range(1, 13):
        plan = plan_month(api, m, people, opts, albums, rng)
        got = fetch_photos(api, plan["photo_ids"], cache,
                           on_error=lambda aid, e: log(f"  ! skipped photo {aid}: {e}"))
        photos_by_month[m] = [uri for _, uri in got]
        names = ", ".join(people[pid]["name"] for pid in plan["celebrants"]) or "-"
        log(f"  {MONTHS[m-1]:<9} {len(got)} photos from {describe_source(plan)}; birthdays: {names}")

    page = render_calendar(opts, people, faces, photos_by_month)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    log(f"\nSaved {out} ({os.path.getsize(out)/1e6:.1f} MB). "
        "Open it in a browser and print to A4 (margins: none, background graphics: on).")

    if a.pdf:
        pdf = os.path.splitext(out)[0] + ".pdf"
        if to_pdf(out, pdf, log=log):
            log(f"Saved {pdf}")


def run():
    try:
        main()
    except RuntimeError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    run()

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

Requirements: Python 3.8+ only (no extra packages). The code lives in the
`immichcal` package next to this file; this script is the command-line entry.

Quick start
-----------
  1. In Immich: Account Settings -> API Keys -> New API Key (read access to
     people, assets, albums is enough; "all" also works).
  2. In Immich: People -> click a person -> set their name and Date of birth.
  3. python3 immich_calendar.py --url http://192.168.1.20:2283 --key YOUR_KEY \\
        --year 2027 --title "The Smith Family" --pdf

  The key can also come from the IMMICH_API_KEY environment variable and the
  URL from IMMICH_URL.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from immichcal.cli import main, run  # noqa: E402,F401

if __name__ == "__main__":
    run()

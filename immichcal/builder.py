"""Building blocks that turn Immich data into a rendered calendar.

The flow is:  load_people -> plan_month (x12, asset ids only)
              -> fetch_faces / fetch_photos (bytes, optionally cached) -> render.
Keeping the plan as asset ids lets the web UI reshuffle, swap and pin photos
without re-downloading everything.
"""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass

from .cache import ImageCache
from .dates import birthday_in, parse_birth
from .render import render
from .render_double import FORMATS, render_double
from .selection import (find_album_for_month, pick_album_photos, pick_filler_photos,
                        pick_month_photos)


@dataclass
class Options:
    year: int
    title: str = "Our Family Calendar"
    photos: int = 6
    monday_first: bool = True
    show_ages: bool = True
    cover: bool = True
    favourites_first: bool = True
    album_prefix: str | None = None  # None means "Calendar <year>"
    include_hidden: bool = False  # CLI only (--include-hidden); the web app never includes them
    format: str = "a4"  # "a4" (portrait, one page per month), "a4-double", "a3-double"

    @property
    def prefix(self):
        return self.album_prefix if self.album_prefix is not None else f"Calendar {self.year}"

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        fields = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in fields})


def data_uri(blob_and_type):
    blob, ctype = blob_and_type
    if not ctype.startswith("image/"):
        ctype = "image/jpeg"
    return f"data:{ctype};base64,{base64.b64encode(blob).decode()}"


# --------------------------------------------------------------------------- #
# People
# --------------------------------------------------------------------------- #
def load_people(api, include_hidden=False, only=None, exclude=()):
    """Return (people, missing_dob).

    people:      {id: {"id", "name", "born", "updated"}} for named people with a DOB.
    missing_dob: [{"id", "name"}] for named people without one.
    only/exclude are sets of lower-cased names (as the CLI's --only/--exclude).
    """
    people, missing = {}, []
    for p in api.people(with_hidden=include_hidden):
        name = (p.get("name") or "").strip()
        if not name:
            continue
        if only is not None and name.lower() not in only:
            continue
        if name.lower() in exclude:
            continue
        born = parse_birth(p.get("birthDate"))
        if not born:
            missing.append({"id": p["id"], "name": name})
            continue
        people[p["id"]] = {"id": p["id"], "name": name, "born": born,
                           "updated": p.get("updatedAt")}
    return people, missing


def month_birthdays(year, people, month):
    """Sorted [(date, person)] of birthdays falling in that month."""
    return sorted(((birthday_in(year, p["born"]), p) for p in people.values()
                   if birthday_in(year, p["born"]).month == month),
                  key=lambda x: (x[0], x[1]["name"].casefold(), x[1]["id"]))  # same day: by name


def photo_count(opts, celebrants):
    return max(opts.photos, min(len(celebrants), 12))


# --------------------------------------------------------------------------- #
# Planning (asset ids only)
# --------------------------------------------------------------------------- #
def plan_month(api, month, people, opts, albums, rng, pinned=()):
    """Choose a month's photos. Returns a dict describing the month."""
    bds = month_birthdays(opts.year, people, month)
    celebrants = [p for _, p in bds]
    n = photo_count(opts, celebrants)

    album = find_album_for_month(albums, opts.prefix, month)
    if album:
        assets = api.album_assets(album["id"])
        ids = pick_album_photos(assets, n, rng, pinned)
        source = "album"
    elif celebrants:
        ids = pick_month_photos(api, celebrants, n, rng, opts.favourites_first, pinned)
        source = "people"
    else:
        ids = pick_filler_photos(api, opts.photos, rng, pinned)
        source = "filler"
    return {
        "month": month,
        "source": source,
        "album": album.get("albumName") if album else None,
        "album_id": album["id"] if album else None,
        "celebrants": [p["id"] for p in celebrants],
        "photo_ids": ids,
    }


def describe_source(plan):
    if plan["source"] == "album":
        return f'album "{plan["album"]}"'
    if plan["source"] == "people":
        return "birthday people"
    return "favourites (no birthdays)"


# --------------------------------------------------------------------------- #
# Downloads
# --------------------------------------------------------------------------- #
def _get(api, cache, kind, key, fetch):
    if cache is None:
        return fetch()
    return cache.get(kind, key, fetch)


def fetch_face(api, person, cache: ImageCache | None = None):
    key = ImageCache.key(person["id"], person.get("updated"))
    return _get(api, cache, "faces", key, lambda: api.face(person["id"]))


def fetch_preview(api, asset_id, cache: ImageCache | None = None):
    return _get(api, cache, "previews", ImageCache.key(asset_id),
                lambda: api.preview(asset_id))


# Longest side (px) of photos embedded in print exports, per format. The
# portrait A4 layout keeps using Immich previews, exactly like the original.
PRINT_PX = {"a4-double": 3000, "a3-double": 4200}


def fetch_print_photo(api, asset_id, max_px, cache: ImageCache | None = None):
    """Full-size photo downscaled to max_px for printing (JPEG)."""
    def fetch():
        return downscale(api.fullsize(asset_id), max_px)
    return _get(api, cache, f"print{max_px}", ImageCache.key(asset_id), fetch)


def downscale(blob_and_type, max_px, quality=88):
    import io

    from PIL import Image, ImageOps
    blob, _ctype = blob_and_type
    img = Image.open(io.BytesIO(blob))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((max_px, max_px), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue(), "image/jpeg"


def fetch_faces(api, people, cache=None, on_error=None, on_progress=None):
    faces = {}
    total = len(people)
    for i, (pid, p) in enumerate(people.items(), 1):
        try:
            faces[pid] = data_uri(fetch_face(api, p, cache))
        except RuntimeError as e:
            if on_error:
                on_error(p, e)
            if _fatal(e):
                raise
        if on_progress:
            on_progress(i, total, p)
    return faces


def fetch_photos(api, ids, cache=None, on_error=None, on_progress=None):
    """Return [(asset_id, data_uri)] for the ids that could be downloaded."""
    out = []
    for i, aid in enumerate(ids, 1):
        try:
            out.append((aid, data_uri(fetch_preview(api, aid, cache))))
        except RuntimeError as e:
            if on_error:
                on_error(aid, e)
            if _fatal(e):
                raise
        if on_progress:
            on_progress(i, len(ids), aid)
    return out


def _fatal(e):
    from .client import AuthError, UnreachableError
    return isinstance(e, (AuthError, UnreachableError))


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def calendar_months(opts, people, photos_by_month):
    return {m: {"birthdays": month_birthdays(opts.year, people, m),
                "photos": photos_by_month.get(m, [])} for m in range(1, 13)}


def render_calendar(opts, people, faces, photos_by_month, font_css=None):
    """photos_by_month: {month: [data_uri, ...]}."""
    months = calendar_months(opts, people, photos_by_month)
    if opts.format in FORMATS:
        return render_double(opts.year, opts.title, months, people, faces, opts.monday_first,
                             opts.show_ages, opts.cover, fmt=opts.format, font_css=font_css)
    return render(opts.year, opts.title, months, people, faces, opts.monday_first,
                  opts.show_ages, opts.cover, font_css=font_css)

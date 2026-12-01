"""Application logic shared by the HTTP routes: generate, edit, preview, export."""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import threading
import time
from collections import defaultdict

from ..builder import (PRINT_PX, calendar_months, data_uri, downscale, fetch_faces,
                       fetch_photos, fetch_preview,
                       featured_people, filler_months, load_people, month_birthdays, photo_count, plan_month,
                       render_calendar, FILLERS)
from ..cache import ImageCache
from ..client import AuthError, Immich, UnreachableError
from ..dates import MONTHS, parse_birth
from ..pdf import to_pdf
from ..render import crop_style
from ..render_double import BLEED_MM, FORMATS, render_double, render_vistaprint_images
from ..selection import find_album_for_month
from .ai import AIMixin
from .config import Paths, SettingsStore
from .jobs import JobManager
from .state import CalendarStore, GroupStore

MAX_ZOOM = 3.0
POOL_TTL = 600  # seconds to reuse a month's cycling pool before asking Immich again
UUID_RE = re.compile(r"^[0-9a-fA-F-]{32,36}$")
EXPORT_RE = re.compile(
    r"^family-calendar-(\d{4})-(?:((?:vistaprint-|youloveprint-|doxzoo-)?a[34]-double)-)?"
    r"\d{8}-\d{6}\.(html|pdf|zip)$")
PRINTERS = {"youloveprint": "YouLovePrint", "doxzoo": "Doxzoo"}


def _export_sort(name):
    """Newest first: sort on the timestamp, then the name."""
    return (name[-19:-4] if name.endswith((".pdf", ".zip")) else name[-20:-5], name)


class NotConfigured(ValueError):
    pass


class Busy(RuntimeError):
    pass


class NotFound(KeyError):
    pass


def check_id(value, what="id"):
    if not UUID_RE.match(value or ""):
        raise NotFound(f"Invalid {what}")
    return value


def check_year(year):
    year = int(year)
    if not 1900 <= year <= 2200:
        raise ValueError("Year must be between 1900 and 2200")
    return year


def check_month(month):
    month = int(month)
    if not 1 <= month <= 12:
        raise NotFound("Month must be 1-12")
    return month


def keep_pin_positions(old_ids, pinned, new_ids):
    """Merge a fresh selection into the old one so pinned photos keep their slot."""
    pinned = set(pinned)
    fill = iter([x for x in new_ids if x not in pinned])
    out = []
    for old in old_ids:
        if old in pinned:
            out.append(old)
        else:
            nxt = next(fill, None)
            if nxt is not None:
                out.append(nxt)
    out += list(fill)
    target = max(len(new_ids), len([x for x in out if x in pinned]))
    return out[:target]


class Service(AIMixin):
    def __init__(self, paths: Paths, environ=None, font_css=None, preview_font_css=None,
                 timeout=30):
        self.paths = paths
        paths.ensure()
        self.settings = SettingsStore(paths, environ)
        self.groups = GroupStore(paths)
        self.calendars = CalendarStore(paths)
        self.jobs = JobManager()
        self.cache = ImageCache(paths.cache)
        self.font_css = font_css                  # used in exports (embedded)
        self.preview_font_css = preview_font_css  # used in previews (URLs)
        self.timeout = timeout
        self._locks = defaultdict(threading.RLock)
        self._pools = {}  # year -> {month key: (time, {pool name: [asset ids]})} for cycling

    # ------------------------------------------------------------------ immich
    def api(self, url=None, key=None, insecure=None):
        s = self.settings.effective()
        url = (url or "").strip() or s["immich_url"]
        key = key if key and "•" not in key else s["api_key"]
        insecure = s["insecure"] if insecure is None else insecure
        if not url or not key:
            raise NotConfigured("Set your Immich URL and API key in Settings first.")
        return Immich(url, key, insecure=insecure, timeout=self.timeout)

    def test_connection(self, url=None, key=None, insecure=None):
        api = self.api(url, key, insecure)
        user = api.check()
        people = [p for p in api.people() if (p.get("name") or "").strip()]
        return {"ok": True, "user": user.get("name") or user.get("email"),
                "named_people": len(people), "server": api.web_base}

    # ------------------------------------------------------------------ people
    def people_overview(self, year):
        year = check_year(year)
        st = self.calendars.load(year)
        opts = self.calendars.options(st)
        api = self.api()
        groups = self.groups.load()
        excluded = set(st["excluded"])
        dismissed = set(groups["dismissed"])
        out = []
        for p in api.people():  # people hidden in Immich never appear in the web app
            name = (p.get("name") or "").strip()
            if not name:
                continue
            born = parse_birth(p.get("birthDate"))
            out.append({
                "id": p["id"], "name": name,
                "birth_date": born.isoformat() if born else None,
                "missing_dob": born is None,
                "dismissed": born is None and p["id"] in dismissed,
                "groups": groups["members"].get(p["id"], []),
                "selected": born is not None and p["id"] not in excluded,
                "immich_link": f"{api.web_base}/people/{p['id']}",
                "face_url": f"/img/face/{p['id']}?v={p.get('updatedAt') or ''}",
            })
        out.sort(key=lambda x: x["name"].lower())
        return {"year": year, "people": out, "groups": groups["groups"]}

    def set_selection(self, year, include=(), exclude=(), group_id=None, selected=None):
        """Tick/untick people. With group_id, applies `selected` to every member."""
        year = check_year(year)
        with self._lock(year):
            st = self.calendars.load(year)
            ex = set(st["excluded"])
            if group_id is not None:
                members = self.groups.members_of(group_id)
                (ex.difference_update if selected else ex.update)(members)
            ex.difference_update(include)
            ex.update(exclude)
            st["excluded"] = sorted(ex)
            self.calendars.save(st)
            return st["excluded"]

    # ------------------------------------------------------------------ options
    def update_options(self, year, values):
        year = check_year(year)
        with self._lock(year):
            st = self.calendars.load(year)
            o = dict(st["options"])
            if "title" in values:
                t = str(values["title"] or "").strip()
                if not t or len(t) > 120:
                    raise ValueError("Title must be 1-120 characters")
                o["title"] = t
            if "photos" in values:
                n = int(values["photos"])
                if not 1 <= n <= 12:
                    raise ValueError("Photos per month must be 1-12")
                o["photos"] = n
            if "format" in values:
                if values["format"] not in ("a4", *FORMATS):
                    raise ValueError("Format must be a4, a4-double or a3-double")
                o["format"] = values["format"]
            for b in ("monday_first", "show_ages", "cover", "favourites_first", "ai_enabled"):
                if b in values:
                    o[b] = bool(values[b])
            if "album_prefix" in values:
                v = values["album_prefix"]
                o["album_prefix"] = None if v is None or not str(v).strip() else str(v).strip()
            if "filler_album" in values:
                v = str(values["filler_album"] or "").strip()
                o["filler_album"] = check_id(v, "album id") if v else None
            if "filler" in values:
                if values["filler"] not in FILLERS:
                    raise ValueError("Months without birthdays must use people, favourites or album")
                o["filler"] = values["filler"]
            if o.get("filler") == "album" and not o.get("filler_album"):
                raise ValueError("Pick the album to use for months without birthdays.")
            o["year"] = year
            if o != st["options"]:
                st["finalized_at"] = None
                if o.get("format", "a4") != st["options"].get("format", "a4"):
                    for ms in st["months"].values():
                        ms["approved"] = False
            st["options"] = o
            self.calendars.save(st)
            return o

    # ------------------------------------------------------------------ generate
    def start_generate(self, year, fresh=False):
        year = check_year(year)
        self.api()  # fail fast if not configured
        return self.jobs.submit("generate", year, lambda job: self._generate(job, year, fresh))

    @staticmethod
    def _rng(year, month, ms):
        return random.Random(f"{year}:{month}:{ms.get('shuffle', 0)}")

    @staticmethod
    def _month_key(opts, people, albums, m, featured=None):
        celebrants = [p["id"] for _, p in month_birthdays(opts.year, people, m)]
        album = find_album_for_month(albums, opts.prefix, m)
        key = {"celebrants": celebrants, "n": photo_count(opts, celebrants),
               "photos": opts.photos, "favourites_first": opts.favourites_first,
               "album": album["id"] if album else None}
        if not celebrants and not album and opts.filler != "favourites":
            # Only filler months depend on these; leaving them out otherwise keeps older
            # calendars' months from being re-chosen.
            key["filler"] = opts.filler
            key["filler_album"] = opts.filler_album if opts.filler == "album" else None
            key["featured"] = (featured or {}).get(m, [])
        return key

    def _generate(self, job, year, fresh):
        with self._lock(year):
            api = self.api()
            st = self.calendars.load(year)
            opts = self.calendars.options(st)
            job.update("Loading people from Immich…")
            people, missing = load_people(api)
            excluded = set(st["excluded"])
            people = {k: v for k, v in people.items() if k not in excluded}
            if not people:
                raise ValueError("Nobody to put on the calendar. Tick people who have a date "
                                 "of birth on the People page.")
            fetch_faces(api, people, self.cache,
                        on_progress=lambda i, n, p: job.update(f"Downloading faces… {i}/{n}", i, n))
            job.update("Loading albums…", 0, 0)
            albums = api.albums()
            featured = featured_people(opts, people, albums)
            fillers = filler_months(opts, people, albums)
            # Birthday and album months first, so months without birthdays can avoid their photos.
            for m in [m for m in range(1, 13) if m not in fillers] + fillers:
                name = MONTHS[m - 1]
                ms = st["months"].get(str(m)) or {"shuffle": 0, "pinned": []}
                key = self._month_key(opts, people, albums, m, featured)
                if fresh:
                    ms["shuffle"] = ms.get("shuffle", 0) + 1
                others = self._used_elsewhere(st, m) if m in fillers else set()
                repeats = others & (set(ms.get("photo_ids") or []) - set(ms.get("pinned", [])))
                if fresh or ms.get("key") != key or not ms.get("photo_ids") or repeats:
                    job.update(f"Choosing {name} photos…", 0, 0)
                    self._replan(api, ms, m, people, opts, albums, year, exclude=others)
                    ms["key"] = key
                    ms["approved"] = False
                ids = ms["photo_ids"]
                got = fetch_photos(api, ids, self.cache, on_progress=lambda i, n, _a, name=name:
                                   job.update(f"Downloading {name} photos… {i}/{n}", i, n))
                ok = {a for a, _ in got}
                ms["photo_ids"] = [a for a in ids if a in ok]
                ms["pinned"] = [a for a in ms.get("pinned", []) if a in ok]
                st["months"][str(m)] = ms
            st["people"] = self.calendars.snapshot_people(people)
            st["missing"] = missing
            st["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            st["finalized_at"] = None
            self._pools.pop(year, None)
            self.calendars.save(st)
            return {"year": year, "people": len(people), "missing_dob": len(missing),
                    "photos": sum(len(st["months"][str(m)]["photo_ids"]) for m in range(1, 13))}

    @staticmethod
    def _used_elsewhere(st, month):
        """Photo ids the other months use."""
        return {a for k, ms in st["months"].items() if k != str(month)
                for a in ms.get("photo_ids") or []}

    def _replan(self, api, ms, m, people, opts, albums, year, exclude=()):
        pinned = ms.get("pinned", [])
        plan = plan_month(api, m, people, opts, albums, self._rng(year, m, ms), pinned=pinned,
                          exclude=exclude)
        old = ms.get("photo_ids") or []
        ids = keep_pin_positions(old, pinned, plan["photo_ids"]) if old else plan["photo_ids"]
        ms.update({k: plan[k] for k in ("source", "album", "album_id", "celebrants", "featured")})
        ms["photo_ids"] = ids

    # ------------------------------------------------------------------ month edits
    def _generated(self, year):
        st = self.calendars.load(year)
        if not st.get("generated_at"):
            raise ValueError("Generate the calendar first.")
        return st

    def _not_busy(self, year):
        if self.jobs.active_for(year):
            raise Busy("A job is running for this calendar; try again when it finishes.")

    def reshuffle(self, year, month):
        year, month = check_year(year), check_month(month)
        self._not_busy(year)
        with self._lock(year):
            st = self._generated(year)
            api = self.api()
            opts = self.calendars.options(st)
            people = self.calendars.people_from_snapshot(st)
            ms = st["months"][str(month)]
            ms["shuffle"] = ms.get("shuffle", 0) + 1
            self._replan(api, ms, month, people, opts, api.albums(), year,
                         exclude=self._used_elsewhere(st, month))
            got = fetch_photos(api, ms["photo_ids"], self.cache)
            ok = {a for a, _ in got}
            ms["photo_ids"] = [a for a in ms["photo_ids"] if a in ok]
            self._changed(st, ms)
            self.calendars.save(st)
            return self.month_view(year, month, st)

    def candidates(self, year, month, person_id=None, limit=60):
        """Photos that could replace one in this month (same birthday person / album / favourites)."""
        year, month = check_year(year), check_month(month)
        st = self._generated(year)
        ms = st["months"][str(month)]
        api = self.api()
        current = set(ms["photo_ids"])
        people = [{"id": pid, "name": st["people"][pid]["name"]}
                  for pid in self._month_people(ms) if pid in st["people"]]
        if ms["source"] in ("people", "featured"):
            pid = person_id or (people[0]["id"] if people else None)
            if pid not in {p["id"] for p in people}:
                raise NotFound("That person is not in this month")
            favs = api.search(size=limit, personIds=[pid], isFavorite=True)
            seen = {a["id"] for a in favs}
            items = favs + [a for a in api.search(size=limit, personIds=[pid])
                            if a["id"] not in seen]
        elif ms["source"] == "album":
            pid = None
            items = api.album_assets(ms["album_id"])
        else:
            pid = None
            items = api.random(size=limit, isFavorite=True) or api.random(size=limit)
        items = sorted(items, key=lambda a: not a.get("isFavorite"))  # favourites first, stable
        cands =[{"id": a["id"], "thumb_url": f"/img/thumb/{a['id']}",
                  "favourite": bool(a.get("isFavorite"))}
                 for a in items if a["id"] not in current][:limit]
        return {"month": month, "source": ms["source"], "people": people,
                "person_id": pid, "candidates": cands}

    def swap(self, year, month, index, asset_id):
        year, month = check_year(year), check_month(month)
        check_id(asset_id, "asset id")
        self._not_busy(year)
        with self._lock(year):
            st = self._generated(year)
            ms = st["months"][str(month)]
            ids = ms["photo_ids"]
            if not 0 <= int(index) < len(ids):
                raise NotFound("No photo at that position")
            if asset_id in ids:
                raise ValueError("That photo is already in this month")
            fetch_preview(self.api(), asset_id, self.cache)  # validates + caches it
            old = ids[int(index)]
            ids[int(index)] = asset_id
            # A hand-picked photo is pinned so reshuffles keep it.
            ms["pinned"] = [a for a in ms.get("pinned", []) if a != old] + [asset_id]
            self._changed(st, ms)
            self.calendars.save(st)
            return self.month_view(year, month, st)

    def pin(self, year, month, asset_id, pinned=True):
        year, month = check_year(year), check_month(month)
        self._not_busy(year)
        with self._lock(year):
            st = self._generated(year)
            ms = st["months"][str(month)]
            if asset_id not in ms["photo_ids"]:
                raise NotFound("That photo is not in this month")
            pins = [a for a in ms.get("pinned", []) if a != asset_id]
            if pinned:
                pins.append(asset_id)
            ms["pinned"] = pins
            self.calendars.save(st)
            return self.month_view(year, month, st)

    # ------------------------------------------------------------------ framing
    @staticmethod
    def _styled(ms, pairs):
        """[(asset_id, src)] -> [src or (src, css)] with each photo's saved framing applied."""
        crops = ms.get("crops", {})
        out = []
        for a, src in pairs:
            c = crops.get(a)
            out.append((src, crop_style(c["x"], c["y"], c["zoom"])) if c else src)
        return out

    def set_crop(self, year, month, asset_id, x=50.0, y=50.0, zoom=1.0):
        """Save how a photo is framed: focus point (x, y in %) and zoom (1-3)."""
        year, month = check_year(year), check_month(month)
        x, y, zoom = float(x), float(y), float(zoom)
        if not (0 <= x <= 100 and 0 <= y <= 100):
            raise ValueError("The focus point must be between 0 and 100%")
        if not 1 <= zoom <= MAX_ZOOM:
            raise ValueError(f"Zoom must be between 1 and {MAX_ZOOM:g}")
        self._not_busy(year)
        with self._lock(year):
            st = self._generated(year)
            ms = st["months"][str(month)]
            if asset_id not in ms["photo_ids"]:
                raise NotFound("That photo is not in this month")
            crops = ms.setdefault("crops", {})
            if abs(x - 50) < 0.05 and abs(y - 50) < 0.05 and zoom < 1.0001:
                crops.pop(asset_id, None)  # back to the default framing
            else:
                crops[asset_id] = {"x": round(x, 2), "y": round(y, 2), "zoom": round(zoom, 3)}
                if asset_id not in ms.get("pinned", []):  # a photo you framed is one you want
                    ms["pinned"] = ms.get("pinned", []) + [asset_id]
            self._changed(st, ms)
            self.calendars.save(st)
            return self.month_view(year, month, st)

    # ------------------------------------------------------------------ review
    @staticmethod
    def _changed(st, ms):
        """A month's look changed: it needs approving again, and the calendar re-finalising."""
        ms["approved"] = False
        st["finalized_at"] = None

    @staticmethod
    def _month_people(ms):
        """Whose photos a month shows: its birthday people, or the people it features."""
        if ms["source"] == "featured":
            return ms.get("featured") or []
        return ms.get("celebrants", [])

    def _cycle_pool(self, year, month, ms, current):
        """Stable, ordered asset ids to cycle through for one photo slot."""
        key = (month, ms["source"], tuple(self._month_people(ms)), ms.get("album_id"))
        cached = self._pools.get(year, {}).get(key)
        if cached and time.time() - cached[0] < POOL_TTL:
            pools = cached[1]
        else:
            api = self.api()
            pools = {}
            if ms["source"] in ("people", "featured"):
                for pid in self._month_people(ms):
                    favs = api.search(size=250, personIds=[pid], isFavorite=True)
                    rest = api.search(size=250, personIds=[pid])
                    seen, ids = set(), []
                    for a in favs + rest:
                        if a["id"] not in seen:
                            seen.add(a["id"])
                            ids.append(a["id"])
                    pools[pid] = ids
            elif ms["source"] == "album":
                pools["album"] = [a["id"] for a in api.album_assets(ms["album_id"])]
            else:
                favs = api.search(size=250, isFavorite=True)
                pools["favourites"] = [a["id"] for a in favs]
            self._pools.setdefault(year, {})[key] = (time.time(), pools)
        # The slot keeps following the person whose photos it shows.
        for ids in pools.values():
            if current in ids:
                return ids
        merged, seen = [], set()
        for ids in pools.values():
            for a in ids:
                if a not in seen:
                    seen.add(a)
                    merged.append(a)
        return merged

    def cycle(self, year, month, index):
        """Replace one photo with the next one from the same pool (same person / album / favourites)."""
        year, month = check_year(year), check_month(month)
        self._not_busy(year)
        with self._lock(year):
            st = self._generated(year)
            ms = st["months"][str(month)]
            ids = ms["photo_ids"]
            index = int(index)
            if not 0 <= index < len(ids):
                raise NotFound("No photo at that position")
            current = ids[index]
            pool = self._cycle_pool(year, month, ms, current)
            start = pool.index(current) + 1 if current in pool else 0
            used = set(ids)
            api = self.api()
            for k in range(len(pool)):
                cand = pool[(start + k) % len(pool)]
                if cand in used:
                    continue
                try:
                    fetch_preview(api, cand, self.cache)
                except (AuthError, UnreachableError):
                    raise
                except RuntimeError:
                    continue  # unreadable photo: skip to the next one
                ids[index] = cand
                ms["pinned"] = [a for a in ms.get("pinned", []) if a != current] + [cand]
                self._changed(st, ms)
                self.calendars.save(st)
                return self.month_view(year, month, st)
            raise ValueError("There are no other photos to cycle to for this month.")

    def approve(self, year, month, approved=True):
        year, month = check_year(year), check_month(month)
        with self._lock(year):
            st = self._generated(year)
            st["months"][str(month)]["approved"] = bool(approved)
            if not approved:
                st["finalized_at"] = None
            self.calendars.save(st)
            return self.review_state(st)

    def finalize(self, year, finalized=True):
        year = check_year(year)
        self._not_busy(year)
        with self._lock(year):
            st = self._generated(year)
            if finalized:
                todo = [MONTHS[m - 1] for m in range(1, 13)
                        if not st["months"][str(m)].get("approved")]
                if todo:
                    raise ValueError("Approve every month before finalising. Still to check: "
                                     + ", ".join(todo) + ".")
                st["finalized_at"] = dt.datetime.now().isoformat(timespec="seconds")
            else:
                st["finalized_at"] = None
            self.calendars.save(st)
            return self.review_state(st)

    @staticmethod
    def review_state(st):
        approved = [m for m in range(1, 13) if st["months"].get(str(m), {}).get("approved")]
        return {"approved": approved, "approved_count": len(approved),
                "finalized_at": st.get("finalized_at")}

    def _finalized(self, year):
        st = self._generated(year)
        if not st.get("finalized_at"):
            raise ValueError("Review and finalise the calendar preview before exporting.")
        return st

    # ------------------------------------------------------------------ views
    def month_view(self, year, month, st=None):
        st = st or self._generated(year)
        ms = st["months"][str(month)]
        people = self.calendars.people_from_snapshot(st)
        opts = self.calendars.options(st)
        pins = set(ms.get("pinned", []))
        crops = ms.get("crops", {})
        chosen = self.chosen_variants(st)
        return {
            "month": month, "name": MONTHS[month - 1], "source": ms["source"],
            "album": ms.get("album"), "approved": bool(ms.get("approved")),
            "featured": [{"id": pid, "name": st["people"][pid]["name"]}
                         for pid in ms.get("featured") or [] if pid in st.get("people", {})]
            if ms["source"] == "featured" else [],
            "photos": [{"id": a, "index": i,
                        "url": f"/img/ai/{year}/{chosen[a]}" if a in chosen else f"/img/preview/{a}",
                        "thumb_url": (f"/img/ai/{year}/{chosen[a]}?size=thumb" if a in chosen
                                      else f"/img/thumb/{a}"),
                        "pinned": a in pins, "crop": crops.get(a), "ai": chosen.get(a)}
                       for i, a in enumerate(ms["photo_ids"])],
            "birthdays": [{"id": p["id"], "name": p["name"], "date": d.isoformat()}
                          for d, p in month_birthdays(opts.year, people, month)],
        }

    def albums(self):
        """Immich albums for the 'months without birthdays' picker, biggest first."""
        out = [{"id": a["id"], "name": a.get("albumName") or "(untitled)",
                "count": a.get("assetCount", 0)} for a in self.api().albums()]
        return sorted(out, key=lambda a: (-a["count"], a["name"].casefold()))

    def _missing(self, st):
        """People left out for having no date of birth, minus the ones the user hid."""
        dismissed = self.groups.dismissed()
        return [m for m in st.get("missing", []) if m["id"] not in dismissed]

    def summary(self, year):
        year = check_year(year)
        st = self.calendars.load(year)
        job = self.jobs.active_for(year)
        months = ([self.month_view(year, m, st) for m in range(1, 13)]
                  if st.get("generated_at") else [])
        return {"year": year, "options": st["options"], "generated_at": st.get("generated_at"),
                "excluded": st["excluded"], "missing": self._missing(st),
                "months": months, "job": job.to_dict() if job else None,
                **self.review_state(st)}

    # ------------------------------------------------------------------ rendering
    def _embedded_images(self, st, people, print_px=None, job=None):
        """Faces and photos as data URIs. print_px: use full-size photos scaled to that size."""
        api = self._api_or_none()
        chosen = self.chosen_variants(st)
        faces = {}
        for pid, p in people.items():
            blob = self._cached_or_fetch("faces", ImageCache.key(pid, p.get("updated")),
                                         api and (lambda pid=pid: api.face(pid)))
            if blob:
                faces[pid] = data_uri(blob)
        photos = {}
        for m in range(1, 13):
            photos[m] = []
            ids = st["months"][str(m)]["photo_ids"]
            for i, a in enumerate(ids, 1):
                if job:
                    job.update(f"Preparing {MONTHS[m-1]} photos… {i}/{len(ids)}", i, len(ids))
                if a in chosen:
                    photos[m].append((a, data_uri(self.ai_variant_image(
                        st["year"], chosen[a], print_px or 1440))))
                    continue
                if print_px:
                    blob = self._cached_or_fetch(
                        f"print{print_px}", ImageCache.key(a),
                        api and (lambda a=a: downscale(api.fullsize(a), print_px)))
                else:
                    blob = None
                blob = blob or self._cached_or_fetch("previews", ImageCache.key(a),
                                                     api and (lambda a=a: api.preview(a)))
                if blob:
                    photos[m].append((a, data_uri(blob)))
            photos[m] = self._styled(st["months"][str(m)], photos[m])
        return faces, photos

    def _render(self, st, embed, job=None):
        opts = self.calendars.options(st)
        people = self.calendars.people_from_snapshot(st)
        if embed:
            faces, photos = self._embedded_images(st, people, PRINT_PX.get(opts.format), job)
        else:
            faces = {pid: f"/img/face/{pid}?v={p.get('updated') or ''}" for pid, p in people.items()}
            chosen = self.chosen_variants(st)
            photos = {m: self._styled(st["months"][str(m)],
                                      [(a, f"/img/ai/{st['year']}/{chosen[a]}" if a in chosen
                                        else f"/img/preview/{a}") for a in st["months"][str(m)]["photo_ids"]])
                      for m in range(1, 13)}
        return render_calendar(opts, people, faces, photos,
                               font_css=self.font_css if embed else self.preview_font_css)

    def _api_or_none(self):
        try:
            return self.api()
        except NotConfigured:
            return None

    def _cached_or_fetch(self, kind, key, fetch):
        hit = self.cache.lookup(kind, key)
        if hit or not fetch:
            return hit
        try:
            return self.cache.get(kind, key, fetch)
        except RuntimeError:
            return None

    def preview_html(self, year):
        return self._render(self._generated(check_year(year)), embed=False)

    def page_html(self, year, page, bare=False):
        """One preview page: 0 = cover (when on), then one per month.

        For the double formats a "page" is the whole month as it hangs: the photo
        page above the days page. bare=True drops the grey background, margin and
        shadow so the page fills its frame exactly (thumbnails in the web UI).
        """
        doc = self.preview_html(year)
        head, *sections = doc.split("<section")
        groups, keys = [], {}
        for i, sec in enumerate(sections):
            m = re.match(r"[^>]*data-m='(\d+)'", sec)
            key = m.group(1) if m else f"#{i}"
            if key not in keys:
                keys[key] = len(groups)
                groups.append([])
            groups[keys[key]].append("<section" + sec.replace("</body></html>", ""))
        if not 0 <= page < len(groups):
            raise NotFound("No such page")
        if bare:
            head = head.replace("</head>", "<style>html,body{background:#fff;overflow:hidden}"
                                ".page{margin:0!important;box-shadow:none!important;zoom:1!important}"
                                "</style></head>")
        return head + "".join(groups[page]) + "</body></html>"

    def page_count(self, year):
        st = self._generated(check_year(year))
        return 12 + (1 if st["options"].get("cover", True) else 0)

    # ------------------------------------------------------------------ images
    def image(self, kind, ident, version=None):
        check_id(ident)
        if kind == "face":
            key, fetch = ImageCache.key(ident, version), lambda api: api.face(ident)
            folder = "faces"
        elif kind == "preview":
            key, fetch, folder = ImageCache.key(ident), lambda api: api.preview(ident), "previews"
        elif kind == "thumb":
            key, fetch, folder = ImageCache.key(ident), lambda api: api.thumbnail(ident), "thumbs"
        else:
            raise NotFound(kind)
        hit = self.cache.lookup(folder, key)
        if hit:
            return hit
        api = self.api()
        return self.cache.get(folder, key, lambda: fetch(api))

    # ------------------------------------------------------------------ export
    def start_export(self, year, pdf=True, printer=None, fmt=None):
        year = check_year(year)
        st = self._finalized(year)
        if printer is None:
            return self.jobs.submit("export", year, lambda job: self._export(job, year, pdf))
        if printer not in PRINTERS:
            raise ValueError("Printer must be youloveprint or doxzoo")
        fmt = fmt or st["options"].get("format")
        if fmt not in FORMATS:
            raise ValueError("Print services need an A4 Double or A3 Double layout")
        return self.jobs.submit("export", year,
                                lambda job: self._export_printer(job, year, printer, fmt))

    def _export_printer(self, job, year, printer, fmt):
        """Print-ready PDF for a UK print service: 3 mm bleed, pages in reading order."""
        import tempfile
        with self._lock(year):
            st = self._finalized(year)
            opts = self.calendars.options(st)
            people = self.calendars.people_from_snapshot(st)
            faces, photos = self._embedded_images(st, people, PRINT_PX[fmt], job)
            doc = render_double(year, opts.title, calendar_months(opts, people, photos), people,
                                faces, opts.monday_first, opts.show_ages, opts.cover, fmt=fmt,
                                font_css=self.font_css, bleed=BLEED_MM)
            path = self._stamp(year, f"{printer}-{fmt}") + ".pdf"
            job.update(f"Printing the {PRINTERS[printer]} PDF with Chromium…", 0, 0)
            with tempfile.TemporaryDirectory() as work:
                html_path = os.path.join(work, "calendar.html")
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(doc)
                errors = []
                if not to_pdf(html_path, path, log=errors.append):
                    raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
            return {"files": [os.path.basename(path)]}

    def _stamp(self, year, kind=""):
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        return os.path.join(self.paths.output,
                            f"family-calendar-{year}{'-' + kind if kind else ''}-{stamp}")

    def _export(self, job, year, pdf):
        with self._lock(year):
            st = self._finalized(year)
            fmt = st["options"].get("format", "a4")
            job.update("Building the HTML file…")
            doc = self._render(st, embed=True, job=job)
            base = self._stamp(year, "" if fmt == "a4" else fmt)
            with open(base + ".html", "w", encoding="utf-8") as f:
                f.write(doc)
            files = [os.path.basename(base + ".html")]
            if pdf:
                job.update("Printing the PDF with Chromium…", 0, 0)
                errors = []
                if not to_pdf(base + ".html", base + ".pdf", log=errors.append):
                    raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
                files.append(os.path.basename(base + ".pdf"))
            return {"files": files}

    def start_vistaprint(self, year, fmt):
        year = check_year(year)
        if fmt not in FORMATS:
            raise ValueError("Format must be a4-double or a3-double")
        self._finalized(year)
        return self.jobs.submit("vistaprint", year, lambda job: self._vistaprint(job, year, fmt))

    def _vistaprint(self, job, year, fmt):
        """ZIP for Vistaprint's design studio: photo-page images, face images, instructions."""
        from .vistaprint import build_pack
        with self._lock(year):
            st = self._finalized(year)
            opts = self.calendars.options(st)
            people = self.calendars.people_from_snapshot(st)
            faces, photos = self._embedded_images(st, people, PRINT_PX[fmt], job)
            months = calendar_months(opts, people, photos)
            docs = render_vistaprint_images(year, opts.title, months, people, faces, fmt,
                                            font_css=self.font_css)
            face_blobs = {}
            for pid, p in people.items():
                hit = self.cache.lookup("faces", ImageCache.key(pid, p.get("updated")))
                if hit:
                    face_blobs[pid] = hit[0]
            path = self._stamp(year, f"vistaprint-{fmt}") + ".zip"
            build_pack(path, docs, fmt, opts, people, face_blobs,
                       progress=lambda msg, i, n: job.update(msg, i, n))
            return {"files": [os.path.basename(path)]}

    def exports(self):
        try:
            names = os.listdir(self.paths.output)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted((n for n in names if EXPORT_RE.match(n)), key=_export_sort, reverse=True):
            p = os.path.join(self.paths.output, n)
            m = EXPORT_RE.match(n)
            out.append({"name": n, "year": int(m.group(1)), "kind": m.group(2) or "a4",
                        "size": os.path.getsize(p), "url": f"/exports/{n}"})
        return out

    def export_path(self, name):
        if not EXPORT_RE.match(name or ""):
            raise NotFound("No such export")
        p = os.path.join(self.paths.output, name)
        if not os.path.exists(p):
            raise NotFound("No such export")
        return p

    # ------------------------------------------------------------------ misc
    def _lock(self, year):
        return self._locks[int(year)]

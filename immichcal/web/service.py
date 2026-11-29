"""Application logic shared by the HTTP routes: generate, edit, preview, export."""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import threading
from collections import defaultdict

from ..builder import (data_uri, fetch_faces, fetch_photos, fetch_preview,
                       load_people, month_birthdays, photo_count, plan_month, render_calendar)
from ..cache import ImageCache
from ..client import Immich
from ..dates import MONTHS, parse_birth
from ..pdf import to_pdf
from ..selection import find_album_for_month
from .config import Paths, SettingsStore
from .jobs import JobManager
from .state import CalendarStore, GroupStore

UUID_RE = re.compile(r"^[0-9a-fA-F-]{32,36}$")
EXPORT_RE = re.compile(r"^family-calendar-\d{4}-\d{8}-\d{6}\.(html|pdf)$")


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


class Service:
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
        out = []
        for p in api.people(with_hidden=opts.include_hidden):
            name = (p.get("name") or "").strip()
            if not name:
                continue
            born = parse_birth(p.get("birthDate"))
            out.append({
                "id": p["id"], "name": name,
                "birth_date": born.isoformat() if born else None,
                "missing_dob": born is None,
                "hidden": bool(p.get("isHidden")),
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
            for b in ("monday_first", "show_ages", "cover", "favourites_first", "include_hidden"):
                if b in values:
                    o[b] = bool(values[b])
            if "album_prefix" in values:
                v = values["album_prefix"]
                o["album_prefix"] = None if v is None or not str(v).strip() else str(v).strip()
            o["year"] = year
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
    def _month_key(opts, people, albums, m):
        celebrants = [p["id"] for _, p in month_birthdays(opts.year, people, m)]
        album = find_album_for_month(albums, opts.prefix, m)
        return {"celebrants": celebrants, "n": photo_count(opts, celebrants),
                "photos": opts.photos, "favourites_first": opts.favourites_first,
                "album": album["id"] if album else None}

    def _generate(self, job, year, fresh):
        with self._lock(year):
            api = self.api()
            st = self.calendars.load(year)
            opts = self.calendars.options(st)
            job.update("Loading people from Immich…")
            people, missing = load_people(api, opts.include_hidden)
            excluded = set(st["excluded"])
            people = {k: v for k, v in people.items() if k not in excluded}
            if not people:
                raise ValueError("Nobody to put on the calendar. Tick people who have a date "
                                 "of birth on the People page.")
            fetch_faces(api, people, self.cache,
                        on_progress=lambda i, n, p: job.update(f"Downloading faces… {i}/{n}", i, n))
            job.update("Loading albums…", 0, 0)
            albums = api.albums()
            for m in range(1, 13):
                name = MONTHS[m - 1]
                ms = st["months"].get(str(m)) or {"shuffle": 0, "pinned": []}
                key = self._month_key(opts, people, albums, m)
                if fresh:
                    ms["shuffle"] = ms.get("shuffle", 0) + 1
                if fresh or ms.get("key") != key or not ms.get("photo_ids"):
                    job.update(f"Choosing {name} photos…", 0, 0)
                    self._replan(api, ms, m, people, opts, albums, year)
                    ms["key"] = key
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
            self.calendars.save(st)
            return {"year": year, "people": len(people), "missing_dob": len(missing),
                    "photos": sum(len(st["months"][str(m)]["photo_ids"]) for m in range(1, 13))}

    def _replan(self, api, ms, m, people, opts, albums, year):
        pinned = ms.get("pinned", [])
        plan = plan_month(api, m, people, opts, albums, self._rng(year, m, ms), pinned=pinned)
        old = ms.get("photo_ids") or []
        ids = keep_pin_positions(old, pinned, plan["photo_ids"]) if old else plan["photo_ids"]
        ms.update({k: plan[k] for k in ("source", "album", "album_id", "celebrants")})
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
            self._replan(api, ms, month, people, opts, api.albums(), year)
            got = fetch_photos(api, ms["photo_ids"], self.cache)
            ok = {a for a, _ in got}
            ms["photo_ids"] = [a for a in ms["photo_ids"] if a in ok]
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
                  for pid in ms.get("celebrants", []) if pid in st["people"]]
        if ms["source"] == "people":
            pid = person_id or (people[0]["id"] if people else None)
            if pid not in {p["id"] for p in people}:
                raise NotFound("That person has no birthday this month")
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

    # ------------------------------------------------------------------ views
    def month_view(self, year, month, st=None):
        st = st or self._generated(year)
        ms = st["months"][str(month)]
        people = self.calendars.people_from_snapshot(st)
        opts = self.calendars.options(st)
        pins = set(ms.get("pinned", []))
        return {
            "month": month, "name": MONTHS[month - 1], "source": ms["source"],
            "album": ms.get("album"),
            "photos": [{"id": a, "index": i, "url": f"/img/preview/{a}",
                        "thumb_url": f"/img/thumb/{a}", "pinned": a in pins}
                       for i, a in enumerate(ms["photo_ids"])],
            "birthdays": [{"id": p["id"], "name": p["name"], "date": d.isoformat()}
                          for d, p in month_birthdays(opts.year, people, month)],
        }

    def summary(self, year):
        year = check_year(year)
        st = self.calendars.load(year)
        job = self.jobs.active_for(year)
        months = ([self.month_view(year, m, st) for m in range(1, 13)]
                  if st.get("generated_at") else [])
        return {"year": year, "options": st["options"], "generated_at": st.get("generated_at"),
                "excluded": st["excluded"], "missing": st.get("missing", []),
                "months": months, "job": job.to_dict() if job else None}

    # ------------------------------------------------------------------ rendering
    def _render(self, st, embed):
        opts = self.calendars.options(st)
        people = self.calendars.people_from_snapshot(st)
        if embed:
            api = self._api_or_none()
            faces = {}
            for pid, p in people.items():
                blob = self._cached_or_fetch("faces", ImageCache.key(pid, p.get("updated")),
                                             api and (lambda pid=pid: api.face(pid)))
                if blob:
                    faces[pid] = data_uri(blob)
            photos = {}
            for m in range(1, 13):
                photos[m] = []
                for a in st["months"][str(m)]["photo_ids"]:
                    blob = self._cached_or_fetch("previews", ImageCache.key(a),
                                                 api and (lambda a=a: api.preview(a)))
                    if blob:
                        photos[m].append(data_uri(blob))
        else:
            faces = {pid: f"/img/face/{pid}?v={p.get('updated') or ''}" for pid, p in people.items()}
            photos = {m: [f"/img/preview/{a}" for a in st["months"][str(m)]["photo_ids"]]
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
        """One page of the preview (0 = cover when the cover is on).

        bare=True drops the grey background, margin and shadow so the page
        fills its frame exactly (used for thumbnails in the web UI).
        """
        doc = self.preview_html(year)
        head, *pages = doc.split("<section")
        if not 0 <= page < len(pages):
            raise NotFound("No such page")
        body = "<section" + pages[page].replace("</body></html>", "")
        if bare:
            head = head.replace("</head>", "<style>html,body{background:#fff;overflow:hidden}"
                                ".page{margin:0!important;box-shadow:none!important}</style></head>")
        return head + body + "</body></html>"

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
    def start_export(self, year, pdf=True):
        year = check_year(year)
        self._generated(year)
        return self.jobs.submit("export", year, lambda job: self._export(job, year, pdf))

    def _export(self, job, year, pdf):
        with self._lock(year):
            st = self._generated(year)
            job.update("Building the HTML file…")
            doc = self._render(st, embed=True)
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            base = os.path.join(self.paths.output, f"family-calendar-{year}-{stamp}")
            with open(base + ".html", "w", encoding="utf-8") as f:
                f.write(doc)
            files = [os.path.basename(base + ".html")]
            if pdf:
                job.update("Printing the PDF with Chromium…")
                errors = []
                if not to_pdf(base + ".html", base + ".pdf", log=errors.append):
                    raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
                files.append(os.path.basename(base + ".pdf"))
            return {"files": files}

    def exports(self):
        try:
            names = os.listdir(self.paths.output)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted((n for n in names if EXPORT_RE.match(n)), reverse=True):
            p = os.path.join(self.paths.output, n)
            out.append({"name": n, "year": int(n.split("-")[2]), "size": os.path.getsize(p),
                        "url": f"/exports/{n}"})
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

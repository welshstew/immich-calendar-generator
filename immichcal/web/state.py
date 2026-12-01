"""Persistent state: people groups (global) and per-year calendar choices."""

from __future__ import annotations

import datetime as dt
import threading
import uuid

from ..builder import Options
from .config import Paths, read_json, write_json


class GroupStore:
    """Named groups of people. One person can be in several groups.

    groups.json: {"groups": [{"id", "name"}], "members": {person_id: [group_id, ...]},
                  "dismissed": [person_id, ...]}

    "dismissed" holds people without a date of birth that the user chose to hide from the
    "no date of birth" warnings (e.g. acquaintances who will never get one).
    """

    def __init__(self, paths: Paths):
        self.paths = paths
        self.lock = threading.RLock()

    def load(self):
        d = read_json(self.paths.groups, {"groups": [], "members": {}})
        d.setdefault("dismissed", [])
        return d

    def dismissed(self):
        return set(self.load()["dismissed"])

    def set_dismissed(self, person_id, dismissed):
        return self.set_dismissed_many([person_id], dismissed)

    def set_dismissed_many(self, person_ids, dismissed):
        with self.lock:
            d = self.load()
            ids = set(d["dismissed"])
            (ids.update if dismissed else ids.difference_update)(person_ids)
            d["dismissed"] = sorted(ids)
            self._save(d)
            return dismissed

    def _save(self, data):
        write_json(self.paths.groups, data)

    def create(self, name):
        name = (name or "").strip()
        if not name:
            raise ValueError("Group name is required")
        with self.lock:
            d = self.load()
            if any(g["name"].lower() == name.lower() for g in d["groups"]):
                raise ValueError(f'A group called "{name}" already exists')
            g = {"id": uuid.uuid4().hex[:12], "name": name}
            d["groups"].append(g)
            self._save(d)
            return g

    def rename(self, gid, name):
        name = (name or "").strip()
        if not name:
            raise ValueError("Group name is required")
        with self.lock:
            d = self.load()
            g = self._find(d, gid)
            g["name"] = name
            self._save(d)
            return g

    def delete(self, gid):
        with self.lock:
            d = self.load()
            self._find(d, gid)
            d["groups"] = [g for g in d["groups"] if g["id"] != gid]
            d["members"] = {p: [x for x in gs if x != gid] for p, gs in d["members"].items()}
            d["members"] = {p: gs for p, gs in d["members"].items() if gs}
            self._save(d)

    def set_person_groups(self, person_id, group_ids):
        with self.lock:
            d = self.load()
            valid = {g["id"] for g in d["groups"]}
            bad = [g for g in group_ids if g not in valid]
            if bad:
                raise KeyError(f"Unknown group(s): {', '.join(bad)}")
            if group_ids:
                d["members"][person_id] = sorted(set(group_ids))
            else:
                d["members"].pop(person_id, None)
            self._save(d)
            return d["members"].get(person_id, [])

    def add_members(self, gid, person_ids):
        with self.lock:
            d = self.load()
            self._find(d, gid)
            for pid in person_ids:
                d["members"][pid] = sorted(set(d["members"].get(pid, [])) | {gid})
            self._save(d)

    def members_of(self, gid):
        d = self.load()
        self._find(d, gid)
        return [p for p, gs in d["members"].items() if gid in gs]

    @staticmethod
    def _find(d, gid):
        for g in d["groups"]:
            if g["id"] == gid:
                return g
        raise KeyError(f"Unknown group: {gid}")


def default_state(year):
    return {
        "year": int(year),
        # New calendars fill birthday-less months with the calendar's own people; older
        # calendars (saved without this option) keep favourites.
        "options": Options(year=int(year), filler="people").to_dict(),
        "excluded": [],        # person ids left off the calendar (new people are included)
        "people": {},          # snapshot used to render without Immich: id -> {name, born, updated}
        "months": {},          # "1".."12" -> {photo_ids, pinned, shuffle, source, album, ...}
        "generated_at": None,
    }


class CalendarStore:
    """One JSON file per calendar year in /config/calendars/<year>.json."""

    def __init__(self, paths: Paths):
        self.paths = paths
        self.lock = threading.RLock()

    def load(self, year):
        st = read_json(self.paths.calendar(year), None) or default_state(year)
        st["options"]["year"] = int(year)
        return st

    def save(self, st):
        with self.lock:
            write_json(self.paths.calendar(st["year"]), st)

    def options(self, st):
        return Options.from_dict(st["options"])

    @staticmethod
    def people_from_snapshot(st):
        return {pid: {"id": pid, "name": p["name"], "born": dt.date.fromisoformat(p["born"]),
                      "updated": p.get("updated")}
                for pid, p in st["people"].items()}

    @staticmethod
    def snapshot_people(people):
        return {pid: {"name": p["name"], "born": p["born"].isoformat(), "updated": p.get("updated")}
                for pid, p in people.items()}

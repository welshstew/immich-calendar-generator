"""A small fake Immich server (v3.3.5 response shapes) for tests.

Run standalone:  python tests/mock_immich.py --port 2283 --key test-key
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import random
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageDraw

API_KEY = "test-key"
FAMILY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "family")


def family_files():
    """{key: path} of the AI-generated test family photos that exist on disk.

    Set MOCK_PHOTOS=synthetic to ignore them and serve drawn placeholders.
    """
    if os.environ.get("MOCK_PHOTOS") == "synthetic":
        return {}, {}
    try:
        with open(os.path.join(FAMILY, "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
    except FileNotFoundError:
        return {}, {}
    photos = {a["key"]: os.path.join(FAMILY, a["file"]) for a in m["assets"]
              if os.path.exists(os.path.join(FAMILY, a["file"]))}
    portraits = {p["key"]: os.path.join(FAMILY, p["portrait"]) for p in m["people"]
                 if os.path.exists(os.path.join(FAMILY, p["portrait"]))}
    return photos, portraits


def uid(name):
    return str(uuid.UUID(bytes=hashlib.md5(name.encode()).digest(), version=4))


# name, birthDate, face colour (RGB), hidden
PEOPLE = [
    ("Alice Smith", "1985-03-14", (220, 30, 30), False),
    ("Bob Smith", "1987-03-22", (30, 170, 40), False),
    ("Carol Jones", "2000-02-29", (30, 60, 220), False),   # leap-day birthday
    ("Dan Brown", "1990-08-05", (240, 200, 0), False),     # August -> album override
    ("Eve Brown", "2015-12-25", (200, 0, 200), False),
    ("Frank Nodob", None, (0, 200, 200), False),           # named, no date of birth
    ("", "1970-01-01", (120, 120, 120), False),            # unnamed face cluster
    ("Hidden Henry", "1970-06-01", (90, 60, 30), True),
]


def _person(name, born, colour, hidden):
    pid = uid("person:" + (name or "unnamed"))
    return {"id": pid, "name": name, "birthDate": born, "isHidden": hidden,
            "isFavorite": False, "thumbnailPath": f"/thumbs/{pid}.jpeg",
            "updatedAt": "2026-01-01T00:00:00.000Z", "color": None, "_colour": colour}


def _asset(key, people, favourite, colour):
    aid = uid("asset:" + key)
    return {"id": aid, "type": "IMAGE", "isFavorite": favourite, "isArchived": False,
            "isTrashed": False, "visibility": "timeline", "originalFileName": f"{key}.jpg",
            "people": [{"id": p["id"], "name": p["name"]} for p in people],
            "_colour": colour, "_label": key}


class World:
    def __init__(self, key=API_KEY, people_page_cap=3, legacy_album_assets=False):
        self.key = key
        self.people_page_cap = people_page_cap
        self.legacy_album_assets = legacy_album_assets
        self.requests = []
        self.lock = threading.Lock()
        self.people = [_person(*p) for p in PEOPLE]
        by = {p["name"]: p for p in self.people}
        rnd = random.Random(1)
        self.assets = []
        # Solo photos: 8 per named person with a DOB (+ hidden / unnamed), 3 favourites each.
        for p in self.people:
            for i in range(8):
                shade = tuple(min(255, int(c * 0.6 + 60 + rnd.randint(-20, 20))) for c in p["_colour"])
                self.assets.append(_asset(f"{p['name'] or 'unnamed'}-{i}", [p], i < 3, shade))
        # Group shots of the two March birthdays.
        for i in range(4):
            self.assets.append(_asset(f"alice-bob-group-{i}", [by["Alice Smith"], by["Bob Smith"]],
                                      i < 2, (200, 120, 60)))
        # General favourites (no people) for birthday-less months.
        for i in range(30):
            self.assets.append(_asset(f"landscape-{i}", [], True,
                                      (rnd.randint(40, 200), rnd.randint(40, 200), rnd.randint(40, 200))))
        # A video, which must never be chosen.
        v = _asset("video-0", [by["Alice Smith"]], True, (0, 0, 0))
        v["type"] = "VIDEO"
        self.assets.append(v)
        # Album override for August.
        album_assets = [_asset(f"august-album-{i}", [], False, (250, 150, 20)) for i in range(5)]
        self.assets += album_assets
        # An ordinary album a calendar can pick for months without birthdays (reusing
        # landscapes, so the family photo set needs no new files).
        places = [a for a in self.assets if a["_label"].startswith("landscape-")][10:]
        self.albums = [
            {"id": uid("album:aug"), "albumName": "Calendar 2027 - August",
             "assetCount": len(album_assets), "_assets": album_assets},
            {"id": uid("album:holiday"), "albumName": "Holiday 2025", "assetCount": 0,
             "_assets": []},
            {"id": uid("album:places"), "albumName": "Favourite places", "assetCount": len(places),
             "_assets": places},
        ]
        self.by_id = {a["id"]: a for a in self.assets}
        self.person_by_id = {p["id"]: p for p in self.people}
        self.photos, self.portraits = family_files()
        self._img_cache = {}

    def real_jpeg(self, path, size, square=False):
        """A stored family photo resized for the requested rendition (cached)."""
        key = (path, size, square)
        if key not in self._img_cache:
            from PIL import ImageOps
            img = Image.open(path).convert("RGB")
            if square:
                img = ImageOps.fit(img, size, Image.LANCZOS, centering=(0.5, 0.4))
            else:
                img.thumbnail(size, Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=85)
            self._img_cache[key] = buf.getvalue()
        return self._img_cache[key]

    # -- helpers ----------------------------------------------------------- #
    @staticmethod
    def public(d):
        return {k: v for k, v in d.items() if not k.startswith("_")}

    def count(self, prefix):
        return sum(1 for r in self.requests if r.startswith(prefix))

    @staticmethod
    def jpeg(colour, size, label="", face=False):
        img = Image.new("RGB", size, colour)
        d = ImageDraw.Draw(img)
        if face:
            # A faint 10% grid and a white "face" off-centre (30% across, 35% down),
            # so framing/zoom is easy to check by eye.
            w, h = size
            line = tuple(min(255, c + 40) for c in colour)
            for i in range(1, 10):
                d.line([(w * i // 10, 0), (w * i // 10, h)], fill=line, width=max(1, w // 400))
                d.line([(0, h * i // 10), (w, h * i // 10)], fill=line, width=max(1, w // 400))
            cx, cy, r = w * 0.30, h * 0.35, h * 0.12
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(250, 245, 235), outline=(40, 40, 40), width=max(2, w // 300))
            for ex in (-0.35, 0.35):
                d.ellipse((cx + ex * r - r * .12, cy - r * .25 - r * .12, cx + ex * r + r * .12, cy - r * .25 + r * .12), fill=(40, 40, 40))
            d.arc((cx - r * .5, cy - r * .3, cx + r * .5, cy + r * .5), 20, 160, fill=(40, 40, 40), width=max(2, w // 300))
        if label:
            d.text((10, 10), label, fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue()

    def search(self, body):
        items = [a for a in self.assets if a["type"] == body.get("type", a["type"])]
        if body.get("personIds"):
            want = set(body["personIds"])
            items = [a for a in items if want <= {p["id"] for p in a["people"]}]
        if "isFavorite" in body:
            items = [a for a in items if a["isFavorite"] == body["isFavorite"]]
        if body.get("albumIds"):
            in_album = {x["id"] for al in self.albums if al["id"] in body["albumIds"]
                        for x in al["_assets"]}
            items = [a for a in items if a["id"] in in_album]
        return items


def make_handler(world: World):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, payload, ctype="application/json"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _route(self, method):
            u = urllib.parse.urlparse(self.path)
            path, q = u.path, dict(urllib.parse.parse_qsl(u.query))
            with world.lock:
                world.requests.append(f"{method} {path}")
            if path == "/api/server/ping":
                return self._send(200, {"res": "pong"})
            if self.headers.get("x-api-key") != world.key:
                return self._send(401, {"message": "Invalid API key", "error": "Unauthorized",
                                        "statusCode": 401})
            body = {}
            if method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
            parts = path.strip("/").split("/")[1:]  # drop "api"

            if method == "GET" and parts == ["users", "me"]:
                return self._send(200, {"id": uid("user"), "name": "Test User",
                                        "email": "test@example.com"})
            if method == "GET" and parts == ["people"]:
                ppl = [p for p in world.people
                       if q.get("withHidden") == "true" or not p["isHidden"]]
                size = min(int(q.get("size", 500)), world.people_page_cap)
                page = int(q.get("page", 1))
                chunk = ppl[(page - 1) * size: page * size]
                return self._send(200, {"people": [world.public(p) for p in chunk],
                                        "total": len(ppl), "hidden": 0,
                                        "hasNextPage": page * size < len(ppl)})
            if method == "GET" and len(parts) == 3 and parts[0] == "people" and parts[2] == "thumbnail":
                p = world.person_by_id.get(parts[1])
                if not p:
                    return self._send(404, {"message": "Not found"})
                key = p["name"] or "unnamed"
                if key in world.portraits:
                    return self._send(200, world.real_jpeg(world.portraits[key], (250, 250), True), "image/jpeg")
                return self._send(200, world.jpeg(p["_colour"], (250, 250)), "image/jpeg")
            if method == "POST" and parts == ["search", "metadata"]:
                items = world.search(body)
                size, page = int(body.get("size", 250)), int(body.get("page", 1))
                chunk = items[(page - 1) * size: page * size]
                nxt = str(page + 1) if page * size < len(items) else None
                return self._send(200, {
                    "albums": {"items": [], "total": 0, "count": 0, "facets": []},
                    "assets": {"items": [world.public(a) for a in chunk], "total": len(items),
                               "count": len(chunk), "facets": [], "nextPage": nxt}})
            if method == "POST" and parts == ["search", "random"]:
                items = world.search(body)
                random.Random(json.dumps(body, sort_keys=True)).shuffle(items)  # deterministic
                return self._send(200, [world.public(a) for a in items[: int(body.get("size", 250))]])
            if method == "GET" and len(parts) == 3 and parts[0] == "assets" and parts[2] == "thumbnail":
                a = world.by_id.get(parts[1])
                if not a:
                    return self._send(404, {"message": "Not found"})
                dims = {"preview": (1440, 1080), "fullsize": (2400, 1800)}.get(q.get("size"), (250, 188))
                if a["_label"] in world.photos:
                    return self._send(200, world.real_jpeg(world.photos[a["_label"]], dims), "image/jpeg")
                return self._send(200, world.jpeg(a["_colour"], dims, a["_label"], face=True), "image/jpeg")
            if method == "GET" and parts == ["albums"]:
                return self._send(200, [world.public(al) for al in world.albums])
            if method == "GET" and len(parts) == 2 and parts[0] == "albums":
                al = next((x for x in world.albums if x["id"] == parts[1]), None)
                if not al:
                    return self._send(404, {"message": "Not found"})
                out = world.public(al)
                if world.legacy_album_assets:
                    out["assets"] = [world.public(a) for a in al["_assets"]]
                return self._send(200, out)
            return self._send(404, {"message": f"Cannot {method} {path}"})

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

        def do_DELETE(self):
            self._route("DELETE")

    return Handler


class MockImmich:
    def __init__(self, host="127.0.0.1", port=0, **world_kw):
        self.world = World(**world_kw)
        self.server = ThreadingHTTPServer((host, port), make_handler(self.world))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=2283)
    ap.add_argument("--key", default=API_KEY)
    a = ap.parse_args()
    srv = MockImmich(a.host, a.port, key=a.key)
    print(f"Mock Immich on {srv.url} (key {a.key[:2]}…)", flush=True)
    srv.server.serve_forever()

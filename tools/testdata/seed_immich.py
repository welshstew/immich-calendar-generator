#!/usr/bin/env python3
"""Load the fictional test family into the local demo Immich (demo/immich/compose.yml).

    python tools/testdata/seed_immich.py [--url http://localhost:2284]

Creates the demo admin (first run only), uploads every photo in
tests/assets/family/manifest.json with its date and favourite flag, creates the
"Calendar 2027 - August" album, waits for Immich's own face detection and
recognition, then names each face cluster and sets its birthday by matching the
cluster's photos against the manifest. Safe to re-run.

Writes demo/immich/.secrets.json (git-ignored): demo admin login, an admin API
key, and a read-only key for the calendar app. Nothing is printed except a
masked key. Only ever point this at the throwaway demo server.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAMILY = os.path.join(ROOT, "tests", "assets", "family")
SECRETS = os.path.join(ROOT, "demo", "immich", ".secrets.json")
READ_ONLY = ["person.read", "asset.read", "asset.view", "album.read", "user.read", "face.read"]


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/") + "/api"
        self.headers = {}

    def call(self, method, path, body=None, raw=None, ctype=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = dict(self.headers, Accept="application/json")
        if data is not None:
            headers["Content-Type"] = ctype or "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                payload = r.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode(errors='replace')[:300]}") from None
        return json.loads(payload) if payload else None


def multipart(fields, file_field, path):
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    name = os.path.basename(path)
    ctype = mimetypes.guess_type(name)[0] or "image/jpeg"
    out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{name}"\r\n'
               f"Content-Type: {ctype}\r\n\r\n".encode())
    with open(path, "rb") as f:
        out.append(f.read())
    out.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def load_secrets():
    try:
        with open(SECRETS, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_secrets(s):
    os.makedirs(os.path.dirname(SECRETS), exist_ok=True)
    with open(SECRETS, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    os.chmod(SECRETS, 0o600)


def mask(k):
    return "•" * 8 + k[-4:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:2284")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds to wait for face recognition")
    a = ap.parse_args()
    if not any(h in a.url for h in ("localhost", "127.0.0.1", ".test")):
        sys.exit("Refusing to seed anything but the local demo Immich.")

    manifest = json.load(open(os.path.join(FAMILY, "manifest.json"), encoding="utf-8"))
    assets = [x for x in manifest["assets"] if os.path.exists(os.path.join(FAMILY, x["file"]))]
    if not assets:
        sys.exit("No family photos yet: run tools/testdata/generate_family.py first.")

    api = Api(a.url)
    sec = load_secrets()
    config = api.call("GET", "/server/config")
    if not config.get("isInitialized"):
        sec = {"email": "demo-admin@family-calendar.test", "password": secrets.token_urlsafe(18)}
        api.call("POST", "/auth/admin-sign-up", {"email": sec["email"], "name": "Demo Admin",
                                                 "password": sec["password"]})
        save_secrets(sec)
        print("Created the demo admin (login saved in demo/immich/.secrets.json).")
    if not sec.get("password"):
        sys.exit("This demo Immich was set up elsewhere; delete it (compose down -v) and re-run.")
    token = api.call("POST", "/auth/login", {"email": sec["email"], "password": sec["password"]})["accessToken"]
    api.headers["Authorization"] = f"Bearer {token}"

    for name, perms in (("admin_key", ["all"]), ("app_key", READ_ONLY)):
        if not sec.get(name):
            sec[name] = api.call("POST", "/api-keys", {"name": f"family-calendar {name}",
                                                       "permissions": perms})["secret"]
    save_secrets(sec)

    # -- upload ---------------------------------------------------------------
    existing = {x["originalFileName"]: x["id"]
                for x in api.call("POST", "/search/metadata", {"size": 1000})["assets"]["items"]}
    ids = {}
    for n, x in enumerate(assets, 1):
        fname = os.path.basename(x["file"])
        if fname in existing:
            ids[x["key"]] = existing[fname]
            continue
        body, ctype = multipart({"fileCreatedAt": x["taken"], "fileModifiedAt": x["taken"],
                                 "filename": fname, "isFavorite": str(bool(x["favourite"])).lower()},
                                "assetData", os.path.join(FAMILY, x["file"]))
        r = api.call("POST", "/assets", raw=body, ctype=ctype)
        ids[x["key"]] = r["id"]
        print(f"\rUploaded {n}/{len(assets)}", end="", flush=True)
    print(f"\r{len(ids)} photos in Immich.          ")

    # -- album ----------------------------------------------------------------
    album_name = next((x["album"] for x in assets if x.get("album")), None)
    if album_name:
        albums = {al["albumName"]: al["id"] for al in api.call("GET", "/albums")}
        if album_name not in albums:
            api.call("POST", "/albums", {"albumName": album_name,
                                          "assetIds": [ids[x["key"]] for x in assets if x.get("album") == album_name]})
            print(f'Created album "{album_name}".')

    # -- wait for Immich's face detection + recognition -----------------------
    print("Waiting for Immich to find and group faces (machine learning on CPU, a few minutes)…")
    end = time.time() + a.timeout
    quiet = 0
    while time.time() < end:
        qs = {q["name"]: q["statistics"] for q in api.call("GET", "/queues")}
        busy = sum(qs[n]["active"] + qs[n]["waiting"] + qs[n]["delayed"]
                   for n in ("thumbnailGeneration", "metadataExtraction", "faceDetection", "facialRecognition") if n in qs)
        quiet = quiet + 1 if busy == 0 else 0
        print(f"\r  jobs still queued: {busy:<5}", end="", flush=True)
        if quiet >= 3:
            break
        time.sleep(5)
    print()

    # -- name the clusters ----------------------------------------------------
    by_file = {os.path.basename(x["file"]): x for x in assets}
    cast = {p["key"]: p for p in manifest["people"]}
    clusters = api.call("GET", "/people?withHidden=true&size=1000")["people"]
    best = {}
    for c in clusters:
        items = api.call("POST", "/search/metadata", {"personIds": [c["id"]], "size": 1000})["assets"]["items"]
        votes = Counter(p for it in items for p in by_file.get(it["originalFileName"], {}).get("people", []))
        if not votes:
            continue
        who, n = votes.most_common(1)[0]
        best.setdefault(who, []).append((n, c["id"]))
    for who, found in sorted(best.items()):
        found.sort(reverse=True)
        keep, others = found[0][1], [cid for _, cid in found[1:]]
        if others:  # Immich split one person into several clusters: merge them
            api.call("POST", f"/people/{keep}/merge", {"ids": others})
        p = cast[who]
        body = {"name": p["name"], "isHidden": p["hidden"]}
        if p["born"]:
            body["birthDate"] = p["born"]
        api.call("PUT", f"/people/{keep}", body)
        print(f"  {who:<13} -> person {keep[:8]} ({found[0][0]} photos{', merged ' + str(len(others)) if others else ''})")
    missing = sorted(set(cast) - set(best))
    if missing:
        print("  Not found by Immich's face recognition:", ", ".join(missing))

    print(f"\nDemo Immich ready at {a.url}  (read-only app key {mask(sec['app_key'])})")
    print("Use it in the calendar app with IMMICH_URL and the app_key from demo/immich/.secrets.json.")


if __name__ == "__main__":
    main()

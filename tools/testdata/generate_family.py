#!/usr/bin/env python3
"""Generate the fictional test family's photos with Gemini Nano Banana 2.1.

    python tools/testdata/generate_family.py --dry-run     # plan + cost, no API calls
    python tools/testdata/generate_family.py               # generate what's missing
    python tools/testdata/generate_family.py --only "Eve Brown-3" --force

Reads tests/assets/family/cast.json and writes:
    tests/assets/family/portraits/<person>.jpg   reference portrait per person
    tests/assets/family/photos/<key>.jpg         every photo the mock / demo Immich serves
    tests/assets/family/manifest.json            key -> file, people, favourite, album, date

Identity is kept consistent by generating one portrait per person first and
passing it as a reference image for every photo of that person.
The API key comes from GEMINI_API_KEY (environment or the repo's .env); it is
never printed. Everything is resumable: existing files are skipped.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETS = os.path.join(ROOT, "tests", "assets", "family")
API = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"
MODEL = "gemini-nano-banana-2.1"
PRICE = {"1K": 0.0336, "2K": 0.0504}  # USD per image, Gemini API list price (Oct 2026)
PHOTO_PX = 1440                       # longest side stored in git (matches Immich preview size)
PORTRAIT_PX = 768


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def api_key():
    key = os.environ.get("GEMINI_API_KEY")
    env = os.path.join(ROOT, ".env")
    if not key and os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            if line.startswith("GEMINI_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        sys.exit("GEMINI_API_KEY is not set (add it to .env).")
    return key


# --------------------------------------------------------------------------- plan
def plan(cast):
    """Every image to make, in dependency order: portraits first."""
    style = cast["style"]
    people = {p["key"]: p for p in cast["people"]}
    rnd = random.Random(2027)
    jobs = []
    for p in cast["people"]:
        jobs.append({
            "key": f"portrait-{slug(p['key'])}", "kind": "portrait", "people": [p["key"]],
            "refs": [], "size": "1K", "aspect": "1:1",
            "prompt": (f"A photorealistic head-and-shoulders portrait photo of {p['look']}, looking "
                       "straight at the camera with a relaxed smile, plain light grey background, "
                       f"soft even light. This is an entirely fictional person. {style}")})
    for p in cast["people"]:
        for i, scene in enumerate(cast["solo_scenes"]):
            jobs.append({
                "key": f"{p['key']}-{i}", "kind": "solo", "people": [p["key"]],
                "favourite": i < 3, "refs": [p["key"]], "size": "2K", "aspect": "4:3",
                "prompt": ("Using the person in the reference photo, keeping their face, hair, skin tone "
                           f"and features exactly the same, create a new photo of them {scene}. "
                           "They are the only person in the photo, their face clearly visible and "
                           f"turned towards the camera. {style}")})
    for g in cast["groups"]:
        a, b = g["people"]
        jobs.append({
            "key": g["key"], "kind": "group", "people": g["people"], "favourite": g["favourite"],
            "refs": [a, b], "size": "2K", "aspect": "4:3",
            "prompt": ("Using the two people in the reference photos, keeping each face, hair and "
                       f"features exactly the same, create a new photo of {g['scene']}. Only these two "
                       f"people are in the photo and both faces are clearly visible. {style}")})
    for i, scene in enumerate(cast["landscapes"]):
        jobs.append({"key": f"landscape-{i}", "kind": "landscape", "people": [], "favourite": True,
                     "refs": [], "size": "2K", "aspect": "4:3",
                     "prompt": f"A photo of {scene}. No people anywhere in the picture. {style}"})
    for i, scene in enumerate(cast["album"]["scenes"]):
        jobs.append({"key": f"august-album-{i}", "kind": "album", "people": [], "favourite": False,
                     "album": cast["album"]["name"], "refs": [], "size": "2K", "aspect": "4:3",
                     "prompt": f"A summer holiday photo of {scene}. No people's faces visible. {style}"})
    # A plausible "date taken" for each photo, spread over 2019-2026.
    for j in jobs:
        d = dt.date(2019, 1, 1) + dt.timedelta(days=rnd.randrange(0, 365 * 7 + 300))
        if j["kind"] == "album":
            d = dt.date(2025, 8, 10 + int(j["key"].rsplit("-", 1)[1]))
        j["taken"] = f"{d.isoformat()}T{rnd.randrange(9, 19):02d}:{rnd.randrange(60):02d}:00Z"
        j["file"] = (f"portraits/{slug(j['people'][0])}.jpg" if j["kind"] == "portrait"
                     else f"photos/{slug(j['key'])}.jpg")
    assert all(p in people for j in jobs for p in j["people"])
    return jobs


# --------------------------------------------------------------------------- API
def call_gemini(key, prompt, refs, size, aspect, tries=4):
    content = [{"type": "text", "text": prompt}]
    for blob in refs:
        content.append({"type": "image", "mime_type": "image/jpeg",
                        "data": base64.b64encode(blob).decode()})
    body = {"model": MODEL, "input": content,
            "response_format": {"type": "image", "mime_type": "image/jpeg",
                                "aspect_ratio": aspect, "image_size": size}}
    req_body = json.dumps(body).encode()
    for attempt in range(tries):
        req = urllib.request.Request(API, data=req_body, method="POST", headers={
            "x-goog-api-key": key, "Content-Type": "application/json", "Api-Revision": API_REVISION})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return extract_image(json.load(r))
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:400]
            if e.code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(10 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < tries - 1:
                time.sleep(10 * (attempt + 1))
                continue
            raise RuntimeError(str(e)) from None


def extract_image(resp):
    """The last image the model produced (not its interim 'thought' images)."""
    images = []
    for step in resp.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for block in step.get("content") or []:
            if block.get("type") == "image" and block.get("data"):
                images.append(block["data"])
    if not images and isinstance(resp.get("output_image"), dict):
        images.append(resp["output_image"].get("data"))
    if not images:
        text = json.dumps(resp)[:400]
        raise RuntimeError(f"no image in response (refused?): {text}")
    return base64.b64decode(images[-1])


def save_jpeg(blob, path, max_px):
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(blob))).convert("RGB")
    img.thumbnail((max_px, max_px), Image.LANCZOS)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    img.save(tmp, "JPEG", quality=74, optimize=True, progressive=True)
    os.replace(tmp, path)
    return img.size


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="show the plan and cost only")
    ap.add_argument("--only", nargs="*", help="only these keys")
    ap.add_argument("--force", action="store_true", help="regenerate even if the file exists")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()

    cast = json.load(open(os.path.join(ASSETS, "cast.json"), encoding="utf-8"))
    jobs = plan(cast)
    todo = [j for j in jobs if (not a.only or j["key"] in a.only)
            and (a.force or not os.path.exists(os.path.join(ASSETS, j["file"])))]
    cost = sum(PRICE[j["size"]] for j in todo)
    print(f"{len(jobs)} images in the plan, {len(todo)} to generate, about ${cost:.2f}")
    write_manifest(cast, jobs)
    if a.dry_run or not todo:
        for j in todo[:12]:
            print(f"  {j['kind']:<9} {j['key']}")
        return

    key = api_key()
    spent, failed = 0.0, []

    def run(j):
        refs = []
        for person in j["refs"]:
            with open(os.path.join(ASSETS, "portraits", f"{slug(person)}.jpg"), "rb") as f:
                refs.append(f.read())
        blob = call_gemini(key, j["prompt"], refs, j["size"], j["aspect"])
        size = save_jpeg(blob, os.path.join(ASSETS, j["file"]),
                         PORTRAIT_PX if j["kind"] == "portrait" else PHOTO_PX)
        return j, size

    # Portraits first: every other photo uses them as references.
    for phase in (["portrait"], ["solo", "group", "landscape", "album"]):
        batch = [j for j in todo if j["kind"] in phase]
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            futures = {pool.submit(run, j): j for j in batch}
            for n, fut in enumerate(as_completed(futures), 1):
                j = futures[fut]
                try:
                    _, size = fut.result()
                    spent += PRICE[j["size"]]
                    print(f"[{n}/{len(batch)}] {j['key']} {size[0]}x{size[1]}  (${spent:.2f})", flush=True)
                except Exception as e:  # noqa: BLE001 - report and carry on
                    failed.append(j["key"])
                    print(f"[{n}/{len(batch)}] {j['key']} FAILED: {e}", flush=True)
        if phase == ["portrait"] and any(k.startswith("portrait-") for k in failed):
            print("A portrait failed; fix that first (other photos depend on it).")
            break
    print(f"Done. About ${spent:.2f} spent. {len(failed)} failed: {', '.join(failed) or '-'}")
    sys.exit(1 if failed else 0)


def write_manifest(cast, jobs):
    born = {p["key"]: p for p in cast["people"]}
    manifest = {
        "_comment": "Generated by tools/testdata/generate_family.py from cast.json. AI-generated, fictional people.",
        "people": [{"key": p["key"], "name": "" if p["key"] == "unnamed" else p["key"],
                    "born": p["born"], "hidden": bool(p.get("hidden")),
                    "portrait": f"portraits/{slug(p['key'])}.jpg"} for p in cast["people"]],
        "assets": [{k: j.get(k) for k in ("key", "kind", "file", "people", "favourite", "album", "taken")}
                   for j in jobs if j["kind"] != "portrait"],
    }
    assert set(born) == {p["key"] for p in manifest["people"]}
    with open(os.path.join(ASSETS, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)


if __name__ == "__main__":
    main()

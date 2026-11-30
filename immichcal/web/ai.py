"""AI enhancement of calendar photos: sets, generation jobs, variants.

Stored per calendar year in the calendar state:

    st["ai"] = {
      "sets":     [{"id", "name", "prompt", "provider", "variants", "photos": [asset ids],
                    "errors": {asset: message}, "created"}],
      "variants": {variant_id: {"asset", "set", "file", "provider", "model", "prompt",
                                "created", "cost"}},
      "chosen":   {asset_id: variant_id},
    }

Variant images live in /config/ai/<year>/<variant_id>.jpg. A chosen variant
replaces the photo wherever the calendar uses it (preview and every export),
but only while the calendar's "ai_enabled" option is on.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import uuid

from ..ai.providers import CATALOGUE, AIError, fit_jpeg, make
from ..builder import downscale
from ..cache import ImageCache
from ..dates import MONTHS

VARIANT_RE = re.compile(r"^[0-9a-f]{12}$")
SOURCE_PX = 2048  # size of the photo sent to the AI service

# Inspired-by theme prompts: they capture a franchise's feel without naming its
# characters, which AI services refuse and printers may reject.
PRESETS = [
    {"name": "Space adventure", "prompt": "Add a friendly retro silver robot companion with round "
     "glowing eyes and a small hovering drone beside the people, with a starry sci-fi glow in the "
     "sky, as if in an original space-adventure film. Keep every person's face, hair and "
     "expression exactly as they are."},
    {"name": "Wizard school", "prompt": "Turn this into a scene from an original magical school: "
     "floating candles, a snowy owl perched nearby and striped wizard scarves on the people. "
     "Keep every face exactly the same."},
    {"name": "Superheroes", "prompt": "Give the people bright original superhero capes and masks "
     "of their own design, with a city skyline at dusk behind them, in a bold comic-book style. "
     "Keep every face recognisable."},
    {"name": "80s rock tour", "prompt": "Make this look like a backstage photo from an 80s stadium "
     "rock tour: stage lights, an electric guitar, band T-shirts with an original logo. Keep every "
     "face exactly the same."},
    {"name": "Pirates", "prompt": "Add a pirate ship on the horizon, a parrot on someone's shoulder "
     "and tricorn hats on the people. Keep every face exactly the same."},
    {"name": "Dinosaur expedition", "prompt": "Add a friendly long-necked dinosaur peeking in from "
     "the background, as if on a jungle expedition. Keep every face exactly the same."},
    {"name": "Watercolour", "prompt": "Repaint this photo as a soft watercolour illustration, keeping "
     "the composition and every face recognisable."},
]


def _ai_state(st):
    ai = st.setdefault("ai", {})
    ai.setdefault("sets", [])
    ai.setdefault("variants", {})
    ai.setdefault("chosen", {})
    return ai


class AIMixin:
    """Mixed into Service. Relies on its calendars, settings, cache, jobs and helpers."""

    # ------------------------------------------------------------------ providers
    def ai_provider(self, name):
        if name not in CATALOGUE:
            raise ValueError(f"Unknown AI provider: {name}")
        cfg = self.settings.ai_config(name)
        if not cfg["enabled"]:
            raise ValueError(f"{CATALOGUE[name]['label']} is not switched on in Settings.")
        if CATALOGUE[name]["where"] == "local" and not cfg["base_url"]:
            raise ValueError("Set the local server's base URL in Settings first.")
        return make(name, cfg)

    def test_ai_provider(self, name):
        try:
            return {"ok": True, "message": self.ai_provider(name).test()}
        except AIError as e:
            return {"ok": False, "message": str(e)}

    def ready_providers(self):
        return [n for n, p in self.settings.ai_public().items() if p["ready"]]

    # ------------------------------------------------------------------ overview
    def ai_overview(self, year):
        st = self._generated(year)
        ai = _ai_state(st)
        photos = []
        for m in range(1, 13):
            for a in st["months"][str(m)]["photo_ids"]:
                photos.append({"asset": a, "month": m, "month_name": MONTHS[m - 1],
                               "thumb_url": f"/img/thumb/{a}",
                               "chosen": ai["chosen"].get(a),
                               "sets": [s["id"] for s in ai["sets"] if a in s["photos"]]})
        variants_by_asset = {}
        for vid, v in ai["variants"].items():
            variants_by_asset.setdefault(v["asset"], []).append(
                dict(v, id=vid, url=f"/img/ai/{year}/{vid}"))
        for vs in variants_by_asset.values():
            vs.sort(key=lambda v: v["created"])
        catalogue = {n: {k: m[k] for k in ("label", "where", "price", "notes")} for n, m in CATALOGUE.items()}
        return {"year": int(year), "enabled": bool(st["options"].get("ai_enabled")),
                "providers": self.ready_providers(), "catalogue": catalogue, "presets": PRESETS,
                "sets": ai["sets"], "photos": photos, "variants": variants_by_asset,
                "chosen": ai["chosen"]}

    # ------------------------------------------------------------------ sets
    def _set(self, ai, set_id):
        for s in ai["sets"]:
            if s["id"] == set_id:
                return s
        from .service import NotFound
        raise NotFound("No such AI set")

    def _validate_set(self, st, name, prompt, provider, photos, variants):
        name = (name or "").strip()
        prompt = (prompt or "").strip()
        if not name or len(name) > 60:
            raise ValueError("Give the set a name (up to 60 characters).")
        if not 3 <= len(prompt) <= 2000:
            raise ValueError("Write a prompt describing the change (up to 2000 characters).")
        if provider not in CATALOGUE:
            raise ValueError("Pick an AI provider.")
        in_calendar = {a for m in range(1, 13) for a in st["months"][str(m)]["photo_ids"]}
        photos = [a for a in dict.fromkeys(photos or []) if a in in_calendar]
        if not photos:
            raise ValueError("Pick at least one photo from the calendar.")
        variants = int(variants or 2)
        if not 1 <= variants <= 3:
            raise ValueError("Make 1 to 3 versions of each photo.")
        return name, prompt, photos, variants

    def create_ai_set(self, year, name, prompt, provider, photos, variants=2):
        with self._lock(int(year)):
            st = self._generated(year)
            ai = _ai_state(st)
            name, prompt, photos, variants = self._validate_set(st, name, prompt, provider, photos, variants)
            s = {"id": uuid.uuid4().hex[:12], "name": name, "prompt": prompt, "provider": provider,
                 "variants": variants, "photos": photos, "errors": {},
                 "created": dt.datetime.now().isoformat(timespec="seconds")}
            ai["sets"].append(s)
            self.calendars.save(st)
            return s

    def update_ai_set(self, year, set_id, **values):
        with self._lock(int(year)):
            st = self._generated(year)
            ai = _ai_state(st)
            s = self._set(ai, set_id)
            merged = {k: values.get(k) if values.get(k) is not None else s[k]
                      for k in ("name", "prompt", "provider", "photos", "variants")}
            s["name"], s["prompt"], s["photos"], s["variants"] = self._validate_set(
                st, merged["name"], merged["prompt"], merged["provider"], merged["photos"], merged["variants"])
            s["provider"] = merged["provider"]
            self.calendars.save(st)
            return s

    def delete_ai_set(self, year, set_id):
        with self._lock(int(year)):
            st = self._generated(year)
            ai = _ai_state(st)
            self._set(ai, set_id)
            gone = [vid for vid, v in ai["variants"].items() if v["set"] == set_id]
            for vid in gone:
                self._drop_variant(st, ai, int(year), vid)
            ai["sets"] = [s for s in ai["sets"] if s["id"] != set_id]
            self.calendars.save(st)

    # ------------------------------------------------------------------ generate
    def start_ai_generate(self, year, set_id):
        year = int(year)
        st = self._generated(year)
        if not st["options"].get("ai_enabled"):
            raise ValueError("Switch on AI enhancements in the calendar options first.")
        s = self._set(_ai_state(st), set_id)
        self.ai_provider(s["provider"])  # fail fast if not configured
        return self.jobs.submit("ai", year, lambda job: self._ai_generate(job, year, set_id))

    def _ai_generate(self, job, year, set_id):
        with self._lock(year):
            st = self._generated(year)
            ai = _ai_state(st)
            s = self._set(ai, set_id)
            provider = self.ai_provider(s["provider"])
            meta = CATALOGUE[s["provider"]]
            api = self.api()
            folder = os.path.join(self.paths.config, "ai", str(year))
            os.makedirs(folder, exist_ok=True)
            s["errors"] = {}
            total = len(s["photos"]) * s["variants"]
            made = done = 0
            for a in s["photos"]:
                src = self._cached_or_fetch(f"print{SOURCE_PX}", ImageCache.key(a),
                                            lambda a=a: downscale(api.fullsize(a), SOURCE_PX))
                if not src:
                    s["errors"][a] = "Could not download this photo from Immich."
                    done += s["variants"]
                    continue
                for _ in range(s["variants"]):
                    done += 1
                    job.update(f"Asking {meta['label']} to change photo "
                               f"{s['photos'].index(a) + 1} of {len(s['photos'])}… ({done}/{total})",
                               done - 1, total)
                    try:
                        out = provider.edit(src[0], s["prompt"])
                    except AIError as e:
                        if e.status in (401, 403):
                            raise  # a bad key fails the whole job
                        s["errors"][a] = str(e)
                        if e.refused:
                            break  # asking again won't help
                        continue
                    vid = uuid.uuid4().hex[:12]
                    jpeg, _size = fit_jpeg(out, 4096, quality=92)
                    with open(os.path.join(folder, f"{vid}.jpg"), "wb") as f:
                        f.write(jpeg)
                    ai["variants"][vid] = {"asset": a, "set": set_id, "file": f"{vid}.jpg",
                                           "provider": s["provider"], "model": provider.model,
                                           "prompt": s["prompt"], "cost": meta["price"],
                                           "created": dt.datetime.now().isoformat(timespec="seconds")}
                    made += 1
                    self.calendars.save(st)  # keep what's done if a later call fails
            job.update("Finished", total, total)
            self.calendars.save(st)
            return {"made": made, "failed": len(s["errors"]),
                    "errors": {a[:8]: m for a, m in s["errors"].items()}}

    # ------------------------------------------------------------------ choose
    def choose_variant(self, year, asset_id, variant_id=None):
        with self._lock(int(year)):
            st = self._generated(year)
            ai = _ai_state(st)
            if variant_id:
                v = ai["variants"].get(variant_id)
                if not v or v["asset"] != asset_id:
                    from .service import NotFound
                    raise NotFound("No such version of that photo")
                ai["chosen"][asset_id] = variant_id
            else:
                ai["chosen"].pop(asset_id, None)
            self._months_changed(st, asset_id)
            self.calendars.save(st)
            return {"asset": asset_id, "chosen": ai["chosen"].get(asset_id)}

    def _months_changed(self, st, asset_id):
        for m in range(1, 13):
            ms = st["months"][str(m)]
            if asset_id in ms["photo_ids"]:
                self._changed(st, ms)

    def _drop_variant(self, st, ai, year, vid):
        v = ai["variants"].pop(vid, None)
        if not v:
            return
        if ai["chosen"].get(v["asset"]) == vid:
            ai["chosen"].pop(v["asset"])
            self._months_changed(st, v["asset"])
        try:
            os.remove(os.path.join(self.paths.config, "ai", str(year), v["file"]))
        except FileNotFoundError:
            pass

    # ------------------------------------------------------------------ images
    def ai_variant_path(self, year, vid):
        if not VARIANT_RE.match(vid or ""):
            from .service import NotFound
            raise NotFound("No such image")
        p = os.path.join(self.paths.config, "ai", str(int(year)), f"{vid}.jpg")
        if not os.path.exists(p):
            from .service import NotFound
            raise NotFound("No such image")
        return p

    def ai_variant_image(self, year, vid, max_px=1440):
        key = ImageCache.key("ai", year, vid, max_px)
        hit = self.cache.lookup("ai", key)
        if hit:
            return hit
        with open(self.ai_variant_path(year, vid), "rb") as f:
            blob = f.read()
        blob, ctype = downscale((blob, "image/jpeg"), max_px)
        self.cache.store("ai", key, blob, ctype)
        return blob, ctype

    def chosen_variants(self, st):
        """{asset: variant_id} that apply to rendering (empty when AI is switched off)."""
        if not st["options"].get("ai_enabled"):
            return {}
        ai = st.get("ai") or {}
        return {a: v for a, v in (ai.get("chosen") or {}).items() if v in (ai.get("variants") or {})}


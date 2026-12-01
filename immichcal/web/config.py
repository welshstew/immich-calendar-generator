"""Paths, settings (Immich URL / API key) and JSON persistence under /config."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass


@dataclass
class Paths:
    config: str
    output: str

    @classmethod
    def from_env(cls):
        return cls(os.environ.get("CONFIG_DIR", "/config"), os.environ.get("OUTPUT_DIR", "/output"))

    @property
    def settings(self):
        return os.path.join(self.config, "settings.json")

    @property
    def groups(self):
        return os.path.join(self.config, "groups.json")

    @property
    def cache(self):
        return os.path.join(self.config, "cache")

    def calendar(self, year):
        return os.path.join(self.config, "calendars", f"{int(year)}.json")

    def ensure(self):
        for d in (self.config, self.output, self.cache, os.path.join(self.config, "calendars")):
            os.makedirs(d, exist_ok=True)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path, data, mode=None):
    """Atomic write (temp file + rename) so a crash never leaves half a file."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def mask_key(key):
    """Show only the last 4 characters of an API key."""
    if not key:
        return ""
    if len(key) <= 8:
        return "•" * 8
    return "•" * 8 + key[-4:]


class SettingsStore:
    """Immich connection settings. IMMICH_URL / IMMICH_API_KEY env vars take precedence."""

    def __init__(self, paths: Paths, environ=None):
        self.paths = paths
        self.env = os.environ if environ is None else environ
        self.lock = threading.Lock()

    def _saved(self):
        return read_json(self.paths.settings, {})

    def effective(self):
        s = self._saved()
        url_env, key_env = self.env.get("IMMICH_URL"), self.env.get("IMMICH_API_KEY")
        return {
            "immich_url": url_env or s.get("immich_url", ""),
            "api_key": key_env or s.get("api_key", ""),
            "insecure": bool(s.get("insecure", False)),
            "url_from_env": bool(url_env),
            "key_from_env": bool(key_env),
        }

    def public(self):
        """Settings safe to show in the UI / return from the API (key masked)."""
        e = self.effective()
        key = e.pop("api_key")
        e["api_key_masked"] = mask_key(key)
        e["has_key"] = bool(key)
        return e

    # -- AI image providers ---------------------------------------------- #
    def ai_config(self, name):
        """Effective config for one AI provider (env var key wins over the saved one)."""
        from ..ai.providers import CATALOGUE
        meta = CATALOGUE[name]
        saved = (self._saved().get("ai") or {}).get(name, {})
        env_key = self.env.get(meta["key_env"]) if meta["key_env"] else None
        env_url = (self.env.get(meta["url_env"]) or "").strip() if meta.get("url_env") else ""
        return {"enabled": bool(saved.get("enabled", False) or env_key or env_url),
                "api_key": env_key or saved.get("api_key", ""),
                "model": saved.get("model", ""), "base_url": env_url or saved.get("base_url", ""),
                "key_from_env": bool(env_key), "url_from_env": bool(env_url)}

    def ai_public(self):
        from ..ai.providers import CATALOGUE
        out = {}
        for name, meta in CATALOGUE.items():
            c = self.ai_config(name)
            ready = c["enabled"] and (bool(c["api_key"]) or meta["where"] == "local") and \
                (meta["where"] != "local" or bool(c["base_url"]))
            out[name] = {"enabled": c["enabled"], "has_key": bool(c["api_key"]),
                         "api_key_masked": mask_key(c["api_key"]), "key_from_env": c["key_from_env"],
                         "model": c["model"], "base_url": c["base_url"],
                         "url_from_env": c["url_from_env"], "ready": ready}
        return out

    def save_ai(self, name, enabled=None, api_key=None, model=None, base_url=None):
        from ..ai.providers import CATALOGUE
        if name not in CATALOGUE:
            raise ValueError(f"Unknown AI provider: {name}")
        with self.lock:
            s = self._saved()
            ai = s.setdefault("ai", {})
            p = ai.setdefault(name, {})
            if enabled is not None:
                p["enabled"] = bool(enabled)
            if api_key and "•" not in api_key:
                p["api_key"] = api_key.strip()
            if model is not None:
                p["model"] = model.strip()
            if base_url is not None:
                b = base_url.strip()
                if b and not b.startswith(("http://", "https://")):
                    raise ValueError("The base URL must start with http:// or https://")
                p["base_url"] = b
            write_json(self.paths.settings, s, mode=0o600)
        return self.ai_public()[name]

    def save(self, immich_url=None, api_key=None, insecure=None):
        with self.lock:
            s = self._saved()
            if immich_url is not None:
                s["immich_url"] = immich_url.strip()
            # A blank or masked key from the form means "keep the current key".
            if api_key and "•" not in api_key:
                s["api_key"] = api_key.strip()
            if insecure is not None:
                s["insecure"] = bool(insecure)
            write_json(self.paths.settings, s, mode=0o600)
        return self.public()

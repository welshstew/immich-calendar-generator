"""On-disk image cache keyed by Immich asset / person id."""

import os
import re
import tempfile

_EXT = {"image/jpeg": "jpg", "image/webp": "webp", "image/png": "png", "image/avif": "avif"}
_CTYPE = {v: k for k, v in _EXT.items()}
_SAFE = re.compile(r"[^A-Za-z0-9_-]")


class ImageCache:
    def __init__(self, root):
        self.root = root

    def _dir(self, kind):
        d = os.path.join(self.root, kind)
        os.makedirs(d, exist_ok=True)
        return d

    @staticmethod
    def key(*parts):
        return _SAFE.sub("_", "-".join(str(p) for p in parts if p))

    def lookup(self, kind, key):
        d = self._dir(kind)
        for ext, ctype in _CTYPE.items():
            path = os.path.join(d, f"{key}.{ext}")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    return f.read(), ctype
        return None

    def store(self, kind, key, blob, ctype):
        d = self._dir(kind)
        ext = _EXT.get(ctype, "jpg")
        fd, tmp = tempfile.mkstemp(dir=d, suffix=".part")
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.replace(tmp, os.path.join(d, f"{key}.{ext}"))

    def get(self, kind, key, fetch):
        """Return (blob, ctype), calling fetch() and storing the result on a miss."""
        hit = self.lookup(kind, key)
        if hit:
            return hit
        blob, ctype = fetch()
        self.store(kind, key, blob, ctype)
        return blob, ctype

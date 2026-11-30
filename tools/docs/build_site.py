#!/usr/bin/env python3
"""Assemble the GitHub Pages site: docs/ plus the README as install.md.

    python tools/docs/build_site.py [out_dir]     (default: _site_src)

Links in the README that point into docs/ become site-relative; links to other
repo files become GitHub URLs, so every link works on the published site.
"""

import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPO = "https://github.com/welshstew/immich-calendar-generator"


def fix_link(target):
    if re.match(r"^(https?:|mailto:|#)", target):
        return target
    if target.startswith("docs/") and not target.endswith("/"):
        return target[len("docs/"):]  # a page or image that is on the site
    kind = "tree" if target.endswith("/") or "." not in os.path.basename(target.split("#")[0]) else "blob"
    return f"{REPO}/{kind}/main/{target}"


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "_site_src")
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(os.path.join(ROOT, "docs"), out)
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    readme = re.sub(r"(!?\[[^\]]*\])\(([^)\s]+)\)", lambda m: f"{m.group(1)}({fix_link(m.group(2))})", readme)
    readme = re.sub(r'src="docs/', 'src="', readme)
    with open(os.path.join(out, "install.md"), "w", encoding="utf-8") as f:
        f.write(readme)
    print(f"Site source in {out}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""End-to-end check of the built image against the mock Immich.

    python tests/e2e_container.py [--image immich-family-calendar:dev] [--cli podman]

Starts the mock on the host, runs the container with IMMICH_URL/IMMICH_API_KEY,
generates the 2027 calendar, exports HTML + PDF, then checks:
  * the PDF has 13 A4 pages;
  * every birthday face in the exported HTML sits in the square for that date;
  * the API key never appears in the container log.
"""

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from mock_immich import MockImmich  # noqa: E402

KEY = "e2e-key-12345678"
YEAR = 2027


def call(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def wait_job(base, job, timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        job = call(base, "GET", f"/api/jobs/{job['id']}")
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.5)
    raise TimeoutError(job)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="immich-family-calendar:dev")
    ap.add_argument("--cli", default=shutil.which("docker") and "docker" or "podman")
    ap.add_argument("--port", type=int, default=8089)
    ap.add_argument("--mock-port", type=int, default=2298)
    a = ap.parse_args()

    from pypdf import PdfReader

    work = tempfile.mkdtemp(prefix="ifc-e2e-", dir=os.path.join(HERE, ".."))
    os.makedirs(f"{work}/config"), os.makedirs(f"{work}/output")
    name = "ifc-e2e-check"
    host = "host.containers.internal" if a.cli == "podman" else "host.docker.internal"
    extra = [] if a.cli == "podman" else ["--add-host", "host.docker.internal:host-gateway"]
    failures = []
    with MockImmich("0.0.0.0", a.mock_port, key=KEY) as mock:
        subprocess.run([a.cli, "rm", "-f", name], capture_output=True)
        subprocess.run([a.cli, "run", "-d", "--name", name, "-p", f"{a.port}:8080", *extra,
                        "-e", f"IMMICH_URL=http://{host}:{a.mock_port}", "-e", f"IMMICH_API_KEY={KEY}",
                        "-v", f"{work}/config:/config", "-v", f"{work}/output:/output", a.image],
                       check=True, capture_output=True)
        base = f"http://127.0.0.1:{a.port}"
        try:
            for _ in range(60):
                try:
                    call(base, "GET", "/healthz")
                    break
                except OSError:
                    time.sleep(0.5)
            print("connection:", call(base, "POST", "/api/settings/test", {}))
            job = wait_job(base, call(base, "POST", f"/api/calendars/{YEAR}/generate", {}))
            assert job["status"] == "done", job
            for m in range(1, 13):
                call(base, "POST", f"/api/calendars/{YEAR}/months/{m}/approve", {"approved": True})
            call(base, "POST", f"/api/calendars/{YEAR}/finalize", {"finalized": True})
            job = wait_job(base, call(base, "POST", f"/api/calendars/{YEAR}/export", {"pdf": True}))
            assert job["status"] == "done", job
            files = job["result"]["files"]
            print("exported:", files)

            pdf = PdfReader(os.path.join(work, "output", next(f for f in files if f.endswith(".pdf"))))
            sizes = {(round(float(p.mediabox.width)), round(float(p.mediabox.height))) for p in pdf.pages}
            print(f"PDF: {len(pdf.pages)} pages, sizes {sizes}")
            if len(pdf.pages) != 13:
                failures.append(f"expected 13 pages, got {len(pdf.pages)}")
            if not all(abs(w - 595) <= 2 and abs(h - 842) <= 2 for w, h in sizes):
                failures.append(f"pages are not A4: {sizes}")

            html = open(os.path.join(work, "output", next(f for f in files if f.endswith(".html"))),
                        encoding="utf-8").read()
            people = {p["id"]: p for p in mock.world.people}
            pages = html.split("<section class='page'")[1:]
            checked = 0
            for month, page in enumerate(pages, 1):
                for chunk in page.split("<div class='day")[1:]:  # one chunk per day cell
                    num = re.match(r"[^']*'><span class='n'>(\d+)</span>", chunk)
                    for pid in re.findall(r"data-person='([^']+)'", chunk):
                        born = dt.date.fromisoformat(people[pid]["birthDate"])
                        want = 28 if (born.month, born.day) == (2, 29) else born.day
                        day = int(num.group(1)) if num else 0
                        ok = born.month == month and day == want
                        print(f"  {people[pid]['name']:<12} on {month:>2}/{day:<2} {'ok' if ok else 'WRONG'}")
                        checked += 1
                        if not ok:
                            failures.append(f"{people[pid]['name']} in wrong square")
            if checked != 5:
                failures.append(f"expected 5 faces on the grid, found {checked}")

            # Print-service PDF (A3 double, 3 mm bleed) and Vistaprint pack, rendered in the container.
            job = wait_job(base, call(base, "POST", f"/api/calendars/{YEAR}/export",
                                      {"printer": "doxzoo", "format": "a3-double"}))
            assert job["status"] == "done", job
            pdf = PdfReader(os.path.join(work, "output", job["result"]["files"][0]))
            w, h = round(float(pdf.pages[0].mediabox.width)), round(float(pdf.pages[0].mediabox.height))
            print(f"Doxzoo A3: {len(pdf.pages)} pages, {w}x{h} pt (A3 + bleed = 1208x859)")
            if len(pdf.pages) != 26 or abs(w - 1208) > 2 or abs(h - 859) > 2:
                failures.append("Doxzoo A3 PDF has the wrong size or page count")
            job = wait_job(base, call(base, "POST", f"/api/calendars/{YEAR}/vistaprint",
                                      {"format": "a4-double"}))
            assert job["status"] == "done", job
            import zipfile
            with zipfile.ZipFile(os.path.join(work, "output", job["result"]["files"][0])) as z:
                jpgs = [n for n in z.namelist() if n.endswith(".jpg")]
                pngs = [n for n in z.namelist() if n.startswith("faces/")]
            print(f"Vistaprint pack: {len(jpgs)} images, {len(pngs)} faces")
            if len(jpgs) != 13 or len(pngs) != 5:
                failures.append("Vistaprint pack is incomplete")

            logs = subprocess.run([a.cli, "logs", name], capture_output=True, text=True)
            if KEY in logs.stdout + logs.stderr:
                failures.append("API key appears in the container log")
        finally:
            subprocess.run([a.cli, "rm", "-f", name], capture_output=True)
            shutil.rmtree(work, ignore_errors=True)

    if failures:
        print("FAILED:\n  " + "\n  ".join(failures))
        sys.exit(1)
    print("E2E OK")


if __name__ == "__main__":
    main()

"""PDF export via a headless Chrome / Chromium / Edge."""

import os
import shutil
import subprocess
import sys
import tempfile


def _stderr(msg):
    print(msg, file=sys.stderr, flush=True)


def find_browser():
    env = os.environ.get("CHROMIUM_PATH")
    if env and os.path.exists(env):
        return env
    for name in ("chromium-headless-shell", "google-chrome", "google-chrome-stable", "chromium",
                 "chromium-browser", "msedge", "microsoft-edge"):
        p = shutil.which(name)
        if p:
            return p
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if os.path.exists(p):
            return p
    return None


def to_pdf(html_path, pdf_path, log=_stderr, timeout=300):
    browser = find_browser()
    if not browser:
        log("  ! No Chrome/Chromium/Edge found - open the HTML and use Print > Save as PDF.")
        return False
    with tempfile.TemporaryDirectory() as profile:
        # chromium-headless-shell is always headless and predates --headless=new.
        mode = "--headless" if "headless-shell" in os.path.basename(browser) else "--headless=new"
        cmd = [browser, mode, "--disable-gpu", "--no-sandbox",
               "--disable-dev-shm-usage", f"--user-data-dir={profile}",
               "--no-pdf-header-footer", "--virtual-time-budget=15000",
               f"--print-to-pdf={os.path.abspath(pdf_path)}",
               "file://" + os.path.abspath(html_path)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    ok = os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0
    if not ok:
        log("  ! PDF export failed: " + (r.stderr or "")[-400:])
    return ok


def screenshot(html_path, png_path, width, height, scale=1.0, log=_stderr, timeout=180):
    """Render an HTML file to a PNG of width x height CSS px at the given device scale."""
    browser = find_browser()
    if not browser:
        log("  ! No Chrome/Chromium/Edge found - cannot render images.")
        return False
    with tempfile.TemporaryDirectory() as profile:
        mode = "--headless" if "headless-shell" in os.path.basename(browser) else "--headless=new"
        cmd = [browser, mode, "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
               f"--user-data-dir={profile}", "--hide-scrollbars",
               f"--window-size={int(width)},{int(height)}",
               f"--force-device-scale-factor={scale}", "--virtual-time-budget=15000",
               f"--screenshot={os.path.abspath(png_path)}",
               "file://" + os.path.abspath(html_path)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    ok = os.path.exists(png_path) and os.path.getsize(png_path) > 0
    if not ok:
        log("  ! Screenshot failed: " + (r.stderr or "")[-400:])
    return ok

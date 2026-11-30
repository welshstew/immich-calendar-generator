"""PDF export via a headless Chrome / Chromium / Edge."""

import os
import shutil
import signal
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


def _run(cmd, timeout):
    """Run a browser command; on timeout kill its whole process group (Chrome helpers too)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    try:
        _out, err = proc.communicate(timeout=timeout)
        return err, False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        proc.communicate()
        return "timed out", True


def screenshot(html_path, png_path, width, height, scale=1.0, log=_stderr, timeout=60,
               attempts=3):
    """Render an HTML file (or an http(s) URL) to a PNG of width x height CSS px.

    Headless Chrome occasionally stalls on very large screenshots, so each attempt
    is time-limited and retried.
    """
    browser = find_browser()
    if not browser:
        log("  ! No Chrome/Chromium/Edge found - cannot render images.")
        return False
    mode = "--headless" if "headless-shell" in os.path.basename(browser) else "--headless=new"
    err = ""
    for _attempt in range(attempts):
        with tempfile.TemporaryDirectory() as profile:
            cmd = [browser, mode, "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
                   f"--user-data-dir={profile}", "--hide-scrollbars",
                   "--run-all-compositor-stages-before-draw",
                   f"--window-size={int(width)},{int(height)}",
                   f"--force-device-scale-factor={scale}", "--virtual-time-budget=15000",
                   f"--screenshot={os.path.abspath(png_path)}",
                   html_path if html_path.startswith(("http://", "https://"))
                   else "file://" + os.path.abspath(html_path)]
            err, timed_out = _run(cmd, timeout)
        if not timed_out and os.path.exists(png_path) and os.path.getsize(png_path) > 0:
            return True
    log("  ! Screenshot failed: " + (err or "")[-400:])
    return False

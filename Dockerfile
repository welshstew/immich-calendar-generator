# Immich Family Calendar: web UI + headless Chromium for PDF export.
FROM python:3.12-slim AS runtime

ARG VERSION=dev
LABEL org.opencontainers.image.title="Immich Family Calendar" \
      org.opencontainers.image.description="Printable family birthday calendar built from your Immich people and photos" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/welshstew/immich-calendar-generator" \
      org.opencontainers.image.version="${VERSION}"

# chromium-headless-shell: PDF export (no desktop/GTK dependencies).  tzdata: TZ support.  setpriv (util-linux, already in the
# base image) drops root to PUID/PGID, so no gosu/su-exec is needed.
# apt over HTTPS: avoids stale/corrupt packages from transparent HTTP caches.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends chromium-headless-shell tzdata ca-certificates \
 && rm -rf /var/lib/apt/lists/* /usr/share/doc/* /usr/share/man/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY immichcal ./immichcal
COPY immich_calendar.py ./
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh && python -m compileall -q immichcal

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CONFIG_DIR=/config \
    OUTPUT_DIR=/output \
    PORT=8080 \
    PUID=99 \
    PGID=100 \
    TZ=Europe/London \
    HOME=/tmp \
    CHROMIUM_PATH=/usr/bin/chromium-headless-shell

VOLUME ["/config", "/output"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'), timeout=4)" || exit 1

ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "immichcal.web"]

# ---------------------------------------------------------------------------
# Test stage: runs the full test suite (including real PDF/image rendering with
# this image's Chromium) during the build.  Not part of the shipped image.
#   docker build --target test .
# ---------------------------------------------------------------------------
FROM runtime AS test
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
RUN python -m pytest -q -p no:cacheprovider tests

# The default target is the runtime image.
FROM runtime

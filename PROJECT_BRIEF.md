I want to turn an existing Python script into a Docker container with a web front end, which I'll run on my Unraid server next to Immich.

## What already exists
`immich_calendar.py` in this repo is a working, tested command-line tool (Python standard library only). It connects to my Immich server's API and builds a printable A4 family birthday calendar:
- It reads named people from Immich (GET /api/people) and uses each person's birthDate.
- Each person's face crop (GET /api/people/{id}/thumbnail) goes on their birthday square.
- Each month's main picture is a collage of photos of that month's birthday people (POST /api/search/metadata with personIds, favourites first, group shots preferred). Photo previews come from GET /api/assets/{id}/thumbnail?size=preview.
- Months with no birthdays use random favourites (POST /api/search/random).
- If an album named "Calendar <year> - <Month>" exists, that month uses its photos instead.
- It has a cover page and writes one self-contained HTML file. It can also print a PDF using headless Chrome.
Read it fully before starting. Keep its rendering (CSS, layout, photo-selection logic) as the core. Refactor it into importable modules rather than rewriting it, and keep the command-line tool working.

## What I want
A single Docker container that serves a web UI on port 8080 (configurable) where I can:
1. **Settings:** enter my Immich URL and API key, test the connection, and save. Read IMMICH_URL and IMMICH_API_KEY from environment variables if set. Save settings to /config/settings.json. Never log or display the full API key; mask it in the UI.
2. **People:** see everyone in Immich with their face, name and date of birth. Clearly flag named people with no date of birth (and link to them in Immich so I can fix it). Tick or untick who goes on the calendar.
3. **Calendar options:** year (default next year), title, photos per month, Monday- or Sunday-first weeks, show ages on or off, cover on or off, favourites first, album prefix.
4. **Generate:** run as a background job with a progress display (e.g. "Downloading March photos… 4/6"), so the page doesn't hang. Show a clear error if Immich can't be reached or the key is wrong.
5. **Preview and edit:** show each month as a thumbnail. For any month I can:
   - reshuffle that month's photos only;
   - swap a single photo for another photo of the same birthday person (show a picker of candidates from Immich);
   - pin photos so they stay through reshuffles.
   Save these choices per calendar year in /config so I can come back and continue later.
6. **Export:** download the finished HTML and an A4 PDF. Make the PDF inside the container with headless Chromium (Playwright or the Chromium package). Pages must have no margins and keep background colours. Keep past exports in /output with the year and a timestamp in the filename.

## Technical requirements
- Python 3.12 with FastAPI and Uvicorn, or Flask if you think it's simpler. Use server-rendered pages plus a little JavaScript (htmx or plain JS). No heavy front-end build step.
- Cache downloaded face and photo images in /config/cache, keyed by asset ID, so regenerating is fast.
- Volumes: /config (settings, saved choices, cache) and /output (exports). Use PUID, PGID and TZ environment variables in the usual Unraid / linuxserver style, defaulting to 99, 100 and Europe/London.
- Immich will usually be on the same LAN or Docker network, e.g. http://192.168.1.20:2283 or http://immich_server:2283. Support an "accept self-signed certificate" option.
- The container never writes to Immich; it only needs read access. Note the API key permissions needed in the README.
- Add a Docker HEALTHCHECK, run as a non-root user, and keep the image as small as is reasonable with Chromium included.
- Build for both linux/amd64 and linux/arm64.

## Deliverables
1. The app code, a Dockerfile and docker-compose.yml.
2. An Unraid Community Applications template XML (my-immich-family-calendar.xml) with port, paths, environment variables, WebUI link, icon and description filled in.
3. A GitHub Actions workflow that builds and pushes a multi-arch image to GHCR on tag.
4. A README covering setup, Unraid install (template and manual "Add Container"), Immich API key creation, and printing tips (A4, no margins, background graphics on).
5. Tests: build a mock Immich server (a small HTTP server returning fake people with birthdays, generated face images and photos, favourites, a "Calendar 2027 - August" album, and a 401 for a wrong key). Write pytest tests against it covering people loading, missing birthdays, a 29 February birthday in a non-leap year, the album override, reshuffle and pin, and wrong-key or unreachable errors. Run the tests. Build the image, start the container against the mock, generate a PDF, and confirm it has 13 A4 pages. Take a screenshot of a month page and check the faces are in the right squares.

Work in stages: refactor the core, then the API and background jobs, then the UI, then the container, then the Unraid template and CI. Run the tests after each stage. Ask me before adding anything I haven't asked for.

Immich
v3.3.5

Also allow grouping of people into separate groups (i.e. friend group 1, friend group 2, close family, wider family)



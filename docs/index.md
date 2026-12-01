# Immich Family Calendar

A printable family birthday calendar made from your [Immich](https://immich.app) library, with a small web app you run on Unraid (or anywhere with Docker).

![Reviewing a month: the page as it will print, with photos of the birthday people](images/review.jpg)

- Everyone in Immich with a **date of birth** gets their face on their birthday.
- Each month's picture is a **collage of that month's birthday people**; months without birthdays use your favourites, and an album like `Calendar 2027 - March` hand-picks a month.
- Review every month in the browser: **click a photo to cycle it**, pin, swap, or **move and zoom** onto a face, then approve and finalise.
- Export an **A4 PDF**, **A4/A3 Double** (middle-binding) calendars, a **Vistaprint upload pack**, or print-ready PDFs for **YouLovePrint** and **Doxzoo**.
- **Read-only**: it never changes anything in Immich.

## Documentation

| | |
| --- | --- |
| [Install and set up](install.md) | Immich API key, Unraid template or Docker Compose, settings, printing, troubleshooting |
| [User guide](user-guide.md) | Step by step with screenshots: people and groups, generating, reviewing, exporting |
| [Coming from Google Photos](google-photos.md) | No Immich yet? Move your photos from Google Photos (or folders) into Immich, then make the calendar |
| [AI enhancements](ai-guide.md) | Optional: change chosen photos with AI (Gemini, OpenAI, FLUX or your own server), and what each allows |

## Get it

- Image: `ghcr.io/welshstew/immich-family-calendar:latest` (amd64 and arm64)
- Source and issues: [github.com/welshstew/immich-calendar-generator](https://github.com/welshstew/immich-calendar-generator)
- Releases: [github.com/welshstew/immich-calendar-generator/releases](https://github.com/welshstew/immich-calendar-generator/releases)

*The people in the screenshots are fictional and AI-generated.*

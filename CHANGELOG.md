# Changelog

## Unreleased

- **Months without birthdays** now feature the other people on the calendar, shared out across those months so everyone turns up and no two months show the same person (new calendars; existing ones keep favourites until you change the option). Choose **Favourite photos** or **Photos from an album** under *Months without birthdays*; an album is split between the months so no photo repeats.
- **Local AI on your own NVIDIA GPU:** `deploy/local-gpu` builds stable-diffusion.cpp's `sd-server` for your card (including RTX 50-series), downloads Qwen-Image-Edit-2511 and runs it next to the calendar with Podman or Docker. The new `LOCAL_AI_URL` variable switches on the Local server provider and sets its address.
- **AI enhancements:** xAI **Grok Imagine** is a new provider (Settings → AI image providers, or `XAI_API_KEY`). Uses `grok-imagine-image-2.0` by default.
- **Fixed:** months without birthdays could repeat photos from other months (a featured person's photos include group shots from birthday months). They now never reuse another month's photo, after generating or reshuffling; existing calendars fix themselves on the next **Update**, which only re-chooses the affected months.
- **Docs:** new guide, [Coming from Google Photos](docs/google-photos.md): export with Google Takeout, import into Immich with immich-go, name people and add birthdays, then make the calendar. Also covers photos in folders or on a phone.

## 1.2.1

- People page: **Hide all** hides everyone without a date of birth in one click, and **Show all again** brings them back.

## 1.2.0

- People page: hide people who have no date of birth and never will, so they stop appearing in the warnings. Hidden people stay in a collapsed list with **Show again**.
- People hidden in Immich no longer appear anywhere in the app. The *Include people hidden in Immich* calendar option is gone (the CLI keeps `--include-hidden`).

## 1.1.0

- **AI enhancements (optional):** set up Google Gemini, OpenAI, Black Forest Labs FLUX Kontext or a local OpenAI-compatible image server (e.g. stable-diffusion.cpp on your own GPU) in Settings. Pick calendar photos, group them into sets with a prompt (built-in "inspired-by" ideas included), generate 1–3 versions each, and choose a version or keep the original. Chosen versions are used in previews and every export. Includes a guide to providers, costs and what they allow.
- **New look ("print studio"):** a dark slate-teal workbench with your calendar pages laid on it like paper. The Calendar page now leads with the pages, with generating and options beside them; the month you're reviewing has crop marks round its page and takes on that month's colour; the twelve month colours form a colour bar that fills in as you approve each month. The calendar's own fonts and one consistent set of line icons are used throughout, with clearer headings and larger small buttons.
- **Shared birthdays:** when several people are born on the same day, the caption names them together ("Tom and Jess turn 9 on the 14th"); the day square shows two faces side by side, three as an overlapping stack, and four or more as two faces and a "+N" disc with "5 birthdays". Clashing first names get a surname initial ("Sam K., Sam L."), and same-day order is stable. Applies to A4 and the A4/A3 Double formats, including a 29 February birthday landing on the 28th.
- **Fixed:** the People page's person cards were squeezed after the AI picker was added; the AI guide's provider table ran off the page; the review page now stacks on narrow screens; the photo strip kept losing its AI marker after an edit.

## 1.0.0

First release: a web app and container that make a printable family birthday calendar from your Immich library.

- **People and birthdays from Immich**: everyone with a name and date of birth, their face on their birthday; people without a birthday are flagged with a link to fix them in Immich. 29 February birthdays show on 28 February in non-leap years.
- **Groups**: sort people into groups (someone can be in several) and tick or untick a whole group.
- **Photo choice**: each month is a collage of that month's birthday people (group shots first, favourites first); months without birthdays use favourites; an album such as `Calendar 2027 - March` hand-picks a month (works with Immich v3, where album details no longer include their photos).
- **Review in the browser**: click a photo to cycle to the next one of the same person, pin, swap from a list, or move and zoom onto a face; approve each month, then finalise. Exports unlock only after finalising.
- **Exports**: A4 portrait HTML + PDF; A4/A3 Double middle-binding calendars; a Vistaprint upload pack (300 DPI images, face stickers, instructions); print-ready PDFs with bleed for YouLovePrint and Doxzoo.
- **Container**: `ghcr.io/welshstew/immich-family-calendar` for amd64 and arm64, read-only Immich access, PUID/PGID/TZ, non-root, healthcheck, bundled fonts, Unraid template.
- **Command-line tool**: the original `immich_calendar.py` still works with no dependencies.
- **Docs**: install guide and illustrated user guide at https://welshstew.github.io/immich-calendar-generator/ (screenshots use a fictional, AI-generated test family).

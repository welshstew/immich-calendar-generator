# Changelog

## Unreleased

- **Design review fixes:** the Calendar page now leads with your pages, with generating and options in a side column (options fold away once the calendar exists); one consistent line-icon set replaces the emoji; quieter field labels and serif card headings; ticked people no longer all carry a coloured border; small buttons are at least 32px; photo numbers no longer depend on the button row's height.
- **Shared birthdays:** when several people are born on the same day, the caption names them together ("Tom and Jess turn 9 on the 14th"); the day square shows two faces side by side, three as an overlapping stack, and four or more as two faces and a "+N" disc with "5 birthdays". Clashing first names get a surname initial ("Sam K., Sam L."), and the order is stable (by name). Applies to A4 and the A4/A3 Double formats, including a 29 February birthday landing on the 28th.
- **New look ("print studio"):** the app is a dark slate-teal workbench with your calendar pages laid on it like paper, crop marks round the page you're reviewing, the twelve month colours as a colour bar (filled once a month is approved), each review page tinted in its month's colour, and the calendar's own fonts throughout.
- Fixed: the AI photo picker's styles squeezed the person cards on the People page, and the AI guide's provider table ran off the page.
- **AI enhancements (optional):** set up Google Gemini, OpenAI, Black Forest Labs FLUX Kontext or a local OpenAI-compatible image server (e.g. stable-diffusion.cpp on your own GPU) in Settings. Pick calendar photos, group them into sets with a prompt (built-in "inspired-by" ideas included), generate 1–3 versions each, and choose a version or keep the original. Chosen versions are used in previews and every export. Includes a guide to providers, costs and what they allow.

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

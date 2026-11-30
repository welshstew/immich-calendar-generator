# Design system: Print studio

The app is a print-prep workbench. The calendar pages are paper lying on a cutting mat; everything else
is the quiet studio around them. Styles live in `immichcal/web/static/app.css`.

## Intent

- **Who:** a parent on a home server, assembling a family birthday calendar once a year, usually on a laptop.
- **Task:** check each month's page, swap or nudge photos, approve, then export for the printer.
- **Feel:** a calm print studio. The paper page is always the brightest, most important thing on screen.

## Signature

- **The month colour bar**: the 12 print accents (`ACCENTS` in `immichcal/render.py`) as swatches.
  Hollow means not checked, solid means approved, the current month is raised and ringed in paper.
  Macro: `templates/_colourbar.html`. Used on the Calendar and month review pages.
- **The page takes its month's colour**: `body` gets `--m` (the route passes `accent_month`; other
  pages use today's month). `--m-lit` is `--m` mixed 48% with white in OKLab, so links in cards
  reach 4.5:1 for every month. Don't go above 48% or November and December fail.
- **Crop marks** around the page under review (`.sheet`), and a paper shadow on every page thumbnail.

## Tokens

| Token | Value | Use |
| --- | --- | --- |
| `--mat` | `#1c393d` | page background, with a faint cutting-mat grid (24px fine, 120px strong) |
| `--raised` / `--card` | `#234548` | cards, dialogs, photo tiles |
| `--well` / `--bg` | `#16302f` | inputs and other inset areas (darker than the surroundings) |
| `--line` | `rgb(255 255 255 / .11)` | all borders |
| `--ink` / `--muted` | `#e8efed` / `#9db6b1` | text (10.6:1 and 5.7:1 on the mat) |
| `--paper` / `--paper-ink` | `#fbfbf8` / `#1d1d1f` | primary buttons, toasts, selected chips, frame numbers |
| `--ok` `--warn` `--err` | `#82c995` `#f0ad6e` `#f29191` | status, on dark tints |

Always dark (`color-scheme: dark`); the app doesn't follow the OS light setting.

## Type

- **DM Serif Display** (bundled) for page titles (`h1`, clamp 2–2.6rem), section titles (1.6rem),
  birthday day numbers and page-thumbnail labels. Weight 400 only.
- **Nunito Sans** (bundled) for everything else. The year or qualifier beside a title is Nunito 300 at .55em, muted.
- Card headings `h2` are Nunito 700 at 1.05rem. No all-caps labels and no arrows tacked onto button text.

## Depth and shape

- Borders for app chrome (cards, tiles, inputs); shadows only on paper (pages and thumbnails),
  because paper is the one physical object.
- Radius: 8px for cards, 6px for photo tiles, 0 for paper.
- Buttons: transparent with a `--line` border; the primary button is paper-white. Disabled primary goes transparent and muted.
  `:active` scales to .97 (none with reduced motion).
- Photo action buttons are at least 32px. Images get a 1px inner outline at 10% white.

## Layout

- `main` max 1280px. The review page is the page (max 560px) on the left and the "desk" on the right,
  with a 40px gap; it stacks into one column below 820px.
- Step sequences (the AI page) use numbered paper discs: `h2.step > span`.

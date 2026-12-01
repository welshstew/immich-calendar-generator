# Coming from Google Photos

This app makes calendars from [Immich](https://immich.app), a photo server you run at home. It doesn't connect to Google Photos. If your photos are in Google Photos, copy them into Immich once, and from then on the calendar works from your own copy, offline.

**Why not connect to Google Photos directly?** Since March 2025, Google only lets other apps see photos you pick by hand, one at a time, and it has never shared its face groups (the "People" in Google Photos) with other apps. The calendar depends on finding photos of each person automatically, so it needs a photo server that recognises faces. Immich does, and it's free.

The same goes if your photos are just in folders or on your phone: put them in Immich first (see [No Google Photos?](#no-google-photos) below).

## What you'll need

- Somewhere to run Immich: an Unraid server, a NAS, or any computer with Docker. Immich's [install guide](https://immich.app) covers this; on Unraid it is in Community Applications.
- Disk space for your whole library, plus the same again while the Takeout download is on disk.
- [immich-go](https://github.com/simulot/immich-go), a free tool that uploads Google Takeout archives to Immich. Use **v0.32.0 or later** with Immich v3.

## 1. Export your photos from Google

1. Go to [Google Takeout](https://takeout.google.com).
2. Click **Deselect all**, then tick only **Google Photos**.
3. Choose **Export once**, file type **.zip** (immich-go can't read `.tgz` without extracting it first), and the largest file size so there are fewer parts.
4. Google emails you when the export is ready, which can take hours or days for a big library. Download **every** part into one folder.

## 2. Make an upload key in Immich

In Immich open **Account Settings → API Keys → New API Key** and name it `immich-go`. It needs these permissions:

`asset.read`, `asset.statistics`, `asset.update`, `asset.upload`, `asset.copy`, `asset.delete`, `asset.download`, `album.create`, `album.read`, `albumAsset.create`, `server.about`, `stack.create`, `tag.asset`, `tag.create`, `user.read`

This key can change your library, so keep it separate from the calendar's read-only key, and delete it when the import is done. (An administrator's key that also has `job.create` and `job.read` lets immich-go pause Immich's background jobs while it uploads, which makes a big import faster.)

## 3. Install immich-go

Download the file for your computer from the [latest release](https://github.com/simulot/immich-go/releases/latest):

| Computer | File |
| --- | --- |
| Windows | `immich-go_Windows_x86_64.zip` (unzip it to get `immich-go.exe`) |
| Mac | `immich-go_Darwin_x86_64.tar.gz`, or `brew install immich-go` |
| Linux | `immich-go_Linux_x86_64.tar.gz` |

Unpack it (`tar -xzf immich-go*.tar.gz` on Mac and Linux) and check it runs with `immich-go --version`.

## 4. Import

Point immich-go at your Immich address, the key from step 2, and **all** the Takeout parts at once. A photo's details are often in a different part from the photo itself, so importing the parts one by one loses information.

Try it first with `--dry-run`, which shows what would happen without uploading anything:

```sh
immich-go upload from-google-photos --server=http://192.168.1.20:2283 --api-key=YOUR-KEY --dry-run /path/to/takeout-*.zip
```

If that looks right, run it again without `--dry-run`:

```sh
immich-go upload from-google-photos --server=http://192.168.1.20:2283 --api-key=YOUR-KEY /path/to/takeout-*.zip
```

What comes across:

- **Dates, places and titles** from Google's metadata files.
- **Albums**: your Google Photos albums are recreated in Immich.
- **Archived photos** are included. **Trashed photos** are left out (add `--include-trashed` to keep them).
- **People's names**: where Google's metadata names people, immich-go adds them to the photos as tags. Google's face groups themselves don't transfer: Immich finds the faces again itself (next step).
- **Re-running is safe**: photos already in Immich aren't uploaded twice.

Photos that Google exported without a metadata file are skipped unless you add `--include-unmatched`. Edited photos can come across as both the original and the edited copy.

## 5. Let Immich find faces, then name people

After the upload, Immich detects and groups faces in the background. On a big library this can take hours; **Administration → Jobs** shows progress.

Then, in Immich:

1. Open **People** and give each person you want on the calendar a **name**. Searching for the tags from step 4 helps you find who's who.
2. Click each person and set their **date of birth**. This is what puts their face on their birthday.
3. Star some **favourites**: the calendar prefers them. Check that favourites came across from Google; if they didn't, star your best photos in Immich.

## 6. Make the calendar

Install this app and connect it to Immich with a **read-only** key, as described in the [install guide](install.md#1-create-an-immich-api-key). Then follow the [user guide](user-guide.md). Everyone you named with a birthday appears on the **People** page.

New photos you take later can go straight to Immich with its phone app, so you only need Takeout once.

## No Google Photos?

- **Photos in folders** (on a PC, a NAS or a backup drive): `immich-go upload from-folder` uploads them, or use Immich's own [external library](https://immich.app) feature to index them where they are.
- **Photos on your phone**: the Immich app for Android and iPhone backs them up.
- **Another photo server** (PhotoPrism, Synology Photos, Nextcloud): the calendar only reads from Immich for now. You can run Immich alongside your current server and point it at the same folders.

Either way, Immich does the face recognition and keeps the names and birthdays, and the calendar reads them from there.

# User guide

How to make a family birthday calendar from your Immich photos, step by step.

> **About the people in these pictures:** the Smith, Jones and Brown families are fictional. Their photos were generated with AI (Google Gemini) for testing and documentation, and none of them show real people. See [`tests/assets/family/`](https://github.com/welshstew/immich-calendar-generator/tree/main/tests/assets/family).

Your photos need to be in Immich, with people named and birthdays set. Coming from Google Photos, or have no photo server yet? Start with [Coming from Google Photos](google-photos.md).

## 1. Connect to Immich

Open the app (for example `http://tower:8080`) and go to **Settings**.

![Settings page (here the URL and key come from environment variables, so they are locked and the key is masked)](images/settings.png)

1. Enter your **Immich URL**, the address you open Immich at, such as `http://192.168.1.20:2283`.
2. Paste an **API key** from Immich (*Account Settings → API Keys → New API Key*). It only needs read access; the [install guide](install.md#1-create-an-immich-api-key) lists the permissions.
3. Click **Test connection**. You should see *Connected … as <your name>* and how many named people were found.
4. Click **Save**. The key is stored on the server and only ever shown masked.

## 2. Choose who goes on the calendar

The **People** page lists everyone you've named in Immich, with their face and date of birth. People you've hidden in Immich are left out everywhere in the app.

![People page with faces, birthdays and groups](images/people.png)

- **Tick or untick** a person to put them on the calendar or leave them off.
- **Missing a birthday?** People with a name but no date of birth are listed at the top. Click one to open them in Immich, add the date, then reload. If someone will never have one (a friend's partner, say), click **×** to hide them from the list and the calendar's warning, or **Hide all** to hide everyone listed. Hidden people are kept in a collapsed list at the bottom of the page, with **Show again**.
- **Groups**: add groups such as *Close family* or *Friend group 1*. Open a person's *groups* list to add them to one or more. Then use **✓ all** / **✗ all** to tick or untick a whole group, or click a group's name to show only its members.

## 3. Set the options and generate

On the **Calendar** page choose a title, the print format, photos per month, the first day of the week, ages, the cover, favourites first, what months without birthdays show, and the album prefix. Then click **Generate calendar**.

![Calendar page with options and the 13-page preview](images/calendar.jpg)

The app picks photos for every month:

- **Birthday months** get a collage of that month's birthday people: photos of them together first, then each person in turn, favourites first.
- **Months without birthdays** feature the people on the calendar, shared out so everyone turns up and each month shows someone different (favourites first, topped up with favourite photos if someone has too few). Under **Months without birthdays** you can choose **Favourite photos** instead, or **Photos from an album**: pick any Immich album and its photos are split between those months so none repeat.
- **Hand-picked months**: an Immich album called `Calendar 2027 - March` (any month) supplies that month's photos instead.

A progress bar shows what it's doing. When it finishes, the whole calendar appears as page previews.

## 4. Review every month

Click **Review & finalise** (or any month) to page through the calendar exactly as it will print.

![Reviewing March: the page as it will print, and the photo strip](images/review.jpg)

- **Click any photo on the page** to swap it for the next photo of the same person (or the next album photo or favourite). Keep clicking to go through them all.
- **📌** pins a photo so **🔀 Reshuffle all** keeps it. Photos you change by hand are pinned automatically.
- **⇄** opens a picker to choose a replacement from a list, with a tab for each birthday person and favourites starred:

  ![Choosing a replacement photo of Alice](images/swap.jpg)

- **✥** moves and zooms a photo inside its frame: drag to move it, scroll or use the slider to zoom in on a face, **Reset** to undo:

  ![Zooming in on Alice and Bob](images/adjust.jpg)

- **✓ Looks good** approves the month and moves to the next. ← and → also move between months.

When all 12 months are approved, click **Finalise calendar**.

Here is a finished page:

![A finished March page with faces on the birthdays](images/page-a4.jpg)

## Optional: AI enhancements

Switch on an AI provider in **Settings**, tick **Use AI enhancements** in the calendar options, then open **✨ AI**. Pick photos, group them into a set with a prompt (or a built-in idea such as *Space adventure*), generate, and choose a version for each photo or keep the original.

![Before and after an AI enhancement](images/ai-before-after.jpg)

The [AI guide](ai-guide.md) covers which provider to use, costs, running a model on your own server, and what the services allow (characters, real people, family photos).

## 5. Export and print

After finalising, the **Export** page offers:

![Export page after finalising](images/exports.png)

| Option | What you get | Best for |
| --- | --- | --- |
| **Export HTML + PDF** | A print-ready PDF (and a self-contained web page) in the chosen format | Printing at home or a local shop |
| **Vistaprint pack** | A ZIP of 300 DPI images, face stickers and step-by-step instructions | Vistaprint's A4 / A3 Double wall calendars |
| **YouLovePrint / Doxzoo** | A 26-page PDF with bleed in the order those printers ask for | Ordering a wire-bound calendar online |

Printing tips:

- Print the PDF at **100% / actual size** on A4, not "fit to page".
- Printing the web page from a browser instead? Set **Margins: None** and turn **Background graphics** on.
- Online printers: check their proof before you pay.

Changed your mind after finalising? Edit any month; the calendar is un-finalised until you approve and finalise again.

# User guide

How to make a family birthday calendar from your Immich photos, step by step.

> **About the people in these pictures:** the Smith, Jones and Brown families are fictional. Their photos were generated with AI (Google Gemini) for testing and documentation, and none of them show real people. See [`tests/assets/family/`](https://github.com/welshstew/paper-folk/tree/main/tests/assets/family).

Your photos need to be in Immich, with people named and birthdays set. Coming from Google Photos, or have no photo server yet? Start with [Coming from Google Photos](google-photos.md).

## 1. Connect to Immich

Open the app (for example `http://tower:8080`) and go to **Settings**.

![Settings page (here the URL and key come from environment variables, so they are locked and the key is masked)](images/settings.png)

1. Enter your **Immich URL**, the address you open Immich at, such as `http://192.168.1.20:2283`.
2. Paste an **API key** from Immich (*Account Settings → API Keys → New API Key*). It only needs read access; the [install guide](install.md#1-create-an-immich-api-key) lists the permissions.
3. Click **Test connection**. You should see *Connected … as <your name>* and how many named people were found.
4. Click **Save**. The key is stored on the server and only ever shown masked.

**Using PhotoPrism instead:** choose **Photo source → PhotoPrism** at the top of Settings. Enter the address you open PhotoPrism at (such as `http://192.168.1.20:2342`) and an **app password** from PhotoPrism (*Settings → Account → Apps and Devices → Add*, scope `*`). People are the faces you have named in PhotoPrism. PhotoPrism has no birthdays, so set them on the [Birthdays](#birthdays) page. Each source keeps its own settings, so you can switch back to Immich. Calendars and decks made from one source don't find their photos in the other.

**Using LibrePhotos instead:** choose **Photo source → LibrePhotos** at the top of Settings. Enter the address you open LibrePhotos at (such as `http://192.168.1.20:3000`), your LibrePhotos **user name** and **password** (LibrePhotos has no API keys). People are the faces you have named in LibrePhotos, and their birth dates come from LibrePhotos too. To also save the birthdays you set in Paper Folk in LibrePhotos, tick **Also save birthdays in LibrePhotos**.

**Using a folder of photos:** if you name faces in digiKam, Lightroom, Picasa, Mylio or Windows Photo Gallery, choose **Photo source → Folder of photos** and enter the folder as Paper Folk sees it (usually `/photos`, mounted read-only). Click **Read the folder**: Paper Folk reads the face names, star ratings and dates those programs saved, and tells you how many photos and people it found. Photos with 4 or 5 stars are favourites, and each sub-folder is an album. Paper Folk never changes your photos. Set birthdays on the [Birthdays](#birthdays) page.

**No photo server? Upload your photos to Paper Folk:** choose **Photo source → Upload to Paper Folk**. A **Photos** tab appears.
1. Under **People**, add everyone who might be on a calendar or card, with their birthday if you know it.
2. Under **Add photos**, choose photos from your phone or computer, or drop them on the page. On an iPhone, the photo picker sends them as JPEG.
3. Tap a photo, then tap each face in it and choose who it is (or type a new name). Drag a circle to move it, and pinch or use the slider to make it fit the face. **Need names** lists the photos still to do.

Each person's picture is cut from their named faces, and calendar pages and cards centre on them. Paper Folk reads the date each photo was taken from the file; for a scan or a photo without one, set **Taken** yourself. Photos are kept in `/config/uploads`, up to 2 GB unless you set `UPLOAD_QUOTA_MB`. A birthday without a year can be set on the [Birthdays](#birthdays) page.

## 2. Choose who goes on the calendar

The **People** page lists everyone you've named in Immich, with their face and date of birth. People you've hidden in Immich are left out everywhere in the app.

![People page with faces, birthdays and groups](images/people.png)

- **Tick or untick** a person to put them on the calendar or leave them off.
- **Missing a birthday?** People with a name but no date of birth are listed at the top. Set their birthdays in Paper Folk (see [Birthdays](#birthdays) below), or click one to open them in Immich, add the date, then reload. If someone will never have one (a friend's partner, say), click **×** to hide them from the list and the calendar's warning, or **Hide all** to hide everyone listed. Hidden people are kept in a collapsed list at the bottom of the page, with **Show again**.
- **Groups**: add groups such as *Close family* or *Friend group 1*. Open a person's *groups* list to add them to one or more. Then use **✓ all** / **✗ all** to tick or untick a whole group, or click a group's name to show only its members.


### Birthdays

Click **Birthdays** on the People page to set birthdays in Paper Folk instead of Immich. They stay in Paper Folk and Immich is not changed, unless you tick **Settings → Also save birthdays in Immich** (the API key then also needs the `person.update` permission): then each birthday you save with a year is set in Immich too. A birthday set here is used instead of the one in Immich, and the list says where each date came from. **Use Immich's** goes back to the Immich date.

Birthdays set or imported before you switched that on stay in Paper Folk only. To copy them across in one go, use **Copy these birthdays to Immich** on the Birthdays page: it lists each date Immich doesn't have yet (or has differently), and copies them when you confirm. It works the same for LibrePhotos. Dates without a year can't be copied, as Immich needs the year.

- **Set one by hand:** click the pencil next to a person. Leave the year empty if you don't know it.
- **Import from your phone's contacts:** export them as a vCard (.vcf) or CSV file (the page says how for iPhone, Android, Google Contacts and Outlook), then choose the file. Paper Folk reads only names and birthdays, and matches them to the people in Immich:
  - **Same name:** ticked, if the person has no birthday yet.
  - **Check: similar name:** for example "Robert Smith" (nickname Bob) for Bob Smith, or "Smith, Alice". Not ticked: check it, then tick it.
  - **Already set:** the contact adds nothing new.
  - **No match:** choose the right contact from the list if there is one.

  Nothing is saved until you click **Save ticked birthdays**, and the file is not kept. A birthday calendar exported as an **.ics** file works the same way.
- **From a contacts server or a birthday calendar:** under **From a contacts server or a birthday calendar**, enter one of these once. Then click **Check for new birthdays** whenever you like. You get the same list of matches, and nothing is saved until you tick and save. Paper Folk only reads: it never changes your contacts or calendar.
  - **Contacts server (CardDAV):** Nextcloud, iCloud, Fastmail, Radicale, Baïkal, Synology and others. Enter the server's address, your user name and a password; Paper Folk finds your address books. Use an **app password** where the service has them: for iCloud, `https://contacts.icloud.com` and an app-specific password from your Apple Account; for Nextcloud, `https://your-cloud/remote.php/dav` and an app password from Settings → Security.
  - **Birthday calendar:** a calendar's secret address (.ics), such as Nextcloud's **Contact birthdays** calendar or a Google Calendar's **Secret address in iCal format**. Paper Folk uses yearly events with "birthday" in the title, and Nextcloud's contact birthdays. A year is only used when the calendar gives the year of birth.

  The password and the secret address are kept in `/config/settings.json`, like the Immich API key, and are never shown again: the page only shows dots.
- **Birthdays without a year** (common in phone contacts) go on the birthday calendar and the perpetual calendar, without an age. Through the years, ages on cards and other things that need a year treat the person as having no date of birth.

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

## Next: cards

The same people can go on a deck of photo playing cards, or into a Trump Cards game. See the [cards guide](cards-guide.md).

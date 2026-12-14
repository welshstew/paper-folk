# Proposal: more photo sources, and birthdays from other places

Status: agreed 2026-12-13 (answers in section 6). Stages A to G built.

Today Paper Folk reads everything from Immich: named people, their dates of birth, the
photos each person is in, where each face is, albums and favourites. This proposal does
two things:

1. **More photo sources.** Paper Folk can read from apps other than Immich: PhotoPrism
   first, then a plain folder of photos (for digiKam, Lightroom and Picasa users), then
   LibrePhotos.
2. **Birthdays from other places.** Paper Folk can keep its own birthdays, and import them
   from phone contacts, a contacts server or a birthday calendar. Most photo apps have no
   birthday field, and many Immich users never fill theirs in, so this helps everyone.

The app stays **read-only** towards every source. Paper Folk never changes a photo app,
a contacts server or a calendar.

## 1. What a source must give

| Need | Used by | Required? |
|---|---|---|
| Named people, each with an id | everything | yes |
| The photos each person is in, with the date taken | everything | yes |
| An image of a photo (preview and full size) | everything | yes |
| A face thumbnail for each person | People page, cards | yes (Paper Folk can make one from a face box) |
| Where each face is in a photo (box) | face framing, Through the years | no: without it, crops are centred |
| Date of birth | calendars, ages | no: Paper Folk keeps its own (section 4) |
| Favourites | photo choice | no: without it, every photo counts the same |
| Albums | album override, groups | no |
| Hidden people | People page | no |

## 2. The sources

| Source | People | Birthdays | Face boxes | Favourites | Albums | How Paper Folk reads it | Plan |
|---|---|---|---|---|---|---|---|
| **Immich** | yes | yes | yes | yes | yes | REST API, API key | today |
| **PhotoPrism** | yes ("subjects") | no | yes (markers) | yes | yes | REST API, app password | stage D |
| **Folder of photos** (digiKam, Lightroom, Picasa, Mylio and others) | yes, from XMP face regions in the files or sidecars | no | yes (MWG regions) | yes, from the XMP rating | yes, one sub-folder = one album | reads a mounted folder | stage E |
| **LibrePhotos** | yes (`/api/persons/`) | yes, from 1.5 (`birth_date`) | yes | yes | yes | REST API, user name and password (JWT) | stage F |
| Nextcloud Photos / Memories (Recognize) | yes | no | yes | yes | yes | WebDAV and app APIs | later, if people ask |
| Ente | yes | yes | only on the phone | yes | yes | end-to-end encrypted: the server cannot see the photos | no |
| Photoview, Piwigo, Lychee | few or no named people | no | mostly no | some | yes | | no |

**The folder source** needs one more thing: a scan. Paper Folk reads the XMP of each
photo once, keeps a small index in `/config/sources/<id>/index.json` (people, dates,
face boxes and ratings), and rescans for new and changed files. The photo folder is
mounted read-only in the container. Paper Folk never writes sidecar files.

**As built (stage E):** `immichcal/sources/xmp.py` reads MWG regions (elements or
attributes, normalised or pixel units), Microsoft regions, PersonInImage, `xmp:Rating` and
the date taken; a sidecar's faces win only when it has a region list (as PhotoPrism does).
Boxes are turned with the EXIF orientation unless AppliedToDimensions shows they were
written on the upright photo. The index is `/config/sources/folder/index.json`, kept for
every source on the same folder, refreshed in the background after 10 minutes and by
"Read the folder" in Settings. Ids are short hashes (path for photos and albums, name for
people). 4 or 5 stars make a favourite. Only JPEG, PNG, TIFF and WebP are read.

## 3. A source layer in the code

Today `immichcal/client.py` is the Immich client, and the services call it directly
(nine web modules use it). The first stage puts a small interface between them:

```
class Source:                      # immichcal/sources/base.py
    kind: str                      # "immich", "photoprism", "folder", ...
    def check(self) -> None
    def people(self, with_hidden=False) -> list[Person]
    def photos(self, person=None, album=None, favourite=None, taken_before=None, ...) -> list[Photo]
    def image(self, photo_id, size="preview" | "full") -> bytes
    def face_thumb(self, person_id) -> bytes
    def faces(self, photo_id) -> list[FaceBox]           # may raise NotSupported
    def albums(self) -> list[Album]                       # may return []
    def link(self, person_id=None, photo_id=None) -> str | None   # "open in Immich" links
    features: set[str]             # {"faces", "favourites", "albums", "hidden", "birthdays"}
```

**As built (stage A):** instead of new dataclasses, a source returns plain dicts in
Immich's shape, limited to the fields and search filters listed in
`immichcal/sources/base.py` (`SEARCH_FILTERS`). The rest of the app did not have to
change, and a new source translates its own data into that shape. The Immich client is
the first `Source`. `tests/test_sources.py` checks the contract, and fails if the app
calls a method or search filter that is not in it.
The page templates check `features`, for example to hide "Frame the faces" when a
source has no face boxes.

**One source at a time.** Settings gets a "Photo source" choice: Immich, PhotoPrism or
Folder. Mixing two sources in one project (people from Immich, more photos from a
folder) is possible later, but ids would then need a source prefix. The proposal is to
keep one source per install for now.

**Saved projects keep working.** They store Immich ids. The settings file records the
source kind. If the user changes source, Paper Folk says that old projects belong to the
old source and opens them read-only.

## 4. Birthdays in Paper Folk

### 4.1 Paper Folk keeps its own birthdays

Paper Folk gets its own small birthday list, `/config/birthdays.json`:

```
{"<person id>": {"date": "1985-03-14", "from": "contacts.vcf", "set": "2027-01-04"},
 "<person id>": {"date": "--07-21", "from": "manual"}}
```

- A date can have **no year** (`--MM-DD`), because many phone contacts have none. The
  perpetual calendar and the birthday calendar only need the day and month. Pages that
  need a year (ages, Through the years, Pairs "baby and now") say the year is missing.
- **Which date wins:** a date set in Paper Folk (by hand or by import) wins over the
  source's date. The People page shows where each date came from ("from Immich", "from
  your contacts", "set here"), and "Use the Immich date" removes the Paper Folk one.
- The People page's "no date of birth" panel today says "set it in Immich, then reload".
  It changes to: **Set a date here**, or **Import birthdays** (below), or open in Immich.

**Writing back to Immich** (so Immich shows the same date) would need the
`person.update` permission and would end "read-only". Agreed: a later, optional switch
(stage G), off by default. Without it, Paper Folk stays read-only.

**As built (stage G):** Settings → "Also save birthdays in Immich" (`write_birthdays`, Immich
only). `Source.set_birthday()` and the `save_birthdays` feature; Immich does
`PUT /people/{id} {"birthDate"}`. Only dates with a year are written; removals are not.
The Paper Folk save comes first, so a refusal (HTTP 403, no `person.update`) is only
reported, and stops the rest of that save's write-back.

### 4.2 Where birthdays can come from

| Place | What the user does | What Paper Folk reads | Plan |
|---|---|---|---|
| **Phone contacts, exported as a vCard file** (.vcf) | iPhone: Contacts → select all → Export. Android: Contacts → Export. Google Contacts: Export → vCard. Outlook: Export contacts. Then upload the file in Paper Folk. | `FN`/`N`, `NICKNAME`, `BDAY` | stage B |
| **A spreadsheet** (.csv) | A file with "Name" and "Birthday" columns. Google Contacts can export CSV too. | the two columns | stage B |
| **A contacts server** (CardDAV): Nextcloud, iCloud (app-specific password), Fastmail, Radicale, Baïkal, Synology | Enter the address book URL, user name and password once. "Check for new birthdays" reads it again. | the same vCard fields | stage C |
| **A birthday calendar** (.ics file or URL): Google Calendar's Birthdays calendar, Nextcloud's contact birthdays calendar, Outlook | Upload the file, or paste the secret iCal address | yearly events with "birthday" in them, the name from the title | stage C |
| Google Contacts directly (People API) | Sign in with Google | | no: it needs a Google OAuth app and verification. The vCard export does the same job. |
| Monica, other CRMs | | | later, if people ask |

### 4.3 Matching contacts to people

A contacts file has hundreds of people; Paper Folk only wants the ones in the photo
library. The import always ends on a **review screen**, and nothing is saved before the
user clicks Save.

1. Paper Folk reads the file and keeps only the name, nickname and birthday of each
   contact with a birthday.
2. It matches each named person in the photo source to a contact:
   - **Sure**: the full names are the same, ignoring case, accents and extra spaces
     ("Zoë Smith" = "zoe smith").
   - **Likely**: the first and last names match in another order or form ("Smith, Alice",
     "Alice M. Smith"), or the nickname matches ("Bob Smith" and "Robert Smith"
     with nickname "Bob").
   - **No match**: listed so the user can pick a contact by hand.
3. The review screen shows each person with the proposed date and its source:
   - "sure" rows are ticked, "likely" rows are not;
   - a row where the person already has a different date shows both dates;
   - the user can untick a row, or choose another contact.
4. Save writes only the ticked rows to `birthdays.json`.

**Odd dates in contact files:**
- `BDAY:--0314` and `BDAY:--03-14` (no year) are kept as day and month only.
- iPhone exports a missing year as the year 1604 (with `X-APPLE-OMIT-YEAR=1604`).
  Paper Folk treats this as "no year".
- 29 February works as it does today: in other years it shows on 28 February.
- `ANNIVERSARY` and other dates are ignored in this proposal. Wedding anniversaries
  on the calendar could be a later idea.

### 4.4 Privacy

A contacts file holds much more than birthdays: phone numbers, addresses, notes.

- Paper Folk reads the upload **in memory** and never saves the file.
- **As built (stage B):** the server keeps nothing between reading and saving. It sends
  the review screen the contacts' names and birthdays (no other field), the page holds
  them, and Save sends back only the ticked dates.
- After Save, it keeps only the date, where it came from, and the person's id.
  It never stores the other contacts or any other field.
- The CardDAV password and the iCal address are saved like the Immich API key, and
  never shown again or written to the log.

## 5. Stages

Each stage is one pull request, and each one is useful on its own.

| Stage | What | Notes |
|---|---|---|
| **A. Source layer** | `immichcal/sources/`, ImmichSource, services use `Source`. No change people can see. | Mostly moving code. The current tests must all pass unchanged. |
| **B. Paper Folk birthdays and file import** | `birthdays.json`, "Set a date here", "Import birthdays" with vCard and CSV, review screen, dates without a year | Useful for Immich users at once. Test with a .vcf made from the fictional test family. |
| **C. CardDAV and birthday calendars** | Contacts server and .ics import, "Check for new birthdays" | Tested with Radicale in podman. |
| **D. PhotoPrism** | PhotoPrismSource, Settings choice, README and Unraid template changes | Test with a mock, and a demo PhotoPrism in podman loaded with the test family. |
| **E. Folder of photos** | XMP reader (face regions, rating), index and rescan | The test family photos get XMP face regions from `faces.json`. |
| **F. LibrePhotos** | LibrePhotosSource, including its birthday field | Built against 1.8.0. No API keys, so a user name and password. LibrePhotos can't search by several people, date and favourite at once, so the source reads a small index (the sync feed, and each person's faces) and searches it. Write-back from G works here too. |
| **G. Write birthdays back to Immich** | An optional switch in Settings, off by default. Saving a birthday in Paper Folk also sets it in Immich. | Needs `person.update` on the API key; the README says so. Only for sources that have a birthday field. |

The name "Paper Folk" already works with any source. From stage D, the README, the
Unraid template and the Settings page say "Immich, PhotoPrism or a folder" instead of
only Immich.

## 6. Decisions (2026-12-13)

1. **Order:** birthdays (B, C) come right after the source layer (A), before PhotoPrism.
2. **Write-back:** yes, as a later, optional switch (stage G). Off by default.
3. **One source per install.**
4. **Anniversaries:** left out for now.

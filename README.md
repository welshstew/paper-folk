<p align="center"><img src="docs/icon.png" width="96" alt=""></p>

# Paper Folk

Paper Folk turns the people in your [Immich](https://immich.app) library into things you can print: a family birthday calendar, photo playing cards, a Trump Cards game, a Pairs matching game and more. It's a small web app you run on Unraid (or anywhere with Docker).

**The birthday calendar:**

- Everyone in **Immich → People** who has a **date of birth** gets their face on their birthday. Birthdays can also be set in Paper Folk, or imported from your phone's contacts, a contacts server (CardDAV) or a birthday calendar.
- Each month's picture is a **collage of that month's birthday people**: group shots of them together first, then each person in turn, favourites first.
- Months with no birthdays feature **the other people on the calendar**, shared out so each month shows someone different. You can switch them to your **favourite photos** or **an album you choose** instead.
- Hand-pick a month by making an Immich album called **`Calendar 2027 - March`** (any month).
- 29 February birthdays appear on 28 February in non-leap years.

Optionally, **AI enhancements** can change photos you pick (add themed characters, restyle a scene) using Google Gemini, OpenAI, FLUX, xAI Grok or an image model on your own server; see the [AI guide](docs/ai-guide.md).

In the web app you choose who goes on the calendar (sort people into groups and tick whole groups), preview every month, **reshuffle**, **swap** or **pin** photos, and **export**:

| Export | What you get |
|---|---|
| A4 portrait | Self-contained HTML + 13-page A4 PDF (cover + 12 months), no margins, backgrounds on |
| A4 / A3 Double | Middle-binding wall calendar: each month is a photo page above a dates page (26 landscape pages) |
| Vistaprint pack | ZIP of 300 DPI images + face stickers + instructions for Vistaprint's A4/A3 Double designer |
| YouLovePrint / Doxzoo | Print-ready PDFs with 3 mm bleed, binding clearance and pages in the order they ask for |

The app is **read-only**: it never changes anything in Immich, unless you switch on **Also save birthdays in Immich** (off by default, see below) or click **Copy these birthdays to Immich** on the Birthdays page.

**Photos in Google Photos, or no photo server yet?** See [Coming from Google Photos](docs/google-photos.md): copy them into Immich once and the calendar works from there.

**Cards:** a 52-card photo deck, a Trump Cards game with balanced stats, or a Pairs matching game, printed at home or by a card printer; see the [cards guide](docs/cards-guide.md).

**New here? Read the [step-by-step user guide](docs/user-guide.md)** (with screenshots), also on the docs site: **https://welshstew.github.io/paper-folk/**

![Reviewing a month: the page as it will print, with photos of the birthday people](docs/images/review.jpg)

*The people in the screenshots are fictional and AI-generated; see [tests/assets/family](tests/assets/family/).*

---

## Contents

1. [Create an Immich API key](#1-create-an-immich-api-key)
2. [Install on Unraid](#2-install-on-unraid)
3. [Install with Docker Compose / Podman](#3-install-with-docker-compose--podman)
4. [Using the app](#4-using-the-app)
5. [Printing](#5-printing)
6. [Configuration reference](#6-configuration-reference)
7. [Command-line tool](#7-command-line-tool)
8. [Development](#8-development)
9. [Troubleshooting](#9-troubleshooting)

---

## 1. Create an Immich API key

1. In Immich, open **Account Settings → API Keys → New API Key**.
2. Give it a name such as `family-calendar`.
3. Choose these permissions. That's all the app needs, and all of them are read-only:

   | Permission | Used for |
   |---|---|
   | `person.read` | List people, birthdays and face thumbnails |
   | `asset.read` | Search for photos of people, favourites and album contents |
   | `asset.view` | Download photo previews and full-size images |
   | `album.read` | Find `Calendar <year> - <Month>` albums |
   | `user.read` | "Test connection" shows which account the key belongs to |
   | `face.read` | Optional: frames Through the years photos on the person's face |

   ("All" also works, but a read-only key is safer.)

   **Optional:** to let Paper Folk save the birthdays you set or import into Immich too, add `person.update` and tick **Settings → Also save birthdays in Immich**. Then saving a birthday with a year on the Birthdays page also sets it in Immich. Birthdays without a year stay in Paper Folk only (Immich needs a year), and removing a birthday in Paper Folk does not remove it from Immich. If the key lacks `person.update`, Paper Folk says so and still keeps the birthday itself. To copy birthdays you set before, use **Copy these birthdays to Immich** on the Birthdays page (it asks first, and also needs `person.update`).
4. Copy the key. Immich only shows it once.

While you're in Immich, open **People**, click each person and set their **name** and **date of birth**. People with a name but no birthday are listed in the app with a link straight to them in Immich.

## 2. Install on Unraid

### Community Applications

Once the app is listed in Community Applications, search the **Apps** tab for **Paper Folk** (it is listed as **Paper Folk for Immich**, and also reads PhotoPrism, LibrePhotos or a folder), click **Install**, fill in the fields below and **Apply**. Until then, use option A or B.

### Already installed as `immich-family-calendar`?

The app was renamed to Paper Folk in 1.4.0. Your install keeps working and updating: the image is still published under its old name, `ghcr.io/welshstew/immich-family-calendar`, for now. To switch to the new name:

1. **Docker** tab → click the container → **Edit**.
2. Change **Repository** to `ghcr.io/welshstew/paper-folk:latest`. Change **Name** to `paper-folk` too if you like.
3. Leave the **Config** and **Exports** paths as they are, so your settings, calendars and decks carry over.
4. **Apply**.

### Option A: from the template

1. Download [`my-paper-folk.xml`](my-paper-folk.xml) to your flash drive at
   `/boot/config/plugins/dockerMan/templates-user/my-paper-folk.xml`.
   You can do this from the Unraid terminal:
   ```sh
   wget -O /boot/config/plugins/dockerMan/templates-user/my-paper-folk.xml \
     https://raw.githubusercontent.com/welshstew/paper-folk/main/my-paper-folk.xml
   ```
2. **Docker → Add Container**, then pick **paper-folk** from the *Template* drop-down.
3. Check the port (default **8080**; change the host port if 8080 is taken) and the two paths.
4. Optionally fill in **Immich URL** and **Immich API key** (otherwise enter them in the web UI).
5. **Apply**, then click the container icon → **WebUI**.

### Option B: manual "Add Container"

**Docker → Add Container**, switch on *Advanced View*, and fill in:

| Field | Value |
|---|---|
| Name | `paper-folk` |
| Repository | `ghcr.io/welshstew/paper-folk:latest` |
| Network Type | `bridge` (or the same custom network as Immich, see below) |
| WebUI | `http://[IP]:[PORT:8080]/` |
| Icon URL | `https://raw.githubusercontent.com/welshstew/paper-folk/main/docs/icon.png` |

Then **Add another Path, Port, Variable…** for each of these:

| Type | Name | Container | Host / Value |
|---|---|---|---|
| Port | Web UI | `8080` | `8080` |
| Path | Config | `/config` | `/mnt/user/appdata/paper-folk` |
| Path | Exports | `/output` | `/mnt/user/appdata/paper-folk/output` |
| Variable | PUID | `PUID` | `99` |
| Variable | PGID | `PGID` | `100` |
| Variable | TZ | `TZ` | `Europe/London` |
| Variable | Immich URL *(optional)* | `IMMICH_URL` | `http://192.168.1.20:2283` |
| Variable | Immich API key *(optional, tick "Mask")* | `IMMICH_API_KEY` | your key |

### Reaching Immich

- **By IP:** `http://<unraid-ip>:2283` works from the default `bridge` network.
- **By container name:** put both containers on the same custom network (*Network Type → Custom: …*), then use `http://immich_server:2283` (or whatever your Immich server container is called).
- **HTTPS with a self-signed certificate:** tick **Accept a self-signed HTTPS certificate** on the Settings page.

### Using PhotoPrism instead of Immich

Paper Folk can read people and photos from [PhotoPrism](https://www.photoprism.app) instead. On the Settings page choose **Photo source → PhotoPrism** (or set `PHOTO_SOURCE=photoprism`), then:

- **Address:** where you open PhotoPrism, e.g. `http://192.168.1.20:2342`, or `http://photoprism:2342` on a shared Docker network.
- **App password:** in PhotoPrism, **Settings → Account → Apps and Devices → Add**, with the scope `*` (or at least `photos albums subjects`). Paper Folk only reads.
- **People** are PhotoPrism's named people. Name faces in PhotoPrism (**People → New**) so they show up.
- **Birthdays:** PhotoPrism has no birthday field, so set them on Paper Folk's **Birthdays** page: by hand, from your phone's contacts, from a contacts server (CardDAV) or from a birthday calendar.
- Favourites, albums, face boxes (for "Frame the faces") and the photo dates all come from PhotoPrism. For print, Paper Folk downloads the original when it is a JPEG or PNG, and otherwise PhotoPrism's largest rendition.

### Using a folder of photos

If you organise photos with **digiKam, Lightroom Classic, Picasa, Mylio, ACDSee or Windows Photo Gallery**, Paper Folk can read the folder itself. Mount it into the container read-only (`-v /mnt/user/photos:/photos:ro`), then choose **Photo source → Folder of photos** on the Settings page (or set `PHOTO_SOURCE=folder` and `PHOTO_FOLDER=/photos`).

- **People** come from the face names those programs save as XMP: in the photo, or in a sidecar beside it (`photo.jpg.xmp` or `photo.xmp`). Paper Folk reads MWG face regions (Lightroom, digiKam, Picasa, Mylio), Microsoft face regions (Windows Photo Gallery) and "person shown" names (IPTC PersonInImage). In digiKam, tick *Settings → Metadata → Write face tags to the file* (or sidecars); in Lightroom Classic, *Metadata → Save Metadata to File*.
- **Favourites** are photos with 4 or 5 stars. **Albums** are sub-folders: a sub-folder called `Calendar 2027 - March` supplies March's photos.
- **Dates** come from the XMP or EXIF date taken, or else the file's date.
- **Birthdays:** set them on Paper Folk's **Birthdays** page.
- Paper Folk reads JPEG, PNG, TIFF and WebP. HEIC and RAW files are skipped (their JPEG copies are read, if you keep them).
- Paper Folk **never changes the folder**. It keeps an index in `/config/sources/folder/` and reads only new and changed files again: every 10 minutes when in use, and when you click **Read the folder** in Settings. The first read of a big library takes a few minutes.

### Using LibrePhotos instead of Immich

Paper Folk can read from [LibrePhotos](https://github.com/LibrePhotos/librephotos) 1.5 or later. On the Settings page choose **Photo source → LibrePhotos** (or set `PHOTO_SOURCE=librephotos`), then:

- **Address:** where you open LibrePhotos, e.g. `http://192.168.1.20:3000`, or `http://librephotos:8001` on a shared Docker network.
- **User name and password:** LibrePhotos has no API keys, so Paper Folk signs in as you do. The password is stored like the other keys, never shown again and never logged. Paper Folk reads that account's people and photos.
- **People** are LibrePhotos' named people. A person's photos are the faces you confirmed, plus the faces LibrePhotos suggests for them at least as surely as your *Settings → Face recognition* confidence.
- **Birthdays** come from LibrePhotos (a person's **⋮ → Add birth date**) and from Paper Folk's Birthdays page. Tick **Also save birthdays in LibrePhotos** to save the ones you set in Paper Folk back to LibrePhotos too (off by default).
- Favourites (your favourite rating and above), albums, face boxes and photo dates come from LibrePhotos. Videos, hidden photos and photos in the trash are left out. For print, Paper Folk downloads the original when it is a JPEG or PNG, and otherwise LibrePhotos' large thumbnail.

Immich, PhotoPrism, LibrePhotos and the folder each keep their own settings, so you can switch back. Calendars and decks made from one source keep that source's photo ids, so they won't find their photos after a switch; make them again from the new source.

## 3. Install with Docker Compose / Podman

```sh
git clone https://github.com/welshstew/paper-folk.git
cd paper-folk
mkdir -p config output          # podman needs these to exist; Docker creates them
docker compose up -d            # or: podman compose up -d
```

Open <http://localhost:8080>. Edit [`docker-compose.yml`](docker-compose.yml) to change the port, set `IMMICH_URL` / `IMMICH_API_KEY`, or join Immich's network.

Run it without Compose:
```sh
docker run -d --name paper-folk -p 8080:8080 \
  -e PUID=99 -e PGID=100 -e TZ=Europe/London \
  -v "$PWD/config:/config" -v "$PWD/output:/output" \
  ghcr.io/welshstew/paper-folk:latest
```

## 4. Using the app

1. **Settings.** Enter the Immich URL and API key, click **Test connection**, then **Save**. The key is stored in `/config/settings.json` (readable only by the app's user) and is only ever shown masked (`••••••••abcd`). If `IMMICH_URL` / `IMMICH_API_KEY` are set, they take priority and the fields are locked.
2. **People.** Everyone named in Immich, with their face and date of birth. Untick anyone you want to leave off. New people you add to Immich later are ticked automatically.
   - **Groups:** create groups such as *Close family*, *Wider family*, *Friend group 1*. One person can be in several. Filter by a group, or tick/untick a whole group at once.
   - **No date of birth:** listed at the top, with a link to fix each one in Immich, or set them under **Birthdays** (by hand, or from a contacts file). Click **×** to hide anyone who will never have one (or **Hide all**); they move to a collapsed list at the bottom, with **Show again**.
3. **Calendar.** Choose the options (title, year, photos per month, Monday- or Sunday-first weeks, ages, cover, favourites first, months without birthdays, album prefix, print format) and click **Generate calendar**. A progress bar shows what it's doing ("Downloading March photos… 4/6").
4. **Review & finalise.** Click **Review & finalise** (or any month in the preview) to page through the calendar exactly as it will print:
   - **Click any photo on the page** (or **↻ Next** under it) to cycle to the next photo of the same birthday person, or the next album photo or favourite. Keep clicking to go round them all.
   - **✥ Adjust** opens a move-and-zoom editor for that photo, shaped like its slot on the page: drag to move the photo in its frame, scroll or use the slider to zoom in (up to 3×) on someone's face, **Reset** to undo. The framing is used in the preview and every export, and stays with the photo if it moves slot.
   - **🔀 Reshuffle all** picks new photos for the whole month; **📌** pins a photo so reshuffles keep it; **⇄** picks a replacement from a list. Photos you cycle, pick or adjust are pinned automatically.
   - **✓ Looks good** approves the month and moves on to the next. The month chips across the top show what's approved; ← → also move between months.
   - When all 12 months are approved, **Finalise calendar** unlocks the export options.

   Changing a month's photos un-approves that month; changing an option or regenerating means finalising again (changing the print format also clears every approval, because every page changes). Pinning alone doesn't.

   Everything is saved per year in `/config/calendars/<year>.json`, so you can come back later. **Update calendar** keeps your choices for any month whose birthdays haven't changed; **Start fresh** re-picks everything except pinned photos.
5. **Export** (after finalising). Downloads appear in the list and are kept in `/output`, named like `family-calendar-2027-20261129-201500.pdf`.

## 5. Printing

### A4 portrait (home or any printer)

- Print the PDF at **A4, 100% / actual size**, not "fit to page".
- Printing the HTML from a browser instead? Set **Margins: None** and turn **Background graphics** on.

### A4 Double / A3 Double (middle binding)

Choose **Print format → A4 Double** or **A3 Double** on the Calendar page. Each month is two landscape pages that hang one above the other with the binding between them: photos on top, dates below (faces sit in the corner of each square, leaving room to write). The PDF has 26 pages: front cover, photo + dates page for each month, back cover.

### Vistaprint (A4 Double / A3 Double)

Vistaprint's wall calendars are built in their online designer, which doesn't take a finished PDF. **Export → Vistaprint upload pack** makes a ZIP with:

- `00-cover.jpg … 12-December.jpg`: the cover and each month's photo page at 300 DPI with 3 mm bleed (A4: 3578 × 2550 px, A3: 5031 × 3578 px)
- `faces/MM-DD Name.png`: a round face for every birthday to drag onto its date in Vistaprint's grid
- `README.txt`: step-by-step instructions and a birthday tick-list

### YouLovePrint and Doxzoo

**Export → UK print services** makes a print-ready PDF for each, in A4 or A3 landscape: 26 single pages in reading order, 3 mm bleed on every edge, 20 mm kept clear at the wire binding, fonts embedded.

- **YouLovePrint:** *Calendars → Wall Calendars*, A4 or A3 landscape, 26 pages, wiro binding.
- **Doxzoo:** *Calendar Printing*, A4 or A3 landscape, double sided (2 pages per month), 26 pages.

Always check the printer's online proof before paying: make sure each photo page sits above its dates page the right way up. Colours are RGB; both printers convert to CMYK, so very bright colours may print slightly duller.

Double-format and print-service exports use Immich's **full-size** images (scaled to 3000 px for A4 and 4200 px for A3) so the large photos stay sharp. The A4 portrait layout uses Immich's previews, like the original script.

## 6. Configuration reference

| Variable | Default | |
|---|---|---|
| `IMMICH_URL` | *(none)* | Immich address. Overrides the Settings page. |
| `IMMICH_API_KEY` | *(none)* | Immich API key. Overrides the Settings page. Never logged. |
| `PHOTO_SOURCE` | `immich` | `immich`, `photoprism`, `librephotos`, `folder` or `uploads`. Overrides the Settings page. |
| `PHOTOPRISM_URL` | *(none)* | PhotoPrism address, when the source is PhotoPrism. |
| `PHOTOPRISM_APP_PASSWORD` | *(none)* | A PhotoPrism app password. Never logged. |
| `LIBREPHOTOS_URL` | *(none)* | LibrePhotos address, when the source is LibrePhotos. |
| `LIBREPHOTOS_USER` | *(none)* | The LibrePhotos user name. |
| `LIBREPHOTOS_PASSWORD` | *(none)* | That user's password. Never logged. |
| `PHOTO_FOLDER` | `/photos` | The photo folder inside the container, when the source is a folder. |
| `UPLOADS_DIR` | `/config/uploads` | Where photos uploaded to Paper Folk are kept, when the source is uploads. |
| `UPLOAD_QUOTA_MB` | `2048` | The most photo storage uploads may use, in MB. `0` for no limit. |
| `PAPER_FOLK_MODE` | `local` | `local`: no sign-in, full access, for a home server. `public`: everyone signs in and has their own data; see [public mode](#running-it-for-other-people-public-mode). |
| `PUBLIC_URL` | *(none)* | Public mode: the address people open Paper Folk at, for sign-in redirect URIs, when the proxy doesn't pass it. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | *(none)* | Public mode: sign in with Google. Or set them on People and limits. |
| `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` / `OIDC_NAME` | *(none)* | Public mode: sign in with an OpenID Connect provider. |
| `SUPPORT_URL` | *(none)* | Public mode: an https:// Buy Me a Coffee, Ko-fi or similar page to show in the footer, on sign-in and on Settings. |
| `PORT` | `8080` | Port the web app listens on inside the container. |
| `PUID` / `PGID` | `99` / `100` | User and group the app runs as (Unraid's `nobody:users`). The container starts as root only to fix the ownership of `/config` and `/output`, then drops to this user. |
| `TZ` | `Europe/London` | Time zone, used for export timestamps. |
| `LOG_LEVEL` | `info` | `debug`, `info`, `warning` or `error`. |

| Path | Contents |
|---|---|
| `/config/settings.json` | Immich URL, API key, self-signed option (mode 600) |
| `/config/groups.json` | Your people groups |
| `/config/calendars/<year>.json` | Selected people, options and every month's photo choices and pins |
| `/config/uploads/` | Photos uploaded to Paper Folk, and `library.json` with their people and named faces. Back it up. |
| `/config/auth/` | Public mode: accounts, sessions and limits (mode 600). |
| `/config/users/<id>/` | Public mode: each invited person's own settings, calendars, cards and uploads. |
| `/config/cache/` | Downloaded faces and photos, keyed by Immich ID. Safe to delete. |
| `/output/` | Exports |

The image has a `HEALTHCHECK` on `/healthz`, runs as a non-root user, and is built for `linux/amd64` and `linux/arm64`. The JSON API is documented at `/api/docs`.

## Running it for other people (public mode)

By default Paper Folk is for one household on a home server: no sign-in, and whoever opens it can change everything. To run it on a VPS or anywhere on the internet, set `PAPER_FOLK_MODE=public` (on a VPS, [`deploy/vps`](deploy/vps/README.md) sets up all of this, with HTTPS and encrypted nightly backups):

1. Put it behind HTTPS, with a reverse proxy such as Caddy, Traefik or Nginx Proxy Manager. Set `FORWARDED_ALLOW_IPS` to the proxy's address (or `*` if only the proxy can reach the container), so Paper Folk sees that the connection is HTTPS and marks its sign-in cookie secure.
2. Start it, and look in the log for **Open /setup?token=… to create the admin account**. Open that link and create your account. The link works once.
3. Open **Settings → People and limits** and invite people. Paper Folk shows a link to send them; it works once, for 7 days, and lets them choose a password. Paper Folk doesn't send email. A forgotten password works the same way: click **Password link**.

Everyone has their own calendars, cards, birthdays, settings and uploaded photos, kept in `/config/users/<id>`. As the first admin, you keep the install's own data, so a home install that goes public keeps your calendars. You set up the AI providers and ComfyUI for everyone. On **People and limits** you also choose:
- each person's photo storage (2 GB unless you change it);
- whether people may **use their own AI keys** (on by default): each person adds a Gemini, OpenAI, FLUX or Grok key on their Settings, with step-by-step instructions and a link to the service, and pays for their own pictures. Keys are kept on the server (mode 600), never shown again in full, and left out of data downloads;
- whether to **also share your AI providers** (off by default), and how many pictures each person may make a month with yours: 50 unless you change it, for everyone or for one person. Each edit, sharpen, fill, sticker or card back counts as one, and failed ones don't count. You have no limit;
- which photo sources people may choose. A folder of photos is never one of them, because it reads the server's disk;
- local network addresses people may connect to. By default Paper Folk won't connect to private addresses for anyone but you;
- how long people stay signed in, and how long invite links last;
- a **support link**, such as your Buy Me a Coffee page (or set `SUPPORT_URL`). It's shown in the footer, on the sign-in page, and to invited people on Settings. Local installs never show it.

### Shared spaces

A **space** is for making calendars and cards together, with a family or a group of friends. Anyone signed in can make one at **Spaces** (from the switcher next to the name at the top of every page), and add people who already sign in here by their email address. Everyone in a space sees the same calendars, cards and photos; **My things** stays only yours.

- **Roles:** the **owner** adds and removes people, finalises calendars and deletes things. **Editors** add photos and change calendars and cards. **Reviewers** look and export, and change nothing. The owner can hand the space over to someone else.
- **Photos:** a space keeps its own uploaded photos, with its own storage limit: 5 GB unless you change it on **People and limits** (for every space, or for one). Upload them from a phone or computer, or click **Add from my photos** on the space's Photos page. That picker shows your own photos (from Immich, PhotoPrism, uploads or wherever yours are), by person, album or favourite. The chosen photos are copied into the space at full size, with the names of the people in them and, if you like, their birthdays. Each photo shows who added it. Editors delete the photos they added, and the owner can delete any. If someone leaves, their photos stay; if their account is deleted, their photos are removed from every space.
- **Reviewing together:** every calendar month and every card has **comments**, and a heart on each photo for "keep this one". Reviewers can comment and heart too. On each month, everyone presses **I'm happy with March**, and the page shows "2 of 3 happy… waiting for Cara". If the month changes afterwards, earlier sign-offs stop counting. The owner's sign-off approves the month. The owner sees who still has months to sign off, and finalises when ready. Buttons someone's role can't use are hidden. People delete their own comments, and the owner can delete any. A deleted account's comments, hearts and sign-offs go with it.
- **Live:** **What's new** in the space's banner lists recent changes, photos and comments, with a count of what's new since you last looked. The space switcher shows a dot when your other spaces have news. Paper Folk doesn't send email. Open pages keep up by themselves: new comments and sign-offs appear in place. If someone else changes what you're looking at, the page reloads, unless you're in the middle of something; then a bar offers **Reload**. If you try to change something someone else changed since your page loaded, you get "Dee changed March a moment ago. Reload to see it", instead of one of you quietly overwriting the other.
- **AI pictures** in a space go on the bill of whoever makes them: their own key, or their allowance.
- **Settings** are always your own, whichever space you're in.
- A space whose owner deletes their account goes to another member. A space with nobody else in it is deleted with them.

### Sign in with Google or OpenID Connect

On **People and limits → Sign in with Google and others**, Paper Folk shows the **redirect URI** to give your provider. Only the first admin sees this card.
- **Google:** in the [Google Cloud console](https://console.cloud.google.com/apis/credentials), create an **OAuth client ID** for a **Web application**, and add that redirect URI. Then paste the client ID and secret into Paper Folk.
- **OpenID Connect** (Authentik, Authelia, Keycloak, Pocket ID, Microsoft and others): create an app or client there with that redirect URI. Then enter its **issuer** (the address with `/.well-known/openid-configuration` under it), client ID and secret, and a name for the button. Click **Check** to test it.

You can also use environment variables instead: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OIDC_NAME`, `OIDC_ISSUER`, `OIDC_CLIENT_ID` and `OIDC_CLIENT_SECRET`. If Paper Folk can't work out its own public address from the proxy, set `PUBLIC_URL`, such as `https://folk.example.com`.

Only people you've invited can sign in this way:
- with the email you invited, when the provider has checked that email (Google always has);
- or by clicking the button on their invite link, whatever email they use there.

After that their account stays linked. People can unlink it on Settings once they've set a password. Passwords keep working alongside.

Everyone can download their data from **Settings → Your data**: a zip of their calendars, cards, birthdays, uploaded photos with their names and faces, and exports, with keys and passwords taken out of settings. People can also delete their own account there, which removes all of it at once. The first admin's download skips everyone else's folders, and the first admin's account can't be deleted.

Wrong passwords are paused after 8 tries in 15 minutes. Passwords are stored as scrypt hashes, and session and invite tokens only as hashes.

## 7. Command-line tool

The original script still works on its own with just Python 3.8+ (no extra packages) for the A4 portrait calendar:

```sh
python3 immich_calendar.py --url http://192.168.1.20:2283 --key YOUR_KEY \
    --year 2027 --title "The Smith Family" --pdf
python3 immich_calendar.py --help
```

## 8. Development

```sh
uv venv -p 3.12 .venv && uv pip install -p .venv -r requirements-dev.txt
.venv/bin/python -m pytest -q                          # unit + API + page tests
.venv/bin/python tests/mock_immich.py --port 2283      # fake Immich with test people and photos
CONFIG_DIR=./config OUTPUT_DIR=./output .venv/bin/python -m immichcal.web   # http://localhost:8080
```

PDF and image tests run when Chrome or Chromium is installed and are skipped otherwise.

**Container:**
```sh
docker build --target test .                                   # full test suite inside the image
docker build --platform linux/amd64 -t paper-folk:dev .
python tests/e2e_container.py --image paper-folk:dev   # image vs. the mock Immich
```
With Podman add `--format docker` (otherwise the `HEALTHCHECK` is dropped) and always pass `--platform`. After an amd64 cross-build, Podman's cached base image is amd64 and later builds silently follow it.

The end-to-end script starts the mock, runs the image, generates and exports, and checks the PDF has 13 A4 pages, that every face is on the right date, the A3 Doxzoo PDF size, the Vistaprint pack and that the API key never appears in the logs.

**Layout:**

| Path | |
|---|---|
| `immichcal/client.py` | Immich API client (read-only, apart from the optional birthday write-back) |
| `immichcal/selection.py` | Photo selection (group shots, round-robin, favourites, albums, pins) |
| `immichcal/render.py` | The original A4 portrait layout (CSS unchanged) |
| `immichcal/render_double.py` | A4/A3 Double layouts and Vistaprint images |
| `immichcal/builder.py` | Load people, plan months, download, render |
| `immichcal/web/` | FastAPI app, background jobs, pages, exports |
| `tests/mock_immich.py` | Fake Immich (v3 API shapes) used by the tests |

**Test family and demo Immich:** `tools/testdata/generate_family.py` makes the fictional family's photos with Gemini (key `GEMINI_API_KEY` in `.env`; the photos are already committed, so you only need it to change them). `podman compose -f demo/immich/compose.yml up -d` then `python tools/testdata/seed_immich.py` gives a real Immich v3.3.5 on `http://localhost:2284` full of them, with faces found by Immich itself and names and birthdays set. `python tools/docs/screenshots.py` refreshes the guide's screenshots from a running app. For PhotoPrism: `podman compose -f demo/photoprism/compose.yml up -d` then `python tools/testdata/seed_photoprism.py` gives a PhotoPrism on `http://localhost:2343` with the same photos, its own face detection, the faces named from `faces.json`, and an app password for Paper Folk; `tests/mock_photoprism.py` is the mock the tests use. For the folder source, `python tools/testdata/make_photo_folder.py /some/empty/folder` (the code is in `tests/photo_folder.py`) makes the family's photos with XMP face regions, ratings and dates, written three ways (Lightroom-style sidecar, digiKam-style sidecar, embedded). For LibrePhotos: `podman compose -f demo/librephotos/compose.yml up -d` then `python tools/testdata/seed_librephotos.py` gives a LibrePhotos 1.8.0 on `http://localhost:2345` with the same photos, dates, favourites, album, named faces from `faces.json` and birth dates (the account's password is in the git-ignored `demo/librephotos/.secrets.json`); `tests/mock_librephotos.py` is the mock the tests use.

**CI:** `.gitea/workflows/ci.yml` runs the tests and builds the image on every push to the Gitea repo; pushes to `main` are then **deployed on tower** ([`deploy/tower.sh`](deploy/tower.sh)): it replaces the `paper-folk` container (port 8095, `/mnt/user/appdata/paper-folk`), finds the running Immich server container and connects to it (by name on its custom network, or through its published port on the default bridge), waits for the healthcheck and runs the app's Immich connection test. The Immich key comes from the repository secret `IMMICH_API_KEY` (*Settings → Actions → Secrets*). `.github/workflows/publish.yml` publishes the multi-arch image to GHCR when a `v*.*.*` tag is pushed (`:1.2.3`, `:1.2`, `:1`, `:latest`), or `:edge` when run by hand.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| "Immich rejected the API key" | The key is wrong, revoked or missing a permission. Make a new one (see step 1). |
| "Could not reach Immich at …" | Check the URL from inside the container's network. `localhost` means the calendar container itself; use the Unraid IP or put both containers on one network. |
| A month is empty | No photos of that month's birthday people were found. Check faces are tagged in Immich, or make a `Calendar <year> - <Month>` album. |
| Someone is missing | They need a name in Immich **and** a date of birth (in Immich, or set under People → Birthdays), and must be ticked on the People page. People hidden in Immich never appear in the app; unhide them in Immich to use them. |
| Album month ignored | The album name must be the prefix (default `Calendar <year>`) followed by the month, e.g. `Calendar 2027 - March`, `Calendar 2027 Mar` or `Calendar 2027 - 03`. |
| PDF looks different from the preview | Fonts and images are embedded in exports; regenerate if you changed options after exporting. |

## License

[MIT](LICENSE). The test family's photos in `tests/assets/family` are AI-generated and show no real people.

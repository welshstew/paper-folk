# Changelog

## 1.7.0

**Upgrading from 1.6.1:** nothing to do. A home install stays as it was: no sign-in, and everything works as before. Public mode is new, and only on when you set `PAPER_FOLK_MODE=public`; to run Paper Folk for family and friends on the internet, follow the [VPS guide](deploy/vps/README.md).

### Photos without a photo server

- **No photo server needed: upload photos to Paper Folk** (Settings → Photo source → **Upload to Paper Folk**). A new **Photos** page lets you add people with their birthdays and upload photos from a phone or computer. Then tap each face in a photo to say who it is, so calendars and cards centre on the right face. Photos are kept in `/config/uploads`, up to 2 GB by default (`UPLOAD_QUOTA_MB`). Every calendar, card and poster works with them.

### On phones

- **Works on phones.** On a narrow screen the menu becomes a tab bar at the bottom, and pages fit the width instead of scrolling sideways. Text boxes no longer make an iPhone zoom in, and buttons are bigger on touch screens. The month review shows photos two to a row, a deck shows each suit in rows of five, and Trump Cards categories become one small form each. Wide tables scroll inside their box. In every move-and-zoom editor, pinch with two fingers to zoom.
- **Add to Home Screen**: on an iPhone or Android phone, Safari's or Chrome's **Add to Home Screen** gives Paper Folk its own icon, and it opens full screen like an app.
- **Swipe between months** in the month review: swipe left for the next month, right for the previous one.

### AI pictures

- **ComfyUI as an AI provider** (Settings → AI image providers → **ComfyUI**): runs the AI jobs on your own ComfyUI server, so photos stay at home and images are free. Paper Folk sends the photo, runs a workflow and fetches the result through ComfyUI's own API; nothing is installed on the server, and photos only go to its temp folder. Also `COMFYUI_URL`.
- **Built-in workflows** for photo edits: **FLUX.2 klein 4B** (the default, Apache 2.0) and **Qwen-Image 2.1**. Every built-in idea and card style works with both.
- **Settings → ComfyUI workflows**: choose the workflow for each job, see which model files your server is missing (with download links and the folder for each), and pick a file you already have under another name, or move a text encoder between the graphics card and the CPU.
- **Import your own workflow**: title the boxes `PF Image`, `PF Prompt`, `PF Seed`, `PF Size` and `PF Output`, export it from ComfyUI with **Export (API)** and import it in Settings. Paper Folk checks it against your server and lists missing models or custom boxes. **Download for ComfyUI** gives any workflow back as a starting point.
- **Sharpen for print**: AI versions come back at about 1 megapixel and print soft on a whole page. The AI page now lists chosen versions below 200 DPI on an A4 or A3 Double (the Export page warns too), and **Sharpen for print** makes a 4200 px copy with ComfyUI (Real-ESRGAN: nothing invented, no prompt). The copy is chosen in place of the version, which stays.
- **Cut-out face stickers** in the Vistaprint pack: tick **Add cut-out face stickers too** for a `stickers/` folder of birthday faces cut out with a white edge (ComfyUI, BiRefNet or rembg).
- **Fill to fit**: Double calendars list photos that lose a third or more to the crop (AI page and Export page). **Fill to fit** extends them to their space's shape with ComfyUI (FLUX.2 klein or Qwen-Image), then puts the photo itself back over the middle, so only the new edges are made up.
- **AI art for card backs**: playing cards, Trump Cards and Pairs can have a back made from a description (ideas included), the same either way up, with ComfyUI and Z-Image-Turbo. Only the description is sent.
- New [ComfyUI guide](docs/comfyui.md), with notes for AMD cards tested on an RX 6750 XT.
- **OpenRouter as an AI provider** (Settings → AI image providers → **OpenRouter**, or `OPENROUTER_API_KEY`): one key and one bill for image models from Google (Nano Banana), OpenAI, Black Forest Labs (FLUX), ByteDance (Seedream 5.5), Qwen (Qwen Image 3) and xAI. On a public Paper Folk people can use their own OpenRouter key too, with step-by-step instructions. **Test** shows what's left on the key's credit limit, and running out of credit gives a plain message.
- **Newer AI models:** Black Forest Labs uses **FLUX 3.1 Image** by default (FLUX 3 Image and the cheaper FLUX 3 Klein are in the list; Kontext still works), and the edit keeps the photo's size and shape. Gemini lists **Nano Banana 3**; OpenAI lists GPT Image 2.5 Flare.

### Public mode: Paper Folk on the internet, with sign-in

- **Public mode, with sign-in** (`PAPER_FOLK_MODE=public`, for a VPS or anywhere on the internet). The admin invites people by link, and everyone has their own calendars, cards, birthdays, settings and photos. **Settings → People and limits** sets each person's photo storage, and whether people may use AI pictures. It also sets which photo sources they may choose, and which local addresses they may connect to. The default, `local`, is unchanged: no sign-in, full access.
- **Sign in with Google, or any OpenID Connect provider** (Authentik, Authelia, Keycloak, Pocket ID, Microsoft and others), in public mode. Set it up on **People and limits**, which shows the redirect URI to give the provider. Only people you've invited can sign in: with the email you invited, or from their invite link. Passwords still work.
- **A monthly allowance of AI pictures** for each person in public mode: 50 by default, set on **People and limits** for everyone or for one person. Each picture made counts, and failed ones don't. People see how many they have left on Settings. The first admin has no limit.
- **Your own AI keys** (public mode, on by default): each person can add their own Gemini, OpenAI, FLUX or Grok key on Settings. The steps for getting one are shown for each service, with links, and with how to cap what it costs. Pictures made with your own key are on your own bill and don't count towards the monthly allowance. Sharing the admin's AI providers is now off by default. Local AI and ComfyUI stay the admin's only.
- **Your data** (Settings, public mode): download everything Paper Folk keeps for you as a zip, or delete your account and all of it.
- **A Buy Me a Coffee link** in public mode (People and limits, or `SUPPORT_URL`): shown in the footer, on the sign-in page, and on invited people's Settings. Never shown on a local install.
- **VPS guide** ([`deploy/vps`](deploy/vps/README.md)): Paper Folk in public mode on a small rented server, such as a Hostinger KVM 2, with Docker Compose. Caddy handles HTTPS, and restic makes an encrypted nightly backup to Backblaze B2 or Cloudflare R2 (7 daily, 4 weekly and 12 monthly snapshots). The guide covers securing the server, restoring, updating, and running other projects on the same server.

### Shared spaces (public mode)

- **Shared spaces** (public mode): make calendars and cards together with your family or friends. Make a space at **Spaces** (from the new switcher at the top of every page) and add people who sign in here. Everyone in it sees the same calendars, cards and photos, and **My things** stays your own.
  - Owners manage the people, finalise calendars and delete things. Editors add photos and make changes. Reviewers look and export.
  - A space has its own photo storage (5 GB by default; the admin sets it on **People and limits**, where every space is listed), and each photo remembers who added it.
  - AI pictures in a space use the key or allowance of whoever makes them.
  - Leaving keeps the photos you added; deleting your account removes them and hands your spaces on.
  - **Add from my photos** on a space's Photos page: choose photos from your own library (Immich, PhotoPrism, uploads and the rest), by person, album or favourite. They're copied into the space at full size, with the names of the people in them and their birthdays, matched by name to the space's people. Photos show who added them, with an **Added by me** filter. Editors delete their own photos; the owner can delete any.
  - Reviewing together: comments on each calendar month and each card, hearts on photos ("keep this one"), and **I'm happy with March** sign-offs from every member ("2 of 3 happy"; a changed month needs signing off again). The owner's sign-off approves the month, and the owner sees who still has months to sign off. Buttons a reviewer (or a non-owner) can't use are hidden.
  - **What's new** in each space, with a count since your last look and a dot on the switcher for your other spaces. Open pages update themselves (comments in place, a reload when someone else changes what you're looking at, or a Reload bar if you're busy), and an edit to something someone else just changed is refused with who changed it, instead of overwriting their work.

### Fixed

- With a folder of photos as the source, **Home** always sent you to Settings, because a folder has no key.

## 1.6.1

**Upgrading from 1.6.0:** nothing to do.

- **Copy these birthdays to Immich** (or LibrePhotos), on the Birthdays page: copies the birthdays you set or imported in Paper Folk that Immich doesn't have yet, in one go, after you confirm. Useful for birthdays set before you switched on "Also save birthdays". Needs `person.update` on the API key; dates without a year stay in Paper Folk.

## 1.6.0

**Upgrading from 1.5.0:** nothing to do; Immich keeps working as before. The Unraid template is now called **Paper Folk for Immich** (container name `Paper-Folk-for-Immich` for new installs); existing containers keep their name and keep updating.

- **Birthdays in Paper Folk** (People → **Birthdays**): set a birthday by hand, or import birthdays from your phone's contacts (a vCard or CSV export from iPhone, Android, Google Contacts or Outlook). Paper Folk matches contacts to people by name, shows you the matches, and saves only the ones you tick. Only names and birthdays are read; the file is not kept. Immich is not changed.
- **Birthdays without a year** go on the birthday and perpetual calendars, without an age.
- **Birthdays from a contacts server or a birthday calendar**: on the Birthdays page, enter a CardDAV server (Nextcloud, iCloud, Fastmail, Radicale and others) or a calendar's secret .ics address once, then click **Check for new birthdays** to see the matches and tick the ones to save. A downloaded .ics file can also be imported like a contacts file. Paper Folk only reads them.
- **PhotoPrism as a photo source**: Settings → **Photo source → PhotoPrism**, with an app password. People, photos, favourites, albums and face boxes come from PhotoPrism; birthdays come from Paper Folk's Birthdays page, as PhotoPrism has none. Immich and PhotoPrism keep their own settings, so you can switch back. Also `PHOTO_SOURCE`, `PHOTOPRISM_URL` and `PHOTOPRISM_APP_PASSWORD`.
- **A folder of photos as a photo source**: Settings → **Photo source → Folder of photos**, for people who name faces in digiKam, Lightroom, Picasa, Mylio or Windows Photo Gallery. Paper Folk reads the face names, star ratings (4 or 5 stars = favourite) and dates from the XMP in the photos or in sidecar files, and each sub-folder is an album. The folder is only read; an index in `/config/sources/folder/` keeps rereads quick. Also `PHOTO_SOURCE=folder` and `PHOTO_FOLDER`.
- **LibrePhotos as a photo source**: Settings → **Photo source → LibrePhotos** (1.5 or later), with your LibrePhotos user name and password, as LibrePhotos has no API keys. People, their birth dates, photos, favourites, albums and face boxes come from LibrePhotos. **Also save birthdays in LibrePhotos** works as it does for Immich. Also `PHOTO_SOURCE=librephotos`, `LIBREPHOTOS_URL`, `LIBREPHOTOS_USER` and `LIBREPHOTOS_PASSWORD`.
- **Also save birthdays in Immich** (or LibrePhotos; Settings, off by default): when ticked, a birthday with a year that you set or import on the Birthdays page is also set in Immich. Needs `person.update` on the API key; without it, Paper Folk says so and keeps the birthday itself. Birthdays without a year, and removals, stay in Paper Folk.

## 1.5.0

**Upgrading from 1.4.0:** nothing to do. Through the years can use one more, optional, API key permission (`face.read`) to frame faces; see the README.

- **Home page:** "What would you like to print?" with a tile for each printable and your recent calendars, decks and projects. **Home** is now first in the menu; the calendar is one click away.
- **Trump Cards** (Cards → New deck → Trump Cards): a stats card game starring the people in Immich, 62 × 100 mm like the shop-bought packs.
  - **Cards:** one card per person, with more cards per person to reach the 12-card minimum, or **Add another card** for anyone; up to 60. Each card has a code (A1, A2…), a name you can change and an optional fun fact. Choose the photo, pin it, or move and zoom onto a face, as on playing cards.
  - **Categories:** 4 to 6, from seven packs: Family classics, Party animals, Superpowers, Around the house, **Family roast** (Silent Farter, Dishwasher Avoider, Dad Joke Power…), **Office legends** (Tardiness, Professionalism, Personal Hygiene…) for a deck of work colleagues, and **Real data** from Immich (age, photo count, days to the next birthday). Rename any category, choose whether highest or lowest wins, and set the range and unit, or make your own.
  - **Balanced stats:** the app spreads the values so no card is a sure winner (in a 30-card deck, every card wins 43–57 % of rounds, against 24–79 % for random values). Each card shows a bar for how often it wins. Type a value to fix it, tick up to two categories a card is **good at**, or make one card the **Super Trump** with a Kryptonite; **Rebalance** reshuffles everything else.
  - **Print:** six cards to an A4 or Letter page at home (double-sided, fold-and-glue or fronts only), a printer PDF with 3 mm bleed, a title card with everyone's faces, a rules card, and a one-page **rules leaflet** with variants and the list of cards.
- **Pairs** (Cards → New deck → Pairs): the turn-two-over matching game. A pair is **then and now** (each person's earliest photo and their latest, with the year taken), **two photos**, or a photo and a **name card**. 6 to 30 pairs, square 2.5" or poker cards, a rules card, and the same home print, printer PDF and card images as the other decks.
- **Birthday cards:** folded cards printed at home. The Home page lists **Upcoming birthdays** (the next 60 days), each with **Make a card**, or make one for anyone. Fronts: the age over a collage, then and now, a Through the years strip, or one photo. Type the message inside (or leave it blank), add a photo inside, change the age or colour. A5, A6 (two to a sheet), a one-sided A6 quarter-fold, or 5 × 7 in on Letter, with a "move the inside" adjustment for double-sided printing. See the [guide](docs/birthday-cards.md).
- **Through the years:** a poster of one person with a photo for every year of their life, labelled with their age and the year: a present for a milestone birthday. The app finds a photo taken between each pair of birthdays (solo photos and favourites first); choose another from that year, pin, or move and zoom so the faces line up. Choose the ages, labels, paper colour, and whether years without a photo show a quiet tile. Print at home on A4 or A3, or as a poster PDF with 3 mm bleed at A2, A1 or 50 × 70 cm. See the [guide](docs/years.md).
- **Perpetual birthday calendar:** every birthday on its date, with no weekdays and no year, so it hangs on the wall for good. Choose who goes on it (or one group), show or hide birth years, and a cover. Each month gets photos of its birthday people (pin the ones you like, new photos for the rest). Print A4 pages, or all twelve months on a one-page A3 poster. See the [guide](docs/perpetual.md).
- **Perpetual birthday calendar from a print service:** YouLovePrint and Doxzoo PDFs (A4 or A3 landscape, wire-bound), with each month's photos above its days, 3 mm bleed and 20 mm clear at the wire, like the yearly calendar's Double layout. **See the pages** shows them first.
- **Through the years: faces framed for you.** Each photo is zoomed and moved so the person's face sits in the middle of its tile at about the same size every year, using the faces Immich found. Needs the optional `face.read` permission on the API key; without it the page says what to add. Photos moved by hand stay put, and **Frame the faces again** reframes the rest.
- **AI looks for cards:** give one card, or every card in a deck, a new style with the same AI services as the calendar: Comic-book action, Trading-card shine, Superhero, Sports star or Film poster for Trump Cards; Royal portrait, Jester or Vintage engraving for playing cards; or your own prompt. Make 1–3 versions, pick one or go back to the original photo. The card back can get a look too, such as an art-deco pattern made from a photo of the dog.
- **AI looks for Pairs and birthday cards:** the same AI services as the calendar and decks can restyle a Pairs card (Cartoon, Storybook, Pop art, Pencil sketch) or the photos on a birthday card (Superhero, Pirate, Party, Oil painting, Cartoon), one at a time or all at once. You can go back to the original photo at any time.
- **Card images for online printers:** a ZIP with a 300 DPI PNG of every card (1/8" bleed, so poker cards are exactly 825 × 1125 px), the back, and a README listing which file is which. For MakePlayingCards, PrinterStudio, Printfromyoursofa and The Game Crafter. Trump Cards decks can also save their **stats as a CSV**.
- **Menu order:** Home, People, Calendar, Cards, Export, Settings.
- **Birthday cards:** a photo dated before the person was born no longer shows a negative age in the photo picker.
- **Docs:** new [cards guide](docs/cards-guide.md), with screenshots of the test family's decks.
- **Test data:** a fictional office team of 12 colleagues (AI-generated, like the test family), for an Office Trumps deck in the guide. Start the mock or seed the demo Immich with `--team`.

## 1.4.0

- **New name: Paper Folk.** The app now makes more than calendars. The image is now `ghcr.io/welshstew/paper-folk`, the project is at github.com/welshstew/paper-folk and the docs at welshstew.github.io/paper-folk.
  - **Existing installs keep working:** the image is still published as `immich-family-calendar` for now. To switch, change the container's Repository to `ghcr.io/welshstew/paper-folk:latest` and keep your Config and Exports paths, so settings and calendars carry over (see the README).
  - New Unraid template `my-paper-folk.xml`; the old one stays for existing installs.
- **Photo playing cards** (new **Cards** page): make a 52-card deck with 2 jokers from people in Immich. Put a photo on every card, or only on the aces, picture cards and jokers with the usual suit symbols on 2–10. Choose people for single cards, a whole rank (e.g. Grandma on every 5) or a whole suit; everyone else is shared out evenly, with a different photo on each card. Poker or bridge size, a patterned or photo back.
- **Print cards at home:** A4 or US Letter PDF at actual size with crop marks. Double-sided with an alignment test page and a "move backs" adjustment, fronts only, or fold-and-glue for printers without double-sided printing.
- **Deck editor:** the whole deck laid out by suit. Click a card to choose who is on it, step to the next photo, pick one from that person's photos (it shows which card already uses each one), pin it, or move and zoom onto a face. Click the back to use a photo or the pattern. Tick people (or a whole group), set ranks and suits, then make or update the deck and export it from the same page.
- **Printer PDF:** one card per page with 3 mm bleed, front then back, for UK card printers such as Doxzoo.

## 1.3.0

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

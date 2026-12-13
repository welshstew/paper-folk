# Proposal: more printables for Paper Folk

Status: agreed 2026-12-12 (what to build). Stage 6 built (home page + perpetual calendar, with YouLovePrint and Doxzoo PDFs). Pairs (stage 7) built. Stage 8 built; face framing added (face.read, optional). Stage 9 built, with AI looks on birthday card and Pairs photos. Details below are proposals to review before each
stage starts.

The four printables in this plan:

1. **Through the years**: a poster of one person, one photo for each year of their life.
2. **Pairs**: a matching card game; each pair is one person, as a baby and now.
3. **Perpetual birthday calendar**: everyone's birthdays by date, with no weekdays and no
   year, so it hangs on the wall for good.
4. **Birthday cards**: a folded card for one person, printed at home.

All four use what Paper Folk already reads from Immich: named people, dates of birth,
groups, favourites and the date each photo was taken. The app stays read-only.

## 0. What they share

| Already built | Used by |
|---|---|
| People and groups, hidden people, people without a date of birth | all |
| Photo choice: favourites and solo photos first, never the same photo twice | all |
| Swap, next photo, pin, move and zoom | all |
| Card renderer, home-print sheets (double-sided, fold and glue, fronts only), crop marks, alignment test page, printer PDF with bleed | Pairs, birthday cards |
| Calendar month pages, A4/A3 Double layouts, YouLovePrint/Doxzoo PDFs | perpetual calendar |
| AI sets (restyle a chosen photo) | birthday cards, Through the years title |
| Background jobs, exports list, Chromium PDF | all |

**A home page.** With six things to make, the menu bar gets crowded. The proposal: `/`
becomes a "What would you like to print?" page with a tile for each printable and your
recent projects. The menu bar keeps Home, People, Settings and the project you are in.

**Projects.** Each new printable is a project stored as one JSON file in
`/config/projects/<kind>/<id>.json`, like card decks. A family can have several of each.

**Photo dates.** Immich search takes `takenAfter` and `takenBefore` per person, so "photos
of Sam when Sam was 7" is a single query. Scanned old photos carry the scan date unless
someone fixed it in Immich; the guide will say so, and every slot can be swapped by hand.

**Face positions (optional).** `GET /faces?id=<asset>` gives each face's box, so the app
can centre and zoom on the right face automatically. It needs the `face.read` permission,
which current API keys don't have. Without it, everything works and you frame faces with
move and zoom; with it, faces line up from the start. Settings will say which you have.

## 1. Through the years (poster)

**What:** one person, a photo for each year of age from 0 to now, each labelled with the
age. A present for a milestone birthday (18th, 40th, Grandad's 80th).

**Choosing photos.** For each year n, search the person's photos taken between their n-th
and (n+1)-th birthdays. Prefer solo photos, then favourites, then the face largest in the
frame (needs face boxes). Years with no photo show a quiet "7" tile, or are left out
(your choice). Swap shows only that year's photos; "next" steps through them.

**Faces line up.** With face boxes, every tile is cropped so the face sits in the same
place at the same size, which is what makes these posters work. Without them, the tile
starts at the usual upper-centre focus and you adjust it.

**Layout.**

- Title (the person's name, or your own words), date of birth, and a footer such as
  "1985 – 2026".
- A grid that fits the number of years: 18 years is 6 × 3, 40 is 8 × 5, 80 is 10 × 8.
- Labels: age, the year, or both ("7 · 1992").
- Paper colour from the calendar palette, or white.
- Sizes: A4 and A3 for home printing, and A2, A1 and 50 × 70 cm for poster printers.

**Options for later (ask first):** "Together through the years" with two people side by
side, such as siblings; a strip format for a birthday card front (see 4).

**Exports:** home PDF at A4 or A3 (actual size); poster PDF with 3 mm bleed. Which UK
poster printers take uploads at A2 and A1 is to be researched in this stage.

## 2. Pairs (matching game)

The classic game of turning over two cards to find a match. It is called "Pairs" here:
"Memory" is a Ravensburger trademark in some countries.

**Kinds of pair** (one per deck):

| Kind | Card 1 | Card 2 | Good for |
|---|---|---|---|
| Then and now (default) | Earliest photo (age 0–5 if there is one) | Most recent photo | Everyone; the fun is matching baby to grown-up |
| Two photos | A photo | A different photo | Small children |
| Name and face | Photo | Name in big letters | Learning names of a big family |

**Deck:** 12 to 30 pairs (24 to 60 cards), from ticked people or whole groups. If there
are fewer people than pairs, a person can have two pairs with different photos.

**Cards:** square 63.5 × 63.5 mm by default (also poker size). One back for the deck, a
pattern or a photo, as for playing cards. The name is printed small on each face (option).
A rules card is included.

**Rules (printed):** shuffle the cards face down in a grid. Take turns to turn two over. A
match keeps the pair and plays again; otherwise turn them back. The most pairs wins.
Variants: say the person's name to keep a pair; fewer pairs for little players.

**Exports:** the playing-card home sheets (double-sided, fold and glue, fronts only) and a
printer PDF with bleed. MakePlayingCards and PrinterStudio make square cards; their sizes
will be checked in this stage.

## 3. Perpetual birthday calendar

**What:** 12 months with days 1–31 and no weekdays or year, with everyone's birthday on
its day: face, name and (optionally) the year they were born, so anyone can work out the
age. It never goes out of date, apart from new babies.

**Uses the calendar.** Same people, groups and month photo collage of that month's
birthday people. 29 February birthdays appear on the 29th (every year has one here).

**Layouts:**

| Layout | Pages | Notes |
|---|---|---|
| A4 portrait | 12 (+ cover) | Photo collage above a list of days; like the current calendar, without weekdays |
| A4 / A3 Double | 24–26 | Photo page above a dates page, wire-bound; same printer PDFs as now |
| One-page poster | 1 (A3 or A2) | All 12 months as columns, faces on their days; no photos |

**Options:** show birth years (on by default, off for people who'd rather not); show only
a group; cover title.

**Exports:** A4 PDF, Double calendars, YouLovePrint and Doxzoo PDFs (13 pages per side
instead of 26), poster PDF.

## 4. Birthday cards (printed at home)

**Start from "Upcoming birthdays":** a list of the next 60 days of birthdays from Immich,
each with "Make a card". You can also make a card for anyone, with or without a date of
birth (no age then).

**Card sizes** (UK envelopes):

| Card | Sheet | Fits envelope |
|---|---|---|
| A5 folded (148 × 210 mm) | One A4 sheet folded in half | C5 |
| A6 folded (105 × 148 mm) | Two per A4 sheet | C6 |
| A6 quarter-fold | One A4 sheet folded twice, printed on one side only | C6 |
| 5 × 7 in folded | US Letter | A7 (US) |

The quarter-fold works on any printer: everything is printed on one side, with the inside
turned upside down so it reads correctly after folding twice.

**Front designs:**

1. **Age:** a big number ("40") over a photo collage of them.
2. **Then and now:** a baby photo beside a recent one.
3. **Through the years strip:** a row of photos at different ages (uses 1).
4. **One photo:** a single photo, optionally restyled with an AI set (superhero, pirate,
   painted) the same way calendar photos are.

**Inside:** a message you type (default "Happy 40th birthday, Sam!"), optional photo, or
blank to write by hand. **Back:** blank, or a small "Made with Paper Folk" line (off by
default).

**Printing:** double-sided A4 with the alignment test page and "move the back" offsets
from the playing cards, but with a **short-edge** flip for folded cards. Fold lines and
crop marks are printed outside the card. Paper tip in the guide: 250–300 gsm silk or matt
card, and a test print on plain paper first.

## 5. Order of work

After the Family Trumps stages (3–5 of the cards plan):

| Stage | What | Why this order |
|---|---|---|
| 6 | Home page and projects store; perpetual birthday calendar | Mostly reuses the calendar, and the home page is needed once there are more printables |
| 7 | Pairs | Reuses the playing-card engine |
| 8 | Through the years, plus optional face boxes | New photo search by age; face boxes help here most |
| 9 | Birthday cards and Upcoming birthdays | Uses 1–3: collages, Through the years strip, card printing |

Each stage is its own branch and pull request, with tests, screenshots in the user guide
and a changelog entry.

## 6. Questions for later stages

- Ask before adding `face.read` to the recommended API key permissions (stage 8).
- Poster printers for A2/A1 (stage 8) and square card printers (stage 7): research then.
- Whether the home page replaces "Calendar" as the first page (stage 6).

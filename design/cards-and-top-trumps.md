# Proposal: photo playing cards and a family Top Trumps game

Status: agreed 2026-12-12. Stage 1 (decks, renderer, print layouts), stage 2 (Cards pages), stage 3 (Family Trumps), stage 4 (AI looks) and stage 5 (image packs, stats CSV, cards guide) are built.

The app today makes one product, the birthday calendar. This proposal adds two more products
that reuse the same people, groups, photo cache, move-and-zoom framing, AI enhancement and
PDF export:

1. **Playing cards**: a standard 52-card deck plus 2 jokers and a card back, with photos on
   the cards.
2. **Family Trumps**: a Top Trumps-style game. Each card is one person, with photo
   (optionally AI-restyled), a fun fact and 5–6 stat categories. The stats are balanced by
   the app. The user can rename the categories ("Strength" → "Stronk").

Both come with an at-home print PDF and export packs for real card printers.

> Naming: "Top Trumps" is a registered trademark of Winning Moves. The game in the app is
> called **Family Trumps** (or any title the user types). We never print the Top Trumps
> name or logo. The printers below use the generic name "trump cards" too.

---

## 1. How it fits in the app

- **Navigation:** Calendar · **Cards** · **Trumps** · People · Export · Settings.
- **Projects, not years.** A calendar is keyed by year. A deck is keyed by an id, with a
  name ("Smith family deck 2027"). Several decks can exist. They are stored in
  `/config/decks/<id>.json`.
- **Reused as-is:** people list and groups, the image cache, the candidate picker ("swap
  this photo for another of the same person"), pin, cycle, the move-and-zoom editor,
  background jobs with progress, headless-Chromium PDF, `/output` exports list.
- **Reused with a refactor:** the AI sets and variants are stored per calendar year now
  (`st["ai"]`). They move into a shared store keyed by project (calendar year or deck id),
  so a variant chosen for a deck doesn't change the calendar and the other way round.
- **Rendering:** same approach as the calendar: one HTML page per card size in CSS mm,
  rendered by Chromium to PDF or to PNG at 300 DPI.

## 2. Playing cards

### Card size

| Size | Trim | With 3 mm (1/8") bleed | 300 DPI file |
|---|---|---|---|
| Poker (default) | 63.5 × 88.9 mm (2.5 × 3.5") | 69.85 × 95.25 mm | 825 × 1125 px |
| Bridge | 57.2 × 88.9 mm (2.25 × 3.5") | 63.5 × 95.25 mm | 750 × 1125 px |

### Card face

- Full-bleed photo. By default it is framed a little above the centre, where faces usually
  are; the move-and-zoom editor adjusts it per card.
- Corner index panels: rank and suit top-left, the same rotated 180° bottom-right, on a
  small white rounded panel so they read on any photo. Red for ♥ ♦, black for ♠ ♣.
- Optional name strip along the bottom edge (off by default).
- Aces: a large suit symbol over the photo. Court cards (J, Q, K): an optional crown,
  sword or banner frame, and an AI "royal portrait" preset.
- Jokers: any photo. The AI "jester" preset is a natural fit.
- **Card back:** one design for the whole deck: a photo, an AI image, or a pattern with the
  deck title. The pattern is the default and is symmetric, so the backs don't give away
  which card is which. Any photo back is printed the same on every card.

### Putting people on cards

The user can use any of these together. The most specific rule wins:

1. **By card:** pick the person and photo for one card. Pin it so reshuffles keep it.
2. **By rank:** one person (or several, in turn) on all four cards of a rank (for example
   Grandma = every 5).
3. **By suit:** one person or group per suit (for example ♥ = Mum's side, ♠ = Dad's side).
4. **Auto-fill** from the chosen people and groups: the other cards are shared out evenly
   at random. Each person gets a different photo on each card (solo photos first,
   favourites first) until they run out of photos.

The deck screen is a 4 × 13 grid plus 2 jokers and the back. Each card has the calendar's
tools: swap, next photo, pin, frame, AI.

## 3. Family Trumps

### Deck

- **Default 30 cards** plus a title card and a rules card. Commercial packs use about 30
  cards; the printers below sell 32 and 36.
- Each card gets a code, A1–H4 style, for "find card C3" games.
- **Fewer people than cards:** a person can have more than one card, each with a different
  photo or AI look ("Baby Bob" from an old photo, "Pirate Bob" from an AI set). The other
  choice is a smaller deck: the minimum is 12 cards.

### Card face

Title bar with the card's name. Photo panel (AI background optional). A one-line fun fact
the user writes. 5 or 6 stat rows: category name, value and unit. Categories where lowest
wins show a ▼ marker. The card code sits in a corner. Colour themes follow the calendar's
palette, or one per pack.

### Categories

Each category has: a name (renameable), a meaning, a direction (▲ highest wins or
▼ lowest wins), a range and a unit. Varied ranges and units make the cards feel real. The
user picks 5 or 6 from a pack, mixes and matches, or adds their own.

**Pack: Family classics**

| Category | Meaning | Wins | Range / unit |
|---|---|---|---|
| Strength | Jar-opening power | ▲ | 1–100 |
| Speed | First to the last biscuit | ▲ | 1–50 mph |
| Brain Power | Pub-quiz usefulness | ▲ | 1–200 IQ-ish |
| Cuddle Factor | Quality of hugs | ▲ | 1–10 |
| Cheekiness | Mischief level | ▲ | 1–100 |
| Snack Radar | Can detect a crisp packet opening at… | ▲ | 1–500 m |
| Bedtime Resistance | Minutes past bedtime | ▲ | 0–180 min |
| Morning Grumpiness | Grumbles before the first cup of tea | ▼ | 0–20 |

**Pack: Party animals**

| Category | Meaning | Wins | Range / unit |
|---|---|---|---|
| Dance Moves | Kitchen-disco skill | ▲ | 1–10 |
| Volume | Loudest laugh | ▲ | 40–120 dB |
| Karaoke Courage | Songs before giving up the mic | ▲ | 0–30 |
| Joke Quality | Groans per joke | ▼ | 0–10 |
| Stamina | Hours until the sofa wins | ▲ | 1–12 h |
| Selfie Count | Photos per day out | ▲ | 0–300 |

**Pack: Superpowers**

| Category | Meaning | Wins | Range / unit |
|---|---|---|---|
| Super Strength | | ▲ | 1–100 |
| Bravery | Spider-removal willingness | ▲ | 1–100 |
| Stealth | Sneaking past a sleeping baby | ▲ | 1–100 |
| Laser Stare | "The Look" when you misbehave | ▲ | 1–1000 W |
| Healing Power | Plaster-and-kiss effectiveness | ▲ | 1–10 |
| Weakness | How fast you cry at sad films | ▼ | 1–10 |

**Pack: Around the house**

| Category | Meaning | Wins | Range / unit |
|---|---|---|---|
| Tidiness | | ▲ | 1–100 % |
| Remote Control Hogging | Hours per week in charge | ▲ | 0–40 h |
| Cooking | | ▲ | 1–5 stars |
| Sock Losing | Odd socks a month | ▼ | 0–25 |
| Nap Power | Fastest to fall asleep on the sofa | ▼ | 1–60 min |
| Gadget Skills | Can fix the Wi-Fi | ▲ | 1–100 |
| Getting Lost | Wrong turns per trip | ▼ | 0–15 |

**Pack: Family roast** (affectionate jibes at the family's habits; every card gets some,
because the stats are balanced)

| Category | Meaning | Wins | Range / unit |
|---|---|---|---|
| Silent Farter | Deadliness of the ones nobody hears | ▲ | 1–10 |
| Dishwasher Avoider | Days since they last emptied it | ▲ | 0–365 days |
| Dad Joke Power | Groans per joke | ▲ | 0–10 |
| Snore Volume | Loudest night recorded | ▲ | 20–120 dB |
| Duvet Hogging | Share of the duvet by morning | ▲ | 0–100 % |
| Last Biscuit Bandit | Last biscuits taken this year | ▲ | 0–200 |
| Selective Hearing | "I didn't hear you"s a day | ▲ | 0–40 |
| Floordrobe | Clothes on the floor next to the basket | ▲ | 0–100 items |
| Fridge Staring | Minutes a day looking for something that isn't there | ▲ | 0–30 min |
| Backseat Driving | Instructions per car journey | ▲ | 0–200 |
| Thermostat Fiddling | Changes a day | ▲ | 0–20 |
| Tupperware Lid Loser | Lids missing this year | ▲ | 0–30 |
| Long Goodbyes | Minutes from "right, we're off" to the car | ▲ | 0–90 min |
| Hangry Factor | Grumpiness when tea is late | ▲ | 1–10 |
| Bathroom Marathon | Minutes per visit | ▲ | 0–60 min |
| Loo Roll Replacing | Times they have changed the roll | ▼ | 0–50 |
| Sock Pong | Shoes-off clearance zone | ▲ | 0–10 m |
| Sulk Duration | Minutes after losing at a board game | ▲ | 0–600 min |
| Car Karaoke | Volume when their song comes on | ▲ | 40–120 dB |
| Phone at Dinner | Checks per meal | ▼ | 0–30 |

Most of these are ▲ so the worst habit wins the round, which is the joke. A few (Loo Roll
Replacing, Phone at Dinner) stay ▼ so a deck mixes both. Like every pack, any name can be
changed ("Silent Farter" → "Silent But Deadly"), and categories can be mixed with other
packs.

**Pack: Office legends** (for a deck of work colleagues; the deck title is free text, so
call it "Office Trumps")

| Category | Meaning | Wins | Range / unit |
|---|---|---|---|
| Tardiness | Minutes late to the 9 o'clock meeting | ▼ | 0–90 min |
| Professionalism | Could present to the board right now | ▲ | 1–100 % |
| Personal Hygiene | Freshness after the lunchtime run | ▲ | 1–10 |
| Reply-All Rage | Reply-all emails sent a month | ▼ | 0–50 |
| You're On Mute | Times a month they talk to nobody | ▼ | 0–30 |
| Tea Round Generosity | Rounds made a week | ▲ | 0–20 |
| Biscuit Theft | Biscuits taken from the shared tin a week | ▼ | 0–60 |
| Jargon Density | "Let's circle back"s per meeting | ▼ | 0–40 |
| Inbox Zero | Unread emails | ▼ | 0–20,000 |
| Desk Tidiness | | ▲ | 1–100 % |
| Printer Whispering | Can unjam the printer | ▲ | 1–100 |
| Meeting Stamina | Hours of meetings before checking the phone | ▲ | 0–8 h |
| Holiday Tetris | Days off gained by booking round bank holidays | ▲ | 0–30 days |
| Fridge Crimes | Lunches "borrowed" from the office fridge | ▼ | 0–12 |
| Microwave Fish Incidents | | ▼ | 0–10 |
| Excuse Creativity | Quality of the reason the report is late | ▲ | 1–10 |
| Caffeine Dependency | Coffees before 11 a.m. | ▲ | 0–12 cups |
| Deadline Panic | Calmness as the deadline hits | ▼ | 1–10 |

Balancing keeps it friendly: every card wins about half its duels, so the deck never
crowns a "worst colleague", and a low Personal Hygiene score comes with a high score
somewhere else. "Years of Wisdom" works for colleagues whose date of birth is in Immich;
"Years of Service" can be added as a typed-in category.

**Real-data categories (from Immich).** These are not balanced; the app keeps the real
value and balances the others around it (see below):

| Category | Source | Wins |
|---|---|---|
| Years of Wisdom | age from the date of birth | ▲ |
| Paparazzi Rating | number of photos of the person in Immich | ▲ |
| Birthday Countdown | days to the next birthday | ▼ |

Renaming is free text per deck: "Strength" can be "Stronk" and "Snack Radar" can be
"Biscuit Sense". The meaning, direction and range stay. The user can also flip direction
and change the unit, and the values are rescaled.

### Balance

Top Trumps is fair when no card is a sure winner and every card has a category it is good
at. The app sets the values like this:

1. In each category, the values are spread evenly over the range (every category has one
   top card, one bottom card and an even spread between).
2. A local search swaps values between cards within a category until:
   - every card's total rank is about the same, and
   - every card's chance of winning a round is about the same. A round is counted as both
     choosing a category (picking the card's best category) and defending against the
     opponent's best category.
3. Values the user typed or locked, and real-data categories, are fixed. The search
   balances around them.
4. A small random jitter turns ranks into values like 73 or 41 mph, so the numbers don't
   look evenly spaced.

Prototype result (simulation, 2,000 games per deck):

| Deck | Weakest card wins a round | Strongest card wins a round | Rank-sum spread |
|---|---|---|---|
| 30 cards × 6 categories, random | 19 % | 67 % | 29–144 |
| 30 cards × 6 categories, balanced | 43 % | 57 % | 86–89 |
| 30 × 6 with one real-data category fixed | 43 % | 57 % | 84–90 |
| 16 × 5 balanced | 40 % | 60 % | 37–38 |

Perfectly equal isn't possible (someone holds each top value) and wouldn't be fun. The
editor shows each card's strength as a small bar, so the user can see a card they made too
strong by hand. A **"Rebalance"** button reruns the search. An optional **Super Trump**
card is deliberately strong (see the rules).

Personality nudge (optional): the user can tick "this person is good at …" for one or two
categories per card. The balancer puts that person in the top third for those categories
and pays for it elsewhere. Grandad really can be the champion of Nap Power.

### How to play (printed on the rules card and in the leaflet)

**Players:** 2 or more. **Goal:** win all the cards.

1. Shuffle the cards and deal them all out face down. If the cards don't divide evenly,
   put the spare cards aside. Each player holds their cards in a face-down pile and looks
   only at their top card.
2. The youngest player goes first. They choose a category on their top card and read out
   its name and value. For example: "Snack Radar, 420 metres!"
3. Everyone else reads out the same category from their own top card.
4. The best value wins. For ▲ categories the highest number wins. For ▼ categories the
   lowest number wins. The winner takes all the top cards, puts them at the bottom of
   their pile, and chooses the category for the next round.
5. **Draw:** if the best values are equal, everyone puts their top card in the middle. The
   same player chooses again from their next card. The winner of that round also takes the
   cards in the middle.
6. When a player has no cards left, they are out. The last player with cards wins.

**Quick game:** set a 10-minute timer. When it rings, the player with the most cards wins.

**Variants**

- **Super Trump:** one card beats every other card in every category, except against the
  one card marked as its Kryptonite. Use it only if the deck has a Super Trump card.
- **Wildcard round:** once per game, a player can call "Upside down!" before choosing.
  That round, the lowest value wins in every category.
- **Little players:** turn both cards face up and choose the category together. This is
  good for teaching numbers.
- **Guess who:** one player reads out the stats only. The others guess who the card is.

## 4. AI

The same providers and set/variant flow as the calendar (Gemini, OpenAI, local, FLUX).
New presets that suit cards:

- Trumps: comic-book action background, trading-card hologram, superhero, sports-star
  stadium, film-poster.
- Playing cards: royal portrait (J/Q/K), jester (jokers), vintage engraving.
- Card back: an AI pattern from a prompt (e.g. "art-deco pattern with our dog").

As with the calendar themes, the presets describe a style and never name a franchise or a
copyrighted character.

## 5. Printing at home

One PDF, for **A4 or US Letter**, at actual size.

| Card | Per page | Layout |
|---|---|---|
| Poker 63.5 × 88.9 | 9 | 3 × 3 |
| Bridge 57.2 × 88.9 | 9 | 3 × 3 |
| Trumps 62 × 100 | 6 | 3 × 2 (keeps 10 mm+ margins that home printers can print) |

- **Crop marks** in the margins, in line with every card edge. Cards touch, so one cut
  separates two cards.
- **Double-sided printing:** each fronts page is followed by its backs page. The backs are
  mirrored for a long-edge flip. A first **alignment test page** has a cross on the front
  and on the back. If they don't line up, the user can move the backs by ± mm in the
  options and print the test again.
- **No duplex printer:** a "fold and glue" layout puts the front and back side by side,
  with a fold line between. Half the cards per page.
- The first page has a **50 mm check bar**, with the text "Print at 100% / Actual size, not
  Fit to page".
- Tips in the leaflet: 250–300 gsm silk or matt card (most home inkjets feed up to about
  250–300 gsm from the rear tray). Or print on 100–160 gsm paper and put each card in a
  penny sleeve with an old playing card behind it. A 3–5 mm corner rounder gives the real
  card feel.
- The rules leaflet prints as one A4 page that folds into four, or as the rules card in
  the deck.

## 6. Card printers (researched 2026-12-12)

UK first. Prices are what the sites showed; they change.

| Printer | Where | Playing cards | Trump cards | How you send it | Notes |
|---|---|---|---|---|---|
| **Doxzoo** | UK | Poker 2.5 × 3.5", 1 deck upwards, £5 minimum order | Custom sizes on request | One multi-page PDF: front of card 1, back of card 1, front of card 2… | Already used for calendars. Bleed spec to confirm (their calendars use 3 mm). |
| **Ivory Graphics** | UK (Cambs) | Poker, bridge and more; fully custom fronts and backs | Standard 62 × 100 mm, 36 cards (more or fewer on request) | PDFs on their templates, zipped; or send photos + their trump worksheet and they make the artwork | Quote-based. Free test deck offered. |
| **Printfromyoursofa** | UK (Essex) | Poker and bridge, linen casino card | 62 × 100 mm, 32 cards personalised on both sides | Their online designer (upload images) | Image pack upload. |
| **PrinterStudio (.co.uk)** | Ships to UK | Poker etc., up to 106 photos per deck, fronts + backs | Trump size available | Online designer, image upload | |
| **MakePlayingCards (MPC)** | Hong Kong, ships worldwide | Poker 63.5 × 88.9 mm, 18–612 cards a deck, every card can be custom on both sides; about $16.95 for one 54-card deck | Trump 62 × 100 mm (2.45 × 3.95") | Image upload, 300 DPI, 1/8" bleed; poker files at least 822 × 1122 px | Cheapest past a few decks. Slow shipping to the UK, and import VAT may apply. |
| **The Game Crafter** | US | Poker deck about $9 (18-card sheets at $2.99) | | 825 × 1125 px PNG per card | Cards arrive in random order. |
| **DriveThruCards** | US | Print on demand | | PDF/X-1a, one face per page, 2.75 × 3.75" page | Strictest file spec. |

### Exports to build

1. **Home print PDF** (section 5).
2. **Printer PDF**: one card per page with 3 mm bleed, in front/back order. Works for
   Doxzoo and Ivory, and for most UK digital printers.
3. **Image pack (ZIP)**: one 300 DPI PNG per card with bleed (poker 825 × 1125, trump
   62 × 100 + 3 mm bleed = 803 × 1252), named in order (`01-AS-front.png`, `back.png`…), plus a
   README that says which file goes on which card. Works for MPC, PrinterStudio,
   Printfromyoursofa and The Game Crafter.
4. **Rules leaflet PDF** and a **stats CSV** (for Ivory's "send us a worksheet" service).

## 7. Stages

Each stage is its own branch and pull request, with tests, as before.

1. **Foundation:** deck store and API, playing-card renderer (both face styles, back),
   who-goes-on-which-card rules, home-print layout (duplex, fronts only, fold) with crop
   marks, printer PDF with 3 mm bleed.
2. **Playing cards:** deck screen, assignment rules, card back, jokers, exports.
3. **Family Trumps:** categories and packs, renaming, the balancer, the stats editor with
   strength bars, title and rules cards, the leaflet.
4. **AI for cards:** move AI sets to a per-project store, new presets, per-card
   variants.
5. **Printer packs and docs:** printer PDF and image packs, user guide pages, screenshots
   of the test family, tests (balance properties, imposition maths, page counts).

## 8. Questions

Settled 2026-12-12:

- **Card faces:** a per-deck option: photo on every card, or photos on the picture cards
  (J/Q/K, aces, jokers) only, with the usual suit symbols on the number cards.
- **Trumps stats:** the app balances them. The user can edit or lock any value, then
  press Rebalance.
- **Small decks:** one card per person by default, with an "add another card for this
  person" button (different photo or AI look).
- **Delivery:** in the stages of section 7, one branch and PR each.

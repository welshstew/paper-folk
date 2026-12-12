"""Family Trumps: category packs, balancing and stat values.

A deck has 4-6 categories and 12+ cards. Every stat is worked out from a "goodness"
between 0 (worst) and 1 (best) in its category:

- Free cells get evenly spread goodness levels, which a local search swaps between cards
  until every card wins about as often as every other (see design/cards-and-top-trumps.md).
- Fixed cells (a value the user typed and locked, or real data from Immich) keep their
  value; the search balances the free cells around them.
- Goodness becomes a value in the category's range (reversed for "lowest wins"), with a
  little jitter so the numbers don't look evenly spaced. Jitter never changes the order.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import asdict, dataclass

MIN_CARDS, MAX_CARDS = 12, 60
MIN_CATS, MAX_CATS = 4, 6
DEFAULT_CARDS = 30
REAL = ("age", "photos", "birthday")  # real-data categories, read from Immich


@dataclass(frozen=True)
class Category:
    key: str
    name: str
    meaning: str = ""
    higher: bool = True       # True: highest wins (▲); False: lowest wins (▼)
    lo: float = 1
    hi: float = 100
    unit: str = ""
    real: str | None = None   # "age" | "photos" | "birthday"

    def to_dict(self):
        return asdict(self)


def C(key, name, meaning, higher, lo, hi, unit=""):
    return Category(key, name, meaning, higher, lo, hi, unit)


PACKS = {
    "classics": ("Family classics", [
        C("strength", "Strength", "Jar-opening power", True, 1, 100),
        C("speed", "Speed", "First to the last biscuit", True, 1, 50, "mph"),
        C("brain", "Brain Power", "Pub-quiz usefulness", True, 1, 200, "IQ-ish"),
        C("cuddle", "Cuddle Factor", "Quality of hugs", True, 1, 10),
        C("cheek", "Cheekiness", "Mischief level", True, 1, 100),
        C("snack", "Snack Radar", "Can hear a crisp packet open at…", True, 1, 500, "m"),
        C("bedtime", "Bedtime Resistance", "Minutes past bedtime", True, 0, 180, "min"),
        C("grumpy", "Morning Grumpiness", "Grumbles before the first cup of tea", False, 0, 20),
    ]),
    "party": ("Party animals", [
        C("dance", "Dance Moves", "Kitchen-disco skill", True, 1, 10),
        C("volume", "Volume", "Loudest laugh", True, 40, 120, "dB"),
        C("karaoke", "Karaoke Courage", "Songs before giving up the mic", True, 0, 30),
        C("jokes", "Joke Quality", "Groans per joke", False, 0, 10),
        C("stamina", "Stamina", "Hours until the sofa wins", True, 1, 12, "h"),
        C("selfies", "Selfie Count", "Photos per day out", True, 0, 300),
    ]),
    "super": ("Superpowers", [
        C("superstrength", "Super Strength", "", True, 1, 100),
        C("bravery", "Bravery", "Spider-removal willingness", True, 1, 100),
        C("stealth", "Stealth", "Sneaking past a sleeping baby", True, 1, 100),
        C("laser", "Laser Stare", "\"The Look\" when you misbehave", True, 1, 1000, "W"),
        C("healing", "Healing Power", "Plaster-and-kiss effectiveness", True, 1, 10),
        C("weakness", "Weakness", "How fast you cry at sad films", False, 1, 10),
    ]),
    "house": ("Around the house", [
        C("tidy", "Tidiness", "", True, 1, 100, "%"),
        C("remote", "Remote Control Hogging", "Hours per week in charge", True, 0, 40, "h"),
        C("cooking", "Cooking", "", True, 1, 5, "stars"),
        C("socks", "Sock Losing", "Odd socks a month", False, 0, 25),
        C("nap", "Nap Power", "Minutes to fall asleep on the sofa", False, 1, 60, "min"),
        C("gadget", "Gadget Skills", "Can fix the Wi-Fi", True, 1, 100),
        C("lost", "Getting Lost", "Wrong turns per trip", False, 0, 15),
    ]),
    "roast": ("Family roast", [
        C("farter", "Silent Farter", "Deadliness of the ones nobody hears", True, 1, 10),
        C("dishwasher", "Dishwasher Avoider", "Days since they last emptied it", True, 0, 365, "days"),
        C("dadjoke", "Dad Joke Power", "Groans per joke", True, 0, 10),
        C("snore", "Snore Volume", "Loudest night recorded", True, 20, 120, "dB"),
        C("duvet", "Duvet Hogging", "Share of the duvet by morning", True, 0, 100, "%"),
        C("biscuit", "Last Biscuit Bandit", "Last biscuits taken this year", True, 0, 200),
        C("hearing", "Selective Hearing", "\"I didn't hear you\"s a day", True, 0, 40),
        C("floordrobe", "Floordrobe", "Clothes on the floor next to the basket", True, 0, 100, "items"),
        C("fridge", "Fridge Staring", "Minutes a day looking for something that isn't there", True, 0, 30, "min"),
        C("backseat", "Backseat Driving", "Instructions per car journey", True, 0, 200),
        C("thermostat", "Thermostat Fiddling", "Changes a day", True, 0, 20),
        C("lids", "Tupperware Lid Loser", "Lids missing this year", True, 0, 30),
        C("goodbyes", "Long Goodbyes", "Minutes from \"right, we're off\" to the car", True, 0, 90, "min"),
        C("hangry", "Hangry Factor", "Grumpiness when tea is late", True, 1, 10),
        C("bathroom", "Bathroom Marathon", "Minutes per visit", True, 0, 60, "min"),
        C("looroll", "Loo Roll Replacing", "Times they have changed the roll", False, 0, 50),
        C("sockpong", "Sock Pong", "Shoes-off clearance zone", True, 0, 10, "m"),
        C("sulk", "Sulk Duration", "Minutes after losing at a board game", True, 0, 600, "min"),
        C("karaokecar", "Car Karaoke", "Volume when their song comes on", True, 40, 120, "dB"),
        C("phone", "Phone at Dinner", "Checks per meal", False, 0, 30),
    ]),
    "office": ("Office legends", [
        C("tardiness", "Tardiness", "Minutes late to the 9 o'clock meeting", False, 0, 90, "min"),
        C("professional", "Professionalism", "Could present to the board right now", True, 1, 100, "%"),
        C("hygiene", "Personal Hygiene", "Freshness after the lunchtime run", True, 1, 10),
        C("replyall", "Reply-All Rage", "Reply-all emails sent a month", False, 0, 50),
        C("mute", "You're On Mute", "Times a month they talk to nobody", False, 0, 30),
        C("tearound", "Tea Round Generosity", "Rounds made a week", True, 0, 20),
        C("biscuittheft", "Biscuit Theft", "Biscuits taken from the shared tin a week", False, 0, 60),
        C("jargon", "Jargon Density", "\"Let's circle back\"s per meeting", False, 0, 40),
        C("inbox", "Inbox Zero", "Unread emails", False, 0, 20000),
        C("desk", "Desk Tidiness", "", True, 1, 100, "%"),
        C("printer", "Printer Whispering", "Can unjam the printer", True, 1, 100),
        C("meetings", "Meeting Stamina", "Hours of meetings before checking the phone", True, 0, 8, "h"),
        C("holiday", "Holiday Tetris", "Days off gained by booking round bank holidays", True, 0, 30, "days"),
        C("fridgecrimes", "Fridge Crimes", "Lunches \"borrowed\" from the office fridge", False, 0, 12),
        C("fish", "Microwave Fish Incidents", "", False, 0, 10),
        C("excuses", "Excuse Creativity", "Quality of the reason the report is late", True, 1, 10),
        C("caffeine", "Caffeine Dependency", "Coffees before 11 a.m.", True, 0, 12, "cups"),
        C("panic", "Deadline Panic", "Calmness as the deadline hits", False, 1, 10),
    ]),
    "real": ("Real data from Immich", [
        Category("age", "Years of Wisdom", "Age, from the date of birth in Immich", True, 0, 100,
                 "years", "age"),
        Category("photos", "Paparazzi Rating", "Photos of them in Immich", True, 0, 5000, "photos",
                 "photos"),
        Category("birthday", "Birthday Countdown", "Days to their next birthday", False, 0, 365,
                 "days", "birthday"),
    ]),
}
CATEGORIES = {c.key: c for _, cats in PACKS.values() for c in cats}
DEFAULT_CATEGORIES = ["strength", "speed", "brain", "cuddle", "snack", "grumpy"]


def category_from(d):
    """A Category from stored/user data, validated."""
    name = str(d.get("name", "")).strip()[:28]
    if not name:
        raise ValueError("Every category needs a name")
    try:
        lo, hi = float(d.get("lo", 1)), float(d.get("hi", 100))
    except (TypeError, ValueError):
        raise ValueError(f"{name}: the range must be numbers") from None
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        raise ValueError(f"{name}: the top of the range must be more than the bottom")
    if abs(hi) > 1e7 or abs(lo) > 1e7:
        raise ValueError(f"{name}: the range is too big")
    real = d.get("real") or None
    if real not in (None, *REAL):
        raise ValueError(f"{name}: unknown real-data source")
    key = str(d.get("key") or "").strip()[:40]
    if not key or not all(ch.isalnum() or ch in "-_" for ch in key):
        raise ValueError(f"{name}: bad category key")
    return Category(key, name, str(d.get("meaning", "")).strip()[:90], bool(d.get("higher", True)),
                    lo, hi, str(d.get("unit", "")).strip()[:12], real)


def check_categories(cats):
    cats = [category_from(c) for c in cats]
    if not MIN_CATS <= len(cats) <= MAX_CATS:
        raise ValueError(f"Choose {MIN_CATS} to {MAX_CATS} categories")
    if len({c.key for c in cats}) != len(cats):
        raise ValueError("A category is in the deck twice")
    return cats


# --------------------------------------------------------------------------- values
def decimals(cat: Category, n_cards):
    """Whole numbers unless the range is too narrow to keep most values apart."""
    return 0 if (cat.hi - cat.lo) >= 2 * n_cards or cat.real else 1


def fmt(value, cat: Category, n_cards=30):
    if value is None:
        return "?"
    d = 0 if float(value).is_integer() else decimals(cat, n_cards)
    s = f"{value:,.{d}f}"
    return f"{s} {cat.unit}".strip() if cat.unit != "%" else f"{s}%"


def goodness(value, cat: Category, lo=None, hi=None):
    lo = cat.lo if lo is None else lo
    hi = cat.hi if hi is None else hi
    g = (value - lo) / (hi - lo) if hi > lo else 0.5
    g = min(1.0, max(0.0, g))
    return g if cat.higher else 1 - g


def value_from(g, cat: Category, n_cards, jitter=0.0):
    """Goodness 0-1 to a value in range. jitter in -0.5..0.5 moves it under half a level."""
    g = min(1.0, max(0.0, g + jitter * 0.8 / n_cards))
    v = cat.lo + (g if cat.higher else 1 - g) * (cat.hi - cat.lo)
    d = decimals(cat, n_cards)
    return round(v, d) if d else int(round(v))


# --------------------------------------------------------------------------- balance
def strengths(G):
    """Each card's chance of winning a round, 0-1: half attacking with its best category,
    half defending against each opponent's best. G[card][cat] is goodness."""
    n, c = len(G), len(G[0]) if G else 0
    if n < 2 or not c:
        return [0.5] * n
    best = [max(range(c), key=lambda k: G[i][k]) for i in range(n)]
    out = []
    for i in range(n):
        a = d = 0
        gi = G[i]
        bi = best[i]
        for j in range(n):
            if j == i:
                continue
            a += gi[bi] > G[j][bi]
            d += gi[best[j]] > G[j][best[j]]
        out.append((a + d) / (2 * (n - 1)))
    return out


def _cost(G, nudges):
    s = strengths(G)
    sums = [sum(r) for r in G]
    pen = sum(max(0.0, 2 / 3 - G[i][k]) for i, k in nudges)
    return statistics.pvariance(s) * 100 + statistics.pvariance(sums) + pen * 2


def balance(n, c, fixed=None, nudges=(), seed=0, iters=None):
    """Goodness matrix G[n][c]. fixed: {(card, cat): goodness} kept as is.
    nudges: [(card, cat)] the card should be good at (top third)."""
    fixed = fixed or {}
    rng = random.Random(seed)
    G = [[0.0] * c for _ in range(n)]
    free_cells = {}
    for k in range(c):
        levels = [(i + 0.5) / n for i in range(n)]
        taken = [fixed[(i, k)] for i in range(n) if (i, k) in fixed]
        for g in taken:  # each fixed value uses up the nearest level
            levels.remove(min(levels, key=lambda x: abs(x - g)))
        cards = [i for i in range(n) if (i, k) not in fixed]
        rng.shuffle(levels)
        for i, g in zip(cards, levels):
            G[i][k] = g
        for i in range(n):
            if (i, k) in fixed:
                G[i][k] = fixed[(i, k)]
        if len(cards) > 1:
            free_cells[k] = cards
    cols = list(free_cells)
    if not cols:
        return G
    nudges = [(i, k) for i, k in nudges if k in free_cells and i in free_cells[k]]
    # Start nudged cards high, which saves the search a lot of work.
    for i, k in nudges:
        j = max(free_cells[k], key=lambda x: G[x][k])
        G[i][k], G[j][k] = G[j][k], G[i][k]
    cur = _cost(G, nudges)
    iters = iters or min(12000, 300 * n)
    T = 0.02
    for _ in range(iters):
        k = rng.choice(cols)
        i, j = rng.sample(free_cells[k], 2)
        G[i][k], G[j][k] = G[j][k], G[i][k]
        new = _cost(G, nudges)
        if new <= cur or rng.random() < math.exp((cur - new) / T):
            cur = new
        else:
            G[i][k], G[j][k] = G[j][k], G[i][k]
        T *= 0.9995
    return G


def code(i):
    """Card codes A1, A2, A3, A4, B1… (four to a letter, like commercial packs)."""
    return f"{chr(65 + i // 4)}{i % 4 + 1}"

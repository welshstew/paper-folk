"""Pairs: the turn-two-cards-over matching game, with family photos.

(Called "Pairs", not "Memory": that is a Ravensburger trademark in some countries.)

Three kinds of pair:

- then-now:    the person's earliest photo (as a child if there is one) and their latest
- two-photos:  two different photos of the person
- name-face:   a photo and a card with their name in big letters
"""

from __future__ import annotations

from html import escape

from .render import SAFE_MM, _box, _photo
from .sizes import CardSize

KINDS = {
    "then-now": ("Then and now", "Match the earliest photo of each person with the latest."),
    "two-photos": ("Two photos", "Two different photos of each person. Easiest for small children."),
    "name-face": ("Name and face", "A photo and a name card. Good for learning who's who."),
}
MIN_PAIRS, MAX_PAIRS = 6, 30
SIZES = ("square", "poker")

RULES = [
    "Shuffle the cards and lay them face down in a grid.",
    "Take turns to turn two cards over.",
    "If they match, keep them and have another go.",
    "If not, turn them back over. The next player goes.",
    "When every pair is found, the most pairs wins.",
]
VARIANTS = [
    "Say the person's name to keep a pair.",
    "Little players: take some pairs out first.",
]


def pairs_css(size: CardSize, colour="#1f3a5f"):
    """Extra CSS for Pairs faces (on top of render.card_css)."""
    return f"""
.card.pair .tag{{position:absolute;background:rgba(255,253,248,.93);color:#16161d;font-weight:800;
  font-size:2.6mm;padding:.5mm 1.6mm;border-radius:2mm;box-shadow:0 0 0 .2mm rgba(0,0,0,.08)}}
.card.namecard{{background:{colour};color:#fff;display:block}}
.card.namecard .inner{{position:absolute;display:flex;flex-direction:column;align-items:center;
  justify-content:center;text-align:center;border:.5mm solid rgba(255,255,255,.7);border-radius:2mm;
  box-sizing:border-box;padding:3mm}}
.card.namecard b{{font-family:'DM Serif Display',Georgia,serif;font-weight:400;line-height:1.02;
  overflow-wrap:anywhere}}
.card.namecard small{{margin-top:2mm;font-size:2.4mm;font-weight:700;letter-spacing:.08em;
  text-transform:uppercase;opacity:.75}}
.card.pairs-rules{{background:#fffdf8}}
.card.pairs-rules .inner{{position:absolute;box-sizing:border-box;padding:.5mm 1mm;font-size:{2.45 if size.h < 70 else 2.7}mm;
  line-height:1.32}}
.card.pairs-rules h3{{margin:0 0 1mm;font-family:'DM Serif Display',Georgia,serif;font-weight:400;
  font-size:{4.2 if size.h < 70 else 5}mm;color:{colour}}}
.card.pairs-rules ol{{margin:0 0 1mm;padding-left:3.4mm}}
.card.pairs-rules p{{margin:.6mm 0 0;color:#5f5a52}}
"""


def _wrap(cls, size, bleed, inner, cid):
    W, H = size.w + 2 * bleed, size.h + 2 * bleed
    return (f"<div class='card {cls}' data-card='{escape(cid, quote=True)}' "
            f"style='width:{W:g}mm;height:{H:g}mm'>{inner}</div>")


def render_photo_card(cid, size: CardSize, photo, name=None, tag=None, bleed=0.0):
    """A photo filling the card, with the name (optional) and a small tag such as a year."""
    parts = [_photo(photo)]
    if name:
        parts.append(f"<div class='name' style='bottom:{bleed + SAFE_MM:g}mm'>{escape(name)}</div>")
    if tag:
        parts.append(f"<div class='tag' style='left:{bleed + SAFE_MM:g}mm;top:{bleed + SAFE_MM:g}mm'>"
                     f"{escape(str(tag))}</div>")
    return _wrap("face pair photo", size, bleed, "".join(parts), cid)


def name_font_mm(name, size: CardSize):
    """Big, but shrinks so long names still fit across the card."""
    longest = max((len(w) for w in name.split()), default=1)
    return round(max(5.0, min(11.0, (size.w - 12) / (0.52 * max(longest, 4)))), 2)


def render_name_card(cid, size: CardSize, name, bleed=0.0):
    """The name in big letters on the deck colour (set by pairs_css)."""
    fs = name_font_mm(name, size)
    inner = (f"<div class='inner' style='{_box(size, bleed, SAFE_MM)}'>"
             f"<b style='font-size:{fs}mm'>{escape(name)}</b><small>Who's this?</small></div>")
    return _wrap("face namecard", size, bleed, inner, cid)


def render_rules_card(size: CardSize, colour="#1f3a5f", bleed=0.0, kind="then-now"):
    match = {"then-now": "the same person, then and now",
             "two-photos": "two photos of the same person",
             "name-face": "a photo and that person's name"}[kind]
    steps = "".join(f"<li>{escape(s)}</li>" for s in RULES)
    var = "".join(f"<p>{escape(v)}</p>" for v in VARIANTS)
    inner = (f"<div class='inner' style='{_box(size, bleed, SAFE_MM)}'>"
             f"<h3>How to play Pairs</h3><ol>{steps}</ol>"
             f"<p><b>A pair</b> is {escape(match)}.</p>{var}</div>")
    return _wrap("face pairs-rules", size, bleed, inner, "RULES")

"""HTML for one playing card (face or back), sized in mm for print.

Each card is a <div class="card"> of the trim size plus `bleed` mm on every side.
The photo fills the whole card (bleed included); corner indices and names stay
inside the trim, at least 3 mm from the edge.
"""

from __future__ import annotations

from html import escape

from ..render import crop_style
from .deck import RED, parse
from .sizes import CardSize

INK_RED = "#c8102e"
INK_BLACK = "#16161d"
SAFE_MM = 3.0
FRAME_MM = 2.5  # white border round the photo on classic picture cards

# Suit symbols as SVG paths (viewBox 0 0 100 100), so they never depend on a font.
SUIT_PATHS = {
    "H": "M50 90C21 67 4 50 4 31C4 15 16 5 29 5C39 5 46 11 50 20C54 11 61 5 71 5"
         "C84 5 96 15 96 31C96 50 79 67 50 90Z",
    "D": "M50 3L87 50L50 97L13 50Z",
    "S": "M50 4C80 28 96 44 96 61C96 75 85 84 72 84C63 84 56 79 52 72C53 82 57 90 65 96"
         "L35 96C43 90 47 82 48 72C44 79 37 84 28 84C15 84 4 75 4 61C4 44 20 28 50 4Z",
    "C": "M50 6A20 20 0 1 1 49.9 6ZM27 40A20 20 0 1 1 26.9 40ZM73 40A20 20 0 1 1 72.9 40Z"
         "M41 52H59V60H41ZM47 55C46 76 42 88 34 96L66 96C58 88 54 76 53 55Z",
}
STAR = "M50 4L62 38L98 38L69 59L80 94L50 73L20 94L31 59L2 38L38 38Z"

# Standard pip positions for 2-10: (x, y) in the pip area, 0-1; pips with y > .5 are upside down.
PIPS = {
    2: [(.5, 0), (.5, 1)],
    3: [(.5, 0), (.5, .5), (.5, 1)],
    4: [(0, 0), (1, 0), (0, 1), (1, 1)],
    5: [(0, 0), (1, 0), (.5, .5), (0, 1), (1, 1)],
    6: [(0, 0), (1, 0), (0, .5), (1, .5), (0, 1), (1, 1)],
    7: [(0, 0), (1, 0), (.5, .25), (0, .5), (1, .5), (0, 1), (1, 1)],
    8: [(0, 0), (1, 0), (.5, .25), (0, .5), (1, .5), (.5, .75), (0, 1), (1, 1)],
    9: [(0, 0), (1, 0), (0, 1 / 3), (1, 1 / 3), (.5, .5), (0, 2 / 3), (1, 2 / 3), (0, 1), (1, 1)],
    10: [(0, 0), (1, 0), (.5, 1 / 6), (0, 1 / 3), (1, 1 / 3), (0, 2 / 3), (1, 2 / 3),
         (.5, 5 / 6), (0, 1), (1, 1)],
}

DEFAULT_CROP = {"x": 50.0, "y": 35.0, "zoom": 1.0}  # faces are usually in the upper half


def suit_svg(suit, cls="suit"):
    return (f"<svg class='{cls}' viewBox='0 0 100 100' aria-hidden='true'>"
            f"<path d='{SUIT_PATHS[suit]}'/></svg>")


def card_css(size: CardSize):
    """CSS for cards of one size. Units are mm, so the same CSS prints at actual size."""
    pip = round(size.w * 0.15, 2)
    return f"""
.card{{position:relative;overflow:hidden;background:#fffdf8;box-sizing:border-box;
  font-family:'Nunito Sans',system-ui,sans-serif;color:{INK_BLACK}}}
.card .art{{position:absolute;inset:0;overflow:hidden}}
.card .art img{{width:100%;height:100%;object-fit:cover;display:block}}
.card .trim{{position:absolute}}
.card.red{{color:{INK_RED}}}
.card .idx{{position:absolute;display:flex;flex-direction:column;align-items:center;
  min-width:7.4mm;padding:.9mm .8mm .8mm;border-radius:1.6mm;box-sizing:border-box}}
.card.photo .idx{{background:rgba(255,253,248,.93);box-shadow:0 0 0 .2mm rgba(0,0,0,.08)}}
.card .idx.tl{{left:{SAFE_MM}mm;top:{SAFE_MM}mm}}
.card .idx.br{{right:{SAFE_MM}mm;bottom:{SAFE_MM}mm;transform:rotate(180deg)}}
.card .idx b{{font-family:'DM Serif Display',Georgia,serif;font-weight:400;font-size:5.6mm;
  line-height:1;letter-spacing:-.05em}}
.card .idx .suit{{width:4.2mm;height:4.2mm;margin-top:.5mm;fill:currentColor}}
.card .idx .joker{{writing-mode:vertical-rl;text-orientation:upright;font-weight:800;
  font-size:2.5mm;letter-spacing:-.1em;margin-top:.6mm}}
.card .art.framed{{border-radius:1.8mm}}
.card .pips{{position:absolute}}
.card .pips .suit{{position:absolute;width:{pip}mm;height:{pip}mm;margin:-{pip / 2}mm 0 0 -{pip / 2}mm;
  fill:currentColor}}
.card .pips .suit.down{{transform:rotate(180deg)}}
.card .name{{position:absolute;left:50%;transform:translateX(-50%);max-width:{size.w - 26}mm;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;background:rgba(22,22,29,.72);
  color:#fff;font-size:2.7mm;font-weight:700;padding:.5mm 2mm;border-radius:3mm}}
.card.back{{color:#fff}}
.card.back .lattice{{position:absolute;inset:0;
  background:repeating-linear-gradient(45deg,rgba(255,255,255,.13) 0 .35mm,transparent .35mm 3.2mm),
             repeating-linear-gradient(-45deg,rgba(255,255,255,.13) 0 .35mm,transparent .35mm 3.2mm)}}
.card.back .border{{position:absolute;border:.5mm solid rgba(255,255,255,.75);border-radius:2mm}}
.card.back .title{{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  max-width:{size.w - 18}mm;text-align:center;font-family:'DM Serif Display',Georgia,serif;
  font-size:5mm;line-height:1.1;padding:3mm 4mm;border-radius:50%;
  background:var(--back);box-shadow:0 0 0 .5mm rgba(255,255,255,.75)}}
"""


def _box(size, bleed, inset=0.0):
    """Inline style placing a box inset mm inside the trim."""
    return (f"left:{bleed + inset:g}mm;top:{bleed + inset:g}mm;"
            f"width:{size.w - 2 * inset:g}mm;height:{size.h - 2 * inset:g}mm")


def _photo(photo, box=""):
    """photo: None, a src, or (src, {"x","y","zoom"}). box: inline style to inset it
    (classic cards keep a white border round the photo); the default fills the card."""
    if not photo:
        return ""
    src, crop = (photo, None) if isinstance(photo, str) else photo
    c = {**DEFAULT_CROP, **(crop or {})}
    cls, style = ("art framed", f" style='{box}'") if box else ("art", "")
    return (f"<div class='{cls}'{style}><img src='{escape(src, quote=True)}' alt='' "
            f"style='{crop_style(c['x'], c['y'], c['zoom'])}'></div>")


def _index(rank, suit, pos):
    if rank == "JOKER":
        inner = f"<svg class='suit' viewBox='0 0 100 100'><path d='{STAR}'/></svg>" \
                "<span class='joker'>JOKER</span>"
    else:
        inner = f"<b>{rank}</b>{suit_svg(suit)}"
    return f"<div class='idx {pos}'>{inner}</div>"


def _pips(size, rank, suit, bleed):
    n = int(rank)
    # Pip area: inside the indices, leaving room for the pips themselves.
    left, top = 15.0, 12.0
    w, h = size.w - 2 * left, size.h - 2 * top
    out = []
    for x, y in PIPS[n]:
        down = " down" if y > .5 else ""
        out.append(f"<svg class='suit{down}' viewBox='0 0 100 100' style='left:{x * w:.2f}mm;"
                   f"top:{y * h:.2f}mm'><path d='{SUIT_PATHS[suit]}'/></svg>")
    return (f"<div class='pips' style='left:{bleed + left:g}mm;top:{bleed + top:g}mm;"
            f"width:{w:g}mm;height:{h:g}mm'>{''.join(out)}</div>")


def render_face(cid, size: CardSize, face_style="photo", photo=None, name=None, bleed=0.0):
    """One card face. photo is used only on cards that show one (see deck.has_photo).

    name, if given, is shown in a small label at the bottom of photo cards.
    """
    rank, suit = parse(cid)
    with_photo = face_style == "photo" or rank in ("A", "J", "Q", "K", "JOKER")
    colour = "red" if (suit in RED or (rank == "JOKER" and cid.endswith("2"))) else "black"
    cls = f"card face {colour} {'photo' if with_photo else 'pips-card'}"
    W, H = size.w + 2 * bleed, size.h + 2 * bleed
    parts = [f"<div class='{cls}' data-card='{cid}' style='width:{W:g}mm;height:{H:g}mm'>"]
    if with_photo:
        box = _box(size, bleed, FRAME_MM) + ";right:auto;bottom:auto" \
            if face_style == "classic" else ""
        parts.append(_photo(photo, box))
        if name:
            parts.append(f"<div class='name' style='bottom:{bleed + SAFE_MM + .4:g}mm'>"
                         f"{escape(name)}</div>")
    else:
        parts.append(_pips(size, rank, suit, bleed))
    parts.append(f"<div class='trim' style='{_box(size, bleed)}'>"
                 f"{_index(rank, suit, 'tl')}{_index(rank, suit, 'br')}</div>")
    parts.append("</div>")
    return "".join(parts)


def render_back(size: CardSize, style="pattern", colour="#1f3a5f", title="", photo=None,
                bleed=0.0):
    """The card back. "pattern": a lattice in the colour, with the deck title in the middle.
    "photo": one photo on every back. Both look the same either way up."""
    W, H = size.w + 2 * bleed, size.h + 2 * bleed
    colour = colour if _is_colour(colour) else "#1f3a5f"
    parts = [f"<div class='card back' data-card='BACK' style='width:{W:g}mm;height:{H:g}mm;"
             f"background:{colour};--back:{colour}'>"]
    if style == "photo" and photo:
        parts.append(_photo(photo))
    else:
        parts.append("<div class='lattice'></div>")
    parts.append(f"<div class='border' style='{_box(size, bleed, SAFE_MM)}'></div>")
    if title and style != "photo":
        parts.append(f"<div class='title'>{escape(title)}</div>")
    parts.append("</div>")
    return "".join(parts)


def _is_colour(v):
    import re
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", v or ""))

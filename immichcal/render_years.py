"""HTML for "Through the years": one person, a photo for each year of age, as a poster.

Everything is laid out in mm so the same HTML prints at actual size at any paper size.
The grid and the page's orientation are chosen to give the biggest square tiles.
"""

from __future__ import annotations

import html
import math

from .render import FONT_IMPORT, photo_img

PAPERS = {  # key: (label, short side, long side) in mm
    "a4": ("A4", 210.0, 297.0),
    "a3": ("A3", 297.0, 420.0),
    "a2": ("A2", 420.0, 594.0),
    "a1": ("A1", 594.0, 841.0),
    "50x70": ("50 × 70 cm", 500.0, 700.0),
}
HOME_PAPERS = ("a4", "a3")
BLEED_MM = 3.0
QUIET_MM = 3.0  # printers ask for nothing important within 3 mm of the trim
LABELS = ("age", "year", "both")
PAPER_COLOURS = {"white": "#ffffff", "cream": "#f7f1e6", "stone": "#e9e4dc", "ink": "#1f2a33",
                 "sea": "#0f5f66", "rose": "#7a2f4a"}


def _dark(hex_colour):
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return (0.299 * r + 0.587 * g + 0.114 * b) < 140


def page_box(paper, short, long_, n):
    """(width, height, margin, header, footer, gap, cols, rows, tile) in mm, choosing the
    orientation and grid with the biggest square tiles."""
    k = short / 210.0
    margin = 12 * k + QUIET_MM
    header, footer, gap = 30 * k, 12 * k, 2.4 * k
    best = None
    for w, h in ((short, long_), (long_, short)):
        aw, ah = w - 2 * margin, h - 2 * margin - header - footer
        for cols in range(1, max(n, 1) + 1):
            rows = math.ceil(max(n, 1) / cols)
            tile = min((aw - gap * (cols - 1)) / cols, (ah - gap * (rows - 1)) / rows)
            score = (round(tile, 2), -(cols * rows - n), w < h)  # bigger, fewer gaps, portrait
            if best is None or score > best[0]:
                best = (score, (w, h, margin, header, footer, gap, cols, rows, tile))
    return best[1]


def label_text(age, year, labels):
    if labels == "year":
        return str(year)
    if labels == "both":
        return f"{age} · {year}"
    return str(age)


def render_years(title, subtitle, footer, tiles, paper="a3", colour="#ffffff", labels="both",
                 bleed=0.0, font_css=None):
    """tiles: [{"age", "year", "photo": src | (src, css) | None}] in age order.
    A tile without a photo shows its label quietly; leave such tiles out to skip them."""
    if paper not in PAPERS:
        raise ValueError(f"Paper must be one of: {', '.join(PAPERS)}")
    _label, short, long_ = PAPERS[paper]
    n = len(tiles)
    w, h, margin, header, foot_h, gap, cols, rows, tile = page_box(paper, short, long_, n)
    k = short / 210.0
    ink = "#f5f1ea" if _dark(colour) else "#1d1d1f"
    soft = "rgba(255,255,255,.12)" if _dark(colour) else "rgba(0,0,0,.06)"
    grid_w = cols * tile + (cols - 1) * gap
    grid_h = rows * tile + (rows - 1) * gap
    left = bleed + (w - grid_w) / 2
    top = bleed + margin + header + (h - 2 * margin - header - foot_h - grid_h) / 2
    W, H = w + 2 * bleed, h + 2 * bleed
    lab = max(2.2, min(tile * 0.11, 9.0))
    css = f"""
@page {{ size: {W:g}mm {H:g}mm; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; background: #e9e6e1; }}
body {{ font-family: 'Nunito Sans', 'Segoe UI', Helvetica, Arial, sans-serif;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.poster {{ position: relative; width: {W:g}mm; height: {H:g}mm; margin: 12px auto; background: {colour};
          color: {ink}; overflow: hidden; box-shadow: 0 6px 30px rgba(0,0,0,.18); }}
@media print {{ html, body {{ background: {colour}; }} .poster {{ margin: 0; box-shadow: none; }} }}
.poster h1 {{ position: absolute; left: 0; right: 0; top: {bleed + margin:.2f}mm; margin: 0; text-align: center;
             font-family: 'DM Serif Display', Georgia, serif; font-weight: 400; font-size: {16 * k:.2f}mm;
             line-height: 1; }}
.poster .sub {{ position: absolute; left: 0; right: 0; top: {bleed + margin + 18 * k:.2f}mm; text-align: center;
               font-size: {4.2 * k:.2f}mm; font-weight: 700; letter-spacing: .14em; text-transform: uppercase;
               opacity: .7; }}
.poster .foot {{ position: absolute; left: 0; right: 0; bottom: {bleed + margin:.2f}mm; text-align: center;
                font-family: 'DM Serif Display', Georgia, serif; font-size: {6 * k:.2f}mm; opacity: .8; }}
.tile {{ position: absolute; width: {tile:.3f}mm; height: {tile:.3f}mm; overflow: hidden;
        border-radius: {min(2.5 * k, tile * .06):.2f}mm; background: {soft}; }}
.tile img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.tile .lab {{ position: absolute; left: {lab * .35:.2f}mm; bottom: {lab * .35:.2f}mm; padding: {lab * .12:.2f}mm {lab * .4:.2f}mm;
             border-radius: {lab * .5:.2f}mm; background: rgba(255,253,248,.92); color: #1d1d1f;
             font-weight: 800; font-size: {lab * .62:.2f}mm; line-height: 1.2; white-space: nowrap; }}
.tile.none {{ display: flex; align-items: center; justify-content: center; }}
.tile.none .lab {{ position: static; background: none; color: {ink}; opacity: .35;
                  font-family: 'DM Serif Display', Georgia, serif; font-weight: 400;
                  font-size: {tile * {"age": .34, "year": .22}.get(labels, .15):.2f}mm; }}
"""
    esc = html.escape
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           f"<title>{esc(title)}</title><style>\n{font_css if font_css is not None else FONT_IMPORT}{css}</style>",
           f"</head><body><section class='poster' data-cols='{cols}' data-rows='{rows}'>",
           f"<h1>{esc(title)}</h1>"]
    if subtitle:
        out.append(f"<div class='sub'>{esc(subtitle)}</div>")
    for i, t in enumerate(tiles):
        x = left + (i % cols) * (tile + gap)
        y = top + (i // cols) * (tile + gap)
        text = esc(label_text(t["age"], t["year"], labels))
        pos = f"left:{x:.3f}mm;top:{y:.3f}mm"
        if t.get("photo"):
            out.append(f"<div class='tile' data-age='{t['age']}' style='{pos}'>{photo_img(t['photo'])}"
                       f"<span class='lab'>{text}</span></div>")
        else:
            out.append(f"<div class='tile none' data-age='{t['age']}' style='{pos}'><span class='lab'>{text}</span></div>")
    if footer:
        out.append(f"<div class='foot'>{esc(footer)}</div>")
    out.append("</section></body></html>")
    return "".join(out)

"""Card pages: sheets for home printing, and one card per page for printers.

Home printing lays the cards out at actual size on A4 or US Letter, with crop marks
in the margins. Three modes:

duplex  each fronts page is followed by its backs page. The backs are in mirrored
        columns, for a printer that flips on the long edge. An optional first pair
        of pages is an alignment test, and the backs can be moved by a few mm.
fronts  fronts only (for one-sided cards, or to print the backs separately).
fold    front and back on the same side of the sheet, either side of a fold line.
        Fold the sheet, glue it, then cut out the cards. No duplex printer needed.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from .sizes import CardSize, paper

MIN_MARGIN = 6.0   # mm kept clear around the cards for crop marks (and printer margins)
FOLD_GAP = 2.0     # mm between the fold line and the nearest card edge
MARK_LEN = 4.0     # crop mark length, mm
MARK_GAP = 1.5     # gap between a crop mark and the card edge, mm
MODES = ("duplex", "fronts", "fold")


@dataclass
class Slot:
    x: float
    y: float
    rotate: bool = False  # 180°: backs in the top/bottom fold layout


@dataclass
class Layout:
    pw: float
    ph: float
    fronts: list   # [Slot] in card order
    backs: list    # [Slot] matching fronts (same sheet for fold, next sheet for duplex)
    fold: str | None = None  # "v" (fold line x = pw/2) or "h" (y = ph/2)

    @property
    def per_page(self):
        return len(self.fronts)


def grid_layout(size: CardSize, paper_key="a4"):
    """Portrait sheet, cards butted together in a centred grid; backs mirror the columns."""
    _name, pw, ph = paper(paper_key)
    cols = int((pw - 2 * MIN_MARGIN) // size.w)
    rows = int((ph - 2 * MIN_MARGIN) // size.h)
    if cols < 1 or rows < 1:
        raise ValueError("These cards don't fit on this paper")
    x0, y0 = (pw - cols * size.w) / 2, (ph - rows * size.h) / 2
    fronts, backs = [], []
    for r in range(rows):
        for c in range(cols):
            fronts.append(Slot(x0 + c * size.w, y0 + r * size.h))
            backs.append(Slot(x0 + (cols - 1 - c) * size.w, y0 + r * size.h))
    return Layout(pw, ph, fronts, backs)


def fold_layout(size: CardSize, paper_key="a4"):
    """Fronts and backs either side of a fold, whichever way fits more cards.

    Folding on a vertical line (landscape sheet) keeps the backs upright in mirrored
    columns. Folding on a horizontal line (portrait sheet) needs the backs turned 180°.
    """
    _name, short, long_ = paper(paper_key)
    # Vertical fold on a landscape sheet.
    v_cols = int((long_ / 2 - FOLD_GAP - MIN_MARGIN) // size.w)
    v_rows = int((short - 2 * MIN_MARGIN) // size.h)
    # Horizontal fold on a portrait sheet.
    h_rows = int((long_ / 2 - FOLD_GAP - MIN_MARGIN) // size.h)
    h_cols = int((short - 2 * MIN_MARGIN) // size.w)
    if max(v_cols * v_rows, h_cols * h_rows) < 1:
        raise ValueError("These cards are too big to fold on this paper")
    fronts, backs = [], []
    if v_cols * v_rows >= h_cols * h_rows:
        pw, ph, mid = long_, short, long_ / 2
        y0 = (ph - v_rows * size.h) / 2
        for r in range(v_rows):
            for c in reversed(range(v_cols)):  # c = 0 is next to the fold; fill left to right
                y = y0 + r * size.h
                fronts.append(Slot(mid - FOLD_GAP - (c + 1) * size.w, y))
                backs.append(Slot(mid + FOLD_GAP + c * size.w, y))
        return Layout(pw, ph, fronts, backs, fold="v")
    pw, ph, mid = short, long_, long_ / 2
    x0 = (pw - h_cols * size.w) / 2
    for r in range(h_rows):  # r = 0 is next to the fold
        for c in range(h_cols):
            x = x0 + c * size.w
            fronts.append(Slot(x, mid - FOLD_GAP - (r + 1) * size.h))
            backs.append(Slot(x, mid + FOLD_GAP + r * size.h, rotate=True))
    return Layout(pw, ph, fronts, backs, fold="h")


def layout_for(size, paper_key, mode):
    if mode not in MODES:
        raise ValueError(f"Mode must be one of: {', '.join(MODES)}")
    return fold_layout(size, paper_key) if mode == "fold" else grid_layout(size, paper_key)


# --------------------------------------------------------------------------- html
def _page_css(pw, ph):
    return f"""
@page{{size:{pw:g}mm {ph:g}mm;margin:0}}
html,body{{margin:0;padding:0}}
*{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.sheet{{position:relative;width:{pw:g}mm;height:{ph:g}mm;overflow:hidden;background:#fff;
  break-after:page;page-break-after:always}}
.sheet:last-child{{break-after:auto;page-break-after:auto}}
.slot{{position:absolute;overflow:hidden}}
.slot.rot{{transform:rotate(180deg)}}
.mark{{position:absolute;background:#555}}
.fold{{position:absolute;border:0 dashed #999}}
.note{{position:absolute;left:0;right:0;text-align:center;font:2.4mm 'Nunito Sans',sans-serif;
  color:#666}}
.note i{{display:inline-block;width:50mm;height:1.2mm;background:#333;vertical-align:middle;
  margin-left:2mm}}
.test h1{{font:7mm 'DM Serif Display',Georgia,serif;margin:0 0 3mm}}
.test p{{font:3.4mm/1.45 'Nunito Sans',sans-serif;margin:0 0 2.5mm}}
.cross{{position:absolute;width:10mm;height:10mm;margin:-5mm 0 0 -5mm}}
.cross:before,.cross:after{{content:'';position:absolute;background:#c8102e}}
.cross:before{{left:4.85mm;top:0;width:.3mm;height:10mm}}
.cross:after{{top:4.85mm;left:0;height:.3mm;width:10mm}}
@media screen{{body{{background:#e9e6df}}.sheet{{margin:8mm auto;box-shadow:0 1mm 4mm rgba(0,0,0,.2)}}}}
"""


def _crop_marks(slots, size):
    """Marks in the margins, in line with every card edge."""
    if not slots:
        return ""
    xs = sorted({round(s.x, 3) for s in slots} | {round(s.x + size.w, 3) for s in slots})
    ys = sorted({round(s.y, 3) for s in slots} | {round(s.y + size.h, 3) for s in slots})
    left, right, top, bottom = xs[0], xs[-1], ys[0], ys[-1]
    t = 0.2  # line thickness, mm
    out = []
    for x in xs:
        for y in (top - MARK_GAP - MARK_LEN, bottom + MARK_GAP):
            out.append(f"<div class='mark' style='left:{x - t / 2:.3f}mm;top:{y:.3f}mm;"
                       f"width:{t}mm;height:{MARK_LEN}mm'></div>")
    for y in ys:
        for x in (left - MARK_GAP - MARK_LEN, right + MARK_GAP):
            out.append(f"<div class='mark' style='left:{x:.3f}mm;top:{y - t / 2:.3f}mm;"
                       f"width:{MARK_LEN}mm;height:{t}mm'></div>")
    return "".join(out)


def _slot(slot, size, html, dx=0.0, dy=0.0):
    rot = " rot" if slot.rotate else ""
    return (f"<div class='slot{rot}' style='left:{slot.x + dx:.3f}mm;top:{slot.y + dy:.3f}mm;"
            f"width:{size.w:g}mm;height:{size.h:g}mm'>{html}</div>")


def _check_bar(lay, slots, size):
    """'Print at 100%' with a 50 mm bar, in the bottom margin if there is room."""
    bottom = max(s.y for s in slots) + size.h
    room = lay.ph - bottom - MARK_GAP - MARK_LEN
    if room < 5:
        return ""
    top = bottom + MARK_GAP + MARK_LEN + (room - 3) / 2
    # On a sheet folded down the middle, keep the note on the fronts half.
    width = f"right:auto;width:{lay.pw / 2:g}mm;" if lay.fold == "v" else ""
    return (f"<div class='note' style='top:{top:.2f}mm;{width}'>Print at 100% (Actual size), not "
            "“Fit to page”. This bar should measure 50 mm:<i></i></div>")


def _fold_line(lay):
    if lay.fold == "v":
        return (f"<div class='fold' style='left:{lay.pw / 2:g}mm;top:0;height:{lay.ph:g}mm;"
                "border-left-width:.25mm'></div>")
    if lay.fold == "h":
        return (f"<div class='fold' style='top:{lay.ph / 2:g}mm;left:0;width:{lay.pw:g}mm;"
                "border-top-width:.25mm'></div>")
    return ""


def _test_pages(lay, size, dx, dy):
    centres = [(s.x + size.w / 2, s.y + size.h / 2) for s in lay.fronts]
    backs = [(s.x + size.w / 2 + dx, s.y + size.h / 2 + dy) for s in lay.backs]
    # Put the instructions between the first and second rows of crosses.
    ys = sorted({y for _x, y in centres})
    top = (ys[0] + ys[1]) / 2 - 25 if len(ys) > 1 else ys[0] + 15
    text = ("<div class='test' style='position:absolute;left:15mm;right:15mm;"
            f"top:{top:.1f}mm'>"
            "<h1>Alignment test</h1>"
            "<p>Print this page and the next one on one sheet, double-sided, with "
            "<b>flip on long edge</b> and the scale at <b>100% / Actual size</b>.</p>"
            "<p>Hold the sheet up to a light. The red crosses on both sides should sit on top "
            "of each other. If the back crosses are out, measure by how much and set "
            "<b>Move backs</b> in the print options, then print this test again.</p>"
            "<p style='margin-top:4mm'>This bar should measure 50 mm: "
            "<i style='display:inline-block;width:50mm;height:1.2mm;background:#333;"
            "vertical-align:middle'></i></p></div>")
    front = "".join(f"<div class='cross' style='left:{x:.2f}mm;top:{y:.2f}mm'></div>"
                    for x, y in centres)
    back = "".join(f"<div class='cross' style='left:{x:.2f}mm;top:{y:.2f}mm'></div>"
                   for x, y in backs)
    return f"<div class='sheet'>{text}{front}</div><div class='sheet'>{back}</div>"


def home_print_html(faces, back, size: CardSize, paper_key="a4", mode="duplex",
                    offset=(0.0, 0.0), test_page=True, card_css="", font_css="", title="Cards"):
    """All the sheets as one HTML document.

    faces: card face HTML (rendered with bleed=0), in order.
    back:  the back HTML, the same for every card (None for fronts only).
    """
    lay = layout_for(size, paper_key, mode)
    dx, dy = (float(offset[0]), float(offset[1])) if offset else (0.0, 0.0)
    if abs(dx) > 10 or abs(dy) > 10:
        raise ValueError("Move backs by 10 mm or less")
    sheets = []
    if mode == "duplex" and test_page and back:
        sheets.append(_test_pages(lay, size, dx, dy))
    n = lay.per_page
    for start in range(0, len(faces), n):
        chunk = faces[start:start + n]
        slots = lay.fronts[:len(chunk)]
        body = [_slot(s, size, h) for s, h in zip(slots, chunk)]
        if mode == "fold" and back:
            bslots = lay.backs[:len(chunk)]
            body += [_slot(s, size, back) for s in bslots]
            body.append(_fold_line(lay))
            slots = slots + bslots
        body.append(_crop_marks(slots, size))
        body.append(_check_bar(lay, slots, size))
        sheets.append(f"<div class='sheet'>{''.join(body)}</div>")
        if mode == "duplex" and back:
            bslots = lay.backs[:len(chunk)]
            sheets.append("<div class='sheet'>" +
                          "".join(_slot(s, size, back, dx, dy) for s in bslots) + "</div>")
    return _doc(title, _page_css(lay.pw, lay.ph) + card_css, font_css, "".join(sheets))


def printer_html(cards, size: CardSize, bleed, card_css="", font_css="", title="Cards"):
    """One card per page, at trim size plus bleed. cards: HTML rendered with that bleed,
    already in the printer's order (e.g. front 1, back 1, front 2, back 2…)."""
    pw, ph = size.w + 2 * bleed, size.h + 2 * bleed
    pages = "".join(f"<div class='sheet'>{c}</div>" for c in cards)
    return _doc(title, _page_css(pw, ph) + card_css, font_css, pages)


def _doc(title, css, font_css, body):
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>{escape(title)}</title><style>{font_css or ''}{css}</style></head>"
            f"<body>{body}</body></html>")


def sheet_count(n_cards, size, paper_key, mode, test_page=True):
    lay = layout_for(size, paper_key, mode)
    pages = -(-n_cards // lay.per_page)
    if mode == "duplex":
        return pages * 2 + (2 if test_page else 0)
    return pages

"""HTML for birthday cards printed at home.

A card has four panels: front, back, inside left and inside right. Each size has its own
sheet layout (all in mm, so it prints at actual size):

| size | card (folded)    | sheet            | how                                              |
|------|------------------|------------------|--------------------------------------------------|
| a5   | 148 x 210 mm     | A4 landscape     | double-sided: outside, then inside; short-edge flip |
| a6   | 105 x 148 mm     | A4 portrait, 2   | double-sided, two cards a sheet; long-edge flip   |
| a6q  | 105 x 148 mm     | A4 portrait      | one side only, folded twice (quarter-fold)        |
| 5x7  | 5 x 7 in         | US Letter landscape | double-sided; short-edge flip                  |

Every panel keeps a plain margin, so printers that can't print to the edge of the paper
don't cut into the design.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from .dates import ordinal
from .render import FONT_IMPORT, photo_img


@dataclass(frozen=True)
class CardLayout:
    key: str
    label: str
    pw: float  # panel width, mm
    ph: float  # panel height
    sheet_w: float
    sheet_h: float
    envelope: str
    flip: str  # how to print double-sided ("" for single-sided)
    per_sheet: int = 1


LAYOUTS = {
    "a5": CardLayout("a5", "A5 folded (148 × 210 mm)", 148.0, 210.0, 297.0, 210.0, "C5",
                     "double-sided, flip on the short edge"),
    "a6": CardLayout("a6", "A6 folded (105 × 148 mm), two per sheet", 105.0, 148.0, 210.0, 297.0, "C6",
                     "double-sided, flip on the long edge", 2),
    "a6q": CardLayout("a6q", "A6 quarter-fold (one side only)", 105.0, 148.5, 210.0, 297.0, "C6", ""),
    "5x7": CardLayout("5x7", "5 × 7 in folded (US Letter)", 127.0, 177.8, 279.4, 215.9, "A7",
                      "double-sided, flip on the short edge"),
}
DESIGNS = {
    "age": "Age: a big number over a collage",
    "then-now": "Then and now: their earliest photo beside a recent one",
    "strip": "Through the years: a photo from each stage of life",
    "photo": "One photo",
}
PHOTOS_FOR = {"age": 4, "then-now": 2, "strip": 6, "photo": 1}
MARGIN = 7.0  # plain border inside each panel, mm


def default_message(name, age):
    first = (name or "").split()[0] if name else ""
    if age:
        return f"Happy {ordinal(age)} birthday, {first}!" if first else f"Happy {ordinal(age)} birthday!"
    return f"Happy birthday, {first}!" if first else "Happy birthday!"


def _photo(p):
    return f"<div class='ph'>{photo_img(p)}</div>" if p else "<div class='ph empty'></div>"


def front_html(design, name, age, photos, labels=(), colour="#c2386b"):
    """The front panel's inner HTML. photos: [src | (src, css) | None]; labels match photos."""
    esc = html.escape
    first = esc((name or "").split()[0]) if name else ""
    labs = list(labels) + [""] * (len(photos) - len(labels))
    if design == "age":
        n = len([p for p in photos if p]) or 1
        grid = "".join(_photo(p) for p in photos[:4] if p) or _photo(None)
        num = f"<div class='bignum'>{age}</div>" if age else "<div class='bignum word'>Happy birthday</div>"
        return f"<div class='collage n{min(n, 4)}'>{grid}</div>{num}"
    if design == "then-now":
        cells = "".join(f"<figure>{_photo(p)}<figcaption>{esc(str(lab))}</figcaption></figure>"
                        for p, lab in zip(photos[:2], labs[:2]))
        return (f"<div class='tn'>{cells}</div><div class='cap'><small>Then &amp; now</small>"
                f"{('Happy ' + ordinal(age) + ' birthday') if age else 'Happy birthday'}{', ' + first if first else ''}</div>")
    if design == "strip":
        cells = "".join(f"<figure>{_photo(p)}<figcaption>{esc(str(lab))}</figcaption></figure>"
                        for p, lab in zip(photos[:6], labs[:6]))
        head = f"<div class='stripnum'>{age}</div>" if age else ""
        return f"{head}<div class='strip'>{cells}</div><div class='cap'>Through the years{', ' + first if first else ''}</div>"
    p = photos[0] if photos else None
    return (f"<div class='single'>{_photo(p)}</div><div class='cap'>"
            f"{('Happy ' + ordinal(age) + ' birthday') if age else 'Happy birthday'}{', ' + first if first else ''}</div>")


def inside_html(message, photo=None):
    """(inside left, inside right) inner HTML."""
    left = f"<div class='single'>{_photo(photo)}</div>" if photo else ""
    lines = "<br>".join(html.escape(line) for line in (message or "").splitlines())
    right = f"<div class='msg'>{lines}</div>" if lines else ""
    return left, right


def back_html(credit=False):
    return "<div class='credit'>Made with Paper Folk</div>" if credit else ""


def card_css(lay: CardLayout, colour):
    k = lay.pw / 148.0
    return f"""
.panel {{ position: absolute; width: {lay.pw}mm; height: {lay.ph}mm; overflow: hidden; background: #fffdf8;
         --c: {colour}; color: #1d1d1f; }}
.panel.flip {{ transform: rotate(180deg); }}
.panel .in {{ position: absolute; inset: {MARGIN}mm; display: flex; flex-direction: column; gap: {2.5 * k:.2f}mm; }}
.ph {{ position: relative; overflow: hidden; border-radius: {1.6 * k:.2f}mm; background: #ece7df; flex: 1; min-height: 0; }}
.ph img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.collage {{ flex: 1; display: grid; gap: {1.6 * k:.2f}mm; min-height: 0; }}
.collage.n1 {{ grid-template: 1fr / 1fr; }}
.collage.n2 {{ grid-template: 1fr 1fr / 1fr; }}
.collage.n3 {{ grid-template: 1fr 1fr / 1fr 1fr; }} .collage.n3 .ph:first-child {{ grid-column: 1 / 3; }}
.collage.n4 {{ grid-template: 1fr 1fr / 1fr 1fr; }}
.bignum {{ position: absolute; left: 50%; bottom: {6 * k:.2f}mm; transform: translateX(-50%);
          min-width: {46 * k:.2f}mm; height: {46 * k:.2f}mm; padding: 0 {5 * k:.2f}mm; border-radius: {23 * k:.2f}mm;
          display: flex; align-items: center; justify-content: center; background: var(--c); color: #fff;
          font-family: 'DM Serif Display', Georgia, serif; font-size: {30 * k:.2f}mm; line-height: 1;
          box-shadow: 0 0 0 {1.4 * k:.2f}mm #fffdf8; }}
.bignum.word {{ font-size: {8.5 * k:.2f}mm; height: {18 * k:.2f}mm; }}
.tn {{ flex: 1; display: grid; grid-template-rows: 1fr 1fr; gap: {2.5 * k:.2f}mm; min-height: 0; }}
figure {{ margin: 0; position: relative; display: flex; min-height: 0; }}
figure figcaption {{ position: absolute; left: {2 * k:.2f}mm; bottom: {2 * k:.2f}mm; background: rgba(255,253,248,.93);
                    padding: {.5 * k:.2f}mm {2 * k:.2f}mm; border-radius: {2 * k:.2f}mm; font-weight: 800;
                    font-size: {3.4 * k:.2f}mm; }}
figure figcaption:empty {{ display: none; }}
.strip {{ flex: 1; display: grid; grid-template: repeat(3, 1fr) / 1fr 1fr; gap: {1.6 * k:.2f}mm; min-height: 0; }}
.stripnum {{ font-family: 'DM Serif Display', Georgia, serif; color: var(--c); font-size: {20 * k:.2f}mm;
            line-height: .9; text-align: center; }}
.single {{ flex: 1; display: flex; min-height: 0; }}
.cap {{ text-align: center; font-family: 'DM Serif Display', Georgia, serif; font-size: {8 * k:.2f}mm; line-height: 1.1;
       color: var(--c); }}
.cap small {{ display: block; font-family: 'Nunito Sans', sans-serif; font-size: {3 * k:.2f}mm; font-weight: 800;
             letter-spacing: .14em; text-transform: uppercase; color: #8a847b; margin-bottom: {1 * k:.2f}mm; }}
.msg {{ margin: auto 0; text-align: center; font-family: 'DM Serif Display', Georgia, serif; font-size: {11 * k:.2f}mm;
       line-height: 1.2; color: var(--c); overflow-wrap: anywhere; }}
.credit {{ margin-top: auto; text-align: center; font-size: {2.6 * k:.2f}mm; color: #a09a90; letter-spacing: .04em; }}
.mark {{ position: absolute; background: #9a958d; }}
"""


def _panel(inner, x, y, flip=False, side=""):
    cls = "panel flip" if flip else "panel"
    return f"<div class='{cls}' data-side='{side}' style='left:{x:.3f}mm;top:{y:.3f}mm'><div class='in'>{inner}</div></div>"


def _marks(x0, y0, w, h, fold, sheet_w, sheet_h):
    """Crop marks at the card's corners and fold ticks, where the paper has room for them."""
    out, L, G = [], 4.0, 1.0
    if x0 >= L + G and y0 >= L + G:
        for x in (x0, x0 + w):
            for y in (y0, y0 + h):
                hx = x - G - L if x == x0 else x + G
                vy = y - G - L if y == y0 else y + G
                out.append(f"<div class='mark' style='left:{hx:.2f}mm;top:{y - .1:.2f}mm;width:{L}mm;height:.2mm'></div>")
                out.append(f"<div class='mark' style='left:{x - .1:.2f}mm;top:{vy:.2f}mm;width:.2mm;height:{L}mm'></div>")
    if fold == "v" and y0 >= L + G:
        fx = x0 + w / 2
        for y in (y0 - G - L, y0 + h + G):
            out.append(f"<div class='mark' style='left:{fx - .1:.2f}mm;top:{y:.2f}mm;width:.2mm;height:{L}mm'></div>")
    return "".join(out)


def card_sheets(size, panels, colour="#c2386b", copies=1, offset=(0.0, 0.0)):
    """The pages for one card. panels: {"front", "back", "inside_left", "inside_right"} inner HTML.
    Returns [page html] (each page a <section class='sheet'>)."""
    lay = LAYOUTS[size]
    dx, dy = offset
    W, H, pw, ph = lay.sheet_w, lay.sheet_h, lay.pw, lay.ph
    f, b, il, ir = (panels.get(k, "") for k in ("front", "back", "inside_left", "inside_right"))
    pages = []
    if size == "a6q":
        x0, y0 = (W - 2 * pw) / 2, (H - 2 * ph) / 2
        body = (_panel(ir, x0, y0, True, "inside-right") + _panel(il, x0 + pw, y0, True, "inside-left")
                + _panel(b, x0, y0 + ph, False, "back") + _panel(f, x0 + pw, y0 + ph, False, "front"))
        pages.append(body)
        return pages
    if size == "a6":
        x0 = (W - 2 * pw) / 2
        gap = (H - 2 * ph) / 3
        ys = [gap, 2 * gap + ph]
        n = max(1, min(copies, 2))
        out = "".join(_panel(b, x0, y, False, "back") + _panel(f, x0 + pw, y, False, "front") for y in ys[:n])
        # Flipped on the long edge, so the inside of each card sits mirrored across the sheet.
        ins = "".join(_panel(il, x0 + dx, y + dy, False, "inside-left") + _panel(ir, x0 + pw + dx, y + dy, False, "inside-right")
                      for y in ys[:n])
        return [out, ins]
    x0, y0 = (W - 2 * pw) / 2, (H - ph) / 2
    marks = _marks(x0, y0, 2 * pw, ph, "v", W, H)
    out = _panel(b, x0, y0, False, "back") + _panel(f, x0 + pw, y0, False, "front") + marks
    ins = _panel(il, x0 + dx, y0 + dy, False, "inside-left") + _panel(ir, x0 + pw + dx, y0 + dy, False, "inside-right")
    return [out, ins]


def render_card(size, panels, colour="#c2386b", title="Birthday card", copies=1, offset=(0.0, 0.0),
                font_css=None, only=None):
    """A whole printable document. only: index of one page to show (previews)."""
    lay = LAYOUTS[size]
    pages = card_sheets(size, panels, colour, copies, offset)
    if only is not None:
        pages = [pages[only]]
    css = (f"@page {{ size: {lay.sheet_w}mm {lay.sheet_h}mm; margin: 0; }}\n"
           "* { box-sizing: border-box; }\n"
           "html, body { margin: 0; background: #e9e6e1; }\n"
           "body { font-family: 'Nunito Sans', 'Segoe UI', Helvetica, Arial, sans-serif;"
           " -webkit-print-color-adjust: exact; print-color-adjust: exact; }\n"
           f".sheet {{ position: relative; width: {lay.sheet_w}mm; height: {lay.sheet_h}mm; background: #fff;"
           " margin: 12px auto; overflow: hidden; break-after: page; box-shadow: 0 4px 18px rgba(0,0,0,.15); }\n"
           "@media print { html, body { background: #fff; } .sheet { margin: 0; box-shadow: none; } }\n"
           + card_css(lay, colour))
    body = "".join(f"<section class='sheet'>{p}</section>" for p in pages)
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title><style>\n{font_css if font_css is not None else FONT_IMPORT}{css}</style>"
            f"</head><body>{body}</body></html>")


def render_panel(size, inner, colour="#c2386b", font_css=None):
    """One panel on its own, for the editor's previews."""
    lay = LAYOUTS[size]
    css = ("* { box-sizing: border-box; } html, body { margin: 0; background: transparent; overflow: hidden; }"
           "body { font-family: 'Nunito Sans', sans-serif; }" + card_css(lay, colour))
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<style>\n{font_css if font_css is not None else FONT_IMPORT}{css}</style></head><body>"
            f"{_panel(inner, 0, 0)}</body></html>")

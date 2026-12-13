"""HTML for the perpetual birthday calendar: every birthday on its date, no weekdays, no year.

Two layouts:

- A4 pages: an optional cover, then one page per month, like the calendar: a photo
  collage, a caption, and the days 1-31 in a 7-wide grid with no weekday heading.
- A one-page poster (A3 landscape): twelve month columns, one row per day, with the
  faces and names on their days.
- A4 / A3 Double, for print services (wire-bound, landscape): a cover, then each month's
  photo page above its days page, then a back cover: the yearly calendar's printer layout
  (render_double.py) with the perpetual days.
"""

from __future__ import annotations

import html

from .dates import MONTHS, has_year, ordinal
from .render import ACCENTS, BASE_CSS, FONT_IMPORT, day_cell_birthdays, photo_img
from .render_double import _css as double_css

# Days in each month on a calendar that hangs every year: February keeps the 29th.
DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

PERPETUAL_CSS = """
.grid.perp { grid-template-rows: none; grid-auto-rows: 1fr; grid-template-columns: repeat(7, minmax(0,1fr)); }
.grid.perp .day:nth-child(7n+7) { border-right: 0; }
.grid.perp .day.blank { background: #faf9f7; }
.day .yr { position: absolute; top: 1.1mm; right: 1.3mm; font-size: 6pt; font-weight: 800; color: #a09a90; }
.head .note { font-size: 10pt; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; color: #9a958d; }
"""

POSTER_CSS = """
@page { size: 420mm 297mm; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; background: #e9e6e1; }
body { font-family: 'Nunito Sans', 'Segoe UI', Helvetica, Arial, sans-serif; color: #1d1d1f;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.poster { width: 420mm; height: 297mm; margin: 12mm auto; background: #fff; padding: 12mm 12mm 10mm;
          display: flex; flex-direction: column; box-shadow: 0 6px 30px rgba(0,0,0,.18); overflow: hidden; }
@media print { html, body { background: #fff; } .poster { margin: 0; box-shadow: none; } }
.poster h1 { font-family: 'DM Serif Display', Georgia, serif; font-weight: 400; font-size: 30pt; margin: 0 0 5mm;
             text-align: center; line-height: 1; }
.months { flex: 1; display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 2.4mm; min-height: 0; }
.mcol { display: grid; grid-template-rows: 7mm repeat(31, minmax(0, 1fr)); min-height: 0;
        border-top: 1.2mm solid var(--accent); }
.mcol h2 { margin: 0; font-family: 'DM Serif Display', Georgia, serif; font-weight: 400; font-size: 13pt;
           color: var(--accent); display: flex; align-items: center; }
.pday { display: flex; align-items: center; gap: 1mm; border-bottom: .2mm solid #ece8e2; min-height: 0;
        font-size: 6.2pt; overflow: hidden; white-space: nowrap; }
.pday .n { width: 4mm; flex: none; font-weight: 800; color: #9a958d; text-align: right; }
.pday.bd { background: color-mix(in srgb, var(--accent) 9%, #fff); }
.pday.none { visibility: hidden; }
.pday img { height: 88%; aspect-ratio: 1; border-radius: 50%; object-fit: cover; flex: none;
            border: .35mm solid var(--accent); }
.pday .who { font-weight: 800; overflow: hidden; text-overflow: ellipsis; color: #2a2926; }
.pday .who small { font-weight: 600; color: #9a958d; }
"""


def _born(p, show_years):
    return f" ({p['born'].year})" if show_years and has_year(p["born"]) else ""


def caption(people, show_years):
    """'Alice (1985) on the 14th, Bob on the 22nd' for one month's birthdays."""
    if not people:
        return ""
    esc = html.escape
    parts = [f"<b>{esc(p['name'])}</b>{esc(_born(p, show_years))} on the {ordinal(p['born'].day)}"
             for p in people]
    return "Birthdays: " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0])


def by_month(people):
    """{month: [person]} sorted by day, then name."""
    out = {m: [] for m in range(1, 13)}
    for p in sorted(people.values(), key=lambda p: (p["born"].day, p["name"].casefold(), p["id"])):
        out[p["born"].month].append(p)
    return out


def _cover(title, months, faces, show_years):
    esc = html.escape
    figs = []
    for m in range(1, 13):
        for p in months[m]:
            if p["id"] not in faces:
                continue
            figs.append(f"<figure style='--c:{ACCENTS[m - 1]}'><img src='{faces[p['id']]}' alt=''>"
                        f"<figcaption>{esc(p['name'])}<small>{p['born'].day} {MONTHS[m - 1][:3]}"
                        f"{esc(_born(p, show_years))}</small></figcaption></figure>")
    return (f"<section class='page cover' data-m='0'><h1>{esc(title)}</h1>"
            f"<div class='yr'>Birthdays</div><div class='ring'>{''.join(figs)}</div></section>")


def _collage(photos):
    n = len(photos)
    if not n:
        return "<div class='collage empty'>No photos found for this month</div>"
    cls = f"c{n}" if 1 <= n <= 6 else "cN"
    return f"<div class='collage {cls}'>" + "".join(photo_img(p) for p in photos) + "</div>"


def _days(m, people, faces, show_years):
    """The head, caption and 1-31 grid of one month (no weekdays)."""
    day_people = {}
    for p in people:
        day_people.setdefault(p["born"].day, []).append(p)
    cells = []
    for d in range(1, DAYS[m - 1] + 1):
        ppl = day_people.get(d, [])
        inner = f"<span class='n'>{d}</span>"
        if ppl:
            if show_years and len(ppl) == 1 and has_year(ppl[0]["born"]):
                inner += f"<span class='yr'>{ppl[0]['born'].year}</span>"
            inner += day_cell_birthdays(ppl, faces)
        cells.append(f"<div class='day{' bd' if ppl else ''}'>{inner}</div>")
    while len(cells) % 7:
        cells.append("<div class='day blank'></div>")
    head = f"<div class='head'><h1>{MONTHS[m - 1]}</h1><span class='note'>Birthdays</span></div>"
    return head, f"<div class='caption'>{caption(people, show_years)}</div><div class='grid perp'>{''.join(cells)}</div>"


def render_pages(title, people, faces, photos, show_years=True, cover=True, font_css=None):
    """A4 pages. people: {id: {"id", "name", "born"}}; faces: {id: src};
    photos: {month: [src or (src, css)]}."""
    css = "\n" + (font_css if font_css is not None else FONT_IMPORT) + BASE_CSS.lstrip("\n") + PERPETUAL_CSS
    esc = html.escape
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           f"<title>{esc(title)}</title><style>{css}</style></head><body>"]
    months = by_month(people)
    if cover:
        out.append(_cover(title, months, faces, show_years))
    for m in range(1, 13):
        head, days = _days(m, months[m], faces, show_years)
        out.append(f"<section class='page' data-m='{m}' style='--accent:{ACCENTS[m - 1]}'>"
                   f"{head}{_collage(photos.get(m) or [])}{days}</section>")
    out.append("</body></html>")
    return "".join(out)


def render_double(title, people, faces, photos, show_years=True, fmt="a4-double", font_css=None, bleed=0):
    """A4 / A3 Double for print services: 26 landscape pages in the order they ask for
    (front cover, photo page + days page for each month, back cover), with bleed (mm)."""
    esc = html.escape
    css = double_css(fmt, font_css, bleed) + PERPETUAL_CSS + ".days .grid.perp { grid-template-rows: none; }"
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           f"<title>{esc(title)}</title><style>{css}</style></head><body class='double {fmt}'>"]
    months = by_month(people)
    out.append(_cover(title, months, faces, show_years))
    for m in range(1, 13):
        accent = ACCENTS[m - 1]
        head, days = _days(m, months[m], faces, show_years)
        out.append(f"<section class='page photo' data-m='{m}' style='--accent:{accent}'>"
                   f"{_collage(photos.get(m) or [])}</section>")
        out.append(f"<section class='page days' data-m='{m}' style='--accent:{accent}'>{head}{days}</section>")
    out.append(f"<section class='page back' data-m='13'><div class='t'>{esc(title)}</div>"
               f"<div class='y'>Birthdays</div></section></body></html>")
    return "".join(out)


def render_poster(title, people, faces, show_years=True, font_css=None):
    """One A3 landscape page: twelve month columns, a row for each day."""
    esc = html.escape
    css = "\n" + (font_css if font_css is not None else FONT_IMPORT) + POSTER_CSS
    months = by_month(people)
    cols = []
    for m in range(1, 13):
        day_people = {}
        for p in months[m]:
            day_people.setdefault(p["born"].day, []).append(p)
        rows = [f"<h2>{MONTHS[m - 1][:3]}</h2>"]
        for d in range(1, 32):
            if d > DAYS[m - 1]:
                rows.append("<div class='pday none'></div>")
                continue
            ppl = day_people.get(d, [])
            if not ppl:
                rows.append(f"<div class='pday'><span class='n'>{d}</span></div>")
                continue
            imgs = "".join(f"<img src='{faces[p['id']]}' alt=''>" for p in ppl[:2] if p["id"] in faces)
            names = " & ".join(p["name"].split()[0] for p in ppl)
            yrs = ", ".join(str(p["born"].year) for p in ppl if has_year(p["born"])) if show_years else ""
            title_attr = esc(", ".join(p["name"] for p in ppl))
            rows.append(f"<div class='pday bd' title='{title_attr}'><span class='n'>{d}</span>{imgs}"
                        f"<span class='who'>{esc(names)}{f' <small>{yrs}</small>' if yrs else ''}</span></div>")
        cols.append(f"<div class='mcol' style='--accent:{ACCENTS[m - 1]}'>{''.join(rows)}</div>")
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>{esc(title)}</title><style>{css}</style></head><body>"
            f"<section class='poster'><h1>{esc(title)}</h1><div class='months'>{''.join(cols)}</div>"
            "</section></body></html>")


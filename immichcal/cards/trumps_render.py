"""HTML for Family Trumps cards (62 x 100 mm): faces, the title card, the rules card,
and the A4 rules leaflet. Same conventions as render.py: mm units, `bleed` mm round
the trim, text kept 3 mm inside it."""

from __future__ import annotations

from html import escape

from .render import SAFE_MM, _photo
from .sizes import CardSize
from .trumps import Category, fmt

GAME = "Family Trumps"


def trump_css(size: CardSize, colour="#1f3a5f"):
    return f"""
.card.trump{{--t:{colour};background:var(--t);color:#16161d}}
.card.trump .panel{{position:absolute;background:#fffdf8;border-radius:2.2mm;overflow:hidden}}
.card.trump .head{{position:absolute;display:flex;align-items:center;gap:1.5mm;color:#fff}}
.card.trump .head h2{{flex:1;margin:0;font-family:'DM Serif Display',Georgia,serif;font-weight:400;
  font-size:4.6mm;line-height:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.card.trump .code{{font-weight:800;font-size:2.6mm;background:#fff;color:var(--t);border-radius:1.2mm;
  padding:.5mm 1.2mm;letter-spacing:.02em}}
.card.trump .art.framed{{border-radius:1.6mm}}
.card.trump .fact{{position:absolute;font-size:2.35mm;line-height:1.25;font-style:italic;
  color:#3a3a44;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}}
.card.trump .stats{{position:absolute;display:flex;flex-direction:column}}
.card.trump .stat{{flex:1;display:flex;align-items:center;gap:1mm;padding:0 1.6mm;font-size:2.75mm;
  border-top:.2mm solid rgba(0,0,0,.08)}}
.card.trump .stat:nth-child(odd){{background:color-mix(in srgb,var(--t) 9%,transparent)}}
.card.trump .stat span{{flex:1;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.card.trump .stat b{{font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}}
.card.trump .stat i{{font-style:normal;font-size:2mm;color:var(--t);width:2.2mm;text-align:center}}
.card.trump .super{{position:absolute;left:50%;transform:translateX(-50%) rotate(-4deg);
  background:#ffcc33;color:#16161d;font-weight:900;font-size:2.8mm;padding:.6mm 2.2mm;border-radius:1mm;
  box-shadow:0 .4mm 0 rgba(0,0,0,.25);letter-spacing:.06em}}
.card.trump.title-card .panel,.card.trump.rules-card .panel{{display:flex;flex-direction:column;
  padding:3mm;box-sizing:border-box}}
.card.trump .game{{font-weight:800;font-size:2.6mm;letter-spacing:.14em;text-transform:uppercase;color:var(--t);
  text-align:center}}
.card.trump .deck-title{{font-family:'DM Serif Display',Georgia,serif;font-size:7mm;line-height:1.02;
  text-align:center;margin:1.5mm 0 2.5mm}}
.card.trump .faces{{display:grid;grid-template-columns:repeat(4,1fr);gap:1mm;margin-bottom:2.5mm}}
.card.trump .faces div{{aspect-ratio:1;border-radius:50%;overflow:hidden;background:#ddd}}
.card.trump .faces img{{width:100%;height:100%;object-fit:cover;display:block}}
.card.trump .cats{{margin:0;padding:0;list-style:none;font-size:2.5mm;line-height:1.45}}
.card.trump .cats li{{display:flex;gap:1mm}}
.card.trump .cats i{{font-style:normal;color:var(--t);width:2.6mm}}
.card.trump.rules-card h3{{margin:0 0 1.2mm;font-family:'DM Serif Display',Georgia,serif;font-weight:400;
  font-size:4.4mm;color:var(--t)}}
.card.trump.rules-card ol{{margin:0;padding-left:3.4mm;font-size:2.12mm;line-height:1.3}}
.card.trump.rules-card li{{margin-bottom:.7mm}}
.card.trump.rules-card p{{margin:.8mm 0 0;font-size:2.05mm;line-height:1.28}}
"""


def _boxes(size: CardSize, bleed):
    """Positions (left, top, width, height) in mm, including bleed, of the card's parts."""
    b, s, W, H = bleed, SAFE_MM, size.w, size.h
    head = (b + s, b + 2.2, W - 2 * s, 8.0)
    panel = (b + 2.2, b + 11.0, W - 4.4, H - 13.2)
    return head, panel


def _pos(x, y, w, h):
    return f"left:{x:g}mm;top:{y:g}mm;width:{w:g}mm;height:{h:g}mm"


def _frame(size, bleed, cls, colour):
    W, H = size.w + 2 * bleed, size.h + 2 * bleed
    return (f"<div class='card trump {cls}' style='width:{W:g}mm;height:{H:g}mm;--t:{colour}'>")


def render_trump(card, cats: list[Category], size: CardSize, photo=None, colour="#1f3a5f",
                 bleed=0.0, n_cards=30, code="", super_trump=False):
    """card: {"title", "fact", "stats": {key: value}}. photo: None, src or (src, crop)."""
    head, panel = _boxes(size, bleed)
    px, py, pw, ph = panel
    photo_h = 43.0 if card.get("fact") else 47.0
    out = [_frame(size, bleed, "face", colour)]
    out.append(f"<div class='head' style='{_pos(*head)}'><h2>{escape(card.get('title') or '')}</h2>"
               + (f"<span class='code'>{escape(code)}</span>" if code else "") + "</div>")
    out.append(f"<div class='panel' style='{_pos(*panel)}'></div>")
    out.append(_photo(photo, _pos(px + 1.6, py + 1.6, pw - 3.2, photo_h)) if photo else "")
    if super_trump:
        out.append(f"<div class='super' style='top:{py + photo_h - 2:g}mm'>SUPER TRUMP</div>")
    y = py + 1.6 + photo_h + 1.2
    if card.get("fact"):
        out.append(f"<div class='fact' style='{_pos(px + 2, y, pw - 4, 6)}'>{escape(card['fact'])}</div>")
        y += 6.4
    rows = []
    for c in cats:
        v = (card.get("stats") or {}).get(c.key)
        arrow = "<i title='lowest wins'>▼</i>" if not c.higher else "<i></i>"
        rows.append(f"<div class='stat'><span>{escape(c.name)}</span>{arrow}<b>{escape(fmt(v, c, n_cards))}</b></div>")
    out.append(f"<div class='stats' style='{_pos(px, y, pw, py + ph - y - 1.2)}'>{''.join(rows)}</div>")
    out.append("</div>")
    return "".join(out)


def render_title_card(title, cats, size, faces=(), colour="#1f3a5f", bleed=0.0, n_cards=30):
    """faces: up to 8 image srcs (round thumbnails)."""
    head, panel = _boxes(size, bleed)
    out = [_frame(size, bleed, "title-card", colour)]
    out.append(f"<div class='head' style='{_pos(*head)}'><h2>{GAME}</h2></div>")
    body = [f"<div class='game'>{n_cards} cards</div>",
            f"<div class='deck-title'>{escape(title)}</div>"]
    if faces:
        body.append("<div class='faces'>" + "".join(
            f"<div><img src='{escape(f, quote=True)}' alt=''></div>" for f in list(faces)[:8]) + "</div>")
    body.append("<ul class='cats'>" + "".join(
        f"<li><i>{'▲' if c.higher else '▼'}</i>{escape(c.name)}</li>" for c in cats) + "</ul>")
    out.append(f"<div class='panel' style='{_pos(*panel)}'>{''.join(body)}</div></div>")
    return "".join(out)


RULES_SHORT = [
    "Deal all the cards face down. Look only at your top card.",
    "The youngest player goes first: choose a category and read out its value.",
    "Everyone reads out the same category. Best value wins: highest for ▲, lowest for ▼.",
    "The winner takes the top cards, puts them at the bottom of their pile and chooses next.",
    "A draw? Top cards go in the middle; the same player chooses again and the next winner takes them.",
    "Run out of cards and you're out. The last player with cards wins.",
]


def render_rules_card(size, colour="#1f3a5f", bleed=0.0):
    head, panel = _boxes(size, bleed)
    out = [_frame(size, bleed, "rules-card", colour)]
    out.append(f"<div class='head' style='{_pos(*head)}'><h2>{GAME}</h2></div>")
    body = ["<h3>How to play</h3><ol>" + "".join(f"<li>{escape(r)}</li>" for r in RULES_SHORT) + "</ol>",
            "<p><b>Quick game:</b> set a 10-minute timer. Most cards when it rings wins.</p>"]
    out.append(f"<div class='panel' style='{_pos(*panel)}'>{''.join(body)}</div></div>")
    return "".join(out)


def rules_leaflet_html(title, cats, cards, colour="#1f3a5f", font_css="", n_cards=30):
    """A4 rules leaflet: how to play, variants, the categories, and a card list."""
    cat_rows = "".join(
        f"<tr><td><b>{escape(c.name)}</b></td><td>{escape(c.meaning)}</td>"
        f"<td>{'Highest' if c.higher else 'Lowest'} wins</td>"
        f"<td>{escape(fmt(c.lo, c, n_cards))} – {escape(fmt(c.hi, c, n_cards))}</td></tr>" for c in cats)
    card_rows = "".join(f"<li><b>{escape(code)}</b> {escape(name)}</li>" for code, name in cards)
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{escape(title)}: how to play</title>
<style>{font_css}
@page{{size:210mm 297mm;margin:0}}
html,body{{margin:0;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
body{{font-family:'Nunito Sans',system-ui,sans-serif;color:#16161d;font-size:3.5mm;line-height:1.45}}
.page{{width:210mm;min-height:297mm;box-sizing:border-box;padding:16mm 18mm}}
h1{{font-family:'DM Serif Display',Georgia,serif;font-weight:400;font-size:11mm;margin:0;color:{colour}}}
.sub{{font-weight:800;letter-spacing:.14em;text-transform:uppercase;font-size:3mm;color:{colour};margin:0 0 6mm}}
h2{{font-family:'DM Serif Display',Georgia,serif;font-weight:400;font-size:6mm;margin:7mm 0 2mm;color:{colour}}}
ol,ul{{margin:0;padding-left:6mm}} li{{margin-bottom:1.4mm}}
table{{border-collapse:collapse;width:100%;font-size:3.2mm}}
td{{padding:1.4mm 2mm;border-bottom:.3mm solid #ddd;vertical-align:top}}
.cards{{columns:4;font-size:3mm;list-style:none;padding:0}}
</style></head><body><div class="page">
<h1>{escape(title)}</h1><p class="sub">{GAME} · how to play</p>
<p><b>Players:</b> 2 or more. <b>Goal:</b> win all the cards.</p>
<ol>
<li>Shuffle the cards and deal them all out face down. If they don't divide evenly, put the spare cards aside.
 Each player holds their cards in a face-down pile and looks only at their top card.</li>
<li>The youngest player goes first. They choose a category on their top card and read out its name and value.</li>
<li>Everyone else reads out the same category from their own top card.</li>
<li>The best value wins: the highest number for ▲ categories, the lowest for ▼ categories. The winner takes all the
 top cards, puts them at the bottom of their pile, and chooses the category for the next round.</li>
<li><b>Draw:</b> if the best values are equal, everyone puts their top card in the middle. The same player chooses
 again from their next card, and the winner of that round also takes the cards in the middle.</li>
<li>When a player has no cards left, they are out. The last player with cards wins.</li>
</ol>
<p><b>Quick game:</b> set a 10-minute timer. When it rings, the player with the most cards wins.</p>
<h2>Variants</h2>
<ul>
<li><b>Upside down!</b> Once per game, a player can call "Upside down!" before choosing. That round, the lowest value
 wins in every category.</li>
<li><b>Little players:</b> turn both cards face up and choose the category together. Good for learning numbers.</li>
<li><b>Guess who:</b> one player reads out a card's stats only. The others guess who it is.</li>
</ul>
<h2>The categories</h2>
<table>{cat_rows}</table>
<h2>The cards</h2>
<ul class="cards">{card_rows}</ul>
</div></body></html>"""

"""Image packs for online card printers: one 300 DPI PNG per card, with bleed, in a ZIP.

MakePlayingCards, PrinterStudio, Printfromyoursofa and The Game Crafter take one image
per card face. They ask for 1/8" (3.175 mm) bleed, so a poker card is exactly
825 x 1125 px at 300 DPI.

Chromium renders a sheet of up to GRID cards at a time; each card sits in a cell of an
exact whole number of device pixels, so cutting the sheet up needs no guesswork.
"""

from __future__ import annotations

import io
import os
import tempfile
import zipfile

from .sizes import MM_PER_INCH, CardSize

DPI = 300
IMAGE_BLEED_MM = MM_PER_INCH / 8  # 1/8 inch
SCALE = DPI / 96  # device pixels per CSS px
COLS, ROWS = 6, 2  # cards per screenshot: about 5,000 x 2,300 px for poker


def card_px(size: CardSize, bleed=IMAGE_BLEED_MM):
    return size.px(bleed, DPI)


def sheet_html(cards, size: CardSize, bleed, card_css="", font_css=""):
    """Cards in a COLS-wide grid of cells exactly card_px() device pixels each."""
    w, h = card_px(size, bleed)
    cw, ch = w / SCALE, h / SCALE  # cell size in CSS px
    cells = []
    for i, html in enumerate(cards):
        x, y = (i % COLS) * cw, (i // COLS) * ch
        cells.append(f"<div class='cell' style='left:{x:.4f}px;top:{y:.4f}px;width:{cw:.4f}px;"
                     f"height:{ch:.4f}px'>{html}</div>")
    return ("<!doctype html><html><head><meta charset='utf-8'><style>" + font_css + card_css +
            "html,body{margin:0;background:#fff;-webkit-print-color-adjust:exact;"
            "print-color-adjust:exact}.cell{position:absolute;overflow:hidden}"
            ".cell>.card{width:100%!important;height:100%!important}"
            "</style></head><body>" + "".join(cells) + "</body></html>")


def build(entries, size: CardSize, zip_path, card_css="", font_css="", readme="",
          bleed=IMAGE_BLEED_MM, shoot=None, progress=None):
    """entries: [(file name, card html)] rendered with `bleed`. Writes the ZIP.

    shoot(html_path, png_path, width_css, height_css, scale) -> bool renders a sheet
    (immichcal.pdf.screenshot by default).
    """
    from PIL import Image
    if shoot is None:
        from ..pdf import screenshot as shoot
    w, h = card_px(size, bleed)
    per = COLS * ROWS
    tmp_zip = zip_path + ".part"
    try:
        with tempfile.TemporaryDirectory() as work, \
                zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for start in range(0, len(entries), per):
                chunk = entries[start:start + per]
                if progress:
                    progress(start, len(entries))
                html_path = os.path.join(work, "sheet.html")
                png_path = os.path.join(work, "sheet.png")
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(sheet_html([c for _, c in chunk], size, bleed, card_css, font_css))
                cols = min(COLS, len(chunk))
                rows = (len(chunk) + COLS - 1) // COLS
                if os.path.exists(png_path):
                    os.remove(png_path)
                if not shoot(html_path, png_path, cols * w / SCALE, rows * h / SCALE, SCALE):
                    raise RuntimeError("Chromium could not render the card images.")
                with Image.open(png_path) as sheet:
                    sheet = sheet.convert("RGB")
                    for i, (name, _html) in enumerate(chunk):
                        x, y = (i % COLS) * w, (i // COLS) * h
                        card = sheet.crop((x, y, x + w, y + h))
                        buf = io.BytesIO()
                        card.save(buf, "PNG", dpi=(DPI, DPI), optimize=True)
                        z.writestr(name, buf.getvalue())
            z.writestr("README.txt", readme)
        os.replace(tmp_zip, zip_path)
    finally:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
    return len(entries)


def readme_text(title, size: CardSize, rows, bleed=IMAGE_BLEED_MM):
    """rows: [(file, what it is)]."""
    w, h = card_px(size, bleed)
    lines = [
        f"{title}: card images for an online card printer",
        "",
        f"Each image is {w} x {h} px at {DPI} DPI: a {size.w:g} x {size.h:g} mm card plus "
        f"{bleed:.3g} mm (1/8 inch) bleed on every side.",
        "Upload each front with the back image as its reverse.",
        "Anything within 3 mm of the card's edge may be trimmed off; the text on the cards",
        "already stays clear of it.",
        "",
        "Files, in deck order:",
    ]
    lines += [f"  {f:<40} {what}" for f, what in rows]
    return "\n".join(lines) + "\n"

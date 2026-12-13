"""Card and paper sizes (mm)."""

from __future__ import annotations

from dataclasses import dataclass

MM_PER_INCH = 25.4
PRINTER_BLEED_MM = 3.0  # UK digital printers (Doxzoo, Ivory): 3 mm on every side


@dataclass(frozen=True)
class CardSize:
    key: str
    label: str
    w: float  # trim width, mm
    h: float  # trim height, mm
    radius: float = 3.0  # corner radius used in on-screen previews

    def px(self, bleed_mm=0.0, dpi=300):
        """Pixel size of a card image with the given bleed on every side."""
        return (round((self.w + 2 * bleed_mm) / MM_PER_INCH * dpi),
                round((self.h + 2 * bleed_mm) / MM_PER_INCH * dpi))


CARD_SIZES = {
    "poker": CardSize("poker", "Poker 63.5 × 88.9 mm (2.5 × 3.5\")", 63.5, 88.9),
    "bridge": CardSize("bridge", "Bridge 57.2 × 88.9 mm (2.25 × 3.5\")", 57.15, 88.9),
    "trump": CardSize("trump", "Trumps 62 × 100 mm", 62.0, 100.0),
    "square": CardSize("square", "Square 63.5 × 63.5 mm (2.5 × 2.5\")", 63.5, 63.5),
}

PAPERS = {
    "a4": ("A4", 210.0, 297.0),
    "letter": ("US Letter", 215.9, 279.4),
}


def card_size(key):
    try:
        return CARD_SIZES[key]
    except KeyError:
        raise ValueError(f"Unknown card size: {key}") from None


def paper(key):
    try:
        return PAPERS[key]
    except KeyError:
        raise ValueError(f"Paper must be one of: {', '.join(PAPERS)}") from None

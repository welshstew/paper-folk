"""Frame a photo on a person's face, using the face boxes Immich found.

A crop is {"x", "y", "zoom"}, as crop_style() in render.py draws it: object-position
x% y%, then a scale by zoom around that same point. The photo is drawn with
object-fit: cover, so it always fills its cell.
"""

from __future__ import annotations

FACE_SHARE = 0.38  # the face box takes about this much of the cell's height
FACE_TOP = 0.42  # where the middle of the face goes, from the top of the cell
MAX_ZOOM = 2.5


def face_box(faces, person):
    """(x1, y1, x2, y2) of the person's face in fractions of the photo, plus the photo's
    width/height ratio, from GET /faces. None if Immich didn't find them in the photo."""
    for f in faces or []:
        if (f.get("person") or {}).get("id") == person and f.get("imageWidth") and f.get("imageHeight"):
            w, h = float(f["imageWidth"]), float(f["imageHeight"])
            box = (f["boundingBoxX1"] / w, f["boundingBoxY1"] / h, f["boundingBoxX2"] / w, f["boundingBoxY2"] / h)
            return tuple(min(1.0, max(0.0, v)) for v in box), w / h
    return None


def _axis(centre, span, target):
    """object-position (0–1) that puts centre at target, when the photo is span cells long
    along this axis (span >= 1, after the zoom)."""
    if span <= 1.0001:
        return 0.5
    return min(1.0, max(0.0, (target - centre * span) / (1 - span)))


def face_crop(box, photo_ratio, cell_ratio=1.0):
    """The crop that frames the face box in a cell of width/height cell_ratio."""
    x1, y1, x2, y2 = box
    cx, cy, fw, fh = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
    # How many cells long the photo is along each axis with object-fit: cover.
    if photo_ratio > cell_ratio:
        span_x, span_y = photo_ratio / cell_ratio, 1.0
    else:
        span_x, span_y = 1.0, cell_ratio / photo_ratio
    zoom = 1.0
    if fh > 0 and fw > 0:
        zoom = FACE_SHARE / (fh * span_y)
        zoom = min(zoom, 0.8 / (fw * span_x))  # keep a wide face inside the cell
        zoom = min(MAX_ZOOM, max(1.0, zoom))
    x = _axis(cx, span_x * zoom, 0.5)
    y = _axis(cy, span_y * zoom, FACE_TOP)
    return {"x": round(x * 100, 1), "y": round(y * 100, 1), "zoom": round(zoom, 2), "auto": True}

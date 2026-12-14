"""Read the XMP that photo managers write: face regions, people, rating and date taken.

Paper Folk only reads. It understands:
  - MWG face regions (mwg-rs:Regions): Lightroom, digiKam, Picasa, ACDSee, Mylio;
  - Microsoft face regions (MP:RegionInfo): Windows Photo Gallery, digiKam;
  - Iptc4xmpExt:PersonInImage: people named without a face box;
  - xmp:Rating (-1 to 5) and the date taken (exif:DateTimeOriginal, photoshop:DateCreated,
    xmp:CreateDate).

RDF lets a value be an attribute or an element, and a structure be an rdf:Description, an
element with rdf:parseType="Resource" or attributes; every form is accepted.

A face box is returned relative to the stored image (0..1, x1 y1 x2 y2), as MWG defines
it; oriented() turns it into the upright image's frame.
"""

import datetime as dt
import xml.etree.ElementTree as ET

MAX_XMP = 2 * 1024 * 1024

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XMP = "http://ns.adobe.com/xap/1.0/"
EXIF = "http://ns.adobe.com/exif/1.0/"
PHOTOSHOP = "http://ns.adobe.com/photoshop/1.0/"
TIFF = "http://ns.adobe.com/tiff/1.0/"
MWG_RS = "http://www.metadataworkinggroup.com/schemas/regions/"
ST_AREA = "http://ns.adobe.com/xmp/sType/Area#"
ST_DIM = "http://ns.adobe.com/xap/1.0/sType/Dimensions#"
MP = "http://ns.microsoft.com/photo/1.2/"
MPRI = "http://ns.microsoft.com/photo/1.2/t/RegionInfo#"
MPREG = "http://ns.microsoft.com/photo/1.2/t/Region#"
IPTC_EXT = "http://iptc.org/std/Iptc4xmpExt/2008-02-29/"


def _q(ns, name):
    return f"{{{ns}}}{name}"


def _fields(node):
    """A structure's fields: the node's own attributes and child elements, and those of an
    rdf:Description inside it."""
    yield node
    for d in node.findall(_q(RDF, "Description")):
        yield d


def _value(node, ns, name):
    """A simple value, written as an attribute or as an element."""
    if node is None:
        return None
    key = _q(ns, name)
    for f in _fields(node):
        if key in f.attrib:
            return f.attrib[key].strip()
        el = f.find(key)
        if el is not None:
            alt = el.find(f"{_q(RDF, 'Alt')}/{_q(RDF, 'li')}")  # lang-alt: the first value
            text = (alt if alt is not None else el).text
            if text and text.strip():
                return text.strip()
            if _q(RDF, "resource") in el.attrib:
                return el.attrib[_q(RDF, "resource")].strip()
    return None


def _struct(node, ns, name):
    """A structure-valued field (its element), or None."""
    if node is None:
        return None
    for f in _fields(node):
        el = f.find(_q(ns, name))
        if el is not None:
            return el
    return None


def _items(node):
    """The rdf:li of the rdf:Bag/Seq/Alt inside node."""
    if node is None:
        return []
    for kind in ("Bag", "Seq", "Alt"):
        for f in _fields(node):
            c = f.find(_q(RDF, kind))
            if c is not None:
                return c.findall(_q(RDF, "li"))
    return []


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _clip(box):
    x1, y1, x2, y2 = (min(1.0, max(0.0, v)) for v in box)
    return (x1, y1, x2, y2) if x2 - x1 > 0.001 and y2 - y1 > 0.001 else None


def _mwg(desc):
    out = []
    regions = _struct(desc, MWG_RS, "Regions")
    if regions is None:
        return None
    dims = _struct(regions, MWG_RS, "AppliedToDimensions")
    aw, ah = _num(_value(dims, ST_DIM, "w")), _num(_value(dims, ST_DIM, "h"))
    applied = (aw, ah) if aw and ah else None
    for li in _items(_struct(regions, MWG_RS, "RegionList")):
        kind = (_value(li, MWG_RS, "Type") or "Face").lower()
        if kind != "face":
            continue
        area = _struct(li, MWG_RS, "Area")
        x, y, w, h = (_num(_value(area, ST_AREA, k)) for k in ("x", "y", "w", "h"))
        if None in (x, y, w, h):
            continue
        if (_value(area, ST_AREA, "unit") or "normalized").lower() == "pixel":
            if not applied:
                continue
            x, w, y, h = x / applied[0], w / applied[0], y / applied[1], h / applied[1]
        box = _clip((x - w / 2, y - h / 2, x + w / 2, y + h / 2))  # MWG areas are centred
        if box:
            out.append({"name": _value(li, MWG_RS, "Name") or "", "box": box})
    return {"regions": out, "applied": applied}


def _microsoft(desc):
    info = _struct(desc, MP, "RegionInfo")
    if info is None:
        return None
    out = []
    for li in _items(_struct(info, MPRI, "Regions")):
        rect = _value(li, MPREG, "Rectangle")
        parts = [_num(p) for p in (rect or "").split(",")]
        if len(parts) != 4 or None in parts:
            continue
        x, y, w, h = parts  # top-left corner, relative
        box = _clip((x, y, x + w, y + h))
        if box:
            out.append({"name": _value(li, MPREG, "PersonDisplayName") or "", "box": box})
    return {"regions": out, "applied": None}


def _date(v):
    """An XMP or EXIF date as "YYYY-MM-DDTHH:MM:SS" (local time, zone dropped), or None."""
    v = (v or "").strip()
    if len(v) >= 10 and v[4] == ":" and v[7] == ":":  # EXIF style "2024:05:02 13:27:00"
        v = v[:4] + "-" + v[5:7] + "-" + v[8:]
    for text, fmt in ((v[:19], None), (v[:16], None), (v[:10], None), (v[:7], "%Y-%m"), (v[:4], "%Y")):
        try:
            t = dt.datetime.strptime(text, fmt) if fmt else dt.datetime.fromisoformat(text)
        except ValueError:
            continue
        if t.year < 1800:
            return None
        return t.replace(tzinfo=None).isoformat(timespec="seconds")
    return None


def parse(data):
    """What Paper Folk needs from one XMP packet (bytes or str):
    {"rating": int or None, "taken": str or None, "regions": [{"name", "box"}] or None
     (None: the packet has no region list at all), "applied": (w, h) or None,
     "orientation": int or None, "persons": [names]}. Raises ValueError if unreadable."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if len(data) > MAX_XMP:
        raise ValueError("XMP too large")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("XMP with a DTD is not read")
    start = data.find(b"<x:xmpmeta")
    if start < 0:
        start = data.find(b"<rdf:RDF")
    if start > 0:
        data = data[start:]
    end = data.rfind(b">")
    try:
        root = ET.fromstring(data[: end + 1])
    except ET.ParseError as e:
        raise ValueError(f"unreadable XMP: {e}") from None
    descs = root.iter(_q(RDF, "Description"))
    out = {"rating": None, "taken": None, "regions": None, "applied": None,
           "orientation": None, "persons": []}
    for d in descs:
        rating = _num(_value(d, XMP, "Rating"))
        if rating is not None and out["rating"] is None:
            out["rating"] = int(rating)
        if out["taken"] is None:
            out["taken"] = (_date(_value(d, EXIF, "DateTimeOriginal"))
                            or _date(_value(d, PHOTOSHOP, "DateCreated"))
                            or _date(_value(d, XMP, "CreateDate")))
        o = _num(_value(d, TIFF, "Orientation"))
        if o and out["orientation"] is None:
            out["orientation"] = int(o)
        if out["regions"] is None:  # MWG first, then Microsoft
            r = _mwg(d) or _microsoft(d)
            if r:
                out["regions"], out["applied"] = r["regions"], r["applied"]
        for li in _items(_struct(d, IPTC_EXT, "PersonInImage")):
            if li.text and li.text.strip() and li.text.strip() not in out["persons"]:
                out["persons"].append(li.text.strip())
    return out


def oriented(box, orientation, stored_size=None, applied=None):
    """A face box relative to the stored image, in the upright (displayed) image's frame.

    MWG regions belong to the stored image, but some programs write them on the upright
    one. When the region list says which size it was made on (AppliedToDimensions) and
    that is the upright size of a turned photo, the box is already upright."""
    o = orientation or 1
    if o in (5, 6, 7, 8) and applied and stored_size:
        w, h = stored_size
        if w != h and abs(applied[0] - h) < 2 and abs(applied[1] - w) < 2:
            return box
    x1, y1, x2, y2 = box
    if o == 1 or o not in range(2, 9):
        return box

    def turn(x, y):
        return {2: (1 - x, y), 3: (1 - x, 1 - y), 4: (x, 1 - y), 5: (y, x),
                6: (1 - y, x), 7: (1 - y, 1 - x), 8: (y, 1 - x)}[o]
    (ax, ay), (bx, by) = turn(x1, y1), turn(x2, y2)
    return (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

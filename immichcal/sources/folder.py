"""A folder of photos as a photo source (digiKam, Lightroom, Picasa, Mylio and others).

Paper Folk reads the folder (mounted read-only) and never writes to it. People come from
the XMP face regions those programs write, embedded in the photo or in a sidecar
("photo.jpg.xmp" or "photo.xmp"); see xmp.py. Each sub-folder with photos is an album.
A rating of 4 or 5 stars makes a photo a favourite. There are no birthdays: they come
from Paper Folk's own list (Birthdays page).

Reading every photo's metadata takes a while, so Paper Folk keeps an index in
/config/sources/folder/index.json and only reads new and changed files again. The index
is refreshed in the background when it is older than RESCAN_AFTER seconds, and at once
by "Test" on the Settings page.

Ids are short hashes: of the path for a photo or album, of the name for a person.
"""

import datetime as dt
import hashlib
import io
import json
import os
import random as _random
import tempfile
import threading
import time

from PIL import Image, ImageOps

from . import xmp
from .base import Source, SourceError

IMAGES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}
UNREADABLE = {".heic", ".heif", ".avif", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf",
              ".rw2", ".raf", ".pef", ".srw"}
SKIP_DIRS = {"@eaDir", "#recycle", "#snapshot", "lost+found"}
FAVOURITE_RATING = 4
RESCAN_AFTER = 600        # seconds
FIRST_SCAN_WAIT = 20      # seconds a request waits for the first scan
INDEX_VERSION = 1
PREVIEW, THUMB, FACE = 1440, 360, 250


def _hash(prefix, text):
    return prefix + hashlib.sha1(text.encode("utf-8")).hexdigest()[:15]


def person_id(name):
    return _hash("p", " ".join(name.casefold().split()))


def _iso(taken):
    return f"{taken}.000Z" if taken else None


def _bound(value):
    """A search filter time as the index's local "YYYY-MM-DDTHH:MM:SS"."""
    if not value:
        return None
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.replace(tzinfo=None).isoformat(timespec="seconds")


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, path)


def _inside(root, path):
    real = os.path.realpath(path)
    return real == root or real.startswith(root + os.sep)


def read_photo(path, sidecar=None):
    """One photo's index entry (without id, album and file times)."""
    with Image.open(path) as img:
        w, h = img.size
        embedded = img.info.get("xmp")
        exif = img.getexif()
    orientation = exif.get(0x0112) or 1
    sub = exif.get_ifd(0x8769) if exif else {}
    meta = {}
    if embedded:
        try:
            meta = xmp.parse(embedded)
        except ValueError:
            pass  # a broken packet: use the sidecar and EXIF
    side = {}
    if sidecar:
        try:
            with open(sidecar, "rb") as f:
                side = xmp.parse(f.read(xmp.MAX_XMP + 1))
        except (OSError, ValueError):
            side = {}

    def pick(key):
        v = side.get(key)
        return v if v is not None else meta.get(key)
    # A sidecar's faces win only when it has a region list: a sidecar with just a rating
    # does not mean the photo has no faces.
    if side.get("regions") is not None:
        regions, applied = side["regions"], side.get("applied")
    else:
        regions, applied = meta.get("regions") or [], meta.get("applied")
    if not exif.get(0x0112) and pick("orientation"):
        orientation = pick("orientation")
    upright = (h, w) if orientation in (5, 6, 7, 8) else (w, h)
    faces = []
    for r in regions:
        box = xmp.oriented(r["box"], orientation, (w, h), applied)
        faces.append({"name": r["name"], "box": [round(v, 5) for v in box]})
    people = []
    for name in [f["name"] for f in faces] + (side.get("persons") or []) + (meta.get("persons") or []):
        if name and name.casefold() not in (p.casefold() for p in people):
            people.append(name)
    taken = pick("taken") or xmp._date(sub.get(0x9003) or exif.get(0x0132))
    if not taken:
        taken = dt.datetime.fromtimestamp(os.stat(path).st_mtime).isoformat(timespec="seconds")
    rating = pick("rating")
    return {"w": upright[0], "h": upright[1], "o": orientation, "taken": taken,
            "rating": rating, "faces": faces, "people": people}


class Index:
    """The folder's index, shared by every Folder source on the same folder."""

    def __init__(self, root, path):
        self.root = root
        self.path = path
        self.lock = threading.Lock()
        self.thread = None
        self.progress = 0
        self.error = None
        self.data = None   # {"version", "root", "scanned", "files": {rel: entry}, "unreadable"}
        self.view = None   # lookups built from data
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("version") == INDEX_VERSION and d.get("root") == root:
                self._publish(d)
        except (OSError, ValueError):
            pass

    # -- scanning ---------------------------------------------------------- #
    def scanning(self):
        return bool(self.thread and self.thread.is_alive())

    def rescan(self):
        """Start a scan in the background, unless one is running."""
        with self.lock:
            if self.scanning():
                return self.thread
            self.progress, self.error = 0, None
            self.thread = threading.Thread(target=self._scan, name="folder-scan", daemon=True)
            self.thread.start()
            return self.thread

    def stale(self):
        return self.data is None or time.time() - self.data.get("scanned", 0) > RESCAN_AFTER

    def _scan(self):
        try:
            old = (self.data or {}).get("files", {})
            files, unreadable = {}, 0
            real_root = os.path.realpath(self.root)
            for d, dirs, names in os.walk(self.root, followlinks=False):
                dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS)
                present = set(names)
                for name in sorted(names):
                    ext = os.path.splitext(name)[1].lower()
                    if name.startswith("."):
                        continue
                    if ext in UNREADABLE:
                        unreadable += 1
                        continue
                    if ext not in IMAGES:
                        continue
                    full = os.path.join(d, name)
                    if not _inside(real_root, full):
                        continue
                    rel = os.path.relpath(full, self.root).replace(os.sep, "/")
                    side = next((os.path.join(d, s) for s in
                                 (name + ".xmp", name + ".XMP", os.path.splitext(name)[0] + ".xmp",
                                  os.path.splitext(name)[0] + ".XMP") if s in present), None)
                    try:
                        st = os.stat(full)
                        xm = os.stat(side).st_mtime if side else 0
                    except OSError:
                        continue
                    prev = old.get(rel)
                    if prev and prev["m"] == st.st_mtime and prev["s"] == st.st_size and prev["xm"] == xm:
                        files[rel] = prev
                    else:
                        try:
                            e = read_photo(full, side)
                        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                            continue  # not an image Pillow can open
                        e.update({"m": st.st_mtime, "s": st.st_size, "xm": xm})
                        files[rel] = e
                    self.progress += 1
            d = {"version": INDEX_VERSION, "root": self.root, "scanned": time.time(),
                 "files": files, "unreadable": unreadable}
            try:
                _write(self.path, d)
            except OSError:
                pass  # works without a saved index, only slower to start
            self._publish(d)
        except Exception as e:  # noqa: BLE001 — reported to the user on the next request
            self.error = str(e) or e.__class__.__name__

    def _publish(self, d):
        photos, people, albums = {}, {}, {}
        for rel, e in d["files"].items():
            pid = _hash("f", rel)
            folder = rel.rpartition("/")[0]
            photo = {"id": pid, "rel": rel, "album": _hash("a", folder) if folder else None, **e,
                     "pids": [person_id(n) for n in e["people"]]}
            photos[pid] = photo
            for n in e["people"]:
                people.setdefault(person_id(n), {"name": n, "photos": []})["photos"].append(pid)
            if folder:
                a = albums.setdefault(photo["album"], {"path": folder, "photos": []})
                a["photos"].append(pid)
        # An album is named after its folder; folders with the same name show their path.
        names = {}
        for a in albums.values():
            names.setdefault(a["path"].rpartition("/")[2].casefold(), []).append(a)
        for same in names.values():
            for a in same:
                last = a["path"].rpartition("/")[2]
                a["name"] = last if len(same) == 1 else f"{last} ({a['path']})"
        ordered = sorted(photos.values(), key=lambda p: (p["taken"], p["rel"]))
        self.view = {"photos": photos, "ordered": ordered, "people": people, "albums": albums}
        self.data = d

    def ready(self, wait=FIRST_SCAN_WAIT):
        """The lookups, scanning first if there is no index yet."""
        if self.stale():
            t = self.rescan()
            if self.view is None:
                t.join(wait)
        if self.view is None:
            if self.error:
                raise SourceError(f"Could not read the photo folder: {self.error}", source="Folder")
            raise SourceError(f"Paper Folk is still reading your photo folder ({self.progress} photos "
                              "so far). Try again in a minute.", status=503, source="Folder")
        return self.view


_INDEXES = {}
_INDEXES_LOCK = threading.Lock()


def index_for(root, data_dir):
    path = os.path.join(data_dir, "folder", "index.json")
    with _INDEXES_LOCK:
        idx = _INDEXES.get((root, path))
        if idx is None:
            idx = _INDEXES[(root, path)] = Index(root, path)
        return idx


class Folder(Source):
    kind = "folder"
    label = "Folder of photos"
    features = frozenset({"faces", "favourites", "albums", "random"})

    def __init__(self, path, data_dir, timeout=60):
        path = (path or "").strip()
        if not path or not os.path.isabs(path):
            raise SourceError("The photo folder must be a full path, such as /photos.", source="Folder")
        self.root = os.path.normpath(path)
        self.real_root = os.path.realpath(self.root)
        self.index = index_for(self.root, data_dir)

    def _view(self):
        if not os.path.isdir(self.root):
            raise SourceError(f"Paper Folk cannot open the folder {self.root}. Check that it is "
                              "mounted into the container.", source="Folder")
        return self.index.ready()

    # -- connection -------------------------------------------------------- #
    def check(self):
        """The folder can be read. Reads it again now, for new and changed photos."""
        if not os.path.isdir(self.root) or not os.access(self.root, os.R_OK | os.X_OK):
            raise SourceError(f"Paper Folk cannot open the folder {self.root}. Check that it is "
                              "mounted into the container.", source="Folder")
        t = self.index.rescan()
        t.join(FIRST_SCAN_WAIT)
        v = self._view()
        return {"name": None, "email": None, "folder": self.root, "photos": len(v["photos"]),
                "unreadable": (self.index.data or {}).get("unreadable", 0),
                "scanning": self.index.scanning()}

    # -- people ------------------------------------------------------------ #
    def people(self, with_hidden=False):
        v = self._view()
        return [{"id": k, "name": p["name"], "birthDate": None, "isHidden": False}
                for k, p in sorted(v["people"].items(), key=lambda kv: kv[1]["name"].casefold())]

    def _photo(self, asset_id):
        p = self._view()["photos"].get(asset_id)
        if not p:
            raise SourceError(f"No such photo in the folder: {asset_id}", status=404, source="Folder")
        return p

    def faces(self, asset_id):
        p = self._photo(asset_id)
        w, h = p["w"], p["h"]
        out = []
        for f in p["faces"]:
            x1, y1, x2, y2 = f["box"]
            out.append({"boundingBoxX1": round(x1 * w), "boundingBoxY1": round(y1 * h),
                        "boundingBoxX2": round(x2 * w), "boundingBoxY2": round(y2 * h),
                        "imageWidth": w, "imageHeight": h,
                        "person": {"id": person_id(f["name"]), "name": f["name"]} if f["name"] else None})
        return out

    def face(self, person_id_):
        """A square crop of the person's largest face box, or of a photo of them."""
        v = self._view()
        person = v["people"].get(person_id_)
        if not person:
            raise SourceError(f"No face picture for {person_id_}", status=404, source="Folder")
        best, size = None, -1.0
        for pid in person["photos"]:
            p = v["photos"][pid]
            for f in p["faces"]:
                if f["name"] and person_id(f["name"]) == person_id_:
                    x1, y1, x2, y2 = f["box"]
                    area = (x2 - x1) * p["w"] * (y2 - y1) * p["h"]
                    if area > size:
                        best, size = (p, f["box"]), area
        if best is None:
            img = self._load(v["photos"][person["photos"][0]], FACE * 4)
            return self._jpeg(ImageOps.fit(img, (FACE, FACE)))
        p, (x1, y1, x2, y2) = best
        img = self._load(p, max(PREVIEW, FACE * 4))
        w, h = img.size
        cx, cy = (x1 + x2) / 2 * w, (y1 + y2) / 2 * h
        # The face with some room around it, moved inside the photo near the edges.
        half = min(max((x2 - x1) * w, (y2 - y1) * h) * 0.8, w / 2, h / 2)
        cx, cy = min(max(cx, half), w - half), min(max(cy, half), h - half)
        crop = img.crop((round(cx - half), round(cy - half), round(cx + half), round(cy + half)))
        crop.thumbnail((FACE, FACE))
        return self._jpeg(crop)

    # -- photos ------------------------------------------------------------ #
    def _match(self, personIds=None, isFavorite=None, takenBefore=None, takenAfter=None,  # noqa: N803
               albumIds=None, order=None):
        v = self._view()
        before, after = _bound(takenBefore), _bound(takenAfter)
        want = set(personIds or ())
        albums = set(albumIds or ())
        out = []
        for p in v["ordered"]:
            if want and not want.issubset(p["pids"]):
                continue
            if isFavorite is not None and ((p["rating"] or 0) >= FAVOURITE_RATING) != bool(isFavorite):
                continue
            if albums and p["album"] not in albums:
                continue
            if (after and p["taken"] < after) or (before and p["taken"] >= before):
                continue
            out.append(p)
        if (order or "desc") == "desc":
            out.reverse()
        return out

    def _convert(self, p, with_people):
        out = {"id": p["id"], "isFavorite": (p["rating"] or 0) >= FAVOURITE_RATING,
               "localDateTime": _iso(p["taken"]), "fileCreatedAt": _iso(p["taken"])}
        if with_people:
            out["people"] = [{"id": person_id(n), "name": n, "birthDate": None, "isHidden": False}
                             for n in p["people"]]
        return out

    def search(self, size=200, withPeople=False, **filters):  # noqa: N803
        return [self._convert(p, withPeople) for p in self._match(**filters)[:size]]

    def count(self, cap=5000, **filters):
        filters.pop("withPeople", None)
        return min(len(self._match(**filters)), cap)

    def random(self, size=20, withPeople=False, **filters):  # noqa: N803
        items = self._match(**filters)
        return [self._convert(p, withPeople) for p in _random.sample(items, min(size, len(items)))]

    # -- images ------------------------------------------------------------ #
    def _file(self, p):
        full = os.path.join(self.root, *p["rel"].split("/"))
        if not _inside(self.real_root, full):
            raise SourceError("That photo is outside the photo folder", status=404, source="Folder")
        return full

    def _load(self, p, px):
        """The photo upright, at most px on its long side."""
        try:
            img = Image.open(self._file(p))
            img.draft("RGB", (px, px))  # JPEG: decode at a smaller scale, much faster
            img = ImageOps.exif_transpose(img).convert("RGB")
        except (OSError, ValueError, SyntaxError) as e:
            raise SourceError(f"Could not read {p['rel']}: {e}", status=404, source="Folder") from None
        img.thumbnail((px, px))
        return img

    @staticmethod
    def _jpeg(img, quality=85):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        return buf.getvalue(), "image/jpeg"

    def preview(self, asset_id):
        return self._jpeg(self._load(self._photo(asset_id), PREVIEW))

    def thumbnail(self, asset_id):
        return self._jpeg(self._load(self._photo(asset_id), THUMB), 80)

    def fullsize(self, asset_id):
        """The original for JPEG and PNG (Paper Folk turns it upright when it prints);
        other files as a full-size JPEG."""
        p = self._photo(asset_id)
        ext = os.path.splitext(p["rel"])[1].lower()
        if ext in (".jpg", ".jpeg", ".png"):
            try:
                with open(self._file(p), "rb") as f:
                    return f.read(), "image/png" if ext == ".png" else "image/jpeg"
            except OSError as e:
                raise SourceError(f"Could not read {p['rel']}: {e}", status=404, source="Folder") from None
        return self._jpeg(self._load(p, 100_000), 95)

    # -- albums ------------------------------------------------------------ #
    def albums(self):
        v = self._view()
        return [{"id": k, "albumName": a["name"], "assetCount": len(a["photos"])}
                for k, a in sorted(v["albums"].items(), key=lambda kv: kv[1]["name"].casefold())]

    def album_assets(self, album_id):
        if album_id not in self._view()["albums"]:
            raise SourceError(f"No such album: {album_id}", status=404, source="Folder")
        return self.search(size=100_000, albumIds=[album_id])

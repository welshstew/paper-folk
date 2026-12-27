"""Photos uploaded to Paper Folk itself, for people with no photo server.

People are added by name in Paper Folk, photos are uploaded in the browser, and each face
in a photo is named by tapping it. Birthdays are Paper Folk's own (the Birthdays page),
as for a folder of photos.

Everything lives in one folder (by default /config/uploads):

    library.json   {"version", "people": {id: Person}, "photos": {id: Photo}}
    photos/<id>.<ext>   the files as uploaded (turned upright only when read)

Person: {"name", "hidden", "rev", "added"}. "rev" goes up whenever the person's face
picture may have changed, so cached face thumbnails are fetched again.
Photo:  {"ext", "name" (the file name it came with), "w", "h" (upright), "taken", "favourite",
         "bytes", "faces": [{"box": [x1, y1, x2, y2] (0-1, upright), "person": id or None}],
         "added"}

A photo's id is a hash of its bytes, so the same photo uploaded twice is kept once.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import random as _random
import tempfile
import threading
import uuid

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import xmp
from .base import Source, SourceError

VERSION = 1
KINDS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "TIFF": ".tif"}
MAX_FILE = 40 * 1024 * 1024          # one photo
MAX_PIXELS = 80_000_000              # 80 megapixels: bigger than any phone or camera
MAX_PEOPLE = 500
MAX_FACES = 40
PREVIEW, THUMB, FACE = 1440, 360, 250
DEFAULT_QUOTA_MB = 2048


class QuotaError(SourceError):
    """The upload would go over the storage limit."""


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, path)


def _iso(taken):
    return f"{taken}.000Z" if taken else None


def _bound(value):
    if not value:
        return None
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.replace(tzinfo=None).isoformat(timespec="seconds")


def _box(b):
    """A face box as four numbers inside the photo, at least a little wide and tall."""
    try:
        x1, y1, x2, y2 = (float(v) for v in b)
    except (TypeError, ValueError):
        raise ValueError("A face box is four numbers: left, top, right, bottom") from None
    x1, x2 = sorted((min(max(x1, 0.0), 1.0), min(max(x2, 0.0), 1.0)))
    y1, y2 = sorted((min(max(y1, 0.0), 1.0), min(max(y2, 0.0), 1.0)))
    if x2 - x1 < 0.01 or y2 - y1 < 0.01:
        raise ValueError("That face box is too small")
    return [round(x1, 5), round(y1, 5), round(x2, 5), round(y2, 5)]


def _taken(img, exif):
    """When the photo was taken, from EXIF or embedded XMP; None if it doesn't say."""
    sub = exif.get_ifd(0x8769) if exif else {}
    t = xmp._date(sub.get(0x9003) or exif.get(0x0132)) if exif else None
    if not t and img.info.get("xmp"):
        try:
            t = xmp.parse(img.info["xmp"]).get("taken")
        except ValueError:
            t = None
    return t


_LOCKS = {}
_LOCKS_LOCK = threading.Lock()


def _lock_for(root):
    with _LOCKS_LOCK:
        return _LOCKS.setdefault(root, threading.RLock())


class Uploads(Source):
    kind = "uploads"
    label = "Paper Folk uploads"
    features = frozenset({"faces", "favourites", "random"})

    def __init__(self, root, quota_mb=DEFAULT_QUOTA_MB):
        root = (root or "").strip()
        if not root or not os.path.isabs(root):
            raise SourceError("The uploads folder must be a full path.", source="Uploads")
        self.root = os.path.normpath(root)
        self.quota = int(quota_mb) * 1024 * 1024 if quota_mb else 0   # 0: no limit
        self.lock = _lock_for(self.root)
        self.path = os.path.join(self.root, "library.json")

    # -- the library file -------------------------------------------------- #
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            return {"version": VERSION, "people": {}, "photos": {}}
        except (OSError, ValueError) as e:
            raise SourceError(f"Could not read the uploads library: {e}", source="Uploads") from None
        d.setdefault("people", {})
        d.setdefault("photos", {})
        return d

    def _save(self, d):
        d["version"] = VERSION
        _write(self.path, d)

    def _file(self, pid, p):
        return os.path.join(self.root, "photos", pid + p["ext"])

    def used(self):
        return sum(p.get("bytes", 0) for p in self._load()["photos"].values())

    # -- connection -------------------------------------------------------- #
    def check(self):
        os.makedirs(os.path.join(self.root, "photos"), exist_ok=True)
        if not os.access(self.root, os.W_OK):
            raise SourceError(f"Paper Folk can't write to {self.root}.", source="Uploads")
        d = self._load()
        return {"name": None, "email": None, "uploads": len(d["photos"]),
                "people_count": len(d["people"]), "used": self.used(), "quota": self.quota}

    # -- people ------------------------------------------------------------ #
    def people(self, with_hidden=False):
        d = self._load()
        out = [{"id": k, "name": p["name"], "birthDate": None, "isHidden": bool(p.get("hidden")),
                "updatedAt": str(p.get("rev", 0))}
               for k, p in d["people"].items() if with_hidden or not p.get("hidden")]
        return sorted(out, key=lambda p: p["name"].casefold())

    def add_person(self, name):
        name = " ".join((name or "").split())[:80]
        if not name:
            raise ValueError("A person needs a name")
        with self.lock:
            d = self._load()
            if len(d["people"]) >= MAX_PEOPLE:
                raise ValueError(f"At most {MAX_PEOPLE} people")
            if any(p["name"].casefold() == name.casefold() for p in d["people"].values()):
                raise ValueError(f"There's already someone called {name}")
            pid = "p" + uuid.uuid4().hex[:15]
            d["people"][pid] = {"name": name, "hidden": False, "rev": 0,
                                "added": dt.datetime.now().isoformat(timespec="seconds")}
            self._save(d)
        return pid

    def update_person(self, pid, name=None, hidden=None):
        with self.lock:
            d = self._load()
            p = d["people"].get(pid)
            if not p:
                raise SourceError("No such person", status=404, source="Uploads")
            if name is not None:
                name = " ".join(name.split())[:80]
                if not name:
                    raise ValueError("A person needs a name")
                if any(k != pid and q["name"].casefold() == name.casefold() for k, q in d["people"].items()):
                    raise ValueError(f"There's already someone called {name}")
                p["name"] = name
            if hidden is not None:
                p["hidden"] = bool(hidden)
            self._save(d)

    def remove_person(self, pid):
        """Forget the person; their faces stay in the photos, unnamed."""
        with self.lock:
            d = self._load()
            if d["people"].pop(pid, None) is None:
                raise SourceError("No such person", status=404, source="Uploads")
            for ph in d["photos"].values():
                for f in ph["faces"]:
                    if f["person"] == pid:
                        f["person"] = None
            self._save(d)

    def face(self, person_id):
        """A square crop of the person's largest named face, or a picture of their initials."""
        d = self._load()
        person = d["people"].get(person_id)
        if not person:
            raise SourceError(f"No face picture for {person_id}", status=404, source="Uploads")
        best, size = None, -1.0
        for pid, ph in d["photos"].items():
            for f in ph["faces"]:
                if f["person"] == person_id:
                    x1, y1, x2, y2 = f["box"]
                    area = (x2 - x1) * ph["w"] * (y2 - y1) * ph["h"]
                    if area > size:
                        best, size = (pid, ph, f["box"]), area
        if best is None:
            return self._initials(person["name"])
        pid, ph, (x1, y1, x2, y2) = best
        img = self._open(pid, ph, max(PREVIEW, FACE * 4))
        w, h = img.size
        cx, cy = (x1 + x2) / 2 * w, (y1 + y2) / 2 * h
        half = min(max((x2 - x1) * w, (y2 - y1) * h) * 0.8, w / 2, h / 2)
        cx, cy = min(max(cx, half), w - half), min(max(cy, half), h - half)
        crop = img.crop((round(cx - half), round(cy - half), round(cx + half), round(cy + half)))
        crop.thumbnail((FACE, FACE))
        return self._jpeg(crop)

    @classmethod
    def _initials(cls, name):
        """Until someone's face is named in a photo: their initials on a coloured square."""
        colours = ["#2f6db5", "#b5465e", "#3f8f5a", "#c07a1e", "#7a54b0", "#2b8a8a"]
        img = Image.new("RGB", (FACE, FACE), colours[int(hashlib.sha1(name.encode()).hexdigest(), 16) % len(colours)])
        letters = "".join(w[0] for w in name.split()[:2]).upper() or "?"
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.load_default(size=FACE // 3)
        except TypeError:        # an old Pillow without sizes
            font = ImageFont.load_default()
        draw.text((FACE / 2, FACE / 2), letters, fill="white", font=font, anchor="mm")
        return cls._jpeg(img)

    def faces(self, asset_id):
        d = self._load()
        ph = self._photo(d, asset_id)
        w, h = ph["w"], ph["h"]
        out = []
        for f in ph["faces"]:
            x1, y1, x2, y2 = f["box"]
            who = d["people"].get(f["person"]) if f["person"] else None
            out.append({"boundingBoxX1": round(x1 * w), "boundingBoxY1": round(y1 * h),
                        "boundingBoxX2": round(x2 * w), "boundingBoxY2": round(y2 * h),
                        "imageWidth": w, "imageHeight": h,
                        "person": {"id": f["person"], "name": who["name"]} if who else None})
        return out

    # -- adding and changing photos --------------------------------------- #
    def add_photo(self, data, filename="", added_by=None):
        """Store an uploaded photo. Returns (id, entry, is_new). added_by: who, in a shared space."""
        if not data:
            raise ValueError("That file is empty")
        if len(data) > MAX_FILE:
            raise ValueError(f"That photo is over {MAX_FILE // (1024 * 1024)} MB")
        try:
            with Image.open(io.BytesIO(data)) as img:
                fmt = img.format
                if fmt not in KINDS:
                    raise ValueError
                w, h = img.size
                if w * h > MAX_PIXELS:
                    raise ValueError(f"That photo is over {MAX_PIXELS // 1_000_000} megapixels")
                exif = img.getexif()
                taken = _taken(img, exif)
                img.verify()
        except ValueError as e:
            if str(e):
                raise
            raise ValueError("Paper Folk reads JPEG, PNG, WebP and TIFF photos. On an iPhone, choose "
                             "photos with the photo picker and they arrive as JPEG.") from None
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise ValueError("That file isn't a photo Paper Folk can read (JPEG, PNG, WebP or TIFF)") from None
        orientation = exif.get(0x0112) or 1
        if orientation in (5, 6, 7, 8):
            w, h = h, w
        pid = "u" + hashlib.sha1(data).hexdigest()[:15]
        with self.lock:
            d = self._load()
            if pid in d["photos"]:
                return pid, d["photos"][pid], False
            used = sum(p.get("bytes", 0) for p in d["photos"].values())
            if self.quota and used + len(data) > self.quota:
                limit = (f"{self.quota / 1024 ** 3:.1f} GB".replace(".0 GB", " GB") if self.quota >= 1024 ** 3
                         else f"{self.quota // 1024 ** 2} MB")
                raise QuotaError(f"That would go over your {limit} of photo storage. Delete some photos first.",
                                 status=413, source="Uploads")
            entry = {"ext": KINDS[fmt], "name": os.path.basename(filename or "")[:120], "w": w, "h": h,
                     "taken": taken, "favourite": False, "bytes": len(data), "faces": [],
                     "added": dt.datetime.now().isoformat(timespec="seconds")}
            if added_by:
                entry["added_by"] = added_by
            path = self._file(pid, entry)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
            d["photos"][pid] = entry
            self._save(d)
        return pid, entry, True

    def update_photo(self, asset_id, faces=None, favourite=None, taken=None):
        """faces: [{"box", "person"}] replaces the photo's faces. taken: "YYYY-MM-DD"
        (or a date-time) for photos whose file doesn't say when they were taken."""
        with self.lock:
            d = self._load()
            ph = self._photo(d, asset_id)
            touched = {f["person"] for f in ph["faces"] if f["person"]}
            if faces is not None:
                if len(faces) > MAX_FACES:
                    raise ValueError(f"At most {MAX_FACES} faces in a photo")
                clean = []
                for f in faces:
                    who = f.get("person") or None
                    if who and who not in d["people"]:
                        raise ValueError("That person isn't in your uploads")
                    clean.append({"box": _box(f.get("box")), "person": who})
                ph["faces"] = clean
                touched |= {f["person"] for f in clean if f["person"]}
            if favourite is not None:
                ph["favourite"] = bool(favourite)
            if taken is not None:
                t = (taken or "").strip()
                if t:
                    try:
                        parsed = dt.datetime.fromisoformat(t if "T" in t else t + "T12:00:00")
                    except ValueError:
                        raise ValueError("The date taken must look like 2019-07-14") from None
                    if parsed.date() > dt.date.today():
                        raise ValueError("A photo can't be taken in the future")
                    ph["taken"] = parsed.replace(tzinfo=None).isoformat(timespec="seconds")
                else:
                    ph["taken"] = None
            for who in touched:                # their face picture may have changed
                if who in d["people"]:
                    d["people"][who]["rev"] = d["people"][who].get("rev", 0) + 1
            self._save(d)
            return ph

    def remove_photos_by(self, uid):
        """Remove every photo someone added (their account was deleted). Returns how many."""
        with self.lock:
            ids = [pid for pid, ph in self._load()["photos"].items() if ph.get("added_by") == uid]
        for pid in ids:
            try:
                self.remove_photo(pid)
            except KeyError:
                pass
        return len(ids)

    def remove_photo(self, asset_id):
        with self.lock:
            d = self._load()
            ph = self._photo(d, asset_id)
            for f in ph["faces"]:
                if f["person"] in d["people"]:
                    d["people"][f["person"]]["rev"] = d["people"][f["person"]].get("rev", 0) + 1
            del d["photos"][asset_id]
            self._save(d)
            try:
                os.remove(self._file(asset_id, ph))
            except FileNotFoundError:
                pass

    def library(self):
        """Everything, for the Uploads page."""
        return self._load()

    # -- searching --------------------------------------------------------- #
    @staticmethod
    def _photo(d, asset_id):
        ph = d["photos"].get(asset_id)
        if not ph:
            raise SourceError(f"No such uploaded photo: {asset_id}", status=404, source="Uploads")
        return ph

    @staticmethod
    def _when(ph):
        return ph.get("taken") or ph.get("added") or ""

    def _match(self, personIds=None, isFavorite=None, takenBefore=None, takenAfter=None,  # noqa: N803
               albumIds=None, order=None):
        d = self._load()
        if albumIds:
            return d, []                      # uploads have no albums
        before, after = _bound(takenBefore), _bound(takenAfter)
        want = set(personIds or ())
        out = []
        for pid, ph in d["photos"].items():
            who = {f["person"] for f in ph["faces"] if f["person"]}
            if want and not want.issubset(who):
                continue
            if isFavorite is not None and bool(ph.get("favourite")) != bool(isFavorite):
                continue
            when = self._when(ph)
            if (after and when < after) or (before and when >= before):
                continue
            out.append((when, pid, ph))
        out.sort(key=lambda t: (t[0], t[1]), reverse=(order or "desc") == "desc")
        return d, out

    def _convert(self, d, pid, ph, with_people):
        when = _iso(self._when(ph))
        out = {"id": pid, "isFavorite": bool(ph.get("favourite")), "localDateTime": when, "fileCreatedAt": when}
        if with_people:
            seen, people = set(), []
            for f in ph["faces"]:
                who = f["person"]
                if who and who not in seen and who in d["people"]:
                    seen.add(who)
                    people.append({"id": who, "name": d["people"][who]["name"], "birthDate": None,
                                   "isHidden": bool(d["people"][who].get("hidden"))})
            out["people"] = people
        return out

    def search(self, size=200, withPeople=False, **filters):  # noqa: N803
        d, items = self._match(**filters)
        return [self._convert(d, pid, ph, withPeople) for _, pid, ph in items[:size]]

    def count(self, cap=5000, **filters):
        filters.pop("withPeople", None)
        return min(len(self._match(**filters)[1]), cap)

    def random(self, size=20, withPeople=False, **filters):  # noqa: N803
        d, items = self._match(**filters)
        return [self._convert(d, pid, ph, withPeople) for _, pid, ph in _random.sample(items, min(size, len(items)))]

    # -- images ------------------------------------------------------------ #
    def _open(self, pid, ph, px):
        try:
            img = Image.open(self._file(pid, ph))
            img.draft("RGB", (px, px))
            img = ImageOps.exif_transpose(img).convert("RGB")
        except (OSError, ValueError, SyntaxError) as e:
            raise SourceError(f"Could not read that photo: {e}", status=404, source="Uploads") from None
        img.thumbnail((px, px))
        return img

    @staticmethod
    def _jpeg(img, quality=85):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        return buf.getvalue(), "image/jpeg"

    def preview(self, asset_id):
        d = self._load()
        return self._jpeg(self._open(asset_id, self._photo(d, asset_id), PREVIEW))

    def thumbnail(self, asset_id):
        d = self._load()
        return self._jpeg(self._open(asset_id, self._photo(d, asset_id), THUMB), 80)

    def fullsize(self, asset_id):
        """The file as uploaded for JPEG and PNG (Paper Folk turns it upright when it
        prints); WebP and TIFF as a full-size JPEG."""
        d = self._load()
        ph = self._photo(d, asset_id)
        if ph["ext"] in (".jpg", ".png"):
            try:
                with open(self._file(asset_id, ph), "rb") as f:
                    return f.read(), "image/png" if ph["ext"] == ".png" else "image/jpeg"
            except OSError as e:
                raise SourceError(f"Could not read that photo: {e}", status=404, source="Uploads") from None
        return self._jpeg(self._open(asset_id, ph, 100_000), 95)

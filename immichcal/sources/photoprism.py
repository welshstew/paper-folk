"""Read-only PhotoPrism client (standard library only): Paper Folk's PhotoPrism source.

PhotoPrism calls named people "subjects" and the faces it finds "markers". It has no
birthdays: they come from Paper Folk's own list (Birthdays page). Authentication is an
app password (Settings → Account → Apps and Devices) sent as a Bearer token.

Everything is translated into Immich's shape (see base.py):
  subject  -> Person  {"id": UID, "name": Name, "birthDate": None, "isHidden": Hidden}
  photo    -> Photo   {"id": UID, "isFavorite": Favorite, "localDateTime": TakenAtLocal, ...}
  marker   -> Face    (relative X/Y/W/H turned into pixel boxes on the primary file)
"""

import datetime as dt
import http.client
import json
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request

from .base import AuthError, NotSupported, Source, SourceError, UnreachableError
from .. import netguard

PAGE = 500          # photos per request
PREVIEW = "fit_1920"
THUMB = "fit_720"
FACE = "tile_224"
FULL = "fit_7680"   # PhotoPrism reduces it to the largest size it can render
JPEG_LIKE = {"image/jpeg", "image/png"}


def _utc(value):
    """An ISO time as an aware UTC datetime, for comparing; None if missing."""
    if not value or value.startswith("0001-"):
        return None
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _iso(value):
    """PhotoPrism dates are already ISO 8601; "0001-01-01T00:00:00Z" means unknown."""
    return None if not value or value.startswith("0001-") else value


class PhotoPrism(Source):
    kind = "photoprism"
    label = "PhotoPrism"
    features = frozenset({"faces", "favourites", "albums", "hidden", "random"})

    def __init__(self, url, key, insecure=False, timeout=60):
        url = url.rstrip("/")
        for tail in ("/api/v1", "/library"):
            if url.endswith(tail):
                url = url[: -len(tail)]
        self.web = url
        self.base = url + "/api/v1"
        self.key = key
        self.timeout = timeout
        self.ctx = None
        if insecure:
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        self._lock = threading.Lock()
        self._token = None        # preview token for thumbnail URLs
        self._files = {}          # photo UID -> primary file {"hash", "mime", "w", "h"}
        self._subjects = None     # UID -> subject, cached for face thumbnails

    @property
    def web_base(self):
        return self.web

    def person_link(self, person_id):
        return f"{self.web}/library/all?q=" + urllib.parse.quote(f"subject:{person_id}")

    # -- HTTP -------------------------------------------------------------- #
    def _open(self, path, params=None, raw=False, auth=True):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "*/*" if raw else "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with netguard.open_url(req, timeout=self.timeout, context=self.ctx) as r:
                return r.read(), r.headers
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code in (401, 403) and auth:
                raise AuthError(f"PhotoPrism rejected the app password (HTTP {e.code}) on {path}",
                                status=e.code, source="PhotoPrism") from None
            raise SourceError(f"GET {path} -> HTTP {e.code}: {detail}", status=e.code, source="PhotoPrism") from None
        except urllib.error.URLError as e:
            raise UnreachableError(f"Could not reach PhotoPrism at {self.web}: {e.reason}", source="PhotoPrism") from None
        except (OSError, http.client.HTTPException) as e:
            raise UnreachableError(f"GET {path} failed: {e}", source="PhotoPrism") from None

    def _json(self, path, params=None):
        payload, headers = self._open(path, params)
        token = headers.get("X-Preview-Token")
        if token:
            self._token = token
        try:
            return json.loads(payload or b"null")
        except ValueError:
            raise SourceError(f"{self.web} did not answer like PhotoPrism") from None

    def _preview_token(self):
        if not self._token:
            cfg = self._json("/config")
            self._token = (cfg or {}).get("previewToken") or "public"
        return self._token

    def _image(self, file_hash, size):
        payload, headers = self._open(f"/t/{file_hash}/{self._preview_token()}/{size}", raw=True, auth=False)
        return payload, (headers.get("Content-Type") or "image/jpeg").split(";")[0]

    # -- server ------------------------------------------------------------ #
    def check(self):
        """The server answers and the app password works. Returns the account's name."""
        sess = self._json("/session")
        user = (sess or {}).get("user") or {}
        self._json("/photos", {"count": 1, "merged": "true"})
        return {"name": user.get("DisplayName") or user.get("Name"), "email": user.get("Email")}

    # -- people ------------------------------------------------------------ #
    def _all_subjects(self):
        out, offset = [], 0
        while True:
            res = self._json("/subjects", {"type": "person", "count": 1000, "offset": offset,
                                           "hidden": "all"}) or []
            out += res
            if len(res) < 1000:
                break
            offset += len(res)
        with self._lock:
            self._subjects = {s["UID"]: s for s in out}
        return out

    def people(self, with_hidden=False):
        """PhotoPrism's people (subjects). They always have a name; birthdays come from
        Paper Folk. Hidden ones only with with_hidden."""
        out = []
        for s in self._all_subjects():
            if s.get("Type", "person") != "person" or s.get("Deleted"):
                continue
            hidden = bool(s.get("Hidden") or s.get("Excluded"))
            if hidden and not with_hidden:
                continue
            out.append({"id": s["UID"], "name": s.get("Name") or "", "birthDate": None,
                        "isHidden": hidden})
        return out

    def face(self, person_id):
        if self._subjects is None or person_id not in self._subjects:
            self._all_subjects()
        s = (self._subjects or {}).get(person_id)
        if not s or not s.get("Thumb"):
            raise SourceError(f"No face picture for {person_id}", status=404)
        return self._image(s["Thumb"], FACE)

    def _photo(self, uid):
        res = self._json(f"/photos/{uid}")
        primary = self._primary(res)
        if primary:
            self._files[uid] = primary
        return res

    @staticmethod
    def _primary(photo):
        files = [f for f in (photo.get("Files") or []) if f.get("MediaType", "image") == "image"
                 or f.get("Primary")]
        f = next((f for f in files if f.get("Primary")), files[0] if files else None)
        if f:
            return {"hash": f["Hash"], "mime": f.get("Mime") or "", "w": f.get("Width") or 0,
                    "h": f.get("Height") or 0, "markers": f.get("Markers")}
        if photo.get("Hash"):  # a search result without Files
            return {"hash": photo["Hash"], "mime": "", "w": photo.get("Width") or 0,
                    "h": photo.get("Height") or 0, "markers": None}
        return None

    def faces(self, asset_id):
        """The named and unnamed faces PhotoPrism found, as Immich face boxes."""
        f = self._primary(self._photo(asset_id)) or {}
        w, h = f.get("w") or 0, f.get("h") or 0
        if not w or not h:
            raise NotSupported("PhotoPrism has no size for that photo")
        out = []
        for m in f.get("markers") or []:
            if m.get("Type") != "face" or m.get("Invalid"):
                continue
            x, y, mw, mh = (float(m.get(k) or 0) for k in ("X", "Y", "W", "H"))
            subj = m.get("SubjUID")
            out.append({"boundingBoxX1": round(x * w), "boundingBoxY1": round(y * h),
                        "boundingBoxX2": round((x + mw) * w), "boundingBoxY2": round((y + mh) * h),
                        "imageWidth": w, "imageHeight": h,
                        "person": {"id": subj, "name": m.get("Name") or ""} if subj else None})
        return out

    # -- photos ------------------------------------------------------------ #
    def _query(self, personIds=None, isFavorite=None, takenBefore=None, takenAfter=None,  # noqa: N803
               albumIds=None, order=None):
        p = {"merged": "true", "photo": "true", "order": {"asc": "oldest", "desc": "newest"}.get(order or "", "newest")}
        if personIds:
            p["subject"] = "&".join(personIds)
        if isFavorite is not None:
            p["favorite"] = "true" if isFavorite else "false"
        # PhotoPrism only takes plain dates here ("2026-01-01"; a time gives HTTP 400). Widen
        # to whole days; _photos then keeps only photos inside the exact times.
        if takenBefore:
            d = dt.date.fromisoformat(takenBefore[:10])
            p["before"] = (d if takenBefore[10:].strip("T0:.Z") == "" else d + dt.timedelta(days=1)).isoformat()
        if takenAfter:
            p["after"] = takenAfter[:10]
        if albumIds:
            if len(albumIds) > 1:
                raise NotSupported("PhotoPrism searches one album at a time")
            p["s"] = albumIds[0]
        return p

    def _convert(self, ph, with_people):
        uid = ph["UID"]
        primary = self._primary(ph)
        if primary:
            self._files[uid] = primary
        out = {"id": uid, "isFavorite": bool(ph.get("Favorite")),
               "localDateTime": _iso(ph.get("TakenAtLocal")) or _iso(ph.get("TakenAt")),
               "fileCreatedAt": _iso(ph.get("TakenAt")) or _iso(ph.get("CreatedAt"))}
        if with_people:
            # Search results carry an empty Markers list even when the photo has faces:
            # only the photo's details have them.
            markers = (self._primary(self._photo(uid)) or {}).get("markers") or []
            seen, people = set(), []
            for m in markers:
                if m.get("Type") == "face" and not m.get("Invalid") and m.get("SubjUID") \
                        and m["SubjUID"] not in seen:
                    seen.add(m["SubjUID"])
                    people.append({"id": m["SubjUID"], "name": m.get("Name") or "",
                                   "birthDate": None, "isHidden": False})
            out["people"] = people
        return out

    def _photos(self, size, params, with_people, after=None, before=None):
        out, offset = [], 0
        while len(out) < size:
            n = min(PAGE, size - len(out))
            res = self._json("/photos", {**params, "count": n, "offset": offset}) or []
            for ph in res:
                if ph.get("Type", "image") not in ("image", "raw", "live"):
                    continue
                taken = _utc(ph.get("TakenAt"))
                if (after and taken and taken < after) or (before and taken and taken >= before):
                    continue
                out.append(self._convert(ph, with_people))
            if len(res) < n:
                break
            offset += len(res)
        return out[:size]

    def search(self, size=200, withPeople=False, **filters):  # noqa: N803
        return self._photos(size, self._query(**filters), withPeople,
                            _utc(filters.get("takenAfter")), _utc(filters.get("takenBefore")))

    def random(self, size=20, withPeople=False, **filters):  # noqa: N803
        params = self._query(**filters)
        params["order"] = "random"
        return self._photos(size, params, withPeople,
                            _utc(filters.get("takenAfter")), _utc(filters.get("takenBefore")))

    def _file(self, asset_id):
        f = self._files.get(asset_id)
        if not f:
            f = self._primary(self._photo(asset_id))
        if not f:
            raise SourceError(f"PhotoPrism has no image file for {asset_id}", status=404)
        return f

    def preview(self, asset_id):
        return self._image(self._file(asset_id)["hash"], PREVIEW)

    def thumbnail(self, asset_id):
        return self._image(self._file(asset_id)["hash"], THUMB)

    def fullsize(self, asset_id):
        """The original if it is a JPEG or PNG (best for print), else PhotoPrism's largest
        rendition."""
        f = self._file(asset_id)
        if f["mime"] in JPEG_LIKE:
            try:
                _payload, headers = self._open("/photos", {"count": 1, "uid": asset_id})
                token = headers.get("X-Download-Token")
                if token:
                    data, h = self._open(f"/dl/{f['hash']}", {"t": token}, raw=True, auth=False)
                    return data, (h.get("Content-Type") or f["mime"]).split(";")[0]
            except (AuthError, UnreachableError):
                raise
            except SourceError:
                pass
        return self._image(f["hash"], FULL)

    # -- albums ------------------------------------------------------------ #
    def albums(self):
        res = self._json("/albums", {"type": "album", "count": 1000, "order": "name"}) or []
        return [{"id": a["UID"], "albumName": a.get("Title") or "", "assetCount": a.get("PhotoCount") or 0}
                for a in res]

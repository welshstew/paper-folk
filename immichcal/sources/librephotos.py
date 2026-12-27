"""LibrePhotos client (standard library and Pillow): Paper Folk's LibrePhotos source.

LibrePhotos (1.5 and later) has people with a birth date, favourites (a rating that
reaches the user's "favorite_min_rating"), user albums and face boxes. It has no API
keys: Paper Folk signs in with the user name and password, gets a JWT access token
(5 minutes) and a refresh token (7 days), and refreshes or signs in again when a call
answers 401. Paper Folk only reads, except set_birthday() with "Also save birthdays in
LibrePhotos" switched on in Settings (off by default).

LibrePhotos cannot search photos by several people, date and favourite at once, so
Paper Folk reads a small index (every photo's date and favourite flag from the sync feed,
and each person's photos from their faces) and searches that. The index is kept for
INDEX_TTL seconds.

Shapes, checked against LibrePhotos 1.8.0 (demo/librephotos):
  person  -> Person {"id": "lp-person-<n>", "name", "birthDate": birth_date, "isHidden": False}
  photo   -> Photo  {"id": <uuid>, "isFavorite", "localDateTime" (from the sync feed's
             timestamp: the date taken as LibrePhotos shows it), ...}
  faces   -> Face   (pixels of the large thumbnail, which is also the preview)
A person's photos are their confirmed faces, plus the faces LibrePhotos suggests for
them at least as surely as the user's "confidence_person" setting.
"""

import base64
import datetime as dt
import hashlib
import http.client
import io
import json
import random as _random
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .base import AuthError, Source, SourceError, UnreachableError
from .. import netguard

PAGE = 1000
INDEX_TTL = 300   # seconds
THUMB = 360
NAME = "LibrePhotos"

_SESSIONS = {}    # (base, user, password hash) -> {"access", "refresh"}
_INDEXES = {}     # (base, user) -> (time, index)
_LOCK = threading.Lock()


def person_id(n):
    return f"lp-person-{n}"


def album_id(n):
    return f"lp-album-{n}"


def _number(value, prefix):
    """LibrePhotos' own number in one of Paper Folk's ids ("lp-person-15" -> 15)."""
    rest = str(value)[len(prefix):] if str(value).startswith(prefix) else ""
    if not rest.isdigit():
        raise SourceError(f"Not a LibrePhotos id: {value}", status=404, source=NAME)
    return int(rest)


def _local(ms):
    """The sync feed's milliseconds as "YYYY-MM-DDTHH:MM:SS" (LibrePhotos keeps the wall
    clock time of the photo as if it were UTC)."""
    if ms is None:
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _bound(value):
    if not value:
        return None
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.replace(tzinfo=None).isoformat(timespec="seconds")


def _jpeg(img, quality=85):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue(), "image/jpeg"


class LibrePhotos(Source):
    kind = "librephotos"
    label = NAME
    features = frozenset({"faces", "favourites", "albums", "birthdays", "random", "save_birthdays"})

    def __init__(self, url, user, password, insecure=False, timeout=60):
        url = url.rstrip("/")
        if url.endswith("/api"):
            url = url[:-4]
        self.web = url
        self.base = url + "/api"
        self.user = (user or "").strip()
        self.password = password or ""
        self.timeout = timeout
        self.ctx = None
        if insecure:
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        pw = hashlib.sha256(self.password.encode()).hexdigest()
        self._skey = (self.base, self.user.casefold(), pw)
        self._ikey = (self.base, self.user.casefold())
        self._sizes = {}  # image hash -> large thumbnail (w, h)

    @property
    def web_base(self):
        return self.web

    def person_link(self, person_id_):
        return f"{self.web}/person/{_number(person_id_, 'lp-person-')}"

    # -- HTTP -------------------------------------------------------------- #
    def _send(self, method, url, body=None, token=None, raw=False):
        headers = {"Accept": "*/*" if raw else "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with netguard.open_url(req, timeout=self.timeout, context=self.ctx) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read()[:600], e.headers
        except urllib.error.URLError as e:
            raise UnreachableError(f"Could not reach LibrePhotos at {self.web}: {e.reason}", source=NAME) from None
        except (OSError, http.client.HTTPException) as e:
            raise UnreachableError(f"{method} {url} failed: {e}", source=NAME) from None

    def _sign_in(self, session):
        """Use the refresh token, or sign in with the password. Returns the access token."""
        if session.get("refresh"):
            st, payload, _ = self._send("POST", self.base + "/auth/token/refresh/", {"refresh": session["refresh"]})
            if st == 200:
                session["access"] = json.loads(payload)["access"]
                return session["access"]
        if not self.user or not self.password:
            raise AuthError("Set your LibrePhotos user name and password in Settings.", status=401, source=NAME)
        st, payload, _ = self._send("POST", self.base + "/auth/token/obtain/",
                                    {"username": self.user, "password": self.password})
        if st in (400, 401):
            raise AuthError("LibrePhotos rejected the user name or password", status=401, source=NAME)
        if st == 429:
            raise AuthError("LibrePhotos refused to sign in: too many wrong passwords. Wait a while, "
                            "then check the password in Settings.", status=429, source=NAME)
        if st != 200:
            raise SourceError(f"Signing in to LibrePhotos -> HTTP {st}", status=st, source=NAME)
        try:
            tokens = json.loads(payload)
        except ValueError:
            raise SourceError(f"{self.web} did not answer like LibrePhotos", source=NAME) from None
        session.update(access=tokens["access"], refresh=tokens.get("refresh"))
        return session["access"]

    def _call(self, method, path, params=None, body=None, raw=False):
        url = (self.web if path.startswith("/media/") else self.base) + path
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        with _LOCK:
            session = _SESSIONS.setdefault(self._skey, {})
        token = session.get("access") or self._sign_in(session)
        st, payload, headers = self._send(method, url, body, token, raw)
        # An expired access token: 401, or 403 with X-Media-Error for the media files.
        if st == 401 or (st == 403 and (headers or {}).get("X-Media-Error") == "authentication"):
            session["access"] = None
            token = self._sign_in(session)       # expired: refresh, or sign in again
            st, payload, headers = self._send(method, url, body, token, raw)
        if st == 401:
            raise AuthError("LibrePhotos rejected the user name or password", status=401, source=NAME)
        if st >= 400:
            raise SourceError(f"{method} {path} -> HTTP {st}: {payload[:200].decode(errors='replace')}",
                              status=st, source=NAME)
        if raw:
            ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
            return payload, {"image/jpg": "image/jpeg"}.get(ctype, ctype)
        try:
            return json.loads(payload or b"null")
        except ValueError:
            raise SourceError(f"{self.web} did not answer like LibrePhotos", source=NAME) from None

    def _pages(self, path, params=None):
        out, page = [], 1
        while True:
            res = self._call("GET", path, {**(params or {}), "page": page, "page_size": PAGE}) or {}
            out += res.get("results") or []
            if not res.get("next"):
                return out
            page += 1

    # -- account ----------------------------------------------------------- #
    def _me(self):
        users = self._pages("/user/")
        me = next((u for u in users if (u.get("username") or "").casefold() == self.user.casefold()), None)
        if me is None:  # signed in with a full name: the token says who
            token = _SESSIONS.get(self._skey, {}).get("access") or ""
            try:
                claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
                me = next((u for u in users if u.get("id") == claims.get("user_id")), None)
            except (IndexError, ValueError):
                me = None
        return me or {}

    def check(self):
        me = self._me()
        name = " ".join(x for x in (me.get("first_name"), me.get("last_name")) if x) or me.get("username") or self.user
        return {"name": name, "email": me.get("email") or None}

    # -- index ------------------------------------------------------------- #
    def _index(self):
        with _LOCK:
            hit = _INDEXES.get(self._ikey)
        if hit and time.time() - hit[0] < INDEX_TTL:
            return hit[1]
        photos, cursor = {}, None
        while True:
            res = self._call("GET", "/sync/photos/", {"page_size": PAGE, **({"cursor": cursor} if cursor else {})})
            for r in res.get("items") or []:
                if r.get("type") != "image" or any(r.get(k) for k in ("hidden", "archived", "in_trashcan", "removed")):
                    continue
                taken = _local(r.get("timestamp")) or _local(r.get("added_on"))
                photos[r["id"]] = {"id": r["id"], "hash": r["image_hash"], "fav": bool(r.get("is_favorite")),
                                   "taken": taken, "pids": set()}
            cursor = res.get("next_cursor")
            if not cursor:
                break
        sure = float(self._me().get("confidence_person") or 0.9)
        people = {}
        for p in self._pages("/persons/"):
            if not (p.get("name") or "").strip():
                continue
            pid = person_id(p["id"])
            people[pid] = p
            faces = self._pages("/faces/", {"person": p["id"], "inferred": "false"})
            faces += [f for f in self._pages("/faces/", {"person": p["id"]})
                      if (f.get("person_label_probability") or 0) >= sure]
            for f in faces:
                if f.get("photo") in photos:
                    photos[f["photo"]]["pids"].add(pid)
        index = {"photos": photos, "people": people, "albums": {},
                 "ordered": sorted(photos.values(), key=lambda x: (x["taken"] or "", x["id"]))}
        with _LOCK:
            _INDEXES[self._ikey] = (time.time(), index)
        return index

    def _album_photos(self, aid):
        idx = self._index()
        if aid not in idx["albums"]:
            res = self._call("GET", f"/albums/user/{_number(aid, 'lp-album-')}/") or {}
            idx["albums"][aid] = {i["id"] for g in res.get("grouped_photos") or [] for i in g.get("items") or []}
        return idx["albums"][aid]

    # -- people ------------------------------------------------------------ #
    def people(self, with_hidden=False):
        out = []
        for p in self._pages("/persons/"):
            name = (p.get("name") or "").strip()
            if name:
                out.append({"id": person_id(p["id"]), "name": name, "birthDate": p.get("birth_date") or None,
                            "isHidden": False})
        return out

    def face(self, person_id_):
        n = _number(person_id_, "lp-person-")
        p = self._call("GET", f"/persons/{n}/") or {}
        if not p.get("face_url"):
            raise SourceError(f"No face picture for {person_id_}", status=404, source=NAME)
        return self._call("GET", p["face_url"], raw=True)

    def set_birthday(self, person_id_, date):
        self._call("PATCH", f"/persons/{_number(person_id_, 'lp-person-')}/", body={"birth_date": date})
        with _LOCK:
            _INDEXES.pop(self._ikey, None)

    # -- photos ------------------------------------------------------------ #
    def _match(self, personIds=None, isFavorite=None, takenBefore=None, takenAfter=None,  # noqa: N803
               albumIds=None, order=None):
        idx = self._index()
        want = set(personIds or ())
        before, after = _bound(takenBefore), _bound(takenAfter)
        in_album = set().union(*(self._album_photos(a) for a in albumIds)) if albumIds else None
        out = []
        for p in idx["ordered"]:
            if want and not want <= p["pids"]:
                continue
            if isFavorite is not None and p["fav"] != bool(isFavorite):
                continue
            if in_album is not None and p["id"] not in in_album:
                continue
            if (after and (p["taken"] or "") < after) or (before and (p["taken"] or "") >= before):
                continue
            out.append(p)
        if (order or "desc") == "desc":
            out.reverse()
        return out

    def _convert(self, p, with_people):
        taken = f"{p['taken']}.000Z" if p["taken"] else None
        out = {"id": p["id"], "isFavorite": p["fav"], "localDateTime": taken, "fileCreatedAt": taken}
        if with_people:
            people = self._index()["people"]
            out["people"] = [{"id": pid, "name": people[pid]["name"], "birthDate": people[pid].get("birth_date"),
                              "isHidden": False} for pid in sorted(p["pids"]) if pid in people]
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
    def _hash(self, asset_id):
        p = self._index()["photos"].get(asset_id)
        if not p:
            raise SourceError(f"No such photo in LibrePhotos: {asset_id}", status=404, source=NAME)
        return p["hash"]

    def _big(self, asset_id):
        """LibrePhotos' large thumbnail (WebP) as a Pillow image; remembers its size."""
        from PIL import Image
        h = self._hash(asset_id)
        data, _ = self._call("GET", f"/media/thumbnails_big/{h}.webp", raw=True)
        img = Image.open(io.BytesIO(data))
        img.load()
        self._sizes[h] = img.size
        return img

    def preview(self, asset_id):
        return _jpeg(self._big(asset_id))

    def thumbnail(self, asset_id):
        img = self._big(asset_id)
        img.thumbnail((THUMB, THUMB))
        return _jpeg(img, 80)

    def fullsize(self, asset_id):
        """The original when it is a JPEG or PNG (best for print), else the large thumbnail."""
        data, _ = self._call("GET", f"/media/photos/{self._hash(asset_id)}", raw=True)
        if data[:3] == b"\xff\xd8\xff":
            return data, "image/jpeg"
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return data, "image/png"
        return self.preview(asset_id)

    def faces(self, asset_id):
        """The named and unnamed faces, in pixels of the large thumbnail."""
        h = self._hash(asset_id)
        detail = self._call("GET", f"/photos/{asset_id}/") or {}
        if h not in self._sizes:
            self._big(asset_id)
        w, ht = self._sizes[h]
        ids = {p["name"]: pid for pid, p in self._index()["people"].items()}
        out = []
        for f in detail.get("people") or []:
            loc = f.get("location") or {}
            if not all(k in loc for k in ("top", "right", "bottom", "left")):
                continue
            name = f.get("name") or ""
            sure = f.get("type") == "user" or (f.get("probability") or 0) >= 0.9
            pid = ids.get(name) if name and sure else None
            out.append({"boundingBoxX1": loc["left"], "boundingBoxY1": loc["top"],
                        "boundingBoxX2": loc["right"], "boundingBoxY2": loc["bottom"],
                        "imageWidth": w, "imageHeight": ht,
                        "person": {"id": pid, "name": name} if pid else None})
        return out

    # -- albums ------------------------------------------------------------ #
    def albums(self):
        return [{"id": album_id(a["id"]), "albumName": a.get("title") or "", "assetCount": a.get("photo_count") or 0}
                for a in self._pages("/albums/user/list/")]

    def album_assets(self, aid):
        return self.search(size=100_000, albumIds=[aid])


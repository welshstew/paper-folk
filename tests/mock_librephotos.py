"""A small mock LibrePhotos API serving the same fictional family as mock_immich.

Shapes follow LibrePhotos 1.8.0 (checked against the demo in demo/librephotos): JWT
sign-in and refresh, the user list, people with a birth date (owner only), the sync
feed of photos, a person's confirmed faces (inferred=false) and suggested faces (the
default), photo details with face boxes in large-thumbnail pixels, user albums, and the
media files (large thumbnail as WebP, the original, the face picture as image/jpg).

Extras for the tests: expire() makes the current access token stale (401, or 403 with
X-Media-Error on media); suggestions holds faces LibrePhotos suggests (photo id, person
number, probability); the feed also has a video and a photo in the trash.

    python tests/mock_librephotos.py --port 2345
"""

import argparse
import datetime as dt
import hashlib
import io
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

from mock_immich import World

USER, PASSWORD = "family", "mock-lp-pass"
W, H = 1440, 1080
PAGE = 4   # small pages, so paging is tested


def _ms(local):
    t = dt.datetime.fromisoformat(local.replace(".000Z", "").replace("Z", ""))
    return int(t.replace(tzinfo=dt.timezone.utc).timestamp() * 1000)


class LPWorld:
    def __init__(self, user=USER, password=PASSWORD, **kw):
        self.user, self.password = user, password
        self.w = World(**kw)
        self.lock = threading.Lock()
        self.requests = []
        self.n = 0
        self.access, self.refresh = set(), set()
        self.people = {}   # number -> person
        for i, p in enumerate((p for p in self.w.people if p["name"]), start=1):
            p["_n"] = i
            self.people[i] = p
        self.by_name = {p["name"]: p for p in self.people.values()}
        self.hashes = {hashlib.md5(a["id"].encode()).hexdigest() + "1": a for a in self.w.assets}
        self.hash_of = {a["id"]: h for h, a in self.hashes.items()}
        self.albums = {i: al for i, al in enumerate(self.w.albums, start=1)}
        self.suggestions = []   # (photo id, person number, probability)
        self.extra_rows = [     # a video and a photo in the trash: never shown
            {"id": "11111111-1111-4111-8111-111111111111", "type": "video", "in_trashcan": False},
            {"id": "22222222-2222-4222-8222-222222222222", "type": "image", "in_trashcan": True},
        ]

    def token(self, kind):
        with self.lock:
            self.n += 1
            t = f"{kind}-{self.n}"
            (self.access if kind == "acc" else self.refresh).add(t)
            return t

    def expire(self):
        with self.lock:
            self.access.clear()

    def rows(self):
        out = []
        for a in self.w.assets:
            out.append({"id": a["id"], "image_hash": self.hash_of[a["id"]], "owner_id": 1,
                        "timestamp": _ms(a["localDateTime"]), "added_on": 1797284500052,
                        "last_modified": 1797284500366, "type": "video" if a["type"] == "VIDEO" else "image",
                        "rating": 4 if a["isFavorite"] else 0, "is_favorite": a["isFavorite"], "hidden": False,
                        "archived": False, "in_trashcan": False, "removed": False, "is_public": False})
        for r in self.extra_rows:
            out.append({"image_hash": "x" + r["id"][:8], "owner_id": 1, "timestamp": 1600000000000,
                        "added_on": 1600000000000, "last_modified": 1600000000000, "rating": 0,
                        "is_favorite": False, "hidden": False, "archived": False, "removed": False,
                        "is_public": False, **r})
        return out

    def person(self, p):
        return {"name": p["name"], "face_url": f"/media/faces/{p['_n']}_face.jpg", "face_count": 3,
                "face_photo_url": "", "video": False, "id": p["_n"], "group_ids": [],
                "birth_date": p["birthDate"]}

    def faces_of(self, n, inferred):
        p = self.people[n]
        if inferred:
            return [{"id": 9000 + i, "photo": pid, "photo_image_hash": self.hash_of.get(pid, ""),
                     "person_label_probability": prob, "face_url": "", "image": "", "timestamp": None,
                     "video_time": None}
                    for i, (pid, pn, prob) in enumerate(self.suggestions) if pn == n]
        return [{"id": i, "photo": a["id"], "photo_image_hash": self.hash_of[a["id"]],
                 "person_label_probability": 0.0, "face_url": "", "image": "", "timestamp": None,
                 "video_time": None}
                for i, a in enumerate(self.w.assets) if p["id"] in {x["id"] for x in a["people"]}]

    def detail(self, a):
        people = []
        for f in self.w.faces(a):
            p = f["person"]
            people.append({"name": p["name"] if p else "", "type": "user" if p else "unknown",
                           "probability": 1 if p else 0,
                           "location": {"top": f["boundingBoxY1"], "bottom": f["boundingBoxY2"],
                                        "left": f["boundingBoxX1"], "right": f["boundingBoxX2"]},
                           "face_url": "", "face_id": 1, "video_time": None})
        return {"id": a["id"], "image_hash": self.hash_of[a["id"]], "image_path": [f"/data/{a['_label']}.jpg"],
                "rating": 4 if a["isFavorite"] else 0, "width": W, "height": H, "people": people}

    def image(self, a, size, fmt):
        if a["_label"] in self.w.photos:
            img = Image.open(io.BytesIO(self.w.real_jpeg(self.w.photos[a["_label"]], size)))
        else:
            img = Image.open(io.BytesIO(self.w.jpeg(a["_colour"], size, a["_label"], face=True)))
        buf = io.BytesIO()
        img.save(buf, fmt, quality=85)
        return buf.getvalue()


def _page(items, q, base):
    page, size = int(q.get("page", 1)), min(int(q.get("page_size", PAGE)), PAGE)
    chunk = items[(page - 1) * size: page * size]
    nxt = f"{base}?page={page + 1}" if page * size < len(items) else None
    return {"count": len(items), "next": nxt, "previous": None, "results": chunk,
            "page": page, "page_size": size, "num_pages": -(-len(items) // size)}


def make_handler(world: LPWorld):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, payload, ctype="application/json", headers=None):
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _err(self, code, msg, field="detail", ecode="invalid"):
            return self._send(code, {"errors": [{"field": field, "message": msg, "code": ecode}]})

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _authed(self):
            auth = self.headers.get("Authorization") or ""
            return auth.startswith("Bearer ") and auth[7:] in world.access

        def _route(self, method):
            u = urllib.parse.urlparse(self.path)
            path, q = u.path, dict(urllib.parse.parse_qsl(u.query))
            with world.lock:
                world.requests.append(f"{method} {path}")
            if method == "POST" and path == "/api/auth/token/obtain/":
                b = self._body()
                if (b.get("username") or "").casefold() != world.user or b.get("password") != world.password:
                    return self._err(401, "No active account found with the given credentials",
                                     ecode="no_active_account")
                return self._send(200, {"refresh": world.token("ref"), "access": world.token("acc")})
            if method == "POST" and path == "/api/auth/token/refresh/":
                if self._body().get("refresh") not in world.refresh:
                    return self._err(401, "Token is invalid", ecode="token_not_valid")
                return self._send(200, {"access": world.token("acc")})

            if path.startswith("/media/"):
                if not self._authed():
                    return self._send(403, b"", "text/plain", {"X-Media-Error": "authentication"})
                parts = path.split("/")[2:]
                if parts[0] == "faces":
                    p = world.people.get(int(parts[1].split("_")[0]))
                    if not p:
                        return self._send(404, b"", "text/plain")
                    a = next(a for a in world.w.assets if p["id"] in {x["id"] for x in a["people"]})
                    return self._send(200, world.image(a, (224, 224), "JPEG"), "image/jpg")
                a = world.hashes.get(parts[1].split(".")[0])
                if not a:
                    return self._send(404, b"", "text/plain")
                if parts[0] == "thumbnails_big":
                    return self._send(200, world.image(a, (W, H), "WEBP"), "image/webp")
                if parts[0] == "photos":
                    return self._send(200, world.image(a, (2400, 1800), "JPEG"), "application/octet-stream")
                return self._send(404, b"", "text/plain")

            if not self._authed():
                return self._err(401, "Given token not valid for any token type", ecode="token_not_valid")
            parts = path.strip("/").split("/")[1:]   # drop "api"
            if method == "GET" and parts == ["user"]:
                return self._send(200, _page([{"id": 1, "username": world.user, "first_name": "Test",
                                               "last_name": "User", "email": "test@example.com",
                                               "confidence_person": 0.9, "favorite_min_rating": 4}], q, path))
            if method == "GET" and parts == ["persons"]:
                return self._send(200, _page([world.person(p) for p in world.people.values()], q, path))
            if len(parts) == 2 and parts[0] == "persons":
                p = world.people.get(int(parts[1]))
                if not p:
                    return self._err(404, "Not found.", ecode="not_found")
                if method == "PATCH":
                    b = self._body()
                    if "birth_date" in b:
                        p["birthDate"] = b["birth_date"]
                return self._send(200, world.person(p))
            if method == "GET" and parts == ["sync", "photos"]:
                rows = world.rows()
                start, size = int(q.get("cursor") or 0), min(int(q.get("page_size", PAGE)), PAGE)
                chunk = rows[start: start + size]
                nxt = str(start + size) if start + size < len(rows) else None
                return self._send(200, {"v": 2, "items": chunk, "next_cursor": nxt, "resume_cursor": "r",
                                        "tombstones": [], "total": len(rows), "server_time": "now"})
            if method == "GET" and parts == ["faces"]:
                n = int(q.get("person", 0))
                if n not in world.people:
                    return self._send(200, _page([], q, path))
                return self._send(200, _page(world.faces_of(n, q.get("inferred") != "false"), q, path))
            if method == "GET" and len(parts) == 2 and parts[0] == "photos":
                a = world.w.by_id.get(parts[1])
                return self._send(200, world.detail(a)) if a else self._err(404, "Not found.", ecode="not_found")
            if method == "GET" and parts == ["albums", "user", "list"]:
                return self._send(200, _page([{"id": i, "title": al["albumName"], "photo_count": len(al["_assets"])}
                                              for i, al in world.albums.items()], q, path))
            if method == "GET" and len(parts) == 3 and parts[:2] == ["albums", "user"]:
                al = world.albums.get(int(parts[2]))
                if not al:
                    return self._err(404, "Not found.", ecode="not_found")
                return self._send(200, {"id": int(parts[2]), "title": al["albumName"], "grouped_photos": [
                    {"date": None, "location": "", "items": [{"id": a["id"], "image_hash": world.hash_of[a["id"]]}
                                                             for a in al["_assets"]]}]})
            return self._err(404, f"Cannot {method} {path}", ecode="not_found")

        def do_GET(self):  # noqa: N802
            self._route("GET")

        def do_POST(self):  # noqa: N802
            self._route("POST")

        def do_PATCH(self):  # noqa: N802
            self._route("PATCH")

    return Handler


class MockLibrePhotos:
    def __init__(self, host="127.0.0.1", port=0, **kw):
        self.world = LPWorld(**kw)
        self.server = ThreadingHTTPServer((host, port), make_handler(self.world))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=2345)
    args = ap.parse_args()
    with MockLibrePhotos(port=args.port) as m:
        print(f"Mock LibrePhotos on {m.url} (user {USER}, password {PASSWORD})")
        m.thread.join()

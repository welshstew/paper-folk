"""A small mock PhotoPrism API serving the same fictional family as mock_immich.

Shapes follow PhotoPrism release 261029 (checked against the demo in
demo/photoprism): subjects, merged photo search with Files and Markers, photo
details, albums, the cookie-free thumbnail URLs with a preview token, and the
download token. People have no birthdays (PhotoPrism has none) and unnamed people
are left out (PhotoPrism only makes subjects for named faces).

    python tests/mock_photoprism.py --port 2342 --key demo-pass
"""

import argparse
import json
import random
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mock_immich import World

APP_PASSWORD = "mock-app-pass"
PREVIEW_TOKEN = "prev1234"
DOWNLOAD_TOKEN = "dl5678"
W, H = 1440, 1080


def pp_uid(prefix, old):
    """PhotoPrism-style UID: a type letter, then 15 lower-case letters and digits."""
    import hashlib
    h = hashlib.sha1(old.encode()).hexdigest()
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    return prefix + "".join(alphabet[int(h[i:i + 2], 16) % 36] for i in range(0, 30, 2))


class PPWorld:
    def __init__(self, key=APP_PASSWORD, **kw):
        self.key = key
        self.w = World(**kw)
        # Real PhotoPrism ids are not UUIDs: swap them in, so the app is tested with them.
        for p in self.w.people:
            p["id"] = pp_uid("j", p["id"])
        for a in self.w.assets:
            a["id"] = pp_uid("p", a["id"])
            a["people"] = [{"id": next(q["id"] for q in self.w.people if q["name"] == x["name"]),
                            "name": x["name"]} for x in a["people"]]
        for al in self.w.albums:
            al["id"] = pp_uid("a", al["id"])
        self.w.by_id = {a["id"]: a for a in self.w.assets}
        self.w.person_by_id = {p["id"]: p for p in self.w.people}
        self.requests = []
        self.lock = threading.Lock()
        self.subjects = [p for p in self.w.people if p["name"]]
        self.by_hash = {self.hash(a): a for a in self.w.assets}

    @staticmethod
    def hash(a):
        return ("h" + a["id"].replace("-", ""))[:40]

    def subject(self, p):
        thumb = next((self.hash(a) for a in self.w.assets if p in [q for q in self.w.people if q["id"] in
                     {x["id"] for x in a["people"]}]), "")
        return {"UID": p["id"], "Type": "person", "Src": "marker", "Slug": p["name"].lower().replace(" ", "-"),
                "Name": p["name"], "Favorite": False, "Hidden": p["isHidden"], "Private": False,
                "Excluded": False, "FileCount": 8, "PhotoCount": 8, "Thumb": thumb,
                "CreatedAt": "2026-01-01T00:00:00Z", "UpdatedAt": "2026-01-01T00:00:00Z"}

    def markers(self, a):
        out = []
        for i, f in enumerate(self.w.faces(a)):
            p = f["person"]
            x1, y1, x2, y2 = (f["boundingBoxX1"] / W, f["boundingBoxY1"] / H,
                              f["boundingBoxX2"] / W, f["boundingBoxY2"] / H)
            out.append({"UID": f"m{a['id'][:12]}{i}", "FileUID": "f" + a["id"][:15], "Type": "face",
                        "Src": "image", "Name": p["name"] if p else "", "Invalid": False,
                        "Review": False, "SubjUID": p["id"] if p else "", "SubjSrc": "manual" if p else "",
                        "FaceID": "", "X": round(x1, 4), "Y": round(y1, 4), "W": round(x2 - x1, 4),
                        "H": round(y2 - y1, 4), "Q": 50, "Size": 160, "Score": 100, "Thumb": ""})
        return out

    def photo(self, a, with_markers=True):
        t = a["localDateTime"].replace(".000Z", "Z")
        f = {"UID": "f" + a["id"][:15], "PhotoUID": a["id"], "Name": a["_label"] + ".jpg", "Root": "/",
             "Hash": self.hash(a), "Primary": True, "FileType": "jpg", "MediaType": "image",
             "Mime": "image/jpeg", "Width": W, "Height": H, "Orientation": 1}
        f["Markers"] = self.markers(a) if with_markers else []   # empty in search results
        return {"ID": a["id"], "UID": a["id"], "Type": "video" if a["type"] == "VIDEO" else "image",
                "TakenAt": t, "TakenAtLocal": t, "TakenSrc": "manual", "Title": a["_label"],
                "Favorite": a["isFavorite"], "Private": False, "FileName": a["_label"] + ".jpg",
                "Hash": self.hash(a), "Width": W, "Height": H, "Merged": True, "Files": [f],
                "CreatedAt": t}

    def search(self, q):
        items = list(self.w.assets)
        if q.get("subject"):
            want = set(q["subject"].split("&"))
            items = [a for a in items if want <= {p["id"] for p in a["people"]}]
        if q.get("favorite") in ("true", "false"):
            items = [a for a in items if a["isFavorite"] == (q["favorite"] == "true")]
        if q.get("s"):
            al = next((x for x in self.w.albums if x["id"] == q["s"]), None)
            ids = {x["id"] for x in al["_assets"]} if al else set()
            items = [a for a in items if a["id"] in ids]
        if q.get("photo") == "true":
            items = [a for a in items if a["type"] == "IMAGE"]
        for k in ("before", "after"):   # like release 261029: plain dates only
            if q.get(k) and len(q[k]) != 10:
                raise ValueError(k)
        if q.get("before"):
            items = [a for a in items if a["localDateTime"][:10] < q["before"]]
        if q.get("after"):
            items = [a for a in items if a["localDateTime"][:10] >= q["after"]]
        if q.get("uid"):
            items = [a for a in items if a["id"] == q["uid"]]
        order = q.get("order", "newest")
        if order == "random":
            random.Random(json.dumps(q, sort_keys=True)).shuffle(items)
        elif order in ("newest", "oldest"):
            items.sort(key=lambda a: a["localDateTime"], reverse=order == "newest")
        return items


def make_handler(world: PPWorld):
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

        def do_GET(self):  # noqa: N802
            u = urllib.parse.urlparse(self.path)
            path, q = u.path, dict(urllib.parse.parse_qsl(u.query))
            with world.lock:
                world.requests.append(f"GET {path}")
            parts = path.strip("/").split("/")[2:]  # drop "api/v1"
            # Cookie-free media URLs: authorised by the token in the URL.
            if parts[:1] == ["t"] and len(parts) == 4:
                a = world.by_hash.get(parts[1])
                if parts[2] != PREVIEW_TOKEN or not a:
                    return self._send(403 if a else 404, b"", "image/svg+xml")
                size = parts[3]
                dims = (224, 224) if size.startswith("tile_") else \
                    {"fit_720": (720, 540), "fit_1920": (1440, 1080)}.get(size, (2400, 1800))
                if a["_label"] in world.w.photos:
                    return self._send(200, world.w.real_jpeg(world.w.photos[a["_label"]], dims,
                                                             size.startswith("tile_")), "image/jpeg")
                return self._send(200, world.w.jpeg(a["_colour"], dims, a["_label"], face=True), "image/jpeg")
            if parts[:1] == ["dl"] and len(parts) == 2:
                a = world.by_hash.get(parts[1])
                if q.get("t") != DOWNLOAD_TOKEN or not a:
                    return self._send(403, {"error": "Forbidden"})
                return self._send(200, world.w.jpeg(a["_colour"], (3000, 2250), a["_label"], face=True),
                                  "image/jpeg")
            if self.headers.get("Authorization") != f"Bearer {world.key}":
                return self._send(401, {"error": "Unauthorized"})
            hdr = {"X-Preview-Token": PREVIEW_TOKEN, "X-Download-Token": DOWNLOAD_TOKEN}
            if parts == ["session"]:
                return self._send(200, {"user": {"UID": "u1", "Name": "admin", "DisplayName": "Test User",
                                                 "Email": "test@example.com"}}, headers=hdr)
            if parts == ["config"]:
                return self._send(200, {"previewToken": PREVIEW_TOKEN, "downloadToken": DOWNLOAD_TOKEN})
            if parts == ["subjects"]:
                subs = [world.subject(p) for p in world.subjects]
                if q.get("hidden") not in ("all", "yes", "true"):
                    subs = [s for s in subs if not s["Hidden"]]
                n, off = int(q.get("count", 100)), int(q.get("offset", 0))
                return self._send(200, subs[off:off + n], headers={"X-Count": str(len(subs[off:off + n]))})
            if parts == ["photos"]:
                try:
                    items = world.search(q)
                except ValueError:
                    return self._send(400, {"code": 400, "error": "Unable to do that"})
                n, off = int(q.get("count", 100)), int(q.get("offset", 0))
                chunk = items[off:off + n]
                return self._send(200, [world.photo(a, with_markers=False) for a in chunk],
                                  headers={**hdr, "X-Count": str(len(chunk)), "X-Limit": str(n)})
            if len(parts) == 2 and parts[0] == "photos":
                a = world.w.by_id.get(parts[1])
                if not a:
                    return self._send(404, {"error": "Photo not found"})
                return self._send(200, world.photo(a))
            if parts == ["albums"]:
                return self._send(200, [{"UID": al["id"], "Title": al["albumName"], "Type": "album",
                                         "PhotoCount": al["assetCount"]} for al in world.w.albums])
            return self._send(404, {"error": f"Cannot GET {path}"})

    return Handler


class MockPhotoPrism:
    def __init__(self, host="127.0.0.1", port=0, **kw):
        self.world = PPWorld(**kw)
        self.server = ThreadingHTTPServer((host, port), make_handler(self.world))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://{self.server.server_address[0]}:{self.server.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=2342)
    ap.add_argument("--key", default=APP_PASSWORD)
    a = ap.parse_args()
    m = MockPhotoPrism(port=a.port, key=a.key)
    print(f"Mock PhotoPrism on {m.url} (app password {a.key})")
    m.server.serve_forever()

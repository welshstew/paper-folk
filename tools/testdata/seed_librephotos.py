#!/usr/bin/env python3
"""Load the fictional test family into the demo LibrePhotos (demo/librephotos/compose.yml).

The family's photos are mounted read-only as LibrePhotos' photo folder. This script:
  1. makes the first account (demo-admin, with a new password saved in the git-ignored
     demo/librephotos/.secrets.json), sets its photo folder and scans it;
  2. sets each photo's date taken, favourite flag and album from
     tests/assets/family/manifest.json;
  3. adds the named faces from tests/assets/family/faces.json (LibrePhotos' "add a face"
     with the box), which makes the people;
  4. sets each person's birth date from the manifest (LibrePhotos has a birth date field).

Safe to re-run: faces and albums that are already there are kept.

    python tools/testdata/seed_librephotos.py [--url http://localhost:2345]
"""

import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAMILY = os.path.join(ROOT, "tests", "assets", "family")
SECRETS = os.path.join(ROOT, "demo", "librephotos", ".secrets.json")
FOLDER = "/data"


class Client:
    def __init__(self, url):
        self.url = url.rstrip("/") + "/api"
        self.token = None

    def req(self, method, path, body=None, ok=(200, 201, 204)):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        r = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(r, timeout=300) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return e.code, None
            return e.code, e.read()[:400]

    def must(self, method, path, body=None):
        st, res = self.req(method, path, body)
        if st >= 400:
            sys.exit(f"{method} {path} -> HTTP {st}: {res!r}")
        return res

    def login(self, sec):
        self.token = None
        self.token = self.must("POST", "/auth/token/obtain/",
                               {"username": sec["username"], "password": sec["password"]})["access"]


def load_secrets():
    try:
        with open(SECRETS, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_secrets(sec):
    fd = os.open(SECRETS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(sec, f)


def all_photos(c):
    items, cursor = [], None
    while True:
        res = c.must("GET", "/sync/photos/?page_size=1000" + (f"&cursor={cursor}" if cursor else ""))
        items += res["items"]
        cursor = res.get("next_cursor")
        if not cursor:
            return items


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:2345")
    args = ap.parse_args()
    manifest = json.load(open(os.path.join(FAMILY, "manifest.json"), encoding="utf-8"))
    faces = json.load(open(os.path.join(FAMILY, "faces.json"), encoding="utf-8"))
    c = Client(args.url)

    # -- account and scan ------------------------------------------------------
    sec = load_secrets()
    first = c.must("GET", "/firsttimesetup/").get("isFirstTimeSetup")
    if first:
        sec = {"username": "demo-admin", "password": secrets.token_urlsafe(18)}
        c.must("POST", "/user/", {"username": sec["username"], "first_name": "Demo", "last_name": "Admin",
                                  "password": sec["password"]})
        save_secrets(sec)
        print("Made the account demo-admin (password in demo/librephotos/.secrets.json)")
    elif not sec.get("password"):
        sys.exit("This demo LibrePhotos was set up elsewhere; delete it (compose down -v) and re-run.")
    c.login(sec)
    me = next(u for u in c.must("GET", "/user/")["results"] if u["username"] == sec["username"])
    if me.get("scan_directory") != FOLDER:
        c.must("PATCH", f"/manage/user/{me['id']}/", {"scan_directory": FOLDER})
    want = len(manifest["assets"])
    if len(all_photos(c)) < want:
        c.must("POST", "/scanphotos/", {})
        print("Scanning", end="", flush=True)
        for _ in range(120):
            time.sleep(5)
            print(".", end="", flush=True)
            if len(all_photos(c)) >= want:
                break
        print()
    rows = all_photos(c)
    by_file = {}
    for r in rows:
        p = c.must("GET", f"/photos/{r['id']}/")
        by_file[os.path.basename(p["image_path"][0])] = p
    print(f"{len(by_file)} photos in LibrePhotos")

    # -- dates, favourites, album ---------------------------------------------
    for a in manifest["assets"]:
        p = by_file.get(os.path.basename(a["file"]))
        if not p:
            print("  not scanned:", a["file"])
            continue
        c.must("POST", "/photosedit/datetime/", {"image_hashes": [p["image_hash"]], "mode": "set",
                                                 "datetime": a["taken"].rstrip("Z")})
    favs = [by_file[os.path.basename(a["file"])]["image_hash"] for a in manifest["assets"]
            if a["favourite"] and os.path.basename(a["file"]) in by_file]
    c.must("POST", "/photosedit/favorite/", {"image_hashes": favs, "favorite": True})
    albums = {}
    for a in manifest["assets"]:
        if a["album"] and os.path.basename(a["file"]) in by_file:
            albums.setdefault(a["album"], []).append(by_file[os.path.basename(a["file"])]["id"])
    have = {x["title"] for x in c.must("GET", "/albums/user/list/")["results"]}
    for title, ids in albums.items():
        if title not in have:
            c.must("POST", "/albums/user/edit/", {"title": title, "photos": ids})
    print(f"Dates set, {len(favs)} favourites, albums: {', '.join(albums) or 'none'}")

    # -- faces and people -----------------------------------------------------
    added = 0
    for a in manifest["assets"]:
        p = by_file.get(os.path.basename(a["file"]))
        if not p:
            continue
        for f in faces.get(a["key"], []):
            if not f["name"]:
                continue
            x1, y1, x2, y2 = f["box"]
            st, _ = c.req("POST", "/addface/", {"person_name": f["name"], "photo": p["id"],
                                                "box": {"top": y1, "right": x2, "bottom": y2, "left": x1}})
            if st == 201:
                added += 1
            elif st != 409:  # 409: that face is there already
                sys.exit(f"addface on {a['file']} -> HTTP {st}")
    born = {p["name"]: p["born"] for p in manifest["people"] if p.get("born")}
    people = c.must("GET", "/persons/?page_size=1000")["results"]
    for person in people:
        if person["name"] in born and person.get("birth_date") != born[person["name"]]:
            c.must("PATCH", f"/persons/{person['id']}/", {"birth_date": born[person["name"]]})
    print(f"Added {added} faces; {len(people)} people, birth dates set from the manifest")


if __name__ == "__main__":
    main()

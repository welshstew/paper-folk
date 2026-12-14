#!/usr/bin/env python3
"""Load the fictional test family into the demo PhotoPrism (demo/photoprism/compose.yml).

The family's photos are mounted read-only as PhotoPrism's originals. This script:
  1. signs in as the demo admin and indexes the originals (PhotoPrism finds the faces);
  2. sets each photo's date taken, favourite flag and album from
     tests/assets/family/manifest.json;
  3. names the faces PhotoPrism found, by matching each face box to the boxes in
     tests/assets/family/faces.json (PhotoPrism then makes the people, "subjects");
  4. prints an app password for Paper Folk (Settings → Photo source → PhotoPrism).

PhotoPrism has no birthdays: set them on Paper Folk's Birthdays page, or import
tests/assets/family's people from a contacts file. Safe to re-run.

    python tools/testdata/seed_photoprism.py [--url http://localhost:2343]
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAMILY = os.path.join(ROOT, "tests", "assets", "family")
USER, PASSWORD = "admin", "demo-only-password"   # demo only, see the compose file
CONTAINER = "photoprism_demo"


class Client:
    def __init__(self, url):
        self.url = url.rstrip("/") + "/api/v1"
        self.token = None

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["X-Auth-Token"] = self.token
        r = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(r, timeout=300) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {e.read()[:300]!r}") from None
        return json.loads(raw) if raw[:1] in (b"{", b"[") else raw

    def login(self):
        res = self.req("POST", "/session", {"username": USER, "password": PASSWORD})
        self.token = res.get("access_token") or res.get("id")


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def all_photos(c):
    out, offset = [], 0
    while True:
        res = c.req("GET", f"/photos?count=500&offset={offset}&merged=true") or []
        out += res
        if len(res) < 500:
            return out
        offset += len(res)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:2343")
    ap.add_argument("--no-index", action="store_true", help="skip indexing (already done)")
    args = ap.parse_args()
    manifest = json.load(open(os.path.join(FAMILY, "manifest.json"), encoding="utf-8"))
    faces = json.load(open(os.path.join(FAMILY, "faces.json"), encoding="utf-8"))
    by_file = {os.path.basename(a["file"]): a for a in manifest["assets"]}

    c = Client(args.url)
    for _ in range(60):
        try:
            c.login()
            break
        except (urllib.error.URLError, ConnectionError, SystemExit):
            time.sleep(2)
    else:
        sys.exit(f"PhotoPrism at {args.url} isn't answering. Is the demo running?")

    if not args.no_index:
        print("Indexing the originals (finds the faces; a few minutes)…")
        c.req("POST", "/index", {"path": "/", "rescan": False, "cleanup": False})
        # Indexing through the API (release 261029) does not run face detection on these
        # photos; the faces command does.
        print("Finding faces…")
        subprocess.run(["podman", "exec", CONTAINER, "photoprism", "faces", "index"],
                       capture_output=True, timeout=1800, check=True)

    photos = all_photos(c)
    print(f"{len(photos)} photos in PhotoPrism")
    albums = {}
    named = 0
    for ph in photos:
        name = os.path.basename(ph.get("FileName") or "")
        a = by_file.get(name)
        if not a:
            continue
        taken = a["taken"]
        c.req("PUT", f"/photos/{ph['UID']}", {
            "TakenAt": taken, "TakenAtLocal": taken, "TakenSrc": "manual",
            "TimeZone": "UTC", "Title": a["key"], "TitleSrc": "manual"})
        if a.get("favourite") and not ph.get("Favorite"):
            c.req("POST", f"/photos/{ph['UID']}/like")
        if a.get("album"):
            albums.setdefault(a["album"], []).append(ph["UID"])
        detail = c.req("GET", f"/photos/{ph['UID']}")
        want = faces.get(a["key"], [])
        for f in detail.get("Files") or []:
            for m in f.get("Markers") or []:
                if m.get("Type") != "face" or m.get("Invalid"):
                    continue
                box = (m["X"], m["Y"], m["X"] + m["W"], m["Y"] + m["H"])
                best = max(want, key=lambda w: iou(box, w["box"]), default=None)
                if best and best.get("name") and iou(box, best["box"]) > 0.3 and m.get("Name") != best["name"]:
                    c.req("PUT", f"/markers/{m['UID']}", {"Name": best["name"], "SubjSrc": "manual"})
                    named += 1
    print(f"Named {named} faces")
    existing = {a["Title"]: a["UID"] for a in c.req("GET", "/albums?count=1000&type=album") or []}
    for title, uids in albums.items():
        auid = existing.get(title) or c.req("POST", "/albums", {"Title": title})["UID"]
        c.req("POST", f"/albums/{auid}/photos", {"photos": uids})
    print(f"Albums: {', '.join(albums) or 'none'}")

    hidden = {p["name"] for p in manifest["people"] if p.get("hidden")}
    for s in c.req("GET", "/subjects?type=person&count=1000") or []:
        if s.get("Name") in hidden and not s.get("Hidden"):
            c.req("PUT", f"/subjects/{s['UID']}", {"Hidden": True})
    print(f"People: {len(c.req('GET', '/subjects?type=person&count=1000') or [])}")

    try:
        out = subprocess.run(["podman", "exec", CONTAINER, "photoprism", "auth", "add", "-n", "Paper Folk",
                              "-s", "*", "-e", "-1", USER], capture_output=True, text=True, timeout=60)
        print("\nApp password for Paper Folk (Settings → Photo source → PhotoPrism); a new one each run:")
        print(out.stdout.strip() or out.stderr.strip())
    except (OSError, subprocess.TimeoutExpired):
        print("\nMake an app password in PhotoPrism: Settings → Account → Apps and Devices.")


if __name__ == "__main__":
    main()

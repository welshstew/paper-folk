"""Save the face boxes the demo Immich found in the test family photos.

The mock Immich (tests/mock_immich.py) serves them from GET /faces, so face framing can be
tested and screenshotted without running Immich. Run after seed_immich.py, once Immich's
face detection has finished:

    python tools/testdata/export_faces.py [--url http://127.0.0.1:2284]

Writes tests/assets/family/faces.json: {photo key from manifest.json: [{"name", "box": [x1, y1, x2, y2]}]},
with the box in fractions of the photo's width and height.
"""

import argparse
import json
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAMILY = os.path.join(ROOT, "tests", "assets", "family")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:2284")
    a = ap.parse_args()
    with open(os.path.join(ROOT, "demo", "immich", ".secrets.json"), encoding="utf-8") as f:
        key = json.load(f)["app_key"]

    def call(path, body=None):
        req = urllib.request.Request(a.url.rstrip("/") + "/api" + path,
                                     data=json.dumps(body).encode() if body else None,
                                     headers={"x-api-key": key, "Content-Type": "application/json"},
                                     method="POST" if body else "GET")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    assets, page = [], 1
    while page:
        res = call("/search/metadata", {"size": 1000, "page": page, "type": "IMAGE"})["assets"]
        assets += res["items"]
        page = int(res["nextPage"]) if res.get("nextPage") else None

    with open(os.path.join(FAMILY, "manifest.json"), encoding="utf-8") as f:
        keys = {os.path.basename(x["file"]): x["key"] for x in json.load(f)["assets"]}
    out = {}
    for asset in assets:
        faces = call(f"/faces?id={asset['id']}")
        if not faces:
            continue
        out[keys.get(asset["originalFileName"], os.path.splitext(asset["originalFileName"])[0])] = [
            {"name": (f.get("person") or {}).get("name") or "",
             "box": [round(f["boundingBoxX1"] / f["imageWidth"], 4), round(f["boundingBoxY1"] / f["imageHeight"], 4),
                     round(f["boundingBoxX2"] / f["imageWidth"], 4), round(f["boundingBoxY2"] / f["imageHeight"], 4)]}
            for f in faces]
    path = os.path.join(FAMILY, "faces.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(out.items())), f, indent=1)
        f.write("\n")
    print(f"{sum(len(v) for v in out.values())} faces in {len(out)} of {len(assets)} photos -> {os.path.relpath(path, ROOT)}")


if __name__ == "__main__":
    main()

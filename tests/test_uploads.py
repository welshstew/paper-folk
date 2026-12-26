"""Photos uploaded to Paper Folk (Photo source: Upload to Paper Folk): the library, faces
named by tapping, the storage limit, the API and a calendar made from uploads."""

import io
import random

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from immichcal.sources import make_source
from immichcal.sources.uploads import QuotaError, Uploads
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service

YEAR = 2027


def jpeg(seed, size=(640, 480), taken="2021:07:14 15:30:00", orientation=None):
    """A small made-up photo (no real people), with EXIF date taken and orientation."""
    rnd = random.Random(seed)
    img = Image.new("RGB", size, tuple(rnd.randrange(60, 200) for _ in range(3)))
    d = ImageDraw.Draw(img)
    for _ in range(6):
        x, y = rnd.randrange(size[0]), rnd.randrange(size[1])
        d.ellipse((x, y, x + 60, y + 60), fill=tuple(rnd.randrange(256) for _ in range(3)))
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[0x9003] = taken
    if orientation:
        exif[0x0112] = orientation
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85, exif=exif)
    return buf.getvalue()


@pytest.fixture
def up(tmp_path):
    return Uploads(str(tmp_path / "uploads"), quota_mb=1)


def test_library_people_photos_and_faces(up):
    assert make_source("uploads", up.root, None).kind == "uploads"
    alice, bob = up.add_person("Alice Smith"), up.add_person("  Bob   Smith ")
    with pytest.raises(ValueError):
        up.add_person("alice smith")                  # names are unique, any case
    assert [p["name"] for p in up.people()] == ["Alice Smith", "Bob Smith"]

    a, entry, new = up.add_photo(jpeg(1), "beach.jpg")
    assert new and entry["taken"] == "2021-07-14T15:30:00" and (entry["w"], entry["h"]) == (640, 480)
    assert up.add_photo(jpeg(1), "copy.jpg")[2] is False      # the same bytes are kept once
    # Turned in the camera (EXIF orientation 6): sizes are of the upright photo.
    b, entry, _ = up.add_photo(jpeg(2, orientation=6, taken="2023:03:22 10:00:00"), "turned.jpg")
    assert (entry["w"], entry["h"]) == (480, 640)
    with pytest.raises(ValueError):
        up.add_photo(b"not a photo", "x.heic")

    up.update_photo(a, faces=[{"box": [0.1, 0.2, 0.3, 0.5], "person": alice},
                              {"box": [0.6, 0.2, 0.8, 0.5], "person": bob}])
    up.update_photo(b, faces=[{"box": [0.2, 0.2, 0.7, 0.6], "person": bob}, {"box": [0, 0, .2, .2], "person": None}],
                    favourite=True)
    with pytest.raises(ValueError):
        up.update_photo(a, faces=[{"box": [0.1, 0.1, 0.105, 0.2], "person": alice}])   # too small
    with pytest.raises(ValueError):
        up.update_photo(a, faces=[{"box": [0, 0, .5, .5], "person": "pnobody0000000000"}])

    assert {p["id"] for p in up.search(personIds=[bob])} == {a, b}
    assert [p["id"] for p in up.search(personIds=[alice, bob])] == [a]
    assert [p["id"] for p in up.search(isFavorite=True)] == [b]
    assert [p["id"] for p in up.search(order="asc")] == [a, b]
    assert [p["id"] for p in up.search(takenAfter="2022-01-01T00:00:00.000Z")] == [b]
    assert up.search(albumIds=["x"]) == [] and up.albums() == []
    named = up.search(personIds=[alice], withPeople=True)[0]["people"]
    assert {p["name"] for p in named} == {"Alice Smith", "Bob Smith"}
    f = up.faces(a)
    assert f[0]["boundingBoxX1"] == 64 and f[0]["imageWidth"] == 640 and f[0]["person"]["name"] == "Alice Smith"
    assert up.faces(b)[1]["person"] is None

    assert up.face(bob)[1] == "image/jpeg"                       # cropped from a named face
    carol = up.add_person("Carol Jones")
    assert Image.open(io.BytesIO(up.face(carol)[0])).size == (250, 250)   # initials until named
    rev = next(p for p in up.people() if p["id"] == bob)["updatedAt"]
    up.remove_photo(b)
    assert next(p for p in up.people() if p["id"] == bob)["updatedAt"] != rev   # face picture may change
    up.remove_person(alice)
    assert up.faces(a)[0]["person"] is None and up.search(personIds=[bob])[0]["id"] == a
    assert up.thumbnail(a)[1] == "image/jpeg" and up.fullsize(a)[0][:2] == b"\xff\xd8"


def noise(seed, px=900):
    """A JPEG of noise: about 600 KB at 900 px, since noise doesn't compress."""
    random.seed(seed)
    img = Image.effect_noise((px, px), 120 + seed).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def test_storage_limit(up):
    one, two = noise(1), noise(2)
    assert 400_000 < len(one) < 1024 * 1024 < len(one) + len(two)
    up.add_photo(one, "one.jpg")                   # the limit is 1 MB
    with pytest.raises(QuotaError) as e:
        up.add_photo(two, "two.jpg")
    assert e.value.status == 413 and "1 GB" not in str(e.value) and "storage" in str(e.value)
    assert len(up.library()["photos"]) == 1


@pytest.fixture
def client(tmp_path):
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
    c = TestClient(create_app(svc))
    r = c.post("/api/settings", json={"source": "uploads"}).json()
    assert r["source"] == "uploads" and not r["needs_key"] and r["immich_url"].endswith("/config/uploads")
    return c, svc


def post_photo(c, data, name="photo.jpg"):
    return c.post("/api/uploads/photos", content=data, headers={"Content-Type": "image/jpeg", "X-Filename": name})


def test_uploads_api_and_pages(client):
    c, _svc = client
    assert c.get("/", follow_redirects=False).status_code == 200      # no key needed
    nav = c.get("/people?year=2027").text
    assert 'href="/photos"' in nav and "#i-photos" in nav
    assert "Photos" in c.get("/photos").text and "Upload to Paper Folk" in c.get("/settings").text
    assert "uploaded photos of 0 people" in c.post("/api/settings/test", json={}).json()["message"]

    r = c.post("/api/uploads/people", json={"name": "Alice Smith", "birthday": "1985-03-14"})
    assert r.status_code == 201, r.text
    alice = r.json()["id"]
    assert c.post("/api/uploads/people", json={"name": "Bob", "birthday": "2099-01-01"}).status_code == 400
    assert [p["name"] for p in c.get("/api/uploads").json()["people"]] == ["Alice Smith"]   # no half-made Bob

    r = post_photo(c, jpeg(5), "Garden%20party.jpg")
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert post_photo(c, b"\x00" * 100).status_code == 400
    r = c.put(f"/api/uploads/photos/{pid}", json={"faces": [{"box": [0.4, 0.2, 0.6, 0.5], "person": alice}],
                                                 "taken": "2020-06-01"})
    assert r.status_code == 200, r.text
    v = c.get("/api/uploads").json()
    assert v["people"][0]["photos"] == 1 and v["people"][0]["birthday"] == "1985-03-14"
    assert v["photos"][0]["name"] == "Garden party.jpg" and not v["photos"][0]["unnamed"]
    assert v["photos"][0]["taken"] == "2020-06-01T12:00:00" and "of 2 GB used" in v["storage"]
    assert c.get(v["people"][0]["face_url"]).headers["content-type"] == "image/jpeg"
    # Birthdays live in Paper Folk's own list, as for a folder.
    b = {p["name"]: p for p in c.get("/api/birthdays").json()["people"]}
    assert b["Alice Smith"]["date"] == "1985-03-14"

    assert c.put(f"/api/uploads/people/{alice}", json={"name": "Alice Jones", "birthday": ""}).status_code == 200
    v = c.get("/api/uploads").json()
    assert v["people"][0]["name"] == "Alice Jones" and v["people"][0]["birthday"] is None
    assert c.delete(f"/api/uploads/photos/{pid}").status_code == 200
    assert c.delete(f"/api/uploads/photos/{pid}").status_code == 404
    assert c.delete(f"/api/uploads/people/{alice}").status_code == 200
    assert c.get("/api/uploads").json() == {**c.get("/api/uploads").json(), "people": [], "photos": []}


def test_storage_full_says_so(tmp_path):
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")),
                  environ={"UPLOAD_QUOTA_MB": "1"}, timeout=5)
    c = TestClient(create_app(svc))
    c.post("/api/settings", json={"source": "uploads"})
    assert post_photo(c, noise(1)).status_code == 201
    r = post_photo(c, noise(2))
    assert r.status_code == 413 and r.json()["code"] == "storage_full", r.text
    assert "of 1 MB used" in c.get("/api/uploads").json()["storage"]


def test_photos_page_needs_the_uploads_source(tmp_path):
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
    c = TestClient(create_app(svc))
    assert c.get("/photos", follow_redirects=False).headers["location"] == "/settings"
    assert 'href="/photos"' not in c.get("/settings").text


def test_calendar_from_uploads(client):
    c, svc = client
    people = {}
    for name, born in [("Alice Smith", "1985-03-14"), ("Dan Brown", "1990-08-05")]:
        people[name] = c.post("/api/uploads/people", json={"name": name, "birthday": born}).json()["id"]
    for i in range(8):
        pid = post_photo(c, jpeg(100 + i, taken=f"20{10 + i}:0{1 + i % 9}:10 12:00:00")).json()["id"]
        who = people["Alice Smith"] if i % 2 else people["Dan Brown"]
        c.put(f"/api/uploads/photos/{pid}", json={"faces": [{"box": [0.3, 0.2, 0.6, 0.6], "person": who}]})
    r = c.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    assert c.get(f"/api/jobs/{job.id}").json()["status"] == "done", c.get(f"/api/jobs/{job.id}").json()
    months = {m["month"]: m for m in c.get(f"/api/calendars/{YEAR}").json()["months"]}
    assert any(b["name"] == "Alice Smith" for b in months[3]["birthdays"])
    assert any(b["name"] == "Dan Brown" for b in months[8]["birthdays"])
    m3 = c.get(f"/api/calendars/{YEAR}/months/3").json()
    assert m3["photos"], m3

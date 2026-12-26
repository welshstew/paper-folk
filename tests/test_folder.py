"""A folder of photos as the photo source (more sources, stage E): the XMP reader, the
folder index and its rescans, Settings, and a calendar made from a folder with birthdays
set in Paper Folk."""

import io
import json
import os
import shutil

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import photo_folder as maker

from immichcal.sources import Source, SourceError, make_source, xmp
from immichcal.sources import folder as folder_mod
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service

YEAR = 2027
MANIFEST = json.load(open(os.path.join(maker.FAMILY, "manifest.json"), encoding="utf-8"))
FACES = json.load(open(os.path.join(maker.FAMILY, "faces.json"), encoding="utf-8"))
NAMED = {f["name"] for faces in FACES.values() for f in faces if f["name"]}


@pytest.fixture(scope="module")
def family(tmp_path_factory):
    root = tmp_path_factory.mktemp("photos")
    maker.make(str(root))
    return str(root)


@pytest.fixture(scope="module")
def src(family, tmp_path_factory):
    return make_source("folder", family, "", data_dir=str(tmp_path_factory.mktemp("cfg")))


def _person(src, name):
    return next(p for p in src.people() if p["name"] == name)


# --------------------------------------------------------------------------- XMP
WRAP = ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '{}</rdf:RDF></x:xmpmeta>')


def test_xmp_reads_both_writers():
    faces = [{"name": "Zoë Example", "box": (0.1, 0.2, 0.3, 0.5)}, {"name": "", "box": (0.6, 0.6, 0.7, 0.8)}]
    lr = xmp.parse(maker.lightroom(faces, (1000, 800), 5, "2024-05-02T13:27:00"))
    dk = xmp.parse(maker.digikam(faces, (1000, 800), 2, None))
    for r in (lr, dk):
        assert [f["name"] for f in r["regions"]] == ["Zoë Example", ""]
        assert [round(v, 4) for v in r["regions"][0]["box"]] == [0.1, 0.2, 0.3, 0.5]
        assert r["applied"] == (1000, 800)
    assert lr["rating"] == 5 and lr["taken"] == "2024-05-02T13:27:00"
    assert dk["rating"] == 2 and dk["taken"] is None and dk["persons"] == ["Zoë Example"]


def test_xmp_microsoft_pixels_and_dates():
    ms = xmp.parse(WRAP.format(
        '<rdf:Description xmlns:MP="http://ns.microsoft.com/photo/1.2/" '
        'xmlns:MPRI="http://ns.microsoft.com/photo/1.2/t/RegionInfo#" '
        'xmlns:MPReg="http://ns.microsoft.com/photo/1.2/t/Region#" '
        'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" photoshop:DateCreated="2019-07-04">'
        '<MP:RegionInfo rdf:parseType="Resource"><MPRI:Regions><rdf:Bag>'
        '<rdf:li MPReg:PersonDisplayName="Pat Example" MPReg:Rectangle="0.25, 0.5, 0.25, 0.25"/>'
        '</rdf:Bag></MPRI:Regions></MP:RegionInfo></rdf:Description>'))
    assert ms["regions"] == [{"name": "Pat Example", "box": (0.25, 0.5, 0.5, 0.75)}]
    assert ms["taken"] == "2019-07-04T00:00:00" and ms["rating"] is None
    px = xmp.parse(WRAP.format(
        '<rdf:Description xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/" '
        'xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#" xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#" '
        'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreateDate="2020-01-02T03:04:05+02:00">'
        '<mwg-rs:Regions rdf:parseType="Resource"><mwg-rs:AppliedToDimensions stDim:w="200" stDim:h="100"/>'
        '<mwg-rs:RegionList><rdf:Bag><rdf:li><rdf:Description mwg-rs:Name="Pix" mwg-rs:Type="Face">'
        '<mwg-rs:Area stArea:x="100" stArea:y="50" stArea:w="20" stArea:h="10" stArea:unit="pixel"/>'
        '</rdf:Description></rdf:li><rdf:li><rdf:Description mwg-rs:Name="A pet" mwg-rs:Type="Pet">'
        '<mwg-rs:Area stArea:x="0.5" stArea:y="0.5" stArea:w="0.1" stArea:h="0.1"/></rdf:Description></rdf:li>'
        '</rdf:Bag></mwg-rs:RegionList></mwg-rs:Regions></rdf:Description>'))
    assert [f["name"] for f in px["regions"]] == ["Pix"]  # pets are not people
    assert [round(v, 3) for v in px["regions"][0]["box"]] == [0.45, 0.45, 0.55, 0.55]
    assert px["taken"] == "2020-01-02T03:04:05"   # the local time, as the camera showed it


def test_xmp_refuses_entities_and_junk():
    with pytest.raises(ValueError):
        xmp.parse('<!DOCTYPE x [<!ENTITY a "aaaa">]>' + WRAP.format(""))
    with pytest.raises(ValueError):
        xmp.parse(b"<x:xmpmeta><not closed")
    assert xmp.parse(WRAP.format("<rdf:Description/>"))["regions"] is None


def test_orientation():
    box = (0.1, 0.2, 0.3, 0.4)
    assert xmp.oriented(box, 1) == box
    assert tuple(round(v, 3) for v in xmp.oriented(box, 6)) == (0.6, 0.1, 0.8, 0.3)   # turned clockwise
    assert tuple(round(v, 3) for v in xmp.oriented(box, 8)) == (0.2, 0.7, 0.4, 0.9)   # anticlockwise
    assert tuple(round(v, 3) for v in xmp.oriented(box, 3)) == (0.7, 0.6, 0.9, 0.8)
    # Written on the upright photo (AppliedToDimensions is the turned size): left alone.
    assert xmp.oriented(box, 6, stored_size=(400, 200), applied=(200, 400)) == box
    assert xmp.oriented(box, 6, stored_size=(400, 200), applied=(400, 200)) != box


def test_turned_photo_face_box_lands_on_the_face(tmp_path):
    """A photo stored on its side (EXIF orientation 6) with a red "face" and an MWG region
    on the stored image: the face box Paper Folk gives is on the red square once upright."""
    root = tmp_path / "turned"
    root.mkdir()
    img = Image.new("RGB", (400, 200), "white")
    img.paste((255, 0, 0), (40, 40, 120, 120))          # stored: x 0.1-0.3, y 0.2-0.6
    exif = Image.Exif()
    exif[0x0112] = 6
    img.save(root / "side.jpg", "JPEG", exif=exif,
             xmp=maker.lightroom([{"name": "Red Face", "box": (0.1, 0.2, 0.3, 0.6)}], (400, 200), 0,
                                 "2021-01-01T00:00:00").encode())
    s = make_source("folder", str(root), "", data_dir=str(tmp_path / "cfg"))
    pid = s.search(size=1)[0]["id"]
    f = s.faces(pid)[0]
    assert (f["imageWidth"], f["imageHeight"]) == (200, 400)
    upright = Image.open(io.BytesIO(s.preview(pid)[0]))
    assert upright.size == (200, 400)
    cx, cy = (f["boundingBoxX1"] + f["boundingBoxX2"]) // 2, (f["boundingBoxY1"] + f["boundingBoxY2"]) // 2
    r, g, b = upright.getpixel((cx, cy))
    assert r > 200 and g < 60 and b < 60, (f, (r, g, b))
    assert f["person"]["name"] == "Red Face"


# --------------------------------------------------------------------------- the source
def test_folder_is_a_source(src, family):
    assert isinstance(src, Source) and src.kind == "folder"
    assert {"faces", "favourites", "albums", "random"} <= src.features
    assert "birthdays" not in src.features and "hidden" not in src.features
    info = src.check()
    assert info["photos"] == len(MANIFEST["assets"]) and info["unreadable"] == 0


def test_people_photos_and_filters(src):
    people = src.people()
    assert {p["name"] for p in people} == NAMED
    assert all(p["birthDate"] is None and not p["isHidden"] for p in people)
    alice, bob = _person(src, "Alice Smith"), _person(src, "Bob Smith")
    def named(a):  # who has a named face box in a photo
        return {f["name"] for f in FACES.get(a["key"], [])}
    want = [a for a in MANIFEST["assets"] if "Alice Smith" in named(a)]
    photos = src.search(size=100, personIds=[alice["id"]], withPeople=True)
    assert len(photos) == len(want) == src.count(personIds=[alice["id"]])
    assert all(alice["id"] in {p["id"] for p in a["people"]} for a in photos)
    both = [a for a in want if "Bob Smith" in named(a)]
    assert len(src.search(personIds=[alice["id"], bob["id"]])) == len(both) > 0
    assert src.count(isFavorite=True) == sum(a["favourite"] for a in MANIFEST["assets"])
    old = src.search(size=500, order="asc")
    assert [a["localDateTime"] for a in old] == sorted(a["localDateTime"] for a in old)
    assert [a["id"] for a in src.search(size=500)] == [a["id"] for a in reversed(old)]
    cut = "2025-01-01T00:00:00.000Z"
    before, after = src.count(takenBefore=cut), src.count(takenAfter=cut)
    assert before + after == len(MANIFEST["assets"]) and before and after
    assert before == sum(a["taken"] < cut for a in MANIFEST["assets"])  # EXIF-only dates too
    assert len(src.random(size=3, isFavorite=True)) == 3


def test_albums_faces_and_images(src):
    albums = src.albums()
    assert [a["albumName"] for a in albums] == ["Calendar 2027 - August"]
    assert albums[0]["assetCount"] == 5 == len(src.album_assets(albums[0]["id"]))
    alice = _person(src, "Alice Smith")
    pid = src.search(size=1, personIds=[alice["id"]])[0]["id"]
    faces = src.faces(pid)
    mine = [f for f in faces if f["person"] and f["person"]["id"] == alice["id"]]
    assert len(mine) == 1 and mine[0]["boundingBoxX2"] > mine[0]["boundingBoxX1"]
    for fn, longest in ((src.preview, 1440), (src.thumbnail, 360)):
        data, mime = fn(pid)
        assert mime == "image/jpeg" and max(Image.open(io.BytesIO(data)).size) <= longest
    data, mime = src.fullsize(pid)
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (faces[0]["imageWidth"],
                                                                         faces[0]["imageHeight"])
    face, _ = src.face(alice["id"])
    assert Image.open(io.BytesIO(face)).size == (250, 250)
    with pytest.raises(SourceError):
        src.preview("f0000000000000000")


def test_rescan_reads_only_new_and_changed_files(family, tmp_path, monkeypatch):
    root = tmp_path / "lib"
    shutil.copytree(family, root)
    cfg = str(tmp_path / "cfg")
    s = make_source("folder", str(root), "", data_dir=cfg)
    assert s.check()["photos"] == len(MANIFEST["assets"])
    assert os.path.exists(os.path.join(cfg, "folder", "index.json"))

    reads = []
    real = folder_mod.read_photo
    monkeypatch.setattr(folder_mod, "read_photo", lambda *a: reads.append(a[0]) or real(*a))
    # A new photo, a renamed face in a sidecar, a removed photo, and files to skip.
    shutil.copyfile(root / "alice-smith-0.jpg", root / "new.jpg")
    side = next(p for p in root.iterdir() if p.name.endswith(".jpg.xmp"))
    text = side.read_text(encoding="utf-8")
    name = text.split('mwg-rs:Name="')[1].split('"')[0]
    side.write_text(text.replace(name, "Renamed Person"), encoding="utf-8")
    os.utime(side, (1, 1))
    gone = next(p for p in root.iterdir() if p.name.endswith(".jpg") and p.name != "new.jpg"
                and not (root / (p.name + ".xmp")).exists() and not (root / (p.stem + ".xmp")).exists())
    gone.unlink()
    (root / "IMG_1.HEIC").write_bytes(b"not read")
    for d in (".thumbnails", "@eaDir"):
        (root / d).mkdir()
        shutil.copyfile(root / "new.jpg", root / d / "x.jpg")
    outside = tmp_path / "secret.jpg"
    shutil.copyfile(root / "new.jpg", outside)
    os.symlink(outside, root / "link.jpg")

    info = s.check()
    assert sorted(os.path.basename(r) for r in reads) == sorted(["new.jpg", side.name[:-4]])
    assert info["photos"] == len(MANIFEST["assets"]) and info["unreadable"] == 1
    assert "Renamed Person" in {p["name"] for p in s.people()}

    # A new start reads the saved index instead of every photo again.
    folder_mod._INDEXES.clear()
    reads.clear()
    s2 = make_source("folder", str(root), "", data_dir=cfg)
    assert len(s2.search(size=1000)) == info["photos"] and reads == []


def test_missing_folder_says_so(tmp_path):
    s = make_source("folder", str(tmp_path / "not-mounted"), "", data_dir=str(tmp_path / "c"))
    with pytest.raises(SourceError, match="mounted"):
        s.check()
    with pytest.raises(SourceError, match="full path"):
        make_source("folder", "photos", "", data_dir=str(tmp_path / "c"))


# --------------------------------------------------------------------------- the app
@pytest.fixture
def app(tmp_path):
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
    yield TestClient(create_app(svc)), svc, tmp_path


def test_settings_for_a_folder(app, family):
    client, _svc, tmp = app
    r = client.post("/api/settings", json={"source": "folder"}).json()
    assert r["source"] == "folder" and r["immich_url"] == "/photos" and not r["needs_key"]
    form = client.get("/settings").text.split('id="settings"')[1].split("</form>")[0]
    assert "Photo folder" in form and 'name="api_key"' not in form and "Read the folder" in form
    assert client.post("/api/settings", json={"immich_url": "photos"}).status_code == 400
    r = client.post("/api/settings", json={"immich_url": family, "api_key": None, "insecure": None}).json()
    assert r["immich_url"] == family
    t = client.post("/api/settings/test", json={}).json()
    assert t["ok"] and t["named_people"] == len(NAMED)
    assert t["message"].startswith(f"Read {len(MANIFEST['assets'])} photos in {family}")
    assert "isn't connected" not in client.get("/").text
    assert "your photo folder" in client.get(f"/calendar?year={YEAR}").text


def test_env_vars_choose_a_folder(tmp_path, family):
    env = {"PHOTO_SOURCE": "folder", "PHOTO_FOLDER": family}
    svc = Service(Paths(str(tmp_path / "c"), str(tmp_path / "o")), environ=env, timeout=5)
    client = TestClient(create_app(svc))
    s = client.get("/api/settings").json()
    assert s["source"] == "folder" and s["url_from_env"] and s["immich_url"] == family
    assert "PHOTO_FOLDER" in client.get("/settings").text
    assert client.post("/api/settings/test", json={}).json()["ok"]


def test_calendar_from_a_folder_with_paper_folk_birthdays(app, family):
    client, svc, _tmp = app
    client.post("/api/settings", json={"source": "folder"})
    client.post("/api/settings", json={"immich_url": family})
    people = {p["name"]: p["id"] for p in client.get("/api/birthdays").json()["people"]}
    r = client.put("/api/birthdays", json={"items": [
        {"person": people["Alice Smith"], "date": "1985-03-14"},
        {"person": people["Dan Brown"], "date": "1990-08-05"}]})
    assert r.status_code == 200, r.text
    page = client.get(f"/people?year={YEAR}").text
    assert "Dan Brown" not in page.split("no date of birth")[1].split("</ul>")[0]
    assert 'href="None"' not in page and 'class="who"' in page   # a folder has no app to link to
    face = client.get(f"/img/face/{people['Alice Smith']}")
    assert face.status_code == 200 and face.headers["content-type"].startswith("image/")

    r = client.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    assert client.get(f"/api/jobs/{job.id}").json()["status"] == "done"
    months = {m["month"]: m for m in client.get(f"/api/calendars/{YEAR}").json()["months"]}
    assert any(b["name"] == "Alice Smith" for b in months[3]["birthdays"])
    # August's photos come from the "Calendar 2027 - August" sub-folder.
    assert months[8].get("album") == "Calendar 2027 - August", months[8]


def test_home_page_opens_for_a_folder(app, family):
    client, _svc, _tmp = app
    client.post("/api/settings", json={"source": "folder"})
    client.post("/api/settings", json={"immich_url": family})
    assert client.get("/", follow_redirects=False).status_code == 200   # a folder has no key to wait for

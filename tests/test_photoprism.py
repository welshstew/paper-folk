"""PhotoPrism as the photo source (more sources, stage D): the source meets the
contract, Settings switch between sources, and a calendar can be made from PhotoPrism
with birthdays set in Paper Folk."""

import json

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich
from mock_photoprism import APP_PASSWORD, MockPhotoPrism

from immichcal.sources import AuthError, NotSupported, Source, UnreachableError, make_source
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.jobs import friendly_error
from immichcal.web.service import Service

IMMICH_KEY = "secret-key-ABCD1234"
YEAR = 2027


@pytest.fixture(scope="module")
def pp():
    with MockPhotoPrism() as m:
        yield m


@pytest.fixture(scope="module")
def src(pp):
    return make_source("photoprism", pp.url + "/library", APP_PASSWORD, timeout=5)


def test_photoprism_is_a_source(src, pp):
    assert isinstance(src, Source) and src.kind == "photoprism" and src.label == "PhotoPrism"
    assert {"faces", "favourites", "albums", "hidden", "random"} <= src.features
    assert "birthdays" not in src.features   # they come from Paper Folk
    assert src.web_base == pp.url             # "/library" is dropped from a pasted address
    assert src.check()["name"] == "Test User"


def test_people_and_photos(src):
    people = src.people()
    assert people and all(p["birthDate"] is None and p["name"] for p in people)
    assert not any(p["isHidden"] for p in people)
    assert any(p["isHidden"] for p in src.people(with_hidden=True))
    alice = next(p for p in people if p["name"] == "Alice Smith")
    bob = next(p for p in people if p["name"] == "Bob Smith")
    assert "subject%3A" + alice["id"] in src.person_link(alice["id"])

    photos = src.search(size=50, personIds=[alice["id"]], withPeople=True)
    assert photos and all({"id", "isFavorite", "localDateTime", "people"} <= set(a) for a in photos)
    assert all(alice["id"] in {p["id"] for p in a["people"]} for a in photos)
    both = src.search(size=50, personIds=[alice["id"], bob["id"]])
    assert both and len(both) < len(photos)                       # "&": photos with both
    favs = src.search(size=50, personIds=[alice["id"]], isFavorite=True)
    assert favs and all(a["isFavorite"] for a in favs) and len(favs) < len(photos)
    old = src.search(size=50, personIds=[alice["id"]], order="asc")
    assert [a["localDateTime"] for a in old] == sorted(a["localDateTime"] for a in old)
    assert src.count(personIds=[alice["id"]]) == len(photos)
    assert len(src.random(size=3, isFavorite=True)) == 3
    # Dates: PhotoPrism only takes plain dates, so the source widens and then trims.
    years = sorted(a["localDateTime"][:4] for a in photos)
    y = years[len(years) // 2]
    inside = [a for a in photos if a["localDateTime"][:4] == y]
    got = src.search(size=50, personIds=[alice["id"]], takenAfter=f"{y}-01-01T00:00:00.000Z",
                     takenBefore=f"{int(y) + 1}-01-01T00:00:00.000Z")
    assert sorted(a["id"] for a in got) == sorted(a["id"] for a in inside) and got
    t = inside[0]["localDateTime"]          # a photo taken at 12:00
    assert src.search(size=50, personIds=[alice["id"]], takenAfter=t[:10] + "T12:00:01Z") == [] or \
        all(a["localDateTime"] > t for a in src.search(size=50, personIds=[alice["id"]],
                                                        takenAfter=t[:10] + "T12:00:01Z"))
    assert not any(a["id"] == inside[0]["id"] for a in
                   src.search(size=50, personIds=[alice["id"]], takenBefore=t[:10] + "T11:59:00Z",
                              takenAfter=t[:10] + "T00:00:00Z"))
    assert not any(src.search(size=500, isFavorite=True, withPeople=False)[i].get("people")
                   for i in range(3))

    data, mime = src.preview(photos[0]["id"])
    assert data[:2] == b"\xff\xd8" and mime == "image/jpeg"
    assert src.thumbnail(photos[0]["id"])[0][:2] == b"\xff\xd8"
    assert src.fullsize(photos[0]["id"])[0][:2] == b"\xff\xd8"
    assert src.face(alice["id"])[0][:2] == b"\xff\xd8"
    faces = src.faces(photos[0]["id"])
    f = next(x for x in faces if x["person"] and x["person"]["id"] == alice["id"])
    assert 0 <= f["boundingBoxX1"] < f["boundingBoxX2"] <= f["imageWidth"]
    albums = src.albums()
    aug = next(a for a in albums if a["albumName"] == "Calendar 2027 - August")
    assert len(src.album_assets(aug["id"])) == aug["assetCount"] == 5
    with pytest.raises(NotSupported):
        src.search(albumIds=[aug["id"], albums[1]["id"]])


def test_no_video_and_large_searches_page(src, pp):
    every = src.search(size=10_000)
    assert len(every) == sum(1 for a in pp.world.w.assets if a["type"] == "IMAGE")
    assert len({a["id"] for a in every}) == len(every)


def test_errors_name_photoprism(pp):
    with pytest.raises(AuthError) as e:
        make_source("photoprism", pp.url, "wrong", timeout=5).check()
    assert "PhotoPrism rejected the app password" in friendly_error(e.value)
    with pytest.raises(UnreachableError) as e:
        make_source("photoprism", "http://127.0.0.1:9", "x", timeout=2).check()
    assert "check the PhotoPrism address in Settings" in friendly_error(e.value)


# --------------------------------------------------------------------------- the app
@pytest.fixture
def app(tmp_path, pp):
    with MockImmich(key=IMMICH_KEY) as im:
        svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
        client = TestClient(create_app(svc))
        assert client.post("/api/settings", json={"immich_url": im.url, "api_key": IMMICH_KEY}).status_code == 200
        yield client, svc, tmp_path, im


def test_switching_sources_keeps_each_connection(app, pp):
    client, svc, tmp, im = app
    r = client.post("/api/settings", json={"source": "photoprism"}).json()
    assert r["source"] == "photoprism" and r["source_label"] == "PhotoPrism" and not r["has_key"]
    page = client.get("/settings").text
    assert "PhotoPrism address" in page and "App password" in page and "Apps and Devices" in page
    r = client.post("/api/settings", json={"immich_url": pp.url, "api_key": APP_PASSWORD}).json()
    assert r["immich_url"] == pp.url and r["has_key"] and APP_PASSWORD not in json.dumps(r)
    assert r["api_key_masked"] == "••••••••" and APP_PASSWORD[-4:] not in json.dumps(r)
    t = client.post("/api/settings/test", json={}).json()
    assert t["ok"] and t["named_people"] == 6

    # Back to Immich: its own address and key are still there.
    r = client.post("/api/settings", json={"source": "immich"}).json()
    assert r["immich_url"] == im.url and r["has_key"]
    saved = json.load(open(tmp / "config" / "settings.json"))
    assert saved["api_key"] == IMMICH_KEY and saved["sources"]["photoprism"]["key"] == APP_PASSWORD
    assert client.post("/api/settings", json={"source": "flickr"}).status_code == 400


def test_env_vars_choose_photoprism(tmp_path, pp):
    env = {"PHOTO_SOURCE": "photoprism", "PHOTOPRISM_URL": pp.url, "PHOTOPRISM_APP_PASSWORD": APP_PASSWORD}
    svc = Service(Paths(str(tmp_path / "c"), str(tmp_path / "o")), environ=env, timeout=5)
    client = TestClient(create_app(svc))
    s = client.get("/api/settings").json()
    assert s["source"] == "photoprism" and s["url_from_env"] and s["key_from_env"] and s["source_from_env"]
    page = client.get("/settings").text
    assert "PHOTOPRISM_APP_PASSWORD" in page and APP_PASSWORD not in page
    assert client.post("/api/settings/test", json={}).json()["ok"]


def test_calendar_from_photoprism_with_paper_folk_birthdays(app, pp):
    client, svc, _tmp, _im = app
    client.post("/api/settings", json={"source": "photoprism"})
    client.post("/api/settings", json={"immich_url": pp.url, "api_key": APP_PASSWORD})
    people = {p["name"]: p["id"] for p in client.get("/api/birthdays").json()["people"]}
    assert client.get("/api/birthdays").json()["source"] == "PhotoPrism"
    r = client.put("/api/birthdays", json={"items": [
        {"person": people["Alice Smith"], "date": "1985-03-14"},
        {"person": people["Frank Nodob"], "date": "--06-01"}]})
    assert r.status_code == 200, r.text
    page = client.get(f"/people?year={YEAR}").text
    assert "Alice Smith" in page and "PhotoPrism" in page

    r = client.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    res = client.get(f"/api/jobs/{job.id}").json()
    assert res["status"] == "done", res
    cal = client.get(f"/api/calendars/{YEAR}").json()
    months = {m["month"]: m for m in cal["months"]}
    assert any(b["name"] == "Alice Smith" for b in months[3]["birthdays"])
    assert any(b["name"] == "Frank Nodob" for b in months[6]["birthdays"])
    ids = [p.get("id") or p.get("asset_id") or p.get("asset") for p in months[3]["photos"]]
    assert ids and all(i in pp.world.w.by_id for i in ids), months[3]["photos"][:1]

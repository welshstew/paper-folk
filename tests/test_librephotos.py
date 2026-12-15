"""LibrePhotos as the photo source (more sources, stage F): the source meets the
contract, signs in with a user name and password (and again when the token expires),
reads birthdays from LibrePhotos, can save them back, and a calendar can be made."""

import io
import json

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich
from mock_librephotos import PASSWORD, USER, MockLibrePhotos
from PIL import Image

from immichcal.sources import AuthError, Source, UnreachableError, librephotos, make_source
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.jobs import friendly_error
from immichcal.web.service import Service

IMMICH_KEY = "secret-key-ABCD1234"
YEAR = 2027


@pytest.fixture(autouse=True)
def fresh():
    """Sign-ins and indexes are kept between requests (per address and user): start each
    test without them."""
    librephotos._SESSIONS.clear()
    librephotos._INDEXES.clear()


@pytest.fixture
def lp():
    with MockLibrePhotos() as m:
        yield m


def source(lp, user=USER, password=PASSWORD):
    return make_source("librephotos", lp.url + "/api", password, timeout=5, user=user)


def test_librephotos_is_a_source(lp):
    src = source(lp)
    assert isinstance(src, Source) and src.kind == "librephotos" and src.label == "LibrePhotos"
    assert {"faces", "favourites", "albums", "birthdays", "random", "save_birthdays"} <= src.features
    assert src.web_base == lp.url              # "/api" is dropped from a pasted address
    assert src.check() == {"name": "Test User", "email": "test@example.com"}


def test_people_with_birthdays_and_photos(lp):
    src = source(lp)
    people = src.people()
    named = [p for p in lp.world.w.people if p["name"]]
    assert {p["name"] for p in people} == {p["name"] for p in named}
    alice = next(p for p in people if p["name"] == "Alice Smith")
    bob = next(p for p in people if p["name"] == "Bob Smith")
    assert alice["birthDate"] == "1985-03-14" and alice["id"].startswith("lp-person-")
    assert next(p for p in people if p["name"] == "Frank Nodob")["birthDate"] is None
    assert src.person_link(alice["id"]) == f"{lp.url}/person/{alice['id'].rsplit('-', 1)[1]}"

    photos = src.search(size=500, personIds=[alice["id"]], withPeople=True)
    want = [a for a in lp.world.w.assets if a["type"] == "IMAGE" and "Alice Smith" in {p["name"] for p in a["people"]}]
    assert sorted(a["id"] for a in photos) == sorted(a["id"] for a in want)
    assert all({"id", "isFavorite", "localDateTime", "people"} <= set(a) for a in photos)
    assert all(alice["id"] in {p["id"] for p in a["people"]} for a in photos)
    assert photos[0]["localDateTime"].endswith(".000Z")
    both = src.search(size=500, personIds=[alice["id"], bob["id"]])
    assert both and len(both) < len(photos)
    favs = src.search(size=500, personIds=[alice["id"]], isFavorite=True)
    assert favs and all(a["isFavorite"] for a in favs) and len(favs) < len(photos)
    old = src.search(size=500, order="asc")
    assert [a["localDateTime"] for a in old] == sorted(a["localDateTime"] for a in old)
    assert src.count(personIds=[alice["id"]]) == len(photos)
    assert len(src.random(size=3, isFavorite=True)) == 3
    # Dates: from inclusive, before exclusive, like Immich.
    t = old[len(old) // 2]["localDateTime"]
    after = src.search(size=500, takenAfter=t)
    before = src.search(size=500, takenBefore=t)
    assert len(after) + len(before) == len(old) and t in {a["localDateTime"] for a in after}


def test_no_videos_or_trash_and_paging(lp):
    src = source(lp)
    every = src.search(size=10_000)
    assert len(every) == sum(1 for a in lp.world.w.assets if a["type"] == "IMAGE")
    assert not {r["id"] for r in lp.world.extra_rows} & {a["id"] for a in every}
    # The mock pages by 4: the feed, people and faces were read page by page.
    assert lp.world.requests.count("GET /api/sync/photos/") > 2


def test_suggested_faces_count_when_sure_enough(lp):
    src = source(lp)
    alice = next(p for p in src.people() if p["name"] == "Alice Smith")
    n = src.count(personIds=[alice["id"]])
    others = [a for a in lp.world.w.assets if a["type"] == "IMAGE"
              and "Alice Smith" not in {p["name"] for p in a["people"]}]
    lp.world.suggestions = [(others[0]["id"], int(alice["id"].rsplit("-", 1)[1]), 0.95),
                            (others[1]["id"], int(alice["id"].rsplit("-", 1)[1]), 0.5)]
    librephotos._INDEXES.clear()
    assert src.count(personIds=[alice["id"]]) == n + 1   # 0.95 is over the user's 0.9; 0.5 is not


def test_faces_images_and_albums(lp):
    src = source(lp)
    alice = next(p for p in src.people() if p["name"] == "Alice Smith")
    a = src.search(size=1, personIds=[alice["id"]])[0]
    faces = src.faces(a["id"])
    assert faces and faces[0]["person"] == {"id": alice["id"], "name": "Alice Smith"}
    f = faces[0]
    assert (f["imageWidth"], f["imageHeight"]) == (1440, 1080)
    assert 0 <= f["boundingBoxX1"] < f["boundingBoxX2"] <= 1440

    data, mime = src.preview(a["id"])
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (1440, 1080)   # WebP made JPEG
    data, mime = src.thumbnail(a["id"])
    assert mime == "image/jpeg" and max(Image.open(io.BytesIO(data)).size) == 360
    data, mime = src.fullsize(a["id"])
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (2400, 1800)
    data, mime = src.face(alice["id"])
    assert mime == "image/jpeg" and data[:3] == b"\xff\xd8\xff"

    albums = src.albums()
    assert {al["albumName"] for al in albums} == {al["albumName"] for al in lp.world.w.albums}
    places = next(al for al in albums if al["albumName"] == "Favourite places")
    got = src.album_assets(places["id"])
    want = next(al for al in lp.world.w.albums if al["albumName"] == "Favourite places")["_assets"]
    assert sorted(x["id"] for x in got) == sorted(x["id"] for x in want if x["type"] == "IMAGE")
    assert len(src.search(size=500, albumIds=[places["id"]])) == len(got)


def test_expired_token_signs_in_again(lp):
    src = source(lp)
    src.people()
    a = src.search(size=1)[0]
    lp.world.expire()
    assert src.people()                          # 401: refreshed
    lp.world.expire()
    assert src.preview(a["id"])[1] == "image/jpeg"   # media answer 403 + X-Media-Error
    assert lp.world.requests.count("POST /api/auth/token/obtain/") == 1
    assert lp.world.requests.count("POST /api/auth/token/refresh/") == 2
    lp.world.refresh.clear()
    lp.world.expire()
    assert src.people()                          # refresh token gone too: signs in again
    assert lp.world.requests.count("POST /api/auth/token/obtain/") == 2


def test_errors_name_librephotos(lp):
    with pytest.raises(AuthError) as e:
        source(lp, password="wrong").check()
    msg = friendly_error(e.value)
    assert "LibrePhotos rejected the user name or password" in msg and "Settings" in msg
    with pytest.raises(UnreachableError) as e:
        make_source("librephotos", "http://127.0.0.1:9", "x", timeout=2, user="u").check()
    assert "LibrePhotos" in friendly_error(e.value)


def test_set_birthday(lp):
    src = source(lp)
    frank = next(p for p in src.people() if p["name"] == "Frank Nodob")
    src.set_birthday(frank["id"], "1960-06-01")
    assert next(p for p in src.people() if p["name"] == "Frank Nodob")["birthDate"] == "1960-06-01"
    assert "PATCH /api/persons/" + frank["id"].rsplit("-", 1)[1] + "/" in lp.world.requests


# --------------------------------------------------------------------------- the app
@pytest.fixture
def app(tmp_path, lp):
    with MockImmich(key=IMMICH_KEY) as im:
        svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
        client = TestClient(create_app(svc))
        assert client.post("/api/settings", json={"immich_url": im.url, "api_key": IMMICH_KEY}).status_code == 200
        yield client, svc, tmp_path, im


def test_settings_have_a_user_name(app, lp):
    client, _svc, tmp, im = app
    r = client.post("/api/settings", json={"source": "librephotos"}).json()
    assert r["source"] == "librephotos" and r["needs_user"] and not r["has_key"]
    page = client.get("/settings").text
    assert 'name="user"' in page and "User name" in page and "has no API keys" in page
    assert "Also save birthdays in LibrePhotos" in page
    assert "user name and password" in client.get("/birthdays").text   # the "not connected" banner
    r = client.post("/api/settings", json={"immich_url": lp.url, "api_key": PASSWORD, "user": USER}).json()
    assert r["user"] == USER and r["has_key"] and PASSWORD not in json.dumps(r)
    t = client.post("/api/settings/test", json={}).json()
    # 7: LibrePhotos has no hidden people, so Hidden Henry counts too (6 in Immich).
    assert t["ok"] and t["user"] == "Test User" and t["named_people"] == 7
    # Testing unsaved values: a wrong user name is refused.
    bad = client.post("/api/settings/test", json={"user": "nobody"})
    assert bad.status_code >= 400 and "user name or password" in bad.text

    r = client.post("/api/settings", json={"source": "immich"}).json()
    assert r["immich_url"] == im.url and r["has_key"] and not r["needs_user"]
    saved = json.load(open(tmp / "config" / "settings.json"))
    assert saved["sources"]["librephotos"] == {"url": lp.url, "key": PASSWORD, "user": USER}


def test_env_vars_choose_librephotos(tmp_path, lp):
    env = {"PHOTO_SOURCE": "librephotos", "LIBREPHOTOS_URL": lp.url, "LIBREPHOTOS_USER": USER,
           "LIBREPHOTOS_PASSWORD": PASSWORD}
    svc = Service(Paths(str(tmp_path / "c"), str(tmp_path / "o")), environ=env, timeout=5)
    client = TestClient(create_app(svc))
    s = client.get("/api/settings").json()
    assert s["url_from_env"] and s["key_from_env"] and s["user_from_env"] and s["user"] == USER
    page = client.get("/settings").text
    assert "LIBREPHOTOS_USER" in page and "LIBREPHOTOS_PASSWORD" in page and PASSWORD not in page
    assert client.post("/api/settings/test", json={}).json()["ok"]


def test_birthdays_from_and_back_to_librephotos(app, lp):
    client, _svc, _tmp, _im = app
    client.post("/api/settings", json={"source": "librephotos"})
    client.post("/api/settings", json={"immich_url": lp.url, "api_key": PASSWORD, "user": USER})
    view = client.get("/api/birthdays").json()
    assert view["source"] == "LibrePhotos"
    people = {p["name"]: p for p in view["people"]}
    assert people["Alice Smith"]["date"] == "1985-03-14"   # read from LibrePhotos

    # Off: only Paper Folk keeps the date.
    frank = people["Frank Nodob"]["id"]
    r = client.put("/api/birthdays", json={"items": [{"person": frank, "date": "1960-06-01"}]}).json()
    assert r["immich"] is None
    assert lp.world.people[int(frank.rsplit("-", 1)[1])]["birthDate"] is None
    # On: it is saved in LibrePhotos too.
    client.post("/api/settings", json={"write_birthdays": True})
    r = client.put("/api/birthdays", json={"items": [{"person": frank, "date": "1960-06-01"}]}).json()
    assert r["immich"]["written"] == 1 and r["immich"]["label"] == "LibrePhotos"
    assert lp.world.people[int(frank.rsplit("-", 1)[1])]["birthDate"] == "1960-06-01"


def test_calendar_from_librephotos(app, lp):
    client, svc, _tmp, _im = app
    client.post("/api/settings", json={"source": "librephotos"})
    client.post("/api/settings", json={"immich_url": lp.url, "api_key": PASSWORD, "user": USER})
    page = client.get(f"/people?year={YEAR}").text
    assert "Alice Smith" in page and "LibrePhotos" in page

    r = client.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    res = client.get(f"/api/jobs/{job.id}").json()
    assert res["status"] == "done", res
    cal = client.get(f"/api/calendars/{YEAR}").json()
    months = {m["month"]: m for m in cal["months"]}
    assert any(b["name"] == "Alice Smith" for b in months[3]["birthdays"])
    ids = [p.get("id") or p.get("asset_id") or p.get("asset") for p in months[3]["photos"]]
    assert ids and all(i in lp.world.w.by_id for i in ids), months[3]["photos"][:1]


def test_copy_birthdays_to_librephotos(app, lp):
    client, _svc, _tmp, _im = app
    client.post("/api/settings", json={"source": "librephotos"})
    client.post("/api/settings", json={"immich_url": lp.url, "api_key": PASSWORD, "user": USER})
    frank = next(p["id"] for p in client.get("/api/birthdays").json()["people"] if p["name"] == "Frank Nodob")
    client.put("/api/birthdays", json={"items": [{"person": frank, "date": "1960-06-01"}]})
    assert "Copy 1 birthday to LibrePhotos" in client.get("/birthdays").text
    r = client.post("/api/birthdays/copy").json()
    assert r["written"] == 1 and r["label"] == "LibrePhotos"
    assert lp.world.people[int(frank.rsplit("-", 1)[1])]["birthDate"] == "1960-06-01"
    assert client.get("/api/birthdays").json()["to_copy"] == []

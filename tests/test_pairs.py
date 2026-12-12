"""Pairs: the matching game."""

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich, uid
from pypdf import PdfReader

from immichcal.cards import pairs as P
from immichcal.cards.render import card_css
from immichcal.cards.sizes import CARD_SIZES
from immichcal.pdf import find_browser
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service

KEY = "secret-key-ABCD1234"
SQUARE = CARD_SIZES["square"]
ALICE, BOB, CAROL = uid("person:Alice Smith"), uid("person:Bob Smith"), uid("person:Carol Jones")
DAN, EVE = uid("person:Dan Brown"), uid("person:Eve Brown")


def test_card_html():
    photo = P.render_photo_card("x-a", SQUARE, "/p.jpg", "Alice <Smith>", 1992, bleed=3)
    assert "Alice &lt;Smith&gt;" in photo and ">1992<" in photo and "width:69.5mm" in photo
    name = P.render_name_card("x-b", SQUARE, "Bartholomew")
    assert "Bartholomew" in name and "namecard" in name
    assert P.name_font_mm("Bartholomew Featherstonehaugh", SQUARE) < P.name_font_mm("Al", SQUARE)
    for kind in P.KINDS:
        assert "How to play Pairs" in P.render_rules_card(SQUARE, kind=kind)
    assert ".namecard" in P.pairs_css(SQUARE, "#123456") and card_css(SQUARE)
    assert SQUARE.px(25.4 / 8) == (825, 825)  # MakePlayingCards 2.5" square with 1/8" bleed


@pytest.fixture
def mock():
    with MockImmich(key=KEY) as m:
        yield m


@pytest.fixture
def app(tmp_path, mock):
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
    client = TestClient(create_app(svc))
    assert client.post("/api/settings", json={"immich_url": mock.url, "api_key": KEY}).status_code == 200
    return client, svc


def run(client, svc, path, body=None):
    r = client.post(path, json=body or {})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    return client.get(f"/api/jobs/{job.id}").json()


def make_pairs(client, svc, people=(ALICE, BOB, CAROL, DAN, EVE), **options):
    r = client.post("/api/decks", json={"name": "Smith Pairs", "kind": "pairs"})
    assert r.status_code == 201, r.text
    did = r.json()["id"]
    assert r.json()["kind"] == "pairs" and r.json()["options"]["size"] == "square"
    if options:
        assert client.put(f"/api/decks/{did}/options", json=options).status_code == 200
    assert client.put(f"/api/decks/{did}/people", json={"people": list(people)}).status_code == 200
    job = run(client, svc, f"/api/decks/{did}/generate")
    assert job["status"] == "done", job
    return did, job


def assets(v):
    return [c["asset"] for p in v["pairs"] for c in p["cards"] if c["asset"]]


def test_then_and_now(app):
    client, svc = app
    did, _ = make_pairs(client, svc)
    v = client.get(f"/api/decks/{did}").json()
    # Five people, so the 6-pair minimum gives one of them a second pair.
    assert len(v["pairs"]) == 6
    assert sorted({p["person"] for p in v["pairs"]}) == sorted({ALICE, BOB, CAROL, DAN, EVE})
    a = assets(v)
    assert len(a) == 12 and len(set(a)) == 12  # no photo twice
    # Carol may have a second pair (with later and earlier photos); take her first.
    first = min((p for p in v["pairs"] if p["person"] == CAROL), key=lambda p: p["cards"][0]["year"])
    then, now = first["cards"]
    assert then["year"] < now["year"] and then["year"] == 2010 and now["year"] == 2024
    page = client.get(then["preview_url"]).text
    assert ">2010<" in page and "Carol" not in page  # no names by default
    assert client.get(f"/decks/{did}/card/RULES").status_code == 200
    assert "Smith Pairs" in client.get(f"/decks/{did}/card/BACK").text
    assert client.get(f"/decks/{did}/card/nope-a").status_code == 404

    # Next photo, candidates, choose one, pin, frame.
    url = f"/api/decks/{did}/cards/{then['cid']}"
    v = client.post(f"{url}/cycle").json()
    p = next(x for x in v["pairs"] if x["id"] == first["id"])
    assert p["pinned"] and p["cards"][0]["asset"] != then["asset"]
    cands = client.get(f"{url}/candidates").json()["candidates"]
    assert [c["year"] for c in cands] == sorted(c["year"] for c in cands)  # earliest first
    pick = next(c for c in cands if not c["used_on"] and not c["current"])
    v = client.put(url, json={"asset": pick["id"], "year": pick["year"]}).json()
    p = next(x for x in v["pairs"] if x["id"] == first["id"])
    assert p["cards"][0]["asset"] == pick["id"] and p["cards"][0]["year"] == pick["year"]
    v = client.put(url, json={"crop": {"x": 40, "y": 20, "zoom": 2}}).json()
    assert next(x for x in v["pairs"] if x["id"] == first["id"])["cards"][0]["crop"]["zoom"] == 2

    # Updating keeps the pinned pair; add and remove pairs.
    assert run(client, svc, f"/api/decks/{did}/generate")["status"] == "done"
    v = client.get(f"/api/decks/{did}").json()
    assert any(x["cards"][0]["asset"] == pick["id"] for x in v["pairs"])
    v = client.post(f"/api/decks/{did}/cards", json={"person": DAN}).json()
    assert len(v["pairs"]) == 7
    v = client.delete(f"/api/decks/{did}/cards/{v['pairs'][0]['cards'][1]['cid']}").json()
    assert len(v["pairs"]) == 6

    deck = client.get("/api/decks").json()[0]
    assert deck["cards"] == 12 and deck["cover"].endswith("-a")
    html = client.get(f"/cards/{did}").text
    assert "Pages.pairs(" in html and "Then and now" in html


def test_kinds_and_options(app):
    client, svc = app
    did, _ = make_pairs(client, svc, pair_kind="name-face", pairs=8, show_names=True)
    v = client.get(f"/api/decks/{did}").json()
    assert len(v["pairs"]) == 8 and all(not p["cards"][1]["photo"] for p in v["pairs"])
    name_card = client.get(v["pairs"][0]["cards"][1]["preview_url"]).text
    assert "namecard" in name_card and v["pairs"][0]["person_name"] in name_card
    assert client.post(f"/api/decks/{did}/cards/{v['pairs'][0]['cards'][1]['cid']}/cycle").status_code == 404

    assert client.put(f"/api/decks/{did}/options", json={"pair_kind": "two-photos", "pairs": None}).status_code == 200
    assert run(client, svc, f"/api/decks/{did}/generate")["status"] == "done"
    v = client.get(f"/api/decks/{did}").json()
    assert len(v["pairs"]) == 6 and len(set(assets(v))) == 12

    bad = [{"pair_kind": "memory"}, {"pairs": 3}, {"pairs": 31}, {"size": "bridge"}, {"face_style": "photo"}]
    for b in bad:
        assert client.put(f"/api/decks/{did}/options", json=b).status_code == 400, b
    assert client.put(f"/api/decks/{did}/options", json={"size": "poker"}).status_code == 200


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_pairs_pdfs_and_images(app):
    import zipfile
    client, svc = app
    did, _ = make_pairs(client, svc)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "home", "mode": "fronts"})
    assert job["status"] == "done", job
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    assert len(pdf.pages) == 2  # 13 faces (12 + rules), 12 to an A4 page
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "printer"})
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    assert len(pdf.pages) == 26
    box = pdf.pages[0].mediabox
    assert round(float(box.width) / 72 * 25.4, 1) == 69.5 == round(float(box.height) / 72 * 25.4, 1)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "images"})
    assert job["status"] == "done", job
    with zipfile.ZipFile(svc.export_path(job["result"]["files"][0])) as z:
        pngs = [n for n in z.namelist() if n.endswith(".png")]
        assert len(pngs) == 14 and "back.png" in pngs
        from PIL import Image
        import io
        assert Image.open(io.BytesIO(z.read(pngs[0]))).size == (825, 825)
    labels = [e["kind"] for e in client.get(f"/api/decks/{did}").json()["exports"]]
    assert "images-square" in labels and "printer-square" in labels

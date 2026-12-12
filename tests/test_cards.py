"""Playing-card decks: who goes on which card, card HTML, print layouts, API and PDFs."""

from collections import Counter

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich, uid
from pypdf import PdfReader

from immichcal.cards import deck as D
from immichcal.cards.impose import (fold_layout, grid_layout, home_print_html, printer_html,
                                    sheet_count)
from immichcal.cards.render import card_css, render_back, render_face
from immichcal.cards.sizes import CARD_SIZES
from immichcal.pdf import find_browser
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service

KEY = "secret-key-ABCD1234"
POKER, BRIDGE, TRUMP = CARD_SIZES["poker"], CARD_SIZES["bridge"], CARD_SIZES["trump"]
ALICE, BOB, CAROL = uid("person:Alice Smith"), uid("person:Bob Smith"), uid("person:Carol Jones")
DAN, EVE, FRANK = uid("person:Dan Brown"), uid("person:Eve Brown"), uid("person:Frank Nodob")


# --------------------------------------------------------------------------- deck
def test_deck_has_54_cards_and_classic_photos_only_on_aces_courts_and_jokers():
    ids = D.card_ids()
    assert len(ids) == 54 and len(set(ids)) == 54
    assert ids[0] == "AS" and "10H" in ids and ids[-2:] == ["JK1", "JK2"]
    assert len(D.photo_cards("photo")) == 54
    classic = D.photo_cards("classic")
    assert len(classic) == 4 + 12 + 2
    assert "5H" not in classic and "QH" in classic and "AC" in classic
    assert D.card_name("10D") == "10 of Diamonds" and D.card_name("QS") == "Queen of Spades"
    with pytest.raises(ValueError):
        D.parse("11H")


def test_auto_fill_shares_cards_evenly_and_is_repeatable():
    people = ["a", "b", "c", "d", "e"]
    out = D.assign_people("photo", people, seed=7)
    counts = Counter(out.values())
    assert set(counts) == set(people)
    assert max(counts.values()) - min(counts.values()) <= 1
    assert out == D.assign_people("photo", people, seed=7)
    assert out != D.assign_people("photo", people, seed=8)


def test_most_specific_rule_wins_card_then_rank_then_suit():
    out = D.assign_people("photo", ["auto"], rank_rules={"5": "gran"},
                          suit_rules={"H": ["mum", "aunt"]}, chosen={"5S": "me"})
    assert out["5S"] == "me"                                      # the card's own choice
    assert [out[c] for c in ("5H", "5D", "5C")] == ["gran"] * 3   # rank beats suit
    hearts = [out[r + "H"] for r in D.RANKS if r != "5"]
    assert set(hearts) == {"mum", "aunt"} and hearts[:4] == ["mum", "aunt", "mum", "aunt"]
    assert out["KS"] == "auto" and out["JK1"] == "auto"


def test_photos_differ_per_card_until_a_person_runs_out_and_pins_are_kept():
    assignment = {"AS": "a", "2S": "a", "3S": "a", "4S": "b"}
    photos = D.assign_photos(assignment, {"a": ["p1", "p2"], "b": []}, keep={"2S": "p1"})
    assert photos["2S"] == "p1"            # pinned
    assert photos["AS"] == "p2"            # a fresh photo, not the pinned one
    assert photos["3S"] in ("p1", "p2")    # out of photos: reuse
    assert photos["4S"] is None            # no photos of b


# --------------------------------------------------------------------------- render
def test_face_html_indices_pips_and_escaped_name():
    css = card_css(POKER)
    assert ".card" in css and "mm" in css
    seven = render_face("7H", POKER, "classic")
    assert seven.count("class='suit") == 7 + 2 and "red" in seven and "<img" not in seven
    queen = render_face("QS", POKER, "classic", photo=("/img/x", {"x": 40, "y": 30, "zoom": 2}),
                        name="<Bob>")
    assert "<img src='/img/x'" in queen and "scale(2)" in queen and "&lt;Bob&gt;" in queen
    assert "black" in queen and "art framed" in queen
    bled = render_face("5C", POKER, "photo", photo="/img/y", bleed=3)
    assert "width:69.5mm;height:94.9mm" in bled
    joker = render_face("JK2", POKER, "photo")
    assert "JOKER" in joker and "red" in joker


def test_back_pattern_and_photo():
    pat = render_back(POKER, "pattern", "#204060", "Smith <deck>")
    assert "lattice" in pat and "#204060" in pat and "Smith &lt;deck&gt;" in pat
    bad = render_back(POKER, "pattern", "red;background:url(x)", "")
    assert "url(x)" not in bad
    photo = render_back(POKER, "photo", "#204060", "T", photo="/img/z")
    assert "<img" in photo and "lattice" not in photo


# --------------------------------------------------------------------------- impose
@pytest.mark.parametrize("size,paper,per_page", [
    (POKER, "a4", 9), (BRIDGE, "a4", 9), (TRUMP, "a4", 6), (POKER, "letter", 9), (TRUMP, "letter", 6),
])
def test_grid_fits_expected_cards_inside_margins(size, paper, per_page):
    lay = grid_layout(size, paper)
    assert lay.per_page == per_page
    for s in lay.fronts + lay.backs:
        assert s.x >= 6 and s.y >= 6
        assert s.x + size.w <= lay.pw - 6 + 1e-6 and s.y + size.h <= lay.ph - 6 + 1e-6


def test_duplex_backs_mirror_columns_for_a_long_edge_flip():
    lay = grid_layout(POKER, "a4")
    for f, b in zip(lay.fronts, lay.backs):
        # Seen through the sheet, the back sits exactly behind its front.
        assert b.y == f.y
        assert b.x + POKER.w == pytest.approx(lay.pw - f.x)


def test_fold_layouts_mirror_across_the_fold():
    lay = fold_layout(POKER, "a4")      # landscape, vertical fold, 4 per sheet
    assert lay.fold == "v" and lay.per_page == 4 and lay.pw > lay.ph
    for f, b in zip(lay.fronts, lay.backs):
        assert not b.rotate and b.y == f.y
        assert (f.x + POKER.w + b.x) / 2 == pytest.approx(lay.pw / 2)
    lay = fold_layout(TRUMP, "a4")      # portrait, horizontal fold, backs turned 180°
    assert lay.fold == "h" and lay.per_page == 3
    for f, b in zip(lay.fronts, lay.backs):
        assert b.rotate and b.x == f.x
        assert (f.y + TRUMP.h + b.y) / 2 == pytest.approx(lay.ph / 2)


def test_home_print_page_counts():
    faces = [render_face(c, POKER, "classic") for c in D.card_ids()]
    back = render_back(POKER)
    doc = home_print_html(faces, back, POKER, "a4", "duplex", card_css=card_css(POKER))
    assert doc.count("class='sheet'") == sheet_count(54, POKER, "a4", "duplex") == 2 + 6 * 2
    assert "Alignment test" in doc and "50 mm" in doc
    doc = home_print_html(faces, back, POKER, "a4", "fronts")
    assert doc.count("class='sheet'") == 6 and "data-card='BACK'" not in doc
    doc = home_print_html(faces, back, POKER, "a4", "fold")
    assert doc.count("class='sheet'") == 14 and doc.count("data-card='BACK'") == 54
    with pytest.raises(ValueError):
        home_print_html(faces, back, POKER, "a4", "duplex", offset=(11, 0))
    with pytest.raises(ValueError):
        home_print_html(faces, back, POKER, "a5", "duplex")


def test_printer_html_one_card_per_page_with_bleed():
    doc = printer_html(["<div>1</div>", "<div>2</div>"], POKER, 3)
    assert "size:69.5mm 94.9mm" in doc and doc.count("class='sheet'") == 2


# --------------------------------------------------------------------------- web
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


def make_deck(client, svc, people=(ALICE, BOB, CAROL, DAN), **rules):
    r = client.post("/api/decks", json={"name": "Smith deck"})
    assert r.status_code == 201, r.text
    did = r.json()["id"]
    assert client.put(f"/api/decks/{did}/people", json={"people": list(people)}).status_code == 200
    if rules:
        assert client.put(f"/api/decks/{did}/rules", json=rules).status_code == 200
    job = run(client, svc, f"/api/decks/{did}/generate")
    assert job["status"] == "done", job
    return did


def test_create_generate_and_view_a_deck(app):
    client, svc = app
    did = make_deck(client, svc, rank={"5": [EVE]})
    assert [d["id"] for d in client.get("/api/decks").json()] == [did]
    v = client.get(f"/api/decks/{did}").json()
    cards = {c["id"]: c for c in v["cards"]}
    assert len(cards) == 54
    assert all(cards[r + s]["person_name"] == "Eve Brown" for r in ["5"] for s in D.SUITS)
    others = Counter(c["person"] for cid, c in cards.items() if not cid.startswith("5"))
    assert set(others) == {ALICE, BOB, CAROL, DAN}
    assert max(others.values()) - min(others.values()) <= 1
    # Each person's cards get different photos (they have 8 solo photos each).
    by_person = {}
    for c in cards.values():
        by_person.setdefault(c["person"], []).append(c["asset"])
    for assets in by_person.values():
        if len(assets) <= 8:
            assert len(set(assets)) == len(assets)
    # Solo photos come first: all 8 of Alice's solo photos are used before any group shot.
    solo = {uid(f"asset:Alice Smith-{i}") for i in range(8)}
    assert len(by_person[ALICE]) > 8 and solo <= set(by_person[ALICE])
    html = client.get(f"/decks/{did}/card/5H").text
    assert "data-card='5H'" in html and "/img/preview/" in html
    assert "data-card='BACK'" in client.get(f"/decks/{did}/card/BACK").text


def test_choose_pin_frame_and_regenerate_keeps_the_pinned_card(app):
    client, svc = app
    did = make_deck(client, svc)
    r = client.put(f"/api/decks/{did}/cards/KH", json={"person": FRANK})
    assert r.status_code == 200, r.text
    kh = next(c for c in r.json()["cards"] if c["id"] == "KH")
    assert kh["person_name"] == "Frank Nodob" and kh["chosen"] and kh["asset"]
    photo = uid("asset:Frank Nodob-5")
    r = client.put(f"/api/decks/{did}/cards/KH",
                   json={"asset": photo, "crop": {"x": 20, "y": 80, "zoom": 9}})
    kh = next(c for c in r.json()["cards"] if c["id"] == "KH")
    assert kh["pinned"] and kh["asset"] == photo and kh["crop"]["zoom"] == 3.0
    before = {c["id"]: c["asset"] for c in r.json()["cards"]}
    assert run(client, svc, f"/api/decks/{did}/generate", {"fresh": True})["status"] == "done"
    after = {c["id"]: c for c in client.get(f"/api/decks/{did}").json()["cards"]}
    assert after["KH"]["asset"] == photo and after["KH"]["person"] == FRANK
    assert after["KH"]["crop"]["x"] == 20
    assert sum(before[c] != after[c]["asset"] for c in before) > 10  # the rest reshuffled


def test_deck_validation(app):
    client, svc = app
    assert client.post("/api/decks", json={"name": "  "}).status_code == 400
    assert client.post("/api/decks", json={"name": "x", "kind": "tarot"}).status_code == 400
    assert client.get("/api/decks/zzz").status_code == 404
    assert client.get("/api/decks/0123456789ab").status_code == 404
    did = client.post("/api/decks", json={"name": "x"}).json()["id"]
    r = client.post(f"/api/decks/{did}/generate", json={})
    job = svc.jobs.wait(r.json()["id"])
    assert job.status == "error" and "Choose some people" in job.error
    assert client.put(f"/api/decks/{did}/options", json={"size": "huge"}).status_code == 400
    assert client.put(f"/api/decks/{did}/options", json={"back_colour": "red"}).status_code == 400
    assert client.put(f"/api/decks/{did}/rules", json={"rank": {"11": [ALICE]}}).status_code == 400
    assert client.put(f"/api/decks/{did}/people", json={"people": ["../etc"]}).status_code == 404
    assert client.put(f"/api/decks/{did}/cards/ZZ", json={"pinned": True}).status_code == 400
    assert client.post(f"/api/decks/{did}/export", json={}).status_code == 400  # not made yet
    v = client.put(f"/api/decks/{did}/options",
                   json={"face_style": "classic", "back_colour": "#112233", "size": "bridge"}).json()
    assert v["options"]["face_style"] == "classic" and v["options"]["size"] == "bridge"
    assert sum(c["photo"] for c in v["cards"]) == 18
    assert client.put(f"/api/decks/{did}/name", json={"name": "Jones"}).json()["options"]["back_title"] == "Jones"
    assert client.delete(f"/api/decks/{did}").status_code == 200
    assert client.get(f"/api/decks/{did}").status_code == 404


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_home_and_printer_pdfs(app):
    client, svc = app
    did = make_deck(client, svc)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "home", "mode": "duplex"})
    assert job["status"] == "done", job
    name = job["result"]["files"][0]
    assert name.startswith(f"cards-{did}-home-a4-duplex-")
    r = client.get(f"/exports/{name}")
    assert r.status_code == 200
    pdf = PdfReader(svc.export_path(name))
    assert len(pdf.pages) == 14
    box = pdf.pages[0].mediabox
    assert round(float(box.width) / 72 * 25.4) == 210 and round(float(box.height) / 72 * 25.4) == 297

    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "printer"})
    assert job["status"] == "done", job
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    assert len(pdf.pages) == 108
    box = pdf.pages[0].mediabox
    assert float(box.width) / 72 * 25.4 == pytest.approx(69.5, abs=0.3)
    assert float(box.height) / 72 * 25.4 == pytest.approx(94.9, abs=0.3)
    assert [e["kind"] for e in client.get(f"/api/decks/{did}").json()["exports"]] == \
        ["printer-poker", "home-a4-duplex"]


# --------------------------------------------------------------------------- web UI
def test_next_photo_candidates_and_framing_pin_the_card(app):
    client, svc = app
    did = make_deck(client, svc)
    cards = {c["id"]: c for c in client.get(f"/api/decks/{did}").json()["cards"]}
    before = cards["QH"]
    r = client.post(f"/api/decks/{did}/cards/QH/cycle")
    assert r.status_code == 200, r.text
    qh = next(c for c in r.json()["cards"] if c["id"] == "QH")
    assert qh["asset"] != before["asset"] and qh["person"] == before["person"] and qh["pinned"]

    cands = client.get(f"/api/decks/{did}/cards/QH/candidates").json()
    assert cands["person_id"] == qh["person"] and cands["candidates"]
    assert [c["id"] for c in cands["candidates"] if c["current"]] == [qh["asset"]]
    others = [c for c in r.json()["cards"] if c["id"] != "QH" and c["asset"]]
    for c in cands["candidates"]:
        names = {o["name"] for o in others if o["asset"] == c["id"]}
        assert (c["used_on"] in names) if names else c["used_on"] is None
    # Another person's photos, and the back's photos (any deck person).
    frank = client.get(f"/api/decks/{did}/cards/QH/candidates", params={"person_id": FRANK}).json()
    assert frank["person_id"] == FRANK and frank["candidates"]
    assert client.get(f"/api/decks/{did}/cards/BACK/candidates").json()["person_id"] == ALICE
    assert client.get(f"/api/decks/{did}/cards/ZZ/candidates").status_code == 400

    r = client.put(f"/api/decks/{did}/cards/2C", json={"pinned": False})
    r = client.put(f"/api/decks/{did}/cards/2C", json={"crop": {"x": 10, "y": 90, "zoom": 2}})
    assert next(c for c in r.json()["cards"] if c["id"] == "2C")["pinned"]

    empty = client.post("/api/decks", json={"name": "Empty"}).json()["id"]
    assert client.post(f"/api/decks/{empty}/cards/QH/cycle").status_code == 400


def test_cards_pages_render(app):
    client, svc = app
    r = client.get("/cards")
    assert r.status_code == 200 and "No decks yet" in r.text and 'href="/cards" class="on"' in r.text
    assert 'class="yearpick"' not in r.text
    did = client.post("/api/decks", json={"name": "Smith <deck>"}).json()["id"]
    r = client.get(f"/cards/{did}")
    assert r.status_code == 200
    assert "Smith &lt;deck&gt;" in r.text and "Make deck" in r.text and "Alice Smith" in r.text
    assert 'id="grid"' not in r.text  # no cards until the deck is made
    did = make_deck(client, svc)
    run(client, svc, f"/api/decks/{did}/generate")
    r = client.get(f"/cards/{did}")
    assert r.text.count('class="ctile') == 55 and "Update deck" in r.text
    assert f'/decks/{did}/card/5H' in r.text and 'data-cid="BACK"' in r.text
    assert "Smith deck" in client.get("/cards").text
    assert client.get("/cards/0123456789ab", follow_redirects=False).status_code == 303


def test_deck_export_labels():
    from immichcal.web.pages import deck_export_label
    assert deck_export_label("home-a4-duplex") == "Home print, A4, double-sided"
    assert deck_export_label("home-letter-fold") == "Home print, US Letter, fold and glue"
    assert deck_export_label("printer-bridge") == "Printer PDF, bridge"
    assert deck_export_label("printer-trump") == "Printer PDF, Trumps 62 × 100 mm"
    assert deck_export_label("leaflet-a4") == "Rules leaflet, A4"
    assert deck_export_label("images-poker") == "Card images (ZIP), poker"
    assert deck_export_label("stats") == "Stats (CSV)"
    assert deck_export_label("odd") == "odd"


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_image_pack_zip(app):
    import io
    import zipfile

    from PIL import Image
    client, svc = app
    did = make_deck(client, svc)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "images"})
    assert job["status"] == "done", job
    name = job["result"]["files"][0]
    assert name.startswith(f"cards-{did}-images-poker-") and name.endswith(".zip")
    assert client.get(f"/exports/{name}").status_code == 200
    with zipfile.ZipFile(svc.export_path(name)) as z:
        files = z.namelist()
        assert len(files) == 56 and files[0] == "01-AS-front.png" and files[53] == "54-JK2-front.png"
        assert "back.png" in files and "README.txt" in files
        readme = z.read("README.txt").decode()
        assert "825 x 1125 px at 300 DPI" in readme and "01-AS-front.png" in readme
        for f in ("01-AS-front.png", "13-KS-front.png", "54-JK2-front.png"):
            img = Image.open(io.BytesIO(z.read(f))).convert("RGB")
            assert img.size == (825, 1125)
            # A photo card's photo runs into the bleed: no white strip from a misaligned cut.
            w, h = img.size
            edges = [img.getpixel((x, y)) for x, y in ((1, h // 2), (w - 2, h // 2), (w // 2, 1), (w // 2, h - 2))]
            assert all(min(p) < 235 for p in edges), (f, edges)
    kinds = [e["kind"] for e in client.get(f"/api/decks/{did}").json()["exports"]]
    assert kinds == ["images-poker"]

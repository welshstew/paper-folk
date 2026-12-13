"""Trump Cards: packs, balancing, card faces, and the deck API."""

import datetime as dt
import statistics

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich, uid
from pypdf import PdfReader

from immichcal.cards import trumps as T
from immichcal.cards.sizes import CARD_SIZES
from immichcal.cards.trumps_render import (render_rules_card, render_title_card, render_trump,
                                           rules_leaflet_html)
from immichcal.pdf import find_browser
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service
from immichcal.web.trumps import real_values

KEY = "secret-key-ABCD1234"
TRUMP = CARD_SIZES["trump"]
ALICE, BOB, CAROL = uid("person:Alice Smith"), uid("person:Bob Smith"), uid("person:Carol Jones")
DAN, EVE, FRANK = uid("person:Dan Brown"), uid("person:Eve Brown"), uid("person:Frank Nodob")


# --------------------------------------------------------------------------- engine
def test_packs_are_valid_and_keys_unique():
    keys = [c.key for _, cats in T.PACKS.values() for c in cats]
    assert len(keys) == len(set(keys))
    for c in T.CATEGORIES.values():
        assert c.hi > c.lo and c.name
        assert T.category_from(c.to_dict()) == c
    assert {"office", "roast", "real"} <= set(T.PACKS)
    assert not T.CATEGORIES["looroll"].higher and T.CATEGORIES["farter"].higher
    assert all(k in T.CATEGORIES for k in T.DEFAULT_CATEGORIES)


def test_category_validation():
    good = T.CATEGORIES["speed"].to_dict()
    with pytest.raises(ValueError, match="more than"):
        T.category_from({**good, "lo": 5, "hi": 5})
    with pytest.raises(ValueError, match="name"):
        T.category_from({**good, "name": "  "})
    with pytest.raises(ValueError, match="key"):
        T.category_from({**good, "key": "bad key!"})
    with pytest.raises(ValueError, match="4 to 6"):
        T.check_categories([good] * 3)
    with pytest.raises(ValueError, match="twice"):
        T.check_categories([good] * 4)


def test_balanced_deck_is_much_fairer_than_random():
    import random
    rng = random.Random(3)
    n, c = 30, 6
    cols = [rng.sample(range(n), n) for _ in range(c)]
    rand = [[(cols[k][i] + .5) / n for k in range(c)] for i in range(n)]
    G = T.balance(n, c, seed=1)
    s, r = T.strengths(G), T.strengths(rand)
    assert max(s) - min(s) < 0.2 < max(r) - min(r)
    sums = [sum(row) for row in G]
    assert max(sums) - min(sums) < 0.5
    # Every category still has one value per level: a top card and a bottom card.
    for k in range(c):
        assert sorted(round(G[i][k] * n - .5) for i in range(n)) == list(range(n))


def test_balance_keeps_fixed_values_and_honours_nudges():
    n, c = 16, 5
    fixed = {(i, 0): (i + .5) / n for i in range(n)}  # a real-data column
    fixed[(3, 2)] = 0.0
    G = T.balance(n, c, fixed, nudges=[(5, 1), (5, 4)], seed=2)
    assert all(G[i][k] == g for (i, k), g in fixed.items())
    assert G[5][1] >= 2 / 3 and G[5][4] >= 2 / 3
    s = T.strengths(G)
    assert statistics.pstdev(s) < 0.1


def test_values_follow_direction_and_keep_order_with_jitter():
    up, down = T.CATEGORIES["speed"], T.CATEGORIES["grumpy"]  # 1-50 mph ▲, 0-20 ▼
    n = 30
    for cat in (up, down):
        vals = [T.value_from((i + .5) / n, cat, n, jitter=(-.5 if i % 2 else .5)) for i in range(n)]
        g = [T.goodness(v, cat) for v in vals]
        assert g == sorted(g) and cat.lo <= min(vals) and max(vals) <= cat.hi
    assert T.value_from(1.0, down, n) == 0 and T.value_from(1.0, up, n) == 50
    assert T.fmt(42, up) == "42 mph" and T.fmt(73, T.CATEGORIES["tidy"]) == "73%"
    assert T.fmt(3.5, T.CATEGORIES["cuddle"]) == "3.5"   # 1-10 range keeps a decimal
    assert T.fmt(None, up) == "?"
    assert [T.code(i) for i in (0, 3, 4, 29)] == ["A1", "A4", "B1", "H2"]


def test_real_values():
    today = dt.date(2026, 12, 12)
    r = real_values({"birthDate": "2015-12-25"}, today, 8)
    assert r == {"photos": 8, "age": 10, "birthday": 13}
    r = real_values({"birthDate": "2000-02-29"}, dt.date(2027, 3, 1), None)
    assert r["age"] == 27 and r["birthday"] == 365  # next: 29 Feb 2028
    assert real_values({}, today)["age"] is None


def test_card_html():
    cats = [T.CATEGORIES[k] for k in ("speed", "grumpy", "cuddle", "snack")]
    html = render_trump({"title": "Bob <3", "fact": "Eats & runs",
                         "stats": {"speed": 42, "grumpy": 3, "cuddle": 7.5}},
                        cats, TRUMP, "/img/preview/x", code="C3", super_trump=True)
    assert "Bob &lt;3" in html and "Eats &amp; runs" in html and ">C3<" in html
    assert "42 mph" in html and "7.5" in html and ">?<" in html  # snack missing
    assert html.count("▼") == 1 and "SUPER TRUMP" in html
    assert "width:62mm;height:100mm" in html
    assert "width:68mm;height:106mm" in render_trump({"title": "x"}, cats, TRUMP, bleed=3)
    t = render_title_card("Smiths <deck>", cats, TRUMP, ["/a", "/b"])
    assert "Smiths &lt;deck&gt;" in t and t.count("<img") == 2 and "Trump Cards" in t
    assert "Top Trumps" not in t + render_rules_card(TRUMP)
    leaflet = rules_leaflet_html("Smiths", cats, [("A1", "Bob")])
    assert "Upside down!" in leaflet and "<b>A1</b> Bob" in leaflet and "Lowest wins" in leaflet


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


def make_trumps(client, svc, people=(ALICE, BOB, CAROL, DAN, EVE, FRANK)):
    r = client.post("/api/decks", json={"name": "Smith Trumps", "kind": "trumps"})
    assert r.status_code == 201, r.text
    did = r.json()["id"]
    assert r.json()["kind"] == "trumps" and len(r.json()["categories"]) == 6
    assert client.put(f"/api/decks/{did}/people", json={"people": list(people)}).status_code == 200
    job = run(client, svc, f"/api/decks/{did}/generate")
    assert job["status"] == "done", job
    return did


def test_make_a_trumps_deck(app):
    client, svc = app
    did = make_trumps(client, svc)
    v = client.get(f"/api/decks/{did}").json()
    cards = v["cards"]
    # 6 people, so two cards each to reach the 12-card minimum.
    assert len(cards) == 12 and [c["code"] for c in cards[:5]] == ["A1", "A2", "A3", "A4", "B1"]
    titles = [c["title"] for c in cards]
    assert "Alice Smith" in titles and "Alice Smith (2)" in titles
    assert all(c["asset"] for c in cards)
    assert len({c["asset"] for c in cards}) == 12  # everyone has 8 photos: no repeats
    for c in cards:
        assert set(c["stats"]) == {k["key"] for k in v["categories"]}
        assert all(v_ is not None for v_ in c["stats"].values())
        assert 0 <= c["strength"] <= 1
    s = [c["strength"] for c in cards]
    assert max(s) - min(s) < 0.35
    assert client.get("/api/decks").json()[0]["cards"] == 12
    for cid in (cards[0]["id"], "BACK", "TITLE", "RULES"):
        r = client.get(f"/decks/{did}/card/{cid}")
        assert r.status_code == 200 and "class='card" in r.text
    assert "Trump Cards" in client.get(f"/decks/{did}/card/TITLE").text
    # Playing-card-only things are refused.
    assert client.put(f"/api/decks/{did}/rules", json={"rank": {"K": [ALICE]}}).status_code == 400
    assert client.put(f"/api/decks/{did}/options", json={"size": "poker"}).status_code == 400
    assert client.put(f"/api/decks/{did}/options",
                      json={"colour": "#aa3300", "codes": False}).json()["options"]["colour"] == "#aa3300"


def test_edit_lock_nudge_super_and_rebalance(app):
    client, svc = app
    did = make_trumps(client, svc)
    v = client.get(f"/api/decks/{did}").json()
    a, b = v["cards"][0], v["cards"][1]
    url = f"/api/decks/{did}/cards/{a['id']}"
    r = client.put(url, json={"title": "Grandad", "fact": "Naps for England", "stats": {"speed": 49}})
    assert r.status_code == 200, r.text
    c = next(x for x in r.json()["cards"] if x["id"] == a["id"])
    assert c["title"] == "Grandad" and c["stats"]["speed"] == 49 and c["locked"] == ["speed"]
    assert client.put(url, json={"stats": {"speed": 999}}).status_code == 400
    # Locked values survive a rebalance; others move.
    before = {x["id"]: x["stats"] for x in client.get(f"/api/decks/{did}").json()["cards"]}
    after = client.post(f"/api/decks/{did}/rebalance").json()["cards"]
    assert next(x for x in after if x["id"] == a["id"])["stats"]["speed"] == 49
    assert any(x["stats"] != before[x["id"]] for x in after)
    # Unlock.
    c = next(x for x in client.put(url, json={"stats": {"speed": None}}).json()["cards"]
              if x["id"] == a["id"])
    assert c["locked"] == []
    # "Good at" puts the card in the top third.
    c = next(x for x in client.put(url, json={"good_at": ["cuddle", "brain"]}).json()["cards"]
              if x["id"] == a["id"])
    cat = T.CATEGORIES["cuddle"]
    assert T.goodness(c["stats"]["cuddle"], cat) >= 0.6
    assert client.put(url, json={"good_at": ["cuddle", "brain", "speed"]}).status_code == 400
    # Super Trump: the best value everywhere; only one per deck; Kryptonite.
    v = client.put(url, json={"super": True}).json()
    c = next(x for x in v["cards"] if x["id"] == a["id"])
    assert c["super"] and c["stats"]["grumpy"] == 0 and c["stats"]["speed"] == 50
    v = client.put(f"/api/decks/{did}/cards/{b['id']}", json={"super": True}).json()
    assert [x["super"] for x in v["cards"][:2]] == [False, True]
    assert client.put(f"/api/decks/{did}/kryptonite", json={"card": b["id"]}).status_code == 400
    v = client.put(f"/api/decks/{did}/kryptonite", json={"card": a["id"]}).json()
    assert v["kryptonite"] == a["id"]
    assert "Beaten only by Grandad" in client.get(f"/decks/{did}/card/{b['id']}").text


def test_categories_real_data_and_cards(app):
    client, svc = app
    did = make_trumps(client, svc)
    office = [c.to_dict() for c in T.PACKS["office"][1][:4]]
    real = [T.CATEGORIES["age"].to_dict(), T.CATEGORIES["photos"].to_dict()]
    renamed = {**office[0], "name": "Fashionably Late"}
    r = client.put(f"/api/decks/{did}/categories", json={"categories": [renamed] + office[1:] + real})
    assert r.status_code == 200, r.text
    v = r.json()
    assert [k["name"] for k in v["categories"]][0] == "Fashionably Late"
    by_title = {c["title"]: c for c in v["cards"]}
    assert by_title["Eve Brown"]["stats"]["age"] == real_values(
        {"birthDate": "2015-12-25"}, dt.date.today())["age"]
    assert by_title["Frank Nodob"]["stats"]["age"] is None  # no date of birth: never made up
    assert by_title["Frank Nodob"]["shown"]["age"] == "?"
    assert by_title["Alice Smith"]["stats"]["photos"] == 12  # 8 solo + 4 group shots
    assert all(c["stats"]["tardiness"] is not None for c in v["cards"])
    # Real data can't be typed in.
    cid = v["cards"][0]["id"]
    assert client.put(f"/api/decks/{did}/cards/{cid}", json={"stats": {"age": 3}}).status_code == 400
    assert client.put(f"/api/decks/{did}/categories",
                      json={"categories": office[:3]}).status_code == 400

    # Add a card, move it to the front, delete it.
    v = client.post(f"/api/decks/{did}/cards", json={"person": EVE}).json()
    new = v["cards"][-1]
    assert len(v["cards"]) == 13 and new["title"] == "Eve Brown (3)" and new["asset"]
    v = client.put(f"/api/decks/{did}/cards/{new['id']}/place", json={"to": 0}).json()
    assert v["cards"][0]["id"] == new["id"] and v["cards"][0]["code"] == "A1"
    v = client.delete(f"/api/decks/{did}/cards/{new['id']}").json()
    assert len(v["cards"]) == 12
    assert client.delete(f"/api/decks/{did}/cards/{v['cards'][0]['id']}").status_code == 400  # minimum

    # Next photo and candidates work on trumps cards too.
    c0 = v["cards"][0]
    v2 = client.post(f"/api/decks/{did}/cards/{c0['id']}/cycle").json()
    assert v2["cards"][0]["asset"] != c0["asset"] and v2["cards"][0]["pinned"]
    cands = client.get(f"/api/decks/{did}/cards/{c0['id']}/candidates").json()
    assert cands["person_id"] == c0["person"] and any(x["current"] for x in cands["candidates"])


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_trumps_pdfs(app):
    client, svc = app
    did = make_trumps(client, svc)
    job = run(client, svc, f"/api/decks/{did}/export",
              {"layout": "home", "mode": "duplex", "test_page": False})
    assert job["status"] == "done", job
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    assert len(pdf.pages) == 6   # 14 cards (title + 12 + rules), 6 per page: 3 sheets × 2 sides
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "printer"})
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    assert len(pdf.pages) == 28
    box = pdf.pages[0].mediabox
    assert float(box.width) / 72 * 25.4 == pytest.approx(68, abs=0.3)
    assert float(box.height) / 72 * 25.4 == pytest.approx(106, abs=0.3)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "leaflet"})
    assert job["status"] == "done", job
    name = job["result"]["files"][0]
    assert f"cards-{did}-leaflet-a4-" in name
    assert "Upside down!" in PdfReader(svc.export_path(name)).pages[0].extract_text()


def test_trumps_pages_render(app):
    client, svc = app
    did = make_trumps(client, svc)
    r = client.get("/cards")
    assert r.status_code == 200 and "Trump Cards · 12 cards" in r.text
    assert f"/decks/{did}/card/TITLE" in r.text
    r = client.get(f"/cards/{did}")
    assert r.status_code == 200
    assert "Pages.trumps(" in r.text and 'id="stats"' in r.text and "Office legends" in r.text
    assert r.text.count('class="ttile ctile') == 13  # 12 cards and the back
    assert "Rules leaflet PDF" in r.text and "Top Trumps" not in r.text


def test_stats_csv(app):
    import csv
    import io
    client, svc = app
    did = make_trumps(client, svc)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "csv"})
    assert job["status"] == "done", job
    name = job["result"]["files"][0]
    assert name.startswith(f"cards-{did}-stats-") and name.endswith(".csv")
    text = open(svc.export_path(name), encoding="utf-8-sig").read()
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0][:4] == ["Code", "Name on card", "Person", "Fun fact"]
    assert "Speed (highest wins, mph)" in rows[0] and "Morning Grumpiness (lowest wins)" in rows[0]
    assert len(rows) == 13 and rows[1][0] == "A1" and rows[1][2] == "Alice Smith"
    # Playing decks have no stats.
    r = client.post("/api/decks", json={"name": "Cards"})
    assert client.post(f"/api/decks/{r.json()['id']}/export", json={"layout": "csv"}).status_code == 400


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_trumps_image_pack(app):
    import io
    import zipfile

    from PIL import Image
    client, svc = app
    did = make_trumps(client, svc)
    job = run(client, svc, f"/api/decks/{did}/export", {"layout": "images"})
    assert job["status"] == "done", job
    with zipfile.ZipFile(svc.export_path(job["result"]["files"][0])) as z:
        files = z.namelist()
        assert files[0] == "01-title-front.png" and files[1] == "02-A1-Alice-Smith-front.png"
        assert files[13] == "14-rules-front.png" and "back.png" in files
        img = Image.open(io.BytesIO(z.read(files[1])))
        assert img.size == (807, 1256)


def test_office_team_deck(tmp_path):
    """The mock's office team (--team) makes a full 12-card deck, one card per colleague."""
    with MockImmich(key=KEY, team=True) as m:
        team = [p for p in m.world.people if p["name"] and p["name"] not in
                {"Alice Smith", "Bob Smith", "Carol Jones", "Dan Brown", "Eve Brown", "Frank Nodob", "Hidden Henry"}]
        assert len(team) == 12
        svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
        client = TestClient(create_app(svc))
        assert client.post("/api/settings", json={"immich_url": m.url, "api_key": KEY}).status_code == 200
        did = client.post("/api/decks", json={"name": "Office Trumps", "kind": "trumps"}).json()["id"]
        client.put(f"/api/decks/{did}/people", json={"people": [p["id"] for p in team]})
        assert run(client, svc, f"/api/decks/{did}/generate")["status"] == "done"
        cards = client.get(f"/api/decks/{did}").json()["cards"]
        assert len(cards) == 12 and len({c["person"] for c in cards}) == 12 and all(c["asset"] for c in cards)
    # Without --team the family is unchanged.
    with MockImmich(key=KEY) as m:
        assert len(m.world.people) == 8

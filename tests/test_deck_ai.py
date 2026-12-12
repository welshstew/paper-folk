"""AI looks for card decks: generate, choose, fall back to the photo, delete, render."""

import base64
import io
import os
import re

import pytest
from fake_ai import KEYS, FakeAI
from PIL import Image
from test_trumps import ALICE, BOB, CAROL, DAN, EVE, FRANK, KEY, make_trumps, run  # noqa: F401
from test_trumps import app, mock  # noqa: F401

from immichcal.web.deck_ai import CARD_PRESETS


@pytest.fixture
def fake():
    f = FakeAI()
    yield f
    f.close()


@pytest.fixture
def ai_app(app, fake):  # noqa: F811
    client, svc = app
    r = client.put("/api/ai/providers/gemini",
                   json={"enabled": True, "api_key": KEYS["gemini"], "base_url": fake.url})
    assert r.status_code == 200, r.text
    return client, svc


def redness(blob):
    r, g, b = Image.open(io.BytesIO(blob)).convert("RGB").resize((1, 1)).getpixel((0, 0))
    return r - (g + b) / 2


def test_presets_describe_a_style_only():
    names = " ".join(p["prompt"] + p["name"] for ps in CARD_PRESETS.values() for p in ps).lower()
    for brand in ("marvel", "dc ", "pokemon", "pokémon", "top trumps", "star wars", "disney"):
        assert brand not in names
    assert {p["key"] for p in CARD_PRESETS["trumps"]} >= {"comic", "hologram", "hero", "sport", "poster"}


def test_card_ai_versions(ai_app):
    client, svc = ai_app
    did = make_trumps(client, svc)
    v = client.get(f"/api/decks/{did}").json()
    assert v["ai"]["providers"] == ["gemini"] and v["ai"]["presets"]["cards"][0]["key"] == "comic"
    c0 = v["cards"][0]
    job = run(client, svc, f"/api/decks/{did}/ai", {
        "cards": [c0["id"]], "prompt": CARD_PRESETS["trumps"][0]["prompt"], "provider": "gemini",
        "variants": 2, "preset": "comic"})
    assert job["status"] == "done" and job["result"]["made"] == 2, job
    v = client.get(f"/api/decks/{did}").json()
    versions = v["ai"]["variants"][c0["id"]]
    assert len(versions) == 2 and v["ai"]["chosen"][c0["id"]] == versions[0]["id"]
    img = client.get(versions[0]["url"])
    assert img.status_code == 200 and redness(img.content) > 50
    assert client.get(versions[0]["thumb_url"]).status_code == 200
    page = client.get(f"/decks/{did}/card/{c0['id']}").text
    assert f"/img/deck-ai/{did}/{versions[0]['id']}" in page and "/img/preview/" not in page

    # Exports embed the AI version.
    d = svc.decks.load(did)
    faces, _ = svc._trumps_faces(d, embed=True)
    src = re.search(r"src='data:image/jpeg;base64,([^']+)'", faces[1]).group(1)
    assert redness(base64.b64decode(src)) > 50

    # Back to the original, then the second version.
    v = client.put(f"/api/decks/{did}/ai/choose", json={"card": c0["id"], "variant": None}).json()
    assert c0["id"] not in v["ai"]["chosen"]
    assert f"/img/preview/{c0['asset']}" in client.get(f"/decks/{did}/card/{c0['id']}").text
    v = client.put(f"/api/decks/{did}/ai/choose",
                   json={"card": c0["id"], "variant": versions[1]["id"]}).json()
    assert v["ai"]["chosen"][c0["id"]] == versions[1]["id"]
    other = v["cards"][1]["id"]
    assert client.put(f"/api/decks/{did}/ai/choose",
                      json={"card": other, "variant": versions[1]["id"]}).status_code == 404

    # A new photo on the card shows that photo, not the old photo's AI version.
    client.post(f"/api/decks/{did}/cards/{c0['id']}/cycle")
    page = client.get(f"/decks/{did}/card/{c0['id']}").text
    assert "/img/deck-ai/" not in page

    # Delete a version: file and choice go.
    folder = os.path.join(svc.paths.config, "ai", f"deck-{did}")
    assert len(os.listdir(folder)) == 2
    v = client.delete(f"/api/decks/{did}/ai/{versions[1]['id']}").json()
    assert len(v["ai"]["variants"][c0["id"]]) == 1 and c0["id"] not in v["ai"]["chosen"]
    assert len(os.listdir(folder)) == 1
    # Deleting the deck removes the folder.
    assert client.delete(f"/api/decks/{did}").status_code == 200
    assert not os.path.exists(folder)


def test_refusals_validation_and_back(ai_app):
    client, svc = ai_app
    did = make_trumps(client, svc)
    cards = client.get(f"/api/decks/{did}").json()["cards"]
    job = run(client, svc, f"/api/decks/{did}/ai", {
        "cards": [cards[0]["id"], cards[1]["id"]], "prompt": "REFUSE this", "provider": "gemini"})
    assert job["status"] == "done" and job["result"]["made"] == 0 and job["result"]["failed"] == 2
    assert client.get(f"/api/decks/{did}").json()["ai"]["errors"]
    bad = [({"cards": [], "prompt": "a style", "provider": "gemini"}, 400),
           ({"cards": [cards[0]["id"]], "prompt": "", "provider": "gemini"}, 400),
           ({"cards": [cards[0]["id"]], "prompt": "a style", "provider": "openai"}, 400),
           ({"cards": [cards[0]["id"]], "prompt": "a style", "provider": "gemini", "variants": 4}, 400),
           ({"cards": ["nope"], "prompt": "a style", "provider": "gemini"}, 404)]
    for body, code in bad:
        assert client.post(f"/api/decks/{did}/ai", json=body).status_code == code, body
    # The back: needs a back photo first.
    body = {"cards": ["BACK"], "prompt": CARD_PRESETS["back"][0]["prompt"], "provider": "gemini"}
    assert client.post(f"/api/decks/{did}/ai", json=body).status_code == 400
    client.put(f"/api/decks/{did}/cards/BACK", json={"asset": cards[0]["asset"]})
    job = run(client, svc, f"/api/decks/{did}/ai", body)
    assert job["result"]["made"] == 1
    assert "/img/deck-ai/" in client.get(f"/decks/{did}/card/BACK").text
    # Removing a card drops its versions too.
    job = run(client, svc, f"/api/decks/{did}/ai",
              {"cards": [cards[2]["id"]], "prompt": "a style", "provider": "gemini"})
    client.post(f"/api/decks/{did}/cards", json={"person": EVE})
    v = client.delete(f"/api/decks/{did}/cards/{cards[2]['id']}").json()
    assert cards[2]["id"] not in v["ai"]["variants"]


def test_playing_deck_ai_and_pages(ai_app):
    client, svc = ai_app
    r = client.post("/api/decks", json={"name": "Smiths"})
    did = r.json()["id"]
    client.put(f"/api/decks/{did}/people", json={"people": [ALICE, BOB]})
    assert run(client, svc, f"/api/decks/{did}/generate")["status"] == "done"
    v = client.get(f"/api/decks/{did}").json()
    assert v["ai"]["presets"]["cards"][0]["key"] == "royal"
    job = run(client, svc, f"/api/decks/{did}/ai",
              {"cards": ["KH", "QS"], "prompt": "royal portrait", "provider": "gemini"})
    assert job["result"]["made"] == 2
    assert "/img/deck-ai/" in client.get(f"/decks/{did}/card/KH").text
    page = client.get(f"/cards/{did}").text
    assert "AI look for every card" in page and 'class="cd-ai"' in page
    # Without a service switched on, the page says where to do it.
    client.put("/api/ai/providers/gemini", json={"enabled": False})
    page = client.get(f"/cards/{did}").text
    assert "AI look for every card" not in page and "Switch on an AI image service" in page

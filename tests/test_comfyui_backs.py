"""Card-back art from ComfyUI's Make-a-picture workflow."""
import io

import pytest
from fake_comfyui import FakeComfy, all_builtin_files
from PIL import Image
from test_cards import app, make_deck, mock, run  # noqa: F401

from immichcal.web.deck_ai import same_either_way_up


@pytest.fixture
def comfy():
    f = FakeComfy(files=all_builtin_files())
    yield f
    f.close()


def png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_same_either_way_up():
    # scattered shapes on a plain background, with a plain band below the middle for the seam
    from PIL import ImageDraw
    im = Image.new("RGB", (240, 400), (180, 230, 200))
    d = ImageDraw.Draw(im)
    for x, y in ((20, 20), (150, 60), (60, 140), (170, 300), (40, 330)):
        d.ellipse([x, y, x + 40, y + 40], fill=(30, 90, 40))
    d.rectangle([100, 0, 120, 30], fill=(200, 40, 40))          # a red mark only at the top
    blob, mirrored = same_either_way_up(png(im))
    out = Image.open(io.BytesIO(blob)).convert("RGB")
    assert mirrored and out.size == (240, 400)
    turned = out.rotate(180)
    diff = max(abs(a - b) for x in range(0, 240, 9) for y in range(0, 400, 9)
               for a, b in zip(out.getpixel((x, y)), turned.getpixel((x, y))))
    assert diff < 40                                             # JPEG noise only
    assert out.getpixel((out.width // 2, 395))[0] > 150          # the red mark, turned round at the bottom


def test_dense_patterns_are_kept_as_made():
    im = Image.new("RGB", (240, 400))
    for y in range(400):
        for x in range(0, 240, 2):
            im.putpixel((x, y), (255, 200, 0) if (x // 10 + y // 10) % 2 else (10, 20, 80))
    blob, mirrored = same_either_way_up(png(im))
    assert not mirrored and Image.open(io.BytesIO(blob)).size == (240, 400)


def test_back_art_needs_comfyui(app):  # noqa: F811
    client, svc = app
    did = make_deck(client, svc)
    r = client.post(f"/api/decks/{did}/back-art", json={"prompt": "Stars"})
    assert r.status_code == 400 and "ComfyUI" in r.json()["error"]
    assert 'id="back-art"' not in client.get(f"/cards/{did}").text
    r = client.put(f"/api/decks/{did}/options", json={"back_style": "art"})
    assert r.status_code == 400 and "back art first" in r.json()["error"]


@pytest.mark.parametrize("kind", ["playing", "trumps", "pairs"])
def test_make_choose_print_and_delete_back_art(app, comfy, kind):  # noqa: F811
    client, svc = app
    assert client.put("/api/ai/providers/comfyui", json={"enabled": True, "base_url": comfy.url}).json()["ready"]
    if kind == "playing":
        did = make_deck(client, svc)
    else:
        did = client.post("/api/decks", json={"name": "Backs", "kind": kind}).json()["id"]
    page = client.get(f"/cards/{did}").text
    assert 'id="back-art"' in page and "Art deco" in page

    job = run(client, svc, f"/api/decks/{did}/back-art", {"prompt": "Gold stars on navy", "preset": None})
    assert job["status"] == "done", job
    sent = list(comfy.prompts.values())[-1]["graph"]
    texts = [n["inputs"].get("text") for n in sent.values() if n["_meta"]["title"] == "PF Prompt"]
    assert texts[0].startswith("Gold stars on navy. Flat design.") and "No text" in texts[0]
    size = next(n["inputs"] for n in sent.values() if n["_meta"]["title"] == "PF Size")
    assert size["height"] > size["width"] if kind != "pairs" else size["height"] == size["width"]  # card-shaped

    v = client.get(f"/api/decks/{did}").json()
    art = v["ai"]["back_art"]["made"]
    assert len(art) == 1 and art[0]["current"]
    assert v["options"]["back_style"] == "art" and v["options"]["back_art"] == art[0]["id"]
    back = client.get(f"/decks/{did}/card/BACK").text
    assert f"/img/deck-ai/{did}/{art[0]['id']}" in back
    assert client.get(art[0]["thumb_url"]).status_code == 200

    client.put(f"/api/decks/{did}/options", json={"back_style": "pattern"})
    assert "lattice" in client.get(f"/decks/{did}/card/BACK").text
    r = client.put(f"/api/decks/{did}/options", json={"back_style": "art", "back_art": "nope"})
    assert r.status_code == 400
    client.put(f"/api/decks/{did}/options", json={"back_style": "art", "back_art": art[0]["id"]})

    client.delete(f"/api/decks/{did}/ai/{art[0]['id']}")
    v = client.get(f"/api/decks/{did}").json()
    assert v["options"]["back_style"] == "pattern" and not v["options"]["back_art"]
    assert v["ai"]["back_art"]["made"] == []

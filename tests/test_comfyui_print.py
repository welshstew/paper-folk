"""Print help from ComfyUI: the print check, Sharpen for print, cut-out face stickers."""
import io
import os
import zipfile

import pytest
from fake_comfyui import FakeComfy, all_builtin_files
from PIL import Image
from test_double import gen, needs_browser  # noqa: F401
from test_web import YEAR, app, finalize, generated, mock, paths, run_job  # noqa: F401

from immichcal.web.print_ai import dpi_for, slot_mm, sticker


@pytest.fixture
def comfy():
    f = FakeComfy(files=all_builtin_files(), extra_classes=("RemBGSession+", "ImageRemoveBackground+"))
    yield f
    f.close()


def setup(c, url):
    assert c.put("/api/ai/providers/comfyui", json={"enabled": True, "base_url": url}).json()["ready"]


def png_rgba(w=400, h=300):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    im.paste((200, 50, 50, 255), (100, 60, 300, 280))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- helpers
def test_slot_sizes_and_dpi():
    assert slot_mm("a3-double", 1) == 395 and slot_mm("a4-double", 4) == pytest.approx(139.5)
    # a 1152 px AI version on a whole A3 Double page is about 74 DPI; sharpened to 4200, 270
    assert dpi_for(1152, "a3-double", 1) == 74 and dpi_for(4200, "a3-double", 1) == 270


def test_sticker_crops_and_adds_a_white_edge():
    s = Image.open(io.BytesIO(sticker(png_rgba(), size=600)))
    assert s.mode == "RGBA" and s.getpixel((0, 0))[3] == 0          # transparent outside
    # cropped to the person plus the edge: the 200 x 220 red block fills it
    assert abs(s.width / s.height - 200 / 220) < 0.1
    edge = s.getpixel((s.width // 2, 3))
    assert edge[3] > 0 and edge[:3] == (255, 255, 255)               # white edge above the person
    assert s.getpixel((s.width // 2, s.height // 2))[:3] == (200, 50, 50)


# --------------------------------------------------------------------------- sharpen
def comfy_set(c, svc):
    # one photo a month: a whole page, where a 1 MP AI version prints soft
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True, "photos": 1})
    assert run_job(c, svc, f"/api/calendars/{YEAR}/generate", {"fresh": True})[0]["status"] == "done"
    photos = [p["id"] for p in c.get(f"/api/calendars/{YEAR}/months/3").json()["photos"]][:1]
    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "Space", "prompt": "Add a robot", "provider": "comfyui", "photos": photos, "variants": 1}).json()
    res, _ = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{s['id']}/generate")
    assert res["result"]["made"] == 1
    vid = c.get(f"/api/calendars/{YEAR}/ai").json()["variants"][photos[0]][0]["id"]
    c.post(f"/api/calendars/{YEAR}/ai/choose", json={"asset_id": photos[0], "variant_id": vid})
    return photos[0], vid


def test_sharpen_for_print(generated, comfy):  # noqa: F811
    c, svc, _ = generated
    setup(c, comfy.url)
    asset, vid = comfy_set(c, svc)
    chk = c.get(f"/api/calendars/{YEAR}/print-check").json()
    assert chk["ready"] and [x["variant"] for x in chk["a3-double"]] == [vid]
    assert chk["a3-double"][0]["dpi"] < 200 and chk["a3-double"][0]["month_name"] == "March"
    page = c.get(f"/calendar/{YEAR}/ai").text
    assert 'id="sharpen"' in page and "Sharp enough to print?" in page
    assert "may print soft" in c.get(f"/exports?year={YEAR}").text

    finalize(c)
    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sharpen")
    assert res["status"] == "done" and res["result"]["made"] == 1, res
    assert any("Real-ESRGAN" in m for m in job.history)
    ov = c.get(f"/api/calendars/{YEAR}/ai").json()
    new = ov["chosen"][asset]
    assert new != vid
    v = next(x for x in ov["variants"][asset] if x["id"] == new)
    assert v["kind"] == "sharpened" and v["sharpened_from"] == vid and max(v["px"]) == 4200
    assert any(x["id"] == vid for x in ov["variants"][asset])     # the version itself stays
    with open(os.path.join(svc.paths.config, "ai", str(YEAR), v["file"]), "rb") as f:
        assert max(Image.open(f).size) == 4200
    g = list(comfy.prompts.values())[-1]["graph"]
    assert g["2"]["inputs"]["model_name"] == "RealESRGAN_x4.pth" and max(g["4"]["inputs"]["width"],
                                                                         g["4"]["inputs"]["height"]) == 4200
    assert c.get(f"/api/calendars/{YEAR}").json()["finalized_at"] is None   # March changed
    assert c.get(f"/api/calendars/{YEAR}/print-check").json()["a3-double"] == []
    assert "Sharpened" in c.get(f"/calendar/{YEAR}/ai").text
    r = c.post(f"/api/calendars/{YEAR}/ai/sharpen", json={})
    assert r.status_code == 400 and "Nothing to sharpen" in r.json()["error"]


def test_sharpen_needs_comfyui(generated, comfy):  # noqa: F811
    c, svc, _ = generated
    setup(c, comfy.url)
    comfy_set(c, svc)
    c.put("/api/ai/providers/comfyui", json={"enabled": False})
    r = c.post(f"/api/calendars/{YEAR}/ai/sharpen", json={})
    assert r.status_code == 400 and "needs ComfyUI" in r.json()["error"]
    assert "Switch on" in c.get(f"/calendar/{YEAR}/ai").text


# --------------------------------------------------------------------------- stickers
@needs_browser
def test_vistaprint_pack_with_stickers(gen, paths, comfy):  # noqa: F811
    c, svc = gen
    setup(c, comfy.url)
    finalize(c)
    assert "Add cut-out face stickers" in c.get(f"/exports?year={YEAR}").text
    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/vistaprint", {"format": "a4-double", "stickers": True})
    assert res["status"] == "done" and res["result"]["stickers"] == 5, res
    with zipfile.ZipFile(os.path.join(paths.output, res["result"]["files"][0])) as z:
        stickers = sorted(f for f in z.namelist() if f.startswith("stickers/"))
        assert stickers[0] == "stickers/02-28 Carol Jones.png" and len(stickers) == 5
        s = Image.open(io.BytesIO(z.read(stickers[0])))
        assert s.mode == "RGBA" and s.getpixel((0, 0))[3] == 0
        assert "stickers/" in z.read("README.txt").decode()
    # the fake's cut-out workflow was the built-in BiRefNet one
    assert any("RemoveBackground" in {n["class_type"] for n in p["graph"].values()} for p in comfy.prompts.values())


def test_stickers_need_comfyui(gen):  # noqa: F811
    c, svc = gen
    finalize(c)
    r = c.post(f"/api/calendars/{YEAR}/vistaprint", json={"format": "a4-double", "stickers": True})
    assert r.status_code == 400 and "Cut-out stickers need ComfyUI" in r.json()["error"]


# --------------------------------------------------------------------------- fill to fit
def test_cell_shapes_crop_loss_and_padding():
    from immichcal.web.print_ai import cell_ratios, crop_loss, fill_pad
    assert cell_ratios(1) == [round(279 / 181, 3)]
    assert cell_ratios(2) == [round(139.5 / 181, 3)] * 2
    r3 = cell_ratios(3)
    assert r3[0] == round(186 / 181, 3) and r3[1] == round(93 / 90.5, 3)
    assert len(cell_ratios(9)) == 9
    assert crop_loss(4 / 3, 4 / 3) == 0 and round(crop_loss(0.75, 1.5), 2) == 0.5
    assert fill_pad(300, 400, 1.5) == (150, 0, 150, 0)            # portrait into wide: sides
    assert fill_pad(400, 300, 0.75) == (0, 116, 0, 117)           # wide into tall: top and bottom
    assert fill_pad(100, 100, 5.0) == (75, 0, 75, 0)              # at most 2.5 times as wide


def test_paste_back_keeps_the_photo_and_adds_edges():
    from immichcal.web.print_ai import paste_back
    photo = Image.new("RGB", (400, 300), (20, 120, 220))
    filled = Image.new("RGB", (300, 150), (230, 30, 30))         # the AI's smaller, wider picture
    b1, b2 = io.BytesIO(), io.BytesIO()
    photo.save(b1, "JPEG")
    filled.save(b2, "JPEG")
    out = Image.open(io.BytesIO(paste_back(b1.getvalue(), b2.getvalue(), (100, 0, 100, 0)))).convert("RGB")
    assert out.size == (600, 300)
    assert out.getpixel((300, 150))[2] > 200 and out.getpixel((300, 2))[2] > 200   # photo, top edge kept
    assert out.getpixel((20, 150))[0] > 200                                         # new edge


def test_fill_to_fit(generated, comfy):  # noqa: F811
    c, svc, _ = generated
    setup(c, comfy.url)
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True, "photos": 2, "format": "a4-double"})
    assert run_job(c, svc, f"/api/calendars/{YEAR}/generate", {"fresh": True})[0]["status"] == "done"
    chk = c.get(f"/api/calendars/{YEAR}/print-check").json()
    assert chk["fill_ready"] and chk["cropped"]
    x = chk["cropped"][0]
    assert x["loss"] >= 30 and x["variant"] is None and x["cell"] < 1          # a 4:3 photo in a tall cell
    page = c.get(f"/calendar/{YEAR}/ai").text
    assert 'id="fill-check"' in page and 'id="fill-all"' in page
    c.post(f"/api/calendars/{YEAR}/finalize", json={"finalized": False})
    assert "a third or more to the crop" in c.get(f"/exports?year={YEAR}").text

    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/ai/fill", {"assets": [x["asset"]]})
    assert res["status"] == "done" and res["result"]["made"] == 1, res
    graph = list(comfy.prompts.values())[-1]["graph"]
    pad = next(n["inputs"] for n in graph.values() if n["_meta"]["title"] == "PF Pad")
    assert pad["top"] > 0 and pad["bottom"] > 0 and pad["left"] == 0             # taller, not wider
    after = c.get(f"/api/calendars/{YEAR}/print-check").json()["cropped"]
    y = next(i for i in after if i["asset"] == x["asset"])
    assert y["from_filled"] and y["loss"] < 5 and y["filled"][0]["chosen"]
    img = Image.open(io.BytesIO(c.get(y["filled"][0]["url"]).content)).convert("RGB")
    assert abs(img.width / img.height - x["cell"]) < 0.05
    assert img.getpixel((img.width // 2, 2))[0] > 180                            # the fake's red edge
    # back to the cropped photo: the filled version stays, to choose again
    c.post(f"/api/calendars/{YEAR}/ai/choose", json={"asset_id": x["asset"], "variant_id": None})
    z = next(i for i in c.get(f"/api/calendars/{YEAR}/print-check").json()["cropped"] if i["asset"] == x["asset"])
    assert not z["from_filled"] and len(z["filled"]) == 1 and not z["filled"][0]["chosen"]


def test_fill_needs_comfyui(generated):  # noqa: F811
    c, _, _ = generated
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True})
    r = c.post(f"/api/calendars/{YEAR}/ai/fill", json={})
    assert r.status_code == 400 and "ComfyUI" in r.json()["error"]

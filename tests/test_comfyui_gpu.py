"""Real jobs on a ComfyUI server. Skipped unless COMFYUI_URL is set:

    COMFYUI_URL=http://tower:8188 GPU_TEST_OUT=gpu-test-output python -m pytest -v tests/test_comfyui_gpu.py

COMFYUI_WORKFLOW picks the edit workflow (default: the built-in default); COMFYUI_UPSCALE,
COMFYUI_CUTOUT, COMFYUI_FILL and COMFYUI_GENERATE pick the others, e.g. COMFYUI_CUTOUT=cutout-rembg.
COMFYUI_OVERRIDES is JSON in the Settings format, {workflow id: {box id: {input: value}}}, for a server whose model
files have other names, e.g. on tower:

    COMFYUI_WORKFLOW=edit-qwen-image-2.1 \\
    COMFYUI_OVERRIDES='{"edit-qwen-image-2.1": {"2": {"unet_name": "my-qwen-fp8.safetensors"}}}'

The first job after ComfyUI starts loads the models: on a 12 GB RX 6750 XT with models on a hard
disk that took 16 minutes, so the timeout is long. Each test saves the result and a before/after
picture to GPU_TEST_OUT for a person to judge the faces. The prompts add original characters only.
"""
import io
import json
import os

import pytest
from PIL import Image

from immichcal.ai.providers import make

URL = os.environ.get("COMFYUI_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL, reason="set COMFYUI_URL to a running ComfyUI server")
FAMILY = os.path.join(os.path.dirname(__file__), "assets", "family", "photos")


@pytest.fixture
def out_dir(tmp_path):
    d = os.environ.get("GPU_TEST_OUT") or str(tmp_path)
    os.makedirs(d, exist_ok=True)
    return d


@pytest.fixture
def comfy():
    cfg = {"base_url": URL, "overrides": json.loads(os.environ.get("COMFYUI_OVERRIDES") or "{}")}
    if os.environ.get("COMFYUI_WORKFLOW"):
        cfg["model"] = os.environ["COMFYUI_WORKFLOW"]
    return make("comfyui", cfg, timeout=3600)


def side_by_side(before, after, path, h=600):
    a = Image.open(io.BytesIO(before)).convert("RGB")
    b = Image.open(io.BytesIO(after)).convert("RGB")
    a = a.resize((int(a.width * h / a.height), h))
    b = b.resize((int(b.width * h / b.height), h))
    c = Image.new("RGB", (a.width + b.width + 10, h), "white")
    c.paste(a, (0, 0))
    c.paste(b, (a.width + 10, 0))
    c.save(path, quality=85)


def test_server_is_ready(comfy):
    msg = comfy.test()
    assert msg.startswith("Connected to ComfyUI") and "is ready" in msg, msg


def test_space_adventure_edit(comfy, out_dir):
    before = open(os.path.join(FAMILY, "alice-bob-group-0.jpg"), "rb").read()
    after = comfy.edit(before, "Add a friendly retro silver robot companion with round glowing eyes and a small "
                       "hovering drone beside the people, with a starry sci-fi glow in the sky, as if in an "
                       "original space-adventure film. Keep every person's face, hair and expression exactly "
                       "as they are.")
    img = Image.open(io.BytesIO(after))
    a = Image.open(io.BytesIO(before))
    assert abs(img.width / img.height - a.width / a.height) < 0.05   # same shape as the photo
    with open(os.path.join(out_dir, "comfyui-space.png"), "wb") as f:
        f.write(after)
    side_by_side(before, after, os.path.join(out_dir, "comfyui-space-before-after.jpg"))


def task_workflow(comfy, task):
    wid = os.environ.get(f"COMFYUI_{task.upper()}")
    return comfy.workflow(wid, task) if wid else comfy.workflow(None, task)


def test_sharpen_for_print(comfy, out_dir):
    """Real-ESRGAN to A3 print size: same picture, 4200 px on the long side."""
    from immichcal.ai.providers import fit_jpeg
    before = fit_jpeg(open(os.path.join(FAMILY, "alice-smith-2.jpg"), "rb").read(), 1152)[0]
    w, h = Image.open(io.BytesIO(before)).size
    target = (4200, round(4200 * h / w))
    after = comfy.run(task_workflow(comfy, "upscale"), image=before, size=target)
    assert Image.open(io.BytesIO(after)).size == target
    with open(os.path.join(out_dir, "comfyui-sharpened.png"), "wb") as f:
        f.write(after)


def test_cut_out_sticker(comfy, out_dir):
    """COMFYUI_CUTOUT=cutout-rembg on a server without BiRefNet."""
    from immichcal.web.print_ai import _bigger, sticker
    photo = Image.open(os.path.join(FAMILY, "bob-smith-1.jpg")).convert("RGB")
    w, h = photo.size
    face = photo.crop((int(w * .25), int(h * .05), int(w * .75), int(h * .7))).resize((250, 300))
    buf = io.BytesIO()
    face.save(buf, "JPEG")
    out = comfy.run(task_workflow(comfy, "cutout"), image=_bigger(buf.getvalue()))
    s = Image.open(io.BytesIO(sticker(out)))
    assert s.mode == "RGBA" and s.getpixel((0, 0))[3] == 0
    s.save(os.path.join(out_dir, "comfyui-sticker.png"))


def test_card_back(comfy, out_dir):
    """Z-Image-Turbo from a description: card-shaped, with nothing round the edge."""
    from immichcal.web.deck_ai import BACK_ART_PRESETS, NO_TEXT, same_either_way_up
    out = comfy.run(task_workflow(comfy, "generate"), prompt=BACK_ART_PRESETS[6]["prompt"] + NO_TEXT, size=(896, 1248))
    img = Image.open(io.BytesIO(out)).convert("RGB")
    assert img.size == (896, 1248)
    corners = [img.getpixel(p) for p in ((2, 2), (893, 2), (2, 1245), (893, 1245))]
    assert not all(min(c) > 235 for c in corners), "white corners: the model drew a card on paper"
    blob, _ = same_either_way_up(out)
    with open(os.path.join(out_dir, "comfyui-card-back.jpg"), "wb") as f:
        f.write(blob)


def test_fill_to_fit(comfy, out_dir):
    """A 4:3 photo filled out to a two-photo month's tall cell; the photo itself is unchanged."""
    from immichcal.ai.comfyui import edit_size
    from immichcal.ai.providers import fit_jpeg
    from immichcal.web.print_ai import FILL_PROMPT, cell_ratios, fill_pad, paste_back
    photo = fit_jpeg(open(os.path.join(FAMILY, "alice-smith-2.jpg"), "rb").read(), 1536)[0]
    w, h = Image.open(io.BytesIO(photo)).size
    cell = cell_ratios(2)[0]
    pad = fill_pad(w, h, cell)
    out = comfy.run(task_workflow(comfy, "fill"), image=photo, prompt=FILL_PROMPT, pad=pad,
                    size=edit_size(w + pad[0] + pad[2], h + pad[1] + pad[3], 1.0))
    filled = Image.open(io.BytesIO(paste_back(photo, out, pad))).convert("RGB")
    assert abs(filled.width / filled.height - cell) < 0.02
    from PIL import ImageStat
    k = filled.width / w
    edge = filled.crop((0, 0, filled.width, int(pad[1] * k * 0.8)) if pad[1] else (0, 0, int(pad[0] * k * 0.8), filled.height))
    assert max(ImageStat.Stat(edge).stddev) > 12, "the new edge is flat: the workflow didn't fill the padding"
    filled.save(os.path.join(out_dir, "comfyui-filled.jpg"), quality=90)
    side_by_side(photo, paste_back(photo, out, pad), os.path.join(out_dir, "comfyui-fill-before-after.jpg"))

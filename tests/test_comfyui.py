"""ComfyUI provider: workflows, PF boxes, checking a server, Settings, import, AI sets."""
import io
import json

import pytest
from fake_comfyui import FakeComfy, all_builtin_files
from PIL import Image
from test_ai import photo_bytes, redness
from test_web import (KEY, YEAR, app, generated, make_client, mock, paths,  # noqa: F401
                      run_job)

from immichcal.ai.comfyui import (ComfyClient, check_boxes, check_graph, edit_size, fill, load_builtins,
                                  parse_graph)
from immichcal.ai.providers import AIError, make


@pytest.fixture
def comfy():
    f = FakeComfy(files=all_builtin_files())
    yield f
    f.close()


def provider(url, **cfg):
    return make("comfyui", dict({"base_url": url}, **cfg))


# --------------------------------------------------------------------------- workflows
def test_builtins_have_their_boxes_and_models():
    lib = load_builtins()
    assert lib["edit-flux2-klein"].task == "edit"
    for wf in lib.values():
        assert check_boxes(wf.graph, wf.task) == [], wf.id
        files = {v for n in wf.graph.values() for v in n["inputs"].values()
                 if isinstance(v, str) and v.endswith(".safetensors")}
        assert files <= {m["file"] for m in wf.models}, wf.id   # every file is listed with a download link
        assert wf.licence and wf.about
        # nothing kept on the server: results come back through Preview Image
        assert all(n["class_type"] != "SaveImage" for n in wf.graph.values()), wf.id


def test_fill_puts_values_in_titled_boxes():
    wf = load_builtins()["edit-qwen-image-2.1"]
    g = fill(wf.graph, image="paper-folk/a.jpg [temp]", prompt="Add a robot", seed=7, size=(832, 1216),
             overrides={"2": {"unet_name": "other.safetensors"}})
    assert g["1"]["inputs"]["image"] == "paper-folk/a.jpg [temp]"
    assert g["8"]["inputs"]["prompt"] == "Add a robot"
    assert g["10"]["inputs"]["seed"] == 7
    assert (g["9"]["inputs"]["width"], g["9"]["inputs"]["height"]) == (832, 1216)
    assert (g["5"]["inputs"]["width"], g["5"]["inputs"]["height"]) == (832, 1216)  # both "PF Size" boxes
    assert g["2"]["inputs"]["unet_name"] == "other.safetensors"
    assert wf.graph["1"]["inputs"]["image"] == "example.png"  # the library copy is untouched


def test_edit_size_keeps_shape_near_one_megapixel():
    w, h = edit_size(4032, 3024)
    assert w % 16 == 0 and h % 16 == 0 and abs(w / h - 4 / 3) < 0.02 and 0.9e6 < w * h < 1.1e6


def test_parse_graph_explains_wrong_formats():
    with pytest.raises(ValueError, match="Export \\(API\\)"):
        parse_graph(json.dumps({"nodes": [], "links": [], "version": 0.4}))
    with pytest.raises(ValueError, match="isn't JSON"):
        parse_graph("{nope")
    with pytest.raises(ValueError, match="API format"):
        parse_graph(json.dumps({"1": {"inputs": {}}}))
    g = load_builtins()["edit-flux2-klein"].graph
    assert parse_graph(json.dumps({"prompt": g, "client_id": "x"})) == g   # a saved /prompt body


def test_check_lists_missing_models_and_custom_boxes(comfy):
    info = ComfyClient(comfy.url).object_info()
    g = load_builtins()["edit-flux2-klein"].graph
    assert check_graph(g, info)["ok"]
    info["UNETLoader"]["input"]["required"]["unet_name"] = [["flux-2-klein-4b-fp8.safetensors"]]
    c = check_graph(g, info)
    assert not c["ok"] and c["missing_files"][0]["file"] == "flux-2-klein-4b.safetensors"
    assert c["missing_files"][0]["choices"] == ["flux-2-klein-4b-fp8.safetensors"]
    assert check_graph(g, info, {"2": {"unet_name": "flux-2-klein-4b-fp8.safetensors"}})["ok"]
    g2 = dict(g, x={"class_type": "SomeCustomBox", "inputs": {}})
    assert check_graph(g2, info)["missing_nodes"] == ["SomeCustomBox"]


# --------------------------------------------------------------------------- provider
def test_edit_runs_the_workflow_and_keeps_nothing_on_the_server(comfy):
    p = provider(comfy.url)
    out = p.edit(photo_bytes(), "Add a friendly robot")
    assert redness(out) > 50
    (name, _), = comfy.uploads.items()
    assert name.startswith("paper-folk/") and name.endswith(" [temp]")   # ComfyUI's temp folder
    g = next(iter(comfy.prompts.values()))["graph"]
    assert g["8"]["inputs"]["text"] == "Add a friendly robot"
    assert g["19"]["class_type"] == "PreviewImage"
    seeds = {g["15"]["inputs"]["noise_seed"]}
    p.edit(photo_bytes(), "Again")
    seeds.add(list(comfy.prompts.values())[-1]["graph"]["15"]["inputs"]["noise_seed"])
    assert len(seeds) == 2   # a new seed for each version


def test_chosen_workflow_and_overrides_are_used(comfy):
    comfy.files.discard("qwen_image_2.1_int8_convrot.safetensors")
    comfy.files.add("my-qwen-fp8.safetensors")
    comfy.info = __import__("fake_comfyui").object_info(comfy.files)
    p = provider(comfy.url, model="edit-qwen-image-2.1")
    with pytest.raises(AIError, match="box 2 \\(UNETLoader\\).*not in list"):
        p.edit(photo_bytes(), "x")
    p = provider(comfy.url, model="edit-qwen-image-2.1",
                 overrides={"edit-qwen-image-2.1": {"2": {"unet_name": "my-qwen-fp8.safetensors"}}})
    assert redness(p.edit(photo_bytes(), "x")) > 50
    g = list(comfy.prompts.values())[-1]["graph"]
    assert g["2"]["inputs"]["unet_name"] == "my-qwen-fp8.safetensors"


def test_errors_while_running_are_reported(comfy):
    with pytest.raises(AIError, match="HIP out of memory"):
        provider(comfy.url).edit(photo_bytes(), "CRASH please")


def test_wrong_task_or_unknown_workflow(comfy):
    with pytest.raises(AIError, match="no ComfyUI workflow called nope"):
        provider(comfy.url, model="nope").edit(photo_bytes(), "x")


def test_timeout_cancels_only_our_job(comfy):
    comfy.polls_before_done = 10_000
    c = ComfyClient(comfy.url, timeout=1, poll_every=0.2)
    p = provider(comfy.url)
    p.client = c
    with pytest.raises(AIError, match="longer than"):
        p.edit(photo_bytes(), "slow")
    pid = list(comfy.prompts)[-1]
    assert ("POST", "/queue") in comfy.requests and comfy.interrupted == [pid]


def test_test_reports_gpu_and_readiness(comfy):
    msg = provider(comfy.url).test()
    assert "ComfyUI 0.49.0 on AMD Radeon RX 6750 XT (12 GB)" in msg and "is ready" in msg
    comfy.files.clear()
    comfy.info = __import__("fake_comfyui").object_info(set())
    msg = provider(comfy.url).test()
    assert "needs model files this server doesn't have: flux-2-klein-4b.safetensors" in msg


def test_not_comfyui_or_unreachable():
    with pytest.raises(AIError, match="Could not reach"):
        provider("http://127.0.0.1:9").test()


# --------------------------------------------------------------------------- settings
def setup(c, url):
    r = c.put("/api/ai/providers/comfyui", json={"enabled": True, "base_url": url})
    assert r.status_code == 200 and r.json()["ready"]


def test_settings_page_and_status(paths, comfy):  # noqa: F811
    c, svc = make_client(paths)
    page = c.get("/settings").text
    assert 'id="comfy-flows"' in page and "Export (API)" in page
    st = c.get("/api/comfyui/workflows").json()
    assert st["server"] is None and "not switched on" in st["error"]
    setup(c, comfy.url)
    st = c.get("/api/comfyui/workflows?refresh=1").json()
    assert st["server"] == "ok" and st["tasks"]["edit"]["workflow"] == "edit-flux2-klein"
    flows = {w["id"]: w for w in st["workflows"]}
    assert flows["edit-flux2-klein"]["check"]["ok"]
    sets = {(s["node"], s["input"]): s for s in flows["edit-flux2-klein"]["settings"]}
    assert sets[("3", "device")]["value"] == "default" and "cpu" in sets[("3", "device")]["choices"]
    assert c.post("/api/ai/providers/comfyui/test").json()["ok"]


def test_choose_workflow_and_override(paths, comfy):  # noqa: F811
    c, svc = make_client(paths)
    setup(c, comfy.url)
    st = c.put("/api/comfyui/tasks/edit", json={"workflow": "edit-qwen-image-2.1"}).json()
    assert st["tasks"]["edit"]["workflow"] == "edit-qwen-image-2.1"
    assert svc.comfy_provider().model == "edit-qwen-image-2.1"
    assert c.put("/api/comfyui/tasks/edit", json={"workflow": "nope"}).status_code == 404
    r = c.put("/api/comfyui/workflows/edit-flux2-klein/settings", json={"node": "3", "input": "device", "value": "cpu"})
    flows = {w["id"]: w for w in r.json()["workflows"]}
    assert flows["edit-flux2-klein"]["overrides"] == {"3": {"device": "cpu"}}
    # back to the workflow's own value clears the override
    c.put("/api/comfyui/workflows/edit-flux2-klein/settings", json={"node": "3", "input": "device", "value": None})
    assert svc.comfy_overrides() == {}
    assert c.put("/api/comfyui/workflows/edit-flux2-klein/settings",
                 json={"node": "3", "input": "nope", "value": "x"}).status_code == 400


def test_comfyui_url_from_env(paths, comfy):  # noqa: F811
    c, svc = make_client(paths, environ={"COMFYUI_URL": comfy.url})
    p = c.get("/api/ai/providers").json()["providers"]["comfyui"]
    assert p["enabled"] and p["ready"] and p["url_from_env"]
    assert "Set by the COMFYUI_URL" in c.get("/settings").text


def test_import_download_and_delete(paths, comfy):  # noqa: F811
    c, svc = make_client(paths)
    setup(c, comfy.url)
    g = json.loads(json.dumps(load_builtins()["edit-flux2-klein"].graph))
    g["2"]["inputs"]["unet_name"] = "my-own-model.safetensors"
    r = c.post("/api/comfyui/workflows", json={"name": "My look", "task": "edit", "workflow": json.dumps(g)})
    assert r.status_code == 200, r.text
    wid = r.json()["workflow"]["id"]
    assert r.json()["check"]["missing_files"][0]["file"] == "my-own-model.safetensors"
    st = c.get("/api/comfyui/workflows").json()
    assert any(w["id"] == wid and not w["builtin"] for w in st["workflows"])
    d = c.get(f"/api/comfyui/workflows/{wid}.json")
    assert d.json() == g and "paper-folk-My-look.json" in d.headers["content-disposition"]
    c.put("/api/comfyui/tasks/edit", json={"workflow": wid})
    assert c.delete(f"/api/comfyui/workflows/{wid}").status_code == 200
    assert svc.comfy_task_workflow("edit") == "edit-flux2-klein"     # back to the built-in
    assert c.delete("/api/comfyui/workflows/edit-flux2-klein").status_code == 400  # built-ins stay
    # missing boxes are explained, and UI-format files are turned away
    bad = {k: dict(v, _meta={"title": "x"}) for k, v in g.items()}
    r = c.post("/api/comfyui/workflows", json={"name": "Bad", "task": "edit", "workflow": json.dumps(bad)})
    assert r.status_code == 400 and "PF Image" in r.json()["error"]
    r = c.post("/api/comfyui/workflows", json={"name": "UI", "task": "edit",
                                                "workflow": json.dumps({"nodes": [], "links": []})})
    assert r.status_code == 400 and "Export (API)" in r.json()["error"]


# --------------------------------------------------------------------------- AI sets
def test_ai_set_with_comfyui(generated, comfy):  # noqa: F811
    c, svc, _ = generated
    setup(c, comfy.url)
    c.put(f"/api/calendars/{YEAR}/options", json={"ai_enabled": True})
    photos = [p["id"] for p in c.get(f"/api/calendars/{YEAR}/months/3").json()["photos"]][:2]
    s = c.post(f"/api/calendars/{YEAR}/ai/sets", json={
        "name": "Space", "prompt": "Add a friendly robot", "provider": "comfyui", "photos": photos,
        "variants": 2}).json()
    res, job = run_job(c, svc, f"/api/calendars/{YEAR}/ai/sets/{s['id']}/generate")
    assert res["status"] == "done" and res["result"]["made"] == 4, res
    assert any("Asking ComfyUI" in m for m in job.history)
    v = c.get(f"/api/calendars/{YEAR}/ai").json()["variants"][photos[0]][0]
    assert v["provider"] == "comfyui" and v["model"] == "edit-flux2-klein" and v["cost"] == 0
    img = c.get(v["url"]).content
    assert redness(img) > 50 and Image.open(io.BytesIO(img)).size[0] > 0

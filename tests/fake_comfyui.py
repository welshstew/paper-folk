"""A fake ComfyUI server for tests: /system_stats, /object_info, /upload/image, /prompt,
/history, /view, /queue and /interrupt.

/object_info describes every box the built-in workflows use, with the model files in
`files` as the server's choices, so a workflow can be "missing" a model. Running a
workflow doesn't run anything: the result depends on its boxes, so tests can tell the jobs
apart:

    ImageUpscaleWithModel   the photo, 4x larger
    RemoveBackground        the photo as an RGBA PNG, transparent outside a centred ellipse
    PF Pad                  the photo padded on each side, the padding filled red
    no PF Image             a solid green picture of PF Size
    otherwise               the photo tinted red at about 1 megapixel (like a real edit model)

A prompt containing "CRASH" fails while running, like a node raising an error.
"""

import io
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from fake_ai import multipart_parts, tint
from PIL import Image, ImageDraw

from immichcal.ai.comfyui import load_builtins

MODEL_INPUTS = ("unet_name", "clip_name", "vae_name", "lora_name", "model_name", "bg_removal_name",
                "ckpt_name")


def object_info(files, extra_classes=()):
    """Specs for every class in the built-ins (and extra_classes), model inputs as combos of `files`."""
    classes = {}
    for wf in load_builtins().values():
        for n in wf.graph.values():
            classes.setdefault(n["class_type"], set()).update(n["inputs"].keys())
    for c in extra_classes:
        classes.setdefault(c, set())
    info = {}
    for c, inputs in classes.items():
        req = {}
        for k in sorted(inputs):
            if k in MODEL_INPUTS:
                req[k] = [sorted(files)]
            elif k == "device":
                req[k] = [["default", "cpu"]]
            else:
                req[k] = ["*", {}]
        info[c] = {"input": {"required": req}, "output": ["IMAGE"], "name": c}
    return info



def api_path(path):
    """Answer only under /api, as ComfyUI will once the unprefixed routes are gone."""
    u = urlsplit(path)
    if not u.path.startswith("/api/"):
        return u._replace(path="/unprefixed" + u.path)       # falls through to 404
    return u._replace(path=u.path[4:])

class FakeComfy:
    def __init__(self, files=(), polls_before_done=1, extra_classes=()):
        self.files = set(files)
        self.info = object_info(self.files, extra_classes)
        self.polls_before_done = polls_before_done
        self.uploads = {}      # "subfolder/name [type]" -> bytes
        self.prompts = {}      # id -> {"graph", "polls", "result"}
        self.outputs = {}      # filename -> bytes
        self.requests = []
        self.interrupted = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, payload, ctype="application/json"):
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def do_GET(self):
                u = api_path(self.path)
                fake.requests.append(("GET", u.path))
                if u.path == "/system_stats":
                    return self.send(200, {"system": {"comfyui_version": "0.49.0", "os": "linux"},
                                           "devices": [{"name": "cuda:0 AMD Radeon RX 6750 XT : native",
                                                        "vram_total": 12868124672}]})
                if u.path == "/object_info":
                    return self.send(200, fake.info)
                if u.path.startswith("/history/"):
                    pid = u.path.rsplit("/", 1)[1]
                    p = fake.prompts.get(pid)
                    if not p:
                        return self.send(200, {})
                    p["polls"] += 1
                    if p["polls"] <= fake.polls_before_done:
                        return self.send(200, {})
                    return self.send(200, {pid: fake.finish(pid)})
                if u.path == "/queue":
                    running = [[0, pid, {}] for pid, p in fake.prompts.items()
                               if p["polls"] <= fake.polls_before_done]
                    return self.send(200, {"queue_running": running[:1], "queue_pending": running[1:]})
                if u.path == "/view":
                    q = parse_qs(u.query)
                    blob = fake.outputs.get(q["filename"][0])
                    return self.send(200, blob, "image/png") if blob else self.send(404, {"error": "nope"})
                return self.send(404, {"error": "not found"})

            def do_POST(self):
                body = self.body()
                u = api_path(self.path)
                fake.requests.append(("POST", u.path))
                if u.path == "/upload/image":
                    parts = multipart_parts(body, self.headers["Content-Type"])
                    name = re.search(rb'filename="([^"]+)"', body).group(1).decode()
                    sub = parts.get("subfolder", [b""])[0].decode()
                    typ = parts.get("type", [b"input"])[0].decode()
                    fake.uploads[f"{sub}/{name} [{typ}]" if sub else f"{name} [{typ}]"] = parts["image"][0]
                    return self.send(200, {"name": name, "subfolder": sub, "type": typ})
                if u.path == "/prompt":
                    req = json.loads(body)
                    errors = fake.validate(req["prompt"])
                    if errors:
                        return self.send(400, {"error": {"type": "prompt_outputs_failed_validation",
                                                         "message": "Prompt outputs failed validation"},
                                               "node_errors": errors})
                    pid = str(uuid.uuid4())
                    fake.prompts[pid] = {"graph": req["prompt"], "polls": 0}
                    return self.send(200, {"prompt_id": pid, "number": len(fake.prompts), "node_errors": {}})
                if u.path == "/queue":
                    return self.send(200, {})
                if u.path == "/interrupt":
                    fake.interrupted.append(json.loads(body or b"{}").get("prompt_id"))
                    return self.send(200, {})
                return self.send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # ---------------------------------------------------------------- the "server"
    def validate(self, graph):
        errors = {}
        for nid, n in graph.items():
            spec = self.info.get(n["class_type"])
            if not spec:
                errors[nid] = {"errors": [{"message": "Node does not exist", "details": n["class_type"]}],
                               "class_type": n["class_type"]}
                continue
            for k, v in n["inputs"].items():
                if k in MODEL_INPUTS and v not in self.files:
                    errors[nid] = {"errors": [{"message": "Value not in list",
                                               "details": f"{k}: '{v}' not in list"}],
                                   "class_type": n["class_type"]}
            if n["class_type"] == "LoadImage" and n["inputs"].get("image") not in self.uploads:
                errors[nid] = {"errors": [{"message": "Custom validation failed for node",
                                           "details": f"image - Invalid image file: {n['inputs'].get('image')}"}],
                               "class_type": "LoadImage"}
        return errors

    @staticmethod
    def titled(graph, title):
        return [nid for nid, n in graph.items() if (n.get("_meta") or {}).get("title") == title]

    def finish(self, pid):
        p = self.prompts[pid]
        g = p["graph"]
        if "result" not in p:
            texts = " ".join(str(v) for n in g.values() for v in n["inputs"].values() if isinstance(v, str))
            if "CRASH" in texts:
                p["result"] = {"status": {"status_str": "error", "completed": False, "messages": [
                    ["execution_error", {"node_id": "8", "node_type": "KSampler",
                                         "exception_message": "HIP out of memory."}]]}, "outputs": {}}
            else:
                img = self.make_image(g)
                fname = f"ComfyUI_temp_{uuid.uuid4().hex[:6]}_00001_.png"
                buf = io.BytesIO()
                img.save(buf, "PNG")
                self.outputs[fname] = buf.getvalue()
                out = self.titled(g, "PF Output")[0]
                p["result"] = {"status": {"status_str": "success", "completed": True, "messages": []},
                               "outputs": {out: {"images": [{"filename": fname, "subfolder": "", "type": "temp"}]}}}
        return dict(p["result"], prompt=[0, pid, g])

    def make_image(self, g):
        classes = {n["class_type"] for n in g.values()}
        img_nodes = self.titled(g, "PF Image")
        if not img_nodes:
            size = next(((g[n]["inputs"].get("width"), g[n]["inputs"].get("height"))
                         for n in self.titled(g, "PF Size") if "width" in g[n]["inputs"]), (1024, 1024))
            return Image.new("RGB", (int(size[0]), int(size[1])), (30, 200, 60))
        src = Image.open(io.BytesIO(self.uploads[g[img_nodes[0]]["inputs"]["image"]])).convert("RGB")
        if "ImageUpscaleWithModel" in classes:
            return src.resize((src.width * 4, src.height * 4))
        if "RemoveBackground" in classes:
            mask = Image.new("L", src.size, 0)
            ImageDraw.Draw(mask).ellipse((src.width * .2, src.height * .1, src.width * .8, src.height * .95), fill=255)
            out = src.convert("RGBA")
            out.putalpha(mask)
            return out
        pads = self.titled(g, "PF Pad")
        if pads:
            i = g[pads[0]]["inputs"]
            l, t, r, b = (int(i.get(k, 0)) for k in ("left", "top", "right", "bottom"))
            canvas = Image.new("RGB", (src.width + l + r, src.height + t + b), (220, 30, 30))
            canvas.paste(src, (l, t))
            return canvas
        src.thumbnail((1152, 1152))   # edit models return about 1 megapixel, like the real ones
        buf = io.BytesIO()
        src.save(buf, "JPEG")
        return Image.open(io.BytesIO(tint(buf.getvalue())))

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def all_builtin_files():
    return {m["file"] for wf in load_builtins().values() for m in wf.models}

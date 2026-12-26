"""ComfyUI: run a workflow on your own ComfyUI server instead of calling an image API.

A workflow is ComfyUI's API-format JSON (Workflow > Export (API)): {node id: {"class_type",
"inputs", "_meta": {"title"}}}. Paper Folk finds the boxes it fills in by their titles:

    PF Image     a Load Image box               the photo being changed
    PF Prompt    any text box                   the prompt (style, idea, what to fill in)
    PF Negative  any text box                   what to avoid (optional)
    PF Seed      a sampler or Random Noise box  a new seed each time (optional)
    PF Size      a latent, scheduler or resize box   output width and height (optional)
    PF Pad       a Pad Image for Outpainting box     pixels to add on each side (fill)
    PF Output    a Save Image or Preview Image box   where the result is read from

Several boxes may share a title (a latent and a scheduler both titled "PF Size"); each
gets the value. The photo is uploaded to ComfyUI's temp folder, and built-in workflows
end in Preview Image, so nothing is kept on the server once ComfyUI restarts.

Only ComfyUI's own HTTP API is used, under /api: /system_stats, /object_info, /upload/image,
/prompt, /history, /view, /queue and /interrupt. Paper Folk never installs anything
on the server.
"""

from __future__ import annotations

import copy
import io
import json
import os
import random
import time
import urllib.parse
import uuid

from .providers import AIError, Provider, _http, fit_jpeg, multipart

HERE = os.path.dirname(__file__)
BUILTIN_DIR = os.path.join(HERE, "workflows")

TITLES = ("PF Image", "PF Prompt", "PF Negative", "PF Seed", "PF Size", "PF Pad", "PF Output")

# What each kind of job needs from a workflow, and what it's for.
TASKS = {
    "edit": {"label": "Photo edit", "needs": ("PF Image", "PF Prompt", "PF Output"),
             "about": "Changes a photo from a prompt: the built-in ideas, card styles and your own prompts."},
    "upscale": {"label": "Sharpen for print", "needs": ("PF Image", "PF Output"),
                "about": "Enlarges a photo for printing at 300 DPI without changing what's in it."},
    "cutout": {"label": "Cut-out", "needs": ("PF Image", "PF Output"),
               "about": "Cuts the people out of a photo, leaving a transparent background."},
    "fill": {"label": "Fill to fit", "needs": ("PF Image", "PF Pad", "PF Output"),
             "about": "Extends a photo outwards to fill a wider or taller space."},
    "generate": {"label": "Make a picture", "needs": ("PF Prompt", "PF Output"),
                 "about": "Makes a new picture from a prompt: card backs, borders, cover art."},
}

MODEL_EXTS = (".safetensors", ".gguf", ".pth", ".pt", ".ckpt", ".bin", ".onnx", ".sft")
OUTPUT_CLASSES = ("SaveImage", "PreviewImage", "SaveImageAdvanced")


# --------------------------------------------------------------------------- workflows
class Workflow:
    """One workflow: its API-format graph plus what Paper Folk knows about it."""

    def __init__(self, meta, graph, builtin=False):
        self.id = meta["id"]
        self.name = meta.get("name") or self.id
        self.task = meta.get("task", "edit")
        self.about = meta.get("about", "")
        self.licence = meta.get("licence", "")
        self.models = meta.get("models") or []          # [{file, folder, url, size, licence}]
        self.speed = meta.get("speed", "")
        self.settings = meta.get("settings") or {}       # e.g. {"megapixels": 1.0}
        self.builtin = builtin
        self.graph = graph
        self.created = meta.get("created")

    def public(self):
        return {"id": self.id, "name": self.name, "task": self.task, "task_label": TASKS[self.task]["label"],
                "about": self.about, "licence": self.licence, "models": self.models, "speed": self.speed,
                "builtin": self.builtin, "boxes": sorted(set(titles(self.graph)))}


def titles(graph):
    return [t for n in graph.values() if (t := ((n.get("_meta") or {}).get("title") or "").strip()) in TITLES]


def nodes_titled(graph, title):
    return [nid for nid, n in graph.items() if ((n.get("_meta") or {}).get("title") or "").strip() == title]


def parse_graph(raw):
    """Read an API-format workflow, or explain why it isn't one."""
    try:
        g = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except ValueError:
        raise ValueError("That file isn't JSON.") from None
    if isinstance(g, dict) and "prompt" in g and isinstance(g["prompt"], dict) and "nodes" not in g:
        g = g["prompt"]  # a saved /prompt request body
    if isinstance(g, dict) and "nodes" in g and "links" in g:
        raise ValueError("This is ComfyUI's normal workflow format. In ComfyUI, use Workflow > Export (API) "
                         "and import that file instead.")
    if not isinstance(g, dict) or not g or not all(
            isinstance(n, dict) and isinstance(n.get("class_type"), str) and isinstance(n.get("inputs"), dict)
            for n in g.values()):
        raise ValueError("That isn't a ComfyUI workflow in API format (Workflow > Export (API)).")
    return g


def check_boxes(graph, task):
    """Problems with the PF titles for a task, as sentences (empty when fine)."""
    problems = []
    for t in TASKS[task]["needs"]:
        if not nodes_titled(graph, t):
            problems.append(f"No box titled “{t}”.")
    for nid in nodes_titled(graph, "PF Image"):
        if "image" not in graph[nid]["inputs"]:
            problems.append(f"“PF Image” (box {nid}) should be a Load Image box.")
    for nid in nodes_titled(graph, "PF Output"):
        if graph[nid]["class_type"] not in OUTPUT_CLASSES and "images" not in graph[nid]["inputs"]:
            problems.append(f"“PF Output” (box {nid}) should be a Save Image or Preview Image box.")
    for nid in nodes_titled(graph, "PF Prompt") + nodes_titled(graph, "PF Negative"):
        if _text_input(graph[nid]) is None:
            problems.append(f"Box {nid} ({graph[nid]['class_type']}) has no text to fill in.")
    return problems


def load_builtins(folder=BUILTIN_DIR):
    with open(os.path.join(folder, "catalogue.json"), encoding="utf-8") as f:
        cat = json.load(f)
    out = {}
    for meta in cat["workflows"]:
        with open(os.path.join(folder, meta["file"]), encoding="utf-8") as f:
            out[meta["id"]] = Workflow(meta, json.load(f), builtin=True)
    return out


# --------------------------------------------------------------------------- filling in
def _text_input(node):
    ins = node["inputs"]
    for k in ("prompt", "text", "value", "string", "text_g", "positive"):
        if k in ins and not isinstance(ins[k], list):
            return k
    return None


def _set_if(ins, keys, value):
    for k in keys:
        if k in ins and not isinstance(ins[k], list):
            ins[k] = value
            return True
    return False


def fill(graph, image=None, prompt=None, negative=None, seed=None, size=None, pad=None, overrides=None):
    """A copy of the graph with Paper Folk's values filled in. `image` is the uploaded name."""
    g = copy.deepcopy(graph)
    for nid, vals in (overrides or {}).items():
        if nid in g:
            for k, v in vals.items():
                if k in g[nid]["inputs"] and not isinstance(g[nid]["inputs"][k], list):
                    g[nid]["inputs"][k] = v
    for nid in nodes_titled(g, "PF Image"):
        if image is not None:
            g[nid]["inputs"]["image"] = image
    for title, text in (("PF Prompt", prompt), ("PF Negative", negative)):
        if text is None:
            continue
        for nid in nodes_titled(g, title):
            k = _text_input(g[nid])
            if k:
                g[nid]["inputs"][k] = text
    if seed is not None:
        for nid in nodes_titled(g, "PF Seed"):
            _set_if(g[nid]["inputs"], ("seed", "noise_seed", "value"), seed)
    if size:
        w, h = size
        for nid in nodes_titled(g, "PF Size"):
            ins = g[nid]["inputs"]
            _set_if(ins, ("width", "target_width", "resize_type.width"), int(w))
            _set_if(ins, ("height", "target_height", "resize_type.height"), int(h))
    if pad:
        for nid in nodes_titled(g, "PF Pad"):
            for side, v in zip(("left", "top", "right", "bottom"), pad):
                _set_if(g[nid]["inputs"], (side,), int(v))
    return g


# --------------------------------------------------------------------------- checking
def _options(spec):
    """The list of allowed values for a combo input in /object_info, or None."""
    if not spec:
        return None
    t = spec[0]
    if isinstance(t, list):
        return t
    if t == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        return spec[1].get("options")
    return None


def check_graph(graph, info, overrides=None):
    """What a server is missing to run this graph.

    Returns {"ok", "missing_nodes": [class], "missing_files": [{node, title, class_type, input,
    file, choices}]} where choices are the files of that kind the server does have."""
    g = fill(graph, overrides=overrides)
    missing_nodes = sorted({n["class_type"] for n in g.values() if n["class_type"] not in info})
    files = []
    for nid, n in g.items():
        spec = info.get(n["class_type"])
        if not spec:
            continue
        allspecs = dict((spec.get("input") or {}).get("required") or {})
        allspecs.update((spec.get("input") or {}).get("optional") or {})
        for k, v in n["inputs"].items():
            if not isinstance(v, str) or not v.lower().endswith(MODEL_EXTS):
                continue
            opts = _options(allspecs.get(k))
            if opts is None or v in opts:
                continue
            files.append({"node": nid, "title": (n.get("_meta") or {}).get("title") or n["class_type"],
                          "class_type": n["class_type"], "input": k, "file": v,
                          "choices": [o for o in opts if isinstance(o, str)]})
    return {"ok": not missing_nodes and not files, "missing_nodes": missing_nodes, "missing_files": files}


def describe_problems(check, models=()):
    """One sentence for a check_graph result."""
    if check["ok"]:
        return ""
    parts = []
    if check["missing_nodes"]:
        parts.append("needs custom boxes this server doesn't have: " + ", ".join(check["missing_nodes"]))
    if check["missing_files"]:
        parts.append("needs model files this server doesn't have: " +
                     ", ".join(sorted({f["file"] for f in check["missing_files"]})))
    return "; ".join(parts)


# --------------------------------------------------------------------------- the server
class ComfyClient:
    """Talks to one ComfyUI server."""

    def __init__(self, base, key="", timeout=1800, poll_every=1.0):
        self.base = base.rstrip("/")
        self.api = self.base + "/api"       # the unprefixed routes are deprecated
        self.key = key
        self.timeout = timeout
        self.poll_every = poll_every
        self.client_id = "paper-folk-" + uuid.uuid4().hex[:8]
        self._info = None

    def _headers(self, extra=None):
        h = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        h.update(extra or {})
        return h

    def get_json(self, path, timeout=30):
        _, raw, _ = _http("GET", self.api + path, self._headers(), timeout=timeout)
        try:
            return json.loads(raw)
        except ValueError:
            raise AIError(f"ComfyUI sent something that isn't JSON from {path}. Is the address right?") from None

    def system_stats(self):
        return self.get_json("/system_stats", timeout=20)

    def object_info(self):
        if self._info is None:
            self._info = self.get_json("/object_info", timeout=120)
        return self._info

    def upload(self, blob, name, ctype="image/jpeg"):
        """Put a photo in ComfyUI's temp folder; returns the value for a Load Image box."""
        body, mtype = multipart({"type": "temp", "subfolder": "paper-folk", "overwrite": "true"},
                                [("image", (name, blob, ctype))])
        _, raw, _ = _http("POST", self.api + "/upload/image", self._headers({"Content-Type": mtype}),
                          body, timeout=120)
        r = json.loads(raw)
        path = f"{r['subfolder']}/{r['name']}" if r.get("subfolder") else r["name"]
        return f"{path} [{r.get('type') or 'temp'}]"

    def queue(self, graph):
        """Send a filled-in graph to ComfyUI's queue; returns its prompt id. A workflow the
        server can't run (a missing model, box or photo) is explained in a sentence."""
        import urllib.error
        import urllib.request
        body = json.dumps({"prompt": graph, "client_id": self.client_id}).encode()
        req = urllib.request.Request(self.api + "/prompt", data=body, method="POST",
                                     headers=self._headers({"Content-Type": "application/json"}))
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                res = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise AIError("ComfyUI (or the proxy in front of it) refused the API key.", status=e.code) from None
            raise AIError(self._explain(e.read().decode(errors="replace")), status=e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise AIError(f"Could not reach ComfyUI: {getattr(e, 'reason', e)}") from None
        if res.get("node_errors"):
            raise AIError(self._explain(json.dumps(res)))
        return res["prompt_id"]

    @staticmethod
    def _explain(text):
        """Turn ComfyUI's validation error into a sentence."""
        try:
            body = json.loads(text)
        except ValueError:
            return f"ComfyUI can't run this workflow: {text[:300]}"
        msgs = []
        for nid, e in (body.get("node_errors") or {}).items():
            for err in e.get("errors") or []:
                msgs.append(f"box {nid} ({e.get('class_type')}): {err.get('details') or err.get('message')}")
        if msgs:
            return "ComfyUI can't run this workflow: " + "; ".join(msgs[:4])
        err = body.get("error") or {}
        return "ComfyUI can't run this workflow: " + (err.get("message") or text)[:300]

    def wait(self, prompt_id, progress=None):
        end = time.time() + self.timeout
        while time.time() < end:
            h = self.get_json(f"/history/{prompt_id}", timeout=30)
            entry = h.get(prompt_id)
            if entry:
                st = entry.get("status") or {}
                if st.get("status_str") == "error":
                    msg = next((m[1] for m in st.get("messages") or [] if m[0] == "execution_error"), {})
                    raise AIError("ComfyUI stopped with an error in box "
                                  f"{msg.get('node_id', '?')} ({msg.get('node_type', '?')}): "
                                  f"{(msg.get('exception_message') or 'unknown error').strip()[:300]}")
                if st.get("completed", True) and entry.get("outputs") is not None:
                    return entry
            elif progress:
                progress(self._position(prompt_id))
            time.sleep(self.poll_every)
        self.cancel(prompt_id)
        raise AIError(f"ComfyUI took longer than {self.timeout // 60} minutes, so the job was cancelled.")

    def _position(self, prompt_id):
        try:
            q = self.get_json("/queue", timeout=10)
        except AIError:
            return None
        if any(item[1] == prompt_id for item in q.get("queue_running") or []):
            return 0
        pending = sorted(q.get("queue_pending") or [], key=lambda item: item[0])
        for i, item in enumerate(pending, 1):
            if item[1] == prompt_id:
                return i
        return None

    def cancel(self, prompt_id):
        """Take our job off the queue, and stop it if it's the one running (never anyone else's)."""
        try:
            _http("POST", self.api + "/queue", self._headers({"Content-Type": "application/json"}),
                  json.dumps({"delete": [prompt_id]}).encode(), timeout=10)
            if self._position(prompt_id) == 0:
                _http("POST", self.api + "/interrupt", self._headers({"Content-Type": "application/json"}),
                      json.dumps({"prompt_id": prompt_id}).encode(), timeout=10)
        except AIError:
            pass

    def fetch(self, img):
        q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                    "type": img.get("type", "output")})
        return _http("GET", f"{self.api}/view?{q}", self._headers(), timeout=120)[1]

    def run(self, graph, progress=None):
        """Queue a filled-in graph and return the images its PF Output boxes made (bytes)."""
        outs = nodes_titled(graph, "PF Output")
        pid = self.queue(graph)
        entry = self.wait(pid, progress)
        images = []
        for nid in outs:
            for img in (entry["outputs"].get(nid) or {}).get("images") or []:
                images.append(self.fetch(img))
        if not images:
            raise AIError("ComfyUI finished but the “PF Output” box made no picture.")
        return images


# --------------------------------------------------------------------------- sizes
def edit_size(w, h, megapixels=1.0, step=16):
    """Output size near `megapixels` with the photo's shape, in multiples of `step`."""
    scale = (megapixels * 1_000_000 / (w * h)) ** 0.5
    return max(step, round(w * scale / step) * step), max(step, round(h * scale / step) * step)


# --------------------------------------------------------------------------- provider
class ComfyUI(Provider):
    """The ComfyUI provider. `model` names the workflow used for photo edits.

    cfg also carries "library" ({id: Workflow}, built-in and imported) and "overrides"
    ({workflow id: {node id: {input: value}}}, e.g. a different model file)."""
    name = "comfyui"

    def __init__(self, cfg, timeout=1800):
        super().__init__(cfg, timeout=max(timeout, 1800))  # first model load can take minutes
        self.max_px = int(cfg.get("max_px") or 2048)
        self.library = cfg.get("library") or load_builtins()
        self.overrides = cfg.get("overrides") or {}
        self.client = ComfyClient(self.base, self.key, self.timeout)
        self.progress = None   # optional callback(queue position or None)

    def workflow(self, wid=None, task="edit"):
        wid = wid or (self.model if task == "edit" else None)
        if wid:
            wf = self.library.get(wid)
            if not wf:
                raise AIError(f"There's no ComfyUI workflow called {wid}. Choose one in Settings.")
            if wf.task != task:
                raise AIError(f"The workflow “{wf.name}” is for {TASKS[wf.task]['label'].lower()}, "
                              f"not {TASKS[task]['label'].lower()}.")
            return wf
        for wf in self.library.values():
            if wf.task == task:
                return wf
        raise AIError(f"No ComfyUI workflow for {TASKS[task]['label'].lower()} yet.")

    def run(self, wf, image=None, prompt=None, negative=None, size=None, pad=None, seed=None, ctype=None):
        """Run a workflow; returns the first output image's bytes."""
        problems = check_boxes(wf.graph, wf.task)
        if problems:
            raise AIError(f"The workflow “{wf.name}” can't be used: " + " ".join(problems))
        name = None
        if image is not None and nodes_titled(wf.graph, "PF Image"):
            ext = "png" if ctype == "image/png" else "jpg"
            name = self.client.upload(image, f"{uuid.uuid4().hex[:12]}.{ext}", ctype or "image/jpeg")
        seed = random.randrange(1, 2**48) if seed is None else seed
        g = fill(wf.graph, image=name, prompt=prompt, negative=negative, seed=seed, size=size, pad=pad,
                 overrides=self.overrides.get(wf.id))
        return self.client.run(g, self.progress)[0]

    def edit(self, image, prompt, refs=()):
        wf = self.workflow(task="edit")
        jpeg, (w, h) = fit_jpeg(image, self.max_px)
        mp = float(wf.settings.get("megapixels") or 1.0)
        return self.run(wf, image=jpeg, prompt=prompt, size=edit_size(w, h, mp))

    def check(self, wf):
        return check_graph(wf.graph, self.client.object_info(), self.overrides.get(wf.id))

    def test(self):
        stats = self.client.system_stats()
        ver = (stats.get("system") or {}).get("comfyui_version")
        if ver is None and "devices" not in stats:
            raise AIError("That address answered, but it doesn't look like ComfyUI.")
        dev = (stats.get("devices") or [{}])[0]
        gpu = (dev.get("name") or "").split(" : ")[0].removeprefix("cuda:0 ").strip()
        vram = dev.get("vram_total") or 0
        where = f" on {gpu}" + (f" ({vram / 2**30:.0f} GB)" if vram else "") if gpu else ""
        msg = f"Connected to ComfyUI{' ' + ver if ver else ''}{where}."
        try:
            wf = self.workflow(task="edit")
        except AIError:
            return msg
        c = self.check(wf)
        if c["ok"]:
            return msg + f" The photo-edit workflow “{wf.name}” is ready."
        return msg + f" The photo-edit workflow “{wf.name}” " + describe_problems(c) + "."


def png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()

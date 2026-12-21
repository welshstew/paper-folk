"""Shared helpers for the ComfyUI tools: the server, workflows, resumable runs and contact sheets.

These tools are for making Paper Folk (test data, docs pictures, prompt tests). They use the
same ComfyUI provider and built-in workflows as the app, against any ComfyUI server:

    --url http://tower:8188          (or COMFYUI_URL; default http://localhost:8188)
    --overrides overrides.json       {workflow id: {box id: {input: value}}}, the same as
                                     Settings, for a server whose model files have other names
    --workflow-file my-flow.json     also load your own API-format workflow (id: its file name)

Nothing is kept on the ComfyUI server: results come back to the output folder.
"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from immichcal.ai.comfyui import TASKS, Workflow, check_boxes, describe_problems, load_builtins, parse_graph  # noqa: E402
from immichcal.ai.providers import AIError, make  # noqa: E402

FAMILY = os.path.join(ROOT, "tests", "assets", "family")
OUT = os.path.join(ROOT, "tools", "comfyui", "out")       # git-ignored


def add_server_args(ap):
    ap.add_argument("--url", default=os.environ.get("COMFYUI_URL", "http://localhost:8188"),
                    help="ComfyUI server (default: COMFYUI_URL or http://localhost:8188)")
    ap.add_argument("--overrides", help="JSON, or a JSON file, of {workflow id: {box id: {input: value}}}")
    ap.add_argument("--workflow-file", action="append", default=[], metavar="FILE",
                    help="an API-format workflow of your own (repeatable); give it a task with FILE:task")
    ap.add_argument("--out", help="output folder")


def _overrides(raw):
    if not raw:
        return {}
    if os.path.exists(raw):
        with open(raw, encoding="utf-8") as f:
            return json.load(f)
    return json.loads(raw)


def provider(args):
    """The ComfyUI provider for args, checked against the server; exits with a reason if it can't run."""
    library = load_builtins()
    for spec in args.workflow_file:
        path, _, task = spec.partition(":")
        task = task or "edit"
        if task not in TASKS:
            sys.exit(f"{spec}: the task must be one of {', '.join(TASKS)}")
        with open(path, encoding="utf-8") as f:
            graph = parse_graph(f.read())
        problems = check_boxes(graph, task)
        if problems:
            sys.exit(f"{path}: " + " ".join(problems))
        wid = os.path.splitext(os.path.basename(path))[0]
        library[wid] = Workflow({"id": wid, "name": wid, "task": task}, graph)
    p = make("comfyui", {"base_url": args.url, "library": library, "overrides": _overrides(args.overrides)})
    try:
        stats = p.client.system_stats()
    except AIError as e:
        sys.exit(f"Can't reach ComfyUI at {args.url}: {e}")
    dev = (stats.get("devices") or [{}])[0]
    print(f"ComfyUI {stats.get('system', {}).get('comfyui_version', '?')} on {dev.get('name', '?')}", flush=True)
    return p


def workflow(p, wid, task):
    """The workflow, after checking the server has its boxes and model files."""
    try:
        wf = p.workflow(wid, task)
    except AIError as e:
        sys.exit(str(e))
    chk = p.check(wf)
    if not chk["ok"]:
        sys.exit(f"{wf.name}: {describe_problems(chk)}")
    return wf


def models_used(p, wf):
    """The model files a run really used (after overrides), for the record."""
    from immichcal.ai.comfyui import fill
    g = fill(wf.graph, overrides=p.overrides.get(wf.id))
    files = []
    for node in g.values():
        for k, v in node.get("inputs", {}).items():
            if isinstance(v, str) and k.endswith(("_name", "model")) and "." in v:
                files.append(v)
    return sorted(set(files))


# Builds that must never make anything that ships (docs pictures, idea thumbnails, test data):
# non-commercial or uncensored community builds. Checked against the model file names.
NOT_FOR_SHIPPING = ("uncensored", "chatrlabs", "nsfw", "abliterated")


def shipping_check(files, allow=False):
    bad = [f for f in files if any(w in f.lower() for w in NOT_FOR_SHIPPING)]
    if bad and not allow:
        sys.exit("These model files aren't for anything that ships with Paper Folk: " + ", ".join(bad)
                 + ". Use a built-in workflow's official models, or write to a folder outside the repo.")


class Run:
    """A resumable run: results.jsonl in the output folder, one line per finished item."""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, "results.jsonl")
        self.done = {}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        r = json.loads(line)
                        self.done[r["key"]] = r

    def ok(self, key):
        r = self.done.get(key)
        return bool(r and not r.get("error") and os.path.exists(os.path.join(self.folder, r["file"])))

    def record(self, **r):
        r["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self.done[r["key"]] = r
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")


def run_one(p, wf, run, key, file, **kw):
    """Run a workflow once into run.folder/file unless it's already done; returns the record."""
    if run.ok(key):
        return run.done[key]
    t = time.time()
    try:
        blob = p.run(wf, **kw)
    except AIError as e:
        print(f"  {key}: {e}", flush=True)
        return run.record(key=key, file=file, error=str(e), seconds=round(time.time() - t))
    path = os.path.join(run.folder, file)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(blob)
    secs = round(time.time() - t)
    print(f"  {key}: {secs} s", flush=True)
    return run.record(key=key, file=file, seconds=secs, workflow=wf.id)


def contact_sheet(rows, cols, cell, out, px=300, title=None):
    """A grid of pictures with row and column labels. cell(row, col) gives a path or None."""
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.truetype(os.path.join(ROOT, "immichcal", "web", "static", "fonts", "nunito-sans-latin.woff2"), 15)
    except OSError:
        font = ImageFont.load_default(15)
    label_w, head_h, gap = 170, 48 if title else 28, 6
    W = label_w + len(cols) * (px + gap)
    H = head_h + len(rows) * (px + gap)
    sheet = Image.new("RGB", (W, H), (245, 243, 239))
    d = ImageDraw.Draw(sheet)
    if title:
        d.text((8, 4), title, fill=(30, 30, 30), font=font)
    for j, c in enumerate(cols):
        d.text((label_w + j * (px + gap) + 4, head_h - 22), str(c)[:34], fill=(60, 60, 60), font=font)
    for i, r in enumerate(rows):
        y = head_h + i * (px + gap)
        d.text((8, y + px // 2 - 8), str(r)[:20], fill=(60, 60, 60), font=font)
        for j, c in enumerate(cols):
            path = cell(r, c)
            x = label_w + j * (px + gap)
            if path and os.path.exists(path):
                im = Image.open(path).convert("RGB")
                im.thumbnail((px, px))
                sheet.paste(im, (x + (px - im.width) // 2, y + (px - im.height) // 2))
            else:
                d.rectangle([x, y, x + px, y + px], outline=(200, 80, 80))
                d.text((x + 8, y + 8), "failed" if path else "—", fill=(200, 80, 80), font=font)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sheet.save(out, quality=88)
    return out

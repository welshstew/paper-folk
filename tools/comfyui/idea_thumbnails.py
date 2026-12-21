#!/usr/bin/env python3
"""Before-and-after thumbnails for the built-in ideas and card styles.

    python tools/comfyui/idea_thumbnails.py --url http://tower:8188
    python tools/comfyui/idea_thumbnails.py --photo "alice-bob-group-0" --only space-adventure watercolour
    python tools/comfyui/idea_thumbnails.py --dest docs/images/ideas      # pictures that ship

One sample photo of the fictional family goes through every built-in idea (calendar) and card
style with the photo-edit workflow. For each one it saves the full result and a small
before/after picture (<key>.jpg, the original on the left), plus manifest.json recording the
workflow, model files and seed, so a picture can be made again.

Pictures that ship (a --dest inside the repo) must come from models whose licence allows it:
the tool refuses model files from non-commercial or uncensored community builds.
"""

from __future__ import annotations

import argparse
import io
import json
import os

from common import FAMILY, OUT, ROOT, Run, add_server_args, models_used, provider, run_one, shipping_check, workflow
from prompt_test import photo_path, prompts


def before_after(original, result, out, h=240):
    from PIL import Image
    a = Image.open(original).convert("RGB")
    b = Image.open(result).convert("RGB")
    a = a.resize((round(a.width * h / a.height), h), Image.LANCZOS)
    b = b.resize((round(b.width * h / b.height), h), Image.LANCZOS)
    sheet = Image.new("RGB", (a.width + b.width + 4, h), "white")
    sheet.paste(a, (0, 0))
    sheet.paste(b, (a.width + 4, 0))
    sheet.save(out, "JPEG", quality=84, optimize=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_server_args(ap)
    ap.add_argument("--workflow", help="edit workflow id (default: the first built-in edit)")
    ap.add_argument("--photo", default="alice-bob-group-0", help="a manifest key or a path")
    ap.add_argument("--only", nargs="+", help="idea keys, e.g. space-adventure comic")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--dest", help="folder for the thumbnails (default: tools/comfyui/out/ideas/thumbs)")
    args = ap.parse_args()

    items = [it for it in prompts("all", []) if not args.only or it["key"] in args.only]
    src = photo_path(args.photo)
    dest = os.path.abspath(args.dest or os.path.join(OUT, "ideas", "thumbs"))
    p = provider(args)
    wf = workflow(p, args.workflow, "edit")
    files = models_used(p, wf)
    ships = dest.startswith(ROOT + os.sep) and not dest.startswith(OUT)
    if ships:
        shipping_check(files)
    run = Run(args.out or os.path.join(OUT, "ideas", wf.id))
    os.makedirs(dest, exist_ok=True)
    from PIL import Image

    from immichcal.ai.comfyui import edit_size
    from immichcal.ai.providers import fit_jpeg
    with open(src, "rb") as f:
        blob, _ = fit_jpeg(f.read(), p.max_px)
    w, h = Image.open(io.BytesIO(blob)).size
    manifest_path = os.path.join(dest, "manifest.json")
    manifest = json.load(open(manifest_path, encoding="utf-8")) if os.path.exists(manifest_path) else {}
    print(f"{len(items)} ideas on {os.path.relpath(src, ROOT)} with {wf.name} ({', '.join(files)})", flush=True)
    for it in items:
        rec = run_one(p, wf, run, it["key"], f"{it['key']}.png", image=blob, prompt=it["prompt"],
                      seed=args.seed, size=edit_size(w, h, float(wf.settings.get("megapixels", 1.0))))
        if rec.get("error"):
            continue
        before_after(src, os.path.join(run.folder, rec["file"]), os.path.join(dest, f"{it['key']}.jpg"))
        manifest[it["key"]] = {"name": it["name"], "file": f"{it['key']}.jpg", "photo": os.path.relpath(src, FAMILY),
                               "workflow": wf.id, "models": files, "seed": args.seed, "seconds": rec["seconds"]}
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
    print(f"Thumbnails: {dest}")


if __name__ == "__main__":
    main()

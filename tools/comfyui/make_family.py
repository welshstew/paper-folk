#!/usr/bin/env python3
"""Fictional families for tests and docs, made on your own ComfyUI instead of Gemini.

    python tools/comfyui/make_family.py --url http://tower:8188 --dry-run
    python tools/comfyui/make_family.py --only "Alice Smith" --limit 4
    python tools/comfyui/make_family.py --cast my-cast.json --out /tmp/new-family

Reads a cast in the format of tests/assets/family/cast.json (people with a written "look",
solo scenes, pairs, landscapes, an album) and makes the same pictures as
tools/testdata/generate_family.py, in the same order:

1. a portrait of each person from their description (Make-a-picture workflow, e.g. Z-Image-Turbo);
2. each solo and group photo from those portraits (photo-edit workflow, e.g. FLUX.2 klein), so
   every photo of a person has the same face. Two-person photos start from both portraits side by
   side;
3. landscapes and album photos from their description (Make-a-picture).

Output goes to tools/comfyui/out/family/ (portraits/, photos/, manifest.json) and is resumable.
It never writes into tests/assets: look the pictures over first, then copy the ones you want.
Nothing made from a non-commercial or uncensored model build may go into the repo.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys

from common import FAMILY, OUT, ROOT, Run, add_server_args, models_used, provider, run_one, workflow

sys.path.insert(0, os.path.join(ROOT, "tools", "testdata"))
from generate_family import PHOTO_PX, PORTRAIT_PX, plan, slug  # noqa: E402

SCENE = (1184, 888)        # 4:3 at about 1 megapixel
PORTRAIT = (1024, 1024)


def on_canvas(portraits, size=SCENE, grey=(128, 128, 128)):
    """Reference portraits side by side on a 4:3 canvas: the edit keeps the canvas's shape."""
    from PIL import Image
    canvas = Image.new("RGB", size, grey)
    n = len(portraits)
    slot = size[0] // n
    for i, blob in enumerate(portraits):
        im = Image.open(io.BytesIO(blob)).convert("RGB")
        im.thumbnail((slot - 16, size[1] - 16))
        canvas.paste(im, (i * slot + (slot - im.width) // 2, (size[1] - im.height) // 2))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def shrink(path, px):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((px, px), Image.LANCZOS)
    out = os.path.splitext(path)[0] + ".jpg"
    im.save(out, "JPEG", quality=88)
    if out != path:
        os.remove(path)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_server_args(ap)
    ap.add_argument("--cast", default=os.path.join(FAMILY, "cast.json"))
    ap.add_argument("--team", action="store_true", help="the office team too")
    ap.add_argument("--only", nargs="+", help="people (their photos and portraits) or photo keys")
    ap.add_argument("--limit", type=int, help="stop after this many pictures")
    ap.add_argument("--generate-workflow", help="workflow for portraits and scenes (default: first built-in)")
    ap.add_argument("--edit-workflow", help="workflow for photos of people (default: first built-in)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    with open(args.cast, encoding="utf-8") as f:
        cast = json.load(f)
    jobs = [j for j in plan(cast) if args.team or not j.get("team")]
    if args.only:
        jobs = [j for j in jobs if j["key"] in args.only or set(j["people"]) & set(args.only)]
        need = {p for j in jobs for p in j["refs"]}      # their portraits come first
        have = {j["key"] for j in jobs}
        jobs = [j for j in plan(cast) if j["kind"] == "portrait" and j["people"][0] in need
                and j["key"] not in have] + jobs
        jobs.sort(key=lambda j: j["kind"] != "portrait")   # portraits first, the rest in order
    if args.limit:
        jobs = jobs[:args.limit]
    kinds = {}
    for j in jobs:
        kinds[j["kind"]] = kinds.get(j["kind"], 0) + 1
    print(f"{len(jobs)} pictures: " + ", ".join(f"{n} {k}" for k, n in kinds.items()))
    if args.dry_run:
        for j in jobs[:12]:
            print(f"  {j['key']} ({j['kind']}): {j['prompt'][:100]}…")
        return
    p = provider(args)
    gen = workflow(p, args.generate_workflow, "generate")
    edit = workflow(p, args.edit_workflow, "edit") if any(j["refs"] for j in jobs) else None
    folder = args.out or os.path.join(OUT, "family")
    run = Run(folder)
    print(f"Pictures: {gen.name} ({', '.join(models_used(p, gen))})"
          + (f"; photos of people: {edit.name} ({', '.join(models_used(p, edit))})" if edit else ""), flush=True)
    portraits = {}
    for i, j in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] {j['key']}", flush=True)
        file = os.path.splitext(j["file"])[0] + ".png"
        if j["kind"] == "portrait":
            rec = run_one(p, gen, run, j["key"], file, prompt=j["prompt"], size=PORTRAIT, seed=i)
        elif j["refs"]:
            refs = []
            for person in j["refs"]:
                path = portraits.get(person) or os.path.join(folder, "portraits", f"{slug(person)}.jpg")
                if not os.path.exists(path):
                    print(f"  no portrait of {person} yet: skipped", flush=True)
                    break
                refs.append(open(path, "rb").read())
            else:
                rec = run_one(p, edit, run, j["key"], file, image=on_canvas(refs), prompt=j["prompt"],
                              size=SCENE, seed=i)
            if len(refs) < len(j["refs"]):
                continue
        else:
            rec = run_one(p, gen, run, j["key"], file, prompt=j["prompt"], size=SCENE, seed=i)
        out = os.path.join(folder, rec["file"])
        if not rec.get("error") and os.path.exists(out):
            final = shrink(out, PORTRAIT_PX if j["kind"] == "portrait" else PHOTO_PX)
            if j["kind"] == "portrait":
                portraits[j["people"][0]] = final
    made = [j for j in jobs if run.ok(j["key"])]
    manifest = {"_comment": f"Made by tools/comfyui/make_family.py from {os.path.relpath(args.cast, ROOT)}. "
                            "AI-generated, fictional people.",
                "assets": [{k: j[k] for k in ("key", "kind", "people", "taken") if k in j}
                           | {"file": os.path.splitext(j["file"])[0] + ".jpg"} for j in made]}
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"{len(made)} of {len(jobs)} made in {folder}")


if __name__ == "__main__":
    main()

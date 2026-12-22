#!/usr/bin/env python3
"""Prompt testing: the same photos and prompts through each workflow, at no cost, on your ComfyUI.

    python tools/comfyui/prompt_test.py --url http://tower:8188                  # ideas × 3 photos
    python tools/comfyui/prompt_test.py --prompts cards --photos "Bob Smith-1" "Eve Brown-2"
    python tools/comfyui/prompt_test.py --workflows edit-flux2-klein edit-qwen-image-2.1 --seeds 1 2
    python tools/comfyui/prompt_test.py --prompt "Turn the sky purple. Keep every face the same."

Photos are tests/assets/family manifest keys (fictional people) or paths. --prompts picks the
built-in calendar ideas (default), the card styles (cards), or both (all). Each result goes to
tools/comfyui/out/prompt-test/<workflow>/<prompt>/<photo>-<seed>.png, with a line in
results.jsonl (seconds, errors), and a contact sheet per workflow: photos down, prompts across.
Re-running skips what's done, so a long batch can run overnight and be restarted.
"""

from __future__ import annotations

import argparse
import json
import os
import re

from common import FAMILY, OUT, Run, add_server_args, contact_sheet, models_used, provider, run_one, workflow

DEFAULT_PHOTOS = ["Bob Smith-1", "alice-bob-group-0", "Eve Brown-2"]


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def prompts(which, own):
    from immichcal.web.ai import PRESETS
    from immichcal.web.deck_ai import CARD_PRESETS
    out = []
    if own:
        out += [{"key": f"own-{i}", "name": f"Prompt {i + 1}", "prompt": p} for i, p in enumerate(own)]
    if which in ("ideas", "all"):
        out += [{"key": slug(p["name"]), "name": p["name"], "prompt": p["prompt"]} for p in PRESETS]
    if which in ("cards", "all"):
        seen = set()
        for kind in ("playing", "trumps", "pairs"):
            for p in CARD_PRESETS.get(kind, []):
                if p["key"] not in seen:
                    seen.add(p["key"])
                    out.append({"key": p["key"], "name": p["name"], "prompt": p["prompt"]})
    return out


def photo_path(name):
    if os.path.exists(name):
        return name
    with open(os.path.join(FAMILY, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    entry = next((a for a in manifest["assets"] if slug(a["key"]) == slug(name)), None)
    if not entry:
        raise SystemExit(f"No photo called {name} in tests/assets/family/manifest.json")
    return os.path.join(FAMILY, entry["file"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_server_args(ap)
    ap.add_argument("--workflows", nargs="+", help="edit workflow ids (default: the first built-in edit)")
    ap.add_argument("--photos", nargs="+", default=DEFAULT_PHOTOS, help="manifest keys or file paths")
    ap.add_argument("--prompts", choices=("ideas", "cards", "all", "none"), default="ideas")
    ap.add_argument("--prompt", action="append", default=[], help="a prompt of your own (repeatable)")
    ap.add_argument("--seeds", nargs="+", type=int, default=[1])
    ap.add_argument("--dry-run", action="store_true", help="list what would run")
    args = ap.parse_args()

    items = prompts(args.prompts, args.prompt)
    if not items:
        raise SystemExit("No prompts: pick --prompts ideas/cards/all or give --prompt")
    photos = {slug(os.path.splitext(os.path.basename(n))[0]) if os.path.exists(n) else slug(n): photo_path(n)
              for n in args.photos}
    total = len(items) * len(photos) * len(args.seeds) * len(args.workflows or [None])
    print(f"{len(items)} prompts × {len(photos)} photos × {len(args.seeds)} seeds"
          f" × {len(args.workflows or [None])} workflows = {total} pictures")
    if args.dry_run:
        for it in items:
            print(f"  {it['key']}: {it['prompt'][:90]}…")
        return
    p = provider(args)
    folder = args.out or os.path.join(OUT, "prompt-test")
    from immichcal.ai.comfyui import edit_size
    from immichcal.ai.providers import fit_jpeg
    from PIL import Image
    for wid in args.workflows or [None]:
        wf = workflow(p, wid, "edit")
        run = Run(os.path.join(folder, wf.id))
        print(f"{wf.name}: models {', '.join(models_used(p, wf))}", flush=True)
        for it in items:
            for pk, path in photos.items():
                with open(path, "rb") as f:
                    blob, _ = fit_jpeg(f.read(), p.max_px)
                w, h = Image.open(path).size
                for seed in args.seeds:
                    run_one(p, wf, run, f"{it['key']}/{pk}-{seed}", f"{it['key']}/{pk}-{seed}.png",
                            image=blob, prompt=it["prompt"], seed=seed,
                            size=edit_size(w, h, float(wf.settings.get("megapixels", 1.0))))
        cols = ["original"] + [it["name"] for it in items]
        keys = {it["name"]: it["key"] for it in items}

        def cell(r, c, run=run):
            pk, seed = r.rsplit(" #", 1)
            if c == "original":
                return photos[pk]
            rec = run.done.get(f"{keys[c]}/{pk}-{seed}")
            return os.path.join(run.folder, rec["file"]) if rec and not rec.get("error") else (rec and "x")
        rows = [f"{pk} #{s}" for pk in photos for s in args.seeds]
        secs = [r["seconds"] for r in run.done.values() if not r.get("error")]
        title = f"{wf.name} · {len(secs)} pictures · median {sorted(secs)[len(secs) // 2] if secs else '?'} s each"
        out = contact_sheet(rows, cols, cell, os.path.join(run.folder, "contact-sheet.jpg"), px=260, title=title)
        print(f"Contact sheet: {out}")


if __name__ == "__main__":
    main()

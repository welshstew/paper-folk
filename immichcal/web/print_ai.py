"""Print help from ComfyUI: Sharpen for print (upscale) and cut-out face stickers.

AI versions come back from every service at about 1 megapixel (1152 x 864 px), which
prints at about 100 DPI on an A3 Double page. "Sharpen for print" runs the chosen upscale
workflow on a calendar's chosen AI versions and saves the result as a new version of the
same photo (kind "sharpened", "from": the version it was made from), chosen in its place.
Nothing new is invented: the built-in workflow is Real-ESRGAN, with no prompt.

Stickers: the Vistaprint pack can add cut-out faces (transparent background, white edge)
next to its round faces, made by the cut-out workflow.

Fill to fit: on a Double page a portrait photo in a wide collage cell loses half of
itself to the crop (heads first). The fill workflow pads the photo to the cell's shape and
makes up the new edges; Paper Folk then puts the original back over the middle at full
size, so nothing inside the photo changes. Saved as a version with kind "filled".
"""

from __future__ import annotations

import datetime as dt
import io
import math
import os
import uuid

from ..ai.providers import AIError
from ..dates import MONTHS
from .ai import _ai_state

# The photo area of a Double page (mm): the page less its margins and the binding strip.
PHOTO_AREA_MM = {"a4-double": (279, 181), "a3-double": (395, 256)}
SHARP_PX = 4200          # long side of a sharpened version: A3 Double's print size
LOW_DPI = 200            # below this a print looks soft
STICKER_PX = 600


def slot_mm(fmt, n):
    """About how big one photo of an n-photo collage prints (long side, mm)."""
    w, h = PHOTO_AREA_MM[fmt]
    cols = max(1, math.ceil(math.sqrt(max(n, 1))))
    rows = max(1, math.ceil(max(n, 1) / cols))
    return max(w / cols, h / rows)


def dpi_for(px_long, fmt, n):
    return round(px_long / (slot_mm(fmt, n) / 25.4))


CROP_LOSS = 0.3         # flag photos that lose this much of themselves to the crop
MAX_FILL = 2.5          # never make a photo more than this much wider or taller
FILL_PX = 1536          # long side of the photo sent to the fill workflow
FILL_PROMPT = ("Fill the plain grey border by continuing the scene outwards naturally, with the same light, "
               "colours and style. Keep everything inside the border exactly the same. Add no people.")


def cell_ratios(n, fmt="a4-double"):
    """width/height of each photo's cell in an n-photo Double collage (render.py's grids)."""
    w, h = PHOTO_AREA_MM[fmt]
    if n <= 0:
        return []
    grids = {  # (cols fr, rows), then each photo's (col fr span, row span)
        1: ((1,), 1, [(1, 1)]),
        2: ((1, 1), 1, [(1, 1), (1, 1)]),
        3: ((2, 1), 2, [(2, 2), (1, 1), (1, 1)]),
        4: ((2, 1, 1), 2, [(2, 2), (1, 1), (1, 1), (2, 1)]),
        5: ((2, 1, 1), 2, [(2, 2)] + [(1, 1)] * 4),
        6: ((1, 1, 1), 3, [(2, 2)] + [(1, 1)] * 5),
    }
    if n in grids:
        cols, rows, spans = grids[n]
    else:
        rows = math.ceil((n + 3) / 4)
        cols, spans = (1, 1, 1, 1), [(2, 2)] + [(1, 1)] * (n - 1)
    fr = w / sum(cols)
    return [round((cw * fr) / (rh * h / rows), 3) for cw, rh in spans]


def crop_loss(photo_ratio, cell_ratio):
    """How much of a photo object-fit: cover cuts off (0-1)."""
    return 1 - min(photo_ratio / cell_ratio, cell_ratio / photo_ratio)


def fill_pad(w, h, cell_ratio):
    """(left, top, right, bottom) px that pad a w x h photo to the cell's shape, centred,
    at most MAX_FILL times the photo."""
    if w / h < cell_ratio:
        new_w = min(round(h * cell_ratio), round(w * MAX_FILL))
        extra = new_w - w
        return (extra // 2, 0, extra - extra // 2, 0)
    new_h = min(round(w / cell_ratio), round(h * MAX_FILL))
    extra = new_h - h
    return (0, extra // 2, 0, extra - extra // 2)


def paste_back(original, filled, pad, feather=0.03):
    """The filled picture at the original's full size, with the original put back over the
    middle and blended in over a thin strip, so only the new edges are made up."""
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.open(io.BytesIO(original)).convert("RGB")
    left, top, right, bottom = pad
    size = (im.width + left + right, im.height + top + bottom)
    out = Image.open(io.BytesIO(filled)).convert("RGB").resize(size, Image.LANCZOS)
    f = max(2, int(max(im.size) * feather))
    mask = Image.new("L", im.size, 0)
    # fully the original inside, fading out towards the sides that were padded
    inset = (f if left else 0, f if top else 0, im.width - (f if right else 0), im.height - (f if bottom else 0))
    ImageDraw.Draw(mask).rectangle([inset[0], inset[1], inset[2] - 1, inset[3] - 1], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(f / 2))
    if not left:
        mask.paste(255, (0, 0, f, im.height))
    if not right:
        mask.paste(255, (im.width - f, 0, im.width, im.height))
    if not top:
        mask.paste(255, (0, 0, im.width, f))
    if not bottom:
        mask.paste(255, (0, im.height - f, im.width, im.height))
    out.paste(im, (left, top), mask)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def image_size(path):
    from PIL import Image
    with Image.open(path) as im:
        return im.size


def sticker(png, size=STICKER_PX, edge=0.035):
    """A cut-out as a sticker: cropped to the person, a white edge round them, transparent outside."""
    from PIL import Image, ImageFilter
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    alpha = im.getchannel("A").point(lambda v: 255 if v > 128 else 0)
    box = alpha.getbbox()
    if not box:
        raise AIError("The cut-out found nobody in this photo.")
    im, alpha = im.crop(box), alpha.crop(box)
    pad = max(4, int(max(im.size) * edge * 2))
    canvas = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    a = Image.new("L", canvas.size, 0)
    a.paste(alpha, (pad, pad))
    r = max(1, pad - 2)  # the white edge fills the margin, leaving a little room for its soft rim
    # blur + threshold grows the outline with round corners, like a die-cut sticker
    grow = a.filter(ImageFilter.GaussianBlur(r / 2)).point(lambda v: 255 if v > 6 else 0)
    grow = grow.filter(ImageFilter.GaussianBlur(1))
    white = Image.new("RGBA", canvas.size, (255, 255, 255, 255))
    white.putalpha(grow)
    canvas.alpha_composite(white)
    person = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    person.paste(im, (pad, pad))
    canvas.alpha_composite(person)
    canvas.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=True)
    return buf.getvalue()


class PrintAIMixin:
    """Needs AIMixin and ComfyMixin on Service."""

    # ------------------------------------------------------------------ print check
    def print_check(self, year, st=None):
        """Chosen AI versions that would print soft, per Double format.

        {"a4-double": [...], "a3-double": [...], "ready": bool} with entries
        {month, month_name, asset, variant, px: [w, h], dpi}."""
        st = st or self._generated(year)
        chosen = self.chosen_variants(st)
        ai = _ai_state(st)
        folder = os.path.join(self.paths.config, "ai", str(int(year)))
        out = {fmt: [] for fmt in PHOTO_AREA_MM}
        for m in range(1, 13):
            ids = st["months"][str(m)]["photo_ids"]
            for a in ids:
                vid = chosen.get(a)
                if not vid:
                    continue  # originals come at full size from the photo library
                v = ai["variants"][vid]
                size = v.get("px")
                if not size:
                    try:
                        size = list(image_size(os.path.join(folder, v["file"])))
                    except OSError:
                        continue
                for fmt in PHOTO_AREA_MM:
                    dpi = dpi_for(max(size), fmt, len(ids))
                    if dpi < LOW_DPI:
                        out[fmt].append({"month": m, "month_name": MONTHS[m - 1], "asset": a, "variant": vid,
                                         "px": size, "dpi": dpi})
        out["ready"] = self.comfy_ready("upscale")
        out["cropped"] = self.crop_check(year, st)
        out["fill_ready"] = self.comfy_ready("fill")
        return out

    def crop_check(self, year, st=None):
        """Photos that lose a lot to the crop on a Double page: [{month, month_name, asset,
        variant, loss (%), cell, filled: [{id, url, chosen}]}]. Empty on other formats."""
        from ..render_double import FORMATS
        st = st or self._generated(year)
        if st["options"].get("format") not in FORMATS:
            return []
        chosen = self.chosen_variants(st)
        ai = _ai_state(st)
        folder = os.path.join(self.paths.config, "ai", str(int(year)))
        out = []
        for m in range(1, 13):
            ids = st["months"][str(m)]["photo_ids"]
            ratios = cell_ratios(len(ids))
            for a, cell in zip(ids, ratios):
                vid = chosen.get(a)
                v = ai["variants"].get(vid) if vid else None
                filled = [{"id": k, "url": f"/img/ai/{int(year)}/{k}", "chosen": k == vid}
                          for k, x in sorted(ai["variants"].items(), key=lambda kv: kv[1]["created"])
                          if x["asset"] == a and x.get("kind") == "filled"]
                try:
                    if v:
                        w, h = v.get("px") or image_size(os.path.join(folder, v["file"]))
                    else:
                        w, h = self._photo_size(a)
                except (OSError, RuntimeError, KeyError, ValueError):
                    continue
                loss = crop_loss(w / h, cell)
                if loss >= CROP_LOSS or filled:
                    out.append({"month": m, "month_name": MONTHS[m - 1], "asset": a, "variant": vid,
                                "loss": round(loss * 100), "cell": cell, "filled": filled,
                                "from_filled": bool(v and v.get("kind") == "filled")})
        return out

    def _photo_size(self, aid):
        """(w, h) of a library photo, from its small thumbnail (the shape is all we need)."""
        from PIL import Image
        blob, _ = self.image("thumb", aid)
        with Image.open(io.BytesIO(blob)) as im:
            return im.size

    # ------------------------------------------------------------------ fill to fit
    def start_fill(self, year, assets=None):
        """Fill photos out to their cell's shape (all the badly cropped ones if none are named)."""
        year = int(year)
        st = self._generated(year)
        if not st["options"].get("ai_enabled"):
            raise ValueError("Switch on AI versions for this calendar first (✨ AI page).")
        if not self.comfy_ready("fill"):
            raise ValueError("Fill to fit needs ComfyUI with a Fill-to-fit workflow: switch it on in Settings.")
        todo = {x["asset"]: x for x in self.crop_check(year, st) if not x["from_filled"] and x["loss"] >= 5}
        if assets is not None:
            todo = {a: todo[a] for a in dict.fromkeys(assets) if a in todo}
        else:
            todo = {a: x for a, x in todo.items() if x["loss"] >= CROP_LOSS * 100}
        if not todo:
            raise ValueError("Nothing to fill: every photo already fits its space.")
        return self.jobs.submit("ai", year, lambda job: self._fill(job, year, list(todo.values())))

    def _fill(self, job, year, items):
        from PIL import Image

        from ..ai.comfyui import edit_size
        from ..ai.providers import fit_jpeg
        from ..builder import downscale
        from ..cache import ImageCache
        from .ai import SOURCE_PX
        p = self.comfy_provider()
        wf = p.workflow(self.comfy_task_workflow("fill"), "fill")
        folder = os.path.join(self.paths.config, "ai", str(year))
        os.makedirs(folder, exist_ok=True)
        made, errors = 0, {}
        for i, x in enumerate(items, 1):
            a, vid = x["asset"], x["variant"]
            job.update(f"Filling photo {i} of {len(items)} ({x['month_name']}) with {wf.name}…", i - 1, len(items))
            with self._lock(year):
                st = self._generated(year)
                ai = _ai_state(st)
                v = dict(ai["variants"][vid]) if vid else None
            try:
                if v:
                    with open(os.path.join(folder, v["file"]), "rb") as f:
                        original = f.read()
                else:
                    api = self.api()
                    original = self._cached_or_fetch(f"print{SOURCE_PX}", ImageCache.key(a),
                                                     lambda: downscale(api.fullsize(a), SOURCE_PX))
                    original = original[0] if isinstance(original, tuple) else original
                    if not original:
                        raise AIError("Couldn't fetch the photo from Immich.")
                small, _ = fit_jpeg(original, FILL_PX)
                sw, sh = Image.open(io.BytesIO(small)).size
                pad = fill_pad(sw, sh, x["cell"])
                out = p.run(wf, image=small, prompt=FILL_PROMPT, pad=pad,
                            size=edit_size(sw + pad[0] + pad[2], sh + pad[1] + pad[3], 1.0))
                ow, oh = Image.open(io.BytesIO(original)).size
                k = ow / sw
                blob = paste_back(original, out, tuple(round(q * k) for q in pad))
            except AIError as e:
                errors[a] = str(e)
                continue
            new = uuid.uuid4().hex[:12]
            with open(os.path.join(folder, f"{new}.jpg"), "wb") as f:
                f.write(blob)
            fw, fh = image_size(os.path.join(folder, f"{new}.jpg"))
            with self._lock(year):
                st = self._generated(year)
                ai = _ai_state(st)
                base = v or {"asset": a, "set": None, "prompt": FILL_PROMPT}
                ai["variants"][new] = dict(base, file=f"{new}.jpg", kind="filled", filled_from=vid,
                                           provider="comfyui", model=wf.id, px=[fw, fh], cost=0,
                                           created=dt.datetime.now().isoformat(timespec="seconds"))
                ai["chosen"][a] = new
                self._months_changed(st, a)
                self.calendars.save(st)
            made += 1
        job.update("Finished", len(items), len(items))
        return {"made": made, "failed": len(errors), "errors": {a[:8]: m for a, m in errors.items()}}

    # ------------------------------------------------------------------ sharpen
    def start_sharpen(self, year, variants=None):
        """Sharpen chosen AI versions (all the soft ones if none are named) for print."""
        year = int(year)
        st = self._generated(year)
        if not self.comfy_ready("upscale"):
            raise ValueError("Sharpen for print needs ComfyUI with a Sharpen-for-print workflow: "
                             "switch it on in Settings.")
        ai = _ai_state(st)
        if variants is None:
            variants = [x["variant"] for x in self.print_check(year, st)["a3-double"]]
        variants = [v for v in dict.fromkeys(variants or []) if v in ai["variants"]]
        if not variants:
            raise ValueError("Nothing to sharpen: every chosen version is already sharp enough to print.")
        return self.jobs.submit("ai", year, lambda job: self._sharpen(job, year, variants))

    def _sharpen(self, job, year, variants):
        from PIL import Image
        p = self.comfy_provider()
        wf = p.workflow(self.comfy_task_workflow("upscale"), "upscale")
        folder = os.path.join(self.paths.config, "ai", str(year))
        made, errors = 0, {}
        for i, vid in enumerate(variants, 1):
            job.update(f"Sharpening version {i} of {len(variants)} for print with {wf.name}…", i - 1, len(variants))
            with self._lock(year):
                st = self._generated(year)
                v = dict(_ai_state(st)["variants"][vid])
            src_path = os.path.join(folder, v["file"])
            with open(src_path, "rb") as f:
                blob = f.read()
            w, h = image_size(src_path)
            k = SHARP_PX / max(w, h)
            if k <= 1.05:
                continue
            target = (round(w * k), round(h * k))
            try:
                out = p.run(wf, image=blob, size=target)
            except AIError as e:
                errors[v["asset"]] = str(e)
                continue
            im = Image.open(io.BytesIO(out)).convert("RGB")
            if im.size != target:
                im = im.resize(target, Image.LANCZOS)
            new = uuid.uuid4().hex[:12]
            im.save(os.path.join(folder, f"{new}.jpg"), "JPEG", quality=92, dpi=(300, 300))
            with self._lock(year):
                st = self._generated(year)
                ai = _ai_state(st)
                ai["variants"][new] = dict(v, file=f"{new}.jpg", kind="sharpened", sharpened_from=vid,
                                           sharpened_with=wf.id, px=list(target), cost=0,
                                           created=dt.datetime.now().isoformat(timespec="seconds"))
                if ai["chosen"].get(v["asset"]) == vid:
                    ai["chosen"][v["asset"]] = new
                    self._months_changed(st, v["asset"])
                self.calendars.save(st)
            made += 1
        job.update("Finished", len(variants), len(variants))
        return {"made": made, "failed": len(errors), "errors": {a[:8]: m for a, m in errors.items()}}

    # ------------------------------------------------------------------ stickers
    def make_stickers(self, face_blobs, job=None):
        """{person id: sticker PNG} from face images, using the cut-out workflow. Faces that
        fail are left out (the round faces are still in the pack)."""
        p = self.comfy_provider()
        wf = p.workflow(self.comfy_task_workflow("cutout"), "cutout")
        out, errors = {}, {}
        items = list(face_blobs.items())
        for i, (pid, blob) in enumerate(items, 1):
            if job:
                job.update(f"Cutting out face {i} of {len(items)} with {wf.name}…", i - 1, len(items))
            try:
                out[pid] = sticker(p.run(wf, image=_bigger(blob)))
            except AIError as e:
                errors[pid] = str(e)
        return out, errors


def _bigger(blob, min_px=768):
    """Face thumbnails are small; cut-out models see edges better at about 1024 px."""
    from PIL import Image
    im = Image.open(io.BytesIO(blob)).convert("RGB")
    if max(im.size) < min_px:
        k = min_px / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()

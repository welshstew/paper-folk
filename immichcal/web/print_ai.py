"""Print help from ComfyUI: Sharpen for print (upscale) and cut-out face stickers.

AI versions come back from every service at about 1 megapixel (1152 x 864 px), which
prints at about 100 DPI on an A3 Double page. "Sharpen for print" runs the chosen upscale
workflow on a calendar's chosen AI versions and saves the result as a new version of the
same photo (kind "sharpened", "from": the version it was made from), chosen in its place.
Nothing new is invented: the built-in workflow is Real-ESRGAN, with no prompt.

Stickers: the Vistaprint pack can add cut-out faces (transparent background, white edge)
next to its round faces, made by the cut-out workflow.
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
        return out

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

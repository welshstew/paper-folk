"""Perpetual birthday calendars: every birthday on its date, for any year.

One project file per calendar in /config/projects/perpetual/<id>.json:

    {"id", "kind": "perpetual", "name", "created",
     "options": {"show_years": true, "cover": true, "group": null, "seed"},
     "excluded": [person ids left off],
     "snapshot": {person id: {"name", "born", "updated"}},
     "months": {"1": {"photo_ids": [...], "pinned": [...]}, ...},
     "generated_at"}

The month photos are chosen like the calendar's: that month's birthday people
first (group shots, then each person in turn), favourites before the rest; a
month without birthdays shows favourite photos. No photo is used twice.
"""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import tempfile

from ..builder import PRINT_PX, data_uri, fetch_print_photo, load_people
from ..cache import ImageCache
from ..dates import MONTHS, birthday_str, has_year, parse_birthday
from ..pdf import to_pdf
from ..render_double import BLEED_MM, FORMATS
from ..render_perpetual import render_double, render_pages, render_poster
from ..selection import pick_filler_photos, pick_month_photos
from .projects import ProjectStore

PERPETUAL_EXPORT_RE = re.compile(
    r"^perpetual-([0-9a-f]{12})-(a4|poster|(?:youloveprint|doxzoo)-a[34]-double)-\d{8}-\d{6}\.pdf$")
# Print-service PDFs: printer-format. Both printers take the same file (see render_double.py).
PRINTER_LAYOUTS = {f"{p}-{f}" for p in ("youloveprint", "doxzoo") for f in ("a4-double", "a3-double")}
MIN_PHOTOS, MAX_PHOTOS = 4, 12


def default_perpetual(pid, name):
    return {"id": pid, "kind": "perpetual", "name": name,
            "created": dt.datetime.now().isoformat(timespec="seconds"),
            "options": {"show_years": True, "cover": True, "group": None,
                        "seed": random.randrange(1 << 30)},
            "excluded": [], "snapshot": {}, "months": {}, "generated_at": None}


class PerpetualMixin:
    """Perpetual calendar methods for Service."""

    def _perp_store(self):
        if not hasattr(self, "_perpetual_store"):
            self._perpetual_store = ProjectStore(self.paths, "perpetual")
        return self._perpetual_store

    def _perp_locked(self, pid):
        return self._lock(f"perpetual:{pid}")

    # -------------------------------------------------------------- read
    def list_perpetual(self):
        return [{"id": d["id"], "name": d["name"], "created": d["created"],
                 "generated": bool(d.get("generated_at")), "people": len(d.get("snapshot", {}))}
                for d in self._perp_store().all()]

    def create_perpetual(self, name):
        name = (name or "").strip()[:80]
        if not name:
            raise ValueError("Give the calendar a title")
        store = self._perp_store()
        d = default_perpetual(store.new_id(), name)
        store.save(d)
        return self.perpetual_view(d["id"])

    def _people(self, d):
        return {pid: {"id": pid, "name": p["name"], "born": parse_birthday(p["born"]),
                      "updated": p.get("updated")} for pid, p in d["snapshot"].items()}

    def perpetual_view(self, pid):
        d = self._perp_store().load(pid)
        people = self._people(d)
        months = []
        for m in range(1, 13):
            ms = d["months"].get(str(m)) or {}
            pins = set(ms.get("pinned", []))
            bdays = sorted((p for p in people.values() if p["born"].month == m),
                           key=lambda p: (p["born"].day, p["name"].casefold()))
            months.append({"month": m, "name": MONTHS[m - 1],
                           "photos": [{"id": a, "thumb_url": f"/img/thumb/{a}", "pinned": a in pins}
                                      for a in ms.get("photo_ids", [])],
                           "birthdays": [{"id": p["id"], "name": p["name"], "day": p["born"].day,
                                          "year": p["born"].year if has_year(p["born"]) else None}
                                         for p in bdays]})
        job = self.jobs.active_for(f"perpetual:{pid}")
        cover = d["options"].get("cover", True)
        return {**{k: d[k] for k in ("id", "kind", "name", "created", "options", "excluded",
                                     "generated_at")},
                "months": months, "people": len(people),
                "pages": [{"page": i, "label": ("Cover" if cover and i == 0 else MONTHS[i - (1 if cover else 0)]),
                           "url": f"/perpetual/{pid}/page/{i}"} for i in range(12 + (1 if cover else 0))],
                "poster_url": f"/perpetual/{pid}/poster", "double_url": f"/perpetual/{pid}/double",
                "exports": self.perpetual_exports(pid), "job": job.to_dict() if job else None}

    # -------------------------------------------------------------- edit
    def update_perpetual(self, pid, values):
        from .service import check_id
        with self._perp_locked(pid):
            store = self._perp_store()
            d = store.load(pid)
            o = d["options"]
            for k, v in values.items():
                if v is None and k != "group":
                    continue
                if k == "name":
                    v = str(v).strip()[:80]
                    if not v:
                        raise ValueError("Give the calendar a title")
                    d["name"] = v
                elif k in ("show_years", "cover"):
                    o[k] = bool(v)
                elif k == "group":
                    if v:
                        groups = {g["id"] for g in self.groups.load()["groups"]}
                        if v not in groups:
                            raise ValueError("No such group")
                    o["group"] = v or None
                elif k == "excluded":
                    d["excluded"] = list(dict.fromkeys(check_id(x) for x in v))
                else:
                    raise ValueError(f"Unknown option: {k}")
            store.save(d)
            return self.perpetual_view(pid)

    def delete_perpetual(self, pid):
        with self._perp_locked(pid):
            self._perp_store().delete(pid)

    def perpetual_choices(self, pid):
        """Everyone with a date of birth, ticked unless left off, and the groups."""
        d = self._perp_store().load(pid)
        people, missing = load_people(self.api(), allow_no_year=True)
        g = self.groups.load()
        out = [{"id": p["id"], "name": p["name"], "born": birthday_str(p["born"]),
                "groups": g["members"].get(p["id"], []),
                "face_url": f"/img/face/{p['id']}?v={p.get('updated') or ''}",
                "on": p["id"] not in d["excluded"]}
               for p in sorted(people.values(), key=lambda p: (p["born"].month, p["born"].day))]
        return {"people": out, "groups": g["groups"], "missing": len(missing)}

    # -------------------------------------------------------------- generate
    def start_perpetual_generate(self, pid, fresh=False):
        self._perp_store().load(pid)
        return self.jobs.submit("perpetual", f"perpetual:{pid}",
                                lambda job: self._perpetual_generate(job, pid, fresh))

    def _who(self, d, api):
        people, _missing = load_people(api, allow_no_year=True)
        group = d["options"].get("group")
        if group:
            members = {p for p, gs in self.groups.load()["members"].items() if group in gs}
            people = {k: v for k, v in people.items() if k in members}
        return {k: v for k, v in people.items() if k not in set(d["excluded"])}

    def _perpetual_generate(self, job, pid, fresh):
        with self._perp_locked(pid):
            store = self._perp_store()
            d = store.load(pid)
            api = self.api()
            if fresh:
                d["options"]["seed"] = random.randrange(1 << 30)
            job.update("Reading people from Immich…")
            people = self._who(d, api)
            if not people:
                raise ValueError("Nobody to put on the calendar: tick some people with a date of birth")
            d["snapshot"] = {k: {"name": p["name"], "born": birthday_str(p["born"]),
                                 "updated": p.get("updated")} for k, p in people.items()}
            rng = random.Random(d["options"]["seed"])
            used = set()
            for m in range(1, 13):
                pins = (d["months"].get(str(m)) or {}).get("pinned", [])
                used |= set(pins)
            months = {}
            for m in range(1, 13):
                job.update(f"Choosing photos for {MONTHS[m - 1]}…", m - 1, 12)
                old = d["months"].get(str(m)) or {}
                months[str(m)] = self._month_photos(api, people, m, rng, old.get("pinned", []), used)
                used |= set(months[str(m)]["photo_ids"])
            d["months"] = months
            d["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            store.save(d)
            return {"people": len(people)}

    @staticmethod
    def _month_photos(api, people, m, rng, pinned, used):
        celebrants = sorted((p for p in people.values() if p["born"].month == m),
                            key=lambda p: (p["born"].day, p["name"].casefold()))
        n = max(MIN_PHOTOS, min(len(celebrants), MAX_PHOTOS))
        exclude = used - set(pinned)
        if celebrants:
            ids = pick_month_photos(api, celebrants, n, rng, pinned=pinned, exclude=exclude)
            if len(ids) < n:
                ids = pick_filler_photos(api, n, rng, pinned=ids, exclude=exclude)
        else:
            ids = pick_filler_photos(api, n, rng, pinned=pinned, exclude=exclude)
        return {"photo_ids": ids, "pinned": [a for a in pinned if a in ids]}

    def shuffle_perpetual_month(self, pid, month):
        """New photos for one month; pinned ones stay."""
        month = int(month)
        if not 1 <= month <= 12:
            raise ValueError("Month must be 1-12")
        with self._perp_locked(pid):
            store = self._perp_store()
            d = store.load(pid)
            if not d.get("generated_at"):
                raise ValueError("Make the calendar first")
            api = self.api()
            people = self._people(d)
            old = d["months"].get(str(month)) or {}
            used = {a for k, ms in d["months"].items() if k != str(month) for a in ms["photo_ids"]}
            used |= set(old.get("photo_ids", [])) - set(old.get("pinned", []))  # new ones, please
            d["months"][str(month)] = self._month_photos(api, people, month, random.Random(),
                                                         old.get("pinned", []), used)
            store.save(d)
            return self.perpetual_view(pid)

    def pin_perpetual_photo(self, pid, month, asset, pinned):
        with self._perp_locked(pid):
            store = self._perp_store()
            d = store.load(pid)
            ms = d["months"].get(str(int(month)))
            if not ms or asset not in ms["photo_ids"]:
                raise KeyError("That photo isn't on this month")
            pins = [a for a in ms.get("pinned", []) if a != asset]
            ms["pinned"] = pins + ([asset] if pinned else [])
            store.save(d)
            return self.perpetual_view(pid)

    # -------------------------------------------------------------- render
    def _perp_images(self, d, people, embed, print_px=None):
        """Faces and month photos: URLs for previews, data URIs to print. print_px: full-size
        photos scaled to that size (print services), else Immich's previews."""
        if not embed:
            faces = {k: f"/img/face/{k}?v={p.get('updated') or ''}" for k, p in people.items()}
            photos = {m: [f"/img/preview/{a}" for a in (d["months"].get(str(m)) or {}).get("photo_ids", [])]
                      for m in range(1, 13)}
            return faces, photos
        api = self._api_or_none()
        faces = {}
        for k, p in people.items():
            blob = self._cached_or_fetch("faces", ImageCache.key(k, p.get("updated")),
                                         api and (lambda k=k: api.face(k)))
            if blob:
                faces[k] = data_uri(blob)
        photos = {}
        for m in range(1, 13):
            photos[m] = []
            for a in (d["months"].get(str(m)) or {}).get("photo_ids", []):
                if print_px:
                    blob = self._cached_or_fetch(f"print{print_px}", ImageCache.key(a),
                                                 api and (lambda a=a: fetch_print_photo(api, a, print_px)))
                else:
                    blob = self._cached_or_fetch("previews", ImageCache.key(a),
                                                 api and (lambda a=a: api.preview(a)))
                if blob:
                    photos[m].append(data_uri(blob))
        return faces, photos

    def perpetual_html(self, pid, embed=False):
        d = self._perp_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the calendar first")
        people = self._people(d)
        faces, photos = self._perp_images(d, people, embed)
        return render_pages(d["name"], people, faces, photos, d["options"].get("show_years", True),
                            d["options"].get("cover", True),
                            font_css=self.font_css if embed else self.preview_font_css)

    def perpetual_page_html(self, pid, page):
        """One page as it prints, for the previews (no grey background or shadow)."""
        doc = self.perpetual_html(pid)
        head, *sections = doc.split("<section")
        if not 0 <= int(page) < len(sections):
            raise KeyError("No such page")
        head = head.replace("</head>", "<style>html,body{background:#fff;overflow:hidden}"
                            ".page{margin:0!important;box-shadow:none!important}</style></head>")
        return head + "<section" + sections[int(page)].replace("</body></html>", "") + "</body></html>"

    def perpetual_poster_html(self, pid, embed=False, bare=False):
        d = self._perp_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the calendar first")
        people = self._people(d)
        faces, _ = self._perp_images(d, people, embed) if embed else (
            {k: f"/img/face/{k}?v={p.get('updated') or ''}" for k, p in people.items()}, None)
        doc = render_poster(d["name"], people, faces, d["options"].get("show_years", True),
                            font_css=self.font_css if embed else self.preview_font_css)
        if bare:
            doc = doc.replace("</head>", "<style>html,body{background:#fff;overflow:hidden}"
                              ".poster{margin:0!important;box-shadow:none!important}</style></head>")
        return doc

    def perpetual_double_html(self, pid, fmt="a4-double", embed=False, bleed=0.0):
        """The A4 / A3 Double pages for print services (previews: no bleed, preview photos)."""
        d = self._perp_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the calendar first")
        if fmt not in FORMATS:
            raise ValueError("Format must be a4-double or a3-double")
        people = self._people(d)
        faces, photos = self._perp_images(d, people, embed, PRINT_PX[fmt] if embed else None)
        return render_double(d["name"], people, faces, photos, d["options"].get("show_years", True), fmt,
                             font_css=self.font_css if embed else self.preview_font_css, bleed=bleed)

    # -------------------------------------------------------------- export
    def start_perpetual_export(self, pid, layout="a4"):
        d = self._perp_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the calendar first")
        if layout not in ("a4", "poster") and layout not in PRINTER_LAYOUTS:
            raise ValueError("Layout must be a4, poster, or a print service PDF")
        return self.jobs.submit("perpetual-export", f"perpetual:{pid}",
                                lambda job: self._perpetual_export(job, pid, layout))

    def _perpetual_export(self, job, pid, layout):
        job.update("Getting photos…")
        if layout in PRINTER_LAYOUTS:
            doc = self.perpetual_double_html(pid, layout.split("-", 1)[1], embed=True, bleed=BLEED_MM)
        elif layout == "poster":
            doc = self.perpetual_poster_html(pid, embed=True)
        else:
            doc = self.perpetual_html(pid, embed=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(self.paths.output, f"perpetual-{pid}-{layout}-{stamp}.pdf")
        job.update("Printing the PDF with Chromium…", 0, 0)
        with tempfile.TemporaryDirectory() as work:
            html_path = os.path.join(work, "perpetual.html")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(doc)
            errors = []
            if not to_pdf(html_path, path, log=errors.append):
                raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
        return {"files": [os.path.basename(path)]}

    def perpetual_exports(self, pid=None):
        try:
            names = os.listdir(self.paths.output)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted(names, key=lambda n: n[-19:-4], reverse=True):
            m = PERPETUAL_EXPORT_RE.match(n)
            if m and (pid is None or m.group(1) == pid):
                out.append({"name": n, "kind": m.group(2), "url": f"/exports/{n}",
                            "size": os.path.getsize(os.path.join(self.paths.output, n))})
        return out

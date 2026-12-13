"""Through the years: one person, a photo for each year of age, as a poster.

One project file per poster in /config/projects/years/<id>.json:

    {"id", "kind": "years", "name", "created",
     "options": {"person", "title", "labels": "age"|"year"|"both", "missing": "tile"|"skip",
                 "paper": "a3", "colour": "#ffffff", "from_age": 0, "to_age": null (= now), "seed"},
     "snapshot": {"name", "born", "updated"},
     "years": {"<age>": {"asset", "pinned", "crop"}},
     "face_access": true|false|null, "generated_at"}

A crop with "auto": true was worked out from the face box Immich found (GET /faces,
which needs the face.read permission). Moving or zooming a photo by hand replaces it.

For age n the app searches the person's photos taken between their n-th and (n+1)-th
birthdays: solo photos first, then favourites, then the rest.
"""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import tempfile

from ..builder import data_uri, fetch_print_photo
from ..cache import ImageCache
from ..client import ImmichError
from ..dates import birthday_in, parse_birth
from ..faces import face_box, face_crop
from ..pdf import to_pdf
from ..render import crop_style
from ..render_years import BLEED_MM, HOME_PAPERS, LABELS, PAPERS, page_box, render_years
from .projects import ProjectStore

YEARS_EXPORT_RE = re.compile(r"^years-([0-9a-f]{12})-(home|poster)-([a-z0-9]+)-\d{8}-\d{6}\.pdf$")
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
POSTER_PHOTO_PX = 2000  # longest side for A2 and bigger
MAX_AGE = 110


def default_years(pid, name, person=None):
    return {"id": pid, "kind": "years", "name": name,
            "created": dt.datetime.now().isoformat(timespec="seconds"),
            "options": {"person": person, "title": "", "labels": "both", "missing": "tile",
                        "paper": "a3", "colour": "#ffffff", "from_age": 0, "to_age": None,
                        "seed": random.randrange(1 << 30)},
            "snapshot": {}, "years": {}, "generated_at": None}


def age_on(born, day):
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def year_window(born, n):
    """(from, to) ISO timestamps for the year between the n-th and (n+1)-th birthdays."""
    a = birthday_in(born.year + n, born)
    b = birthday_in(born.year + n + 1, born)
    return f"{a.isoformat()}T00:00:00.000Z", f"{b.isoformat()}T00:00:00.000Z"


class YearsMixin:
    """Through the years methods for Service."""

    def _years_store(self):
        if not hasattr(self, "_years_store_obj"):
            self._years_store_obj = ProjectStore(self.paths, "years")
        return self._years_store_obj

    def _years_locked(self, pid):
        return self._lock(f"years:{pid}")

    # -------------------------------------------------------------- read
    def list_years(self):
        return [{"id": d["id"], "name": d["name"], "created": d["created"],
                 "generated": bool(d.get("generated_at")),
                 "person": (d.get("snapshot") or {}).get("name")}
                for d in self._years_store().all()]

    def create_years(self, name, person=None):
        from .service import check_id
        name = (name or "").strip()[:80]
        if not name:
            raise ValueError("Give the poster a title")
        store = self._years_store()
        d = default_years(store.new_id(), name, check_id(person) if person else None)
        store.save(d)
        return self.years_view(d["id"])

    def _ages(self, d):
        o = d["options"]
        born = parse_birth(d["snapshot"].get("born")) if d.get("snapshot") else None
        if not born:
            return []
        top = age_on(born, dt.date.today())
        to = top if o.get("to_age") is None else min(int(o["to_age"]), top)
        return list(range(int(o.get("from_age") or 0), to + 1))

    def _years_face_crop(self, api, d, aid):
        """The crop that frames the person's face in photo aid, or None. Notes on d
        whether the API key may read faces, so the page can say what's missing."""
        try:
            faces = api.faces(aid)
        except ImmichError as e:
            if e.status in (401, 403):
                d["face_access"] = False
            return None
        d["face_access"] = True
        found = face_box(faces, d["options"]["person"])
        return face_crop(*found) if found else None

    def years_view(self, pid):
        d = self._years_store().load(pid)
        born = parse_birth(d["snapshot"].get("born")) if d.get("snapshot") else None
        tiles = []
        for n in self._ages(d):
            y = d["years"].get(str(n)) or {}
            tiles.append({"age": n, "year": born.year + n, "asset": y.get("asset"),
                          "pinned": bool(y.get("pinned")), "crop": y.get("crop"),
                          "thumb_url": f"/img/thumb/{y['asset']}" if y.get("asset") else None})
        job = self.jobs.active_for(f"years:{pid}")
        shown = [t for t in tiles if t["asset"] or d["options"].get("missing", "tile") == "tile"]
        _l, short, long_ = PAPERS[d["options"]["paper"]]
        w, h = page_box(d["options"]["paper"], short, long_, len(shown))[:2]
        return {"poster_px": [round(w * 96 / 25.4), round(h * 96 / 25.4)],**{k: d[k] for k in ("id", "kind", "name", "created", "options", "generated_at")},
                "person_name": d["snapshot"].get("name"), "born": d["snapshot"].get("born"),
                "tiles": tiles, "found": sum(1 for t in tiles if t["asset"]),
                "face_access": d.get("face_access"),
                "papers": {k: v[0] for k, v in PAPERS.items()}, "home_papers": list(HOME_PAPERS),
                "preview_url": f"/years/{pid}/poster",
                "exports": self.years_exports(pid), "job": job.to_dict() if job else None}

    def years_people(self):
        """Named people with a date of birth, to choose from."""
        from ..builder import load_people
        people, _missing = load_people(self.api())
        return [{"id": p["id"], "name": p["name"], "born": p["born"].isoformat(),
                 "face_url": f"/img/face/{p['id']}?v={p.get('updated') or ''}"}
                for p in sorted(people.values(), key=lambda p: p["name"].casefold())]

    # -------------------------------------------------------------- edit
    def update_years(self, pid, values):
        from .service import check_id
        with self._years_locked(pid):
            store = self._years_store()
            d = store.load(pid)
            o = d["options"]
            for k, v in values.items():
                if k == "name":
                    v = str(v or "").strip()[:80]
                    if not v:
                        raise ValueError("Give the poster a title")
                    d["name"] = v
                elif k == "person":
                    v = check_id(v) if v else None
                    if v != o.get("person"):
                        o["person"], d["years"], d["snapshot"], d["generated_at"] = v, {}, {}, None
                elif k == "title":
                    o["title"] = str(v or "").strip()[:80]
                elif k == "labels":
                    if v not in LABELS:
                        raise ValueError(f"Labels must be one of: {', '.join(LABELS)}")
                    o[k] = v
                elif k == "missing":
                    if v not in ("tile", "skip"):
                        raise ValueError("Missing years are shown as a tile or skipped")
                    o[k] = v
                elif k == "paper":
                    if v not in PAPERS:
                        raise ValueError(f"Paper must be one of: {', '.join(PAPERS)}")
                    o[k] = v
                elif k == "colour":
                    if not COLOUR_RE.match(v or ""):
                        raise ValueError("Colour must look like #1f3a5f")
                    o[k] = v
                elif k in ("from_age", "to_age"):
                    if v is None and k == "to_age":
                        o[k] = None
                        continue
                    v = int(v)
                    if not 0 <= v <= MAX_AGE:
                        raise ValueError(f"Ages run from 0 to {MAX_AGE}")
                    o[k] = v
                else:
                    raise ValueError(f"Unknown option: {k}")
            if o.get("to_age") is not None and o["to_age"] < (o.get("from_age") or 0):
                raise ValueError("The last age must come after the first")
            store.save(d)
            return self.years_view(pid)

    def delete_years(self, pid):
        with self._years_locked(pid):
            self._years_store().delete(pid)

    # -------------------------------------------------------------- generate
    def start_years_generate(self, pid, fresh=False):
        d = self._years_store().load(pid)
        if not d["options"].get("person"):
            raise ValueError("Choose who the poster is about first")
        return self.jobs.submit("years", f"years:{pid}",
                                lambda job: self._years_generate(job, pid, fresh))

    def _age_photos(self, api, person, born, n, limit=100):
        """That year's photos of the person: solo first, then favourites, then the rest."""
        after, before = year_window(born, n)
        items = api.search(size=limit, personIds=[person], takenAfter=after, takenBefore=before,
                           withPeople=True)
        return sorted(items, key=lambda a: (len(a.get("people") or []) > 1, not a.get("isFavorite")))

    def _years_generate(self, job, pid, fresh):
        with self._years_locked(pid):
            store = self._years_store()
            d = store.load(pid)
            api = self.api()
            person = d["options"]["person"]
            job.update("Reading people from Immich…")
            p = next((x for x in api.people(with_hidden=True) if x["id"] == person), None)
            if not p or not (p.get("name") or "").strip():
                raise ValueError("That person isn't in Immich any more")
            born = parse_birth(p.get("birthDate"))
            if not born:
                raise ValueError(f"{p['name'].strip()} has no date of birth in Immich. Add it there first")
            d["snapshot"] = {"name": p["name"].strip(), "born": born.isoformat(),
                             "updated": p.get("updatedAt")}
            if fresh:
                d["options"]["seed"] = random.randrange(1 << 30)
            rng = random.Random(d["options"]["seed"])
            ages = self._ages(d)
            old = d["years"]
            keep = {k: v for k, v in old.items() if v.get("pinned")}  # pinned photos always stay
            used = {v["asset"] for v in keep.values()}
            years = dict(keep)
            for i, n in enumerate(ages, 1):
                job.update(f"Finding photos at age {n}… {i}/{len(ages)}", i, len(ages))
                if str(n) in years:
                    continue
                photos = self._age_photos(api, person, born, n)
                # Some shuffling within the best group, so "start afresh" picks others.
                solo = [a for a in photos if len(a.get("people") or []) <= 1]
                best = (solo or photos)[:6]
                rng.shuffle(best)
                pick = next((a["id"] for a in best + photos if a["id"] not in used), None)
                if pick:
                    years[str(n)] = {"asset": pick, "pinned": False}
                    crop = self._years_face_crop(api, d, pick)
                    if crop:
                        years[str(n)]["crop"] = crop
                    used.add(pick)
            d["years"] = years
            d["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            store.save(d)
            missing = [n for n in ages if str(n) not in years]
            return {"years": len(ages), "found": len(ages) - len(missing), "missing": missing}

    def years_candidates(self, pid, age):
        d = self._years_store().load(pid)
        born = parse_birth(d["snapshot"].get("born")) if d.get("snapshot") else None
        if not born:
            raise ValueError("Make the poster first")
        age = int(age)
        cur = (d["years"].get(str(age)) or {}).get("asset")
        used = {v["asset"]: int(k) for k, v in d["years"].items() if int(k) != age}
        items = self._age_photos(self.api(), d["options"]["person"], born, age)
        return {"age": age, "candidates": [
            {"id": a["id"], "thumb_url": f"/img/thumb/{a['id']}", "favourite": bool(a.get("isFavorite")),
             "current": a["id"] == cur, "used_on": used.get(a["id"]),
             "others": len(a.get("people") or []) > 1} for a in items]}

    def set_years_tile(self, pid, age, values):
        from .service import check_id
        with self._years_locked(pid):
            store = self._years_store()
            d = store.load(pid)
            age = int(age)
            if age not in self._ages(d):
                raise KeyError("That age isn't on the poster")
            y = d["years"].setdefault(str(age), {"asset": None, "pinned": False})
            if "asset" in values:
                if values["asset"]:
                    y.update(asset=check_id(values["asset"], "photo id"), pinned=True)
                    y.pop("crop", None)
                    crop = self._years_face_crop(self.api(), d, y["asset"])
                    if crop:
                        y["crop"] = crop
                else:
                    d["years"].pop(str(age))
                    store.save(d)
                    return self.years_view(pid)
            if values.get("crop") is not None:
                cr = values["crop"]
                y["crop"] = {"x": min(100.0, max(0.0, float(cr.get("x", 50)))),
                             "y": min(100.0, max(0.0, float(cr.get("y", 35)))),
                             "zoom": min(3.0, max(1.0, float(cr.get("zoom", 1))))}
                y["pinned"] = True
            if values.get("pinned") is not None:
                y["pinned"] = bool(values["pinned"])
            if not y.get("asset"):
                d["years"].pop(str(age))
            store.save(d)
            return self.years_view(pid)

    def start_years_faces(self, pid):
        """Frame every photo on its face again, except ones moved or zoomed by hand."""
        self._years_store().load(pid)
        return self.jobs.submit("years", f"years:{pid}", lambda job: self._years_faces(job, pid))

    def _years_faces(self, job, pid):
        with self._years_locked(pid):
            store = self._years_store()
            d = store.load(pid)
            api = self.api()
            todo = [(k, y) for k, y in d["years"].items()
                    if y.get("asset") and (not y.get("crop") or y["crop"].get("auto"))]
            framed = 0
            for i, (_k, y) in enumerate(todo, 1):
                job.update(f"Framing faces… {i}/{len(todo)}", i, len(todo))
                crop = self._years_face_crop(api, d, y["asset"])
                if d.get("face_access") is False:
                    break
                if crop:
                    y["crop"] = crop
                    framed += 1
                else:
                    y.pop("crop", None)
            store.save(d)
            if d.get("face_access") is False:
                raise ValueError("The Immich API key can't read faces. Add the face.read permission to it")
            return {"framed": framed, "photos": len(todo)}

    def cycle_years_tile(self, pid, age):
        """The next photo from that year that isn't on another tile."""
        cands = self.years_candidates(pid, age)["candidates"]
        free = [c for c in cands if c["used_on"] is None]
        if not free:
            raise ValueError("No other photos from that year")
        ids = [c["id"] for c in free]
        cur = next((c["id"] for c in free if c["current"]), None)
        nxt = ids[(ids.index(cur) + 1) % len(ids)] if cur in ids else ids[0]
        if nxt == cur:
            raise ValueError("No other photos from that year")
        return self.set_years_tile(pid, age, {"asset": nxt})

    # -------------------------------------------------------------- render
    def _years_src(self, aid, paper, embed):
        if not embed:
            return f"/img/preview/{aid}"
        api = self._api_or_none()
        if paper in HOME_PAPERS:
            blob = self._cached_or_fetch("previews", ImageCache.key(aid), api and (lambda: api.preview(aid)))
        else:
            blob = self._cached_or_fetch(f"print{POSTER_PHOTO_PX}", ImageCache.key(aid),
                                         api and (lambda: fetch_print_photo(api, aid, POSTER_PHOTO_PX)))
        return data_uri(blob) if blob else None

    def years_html(self, pid, embed=False, paper=None, bleed=0.0, bare=False):
        d = self._years_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the poster first")
        o = d["options"]
        paper = paper or o["paper"]
        born = parse_birth(d["snapshot"]["born"])
        tiles = []
        for n in self._ages(d):
            y = d["years"].get(str(n))
            photo = None
            if y and y.get("asset"):
                src = self._years_src(y["asset"], paper, embed)
                c = y.get("crop") or {"x": 50, "y": 35, "zoom": 1}
                photo = (src, crop_style(c["x"], c["y"], c["zoom"])) if src else None
            if photo or o.get("missing", "tile") == "tile":
                tiles.append({"age": n, "year": born.year + n, "photo": photo})
        ages = self._ages(d) or [0]
        title = o.get("title") or d["snapshot"]["name"]
        subtitle = f"Born {born.day} {born.strftime('%B')} {born.year}"
        end = min(born.year + ages[-1] + 1, dt.date.today().year)
        footer = f"{born.year + ages[0]} – {end}"
        doc = render_years(title, subtitle, footer, tiles, paper, o.get("colour", "#ffffff"),
                           o.get("labels", "both"), bleed,
                           font_css=self.font_css if embed else self.preview_font_css)
        if bare:
            doc = doc.replace("</head>", "<style>html,body{background:transparent;overflow:hidden}"
                              ".poster{margin:0!important;box-shadow:none!important}</style></head>")
        return doc

    # -------------------------------------------------------------- export
    def start_years_export(self, pid, layout="home", paper=None):
        d = self._years_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the poster first")
        paper = paper or d["options"]["paper"]
        if layout not in ("home", "poster"):
            raise ValueError("Layout must be home or poster")
        if paper not in PAPERS or (layout == "home" and paper not in HOME_PAPERS):
            raise ValueError("Home printing is A4 or A3; bigger sizes are for poster printers")
        return self.jobs.submit("years-export", f"years:{pid}",
                                lambda job: self._years_export(job, pid, layout, paper))

    def _years_export(self, job, pid, layout, paper):
        job.update("Getting photos…")
        doc = self.years_html(pid, embed=True, paper=paper, bleed=BLEED_MM if layout == "poster" else 0.0,
                              bare=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(self.paths.output, f"years-{pid}-{layout}-{paper}-{stamp}.pdf")
        job.update("Printing the PDF with Chromium…", 0, 0)
        with tempfile.TemporaryDirectory() as work:
            html_path = os.path.join(work, "years.html")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(doc)
            errors = []
            if not to_pdf(html_path, path, log=errors.append):
                raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
        return {"files": [os.path.basename(path)]}

    def years_exports(self, pid=None):
        try:
            names = os.listdir(self.paths.output)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted(names, key=lambda n: n[-19:-4], reverse=True):
            m = YEARS_EXPORT_RE.match(n)
            if m and (pid is None or m.group(1) == pid):
                out.append({"name": n, "layout": m.group(2), "paper": m.group(3),
                            "label": f"{'Poster printer' if m.group(2) == 'poster' else 'Home print'}, "
                                     f"{PAPERS.get(m.group(3), (m.group(3),))[0]}",
                            "url": f"/exports/{n}", "size": os.path.getsize(os.path.join(self.paths.output, n))})
        return out

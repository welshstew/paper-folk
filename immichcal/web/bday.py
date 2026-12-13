"""Birthday cards printed at home, and the "Upcoming birthdays" list that starts them.

One project file per card in /config/projects/bday/<id>.json:

    {"id", "kind": "bday", "name", "created",
     "options": {"person", "size": "a5", "design": "age", "message", "inside_photo": false,
                 "credit": false, "colour", "age": null (= the age they turn next), "copies": 1},
     "snapshot": {"name", "born" or null, "updated"},
     "slots": [{"asset", "crop", "label", "chosen"}],   front photos, in order
     "inside": {"asset", "crop"} or null,
     "ai": {"variants", "chosen", "errors"},   AI versions of the photos (see deck_ai.py)
     "generated_at"}
"""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import tempfile

from ..builder import data_uri, load_people
from ..cache import ImageCache
from ..dates import MONTHS, birthday_in, has_year, parse_birth
from ..pdf import to_pdf
from ..render import ACCENTS, crop_style
from ..render_bday import (DESIGNS, LAYOUTS, PHOTOS_FOR, back_html, default_message, front_html,
                           inside_html, render_card, render_panel)
from .projects import ProjectStore
from .years import age_on, year_window

BDAY_EXPORT_RE = re.compile(r"^bday-([0-9a-f]{12})-([a-z0-9]+)-\d{8}-\d{6}\.pdf$")
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
UPCOMING_DAYS = 60


def next_birthday(born, today):
    nxt = birthday_in(today.year, born)
    if nxt < today:
        nxt = birthday_in(today.year + 1, born)
    return nxt


def default_bday(pid, name, person=None):
    return {"id": pid, "kind": "bday", "name": name,
            "created": dt.datetime.now().isoformat(timespec="seconds"),
            "options": {"person": person, "size": "a5", "design": "age", "message": None,
                        "inside_photo": False, "credit": False, "colour": None, "age": None,
                        "copies": 1, "seed": random.randrange(1 << 30)},
            "snapshot": {}, "slots": [], "inside": None, "generated_at": None}


class BdayMixin:
    """Birthday card methods for Service."""

    def _bday_store(self):
        if not hasattr(self, "_bday_store_obj"):
            self._bday_store_obj = ProjectStore(self.paths, "bday")
        return self._bday_store_obj

    def _bday_locked(self, pid):
        return self._lock(f"bday:{pid}")

    # -------------------------------------------------------------- people
    def upcoming_birthdays(self, days=UPCOMING_DAYS, today=None):
        """Birthdays in the next `days` days, soonest first."""
        today = today or dt.date.today()
        people, _missing = load_people(self.api(), allow_no_year=True)
        out = []
        for p in people.values():
            nxt = next_birthday(p["born"], today)
            if (nxt - today).days <= days:
                out.append({"id": p["id"], "name": p["name"], "date": nxt.isoformat(),
                            "when": "Today" if nxt == today else "Tomorrow" if (nxt - today).days == 1
                            else f"{nxt.day} {MONTHS[nxt.month - 1][:3]}",
                            "in_days": (nxt - today).days,
                            "age": nxt.year - p["born"].year if has_year(p["born"]) else None,
                            "face_url": f"/img/face/{p['id']}?v={p.get('updated') or ''}"})
        return sorted(out, key=lambda x: (x["in_days"], x["name"].casefold()))

    def bday_people(self):
        """Everyone named, with or without a date of birth."""
        people, missing = load_people(self.api())
        out = [{"id": p["id"], "name": p["name"], "born": p["born"].isoformat()} for p in people.values()]
        out += [{"id": p["id"], "name": p["name"], "born": None} for p in missing]
        return sorted(out, key=lambda p: p["name"].casefold())

    # -------------------------------------------------------------- read
    def list_bday(self):
        return [{"id": d["id"], "name": d["name"], "created": d["created"],
                 "generated": bool(d.get("generated_at")), "person": (d.get("snapshot") or {}).get("name")}
                for d in self._bday_store().all()]

    def create_bday(self, person, name=None):
        from .service import check_id
        person = check_id(person)
        p = next((x for x in self.bday_people() if x["id"] == person), None)
        if not p:
            raise KeyError("No such person in your photo library")
        store = self._bday_store()
        d = default_bday(store.new_id(), (name or f"{p['name']}'s birthday card").strip()[:80], person)
        store.save(d)
        return self.bday_view(d["id"])

    def _bday_age(self, d):
        o = d["options"]
        if o.get("age"):
            return int(o["age"])
        born = parse_birth(d["snapshot"].get("born")) if d.get("snapshot") else None
        if not born:
            return None
        nxt = next_birthday(born, dt.date.today())
        return nxt.year - born.year

    def _bday_colour(self, d):
        if d["options"].get("colour"):
            return d["options"]["colour"]
        born = parse_birth(d["snapshot"].get("born")) if d.get("snapshot") else None
        return ACCENTS[born.month - 1] if born else ACCENTS[1]

    def bday_message(self, d):
        o = d["options"]
        if o.get("message") is not None:
            return o["message"]
        return default_message(d["snapshot"].get("name"), self._bday_age(d))

    def bday_view(self, pid):
        d = self._bday_store().load(pid)
        o = d["options"]
        lay = LAYOUTS[o["size"]]
        job = self.jobs.active_for(f"bday:{pid}")
        return {**{k: d[k] for k in ("id", "kind", "name", "created", "options", "generated_at")},
                "person_name": d["snapshot"].get("name"), "born": d["snapshot"].get("born"),
                "age": self._bday_age(d), "message": self.bday_message(d), "colour": self._bday_colour(d),
                "slots": [{"i": i, "asset": s.get("asset"), "label": s.get("label", ""), "crop": s.get("crop"),
                           "chosen": bool(s.get("chosen")),
                           "thumb_url": f"/img/thumb/{s['asset']}" if s.get("asset") else None}
                          for i, s in enumerate(d["slots"])],
                "inside": d.get("inside"),
                # The photo slots as "cards", for the shared AI panel (deck_ai.py, scope "bday").
                "cards": [{"id": str(i), "asset": s.get("asset"), "photo": True} for i, s in enumerate(d["slots"])]
                + ([{"id": "inside", "asset": (d.get("inside") or {}).get("asset"), "photo": True}]
                   if o.get("inside_photo") else []),
                "ai": self.deck_ai_view(d, "bday"),
                "panel_px": [round(lay.pw * 96 / 25.4), round(lay.ph * 96 / 25.4)],
                "panels": {k: f"/bday/{pid}/panel/{k}" for k in ("front", "inside_left", "inside_right", "back")},
                "sizes": {k: {"label": v.label, "envelope": v.envelope, "flip": v.flip} for k, v in LAYOUTS.items()},
                "designs": DESIGNS, "exports": self.bday_exports(pid), "job": job.to_dict() if job else None}

    # -------------------------------------------------------------- edit
    def update_bday(self, pid, values):
        from .service import check_id
        with self._bday_locked(pid):
            store = self._bday_store()
            d = store.load(pid)
            o = d["options"]
            refill = False
            for k, v in values.items():
                if k == "name":
                    v = str(v or "").strip()[:80]
                    if not v:
                        raise ValueError("Give the card a name")
                    d["name"] = v
                elif k == "person":
                    v = check_id(v) if v else None
                    if v != o.get("person"):
                        o["person"], d["slots"], d["inside"], d["snapshot"], d["generated_at"] = v, [], None, {}, None
                elif k == "size":
                    if v not in LAYOUTS:
                        raise ValueError(f"Size must be one of: {', '.join(LAYOUTS)}")
                    o[k] = v
                elif k == "design":
                    if v not in DESIGNS:
                        raise ValueError(f"Design must be one of: {', '.join(DESIGNS)}")
                    if v != o["design"]:
                        refill, d["slots"] = True, []  # the old design's photos don't carry over
                    o[k] = v
                elif k == "message":
                    o[k] = None if v is None else str(v)[:400]
                elif k in ("inside_photo", "credit"):
                    o[k] = bool(v)
                    refill = refill or k == "inside_photo"
                elif k == "colour":
                    if v is not None and not COLOUR_RE.match(v):
                        raise ValueError("Colour must look like #1f3a5f")
                    o[k] = v
                elif k == "age":
                    if v is not None and not 0 < int(v) < 130:
                        raise ValueError("Age must be 1 to 129")
                    o[k] = None if v is None else int(v)
                elif k == "copies":
                    o[k] = 2 if int(v) >= 2 else 1
                else:
                    raise ValueError(f"Unknown option: {k}")
            store.save(d)
        if refill and d.get("generated_at"):
            self._bday_fill(pid, keep_chosen=True)
        return self.bday_view(pid)

    def delete_bday(self, pid):
        with self._bday_locked(pid):
            self._bday_store().delete(pid)
        self.drop_deck_ai(pid, "bday")

    # -------------------------------------------------------------- photos
    def start_bday_generate(self, pid, fresh=False):
        d = self._bday_store().load(pid)
        if not d["options"].get("person"):
            raise ValueError("Choose who the card is for first")
        return self.jobs.submit("bday", f"bday:{pid}",
                                lambda job: self._bday_fill(pid, keep_chosen=True, job=job, fresh=fresh))

    def _bday_fill(self, pid, keep_chosen=True, job=None, fresh=False):
        with self._bday_locked(pid):
            store = self._bday_store()
            d = store.load(pid)
            api = self.api()
            person = d["options"]["person"]
            if job:
                job.update("Reading people…")
            p = next((x for x in api.people(with_hidden=True) if x["id"] == person), None)
            if not p or not (p.get("name") or "").strip():
                raise ValueError("That person isn't in your photo library any more")
            born = parse_birth(p.get("birthDate"))
            d["snapshot"] = {"name": p["name"].strip(), "born": born.isoformat() if born else None,
                             "updated": p.get("updatedAt")}
            if fresh:
                d["options"]["seed"] = random.randrange(1 << 30)
            rng = random.Random(d["options"]["seed"])
            design = d["options"]["design"]
            n = PHOTOS_FOR[design]
            if job:
                job.update("Choosing photos…")
            picks = self._bday_picks(api, person, born, design, n, rng)
            old = d["slots"] if keep_chosen else []
            slots = []
            for i in range(n):
                o = old[i] if i < len(old) else None
                if o and o.get("chosen") and o.get("asset"):
                    slots.append(o)
                else:
                    slots.append(picks[i] if i < len(picks) else {"asset": None, "label": ""})
            used = {s["asset"] for s in slots if s.get("asset")}
            for i, s in enumerate(slots):  # no photo twice after keeping chosen ones
                if not s.get("chosen") and s.get("asset") and list(x.get("asset") for x in slots).count(s["asset"]) > 1:
                    spare = next((x for x in picks if x["asset"] not in used), None)
                    slots[i] = spare or {"asset": None, "label": ""}
                    if spare:
                        used.add(spare["asset"])
            d["slots"] = slots
            if d["options"].get("inside_photo"):
                if not (d.get("inside") and d["inside"].get("chosen") and keep_chosen):
                    pool = self._person_photos(api, person, rng)
                    pick = next((a for a in pool if a not in used), None)
                    d["inside"] = {"asset": pick} if pick else None
            else:
                d["inside"] = None
            d["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            store.save(d)
            return {"photos": sum(1 for s in slots if s.get("asset"))}

    @staticmethod
    def _person_photos(api, person, rng, limit=200):
        favs = api.search(size=limit, personIds=[person], isFavorite=True, withPeople=True)
        rest = api.search(size=limit, personIds=[person], withPeople=True)
        seen = {a["id"] for a in favs}

        def solo_first(items):
            items = list(items)
            rng.shuffle(items)
            return sorted(items, key=lambda a: len(a.get("people") or []) > 1)
        return [a["id"] for a in solo_first(favs) + solo_first(a for a in rest if a["id"] not in seen)]

    def _bday_picks(self, api, person, born, design, n, rng):
        """[{"asset", "label"}] for the front."""
        if design == "then-now":
            early = api.search(size=20, personIds=[person], order="asc", withPeople=True)
            late = api.search(size=20, personIds=[person], order="desc", withPeople=True)
            out = []
            for items in (early, late):
                a = next((x for x in sorted(items[:8], key=lambda x: len(x.get("people") or []) > 1)
                          if x["id"] not in {o["asset"] for o in out}), None)
                if a:
                    year = (a.get("localDateTime") or "")[:4]
                    out.append({"asset": a["id"], "label": year})
            return out
        if design == "strip":
            if not born:
                ids = self._person_photos(api, person, rng)[:n]
                return [{"asset": a, "label": ""} for a in ids]
            today = dt.date.today()
            ages = list(range(0, age_on(born, today) + 1))
            found = []
            for age in ages:  # oldest first, so it reads as growing up
                after, before = year_window(born, age)
                items = api.search(size=10, personIds=[person], takenAfter=after, takenBefore=before,
                                   withPeople=True)
                if items:
                    items.sort(key=lambda a: (len(a.get("people") or []) > 1, not a.get("isFavorite")))
                    found.append((age, items[0]["id"]))
            if len(found) > n:  # spread across the years
                step = (len(found) - 1) / (n - 1)
                found = [found[round(i * step)] for i in range(n)]
            return [{"asset": a, "label": f"Age {age}"} for age, a in found]
        ids = self._person_photos(api, person, rng)[:n]
        return [{"asset": a, "label": ""} for a in ids]

    def bday_candidates(self, pid, slot):
        d = self._bday_store().load(pid)
        person = d["options"]["person"]
        api = self.api()
        if slot == "inside" or d["options"]["design"] not in ("then-now", "strip"):
            favs = api.search(size=60, personIds=[person], isFavorite=True)
            seen = {a["id"] for a in favs}
            items = favs + [a for a in api.search(size=60, personIds=[person]) if a["id"] not in seen]
        else:
            order = "desc" if d["options"]["design"] == "then-now" and int(slot) == 1 else "asc"
            items = api.search(size=120, personIds=[person], order=order)
        cur = (d.get("inside") or {}).get("asset") if slot == "inside" else \
            (d["slots"][int(slot)] if int(slot) < len(d["slots"]) else {}).get("asset")
        born = parse_birth(d["snapshot"].get("born")) if d.get("snapshot") else None
        out = []
        for a in items[:120]:
            when = (a.get("localDateTime") or "")[:10]
            age = None
            if born and when:
                try:
                    age = age_on(born, dt.date.fromisoformat(when))
                except ValueError:
                    pass
                if age is not None and age < 0:
                    age = None  # dated before they were born: a wrong date, so say nothing
            out.append({"id": a["id"], "thumb_url": f"/img/thumb/{a['id']}", "favourite": bool(a.get("isFavorite")),
                        "current": a["id"] == cur, "year": when[:4] or None, "age": age})
        return {"slot": slot, "candidates": out}

    def set_bday_slot(self, pid, slot, values):
        from .service import check_id
        with self._bday_locked(pid):
            store = self._bday_store()
            d = store.load(pid)
            if slot == "inside":
                target = d.get("inside") or {}
                d["inside"] = target
            else:
                i = int(slot)
                if not 0 <= i < len(d["slots"]):
                    raise KeyError("No such photo on this card")
                target = d["slots"][i]
            if values.get("asset"):
                target.update(asset=check_id(values["asset"], "photo id"), chosen=True)
                target.pop("crop", None)
                if "label" not in values and slot != "inside":
                    target["label"] = ""
            if "label" in values and slot != "inside":
                target["label"] = str(values["label"] or "")[:20]
            if values.get("crop") is not None:
                cr = values["crop"]
                target["crop"] = {"x": min(100.0, max(0.0, float(cr.get("x", 50)))),
                                  "y": min(100.0, max(0.0, float(cr.get("y", 35)))),
                                  "zoom": min(3.0, max(1.0, float(cr.get("zoom", 1))))}
                target["chosen"] = True
            store.save(d)
            return self.bday_view(pid)

    # -------------------------------------------------------------- render
    def _bday_src(self, slot, embed, d=None, key=None):
        if not slot or not slot.get("asset"):
            return None
        aid = slot["asset"]
        vid = self.chosen_card_variant(d, key, aid) if d is not None else None
        src = self.deck_variant_src(d, vid, embed, 1440, "bday") if vid else None  # its AI version
        if not src and embed:
            api = self._api_or_none()
            blob = self._cached_or_fetch("previews", ImageCache.key(aid), api and (lambda: api.preview(aid)))
            src = data_uri(blob) if blob else None
        elif not src:
            src = f"/img/preview/{aid}"
        if not src:
            return None
        c = slot.get("crop") or {"x": 50, "y": 35, "zoom": 1}
        return (src, crop_style(c["x"], c["y"], c["zoom"]))

    def _bday_panels(self, d, embed=False):
        o = d["options"]
        photos = [self._bday_src(s, embed, d, str(i)) for i, s in enumerate(d["slots"])]
        labels = [s.get("label", "") for s in d["slots"]]
        front = front_html(o["design"], d["snapshot"].get("name"), self._bday_age(d), photos, labels,
                           self._bday_colour(d))
        left, right = inside_html(self.bday_message(d),
                                  self._bday_src(d.get("inside"), embed, d, "inside") if o.get("inside_photo") else None)
        return {"front": front, "back": back_html(o.get("credit")), "inside_left": left, "inside_right": right}

    def bday_panel_html(self, pid, which):
        d = self._bday_store().load(pid)
        panels = self._bday_panels(d)
        if which not in panels:
            raise KeyError("No such panel")
        return render_panel(d["options"]["size"], panels[which], self._bday_colour(d), self.preview_font_css)

    def bday_html(self, pid, embed=False, offset=(0.0, 0.0)):
        d = self._bday_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the card first")
        return render_card(d["options"]["size"], self._bday_panels(d, embed), self._bday_colour(d), d["name"],
                           d["options"].get("copies", 1), offset,
                           font_css=self.font_css if embed else self.preview_font_css)

    # -------------------------------------------------------------- export
    def start_bday_export(self, pid, offset=(0.0, 0.0)):
        d = self._bday_store().load(pid)
        if not d.get("generated_at"):
            raise ValueError("Make the card first")
        dx, dy = (max(-10.0, min(10.0, float(v))) for v in offset)
        return self.jobs.submit("bday-export", f"bday:{pid}",
                                lambda job: self._bday_export(job, pid, (dx, dy)))

    def _bday_export(self, job, pid, offset):
        job.update("Getting photos…")
        d = self._bday_store().load(pid)
        doc = self.bday_html(pid, embed=True, offset=offset)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(self.paths.output, f"bday-{pid}-{d['options']['size']}-{stamp}.pdf")
        job.update("Printing the PDF with Chromium…", 0, 0)
        with tempfile.TemporaryDirectory() as work:
            html_path = os.path.join(work, "card.html")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(doc)
            errors = []
            if not to_pdf(html_path, path, log=errors.append):
                raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
        return {"files": [os.path.basename(path)]}

    def bday_exports(self, pid=None):
        try:
            names = os.listdir(self.paths.output)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted(names, key=lambda n: n[-19:-4], reverse=True):
            m = BDAY_EXPORT_RE.match(n)
            if m and (pid is None or m.group(1) == pid):
                lay = LAYOUTS.get(m.group(2))
                out.append({"name": n, "label": lay.label if lay else m.group(2), "url": f"/exports/{n}",
                            "size": os.path.getsize(os.path.join(self.paths.output, n))})
        return out

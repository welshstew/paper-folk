"""Card decks: storage, photo choice, previews and print exports.

One JSON file per deck in /config/decks/<id>.json:

    {"id", "kind": "playing", "name", "created",
     "options": {"size", "face_style", "show_names", "back_style", "back_colour",
                 "back_title", "back_photo", "seed"},
     "people":  [person ids used to auto-fill, in order],
     "rules":   {"rank": {"5": [pid, ...]}, "suit": {"H": [pid, ...]}},
     "cards":   {card id: {"person", "asset", "chosen", "pinned", "crop": {x, y, zoom}}},
     "snapshot": {person id: {"name", "updated"}},
     "generated_at"}

"chosen" marks a card whose person the user picked; "pinned" keeps its photo
through regenerating.
"""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import tempfile
import threading
import uuid

from ..builder import data_uri, fetch_print_photo
from ..cache import ImageCache
from ..cards import deck as D
from ..cards.impose import MODES, home_print_html, printer_html
from ..cards.render import card_css, render_back, render_face
from ..cards.sizes import CARD_SIZES, PAPERS, PRINTER_BLEED_MM, card_size
from ..cards.trumps_render import trump_css
from ..pdf import to_pdf
from .config import read_json, write_json

DECK_RE = re.compile(r"^[0-9a-f]{12}$")
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DECK_EXPORT_RE = re.compile(r"^cards-([0-9a-f]{12})-([a-z0-9-]+)-\d{8}-\d{6}\.(pdf|zip|csv)$")
PRINT_PHOTO_PX = 1600  # longest side of card photos in exports (~ 450 DPI on a poker card)
POOL_SIZE = 200


def default_deck(deck_id, name, kind="playing"):
    return {
        "id": deck_id, "kind": kind, "name": name,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "options": {"size": "poker", "face_style": "photo", "show_names": False,
                    "back_style": "pattern", "back_colour": "#1f3a5f", "back_title": name,
                    "back_photo": None, "seed": random.randrange(1 << 30)},
        "people": [], "rules": {"rank": {}, "suit": {}}, "cards": {}, "snapshot": {},
        "generated_at": None,
    }


class DeckStore:
    def __init__(self, paths):
        self.paths = paths
        self.lock = threading.RLock()

    def _path(self, deck_id):
        if not DECK_RE.match(deck_id or ""):
            raise KeyError("No such deck")
        return os.path.join(self.paths.decks, f"{deck_id}.json")

    def load(self, deck_id):
        d = read_json(self._path(deck_id), None)
        if d is None:
            raise KeyError("No such deck")
        return d

    def save(self, d):
        with self.lock:
            write_json(self._path(d["id"]), d)

    def create(self, name, kind="playing"):
        name = (name or "").strip()
        if not name:
            raise ValueError("Give the deck a name")
        if kind not in ("playing", "trumps", "pairs"):
            raise ValueError("A deck is playing cards, Trump Cards or Pairs")
        deck_id = uuid.uuid4().hex[:12]
        if kind == "trumps":
            from .trumps import default_trumps
            d = default_trumps(deck_id, name)
        elif kind == "pairs":
            from .pairs import default_pairs
            d = default_pairs(deck_id, name)
        else:
            d = default_deck(deck_id, name, kind)
        self.save(d)
        return d

    def delete(self, deck_id):
        path = self._path(deck_id)
        if not os.path.exists(path):
            raise KeyError("No such deck")
        os.remove(path)

    def all(self):
        try:
            names = os.listdir(self.paths.decks)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted(names):
            if n.endswith(".json") and DECK_RE.match(n[:-5]):
                d = read_json(os.path.join(self.paths.decks, n), None)
                if d:
                    out.append(d)
        return sorted(out, key=lambda d: d.get("created", ""), reverse=True)


def _check_uuid(value, what="person id"):
    from .service import check_id
    return check_id(value, what)


def _people_list(v):
    if v is None:
        return []
    items = [v] if isinstance(v, str) else list(v)
    return [_check_uuid(p) for p in items if p]


class DeckMixin:
    """Deck methods for Service (needs self.decks, self.api(), self.cache, self.jobs, fonts)."""

    # -------------------------------------------------------------- read
    @staticmethod
    def _cover_card(d):
        """The card that stands for the deck in lists."""
        if not d.get("generated_at"):
            return "BACK"
        if d["kind"] == "pairs":
            return f"{d['pairs'][0]['id']}-a" if d.get("pairs") else "BACK"
        return "TITLE" if d["kind"] == "trumps" else "AS"

    def list_decks(self):
        return [{"cover": self._cover_card(d), "id": d["id"], "kind": d["kind"], "name": d["name"], "created": d["created"],
                 "generated": bool(d.get("generated_at")), "size": d["options"]["size"],
                 "cards": (2 * len(d.get("pairs", [])) if d["kind"] == "pairs"
                           else len(d.get("tcards" if d["kind"] == "trumps" else "cards", {})))}
                for d in self.decks.all()]

    def deck_view(self, deck_id):
        d = self.decks.load(deck_id)
        if d["kind"] == "trumps":
            return self.trumps_view(d)
        if d["kind"] == "pairs":
            return self.pairs_view(d)
        names = {pid: p["name"] for pid, p in d["snapshot"].items()}
        cards = []
        for cid in D.card_ids():
            c = d["cards"].get(cid, {})
            cards.append({"id": cid, "name": D.card_name(cid),
                          "photo": D.has_photo(cid, d["options"]["face_style"]),
                          "person": c.get("person"), "person_name": names.get(c.get("person")),
                          "asset": c.get("asset"), "chosen": bool(c.get("chosen")),
                          "pinned": bool(c.get("pinned")), "crop": c.get("crop"),
                          "preview_url": f"/decks/{deck_id}/card/{cid}"})
        return {**{k: d[k] for k in ("id", "kind", "name", "created", "options", "people",
                                     "rules", "generated_at")},
                "cards": cards, "back_url": f"/decks/{deck_id}/card/BACK",
                "sizes": {k: s.label for k, s in CARD_SIZES.items() if k in ("poker", "bridge")},
                "face_styles": D.FACE_STYLES, "papers": {k: v[0] for k, v in PAPERS.items()},
                "exports": self.deck_exports(deck_id), "job": self._deck_job(deck_id),
                "ai": self.deck_ai_view(d)}

    def _deck_job(self, deck_id):
        job = self.jobs.active_for(f"deck:{deck_id}")
        return job.to_dict() if job else None

    def deck_people_choices(self):
        """Named people in Immich (for the deck's people list and rules), with groups."""
        groups = self.groups.load()
        out = [{"id": p["id"], "name": p["name"].strip(),
                "groups": groups["members"].get(p["id"], []),
                "face_url": f"/img/face/{p['id']}?v={p.get('updatedAt') or ''}"}
               for p in self.api().people() if (p.get("name") or "").strip()]
        out.sort(key=lambda x: x["name"].lower())
        return {"people": out, "groups": groups["groups"]}

    # -------------------------------------------------------------- edit
    def _deck_locked(self, deck_id):
        return self._lock(f"deck:{deck_id}")

    def rename_deck(self, deck_id, name):
        name = (name or "").strip()
        if not name:
            raise ValueError("Give the deck a name")
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            if d["options"].get("back_title") == d["name"]:
                d["options"]["back_title"] = name
            d["name"] = name
            self.decks.save(d)
            return self.deck_view(deck_id)

    def update_deck_options(self, deck_id, values):
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            o = d["options"]
            kind = d["kind"]
            own = {"playing": ("size", "face_style", "show_names"),
                   "trumps": ("colour", "title_card", "rules_card", "codes"),
                   "pairs": ("size", "pair_kind", "pairs", "show_names", "show_years",
                             "rules_card", "colour")}[kind]
            shared = ("back_style", "back_colour", "back_title", "back_photo", "back_art", "seed")
            for k, v in values.items():
                if v is None and k != "pairs":
                    continue
                if k not in own + shared:
                    raise ValueError(f"Unknown option: {k}")
                if k == "size":
                    sizes = ("square", "poker") if kind == "pairs" else ("poker", "bridge")
                    if v not in sizes:
                        raise ValueError(f"Size must be {' or '.join(sizes)}")
                elif k == "pair_kind":
                    from ..cards.pairs import KINDS
                    if v not in KINDS:
                        raise ValueError(f"Kind of pair must be one of: {', '.join(KINDS)}")
                elif k == "pairs":
                    from ..cards.pairs import MAX_PAIRS, MIN_PAIRS
                    if v is not None:
                        v = int(v)
                        if not MIN_PAIRS <= v <= MAX_PAIRS:
                            raise ValueError(f"A deck has {MIN_PAIRS} to {MAX_PAIRS} pairs")
                elif k == "face_style":
                    if v not in D.FACE_STYLES:
                        raise ValueError("Face style must be photo or classic")
                elif k == "back_style":
                    if v not in ("pattern", "photo", "art"):
                        raise ValueError("Back must be pattern, photo or art")
                    if v == "art" and not (values.get("back_art") or o.get("back_art")):
                        raise ValueError("Make some back art first")
                elif k == "back_art":
                    variants = (d.get("ai") or {}).get("variants") or {}
                    if v is not None and (variants.get(v) or {}).get("card") != "BACK-ART":
                        raise ValueError("No such card-back art")
                elif k == "back_colour":
                    if not COLOUR_RE.match(v):
                        raise ValueError("Colour must look like #1f3a5f")
                elif k == "back_photo":
                    v = _check_uuid(v, "photo id") if v else None
                elif k == "back_title":
                    v = str(v).strip()[:60]
                elif k == "colour":
                    if not COLOUR_RE.match(v):
                        raise ValueError("Colour must look like #1f3a5f")
                elif k in ("show_names", "title_card", "rules_card", "codes", "show_years"):
                    v = bool(v)
                elif k == "seed":
                    v = int(v)
                else:
                    raise ValueError(f"Unknown option: {k}")
                o[k] = v
            self.decks.save(d)
            return self.deck_view(deck_id)

    def set_deck_people(self, deck_id, people):
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            d["people"] = list(dict.fromkeys(_people_list(people)))
            self.decks.save(d)
            return self.deck_view(deck_id)

    def set_deck_rules(self, deck_id, rank=None, suit=None):
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            if d["kind"] != "playing":
                raise ValueError("Only playing-card decks have rank and suit rules")
            if rank is not None:
                bad = [r for r in rank if r not in D.RANKS]
                if bad:
                    raise ValueError(f"Unknown rank: {', '.join(bad)}")
                d["rules"]["rank"] = {r: _people_list(v) for r, v in rank.items() if v}
            if suit is not None:
                bad = [s for s in suit if s not in D.SUITS]
                if bad:
                    raise ValueError(f"Unknown suit: {', '.join(bad)}")
                d["rules"]["suit"] = {s: _people_list(v) for s, v in suit.items() if v}
            self.decks.save(d)
            return self.deck_view(deck_id)

    def set_deck_card(self, deck_id, cid, values):
        """Pick the person and/or photo for one card, pin it, or frame its photo.

        cid "BACK" with an asset sets the photo back."""
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            if cid == "BACK":
                aid = values.get("asset")
                d["options"]["back_photo"] = _check_uuid(aid, "photo id") if aid else None
                if aid:
                    d["options"]["back_style"] = "photo"
                self.decks.save(d)
                return self.deck_view(deck_id)
        if self.decks.load(deck_id)["kind"] == "trumps":
            return self.set_trumps_card(deck_id, cid, values)
        if self.decks.load(deck_id)["kind"] == "pairs":
            return self.set_pairs_card(deck_id, cid, values)
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            D.parse(cid)
            c = d["cards"].setdefault(cid, {})
            if "person" in values:
                pid = values["person"]
                if pid:
                    self._choose_person(d, cid, _check_uuid(pid), pick_photo="asset" not in values)
                else:
                    c.update(chosen=False)
            if values.get("asset"):
                c["asset"] = _check_uuid(values["asset"], "photo id")
                c["pinned"] = True
            if values.get("pinned") is not None:
                c["pinned"] = bool(values["pinned"])
            if values.get("crop") is not None:
                cr = values["crop"]
                c["crop"] = {"x": min(100.0, max(0.0, float(cr.get("x", 50)))),
                             "y": min(100.0, max(0.0, float(cr.get("y", 35)))),
                             "zoom": min(3.0, max(1.0, float(cr.get("zoom", 1))))}
                c["pinned"] = True  # a framed photo stays through regenerating
            self.decks.save(d)
            return self.deck_view(deck_id)

    def cycle_deck_card(self, deck_id, cid):
        """Next photo of the card's person that no other card uses; pins the card."""
        if self.decks.load(deck_id)["kind"] == "trumps":
            return self.cycle_trumps_card(deck_id, cid)
        if self.decks.load(deck_id)["kind"] == "pairs":
            return self.cycle_pairs_card(deck_id, cid)
        D.parse(cid)
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            c = d["cards"].get(cid) or {}
            pid = c.get("person")
            if not pid:
                raise ValueError("This card has nobody on it yet. Make the deck first")
            pool = self._person_pool(self.api(), pid, random.Random(d["options"]["seed"]))
            if not pool:
                raise ValueError("No photos of this person in your photo library")
            used = {x.get("asset") for k, x in d["cards"].items() if k != cid}
            start = pool.index(c["asset"]) + 1 if c.get("asset") in pool else 0
            ring = pool[start:] + pool[:start]
            c["asset"] = next((a for a in ring if a not in used and a != c.get("asset")), ring[0])
            c["pinned"] = True
            c.pop("crop", None)
            self.decks.save(d)
            return self.deck_view(deck_id)

    def deck_candidates(self, deck_id, cid, person_id=None, limit=60):
        """Photos of a person to choose from for one card (or the back), favourites first."""
        d = self.decks.load(deck_id)
        if d["kind"] == "trumps":
            return self.trumps_candidates(d, cid, person_id, limit)
        if d["kind"] == "pairs" and cid != "BACK":
            return self.pairs_candidates(d, cid, limit)
        if cid != "BACK" and d["kind"] == "playing":
            D.parse(cid)
        c = d.get("cards", {}).get(cid, {})
        pid = _check_uuid(person_id) if person_id else c.get("person")
        if not pid:
            pid = next(iter(d["people"]), None)
        if not pid:
            return {"person_id": None, "candidates": []}
        api = self.api()
        favs = api.search(size=limit, personIds=[pid], isFavorite=True)
        seen = {a["id"] for a in favs}
        items = favs + [a for a in api.search(size=limit, personIds=[pid]) if a["id"] not in seen]
        used = {x["asset"]: k for k, x in d.get("cards", {}).items() if x.get("asset") and k != cid}
        return {"person_id": pid, "candidates": [
            {"id": a["id"], "thumb_url": f"/img/thumb/{a['id']}",
             "favourite": bool(a.get("isFavorite")),
             "current": a["id"] == (d["options"].get("back_photo") if cid == "BACK"
                                    else c.get("asset")),
             "used_on": D.card_name(used[a["id"]]) if a["id"] in used else None}
            for a in items[:limit]]}

    def _choose_person(self, d, cid, pid, pick_photo=True):
        """Put a person on one card; pick a photo of them not already on another card."""
        c = d["cards"].setdefault(cid, {})
        c.update(person=pid, chosen=True, pinned=False)
        c.pop("crop", None)
        if pid not in d["snapshot"] or pick_photo:
            api = self.api()
            if pid not in d["snapshot"]:
                p = next((p for p in api.people() if p["id"] == pid), None)
                if not p or not (p.get("name") or "").strip():
                    raise KeyError("No such person in your photo library")
                d["snapshot"][pid] = {"name": p["name"].strip(), "updated": p.get("updatedAt")}
            if pick_photo:
                pool = self._person_pool(api, pid, random.Random(d["options"]["seed"]))
                used = {x.get("asset") for k, x in d["cards"].items() if k != cid}
                c["asset"] = next((a for a in pool if a not in used), pool[0] if pool else None)

    def delete_deck(self, deck_id):
        with self._deck_locked(deck_id):
            self.decks.delete(deck_id)
            self.drop_deck_ai(deck_id)

    # -------------------------------------------------------------- generate
    def start_deck_generate(self, deck_id, fresh=False):
        self.decks.load(deck_id)  # 404 before queueing
        gen = {"trumps": self._trumps_generate, "pairs": self._pairs_generate}.get(
            self.decks.load(deck_id)["kind"], self._deck_generate)
        return self.jobs.submit("deck", f"deck:{deck_id}", lambda job: gen(job, deck_id, fresh))

    def _person_pool(self, api, pid, rng):
        """A person's photos, best first: favourites, then the rest; solo photos first in each."""
        def solo_first(items):
            items = list(items)
            rng.shuffle(items)
            return sorted(items, key=lambda a: len(a.get("people") or []) > 1)
        favs = api.search(size=POOL_SIZE, personIds=[pid], isFavorite=True, withPeople=True)
        rest = api.search(size=POOL_SIZE, personIds=[pid], withPeople=True)
        seen = {a["id"] for a in favs}
        return [a["id"] for a in solo_first(favs) + solo_first(a for a in rest
                                                               if a["id"] not in seen)]

    def _deck_generate(self, job, deck_id, fresh):
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            api = self.api()
            o = d["options"]
            if fresh:
                o["seed"] = random.randrange(1 << 30)
                for c in d["cards"].values():
                    if not c.get("chosen"):
                        c["pinned"] = False
            job.update("Reading people…")
            known = {p["id"]: p for p in api.people() if (p.get("name") or "").strip()}
            wanted = [p for p in d["people"] if p in known]
            rules = d["rules"]
            chosen = {cid: c["person"] for cid, c in d["cards"].items()
                      if c.get("chosen") and c.get("person") in known}
            rank_rules = {r: [p for p in v if p in known] for r, v in rules["rank"].items()}
            suit_rules = {s: [p for p in v if p in known] for s, v in rules["suit"].items()}
            if not (wanted or chosen or any(rank_rules.values()) or any(suit_rules.values())):
                raise ValueError("Choose some people for the deck first")
            assignment = D.assign_people(o["face_style"], wanted, rank_rules, suit_rules,
                                         chosen, seed=o["seed"])
            people = sorted({p for p in assignment.values() if p})
            rng = random.Random(o["seed"])
            pools = {}
            for i, pid in enumerate(people, 1):
                job.update(f"Finding photos of {known[pid]['name']}… {i}/{len(people)}",
                           i, len(people))
                pools[pid] = self._person_pool(api, pid, rng)
            keep = {cid: c["asset"] for cid, c in d["cards"].items()
                    if c.get("pinned") and c.get("asset") and assignment.get(cid) == c.get("person")}
            photos = D.assign_photos(assignment, pools, keep)
            cards = {}
            for cid, pid in assignment.items():
                old = d["cards"].get(cid, {})
                cards[cid] = {"person": pid, "asset": photos.get(cid),
                              "chosen": bool(old.get("chosen")) and old.get("person") == pid,
                              "pinned": cid in keep,
                              **({"crop": old["crop"]} if cid in keep and old.get("crop") else {})}
            d["cards"] = cards
            d["snapshot"] = {pid: {"name": known[pid]["name"].strip(),
                                   "updated": known[pid].get("updatedAt")} for pid in people}
            d["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            self.decks.save(d)
            missing = sorted(known[p]["name"] for p in people if not pools.get(p))
            return {"deck": deck_id, "cards": len(cards), "no_photos": missing}

    # -------------------------------------------------------------- render
    def _deck_photo(self, d, aid, crop, embed, cid=None):
        """The photo to draw on a card: its chosen AI version if it has one, else the photo."""
        if not aid:
            return None
        vid = self.chosen_card_variant(d, cid, aid) if cid else None
        if vid:
            src = self.deck_variant_src(d, vid, embed, PRINT_PHOTO_PX)
            if src:
                return (src, crop)
        if embed:
            blob = self._cached_or_fetch(f"print{PRINT_PHOTO_PX}", ImageCache.key(aid),
                                         self._print_fetch(aid))
            src = data_uri(blob) if blob else None
        else:
            src = f"/img/preview/{aid}"
        return (src, crop) if src else None

    def _print_fetch(self, aid):
        api = self._api_or_none()
        if api is None:
            return None
        return lambda: fetch_print_photo(api, aid, PRINT_PHOTO_PX)

    def _deck_cards(self, d, embed=False, bleed=0.0):
        """(faces [html], back html) in deck order."""
        o = d["options"]
        size = card_size(o["size"])
        names = {pid: p["name"] for pid, p in d["snapshot"].items()}
        faces = []
        for cid in D.card_ids():
            c = d["cards"].get(cid, {})
            photo = self._deck_photo(d, c.get("asset"), c.get("crop"), embed, cid) \
                if D.has_photo(cid, o["face_style"]) else None
            name = names.get(c.get("person")) if o.get("show_names") else None
            faces.append(render_face(cid, size, o["face_style"], photo, name, bleed))
        back_style, back_photo = self._deck_back(d, embed)
        back = render_back(size, back_style, o.get("back_colour"),
                           o.get("back_title", ""), back_photo, bleed)
        return faces, back

    def deck_card_html(self, deck_id, cid):
        """One card (or "BACK") as a small HTML page, for previews in the web UI."""
        d = self.decks.load(deck_id)
        if d["kind"] == "trumps":
            return self.trumps_card_html(d, cid)
        if d["kind"] == "pairs":
            return self.pairs_card_html(d, cid)
        size = card_size(d["options"]["size"])
        faces, back = self._deck_cards(d)
        if cid == "BACK":
            html = back
        else:
            D.parse(cid)
            html = faces[D.card_ids().index(cid)]
        css = card_css(size) + (f"html,body{{margin:0;background:transparent}}"
                                f".card{{border-radius:{size.radius}mm}}")
        return ("<!doctype html><html><head><meta charset='utf-8'>"
                f"<style>{self.preview_font_css or ''}{css}</style></head><body>{html}</body></html>")

    # -------------------------------------------------------------- export
    def start_deck_export(self, deck_id, layout="home", paper="a4", mode="duplex",
                          offset=(0.0, 0.0), test_page=True):
        d = self.decks.load(deck_id)
        if not d.get("generated_at"):
            raise ValueError("Make the deck first")
        if layout not in ("home", "printer", "leaflet", "images", "csv"):
            raise ValueError("Layout must be home, printer, images, leaflet or csv")
        if layout in ("leaflet", "csv") and d["kind"] != "trumps":
            raise ValueError("Only Trump Cards decks have a rules leaflet and stats")
        if layout == "home":
            if paper not in PAPERS:
                raise ValueError("Paper must be a4 or letter")
            if mode not in MODES:
                raise ValueError(f"Mode must be one of: {', '.join(MODES)}")
        return self.jobs.submit("deck-export", f"deck:{deck_id}", lambda job: self._deck_export(
            job, deck_id, layout, paper, mode, offset, test_page))

    def _deck_export(self, job, deck_id, layout, paper, mode, offset, test_page):
        with self._deck_locked(deck_id):
            d = self.decks.load(deck_id)
            size = card_size(d["options"]["size"])
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            if layout == "images":
                return self._deck_image_pack(job, d, size, stamp)
            if layout == "csv":
                path = os.path.join(self.paths.output, f"cards-{deck_id}-stats-{stamp}.csv")
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    f.write(self.trumps_csv(d))
                return {"files": [os.path.basename(path)]}
            bleed = PRINTER_BLEED_MM if layout == "printer" else 0.0
            if layout != "leaflet":
                job.update("Getting print-quality photos…")
            if layout == "leaflet":
                doc, kind = self.trumps_leaflet_html(d), "leaflet-a4"
            elif d["kind"] == "trumps":
                faces, back = self._trumps_faces(d, embed=True, bleed=bleed)
                css = card_css(size) + trump_css(size, d["options"].get("colour") or "#1f3a5f")
            elif d["kind"] == "pairs":
                faces, back = self._pairs_faces(d, embed=True, bleed=bleed)
                css = self.pairs_css(d)
            else:
                faces, back = self._deck_cards(d, embed=True, bleed=bleed)
                css = card_css(size)
            if layout == "leaflet":
                pass  # doc and kind set above
            elif layout == "printer":
                cards = [x for f in faces for x in (f, back)]  # front 1, back 1, front 2…
                doc = printer_html(cards, size, bleed, css, self.font_css, d["name"])
                kind = f"printer-{size.key}"
            else:
                doc = home_print_html(faces, back, size, paper, mode, offset, test_page, css,
                                      self.font_css, d["name"])
                kind = f"home-{paper}-{mode}"
            path = os.path.join(self.paths.output, f"cards-{deck_id}-{kind}-{stamp}.pdf")
            job.update("Printing the PDF with Chromium…", 0, 0)
            with tempfile.TemporaryDirectory() as work:
                html_path = os.path.join(work, "deck.html")
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(doc)
                errors = []
                if not to_pdf(html_path, path, log=errors.append):
                    raise RuntimeError("PDF export failed. " + " ".join(errors).strip())
            return {"files": [os.path.basename(path)]}

    def _deck_image_pack(self, job, d, size, stamp):
        """ZIP of one 300 DPI PNG per card face plus the back, for online card printers."""
        from ..cards import imagepack
        job.update("Getting print-quality photos…")
        bleed = imagepack.IMAGE_BLEED_MM
        if d["kind"] == "trumps":
            faces, back = self._trumps_faces(d, embed=True, bleed=bleed)
            labels = self.trumps_face_labels(d)
            css = card_css(size) + trump_css(size, d["options"].get("colour") or "#1f3a5f")
        elif d["kind"] == "pairs":
            faces, back = self._pairs_faces(d, embed=True, bleed=bleed)
            labels = self.pairs_face_labels(d)
            css = self.pairs_css(d)
        else:
            faces, back = self._deck_cards(d, embed=True, bleed=bleed)
            labels = [(cid, D.card_name(cid)) for cid in D.card_ids()]
            css = card_css(size)
        entries, rows = [], []
        for i, ((tag, what), html) in enumerate(zip(labels, faces), 1):
            name = f"{i:02d}-{re.sub(r'[^A-Za-z0-9]+', '-', tag).strip('-')}-front.png"
            entries.append((name, html))
            rows.append((name, what))
        entries.append(("back.png", back))
        rows.append(("back.png", "the back of every card"))
        path = os.path.join(self.paths.output, f"cards-{d['id']}-images-{size.key}-{stamp}.zip")
        readme = imagepack.readme_text(d["name"], size, rows, bleed)

        def progress(i, n):
            job.update(f"Drawing card images… {i}/{n}", i, n)
        imagepack.build(entries, size, path, css, self.font_css or "", readme, bleed,
                        progress=progress)
        return {"files": [os.path.basename(path)]}

    def deck_exports(self, deck_id=None):
        try:
            names = os.listdir(self.paths.output)
        except FileNotFoundError:
            return []
        out = []
        for n in sorted(names, key=lambda n: n[-19:-4], reverse=True):
            m = DECK_EXPORT_RE.match(n)
            if m and (deck_id is None or m.group(1) == deck_id):
                out.append({"name": n, "deck": m.group(1), "kind": m.group(2),
                            "size": os.path.getsize(os.path.join(self.paths.output, n)),
                            "url": f"/exports/{n}"})
        return out

"""Family Trumps decks: cards for people, balanced stats, previews and exports.

Stored in the same /config/decks/<id>.json files as playing-card decks, with kind
"trumps":

    {"id", "kind": "trumps", "name", "created",
     "options": {"size": "trump", "colour", "back_style", "back_colour", "back_title",
                 "back_photo", "seed", "title_card", "rules_card", "codes"},
     "people": [person ids that get a card],
     "categories": [category dicts, see cards.trumps.Category],
     "tcards": [{"id", "person", "title", "fact", "asset", "pinned", "crop",
                 "stats": {key: value}, "locked": [keys], "good_at": [keys], "super"}],
     "kryptonite": card id or null (the one card that beats the Super Trump),
     "snapshot": {person id: {"name", "updated", "born"}},
     "real": {person id: {"age", "photos", "birthday"}}, "real_as_of",
     "generated_at"}
"""

from __future__ import annotations

import datetime as dt
import random
import uuid

from ..cards import trumps as T
from ..cards.render import card_css, render_back
from ..cards.sizes import card_size
from ..cards.trumps_render import (render_rules_card, render_title_card, render_trump,
                                   rules_leaflet_html, trump_css)
from ..dates import birthday_in, parse_birth

TID_LEN = 8


def default_trumps(deck_id, name):
    return {
        "id": deck_id, "kind": "trumps", "name": name,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "options": {"size": "trump", "colour": "#1f3a5f", "back_style": "pattern",
                    "back_colour": "#1f3a5f", "back_title": name, "back_photo": None,
                    "seed": random.randrange(1 << 30), "title_card": True, "rules_card": True,
                    "codes": True},
        "people": [],
        "categories": [T.CATEGORIES[k].to_dict() for k in T.DEFAULT_CATEGORIES],
        "tcards": [], "kryptonite": None, "snapshot": {}, "real": {}, "real_as_of": None,
        "generated_at": None,
    }


def _tid():
    return uuid.uuid4().hex[:TID_LEN]


def check_tid(d, tid):
    for c in d["tcards"]:
        if c["id"] == tid:
            return c
    raise KeyError("No such card in this deck")


def real_values(person, today, photos=None):
    """Real-data stats for one person: age (years), photo count, days to next birthday."""
    born = parse_birth(person.get("birthDate"))
    out = {"photos": photos}
    if born:
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        nxt = birthday_in(today.year, born)
        if nxt < today:
            nxt = birthday_in(today.year + 1, born)
        out.update(age=age, birthday=(nxt - today).days)
    else:
        out.update(age=None, birthday=None)
    return out


class TrumpsMixin:
    """Trumps methods for Service. Shares DeckStore, locks, photo pools with DeckMixin."""

    # -------------------------------------------------------------- view
    def _cats(self, d):
        return [T.category_from(c) for c in d["categories"]]

    def trumps_view(self, d):
        cats = self._cats(d)
        n = len(d["tcards"])
        names = {pid: p["name"] for pid, p in d["snapshot"].items()}
        G = self._goodness(d, cats)
        G = [[0.5 if g is None else g for g in row] for row in G]  # unknown counts as middling
        strength = T.strengths(G) if n >= 2 and d.get("generated_at") else [None] * n
        cards = []
        for i, c in enumerate(d["tcards"]):
            cards.append({
                "id": c["id"], "code": T.code(i), "person": c.get("person"),
                "person_name": names.get(c.get("person")), "title": c.get("title", ""),
                "fact": c.get("fact", ""), "asset": c.get("asset"), "pinned": bool(c.get("pinned")),
                "crop": c.get("crop"), "stats": c.get("stats", {}), "locked": c.get("locked", []),
                "good_at": c.get("good_at", []), "super": bool(c.get("super")),
                "strength": strength[i], "preview_url": f"/decks/{d['id']}/card/{c['id']}",
                "shown": {k.key: T.fmt(c.get("stats", {}).get(k.key), k, n) for k in cats}})
        return {**{k: d[k] for k in ("id", "kind", "name", "created", "options", "people",
                                     "kryptonite", "generated_at", "real_as_of")},
                "categories": [c.to_dict() for c in cats], "cards": cards,
                "back_url": f"/decks/{d['id']}/card/BACK",
                "title_url": f"/decks/{d['id']}/card/TITLE",
                "rules_url": f"/decks/{d['id']}/card/RULES",
                "packs": {k: {"label": label, "categories": [c.to_dict() for c in cs]}
                          for k, (label, cs) in T.PACKS.items()},
                "limits": {"cards": [T.MIN_CARDS, T.MAX_CARDS], "categories": [T.MIN_CATS, T.MAX_CATS]},
                "exports": self.deck_exports(d["id"]), "job": self._deck_job(d["id"]),
                "ai": self.deck_ai_view(d)}

    def _goodness(self, d, cats):
        """Current goodness matrix from the stored values (None where a value is missing)."""
        G = []
        for c in d["tcards"]:
            row = []
            for k in cats:
                v = c.get("stats", {}).get(k.key)
                if v is None:
                    row.append(None)
                elif k.real:
                    lo, hi = self._real_range(d, k)
                    row.append(T.goodness(v, k, lo, hi))
                else:
                    row.append(T.goodness(v, k))
            G.append(row)
        return G

    def _real_range(self, d, k):
        vals = [c.get("stats", {}).get(k.key) for c in d["tcards"]]
        vals = [v for v in vals if v is not None]
        return (min(vals), max(vals)) if vals else (k.lo, k.hi)

    # -------------------------------------------------------------- balance
    def _balance(self, d, seed):
        """(Re)work out every stat that isn't locked, real data or the Super Trump."""
        cats = self._cats(d)
        cards = d["tcards"]
        n = len(cards)
        if not n:
            return
        today = dt.date.today()
        # Real data first: it is fixed, so the balancer works round it.
        for c in cards:
            st = c.setdefault("stats", {})
            r = d["real"].get(c.get("person")) or {}
            for k in cats:
                if k.real:
                    st[k.key] = r.get(k.real)
        idx = [i for i, c in enumerate(cards) if not c.get("super")]
        sub = [cards[i] for i in idx]
        fixed, nudges = {}, []
        real_ranges = {k.key: self._real_range({"tcards": sub}, k) for k in cats if k.real}
        for row, c in enumerate(sub):
            for col, k in enumerate(cats):
                v = c["stats"].get(k.key)
                if k.real and v is not None:
                    fixed[(row, col)] = T.goodness(v, k, *real_ranges[k.key])
                elif k.key in c.get("locked", []) and v is not None:
                    fixed[(row, col)] = T.goodness(v, k)
                if k.key in c.get("good_at", []):
                    nudges.append((row, col))
        if len(sub) >= 2:
            G = T.balance(len(sub), len(cats), fixed, nudges, seed=seed)
            rng = random.Random(seed)
            for row, c in enumerate(sub):
                for col, k in enumerate(cats):
                    if (row, col) in fixed or k.real:  # real data is never made up
                        continue
                    c["stats"][k.key] = T.value_from(G[row][col], k, n, rng.uniform(-.5, .5))
        for c in cards:
            if c.get("super"):  # the best value in every category
                for k in cats:
                    if k.real:
                        continue
                    c["stats"][k.key] = T.value_from(1.0, k, n)
            c["stats"] = {k.key: c["stats"].get(k.key) for k in cats}
        d["real_as_of"] = today.isoformat()

    def rebalance_trumps(self, deck_id, fresh=True):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            if fresh:
                d["options"]["seed"] = random.randrange(1 << 30)
            self._balance(d, d["options"]["seed"])
            self.decks.save(d)
            return self.trumps_view(d)

    def _trumps(self, deck_id):
        d = self.decks.load(deck_id)
        if d.get("kind") != "trumps":
            raise ValueError("That deck isn't a Family Trumps deck")
        return d

    # -------------------------------------------------------------- generate
    def _trumps_generate(self, job, deck_id, fresh):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            api = self.api()
            o = d["options"]
            if fresh:
                o["seed"] = random.randrange(1 << 30)
                for c in d["tcards"]:
                    c["pinned"] = False
                    c.pop("crop", None)
            job.update("Reading people from Immich…")
            known = {p["id"]: p for p in api.people() if (p.get("name") or "").strip()}
            wanted = [p for p in d["people"] if p in known]
            if not wanted:
                raise ValueError("Choose some people for the deck first")
            # One card per ticked person; drop cards of people no longer ticked.
            cards = [c for c in d["tcards"] if c.get("person") in wanted]
            have = {c["person"] for c in cards}
            for pid in wanted:
                if pid not in have:
                    cards.append(self._new_card(known[pid], cards))
            # Small families: more cards per person until the deck has the minimum.
            i = 0
            while len(cards) < T.MIN_CARDS:
                cards.append(self._new_card(known[wanted[i % len(wanted)]], cards))
                i += 1
            if len(cards) > T.MAX_CARDS:
                raise ValueError(f"A deck can have at most {T.MAX_CARDS} cards")
            d["tcards"] = cards
            people = sorted({c["person"] for c in cards})
            rng = random.Random(o["seed"])
            needs_photos = any(k.real == "photos" for k in self._cats(d))
            today = dt.date.today()
            d["real"] = {}
            for n, pid in enumerate(people, 1):
                job.update(f"Finding photos of {known[pid]['name'].strip()}… {n}/{len(people)}",
                           n, len(people))
                pool = self._person_pool(api, pid, rng)
                mine = [c for c in cards if c["person"] == pid]
                used = {c["asset"] for c in mine if c.get("pinned") and c.get("asset")}
                free = [a for a in pool if a not in used]
                for c in mine:
                    if c.get("pinned") and c.get("asset"):
                        continue
                    c["asset"] = free.pop(0) if free else (pool[0] if pool else None)
                    c.pop("crop", None)
                count = api.count(personIds=[pid]) if needs_photos else None
                d["real"][pid] = real_values(known[pid], today, count)
            d["snapshot"] = {pid: {"name": known[pid]["name"].strip(),
                                   "updated": known[pid].get("updatedAt"),
                                   "born": known[pid].get("birthDate")} for pid in people}
            job.update("Balancing the stats…", 0, 0)
            self._balance(d, o["seed"])
            d["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            self.decks.save(d)
            return {"deck": deck_id, "cards": len(cards),
                    "no_photos": sorted(known[c["person"]]["name"] for c in cards if not c.get("asset"))}

    @staticmethod
    def _new_card(person, cards):
        first = person["name"].strip()
        n = sum(1 for c in cards if c.get("person") == person["id"])
        return {"id": _tid(), "person": person["id"], "title": first if not n else f"{first} ({n + 1})",
                "fact": "", "asset": None, "pinned": False, "stats": {}, "locked": [],
                "good_at": [], "super": False}

    # -------------------------------------------------------------- edit
    def set_trumps_categories(self, deck_id, categories):
        cats = T.check_categories(categories)
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            old = {c["key"]: c for c in d["categories"]}
            d["categories"] = [c.to_dict() for c in cats]
            keys = {c.key for c in cats}
            changed = {c.key for c in cats if c.key not in old or any(
                old[c.key].get(f) != getattr(c, f) for f in ("higher", "lo", "hi", "real"))}
            for c in d["tcards"]:
                c["locked"] = [k for k in c.get("locked", []) if k in keys and k not in changed]
                c["good_at"] = [k for k in c.get("good_at", []) if k in keys]
                c["stats"] = {k: v for k, v in c.get("stats", {}).items()
                              if k in keys and k not in changed}
            if d["tcards"] and (changed or len(keys) != len(old)):
                if any(k.real for k in cats) and d.get("generated_at"):
                    self._refresh_real(d, cats)
                self._balance(d, d["options"]["seed"])
            self.decks.save(d)
            return self.trumps_view(d)

    def _refresh_real(self, d, cats):
        """Fill in real data for people (after a real-data category is added)."""
        api = self.api()
        known = {p["id"]: p for p in api.people()}
        today = dt.date.today()
        need_count = any(k.real == "photos" for k in cats)
        for pid in {c["person"] for c in d["tcards"] if c.get("person")}:
            have = d["real"].get(pid) or {}
            if pid in known and (not have or (need_count and have.get("photos") is None)):
                d["real"][pid] = real_values(known[pid], today,
                                             api.count(personIds=[pid]) if need_count else None)

    def set_trumps_card(self, deck_id, tid, values):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            c = check_tid(d, tid)
            cats = {k.key: k for k in self._cats(d)}
            rebalance = False
            if "title" in values and values["title"] is not None:
                c["title"] = str(values["title"]).strip()[:40]
            if "fact" in values and values["fact"] is not None:
                c["fact"] = str(values["fact"]).strip()[:90]
            if values.get("person"):
                pid = self._check_person(values["person"])
                if pid != c.get("person"):
                    self._snapshot_person(d, pid)
                    c["person"] = pid
                    if pid not in d["people"]:
                        d["people"].append(pid)
                    if not values.get("asset"):
                        self._pick_trump_photo(d, c)
                    rebalance = any(k.real for k in cats.values())
            if values.get("asset"):
                from .decks import _check_uuid
                c["asset"] = _check_uuid(values["asset"], "photo id")
                c["pinned"] = True
                c.pop("crop", None)
            if values.get("pinned") is not None:
                c["pinned"] = bool(values["pinned"])
            if values.get("crop") is not None:
                cr = values["crop"]
                c["crop"] = {"x": min(100.0, max(0.0, float(cr.get("x", 50)))),
                             "y": min(100.0, max(0.0, float(cr.get("y", 35)))),
                             "zoom": min(3.0, max(1.0, float(cr.get("zoom", 1))))}
                c["pinned"] = True
            for key, v in (values.get("stats") or {}).items():
                k = cats.get(key)
                if not k or k.real:
                    raise ValueError("That category can't be set by hand")
                if v is None:
                    c["locked"] = [x for x in c.get("locked", []) if x != key]
                    rebalance = True
                    continue
                v = float(v)
                if not k.lo <= v <= k.hi:
                    raise ValueError(f"{k.name} must be between {T.fmt(k.lo, k)} and {T.fmt(k.hi, k)}")
                c.setdefault("stats", {})[key] = int(v) if v == int(v) else round(v, 1)
                if key not in c.setdefault("locked", []):
                    c["locked"].append(key)
            if values.get("good_at") is not None:
                good = [k for k in values["good_at"] if k in cats and not cats[k].real]
                if len(good) > 2:
                    raise ValueError("Choose at most two categories a card is good at")
                c["good_at"] = good
                rebalance = True
            if values.get("super") is not None:
                if values["super"]:
                    for other in d["tcards"]:
                        other["super"] = False
                c["super"] = bool(values["super"])
                if not c["super"] and d.get("kryptonite") == tid:
                    d["kryptonite"] = None
                rebalance = True
            if rebalance and d.get("generated_at"):
                self._balance(d, d["options"]["seed"])
            self.decks.save(d)
            return self.trumps_view(d)

    def set_kryptonite(self, deck_id, tid):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            if tid:
                c = check_tid(d, tid)
                if c.get("super"):
                    raise ValueError("The Super Trump can't be its own Kryptonite")
            d["kryptonite"] = tid or None
            self.decks.save(d)
            return self.trumps_view(d)

    def add_trumps_card(self, deck_id, person_id):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            if len(d["tcards"]) >= T.MAX_CARDS:
                raise ValueError(f"A deck can have at most {T.MAX_CARDS} cards")
            pid = self._check_person(person_id)
            p = self._snapshot_person(d, pid)
            if pid not in d["people"]:
                d["people"].append(pid)
            c = self._new_card({"id": pid, "name": p["name"]}, d["tcards"])
            d["tcards"].append(c)
            if d.get("generated_at"):
                self._pick_trump_photo(d, c)
                if any(k.real for k in self._cats(d)):
                    self._refresh_real(d, self._cats(d))
                self._balance(d, d["options"]["seed"])
            self.decks.save(d)
            return self.trumps_view(d)

    def delete_trumps_card(self, deck_id, tid):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            c = check_tid(d, tid)
            if len(d["tcards"]) <= T.MIN_CARDS and d.get("generated_at"):
                raise ValueError(f"A deck needs at least {T.MIN_CARDS} cards")
            d["tcards"].remove(c)
            self.drop_card_ai(d, tid)
            if d.get("kryptonite") == tid:
                d["kryptonite"] = None
            pid = c.get("person")
            if pid and not any(x.get("person") == pid for x in d["tcards"]):
                d["people"] = [p for p in d["people"] if p != pid]
            if d.get("generated_at"):
                self._balance(d, d["options"]["seed"])
            self.decks.save(d)
            return self.trumps_view(d)

    def move_trumps_card(self, deck_id, tid, to):
        """Change a card's place (and so its code)."""
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            c = check_tid(d, tid)
            d["tcards"].remove(c)
            d["tcards"].insert(max(0, min(int(to), len(d["tcards"]))), c)
            self.decks.save(d)
            return self.trumps_view(d)

    def _check_person(self, pid):
        from .decks import _check_uuid
        return _check_uuid(pid)

    def _snapshot_person(self, d, pid):
        if pid not in d["snapshot"]:
            p = next((p for p in self.api().people() if p["id"] == pid), None)
            if not p or not (p.get("name") or "").strip():
                raise KeyError("No such person in Immich")
            d["snapshot"][pid] = {"name": p["name"].strip(), "updated": p.get("updatedAt"),
                                  "born": p.get("birthDate")}
        return d["snapshot"][pid]

    def _pick_trump_photo(self, d, c):
        pool = self._person_pool(self.api(), c["person"], random.Random(d["options"]["seed"]))
        used = {x.get("asset") for x in d["tcards"] if x is not c}
        c["asset"] = next((a for a in pool if a not in used), pool[0] if pool else None)
        c["pinned"] = False
        c.pop("crop", None)

    def cycle_trumps_card(self, deck_id, tid):
        with self._deck_locked(deck_id):
            d = self._trumps(deck_id)
            c = check_tid(d, tid)
            pool = self._person_pool(self.api(), c["person"], random.Random(d["options"]["seed"]))
            if not pool:
                raise ValueError("No photos of this person in Immich")
            used = {x.get("asset") for x in d["tcards"] if x is not c}
            start = pool.index(c["asset"]) + 1 if c.get("asset") in pool else 0
            ring = pool[start:] + pool[:start]
            c["asset"] = next((a for a in ring if a not in used and a != c.get("asset")), ring[0])
            c["pinned"] = True
            c.pop("crop", None)
            self.decks.save(d)
            return self.trumps_view(d)

    def trumps_candidates(self, d, tid, person_id=None, limit=60):
        c = None if tid == "BACK" else check_tid(d, tid)
        pid = self._check_person(person_id) if person_id else (c or {}).get("person") \
            or next(iter(d["people"]), None)
        if not pid:
            return {"person_id": None, "candidates": []}
        api = self.api()
        favs = api.search(size=limit, personIds=[pid], isFavorite=True)
        seen = {a["id"] for a in favs}
        items = favs + [a for a in api.search(size=limit, personIds=[pid]) if a["id"] not in seen]
        used = {x["asset"]: x.get("title") or "another card" for x in d["tcards"]
                if x.get("asset") and x is not c}
        current = d["options"].get("back_photo") if c is None else c.get("asset")
        return {"person_id": pid, "candidates": [
            {"id": a["id"], "thumb_url": f"/img/thumb/{a['id']}", "favourite": bool(a.get("isFavorite")),
             "current": a["id"] == current, "used_on": used.get(a["id"])} for a in items[:limit]]}

    # -------------------------------------------------------------- render
    def _trumps_faces(self, d, embed=False, bleed=0.0):
        """(faces [html], back html): title card, cards, rules card in deck order."""
        o = d["options"]
        size = card_size("trump")
        cats = self._cats(d)
        n = len(d["tcards"])
        colour = o.get("colour") or "#1f3a5f"
        names = {c["id"]: c.get("title") for c in d["tcards"]}
        faces = []
        if o.get("title_card", True):
            thumbs = []
            for pid in list(dict.fromkeys(c["person"] for c in d["tcards"] if c.get("person")))[:8]:
                thumbs.append(self._face_src(pid, embed))
            faces.append(render_title_card(d["name"], cats, size, [t for t in thumbs if t],
                                           colour, bleed, n))
        for i, c in enumerate(d["tcards"]):
            faces.append(self._trump_html(d, c, i, cats, size, colour, embed, bleed, names))
        if o.get("rules_card", True):
            faces.append(render_rules_card(size, colour, bleed))
        back_photo = self._deck_photo(d, o.get("back_photo"), None, embed, "BACK") \
            if o.get("back_style") == "photo" else None
        back = render_back(size, o.get("back_style", "pattern"), o.get("back_colour"),
                           o.get("back_title", ""), back_photo, bleed)
        return faces, back

    def _trump_html(self, d, c, i, cats, size, colour, embed, bleed, names):
        card = dict(c)
        if c.get("super") and d.get("kryptonite") in names:
            card["fact"] = f"Beaten only by {names[d['kryptonite']]}. " + (c.get("fact") or "")
        photo = self._deck_photo(d, c.get("asset"), c.get("crop"), embed, c["id"])
        return render_trump(card, cats, size, photo, colour, bleed, len(d["tcards"]),
                            T.code(i) if d["options"].get("codes", True) else "", bool(c.get("super")))

    def _face_src(self, pid, embed):
        if not embed:
            return f"/img/face/{pid}"
        try:
            hit = self.image("face", pid, None)
        except Exception:  # a missing face thumbnail shouldn't stop an export
            return None
        from ..builder import data_uri
        return data_uri(hit)

    def trumps_card_html(self, d, cid):
        size = card_size("trump")
        o = d["options"]
        colour = o.get("colour") or "#1f3a5f"
        cats = self._cats(d)
        if cid == "BACK":
            _, html = self._trumps_faces(d)
        elif cid == "TITLE":
            thumbs = [f"/img/face/{p}" for p in dict.fromkeys(
                c["person"] for c in d["tcards"] if c.get("person"))][:8]
            html = render_title_card(d["name"], cats, size, thumbs, colour, 0, len(d["tcards"]))
        elif cid == "RULES":
            html = render_rules_card(size, colour)
        else:
            c = check_tid(d, cid)
            names = {x["id"]: x.get("title") for x in d["tcards"]}
            html = self._trump_html(d, c, d["tcards"].index(c), cats, size, colour, False, 0, names)
        css = card_css(size) + trump_css(size, colour) + \
            f"html,body{{margin:0;background:transparent}}.card{{border-radius:{size.radius}mm}}"
        return ("<!doctype html><html><head><meta charset='utf-8'>"
                f"<style>{self.preview_font_css or ''}{css}</style></head><body>{html}</body></html>")

    def trumps_face_labels(self, d):
        """(file tag, description) for each face _trumps_faces() returns, in order."""
        out = [("title", "title card")] if d["options"].get("title_card", True) else []
        for i, c in enumerate(d["tcards"]):
            out.append((f"{T.code(i)}-{c.get('title') or ''}", f"{T.code(i)} {c.get('title') or ''}"))
        if d["options"].get("rules_card", True):
            out.append(("rules", "rules card"))
        return out

    def trumps_csv(self, d):
        """Every card's stats as CSV (Ivory Graphics and others take a stats worksheet)."""
        import csv
        import io
        cats = self._cats(d)
        names = {pid: p["name"] for pid, p in d["snapshot"].items()}
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Code", "Name on card", "Person", "Fun fact"] + [
            f"{k.name} ({'highest' if k.higher else 'lowest'} wins{', ' + k.unit if k.unit else ''})"
            for k in cats] + ["Super Trump"])
        for i, c in enumerate(d["tcards"]):
            st = c.get("stats") or {}
            w.writerow([T.code(i), c.get("title", ""), names.get(c.get("person"), ""), c.get("fact", "")]
                       + ["" if st.get(k.key) is None else st[k.key] for k in cats]
                       + ["yes" if c.get("super") else ""])
        return buf.getvalue()

    def trumps_leaflet_html(self, d):
        cats = self._cats(d)
        cards = [(T.code(i), c.get("title") or "") for i, c in enumerate(d["tcards"])]
        return rules_leaflet_html(d["name"], cats, cards, d["options"].get("colour") or "#1f3a5f",
                                  self.font_css, len(d["tcards"]))

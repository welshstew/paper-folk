"""Pairs decks: matching-game cards from family photos.

Stored in /config/decks/<id>.json beside the other decks, with kind "pairs":

    {"id", "kind": "pairs", "name", "created",
     "options": {"size": "square", "pair_kind": "then-now", "pairs": null (= one per person,
                 6-30), "show_names", "show_years", "rules_card", "colour",
                 "back_style", "back_colour", "back_title", "back_photo", "seed"},
     "people": [person ids],
     "pairs": [{"id", "person", "pinned",
                "a": {"asset", "crop", "year"}, "b": {"asset", "crop", "year"} or null}],
     "snapshot": {person id: {"name", "updated"}},
     "generated_at"}

Card ids are "<pair id>-a" and "<pair id>-b" (plus "RULES" and "BACK").
"""

from __future__ import annotations

import datetime as dt
import random
import uuid

from ..cards import pairs as P
from ..cards.render import card_css, render_back
from ..cards.sizes import card_size

PID_LEN = 8
POOL = 60


def default_pairs(deck_id, name):
    return {
        "id": deck_id, "kind": "pairs", "name": name,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "options": {"size": "square", "pair_kind": "then-now", "pairs": None,
                    "show_names": False, "show_years": True, "rules_card": True,
                    "colour": "#1f3a5f", "back_style": "pattern", "back_colour": "#1f3a5f",
                    "back_title": name, "back_photo": None, "seed": random.randrange(1 << 30)},
        "people": [], "pairs": [], "snapshot": {}, "generated_at": None,
    }


def _year(asset):
    v = asset.get("localDateTime") or asset.get("fileCreatedAt") or ""
    return int(v[:4]) if v[:4].isdigit() else None


def split_cid(d, cid, name_card_ok=False):
    """'<pair id>-a' -> (pair, 'a'). Name cards have no photo to change."""
    pid, _, side = (cid or "").rpartition("-")
    if side not in ("a", "b"):
        raise KeyError("No such card in this deck")
    for p in d["pairs"]:
        if p["id"] == pid:
            if side == "b" and p.get("b") is None and not name_card_ok:
                raise KeyError("That card is a name card")
            return p, side
    raise KeyError("No such card in this deck")


class PairsMixin:
    """Pairs methods for Service. Shares DeckStore, locks and photo helpers with DeckMixin."""

    def _pairs(self, deck_id):
        d = self.decks.load(deck_id)
        if d.get("kind") != "pairs":
            raise ValueError("That deck isn't a Pairs deck")
        return d

    # -------------------------------------------------------------- view
    def pairs_view(self, d):
        names = {pid: p["name"] for pid, p in d["snapshot"].items()}
        pairs = []
        for p in d["pairs"]:
            sides = []
            for s in ("a", "b"):
                c = p.get(s)
                sides.append({"cid": f"{p['id']}-{s}", "side": s, "photo": c is not None,
                              "asset": (c or {}).get("asset"), "crop": (c or {}).get("crop"),
                              "year": (c or {}).get("year"),
                              "preview_url": f"/decks/{d['id']}/card/{p['id']}-{s}"})
            pairs.append({"id": p["id"], "person": p["person"], "person_name": names.get(p["person"]),
                          "pinned": bool(p.get("pinned")), "cards": sides})
        return {**{k: d[k] for k in ("id", "kind", "name", "created", "options", "people",
                                     "generated_at")},
                "pairs": pairs,
                # Flat list of photo cards, as the shared AI panel expects (decks and Trumps).
                "cards": [{"id": s["cid"], "asset": s["asset"], "photo": s["photo"]}
                          for p in pairs for s in p["cards"]],
                "ai": self.deck_ai_view(d),
                "kinds": {k: {"label": v[0], "about": v[1]} for k, v in P.KINDS.items()},
                "limits": [P.MIN_PAIRS, P.MAX_PAIRS],
                "back_url": f"/decks/{d['id']}/card/BACK", "rules_url": f"/decks/{d['id']}/card/RULES",
                "exports": self.deck_exports(d["id"]), "job": self._deck_job(d["id"])}

    def pairs_target(self, d):
        o = d["options"]
        n = o.get("pairs") or len(d["people"])
        return max(P.MIN_PAIRS, min(P.MAX_PAIRS, n))

    # -------------------------------------------------------------- photos
    def _pairs_pools(self, api, pid, kind, rng):
        """(pool for side a, pool for side b): lists of (asset id, year)."""
        if kind == "then-now":
            def by_date(order):
                items = api.search(size=POOL, personIds=[pid], order=order, withPeople=True)
                # Among the first few, prefer photos of the person alone.
                head = sorted(items[:8], key=lambda a: len(a.get("people") or []) > 1)
                return [(a["id"], _year(a)) for a in head + items[8:]]
            early, late = by_date("asc"), by_date("desc")
            return early, late
        pool = self._person_pool(api, pid, rng)
        pool = [(a, None) for a in pool]
        return pool, pool

    @staticmethod
    def _take(pool, used, avoid=None):
        for a, y in pool:
            if a not in used and a != avoid:
                return {"asset": a, "year": y}
        return None

    def _fill_pair(self, p, kind, pools, used):
        """Choose photos for a new pair. Returns False if there aren't enough."""
        pa, pb = pools
        a = self._take(pa, used)
        if not a:
            return False
        if kind == "name-face":
            p.update(a=a, b=None)
            return True
        b = self._take(pb, used | {a["asset"]})
        if not b:
            return False
        if kind == "then-now" and a["year"] and b["year"] and a["year"] > b["year"]:
            a, b = b, a
        p.update(a=a, b=b)
        return True

    # -------------------------------------------------------------- generate
    def _pairs_generate(self, job, deck_id, fresh):
        with self._deck_locked(deck_id):
            d = self._pairs(deck_id)
            api = self.api()
            o = d["options"]
            if fresh:
                o["seed"] = random.randrange(1 << 30)
                for p in d["pairs"]:
                    p["pinned"] = False
            job.update("Reading people from Immich…")
            known = {p["id"]: p for p in api.people() if (p.get("name") or "").strip()}
            wanted = [p for p in d["people"] if p in known]
            if not wanted:
                raise ValueError("Choose some people for the deck first")
            n = self.pairs_target({**d, "people": wanted})
            rng = random.Random(o["seed"])
            order = wanted[:]
            rng.shuffle(order)
            left_out = sorted(known[p]["name"] for p in order[n:])
            kind = o["pair_kind"]
            kept = [p for p in d["pairs"] if p.get("pinned") and p["person"] in wanted
                    and (p.get("b") is None) == (kind == "name-face")][:n]
            # Everyone once, then round again (with other photos) until the deck is full.
            slots = [order[i % len(order)] for i in range(n)]
            for p in kept:
                if p["person"] in slots:
                    slots.remove(p["person"])
            slots = slots[:n - len(kept)]
            used = {c["asset"] for p in kept for c in (p.get("a"), p.get("b")) if c}
            pools, no_photos, pairs = {}, set(), list(kept)
            people = sorted(set(slots))
            for i, pid in enumerate(people, 1):
                job.update(f"Finding photos of {known[pid]['name']}… {i}/{len(people)}", i, len(people))
                pools[pid] = self._pairs_pools(api, pid, kind, rng)
            for pid in slots:
                p = {"id": uuid.uuid4().hex[:PID_LEN], "person": pid, "pinned": False}
                if self._fill_pair(p, kind, pools[pid], used):
                    used |= {c["asset"] for c in (p["a"], p["b"]) if c}
                    pairs.append(p)
                else:
                    no_photos.add(known[pid]["name"])
            names = {pid: known[pid]["name"].strip() for pid in known}
            pairs.sort(key=lambda p: (names.get(p["person"], "").casefold(), p["id"]))
            d["pairs"] = pairs
            d["snapshot"] = {pid: {"name": names[pid], "updated": known[pid].get("updatedAt")}
                             for pid in {p["person"] for p in pairs}}
            d["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            self.decks.save(d)
            return {"deck": deck_id, "pairs": len(pairs), "no_photos": sorted(no_photos),
                    "left_out": left_out}

    # -------------------------------------------------------------- edit
    def set_pairs_card(self, deck_id, cid, values):
        from .decks import _check_uuid
        with self._deck_locked(deck_id):
            d = self._pairs(deck_id)
            p, side = split_cid(d, cid)
            c = p[side]
            if values.get("asset"):
                aid = _check_uuid(values["asset"], "photo id")
                year = values.get("year")  # from the candidate list; only a label
                c.update(asset=aid, year=int(year) if year and 1800 < int(year) < 2200 else None)
                c.pop("crop", None)
                p["pinned"] = True
            if values.get("crop") is not None:
                cr = values["crop"]
                c["crop"] = {"x": min(100.0, max(0.0, float(cr.get("x", 50)))),
                             "y": min(100.0, max(0.0, float(cr.get("y", 35)))),
                             "zoom": min(3.0, max(1.0, float(cr.get("zoom", 1))))}
                p["pinned"] = True
            if values.get("pinned") is not None:
                p["pinned"] = bool(values["pinned"])
            self.decks.save(d)
            return self.pairs_view(d)

    def cycle_pairs_card(self, deck_id, cid):
        """The next photo for one card of a pair, not used anywhere else in the deck."""
        with self._deck_locked(deck_id):
            d = self._pairs(deck_id)
            p, side = split_cid(d, cid)
            kind = d["options"]["pair_kind"]
            pools = self._pairs_pools(self.api(), p["person"], kind, random.Random(d["options"]["seed"]))
            pool = pools[0 if side == "a" else 1]
            if not pool:
                raise ValueError("No photos of this person in Immich")
            ids = [a for a, _ in pool]
            used = {c["asset"] for x in d["pairs"] for c in (x.get("a"), x.get("b")) if c}
            cur = p[side]["asset"]
            start = ids.index(cur) + 1 if cur in ids else 0
            ring = pool[start:] + pool[:start]
            nxt = next(((a, y) for a, y in ring if a not in used), None)
            if not nxt:
                raise ValueError("No other photos of this person")
            p[side] = {"asset": nxt[0], "year": nxt[1]}
            p["pinned"] = True
            self.decks.save(d)
            return self.pairs_view(d)

    def pairs_candidates(self, d, cid, limit=60):
        if cid == "BACK":
            return None  # the generic back picker handles it
        p, side = split_cid(d, cid)
        api = self.api()
        kind = d["options"]["pair_kind"]
        if kind == "then-now":
            items = api.search(size=limit, personIds=[p["person"]], order="asc" if side == "a" else "desc")
        else:
            favs = api.search(size=limit, personIds=[p["person"]], isFavorite=True)
            seen = {a["id"] for a in favs}
            items = favs + [a for a in api.search(size=limit, personIds=[p["person"]])
                            if a["id"] not in seen]
        used = {}
        names = {k: v["name"] for k, v in d["snapshot"].items()}
        for x in d["pairs"]:
            for s in ("a", "b"):
                c = x.get(s)
                if c and not (x is p and s == side):
                    used[c["asset"]] = names.get(x["person"], "another card")
        return {"person_id": p["person"], "candidates": [
            {"id": a["id"], "thumb_url": f"/img/thumb/{a['id']}", "favourite": bool(a.get("isFavorite")),
             "current": a["id"] == p[side]["asset"], "used_on": used.get(a["id"]),
             "year": _year(a)} for a in items[:limit]]}

    def add_pairs_pair(self, deck_id, person_id):
        from .decks import _check_uuid
        pid = _check_uuid(person_id)
        with self._deck_locked(deck_id):
            d = self._pairs(deck_id)
            if len(d["pairs"]) >= P.MAX_PAIRS:
                raise ValueError(f"A deck has at most {P.MAX_PAIRS} pairs")
            api = self.api()
            if pid not in d["snapshot"]:
                person = next((x for x in api.people() if x["id"] == pid), None)
                if not person or not (person.get("name") or "").strip():
                    raise KeyError("No such person in Immich")
                d["snapshot"][pid] = {"name": person["name"].strip(), "updated": person.get("updatedAt")}
            kind = d["options"]["pair_kind"]
            used = {c["asset"] for x in d["pairs"] for c in (x.get("a"), x.get("b")) if c}
            p = {"id": uuid.uuid4().hex[:PID_LEN], "person": pid, "pinned": True}
            if not self._fill_pair(p, kind, self._pairs_pools(api, pid, kind, random.Random()), used):
                raise ValueError("Not enough photos of this person for another pair")
            d["pairs"].append(p)
            if pid not in d["people"]:
                d["people"].append(pid)
            self.decks.save(d)
            return self.pairs_view(d)

    def delete_pairs_pair(self, deck_id, cid):
        with self._deck_locked(deck_id):
            d = self._pairs(deck_id)
            pid = cid.rpartition("-")[0] if "-" in cid else cid
            before = len(d["pairs"])
            d["pairs"] = [p for p in d["pairs"] if p["id"] != pid]
            if len(d["pairs"]) == before:
                raise KeyError("No such card in this deck")
            for side in ("a", "b"):
                self.drop_card_ai(d, f"{pid}-{side}")
            self.decks.save(d)
            return self.pairs_view(d)

    # -------------------------------------------------------------- render
    def _pair_html(self, d, p, side, size, embed, bleed, names):
        o = d["options"]
        cid = f"{p['id']}-{side}"
        c = p.get(side)
        name = names.get(p["person"], "")
        if c is None:
            return P.render_name_card(cid, size, name, bleed)
        photo = self._deck_photo(d, c.get("asset"), c.get("crop"), embed, cid)
        tag = c.get("year") if o.get("show_years", True) and o["pair_kind"] == "then-now" else None
        shown = name if o.get("show_names") and o["pair_kind"] != "name-face" else None
        return P.render_photo_card(cid, size, photo, shown, tag, bleed)

    def _pairs_faces(self, d, embed=False, bleed=0.0):
        """(faces [html], back html): each pair's two cards, then the rules card."""
        o = d["options"]
        size = card_size(o["size"])
        names = {pid: x["name"] for pid, x in d["snapshot"].items()}
        faces = [self._pair_html(d, p, s, size, embed, bleed, names)
                 for p in d["pairs"] for s in ("a", "b")]
        if o.get("rules_card", True):
            faces.append(P.render_rules_card(size, o.get("colour") or "#1f3a5f", bleed, o["pair_kind"]))
        back_photo = self._deck_photo(d, o.get("back_photo"), None, embed, "BACK") \
            if o.get("back_style") == "photo" else None
        back = render_back(size, o.get("back_style", "pattern"), o.get("back_colour"),
                           o.get("back_title", ""), back_photo, bleed)
        return faces, back

    def pairs_css(self, d):
        size = card_size(d["options"]["size"])
        return card_css(size) + P.pairs_css(size, d["options"].get("colour") or "#1f3a5f")

    def pairs_face_labels(self, d):
        names = {pid: x["name"] for pid, x in d["snapshot"].items()}
        out = []
        for i, p in enumerate(d["pairs"], 1):
            who = names.get(p["person"], "")
            for s in ("a", "b"):
                out.append((f"pair{i:02d}{s}-{who}", f"pair {i} ({who}), card {s.upper()}"))
        if d["options"].get("rules_card", True):
            out.append(("rules", "rules card"))
        return out

    def pairs_card_html(self, d, cid):
        o = d["options"]
        size = card_size(o["size"])
        if cid == "BACK":
            _, html = self._pairs_faces({**d, "pairs": []})
        elif cid == "RULES":
            html = P.render_rules_card(size, o.get("colour") or "#1f3a5f", 0, o["pair_kind"])
        else:
            p, side = split_cid(d, cid, name_card_ok=True)
            names = {pid: x["name"] for pid, x in d["snapshot"].items()}
            html = self._pair_html(d, p, side, size, False, 0, names)
        css = self.pairs_css(d) + \
            f"html,body{{margin:0;background:transparent}}.card{{border-radius:{size.radius}mm}}"
        return ("<!doctype html><html><head><meta charset='utf-8'>"
                f"<style>{self.preview_font_css or ''}{css}</style></head><body>{html}</body></html>")

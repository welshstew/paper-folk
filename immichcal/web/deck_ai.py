"""AI looks for card decks: a new version of a card's photo, made by an AI service.

Stored in the deck file:

    d["ai"] = {
      "variants": {variant_id: {"card", "asset", "file", "provider", "model", "prompt",
                                "preset", "cost", "created"}},
      "chosen":   {card id: variant_id},
      "errors":   {card id: message},   (from the last run)
    }

Images live in /config/ai/deck-<deck id>/<variant_id>.jpg.

Birthday cards use the same code with scope "bday": the variants sit in the card's project
file, the "cards" are its photo slots ("0", "1", … and "inside") and the images live in
/config/ai/bday-<card id>/. A chosen version replaces
the card's photo in previews and exports, but only while the card still shows the
photo it was made from: pick another photo and the card shows that instead.
"BACK" is the card back (its photo must be chosen first, then given a look).
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import uuid

from ..ai.providers import CATALOGUE, AIError, fit_jpeg
from ..builder import data_uri, downscale
from ..cache import ImageCache
from .ai import SOURCE_PX, VARIANT_RE

MAX_CARDS_PER_RUN = 60
KEEP = "Keep every person's face, hair and expression exactly as they are."

# Style-only prompts: none names a franchise, a character or a real card brand.
CARD_PRESETS = {
    "trumps": [
        {"key": "comic", "name": "Comic-book action", "prompt": "Redraw the background as a bold "
         "comic-book action panel with halftone dots, speed lines and a bright burst behind the "
         "person. " + KEEP},
        {"key": "hologram", "name": "Trading-card shine", "prompt": "Make this look like a "
         "collectable trading card photo: a shimmering holographic rainbow foil background with "
         "light streaks. " + KEEP},
        {"key": "hero", "name": "Superhero", "prompt": "Give the person a bright original superhero "
         "costume and cape of their own design, standing in front of a city skyline at dusk. " + KEEP},
        {"key": "sport", "name": "Sports star", "prompt": "Put the person in a floodlit sports stadium "
         "with a cheering crowd and confetti, as if they just won the final. " + KEEP},
        {"key": "poster", "name": "Film poster", "prompt": "Make this a dramatic original film-poster "
         "scene with moody cinematic lighting, lens flare and an epic landscape behind. " + KEEP},
    ],
    "playing": [
        {"key": "royal", "name": "Royal portrait", "prompt": "Turn this into a formal royal portrait "
         "painting: a velvet robe, a crown and a gilded palace background, in an old-master oil "
         "painting style. " + KEEP},
        {"key": "jester", "name": "Jester", "prompt": "Dress the person as a cheerful court jester "
         "with a red-and-gold harlequin outfit and a belled hat, on a plain cream background. " + KEEP},
        {"key": "engraving", "name": "Vintage engraving", "prompt": "Redraw this photo as a "
         "black-and-white vintage copperplate engraving with fine cross-hatching. Keep every face "
         "recognisable."},
    ],
    "pairs": [
        {"key": "cartoon", "name": "Cartoon", "prompt": "Redraw this photo as a bright, friendly "
         "cartoon illustration with clean outlines and flat colours, like a children's animated film "
         "of your own design. " + KEEP},
        {"key": "storybook", "name": "Storybook", "prompt": "Redraw this photo as a soft watercolour "
         "illustration from a children's picture book, with gentle colours and paper texture. " + KEEP},
        {"key": "pop", "name": "Pop art", "prompt": "Turn this photo into a bold pop-art print with "
         "bright flat colours and halftone dots. " + KEEP},
        {"key": "sketch", "name": "Pencil sketch", "prompt": "Redraw this photo as a detailed pencil "
         "sketch on white paper. Keep every face recognisable."},
    ],
    "bday": [
        {"key": "hero", "name": "Superhero", "prompt": "Give the person a bright original superhero "
         "costume and cape of their own design, flying over their home town on a sunny day. " + KEEP},
        {"key": "pirate", "name": "Pirate", "prompt": "Dress the person as a friendly pirate captain "
         "with a hat and a parrot, on the deck of a ship in a sunny sea. " + KEEP},
        {"key": "party", "name": "Party", "prompt": "Put the person in a party scene full of balloons, "
         "bunting and confetti, with warm happy lighting. " + KEEP},
        {"key": "painted", "name": "Oil painting", "prompt": "Turn this photo into a warm, loose oil "
         "painting with visible brush strokes. Keep every face recognisable."},
        {"key": "cartoon", "name": "Cartoon", "prompt": "Redraw this photo as a bright, friendly "
         "cartoon illustration with clean outlines and flat colours. " + KEEP},
    ],
    "back": [
        {"key": "deco", "name": "Art-deco pattern", "prompt": "Turn this photo into a symmetrical "
         "art-deco pattern for the back of a playing card, with gold lines and the main subject "
         "repeated as a small motif. No text."},
        {"key": "tile", "name": "Tiled illustration", "prompt": "Make a repeating flat illustration "
         "pattern from the main subject of this photo, in two colours, suitable for the back of a "
         "playing card. No text."},
    ],
}


def _deck_ai(d):
    ai = d.setdefault("ai", {})
    ai.setdefault("variants", {})
    ai.setdefault("chosen", {})
    ai.setdefault("errors", {})
    return ai


class DeckAIMixin:
    """AI methods for decks (needs DeckMixin, AIMixin and TrumpsMixin on Service), and,
    with scope "bday", for birthday cards (needs BdayMixin)."""

    def _ai_folder(self, deck_id, scope="deck"):
        return os.path.join(self.paths.config, "ai", f"{scope}-{deck_id}")

    def _ai_load(self, scope, did):
        return self._bday_store().load(did) if scope == "bday" else self.decks.load(did)

    def _ai_save(self, scope, d):
        (self._bday_store() if scope == "bday" else self.decks).save(d)

    def _ai_lock(self, scope, did):
        return self._bday_locked(did) if scope == "bday" else self._deck_locked(did)

    def _ai_view(self, scope, did):
        return self.bday_view(did) if scope == "bday" else self.deck_view(did)

    # -------------------------------------------------------------- read
    def deck_ai_view(self, d, scope="deck"):
        """The "ai" part of a deck (or birthday card) view: providers, presets and each card's versions."""
        ai = _deck_ai(d)
        by_card = {}
        # The deck file is saved with sorted keys, so "seq" keeps the order they were made in.
        for vid, v in sorted(ai["variants"].items(), key=lambda kv: (kv[1]["created"], kv[1].get("seq", 0))):
            by_card.setdefault(v["card"], []).append(
                {"id": vid, "asset": v["asset"], "url": f"/img/{scope}-ai/{d['id']}/{vid}",
                 "thumb_url": f"/img/{scope}-ai/{d['id']}/{vid}?size=thumb",
                 "provider": v["provider"], "preset": v.get("preset"), "created": v["created"]})
        kind = d["kind"] if d["kind"] in ("trumps", "pairs", "bday") else "playing"
        return {"providers": self.ready_providers(),
                "catalogue": {n: {k: m[k] for k in ("label", "where", "price")} for n, m in CATALOGUE.items()},
                "presets": {"cards": CARD_PRESETS[kind], "back": CARD_PRESETS["back"]},
                "variants": by_card, "chosen": ai["chosen"], "errors": ai["errors"]}

    def _card_asset(self, d, cid):
        if d["kind"] == "bday":
            if cid == "inside":
                return (d.get("inside") or {}).get("asset") if d["options"].get("inside_photo") else None
            if not cid.isdigit() or int(cid) >= len(d["slots"]):
                raise KeyError("No such photo on this card")
            return d["slots"][int(cid)].get("asset")
        if cid == "BACK":
            return d["options"].get("back_photo")
        if d["kind"] == "pairs":
            from .pairs import split_cid
            p, side = split_cid(d, cid, name_card_ok=True)
            return (p.get(side) or {}).get("asset")
        if d["kind"] == "trumps":
            for c in d["tcards"]:
                if c["id"] == cid:
                    return c.get("asset")
            raise KeyError("No such card in this deck")
        from ..cards import deck as D
        D.parse(cid)
        c = d["cards"].get(cid) or {}
        return c.get("asset") if D.has_photo(cid, d["options"]["face_style"]) else None

    def chosen_card_variant(self, d, cid, asset):
        """The variant id to show on a card instead of its photo, or None."""
        ai = d.get("ai") or {}
        vid = (ai.get("chosen") or {}).get(cid)
        v = (ai.get("variants") or {}).get(vid) if vid else None
        return vid if v and v["asset"] == asset else None

    # -------------------------------------------------------------- generate
    def start_deck_ai(self, deck_id, cards, prompt, provider, variants=1, preset=None, scope="deck"):
        d = self._ai_load(scope, deck_id)
        if not d.get("generated_at"):
            raise ValueError("Make the card first" if scope == "bday" else "Make the deck first")
        prompt = (prompt or "").strip()
        if not 3 <= len(prompt) <= 2000:
            raise ValueError("Write a prompt describing the change (up to 2000 characters).")
        variants = int(variants or 1)
        if not 1 <= variants <= 3:
            raise ValueError("Make 1 to 3 versions of each card.")
        cards = list(dict.fromkeys(cards or []))
        if not cards:
            raise ValueError("Choose at least one card.")
        if len(cards) > MAX_CARDS_PER_RUN:
            raise ValueError(f"At most {MAX_CARDS_PER_RUN} cards at a time.")
        todo = []
        for cid in cards:
            asset = self._card_asset(d, cid)
            if asset:
                todo.append((cid, asset))
        if not todo:
            raise ValueError("None of those has a photo yet.")
        self.ai_provider(provider)  # fail fast if it isn't set up
        return self.jobs.submit(f"{scope}-ai", f"{scope}:{deck_id}", lambda job: self._deck_ai_run(
            job, deck_id, todo, prompt, provider, variants, preset, scope))

    def _deck_ai_run(self, job, deck_id, todo, prompt, provider_name, variants, preset, scope="deck"):
        provider = self.ai_provider(provider_name)
        meta = CATALOGUE[provider_name]
        api = self.api()
        what = "photo" if scope == "bday" else "card"
        folder = self._ai_folder(deck_id, scope)
        os.makedirs(folder, exist_ok=True)
        errors, made = {}, 0
        total = len(todo) * variants
        done = 0
        # The deck stays editable while the service works: the lock is only held to save.
        for n, (cid, asset) in enumerate(todo, 1):
            src = self._cached_or_fetch(f"print{SOURCE_PX}", ImageCache.key(asset),
                                        lambda a=asset: downscale(api.fullsize(a), SOURCE_PX))
            if not src:
                errors[cid] = "Could not download this photo from Immich."
                done += variants
                continue
            first = None
            for _ in range(variants):
                done += 1
                job.update(f"Asking {meta['label']} for {what} {n} of {len(todo)}… ({done}/{total})",
                           done - 1, total)
                try:
                    out = provider.edit(src[0], prompt)
                except AIError as e:
                    if e.status in (401, 403):
                        raise  # a bad key fails the whole job
                    errors[cid] = str(e)
                    if e.refused:
                        break  # asking again won't help
                    continue
                vid = uuid.uuid4().hex[:12]
                jpeg, _size = fit_jpeg(out, 4096, quality=92)
                with open(os.path.join(folder, f"{vid}.jpg"), "wb") as f:
                    f.write(jpeg)
                with self._ai_lock(scope, deck_id):
                    d = self._ai_load(scope, deck_id)
                    ai = _deck_ai(d)
                    ai["variants"][vid] = {
                        "card": cid, "asset": asset, "file": f"{vid}.jpg", "provider": provider_name,
                        "model": provider.model, "prompt": prompt, "preset": preset,
                        "cost": meta["price"], "created": dt.datetime.now().isoformat(timespec="seconds"),
                        "seq": max([x.get("seq", 0) for x in ai["variants"].values()], default=0) + 1}
                    if first is None:  # show the first new version straight away
                        first = vid
                        ai["chosen"][cid] = vid
                    self._ai_save(scope, d)
                made += 1
        with self._ai_lock(scope, deck_id):
            d = self._ai_load(scope, deck_id)
            _deck_ai(d)["errors"] = errors
            self._ai_save(scope, d)
        job.update("Finished", total, total)
        return {"made": made, "failed": len(errors), "errors": errors}

    # -------------------------------------------------------------- choose / delete
    def choose_deck_variant(self, deck_id, cid, vid=None, scope="deck"):
        with self._ai_lock(scope, deck_id):
            d = self._ai_load(scope, deck_id)
            ai = _deck_ai(d)
            if vid:
                v = ai["variants"].get(vid)
                if not v or v["card"] != cid:
                    raise KeyError("No such AI version of that card")
                ai["chosen"][cid] = vid
            else:
                ai["chosen"].pop(cid, None)
            self._ai_save(scope, d)
        return self._ai_view(scope, deck_id)

    def delete_deck_variant(self, deck_id, vid, scope="deck"):
        with self._ai_lock(scope, deck_id):
            d = self._ai_load(scope, deck_id)
            ai = _deck_ai(d)
            v = ai["variants"].pop(vid, None)
            if not v:
                raise KeyError("No such AI version")
            if ai["chosen"].get(v["card"]) == vid:
                ai["chosen"].pop(v["card"])
            try:
                os.remove(os.path.join(self._ai_folder(deck_id, scope), v["file"]))
            except FileNotFoundError:
                pass
            self._ai_save(scope, d)
        return self._ai_view(scope, deck_id)

    def drop_deck_ai(self, deck_id, scope="deck"):
        shutil.rmtree(self._ai_folder(deck_id, scope), ignore_errors=True)

    def drop_card_ai(self, d, cid):
        """Forget a removed card's versions (and their files)."""
        ai = _deck_ai(d)
        for vid in [k for k, v in ai["variants"].items() if v["card"] == cid]:
            v = ai["variants"].pop(vid)
            try:
                os.remove(os.path.join(self._ai_folder(d["id"]), v["file"]))
            except FileNotFoundError:
                pass
        ai["chosen"].pop(cid, None)

    # -------------------------------------------------------------- images
    def deck_variant_image(self, deck_id, vid, max_px=1440, scope="deck"):
        if not VARIANT_RE.match(vid or "") or not (deck_id or "").isalnum():
            raise KeyError("No such image")
        path = os.path.join(self._ai_folder(deck_id, scope), f"{vid}.jpg")
        if not os.path.exists(path):
            raise KeyError("No such image")
        key = ImageCache.key(f"{scope}-ai", deck_id, vid, max_px)
        hit = self.cache.lookup("ai", key)
        if hit:
            return hit
        with open(path, "rb") as f:
            blob, ctype = downscale((f.read(), "image/jpeg"), max_px)
        self.cache.store("ai", key, blob, ctype)
        return blob, ctype

    def deck_variant_src(self, d, vid, embed, print_px, scope="deck"):
        if not embed:
            return f"/img/{scope}-ai/{d['id']}/{vid}"
        try:
            return data_uri(self.deck_variant_image(d["id"], vid, print_px, scope))
        except KeyError:
            return None

"""The playing-card deck: card ids, which cards get photos, and who goes on each card.

Card ids are rank + suit ("AS", "10H", "QD"), "JK1" / "JK2" for the jokers.

Who goes on a card is decided in this order (the most specific wins):

1. the card's own choice (set by the user, kept through reshuffles),
2. a rank rule (one person, or a list taken in turn, on every card of a rank),
3. a suit rule (one person or a list taken in turn, on every card of a suit),
4. auto-fill: everyone selected, spread evenly and at random over the rest.
"""

from __future__ import annotations

import random

SUITS = ["S", "H", "D", "C"]  # spades, hearts, diamonds, clubs
SUIT_NAMES = {"S": "Spades", "H": "Hearts", "D": "Diamonds", "C": "Clubs"}
RED = {"H", "D"}
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
RANK_NAMES = {"A": "Ace", "J": "Jack", "Q": "Queen", "K": "King"}
COURT = {"J", "Q", "K"}
JOKERS = ["JK1", "JK2"]

FACE_STYLES = {
    "photo": "A photo on every card",
    "classic": "Photos on the aces, picture cards and jokers; suit symbols on 2–10",
}


def card_ids():
    """All 54 cards in deck order: A–K of spades, hearts, diamonds, clubs, then jokers."""
    return [r + s for s in SUITS for r in RANKS] + JOKERS


def parse(cid):
    """(rank, suit) for a card id; ("JOKER", None) for a joker."""
    if cid in JOKERS:
        return "JOKER", None
    rank, suit = cid[:-1], cid[-1:]
    if rank not in RANKS or suit not in SUITS:
        raise ValueError(f"Unknown card: {cid}")
    return rank, suit


def card_name(cid):
    rank, suit = parse(cid)
    if rank == "JOKER":
        return f"Joker {cid[-1]}"
    return f"{RANK_NAMES.get(rank, rank)} of {SUIT_NAMES[suit]}"


def has_photo(cid, face_style):
    rank, _ = parse(cid)
    return face_style == "photo" or rank in COURT or rank in ("A", "JOKER")


def photo_cards(face_style):
    return [c for c in card_ids() if has_photo(c, face_style)]


def _as_list(v):
    if v is None:
        return []
    return [v] if isinstance(v, str) else [x for x in v if x]


def assign_people(face_style, selected, rank_rules=None, suit_rules=None, chosen=None, seed=0):
    """Return {card_id: person_id or None} for every card that shows a photo.

    selected:   person ids for auto-fill, in order.
    rank_rules: {"5": pid or [pids]}; suit_rules: {"H": pid or [pids]}.
    chosen:     {card_id: pid} set by the user for single cards.
    Auto-filled cards are shared out evenly (counts differ by at most one),
    in a random order fixed by seed so the same deck comes out each time.
    """
    rank_rules = {k: _as_list(v) for k, v in (rank_rules or {}).items()}
    suit_rules = {k: _as_list(v) for k, v in (suit_rules or {}).items()}
    chosen = chosen or {}
    turn = {}  # rule key -> next index, so a list rule takes people in turn

    def take(key, people):
        i = turn.get(key, 0)
        turn[key] = i + 1
        return people[i % len(people)]

    out, rest = {}, []
    for cid in photo_cards(face_style):
        rank, suit = parse(cid)
        if chosen.get(cid):
            out[cid] = chosen[cid]
        elif rank_rules.get(rank):
            out[cid] = take("rank:" + rank, rank_rules[rank])
        elif suit and suit_rules.get(suit):
            out[cid] = take("suit:" + suit, suit_rules[suit])
        else:
            rest.append(cid)
    rng = random.Random(seed)
    rng.shuffle(rest)
    people = list(selected)
    for i, cid in enumerate(rest):
        out[cid] = people[i % len(people)] if people else None
    return out


def assign_photos(assignment, pools, keep=None):
    """Pick a different photo for each card of the same person where possible.

    assignment: {card_id: pid}; pools: {pid: [asset ids, best first]};
    keep: {card_id: asset_id} for pinned cards, which keep their photo.
    Returns {card_id: asset_id or None}.
    """
    keep = keep or {}
    used = {}  # pid -> set of asset ids already on a card
    for cid, aid in keep.items():
        pid = assignment.get(cid)
        if pid and aid:
            used.setdefault(pid, set()).add(aid)
    out = {}
    for cid in card_ids():
        if cid not in assignment:
            continue
        if keep.get(cid):
            out[cid] = keep[cid]
            continue
        pid = assignment[cid]
        pool = pools.get(pid) or []
        if not pool:
            out[cid] = None
            continue
        seen = used.setdefault(pid, set())
        fresh = [a for a in pool if a not in seen]
        # More cards than photos: start again from the best photos.
        aid = fresh[0] if fresh else pool[sum(1 for c in out if assignment.get(c) == pid) % len(pool)]
        seen.add(aid)
        out[cid] = aid
    return out

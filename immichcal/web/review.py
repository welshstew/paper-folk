"""Reviewing together in a shared space: comments, votes and each member's sign-off.

Everything is kept in the space's own config folder, in review.json:

    {"comments": {target: [{"id", "by", "text", "at"}]},
     "votes":    {target: {item: [uid, ...]}},
     "signoff":  {target: {uid: {"at", "fp"}}}}

A target is what's being reviewed:
    cal:<year>:<month>       one month of a calendar
    deck:<deck id>:<card>    one card of a deck (playing cards, Trump Cards, pairs)

Votes are on a photo (item = the photo's id), so a vote stays with that photo: if the month
or card later shows another photo, the new one starts with no votes.

A sign-off ("I'm happy with March") remembers a fingerprint of how the month looked. When
the month changes, older sign-offs no longer count. The owner's sign-off also approves the
month, so the owner finalises once every month is approved, seeing who isn't happy yet.

Anyone in the space may comment, vote and sign off, reviewers included: that's their job.
People delete their own comments; the owner can delete any. When an account is deleted, its
comments, votes and sign-offs go too.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import threading
import uuid

from pydantic import BaseModel, Field

from .config import read_json, write_json

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
TARGET_RE = re.compile(r"^(cal:\d{4}:(?:[1-9]|1[0-2])|deck:[0-9a-f]{12}:[A-Za-z0-9_-]{1,24})$")
ITEM_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
MAX_COMMENT = 1000
MAX_COMMENTS = 500   # per target


_locks: dict[str, threading.RLock] = {}
_locks_lock = threading.Lock()


def _lock(path):
    """One lock per review.json, shared by every request (each makes its own ReviewStore)."""
    with _locks_lock:
        return _locks.setdefault(path, threading.RLock())


def check_target(target):
    if not TARGET_RE.match(target or ""):
        raise KeyError("Nothing to review there")
    return target


class ReviewStore:
    """review.json in one space's config folder."""

    def __init__(self, config_dir):
        self.path = os.path.join(config_dir, "review.json")
        self.lock = _lock(self.path)

    def load(self):
        d = read_json(self.path, None) or {}
        for k in ("comments", "votes", "signoff"):
            d.setdefault(k, {})
        return d

    def _edit(self, fn):
        with self.lock:
            d = self.load()
            out = fn(d)
            write_json(self.path, d, mode=0o600)
            return out

    @staticmethod
    def _now():
        return dt.datetime.now().isoformat(timespec="seconds")

    def add_comment(self, target, uid, text):
        text = (text or "").strip()
        if not text:
            raise ValueError("Write something first")
        if len(text) > MAX_COMMENT:
            raise ValueError(f"Keep comments under {MAX_COMMENT} characters")

        def fn(d):
            rows = d["comments"].setdefault(target, [])
            if len(rows) >= MAX_COMMENTS:
                raise ValueError("That's a lot of comments here already. Delete some old ones first.")
            c = {"id": uuid.uuid4().hex[:12], "by": uid, "text": text, "at": self._now()}
            rows.append(c)
            return c
        return self._edit(fn)

    def delete_comment(self, target, cid, uid, owner=False):
        def fn(d):
            rows = d["comments"].get(target, [])
            c = next((c for c in rows if c["id"] == cid), None)
            if c is None:
                raise KeyError("No such comment")
            if c["by"] != uid and not owner:
                raise PermissionError("You can delete your own comments. The space's owner can delete any.")
            rows.remove(c)
            if not rows:
                d["comments"].pop(target, None)
        self._edit(fn)

    def vote(self, target, item, uid, on=True):
        def fn(d):
            items = d["votes"].setdefault(target, {})
            who = [u for u in items.get(item, []) if u != uid] + ([uid] if on else [])
            if who:
                items[item] = who
            else:
                items.pop(item, None)
            if not items:
                d["votes"].pop(target, None)
        self._edit(fn)

    def sign(self, target, uid, fp, on=True):
        def fn(d):
            rows = d["signoff"].setdefault(target, {})
            if on:
                rows[uid] = {"at": self._now(), "fp": fp}
            else:
                rows.pop(uid, None)
            if not rows:
                d["signoff"].pop(target, None)
        self._edit(fn)

    def forget_user(self, uid):
        """Their account is going: their comments, votes and sign-offs go too."""
        def fn(d):
            for t in list(d["comments"]):
                d["comments"][t] = [c for c in d["comments"][t] if c["by"] != uid]
                if not d["comments"][t]:
                    del d["comments"][t]
            for t in list(d["votes"]):
                for item in list(d["votes"][t]):
                    d["votes"][t][item] = [u for u in d["votes"][t][item] if u != uid]
                    if not d["votes"][t][item]:
                        del d["votes"][t][item]
                if not d["votes"][t]:
                    del d["votes"][t]
            for t in list(d["signoff"]):
                d["signoff"][t].pop(uid, None)
                if not d["signoff"][t]:
                    del d["signoff"][t]
        if os.path.exists(self.path):
            self._edit(fn)


def month_fingerprint(space, year, month):
    """What a month looks like now: its photos, their framing and AI versions."""
    view = space.month_view(year, month)
    look = [[p["id"], p.get("crop"), p.get("ai")] for p in view["photos"]]
    return hashlib.sha1(json.dumps(look, sort_keys=True).encode()).hexdigest()[:16]


class CommentIn(BaseModel):
    target: str = Field(max_length=80)
    text: str = Field(max_length=MAX_COMMENT + 100)


class VoteIn(BaseModel):
    target: str = Field(max_length=80)
    item: str = Field(max_length=80)
    on: bool = True


class SignIn(BaseModel):
    target: str = Field(max_length=80)
    on: bool = True


def install(app, auth, services, mine, me):
    """/api/spaces/{sid}/review/…: under /api/spaces, so it works whatever space is chosen,
    and checks membership itself (reviewers may use all of it)."""

    def store(sid):
        from .spaces import space_dirs
        return ReviewStore(space_dirs(services.root.paths, sid)[0])

    def names(sp):
        users = auth.users()
        return {uid: (users.get(uid) or {}).get("name", "Someone") for uid in sp["members"]}

    def note(sid, sp, target, verb):
        """For everyone's "What's new": "commented on March 2027"."""
        from .activity import _name
        kind, a, *rest = target.split(":")
        if kind == "cal":
            what, url = f"{MONTHS[int(rest[0]) - 1]} {a}", f"/calendar/{a}/month/{rest[0]}"
        else:
            what, url = f"a card in {_name(services.for_space(sid, sp), 'deck', a)}", f"/cards/{a}"
        services.activity(sid).record(me()["id"], "review", target, f"{verb} {what}", url)

    def cal_parts(target):
        _, y, m = target.split(":")
        return int(y), int(m)

    def thread(sid, sp, role, target):
        """Comments, votes and sign-offs for one target, as the signed-in person sees them."""
        d, who, uid = store(sid).load(), names(sp), me()["id"]
        everyone = auth.users()
        comments = [{"id": c["id"], "text": c["text"], "at": c["at"],
                     "name": who.get(c["by"]) or (everyone.get(c["by"]) or {}).get("name") or "Someone who's left",
                     "mine": c["by"] == uid, "can_delete": c["by"] == uid or role == "owner"}
                    for c in d["comments"].get(target, [])]
        votes = {item: {"count": len(us), "mine": uid in us,
                        "names": [who.get(u) or "Someone who's left" for u in us]}
                 for item, us in d["votes"].get(target, {}).items()}
        out = {"target": target, "comments": comments, "votes": votes}
        if target.startswith("cal:"):
            out["signoff"] = signoff(sid, sp, target, d)
        return out

    def signoff(sid, sp, target, d):
        """Who's happy with this month as it looks now, and who we're waiting for."""
        y, m = cal_parts(target)
        try:
            fp = month_fingerprint(services.for_space(sid, sp), y, m)
        except (KeyError, ValueError):
            fp = None
        rows, who, uid = d["signoff"].get(target, {}), names(sp), me()["id"]
        happy = [u for u in sp["members"] if fp and rows.get(u, {}).get("fp") == fp]
        stale = [u for u in sp["members"] if u in rows and u not in happy]
        order = sorted(sp["members"], key=lambda u: (u != uid, who[u].casefold()))
        return {"happy": [who[u] for u in order if u in happy],
                "waiting": [who[u] for u in order if u not in happy],
                "earlier": [who[u] for u in order if u in stale],
                "mine": uid in happy, "count": len(happy), "of": len(sp["members"])}

    @app.get("/api/spaces/{sid}/review")
    def get_review(sid: str, target: str):
        sp, role = mine(sid)
        return thread(sid, sp, role, check_target(target))

    @app.post("/api/spaces/{sid}/review/comments", status_code=201)
    def post_comment(sid: str, body: CommentIn):
        sp, role = mine(sid)
        target = check_target(body.target)
        store(sid).add_comment(target, me()["id"], body.text)
        note(sid, sp, target, "commented on")
        return thread(sid, sp, role, target)

    @app.delete("/api/spaces/{sid}/review/comments/{cid}")
    def delete_comment(sid: str, cid: str, target: str):
        sp, role = mine(sid)
        target = check_target(target)
        store(sid).delete_comment(target, cid, me()["id"], owner=role == "owner")
        return thread(sid, sp, role, target)

    @app.post("/api/spaces/{sid}/review/votes")
    def post_vote(sid: str, body: VoteIn):
        sp, role = mine(sid)
        target = check_target(body.target)
        if not ITEM_RE.match(body.item):
            raise KeyError("No such photo")
        store(sid).vote(target, body.item, me()["id"], body.on)
        return thread(sid, sp, role, target)

    @app.post("/api/spaces/{sid}/review/signoff")
    def post_signoff(sid: str, body: SignIn):
        """Happy (or not) with a month as it looks now. The owner's sign-off approves it."""
        sp, role = mine(sid)
        target = check_target(body.target)
        if not target.startswith("cal:"):
            raise KeyError("Only calendar months are signed off")
        y, m = cal_parts(target)
        space = services.for_space(sid, sp)
        fp = month_fingerprint(space, y, m)
        state = space.approve(y, m, body.on) if role == "owner" else space.review_state(space._generated(y))
        store(sid).sign(target, me()["id"], fp, body.on)
        if body.on:
            note(sid, sp, target, "approved" if role == "owner" else "is happy with")
        return {**thread(sid, sp, role, target), "state": state}

    @app.get("/api/spaces/{sid}/review/calendar/{year}")
    def calendar_summary(sid: str, year: int):
        """Each month's sign-offs and comment count, for the owner's "still waiting" list."""
        sp, role = mine(sid)
        d = store(sid).load()
        months = {}
        for m in range(1, 13):
            t = f"cal:{year}:{m}"
            s = signoff(sid, sp, t, d)
            months[m] = {"name": MONTHS[m - 1], "count": s["count"], "of": s["of"], "waiting": s["waiting"],
                         "comments": len(d["comments"].get(t, []))}
        waiting, you = {}, names(sp)[me()["id"]]
        for m, s in months.items():
            for name in s["waiting"]:
                waiting.setdefault("You" if name == you else name, []).append(MONTHS[m - 1][:3])
        return {"months": months, "waiting": waiting}

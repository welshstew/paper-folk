"""What's happening in a shared space: new-activity badges, edit conflicts and live pages.

Each space keeps activity.json in its config folder:

    {"seq": 41,
     "events": [{"seq", "at", "by", "kind", "target", "text", "url"}],   # the latest 300
     "seen": {uid: seq}}                                                 # what each person has seen

kind is "edit" (calendars, cards, people), "photos" (photos added or changed) or "review"
(comments, hearts, sign-offs). target names what changed, like review.py's targets:
cal:2027, cal:2027:3, deck:<id>, deck:<id>:<card>, perpetual:<id>, years:<id>, bday:<id>,
photos. One target "covers" another when it's the same or a prefix of it (cal:2027 covers
cal:2027:3), because generating a whole calendar also changes each month.

Edit conflicts: every page in a space knows the activity seq it was drawn at, and sends it
with each change (the X-PF-Seen header). If someone else has changed the same thing since,
the change is refused with "Cara changed March a moment ago. Reload to see it." The
person's own changes never count against them.

Live pages: open pages ask for activity since their seq every so often. Comments and
sign-offs update in place; a page whose content someone else changed reloads itself when
the person isn't in the middle of something, else it offers a Reload button.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import threading

from .config import read_json, write_json

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
KEEP = 300                    # events kept per space
MERGE_SECONDS = 600           # one person's run of edits to one thing is one event
SEEN_HEADER = "x-pf-seen"
_locks: dict[str, threading.RLock] = {}
_locks_lock = threading.Lock()


def _lock(path):
    with _locks_lock:
        return _locks.setdefault(path, threading.RLock())


def covers(a, b):
    """Does a change to one of these touch the other?"""
    return a == b or a.startswith(b + ":") or b.startswith(a + ":")


class ActivityStore:
    def __init__(self, config_dir):
        self.path = os.path.join(config_dir, "activity.json")

    def load(self):
        d = read_json(self.path, None) or {}
        d.setdefault("seq", 0)
        d.setdefault("events", [])
        d.setdefault("seen", {})
        return d

    def _edit(self, fn):
        with _lock(self.path):
            d = self.load()
            out = fn(d)
            write_json(self.path, d, mode=0o600)
            return out

    def seq(self):
        return self.load()["seq"]

    def record(self, uid, kind, target, text, url):
        now = dt.datetime.now()

        def fn(d):
            d["seq"] += 1
            last = d["events"][-1] if d["events"] else None
            # Comments and sign-offs are each news; a run of edits to one thing is one entry.
            if (last and last["by"] == uid and last["target"] == target and last["kind"] == kind
                    and (kind != "review" or last["text"] == text)
                    and (now - dt.datetime.fromisoformat(last["at"])).total_seconds() < MERGE_SECONDS):
                last.update(seq=d["seq"], at=now.isoformat(timespec="seconds"))
            else:
                d["events"].append({"seq": d["seq"], "at": now.isoformat(timespec="seconds"), "by": uid,
                                    "kind": kind, "target": target, "text": text, "url": url})
                d["events"] = d["events"][-KEEP:]
            d["seen"][uid] = d["seq"]       # you've seen your own change
            return d["seq"]
        return self._edit(fn)

    def conflict(self, uid, target, seen):
        """Someone else's change to this target after seq `seen`, or None."""
        for e in reversed(self.load()["events"]):
            if e["seq"] <= seen:
                break
            if e["by"] != uid and e["kind"] != "review" and covers(e["target"], target):
                return e
        return None

    def since(self, seq, uid=None):
        return [e for e in self.load()["events"] if e["seq"] > seq and (uid is None or e["by"] != uid)]

    def unread(self, uid):
        d = self.load()
        seen = d["seen"].get(uid, 0)
        return sum(1 for e in d["events"] if e["seq"] > seen and e["by"] != uid)

    def mark_seen(self, uid):
        def fn(d):
            d["seen"][uid] = d["seq"]
        if os.path.exists(self.path):
            self._edit(fn)

    def forget_user(self, uid):
        def fn(d):
            d["events"] = [e for e in d["events"] if e["by"] != uid]
            d["seen"].pop(uid, None)
        if os.path.exists(self.path):
            self._edit(fn)


# --------------------------------------------------------------------------- what a request did
_RULES = [
    # (method, pattern, kind, target, text, url); text and url may use the match's groups
    ("POST", r"/api/calendars/(\d{4})/months/(\d+)/approve", "review", "cal:{0}:{1}", "approved {m}", "/calendar/{0}/month/{1}"),
    ("POST", r"/api/calendars/(\d{4})/months/(\d+)/(?:crop|cycle|pin|reshuffle|swap)", "edit", "cal:{0}:{1}",
     "changed {m}", "/calendar/{0}/month/{1}"),
    ("POST", r"/api/calendars/(\d{4})/finalize", "review", "cal:{0}", "finalised the {0} calendar", "/calendar?year={0}"),
    ("POST", r"/api/calendars/(\d{4})/generate", "edit", "cal:{0}", "made the {0} calendar again", "/calendar?year={0}"),
    ("PUT", r"/api/calendars/(\d{4})/options", "edit", "cal:{0}", "changed the {0} calendar's options", "/calendar?year={0}"),
    ("ANY", r"/api/calendars/(\d{4})/(?:ai|selection)(?:/.*)?", "edit", "cal:{0}", "changed AI pictures for {0}", "/calendar/{0}/ai"),
    ("POST", r"/api/decks", "edit", "decks", "made a new deck", "/cards"),
    ("DELETE", r"/api/decks/([0-9a-f]{12})", "edit", "deck:{0}", "deleted {deck}", "/cards"),
    ("ANY", r"/api/decks/([0-9a-f]{12})/cards/([A-Za-z0-9_-]+)(?:/.*)?", "edit", "deck:{0}:{1}", "changed a card in {deck}", "/cards/{0}"),
    ("ANY", r"/api/decks/([0-9a-f]{12})/(?!export)[a-z-]+(?:/.*)?", "edit", "deck:{0}", "changed {deck}", "/cards/{0}"),
    ("POST", r"/api/(perpetual|years|bday)", "edit", "{0}", "made {new}", "/"),
    ("DELETE", r"/api/(perpetual|years|bday)/([0-9a-f]{12})", "edit", "{0}:{1}", "deleted {project}", "/"),
    ("ANY", r"/api/(perpetual|years|bday)/([0-9a-f]{12})(?:/(?!export).*)?", "edit", "{0}:{1}", "changed {project}", "/{0}/{1}"),
    ("POST", r"/api/uploads/photos", "photos", "photos", "added photos", "/photos"),
    ("ANY", r"/api/uploads/(?:photos|people)(?:/.*)?", "photos", "photos", "changed photos and people", "/photos"),
    ("ANY", r"/api/(?:groups|people)(?:/.*)?", "edit", "people", "changed groups of people", "/people"),
    ("ANY", r"/api/(?:birthdays|birthday-sources)(?:/(?!check|read).*)?", "edit", "people", "changed birthdays", "/birthdays"),
]
_RULES = [(m, re.compile("^" + rx + "$"), k, t, x, u) for m, rx, k, t, x, u in _RULES]
_NEW = {"perpetual": "a perpetual calendar", "years": "a year-by-year card", "bday": "a birthday card"}


def _name(svc, kind, pid):
    try:
        if kind == "deck":
            return "“" + svc.decks.load(pid)["name"] + "”"
        store = {"perpetual": svc._perp_store, "years": svc._years_store, "bday": svc._bday_store}[kind]()
        return "“" + store.load(pid)["name"] + "”"
    except Exception:  # noqa: BLE001 - only a label
        return {"deck": "a deck", "perpetual": "a perpetual calendar", "years": "a year-by-year card",
                "bday": "a birthday card"}[kind]


def describe(method, path, svc):
    """(kind, target, text, url) for a change made through the API, or None for no change."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return None
    for m, rx, kind, target, text, url in _RULES:
        if m not in (method, "ANY"):
            continue
        hit = rx.match(path)
        if not hit:
            continue
        g = hit.groups()
        extra = {}
        if "{m}" in text:
            extra["m"] = f"{MONTHS[int(g[1]) - 1]} {g[0]}" if 1 <= int(g[1]) <= 12 else "a month"
        if "{deck}" in text:
            extra["deck"] = _name(svc, "deck", g[0])
        if "{project}" in text:
            extra["project"] = _name(svc, g[0], g[1])
        if "{new}" in text:
            extra["new"] = _NEW[g[0]]
        return kind, target.format(*g), text.format(*g, **extra), url.format(*g)
    return None


def conflict_target(method, path):
    """What an edit would change, for the conflict check (None: no check)."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return None
    for m, rx, kind, target, _text, _url in _RULES:
        if m in (method, "ANY") and kind == "edit" and target not in ("decks", "people", "perpetual", "years", "bday"):
            hit = rx.match(path)
            if hit:
                return target.format(*hit.groups())
    return None


def ago(iso):
    s = (dt.datetime.now() - dt.datetime.fromisoformat(iso)).total_seconds()
    if s < 60:
        return "a moment ago"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return dt.datetime.fromisoformat(iso).strftime("%-d %b")


def install(app, auth, services, mine, me):
    """/api/spaces/{sid}/activity: "What's new", and what open pages poll for."""

    def shown(e, users, uid):
        return {"seq": e["seq"], "at": e["at"], "ago": ago(e["at"]), "kind": e["kind"], "target": e["target"],
                "text": e["text"], "url": e["url"], "mine": e["by"] == uid,
                "name": "You" if e["by"] == uid else (users.get(e["by"]) or {}).get("name", "Someone who's left")}

    @app.get("/api/spaces/{sid}/activity")
    def get_activity(sid: str, since: int | None = None):
        """With since: what others did after that seq (for live pages). Without: the latest 40."""
        mine(sid)
        uid, users, store = me()["id"], auth.users(), services.activity(sid)
        d = store.load()
        seen = d["seen"].get(uid, 0)
        if since is not None:
            rows = [e for e in d["events"] if e["seq"] > since and e["by"] != uid]
        else:
            rows = list(reversed(d["events"][-40:]))
        return {"seq": d["seq"], "seen": seen,
                "unread": sum(1 for e in d["events"] if e["seq"] > seen and e["by"] != uid),
                "events": [{**shown(e, users, uid), "new": e["seq"] > seen and e["by"] != uid} for e in rows]}

    @app.post("/api/spaces/{sid}/activity/seen")
    def seen(sid: str):
        mine(sid)
        services.activity(sid).mark_seen(me()["id"])
        return {"ok": True}

"""Shared spaces (public mode): a family or group of friends making calendars and cards together.

A space is a workspace that belongs to a group, not to one person. It is one more Service,
with its data in /config/spaces/<id> and /output/spaces/<id>. Everyone in it sees the same
calendars, cards and photos. The header's switcher picks the space with a cookie, and the
sign-in middleware (accounts.py) hands that request the space's Service.

Members have a role:
    owner     manages the members, finalises calendars, deletes things and the space
    editor    adds photos and changes calendars and cards
    reviewer  looks and exports, and changes nothing

Some things always stay a person's own, even inside a space (PERSONAL): Settings, their AI
keys, their account, the admin pages. AI in a space is billed to whoever starts it: the
SpaceService takes its AI set-up, allowance meter and limit from the acting person.

A space's photos are uploads to Paper Folk, with their own storage limit set by the admin.
Each photo remembers who added it. When someone leaves, their photos stay; when their account
is deleted, their photos are removed from every space.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import os
import re
import shutil
import threading
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .config import read_json, write_json
from .service import Service

SPACE_COOKIE = "pf_space"
ROLES = ("owner", "editor", "reviewer")
ROLE_LABELS = {"owner": "Owner", "editor": "Editor", "reviewer": "Reviewer"}
ID_RE = re.compile(r"^[0-9a-f]{12}$")
DEFAULT_SPACE_QUOTA_MB = 5120

# Paths that are always the person's own, whichever space is chosen.
PERSONAL = ("/settings", "/api/settings", "/api/ai/providers", "/api/comfyui", "/api/account",
            "/api/admin", "/admin", "/spaces", "/api/spaces", "/help")
# In a space, only the owner may do these.
OWNER_ONLY = (
    ("POST", re.compile(r"^/api/calendars/\d+/finalize$")),
    ("DELETE", re.compile(r"^/api/(decks|perpetual|years|bday)/[^/]+$")),
)
# Reviewers change nothing, but may make exports to look at.
REVIEWER_OK = re.compile(r"^/api/.+/(export|vistaprint)$")

_person = contextvars.ContextVar("paperfolk_person", default=None)   # the acting person's own Service
_space = contextvars.ContextVar("paperfolk_space", default=None)     # {"id", "name", "role"} or None


def acting_person():
    """The signed-in person's own Service, also inside a space (and in its jobs)."""
    return _person.get()


def current_space():
    """{"id", "name", "role", "role_label"} of the chosen space, or None."""
    return _space.get()


def personal_path(path):
    return any(path == p or path.startswith(p + "/") or path.startswith(p + "?") for p in PERSONAL)


def refusal(role, method, path):
    """Why this role may not do this here, or None if it may."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return None
    if role == "reviewer" and not REVIEWER_OK.match(path):
        return "Reviewers can look and export, but not change things. Ask the space's owner to make you an editor."
    if role != "owner" and any(method == m and rx.match(path) for m, rx in OWNER_ONLY):
        return "Only the space's owner can do that."
    return None


class SpaceService(Service):
    """A space's Service. AI comes from whoever is acting: their keys, their allowance."""

    def __init__(self, *args, space_id, **kwargs):
        self.space_id = space_id
        super().__init__(*args, **kwargs)
        self.settings.ai_from = self._acting

    def _acting(self):
        p = acting_person()
        if p is None:
            raise ValueError("Sign in to use AI pictures in a shared space.")
        return p

    # Service.__init__ sets these; in a space they are always the acting person's.
    @property
    def ai_meter(self):
        return self._acting().ai_meter

    @ai_meter.setter
    def ai_meter(self, _value):
        pass

    @property
    def ai_limit(self):
        return self._acting().ai_limit

    @ai_limit.setter
    def ai_limit(self, _value):
        pass

    def comfy_provider(self):
        return self._acting().comfy_provider()


class SpaceStore:
    """/config/auth/spaces.json: {"spaces": {id: {"name", "created", "quota_mb", "members":
    {uid: {"role", "added"}}}}}. One owner per space."""

    def __init__(self, auth_dir):
        self.path = os.path.join(auth_dir, "spaces.json")
        self.lock = threading.RLock()

    def _load(self):
        d = read_json(self.path, None) or {}
        d.setdefault("spaces", {})
        return d

    def _save(self, d):
        write_json(self.path, d, mode=0o600)

    @staticmethod
    def _now():
        return dt.datetime.now().isoformat(timespec="seconds")

    @staticmethod
    def _name(name):
        name = " ".join((name or "").split())[:60]
        if not name:
            raise ValueError("Give the space a name")
        return name

    def all(self):
        return self._load()["spaces"]

    def get(self, sid):
        if not ID_RE.match(sid or ""):
            return None
        return self._load()["spaces"].get(sid)

    def role(self, sid, uid):
        sp = self.get(sid)
        m = (sp or {}).get("members", {}).get(uid)
        return (sp, m["role"]) if m else (None, None)

    def of(self, uid):
        """[(id, space, role)] for one person, by name."""
        out = [(k, sp, sp["members"][uid]["role"]) for k, sp in self.all().items() if uid in sp["members"]]
        return sorted(out, key=lambda t: t[1]["name"].casefold())

    def create(self, name, uid):
        sid = uuid.uuid4().hex[:12]
        with self.lock:
            d = self._load()
            d["spaces"][sid] = {"name": self._name(name), "created": self._now(), "quota_mb": None,
                                "members": {uid: {"role": "owner", "added": self._now()}}}
            self._save(d)
        return sid

    def _edit(self, sid, fn):
        with self.lock:
            d = self._load()
            sp = d["spaces"].get(sid)
            if sp is None:
                raise KeyError("No such space")
            out = fn(sp)
            self._save(d)
            return out

    def rename(self, sid, name):
        name = self._name(name)
        return self._edit(sid, lambda sp: sp.update(name=name) or sp)

    def set_quota(self, sid, quota_mb):
        """quota_mb: storage in MB for this space; None goes back to the default."""
        return self._edit(sid, lambda sp: sp.update(quota_mb=None if quota_mb is None else max(0, int(quota_mb))) or sp)

    def add(self, sid, uid, role):
        if role not in ("editor", "reviewer"):
            raise ValueError("New members are editors or reviewers")

        def fn(sp):
            if uid in sp["members"]:
                raise ValueError("They're already in this space")
            sp["members"][uid] = {"role": role, "added": self._now()}
            return sp
        return self._edit(sid, fn)

    def set_role(self, sid, uid, role):
        """Change a member's role. Making someone the owner hands the space over: the old
        owner becomes an editor."""
        if role not in ROLES:
            raise ValueError("Unknown role")

        def fn(sp):
            m = sp["members"].get(uid)
            if m is None:
                raise KeyError("They're not in this space")
            if m["role"] == "owner" and role != "owner":
                raise ValueError("Make someone else the owner first")
            if role == "owner":
                for other in sp["members"].values():
                    if other["role"] == "owner":
                        other["role"] = "editor"
            m["role"] = role
            return sp
        return self._edit(sid, fn)

    def remove(self, sid, uid):
        def fn(sp):
            m = sp["members"].get(uid)
            if m is None:
                raise KeyError("They're not in this space")
            if m["role"] == "owner":
                raise ValueError("The owner can't leave: make someone else the owner, or delete the space")
            del sp["members"][uid]
            return sp
        return self._edit(sid, fn)

    def delete(self, sid):
        with self.lock:
            d = self._load()
            if d["spaces"].pop(sid, None) is None:
                raise KeyError("No such space")
            self._save(d)

    def forget_user(self, uid):
        """Someone's account is going: take them out of every space. A space they own goes to
        an editor (else a reviewer); one with nobody else in it is deleted.
        Returns ([spaces they were in], [spaces deleted])."""
        member, gone = [], []
        with self.lock:
            d = self._load()
            for sid, sp in list(d["spaces"].items()):
                m = sp["members"].pop(uid, None)
                if m is None:
                    continue
                member.append(sid)
                if m["role"] == "owner":
                    rest = sorted(sp["members"].items(), key=lambda kv: (kv[1]["role"] != "editor", kv[1]["added"]))
                    if rest:
                        rest[0][1]["role"] = "owner"
                    else:
                        del d["spaces"][sid]
                        gone.append(sid)
            self._save(d)
        return member, gone


class SpaceIn(BaseModel):
    name: str = Field(max_length=60)


class SwitchIn(BaseModel):
    id: str | None = Field(None, max_length=12)


class MemberIn(BaseModel):
    email: str = Field(max_length=254)
    role: str = "editor"


class RoleIn(BaseModel):
    role: str


class DeleteIn(BaseModel):
    name: str = Field(max_length=60)


class QuotaIn(BaseModel):
    quota_mb: int | None = Field(None, ge=-1, le=1024 * 1024)


def install(app, auth, services, current_user):
    """The /spaces page's API, and the admin's view of spaces. Called from accounts.install."""
    store = services.spaces

    def me():
        return current_user()

    def mine(sid, owner=False):
        sp, role = store.role(sid, me()["id"])
        if sp is None:
            raise KeyError("No such space")
        if owner and role != "owner":
            raise PermissionError("Only the space's owner can do that.")
        return sp, role

    def view(sid, sp, role):
        users = auth.users()
        members = sorted(
            ({"id": uid, "name": (users.get(uid) or {}).get("name", "Someone"),
              "email": (users.get(uid) or {}).get("email", "") if role == "owner" else "",
              "role": m["role"], "role_label": ROLE_LABELS[m["role"]], "you": uid == me()["id"]}
             for uid, m in sp["members"].items()),
            key=lambda m: (ROLES.index(m["role"]), m["name"].casefold()))
        return {"id": sid, "name": sp["name"], "role": role, "role_label": ROLE_LABELS[role],
                "members": members, "used": services.space_used(sid),
                "quota_mb": services.space_quota(sp)}

    def switch_cookie(resp, request, sid):
        if sid:
            resp.set_cookie(SPACE_COOKIE, sid, max_age=400 * 86400, httponly=True, samesite="lax",
                            secure=request.url.scheme == "https", path="/")
        else:
            resp.delete_cookie(SPACE_COOKIE, path="/")
        return resp

    @app.get("/api/spaces")
    def my_spaces():
        cur = current_space_id_of_request()
        return {"spaces": [{"id": k, "name": sp["name"], "role": r, "role_label": ROLE_LABELS[r],
                            "members": len(sp["members"])} for k, sp, r in store.of(me()["id"])],
                "current": cur}

    def current_space_id_of_request():
        s = current_space()
        return s["id"] if s else None

    @app.post("/api/spaces", status_code=201)
    def create_space(body: SpaceIn, request: Request):
        sid = store.create(body.name, me()["id"])
        sp, role = store.role(sid, me()["id"])
        return switch_cookie(JSONResponse(view(sid, sp, role), 201), request, sid)

    @app.post("/api/spaces/switch")
    def switch(body: SwitchIn, request: Request):
        if body.id:
            mine(body.id)
        return switch_cookie(JSONResponse({"ok": True, "current": body.id or None}), request, body.id)

    @app.get("/api/spaces/{sid}")
    def get_space(sid: str):
        sp, role = mine(sid)
        return view(sid, sp, role)

    @app.put("/api/spaces/{sid}")
    def rename_space(sid: str, body: SpaceIn):
        mine(sid, owner=True)
        store.rename(sid, body.name)
        return get_space(sid)

    @app.post("/api/spaces/{sid}/members", status_code=201)
    def add_member(sid: str, body: MemberIn):
        mine(sid, owner=True)
        email = body.email.strip().lower()
        uid = next((k for k, u in auth.users().items() if u["email"] == email and not u.get("disabled")), None)
        if uid is None:
            raise ValueError("Nobody here signs in with that email address. Ask the admin to invite them to "
                             "Paper Folk first, then add them.")
        store.add(sid, uid, body.role)
        return get_space(sid)

    @app.put("/api/spaces/{sid}/members/{uid}")
    def set_member_role(sid: str, uid: str, body: RoleIn):
        mine(sid, owner=True)
        if uid == me()["id"]:
            raise ValueError("To give up being the owner, make someone else the owner")
        store.set_role(sid, uid, body.role)
        return get_space(sid)

    @app.delete("/api/spaces/{sid}/members/{uid}")
    def remove_member(sid: str, uid: str, request: Request):
        """The owner removes someone, or someone leaves. Their photos stay in the space."""
        if uid != me()["id"]:
            mine(sid, owner=True)
        else:
            mine(sid)
        store.remove(sid, uid)
        resp = JSONResponse({"ok": True})
        if uid == me()["id"] and current_space_id_of_request() == sid:
            switch_cookie(resp, request, None)
        return resp

    @app.delete("/api/spaces/{sid}")
    def delete_space(sid: str, body: DeleteIn, request: Request):
        sp, _ = mine(sid, owner=True)
        if " ".join(body.name.split()).casefold() != sp["name"].casefold():
            raise ValueError("Type the space's name to confirm")
        store.delete(sid)
        services.forget_space(sid, delete_data=True)
        return switch_cookie(JSONResponse({"ok": True}), request, None)

    # -- the admin ------------------------------------------------------------- #
    @app.get("/api/admin/spaces")
    def admin_spaces():
        users = auth.users()
        rows = []
        for sid, sp in sorted(store.all().items(), key=lambda kv: kv[1]["name"].casefold()):
            owner = next((uid for uid, m in sp["members"].items() if m["role"] == "owner"), None)
            rows.append({"id": sid, "name": sp["name"], "owner": (users.get(owner) or {}).get("name", ""),
                         "members": len(sp["members"]), "used": services.space_used(sid),
                         "quota_mb": services.space_quota(sp), "custom_quota": sp.get("quota_mb") is not None})
        return {"spaces": rows, "default_quota_mb": auth.policy().get("space_quota_mb", DEFAULT_SPACE_QUOTA_MB)}

    @app.put("/api/admin/spaces/{sid}")
    def admin_space_quota(sid: str, body: QuotaIn):
        store.set_quota(sid, None if body.quota_mb is None or body.quota_mb < 0 else body.quota_mb)
        return admin_spaces()

    @app.delete("/api/admin/spaces/{sid}")
    def admin_delete_space(sid: str):
        store.delete(sid)
        services.forget_space(sid, delete_data=True)
        return {"ok": True}


def space_dirs(root_paths, sid):
    return (os.path.join(root_paths.config, "spaces", sid), os.path.join(root_paths.output, "spaces", sid))


def remove_dirs(dirs):
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)

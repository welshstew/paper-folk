"""Sign-in and per-person data for a public Paper Folk (PAPER_FOLK_MODE=public; see auth.py).

In local mode nothing here runs: the app has one Service, as before.

In public mode every request needs a session. Each person gets a Service of their own,
with their data in /config/users/<id> and /output/users/<id>; the first admin keeps the
install's own /config, so an install that was local keeps its calendars when it goes public.
The routes use a ServiceProxy, which hands each request the signed-in person's Service.
"""

from __future__ import annotations

import contextvars
import logging
import os
import secrets
import shutil
import threading
import urllib.parse

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from .auth import COOKIE, AuthStore, check_public_url, mode
from .oidc import PROVIDERS, OIDC, STATE_COOKIE, OIDCError
from .ai_usage import AIMeter
from .config import Paths, write_json
from . import spaces as sp_mod
from .review import ReviewStore
from . import activity as act
from .. import netguard
from .spaces import SPACE_COOKIE, SpaceStore, _person, _space, personal_path, refusal

log = logging.getLogger("paperfolk.auth")

_service = contextvars.ContextVar("paperfolk_service", default=None)
_user = contextvars.ContextVar("paperfolk_user", default=None)

# Open without signing in.
OPEN = ("/static/", "/healthz", "/login", "/setup", "/invite/", "/api/auth/")
# Only for the first admin: the AI providers and ComfyUI are theirs, set up for everyone.
ROOT_ONLY = ("/api/ai/providers", "/api/comfyui", "/api/admin/signin")
ADMIN_ONLY = ("/admin", "/api/admin/")


def svc_now():
    """The signed-in person's Service, for routes defined here."""
    return _service.get()


def current_user():
    """{"id", "name", "email", "role", "root"} of the signed-in person, or None (local mode)."""
    return _user.get()


class ServiceProxy:
    """Stands in for the Service in the routes: each request gets its person's own."""

    def __init__(self, default):
        object.__setattr__(self, "_default", default)

    def __getattr__(self, name):
        return getattr(_service.get() or self._default, name)

    def __setattr__(self, name, value):
        setattr(_service.get() or self._default, name, value)


class Services:
    """One Service per person, made the first time they need it."""

    def __init__(self, root, auth, make):
        self.root, self.auth, self.make = root, auth, make
        self.lock = threading.Lock()
        self.by_user = {}       # id -> (Service, environ dict)
        self.by_space = {}      # space id -> (Service, environ dict)
        self.spaces = SpaceStore(auth.dir)

    def rules(self):
        p = self.auth.policy()
        return {"sources": p["sources_for_users"], "ai": p["ai_for_users"], "own_keys": p["own_ai_keys"],
                "check_url": lambda url: check_public_url(url, p["allowed_hosts"])}

    def dirs(self, uid):
        return (os.path.join(self.root.paths.config, "users", uid), os.path.join(self.root.paths.output, "users", uid))

    def for_user(self, uid, u):
        if u.get("root"):
            return self.root
        with self.lock:
            got = self.by_user.get(uid)
            if got is None:
                config, output = self.dirs(uid)
                fresh = not os.path.exists(os.path.join(config, "settings.json"))
                env = {}
                svc = self.make(Paths(config, output), env, self.root, self.rules)
                if fresh:   # a new person starts with uploads: nothing to connect
                    write_json(svc.paths.settings, {"source": self.rules()["sources"][0]}, mode=0o600)
                got = self.by_user[uid] = (svc, env)
            svc, env = got
        env["UPLOAD_QUOTA_MB"] = str(u.get("quota_mb", 0))     # the admin may have changed it
        svc.ai_limit = self.ai_limit(u)
        return svc

    # -- shared spaces (spaces.py) ------------------------------------------ #
    def space_rules(self):
        return {**self.rules(), "sources": ["uploads"]}     # a space keeps its own photos

    def space_quota(self, sp):
        q = sp.get("quota_mb")
        return int(q) if q is not None else int(self.auth.policy().get("space_quota_mb", sp_mod.DEFAULT_SPACE_QUOTA_MB))

    def for_space(self, sid, sp):
        with self.lock:
            got = self.by_space.get(sid)
            if got is None:
                config, output = sp_mod.space_dirs(self.root.paths, sid)
                fresh = not os.path.exists(os.path.join(config, "settings.json"))
                env = {}
                svc = self.make(Paths(config, output), env, self.root, self.space_rules, space_id=sid)
                svc.member_names = lambda: {k: u["name"] for k, u in self.auth.users().items()}
                if fresh:
                    write_json(svc.paths.settings, {"source": "uploads"}, mode=0o600)
                got = self.by_space[sid] = (svc, env)
            svc, env = got
        env["UPLOAD_QUOTA_MB"] = str(self.space_quota(sp))
        return svc

    def activity(self, sid):
        return act.ActivityStore(sp_mod.space_dirs(self.root.paths, sid)[0])

    def space_used(self, sid):
        root = os.path.join(sp_mod.space_dirs(self.root.paths, sid)[0], "uploads", "photos")
        try:
            return sum(e.stat().st_size for e in os.scandir(root) if e.is_file())
        except FileNotFoundError:
            return 0

    def forget_space(self, sid, delete_data=False):
        with self.lock:
            self.by_space.pop(sid, None)
        if delete_data:
            sp_mod.remove_dirs(sp_mod.space_dirs(self.root.paths, sid))

    def leave_all_spaces(self, uid):
        """Their account is going: out of every space, and the photos they added go too."""
        member, gone = self.spaces.forget_user(uid)
        for sid in gone:
            self.forget_space(sid, delete_data=True)
        for sid in member:
            if sid in gone:
                continue
            sp = self.spaces.get(sid)
            if sp is None:
                continue
            try:
                self.for_space(sid, sp).remove_uploads_by(uid)
                ReviewStore(sp_mod.space_dirs(self.root.paths, sid)[0]).forget_user(uid)
                self.activity(sid).forget_user(uid)
            except Exception:  # noqa: BLE001 - the account goes regardless; log it
                log.exception("Couldn't remove %s's photos and comments from space %s", uid, sid)

    def ai_limit(self, u):
        if u.get("root"):
            return 0
        return u["ai_limit"] if u.get("ai_limit") is not None else self.auth.policy()["ai_monthly_limit"]

    def ai_used(self, uid, u):
        if u.get("root"):
            return AIMeter(self.root.paths.config).used()
        return AIMeter(self.dirs(uid)[0]).used()

    def forget(self, uid, delete_data=False):
        with self.lock:
            self.by_user.pop(uid, None)
        if delete_data:
            for d in self.dirs(uid):
                shutil.rmtree(d, ignore_errors=True)

    def used(self, uid, u):
        """Bytes of uploaded photos the person keeps."""
        root = os.path.join(self.root.paths.config if u.get("root") else self.dirs(uid)[0], "uploads", "photos")
        try:
            return sum(e.stat().st_size for e in os.scandir(root) if e.is_file())
        except FileNotFoundError:
            return 0


SECRET_WORDS = ("key", "password", "secret", "token")
# Never in anyone's download: other people's folders, and shared spaces (not one person's).
SKIP_DIRS = {"cache", "auth", "users", "spaces"}


def _redacted(obj, secret=False):
    """Settings without keys and passwords: a download may be passed on. A birthday
    calendar's address is its password (anyone with it can read the calendar), so it goes too."""
    if isinstance(obj, dict):
        return {k: ("" if (secret or any(w in k.lower() for w in SECRET_WORDS)) and isinstance(v, str)
                    else _redacted(v, secret or k == "ics"))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redacted(v) for v in obj]
    return obj


def write_data_zip(dest, config_dir, output_dir, about):
    """Everything a person keeps, as a zip: config (calendars, cards, birthdays, uploads,
    settings without secrets) and exports. The first admin's skips other people's folders."""
    import json
    import zipfile
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        z.writestr("README.txt", about)
        for top, prefix in ((config_dir, "config"), (output_dir, "exports")):
            for dirpath, dirs, files in os.walk(top):
                rel = os.path.relpath(dirpath, top)
                if rel == ".":
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                dirs.sort()
                for name in sorted(files):
                    path = os.path.join(dirpath, name)
                    arc = os.path.normpath(os.path.join(prefix, rel, name))
                    if name.endswith((".tmp", ".lock")) or os.path.islink(path):
                        continue
                    if name.endswith(".json") and name.startswith(("settings", "providers")):
                        try:
                            with open(path, encoding="utf-8") as fh:
                                z.writestr(arc, json.dumps(_redacted(json.load(fh)), indent=1))
                        except (OSError, ValueError):
                            pass
                        continue
                    stored = name.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".pdf", ".zip", ".heic"))
                    z.write(path, arc, compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)


class OwnKeyIn(BaseModel):
    api_key: str | None = Field(None, max_length=400)
    model: str | None = Field(None, max_length=80)
    enabled: bool | None = None


class DeleteMeIn(BaseModel):
    email: str = Field(max_length=254)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class SetupIn(BaseModel):
    token: str = Field(max_length=100)
    name: str = Field(max_length=80)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class InviteIn(BaseModel):
    token: str = Field(max_length=100)
    password: str = Field(max_length=200)


class PasswordIn(BaseModel):
    old: str | None = Field(None, max_length=200)
    new: str = Field(max_length=200)


class UserIn(BaseModel):
    name: str | None = Field(None, max_length=80)
    email: str | None = Field(None, max_length=254)
    role: str | None = None
    quota_mb: int | None = Field(None, ge=0, le=1024 * 1024)
    disabled: bool | None = None
    ai_limit: int | None = Field(None, ge=-1, le=100000)


class SignInProviderIn(BaseModel):
    client_id: str | None = Field(None, max_length=400)
    client_secret: str | None = Field(None, max_length=400)
    issuer: str | None = Field(None, max_length=400)
    name: str | None = Field(None, max_length=40)
    trust_email: bool | None = None
    enabled: bool | None = None


def safe_next(n):
    """Only a path on this site: never send someone on to another one after signing in."""
    n = n or "/"
    # Browsers drop tabs and newlines in a URL and read "\" as "/", so "/\t/evil.example"
    # would go off-site: refuse any whitespace or control character, and any backslash.
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in n):
        return "/"
    parts = urllib.parse.urlsplit(n)
    if parts.scheme or parts.netloc or not n.startswith("/") or n.startswith("//"):
        return "/"
    return n


class PolicyIn(BaseModel):
    default_quota_mb: int | None = Field(None, ge=0, le=1024 * 1024)
    space_quota_mb: int | None = Field(None, ge=0, le=1024 * 1024)
    ai_for_users: bool | None = None
    own_ai_keys: bool | None = None
    ai_monthly_limit: int | None = Field(None, ge=0, le=100000)
    sources_for_users: list[str] | None = Field(None, max_length=10)
    allowed_hosts: list[str] | None = Field(None, max_length=50)
    session_days: int | None = Field(None, ge=1, le=365)
    invite_days: int | None = Field(None, ge=1, le=365)
    support_url: str | None = Field(None, max_length=300)


def install(app, root, make, environ=None):
    """Set up public mode, if PAPER_FOLK_MODE=public. Returns the object the routes should
    use as their Service: the root Service itself in local mode, else a ServiceProxy.
    make(paths, environ, shared, rules) builds a person's Service."""
    m = mode(environ)
    app.state.mode = m
    if m != "public":
        return root
    auth = AuthStore(root.paths.config)
    services = Services(root, auth, make)
    oidc = OIDC(auth, environ)
    app.state.auth, app.state.services, app.state.oidc = auth, services, oidc
    errors = {}     # short id -> message, for the sign-in page after a provider sends people back
    token = auth.setup_token()
    if token:
        log.warning("Paper Folk is public and has no admin yet. Open /setup?token=%s on this server "
                    "to create the admin account. The link works once.", token)
        app.state.setup_token = token        # tests read it; it's also in the log

    def cookie_secure(request):
        return request.url.scheme == "https"

    def set_cookie(resp, request, token):
        resp.set_cookie(COOKIE, token, max_age=auth.policy()["session_days"] * 86400, httponly=True,
                        samesite="lax", secure=cookie_secure(request), path="/")
        return resp

    def ip(request):
        return request.client.host if request.client else ""

    @app.middleware("http")
    async def sign_in_first(request: Request, call_next):
        path = request.url.path
        # Changes only from Paper Folk's own pages: browsers send Origin with every
        # cross-site POST/PUT/DELETE, and the cookie is SameSite=Lax as well.
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urllib.parse.urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"error": "That request came from another site.", "code": "forbidden"}, 403)
            if not origin and request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"error": "That request came from another site.", "code": "forbidden"}, 403)
        if any(path == p.rstrip("/") or path.startswith(p) for p in OPEN):
            return await call_next(request)
        uid, u = auth.session_user(request.cookies.get(COOKIE))
        if not uid:
            if path.startswith("/api/") or path.startswith("/img/"):
                return JSONResponse({"error": "Sign in first.", "code": "signed_out"}, 401)
            nxt = urllib.parse.quote(path + (("?" + request.url.query) if request.url.query else ""), safe="")
            return RedirectResponse(f"/login?next={nxt}", status_code=303)
        is_admin, is_root = u["role"] == "admin", bool(u.get("root"))
        if (any(path.startswith(p) for p in ADMIN_ONLY) and not is_admin) or \
                (any(path.startswith(p) for p in ROOT_ONLY) and not is_root):
            if path.startswith("/api/"):
                return JSONResponse({"error": "Only the admin can do that.", "code": "forbidden"}, 403)
            return RedirectResponse("/", status_code=303)
        person = services.for_user(uid, u)
        svc, space = person, None
        sid = request.cookies.get(SPACE_COOKIE)
        if sid:
            sp, role = services.spaces.role(sid, uid)
            if sp is not None:
                space = {"id": sid, "name": sp["name"], "role": role, "role_label": sp_mod.ROLE_LABELS[role]}
                if not personal_path(path):
                    why = refusal(role, request.method, path)
                    if why:
                        return JSONResponse({"error": why, "code": "forbidden"}, 403)
                    svc = services.for_space(sid, sp)
        tokens = [(_service, _service.set(svc)), (_person, _person.set(person)), (_space, _space.set(space)),
                  (_user, _user.set({"id": uid, "name": u["name"], "email": u["email"], "role": u["role"],
                                     "root": is_root}))]
        if not is_root or svc is not person:
            # Addresses people typed in (their photo server, contacts, calendars) must not
            # reach the server's own network, whatever they redirect or resolve to.
            tokens.append((netguard._allowed, netguard.restrict(auth.policy()["allowed_hosts"])))
        try:
            if svc is person:
                return await call_next(request)
            # In a space: refuse an edit to something someone else changed since the page was drawn,
            # and note what this request changed, for everyone's "What's new" and live pages.
            store = services.activity(space["id"])
            target = act.conflict_target(request.method, path)
            seen = request.headers.get(act.SEEN_HEADER, "")
            if target and seen.isdigit():
                e = store.conflict(uid, target, int(seen))
                if e:
                    who = (auth.users().get(e["by"]) or {}).get("name", "Someone")
                    return JSONResponse({"error": f"{who} {e['text']} {act.ago(e['at'])}. Reload to see it, "
                                                  "then make your change.", "code": "changed"}, 409)
            what = act.describe(request.method, path, svc)
            resp = await call_next(request)
            if what and resp.status_code < 400:
                resp.headers["X-PF-Seq"] = str(store.record(uid, *what))
            return resp
        finally:
            for var, tok in reversed(tokens):
                var.reset(tok)

    # -- signing in ------------------------------------------------------------ #
    @app.post("/api/auth/login")
    def login(body: LoginIn, request: Request):
        try:
            uid = auth.sign_in(body.email, body.password, ip(request))
        except PermissionError as e:
            return JSONResponse({"error": str(e), "code": "bad_login"}, 401)
        return set_cookie(JSONResponse({"ok": True}), request, auth.start_session(uid, ip(request)))

    @app.post("/api/auth/logout")
    def logout(request: Request):
        auth.end_session(request.cookies.get(COOKIE))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    @app.post("/api/auth/setup")
    def setup(body: SetupIn, request: Request):
        try:
            uid = auth.create_first_admin(body.token, body.name, body.email, body.password)
        except PermissionError as e:
            return JSONResponse({"error": str(e), "code": "forbidden"}, 403)
        app.state.setup_token = None
        return set_cookie(JSONResponse({"ok": True}), request, auth.start_session(uid, ip(request)))

    @app.post("/api/auth/invite")
    def accept(body: InviteIn, request: Request):
        try:
            uid = auth.accept_invite(body.token, body.password)
        except PermissionError as e:
            return JSONResponse({"error": str(e), "code": "forbidden"}, 403)
        return set_cookie(JSONResponse({"ok": True}), request, auth.start_session(uid, ip(request)))

    # -- Google and OpenID Connect ----------------------------------------------- #
    def base(request):
        return str(request.base_url).rstrip("/")

    def back_with(message):
        k = secrets.token_urlsafe(8)
        if len(errors) > 500:
            errors.clear()
        errors[k] = message
        return RedirectResponse(f"/login?error={k}", status_code=303)

    app.state.signin_error = lambda k: errors.pop(k, None) if k else None

    @app.get("/api/auth/oidc/{name}/start")
    def oidc_start(name: str, request: Request, next: str = "/", invite: str | None = None):
        if name not in PROVIDERS:
            return back_with("That way of signing in isn't set up.")
        try:
            state, url = oidc.start(name, base(request), safe_next(next), invite)
        except OIDCError as e:
            log.warning("Sign-in with %s didn't start: %s", name, e)
            return back_with(str(e))
        resp = RedirectResponse(url, status_code=303)
        resp.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
                        secure=cookie_secure(request), path="/api/auth/oidc")
        return resp

    @app.get("/api/auth/oidc/{name}/callback")
    def oidc_callback(name: str, request: Request, state: str = "", code: str = "", error: str = ""):
        if name not in PROVIDERS:
            return back_with("That way of signing in isn't set up.")
        if error:
            return back_with("Signing in was cancelled." if error == "access_denied"
                             else f"The sign-in provider said no ({error[:60]}).")
        try:
            claims, pending = oidc.finish(name, state, code, request.cookies.get(STATE_COOKIE))
            uid, _u = oidc.match(name, claims, pending.get("invite"))
        except OIDCError as e:
            log.info("Sign-in with %s refused: %s", name, e)
            return back_with(str(e))
        resp = RedirectResponse(pending.get("next") or "/", status_code=303)
        resp.delete_cookie(STATE_COOKIE, path="/api/auth/oidc")
        return set_cookie(resp, request, auth.start_session(uid, ip(request)))

    @app.get("/api/admin/signin")
    def signin_providers(request: Request):
        return {"providers": [oidc.public(n, base(request)) for n in PROVIDERS]}

    @app.put("/api/admin/signin/{name}")
    def save_signin_provider(name: str, body: SignInProviderIn, request: Request):
        oidc.save(name, body.model_dump(exclude_unset=True))
        return oidc.public(name, base(request))

    @app.post("/api/admin/signin/{name}/check")
    def check_signin_provider(name: str):
        if name not in PROVIDERS:
            raise KeyError("No such sign-in provider")
        try:
            return {"ok": True, "message": oidc.check(name)}
        except OIDCError as e:
            return {"ok": False, "message": str(e)}

    @app.delete("/api/account/links/{name}")
    def unlink(name: str):
        oidc.unlink(current_user()["id"], name)
        return {"ok": True}

    # -- people's own AI keys -------------------------------------------------- #
    @app.put("/api/account/ai/{name}")
    def save_own_key(name: str, body: OwnKeyIn):
        return svc_now().settings.save_own_ai(name, api_key=body.api_key, model=body.model, enabled=body.enabled)

    @app.delete("/api/account/ai/{name}")
    def remove_own_key(name: str):
        return svc_now().settings.save_own_ai(name, remove=True)

    @app.post("/api/account/ai/{name}/test")
    def test_own_key(name: str):
        return svc_now().test_own_ai_key(name)

    @app.get("/api/account/data")
    def my_data():
        """Download everything of yours, as a zip."""
        import datetime as dt
        import tempfile
        from starlette.background import BackgroundTask
        from fastapi.responses import FileResponse
        me = current_user()
        u = auth.user(me["id"])
        if u.get("root"):
            config, output = root.paths.config, root.paths.output
        else:
            config, output = services.dirs(me["id"])
        fd, tmp = tempfile.mkstemp(prefix="paperfolk-", suffix=".zip")
        os.close(fd)
        try:
            write_data_zip(tmp, config, output, (
                f"Paper Folk: everything kept for {u['name']} ({u['email']}), {dt.date.today().isoformat()}.\n\n"
                "config/   calendars, cards, birthdays, groups, uploaded photos (uploads/photos) and\n"
                "          their names and faces (uploads/library.json). Settings have no keys or passwords.\n"
                "exports/  the PDFs and images you exported.\n"))
        except Exception:
            os.remove(tmp)
            raise
        name = f"paper-folk-{dt.date.today().isoformat()}.zip"
        return FileResponse(tmp, filename=name, media_type="application/zip",
                            background=BackgroundTask(os.remove, tmp))

    @app.delete("/api/account")
    def delete_me(body: DeleteMeIn, request: Request):
        """Delete your own account and everything of yours. The first admin can't."""
        me = current_user()
        if me["root"]:
            raise ValueError("The first admin's account can't be deleted: it holds this Paper Folk's own data")
        if body.email.strip().lower() != me["email"]:
            raise ValueError("Type your email address to confirm")
        services.leave_all_spaces(me["id"])
        auth.delete_user(me["id"])
        services.forget(me["id"], delete_data=True)
        log.info("%s deleted their own account", me["id"])
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    @app.put("/api/account/password")
    def password(body: PasswordIn):
        me = current_user()
        try:
            auth.change_password(me["id"], body.old, body.new)
        except PermissionError as e:
            return JSONResponse({"error": str(e), "code": "forbidden"}, 403)
        return {"ok": True}

    # -- the admin ----------------------------------------------------------- #
    def invite_url(request, token):
        return str(request.base_url).rstrip("/") + f"/invite/{token}"

    def user_rows():
        return [{**auth.public_user(k, u), "used": services.used(k, u), "ai_used": services.ai_used(k, u),
                 "ai_allowance": services.ai_limit(u)} for k, u in
                sorted(auth.users().items(), key=lambda kv: (not kv[1].get("root"), kv[1]["name"].casefold()))]

    @app.get("/api/admin/users")
    def admin_users():
        return {"users": user_rows(), "policy": auth.policy()}

    @app.post("/api/admin/users", status_code=201)
    def admin_add(body: UserIn, request: Request):
        uid, token = auth.add_user(body.name or "", body.email or "", body.role or "user", body.quota_mb)
        return {"user": auth.public_user(uid, auth.user(uid)), "invite_url": invite_url(request, token)}

    def not_the_first_admin(uid):
        """Other admins can't change, re-invite or delete the first admin's account: a new
        invite link would let them set its password and take it over."""
        if (auth.user(uid) or {}).get("root") and not current_user().get("root"):
            raise PermissionError("Only the first admin can change the first admin's account.")

    @app.put("/api/admin/users/{uid}")
    def admin_update(uid: str, body: UserIn):
        not_the_first_admin(uid)
        if uid == current_user()["id"] and (body.disabled or (body.role and body.role != "admin")):
            raise ValueError("You can't switch off your own admin account")
        u = auth.update_user(uid, name=body.name, role=body.role, quota_mb=body.quota_mb, disabled=body.disabled,
                             ai_limit=body.ai_limit)
        if u.get("disabled"):
            services.forget(uid)
        return {"user": auth.public_user(uid, u)}

    @app.post("/api/admin/users/{uid}/invite")
    def admin_reinvite(uid: str, request: Request):
        """A new link to set a password: for an invite that ran out, or a forgotten password."""
        not_the_first_admin(uid)
        return {"invite_url": invite_url(request, auth.reinvite(uid))}

    @app.delete("/api/admin/users/{uid}")
    def admin_delete(uid: str, data: bool = True):
        not_the_first_admin(uid)
        if uid == current_user()["id"]:
            raise ValueError("You can't delete your own account here")
        if data:
            services.leave_all_spaces(uid)
        else:
            services.spaces.forget_user(uid)
        auth.delete_user(uid)
        services.forget(uid, delete_data=data)
        return {"ok": True}

    @app.get("/api/admin/policy")
    def admin_policy():
        return auth.policy()

    @app.put("/api/admin/policy")
    def admin_save_policy(body: PolicyIn):
        return auth.save_policy(body.model_dump(exclude_unset=True))

    sp_mod.install(app, auth, services, current_user)

    @app.exception_handler(PermissionError)
    async def _perm(_r: Request, e: PermissionError):
        return JSONResponse({"error": str(e), "code": "forbidden"}, 403)

    return ServiceProxy(root)

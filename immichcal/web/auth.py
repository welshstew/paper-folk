"""Accounts for a public Paper Folk (PAPER_FOLK_MODE=public).

Paper Folk runs in one of two flavours:

* **local** (the default): no sign-in. Whoever opens it is the admin, as on a home server.
* **public**: everyone signs in. Each person has their own calendars, cards, settings and
  uploads; the admin invites people and decides what they may use.

Everything about accounts lives in /config/auth (mode 600 files):

    users.json      {id: User}
    sessions.json   {sha256(token): {"user", "created", "seen", "ip"}}
    policy.json     what the admin allows (POLICY_DEFAULTS)
    setup.json      {"token": sha256} until the first admin exists

User: {"name", "email", "role" ("admin" or "user"), "root" (true for the first admin, whose
data is the install's own /config), "quota_mb", "password" (scrypt, or None), "disabled",
"created", "invite": {"token": sha256, "expires"} or None, "links": {provider: subject}}

Tokens (sessions, invites, the setup link) are random; only their SHA-256 is stored, so a
copy of /config/auth can't be used to sign in. Passwords use scrypt.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import urllib.parse
import uuid

log = logging.getLogger("paperfolk.auth")

MODES = ("local", "public")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
MIN_PASSWORD = 10
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}
COOKIE = "pf_session"
SOURCES_FOR_USERS = ("uploads", "immich", "photoprism", "librephotos")   # never "folder": it reads the server's disk
POLICY_DEFAULTS = {
    "default_quota_mb": 2048,          # photo storage for each new person
    "space_quota_mb": 5120,            # photo storage for each shared space
    "own_ai_keys": True,               # people may add their own cloud AI keys (their own bill)
    "ai_for_users": False,             # people may also use the AI providers the admin set up
    "ai_monthly_limit": 50,            # AI pictures each person may make a month; 0: no limit
    "sources_for_users": ["uploads", "immich", "photoprism", "librephotos"],
    "allowed_hosts": [],               # private-network hosts people may connect to anyway
    "session_days": 30,
    "invite_days": 7,
    "support_url": "",                 # a Buy Me a Coffee (or Ko-fi, ...) page, shown in public mode
}
FAIL_WINDOW, FAIL_LIMIT = 15 * 60, 8     # sign-in attempts per address and per email


def mode(environ=None):
    m = ((environ if environ is not None else os.environ).get("PAPER_FOLK_MODE") or "local").strip().lower()
    if m not in MODES:
        raise ValueError(f"PAPER_FOLK_MODE must be local or public, not {m!r}")
    return m


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _iso(t):
    return t.isoformat(timespec="seconds")


def _sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _write(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def hash_password(password):
    salt = os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, maxmem=128 * 1024 * 1024, dklen=32, **SCRYPT)
    return "scrypt${n}${r}${p}${s}${h}".format(**SCRYPT, s=base64.b64encode(salt).decode(),
                                               h=base64.b64encode(h).decode())


_DUMMY = []


def _dummy_hash():
    """A real scrypt hash of nothing anyone knows, made once."""
    if not _DUMMY:
        _DUMMY.append(hash_password(secrets.token_urlsafe(16)))
    return _DUMMY[0]


def check_password(password, stored):
    try:
        kind, n, r, p, salt, want = (stored or "").split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=128 * 1024 * 1024, dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(want))


def password_problem(password):
    if len(password or "") < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(password) > 200:
        return "That password is too long."
    return None


def clean_email(email):
    e = (email or "").strip().lower()
    if not EMAIL_RE.match(e):
        raise ValueError("That doesn't look like an email address")
    return e


# -------------------------------------------------------------- private addresses
def private_host(host):
    """True if host is, or resolves to, a loopback, private, link-local or reserved address:
    on a public server, people must not make Paper Folk connect into its own network."""
    host = (host or "").strip("[]").lower()
    if not host:
        return True
    if host in ("localhost",) or host.endswith((".local", ".internal", ".lan", ".home.arpa", ".localhost")):
        return True
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError):
        return False            # doesn't resolve: the connection will fail anyway, and say so
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return True
    return False


def check_public_url(url, allowed_hosts=()):
    """Refuse an address on the server's own network (unless the admin allowed that host)."""
    u = (url or "").strip()
    if not u:
        return
    if u.startswith("webcal://"):
        u = "https://" + u[len("webcal://"):]
    host = urllib.parse.urlsplit(u).hostname or ""
    if host.lower() in {h.strip().lower() for h in allowed_hosts if h.strip()}:
        return
    if private_host(host):
        raise PermissionError(f"Paper Folk can't connect to {host or 'that address'}: it's on the server's own "
                              "network. Use an address on the internet, or ask the admin to allow it.")


class AuthStore:
    def __init__(self, config_root):
        self.dir = os.path.join(config_root, "auth")
        self.lock = threading.RLock()
        self._fails = {}           # key -> [times]

    def _p(self, name):
        return os.path.join(self.dir, name)

    # -- policy ---------------------------------------------------------------- #
    def policy(self):
        p = {**POLICY_DEFAULTS, **_read(self._p("policy.json"), {})}
        p["sources_for_users"] = [s for s in p["sources_for_users"] if s in SOURCES_FOR_USERS] or ["uploads"]
        return p

    def save_policy(self, changes):
        with self.lock:
            p = self.policy()
            for k, v in changes.items():
                if k not in POLICY_DEFAULTS or v is None:
                    continue
                if k in ("default_quota_mb", "space_quota_mb"):
                    v = max(0, min(int(v), 1024 * 1024))
                elif k == "ai_monthly_limit":
                    v = max(0, min(int(v), 100000))
                elif k in ("session_days", "invite_days"):
                    v = max(1, min(int(v), 365))
                elif k in ("ai_for_users", "own_ai_keys"):
                    v = bool(v)
                elif k == "sources_for_users":
                    v = [s for s in v if s in SOURCES_FOR_USERS]
                    if not v:
                        raise ValueError("Allow at least one photo source")
                elif k == "support_url":
                    v = str(v).strip()
                    if v and not re.match(r"^https://[^\s<>\"']{4,300}$", v):
                        raise ValueError("The support link must be an https:// address, such as https://buymeacoffee.com/you")
                elif k == "allowed_hosts":
                    v = sorted({h.strip().lower() for h in v if h.strip()})[:50]
                p[k] = v
            _write(self._p("policy.json"), p)
            return p

    # -- users ----------------------------------------------------------------- #
    def users(self):
        return _read(self._p("users.json"), {})

    def _save_users(self, u):
        _write(self._p("users.json"), u)

    def user(self, uid):
        return self.users().get(uid)

    def by_email(self, email):
        e = (email or "").strip().lower()
        return next(((k, u) for k, u in self.users().items() if u["email"] == e), (None, None))

    def has_admin(self):
        return any(u["role"] == "admin" and not u.get("disabled") for u in self.users().values())

    def _new_invite(self, u):
        token = secrets.token_urlsafe(32)
        u["invite"] = {"token": _sha(token),
                       "expires": _iso(_now() + dt.timedelta(days=self.policy()["invite_days"]))}
        return token

    def add_user(self, name, email, role="user", quota_mb=None, root=False):
        """A new person, invited: returns (id, invite token)."""
        name = " ".join((name or "").split())[:80]
        if not name:
            raise ValueError("A person needs a name")
        email = clean_email(email)
        if role not in ("admin", "user"):
            raise ValueError("The role must be admin or user")
        with self.lock:
            users = self.users()
            if any(u["email"] == email for u in users.values()):
                raise ValueError(f"There's already an account for {email}")
            uid = "u" + uuid.uuid4().hex[:15]
            u = {"name": name, "email": email, "role": role, "root": bool(root),
                 "quota_mb": self.policy()["default_quota_mb"] if quota_mb is None else max(0, int(quota_mb)),
                 "password": None, "disabled": False, "created": _iso(_now()), "invite": None, "links": {}}
            token = self._new_invite(u)
            users[uid] = u
            self._save_users(users)
        return uid, token

    def reinvite(self, uid):
        with self.lock:
            users = self.users()
            if uid not in users:
                raise KeyError("No such person")
            token = self._new_invite(users[uid])
            self._save_users(users)
        return token

    def update_user(self, uid, name=None, role=None, quota_mb=None, disabled=None, ai_limit=None):
        """ai_limit: AI pictures a month for this person; -1 goes back to the default."""
        with self.lock:
            users = self.users()
            u = users.get(uid)
            if not u:
                raise KeyError("No such person")
            if name is not None:
                name = " ".join(name.split())[:80]
                if not name:
                    raise ValueError("A person needs a name")
                u["name"] = name
            if role is not None:
                if role not in ("admin", "user"):
                    raise ValueError("The role must be admin or user")
                if u.get("root") and role != "admin":
                    raise ValueError("The first admin stays an admin")
                u["role"] = role
            if quota_mb is not None:
                u["quota_mb"] = max(0, int(quota_mb))
            if ai_limit is not None:
                if int(ai_limit) < 0:
                    u.pop("ai_limit", None)
                else:
                    u["ai_limit"] = min(int(ai_limit), 100000)
            if disabled is not None:
                if u.get("root") and disabled:
                    raise ValueError("The first admin can't be switched off")
                u["disabled"] = bool(disabled)
            self._save_users(users)
            if u["disabled"]:
                self.end_sessions(uid)
            return u

    def delete_user(self, uid):
        with self.lock:
            users = self.users()
            u = users.get(uid)
            if not u:
                raise KeyError("No such person")
            if u.get("root"):
                raise ValueError("The first admin can't be deleted")
            del users[uid]
            self._save_users(users)
            self.end_sessions(uid)
            return u

    # -- invites and passwords --------------------------------------------- #
    def invited(self, token):
        """(id, user) for a live invite, else (None, None)."""
        h = _sha(token or "")
        for k, u in self.users().items():
            inv = u.get("invite")
            if inv and hmac.compare_digest(inv["token"], h) and not u.get("disabled"):
                if dt.datetime.fromisoformat(inv["expires"]) > _now():
                    return k, u
        return None, None

    def accept_invite(self, token, password):
        problem = password_problem(password)
        if problem:
            raise ValueError(problem)
        with self.lock:
            uid, _ = self.invited(token)
            if not uid:
                raise PermissionError("That invite link has expired or was already used. Ask the admin for a new one.")
            users = self.users()
            users[uid]["password"] = hash_password(password)
            users[uid]["invite"] = None
            self._save_users(users)
            self.end_sessions(uid)        # a reset ends the old sessions
            return uid

    def change_password(self, uid, old, new):
        u = self.user(uid)
        if not u or (u.get("password") and not check_password(old or "", u["password"])):
            raise PermissionError("Your current password isn't right")
        problem = password_problem(new)
        if problem:
            raise ValueError(problem)
        with self.lock:
            users = self.users()
            users[uid]["password"] = hash_password(new)
            self._save_users(users)

    def _throttled(self, *keys):
        now = time.time()
        for k in keys:
            recent = [t for t in self._fails.get(k, []) if now - t < FAIL_WINDOW]
            self._fails[k] = recent
            if len(recent) >= FAIL_LIMIT:
                return True
        return False

    def sign_in(self, email, password, ip=""):
        """The user's id for a right email and password. Wrong ones count towards a pause."""
        e = (email or "").strip().lower()
        if self._throttled(f"ip:{ip}", f"email:{e}"):
            raise PermissionError("Too many tries. Wait 15 minutes and try again.")
        uid, u = self.by_email(e)
        # Exactly one scrypt check whatever the account (none, not claimed yet, disabled),
        # so the time taken doesn't tell anyone which emails have accounts.
        stored = (u or {}).get("password") or _dummy_hash()
        ok = check_password(password or "", stored) and bool(u and u.get("password") and not u.get("disabled"))
        if not ok:
            for k in (f"ip:{ip}", f"email:{e}"):
                self._fails.setdefault(k, []).append(time.time())
            raise PermissionError("That email and password don't match an account.")
        return uid

    # -- sessions ----------------------------------------------------------- #
    def _sessions(self):
        return _read(self._p("sessions.json"), {})

    def start_session(self, uid, ip=""):
        token = secrets.token_urlsafe(32)
        with self.lock:
            s = self._sessions()
            now = _iso(_now())
            s[_sha(token)] = {"user": uid, "created": now, "seen": now, "ip": ip[:64]}
            _write(self._p("sessions.json"), s)
        return token

    def session_user(self, token):
        """(id, user) for a live session token, else (None, None). Using a session keeps it alive."""
        if not token:
            return None, None
        h = _sha(token)
        with self.lock:
            s = self._sessions()
            sess = s.get(h)
            if not sess:
                return None, None
            seen = dt.datetime.fromisoformat(sess["seen"])
            u = self.user(sess["user"])
            if not u or u.get("disabled") or _now() - seen > dt.timedelta(days=self.policy()["session_days"]):
                s.pop(h, None)
                _write(self._p("sessions.json"), s)
                return None, None
            if _now() - seen > dt.timedelta(minutes=10):    # don't write on every request
                sess["seen"] = _iso(_now())
                _write(self._p("sessions.json"), s)
            return sess["user"], u

    def end_session(self, token):
        with self.lock:
            s = self._sessions()
            if s.pop(_sha(token or ""), None) is not None:
                _write(self._p("sessions.json"), s)

    def end_sessions(self, uid):
        with self.lock:
            s = self._sessions()
            kept = {k: v for k, v in s.items() if v["user"] != uid}
            if len(kept) != len(s):
                _write(self._p("sessions.json"), kept)

    # -- the first admin ---------------------------------------------------- #
    def setup_token(self):
        """A new one-time link to create the first admin, while there is none. Logged at start."""
        if self.has_admin():
            return None
        token = secrets.token_urlsafe(24)
        with self.lock:
            _write(self._p("setup.json"), {"token": _sha(token), "created": _iso(_now())})
        return token

    def setup_ok(self, token):
        d = _read(self._p("setup.json"), {})
        return bool(token and d.get("token") and not self.has_admin() and hmac.compare_digest(d["token"], _sha(token)))

    def create_first_admin(self, token, name, email, password):
        if not self.setup_ok(token):
            raise PermissionError("That set-up link isn't valid any more. Restart Paper Folk for a new one.")
        problem = password_problem(password)
        if problem:
            raise ValueError(problem)
        with self.lock:
            uid, invite = self.add_user(name, email, role="admin", quota_mb=0, root=True)
            self.accept_invite(invite, password)
            os.remove(self._p("setup.json"))
        return uid

    def public_user(self, uid, u):
        return {"id": uid, "name": u["name"], "email": u["email"], "role": u["role"], "root": bool(u.get("root")),
                "quota_mb": u.get("quota_mb", 0), "disabled": bool(u.get("disabled")),
                "ai_limit": u.get("ai_limit"),
                "created": u.get("created"), "has_password": bool(u.get("password")),
                "invited": bool(u.get("invite")), "links": sorted((u.get("links") or {}).keys())}

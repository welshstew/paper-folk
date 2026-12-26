"""Sign in with Google, or any OpenID Connect provider (Authentik, Authelia, Keycloak, Pocket ID,
Microsoft, ...), on a public Paper Folk.

The authorization code flow with PKCE, state and nonce. The ID token comes straight from the
provider's token endpoint over HTTPS, so (OpenID Connect Core 3.1.3.7) TLS stands in for
checking its signature: no crypto library needed. Its issuer, audience, expiry and nonce are
checked all the same.

Only people the admin has invited can sign in: by a link to their account made earlier, by an
invite link opened first, or by the email the admin invited (when the provider has verified it).

Config: /config/auth/providers.json (mode 600), or env vars, which win:
    google: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
    oidc:   OIDC_NAME, OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET
PUBLIC_URL, if set, is the address people open Paper Folk at (for the redirect URI).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .auth import _read, _write

log = logging.getLogger("paperfolk.auth")

PROVIDERS = {
    "google": {"label": "Google", "issuer": "https://accounts.google.com", "env": "GOOGLE",
               "console": "https://console.cloud.google.com/apis/credentials"},
    "oidc": {"label": "OpenID Connect", "issuer": None, "env": "OIDC", "console": None},
}
PENDING_SECONDS = 600
SKEW = 120
STATE_COOKIE = "pf_oidc"


class OIDCError(Exception):
    """Something the person can be told: why signing in didn't work."""


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def http_json(url, data=None, headers=None, timeout=15):
    """GET (or POST a form) and read JSON. Tests replace this."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return json.loads(r.read(1024 * 1024))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read(65536))
            detail = detail.get("error_description") or detail.get("error") or ""
        except ValueError:
            detail = ""
        raise OIDCError(f"The sign-in provider said no ({e.code}{': ' + str(detail)[:200] if detail else ''})") from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise OIDCError(f"Couldn't reach the sign-in provider ({e})") from e


class OIDC:
    def __init__(self, auth, environ=None):
        self.auth = auth
        self.env = os.environ if environ is None else environ
        self.lock = threading.Lock()
        self.pending = {}       # state -> {...}
        self._disc = {}         # issuer -> (time, document)

    # -- config ----------------------------------------------------------------- #
    def _path(self):
        return os.path.join(self.auth.dir, "providers.json")

    def config(self, name):
        meta = PROVIDERS[name]
        saved = _read(self._path(), {}).get(name, {})
        e = lambda k: (self.env.get(f"{meta['env']}_{k}") or "").strip()
        c = {"client_id": e("CLIENT_ID") or saved.get("client_id", ""),
             "client_secret": e("CLIENT_SECRET") or saved.get("client_secret", ""),
             "issuer": (meta["issuer"] or e("ISSUER") or saved.get("issuer", "")).rstrip("/"),
             "name": (e("NAME") or saved.get("name") or meta["label"])[:40],
             "trust_email": bool(saved.get("trust_email", False)),
             "enabled": bool(saved.get("enabled", True)),
             "from_env": bool(e("CLIENT_ID"))}
        c["ready"] = bool(c["enabled"] and c["client_id"] and c["client_secret"] and c["issuer"])
        return c

    def ready(self):
        """[(name, label)] of the providers people can sign in with."""
        return [(n, self.config(n)["name"]) for n in PROVIDERS if self.config(n)["ready"]]

    def save(self, name, changes):
        if name not in PROVIDERS:
            raise KeyError("No such sign-in provider")
        with self.auth.lock:
            allp = _read(self._path(), {})
            c = allp.setdefault(name, {})
            for k in ("client_id", "client_secret", "issuer", "name"):
                v = changes.get(k)
                if v is None:
                    continue
                v = v.strip()
                if k == "client_secret" and not v:
                    continue                          # blank: keep the saved secret
                if k == "issuer" and v and not v.startswith(("https://", "http://")):
                    raise ValueError("The issuer must be an address, such as https://auth.example.com/application/o/paper-folk/")
                c[k] = v[:400]
            for k in ("trust_email", "enabled"):
                if changes.get(k) is not None:
                    c[k] = bool(changes[k])
            _write(self._path(), allp)
        self._disc.clear()
        return self.public(name)

    def public(self, name, base=""):
        c = self.config(name)
        secret = c["client_secret"]
        return {"name": name, "label": c["name"], "client_id": c["client_id"], "issuer": c["issuer"],
                "has_secret": bool(secret), "secret_masked": ("••••" + secret[-4:]) if len(secret) > 8 else "",
                "trust_email": c["trust_email"], "enabled": c["enabled"], "ready": c["ready"],
                "from_env": c["from_env"], "fixed_issuer": bool(PROVIDERS[name]["issuer"]),
                "console": PROVIDERS[name]["console"], "redirect_uri": self.redirect_uri(base, name)}

    def redirect_uri(self, base, name):
        root = (self.env.get("PUBLIC_URL") or base or "").rstrip("/")
        return f"{root}/api/auth/oidc/{name}/callback"

    # -- the provider ------------------------------------------------------------ #
    def discovery(self, name):
        c = self.config(name)
        if not c["issuer"]:
            raise OIDCError("No issuer address is set for this sign-in provider")
        got = self._disc.get(c["issuer"])
        if got and time.time() - got[0] < 3600:
            return got[1]
        d = http_json(c["issuer"] + "/.well-known/openid-configuration")
        for k in ("authorization_endpoint", "token_endpoint", "issuer"):
            if not isinstance(d.get(k), str):
                raise OIDCError(f"That isn't an OpenID Connect provider: its set-up has no {k}")
        if d["issuer"].rstrip("/") != c["issuer"]:
            raise OIDCError(f"The provider calls itself {d['issuer']}, not {c['issuer']}: use that as the issuer")
        self._disc[c["issuer"]] = (time.time(), d)
        return d

    def check(self, name):
        """For the admin's Check button: can Paper Folk talk to it?"""
        d = self.discovery(name)
        return f"Found {d['issuer']}. People can sign in once you've added the redirect address there."

    # -- signing in -------------------------------------------------------------- #
    def start(self, name, base, next_path="/", invite=None):
        """(state, URL to send the browser to)."""
        c = self.config(name)
        if not c["ready"]:
            raise OIDCError("That way of signing in isn't set up")
        d = self.discovery(name)
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        with self.lock:
            now = time.time()
            self.pending = {k: v for k, v in self.pending.items() if now - v["t"] < PENDING_SECONDS}
            if len(self.pending) > 1000:
                raise OIDCError("Too many people are signing in at once. Try again in a minute.")
            self.pending[state] = {"t": now, "name": name, "nonce": nonce, "verifier": verifier,
                                   "next": next_path, "invite": invite, "redirect": self.redirect_uri(base, name)}
        q = {"response_type": "code", "client_id": c["client_id"], "redirect_uri": self.redirect_uri(base, name),
             "scope": "openid email profile", "state": state, "nonce": nonce,
             "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
        if name == "google":
            q["prompt"] = "select_account"
        sep = "&" if "?" in d["authorization_endpoint"] else "?"
        return state, d["authorization_endpoint"] + sep + urllib.parse.urlencode(q)

    def finish(self, name, state, code, cookie_state):
        """Exchange the code; returns (claims, pending). Raises OIDCError."""
        with self.lock:
            p = self.pending.pop(state or "", None)
        if not p or p["name"] != name or not secrets.compare_digest(cookie_state or "", state or "") \
                or time.time() - p["t"] > PENDING_SECONDS:
            raise OIDCError("That sign-in took too long or was started in another browser. Try again.")
        if not code:
            raise OIDCError("The sign-in provider didn't say who you are")
        c, d = self.config(name), self.discovery(name)
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": p["redirect"],
                "code_verifier": p["verifier"]}
        headers = {}
        methods = d.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if "client_secret_basic" in methods:
            q = urllib.parse.quote
            headers["Authorization"] = "Basic " + base64.b64encode(
                f"{q(c['client_id'], safe='')}:{q(c['client_secret'], safe='')}".encode()).decode()
        else:
            form.update(client_id=c["client_id"], client_secret=c["client_secret"])
        tok = http_json(d["token_endpoint"], data=form, headers=headers)
        claims = self._claims(tok.get("id_token"), c, d, p["nonce"])
        return claims, p

    @staticmethod
    def _claims(id_token, c, d, nonce):
        try:
            _h, payload, _s = (id_token or "").split(".")
            claims = json.loads(_unb64(payload))
        except (ValueError, TypeError) as e:
            raise OIDCError("The sign-in provider sent no ID token") from e
        aud = claims.get("aud")
        auds = aud if isinstance(aud, list) else [aud]
        now = time.time()
        if str(claims.get("iss", "")).rstrip("/") != d["issuer"].rstrip("/"):
            raise OIDCError("That ID token is from another provider")
        if c["client_id"] not in auds or (len(auds) > 1 and claims.get("azp") != c["client_id"]):
            raise OIDCError("That ID token is for another app")
        if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - SKEW:
            raise OIDCError("That ID token has expired. Try again.")
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise OIDCError("That ID token wasn't for this sign-in. Try again.")
        if not claims.get("sub"):
            raise OIDCError("The sign-in provider didn't say who you are")
        return claims

    def match(self, name, claims, invite=None):
        """The invited person these claims are: (id, user). Links the account on first use."""
        c = self.config(name)
        sub = str(claims["sub"])
        email = str(claims.get("email") or "").strip().lower()
        verified = claims.get("email_verified") in (True, "true") or c["trust_email"]
        auth = self.auth
        with auth.lock:
            users = auth.users()
            uid = next((k for k, u in users.items() if (u.get("links") or {}).get(name) == sub), None)
            if uid is None and invite:
                uid = auth.invited(invite)[0]
            if uid is None and email and verified:
                uid = next((k for k, u in users.items() if u["email"] == email), None)
            if uid is None:
                who = f" for {email}" if email else ""
                raise OIDCError(f"There's no Paper Folk account{who}. Ask whoever runs this Paper Folk to invite you"
                                + (" with that email." if email else "."))
            u = users[uid]
            if u.get("disabled"):
                raise OIDCError("Your account is switched off. Ask whoever runs this Paper Folk.")
            other = next((k for k, x in users.items() if k != uid and (x.get("links") or {}).get(name) == sub), None)
            if other:
                raise OIDCError("That account is already used to sign in as someone else here")
            changed = (u.setdefault("links", {}).get(name) != sub) or bool(u.get("invite") and not u.get("password"))
            u["links"][name] = sub
            if not u.get("password"):
                u["invite"] = None          # the invite is used: they sign in this way now
            if changed:
                auth._save_users(users)
        return uid, u

    def unlink(self, uid, name):
        with self.auth.lock:
            users = self.auth.users()
            u = users.get(uid)
            if not u:
                raise KeyError("No such person")
            if name in (u.get("links") or {}):
                if not u.get("password") and len(u["links"]) == 1:
                    raise ValueError("That's the only way to sign in: set a password first")
                del u["links"][name]
                self.auth._save_users(users)
            return u

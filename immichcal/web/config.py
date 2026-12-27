"""Paths, settings (Immich URL / API key) and JSON persistence under /config."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import urllib.parse
from dataclasses import dataclass


@dataclass
class Paths:
    config: str
    output: str

    @classmethod
    def from_env(cls):
        return cls(os.environ.get("CONFIG_DIR", "/config"), os.environ.get("OUTPUT_DIR", "/output"))

    @property
    def settings(self):
        return os.path.join(self.config, "settings.json")

    @property
    def groups(self):
        return os.path.join(self.config, "groups.json")

    @property
    def cache(self):
        return os.path.join(self.config, "cache")

    @property
    def decks(self):
        return os.path.join(self.config, "decks")

    @property
    def projects(self):
        return os.path.join(self.config, "projects")

    def calendar(self, year):
        return os.path.join(self.config, "calendars", f"{int(year)}.json")

    def ensure(self):
        for d in (self.config, self.output, self.cache, os.path.join(self.config, "calendars"),
                  self.decks):
            os.makedirs(d, exist_ok=True)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path, data, mode=None):
    """Atomic write (temp file + rename) so a crash never leaves half a file."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def mask_key(key):
    """Show only the last 4 characters of an API key."""
    if not key:
        return ""
    if len(key) <= 8:
        return "•" * 8
    return "•" * 8 + key[-4:]


class SettingsStore:
    """Immich connection settings. IMMICH_URL / IMMICH_API_KEY env vars take precedence."""

    def __init__(self, paths: Paths, environ=None, shared=None, rules=None):
        self.paths = paths
        self.env = os.environ if environ is None else environ
        self.lock = threading.Lock()
        # On a public server (auth.py), a person's settings sit beside the admin's: "shared" is the
        # admin's store, whose AI set-up they use, and rules() says what the admin allows:
        # {"sources": [kinds], "ai": bool, "check_url": fn(url) raising PermissionError}.
        self.shared = shared
        self.rules = rules
        # In a shared space the AI set-up is the acting person's: ai_from() returns their Service.
        self.ai_from = None

    def _own(self):
        return read_json(self.paths.settings, {})

    def _saved(self):
        s = self._own()
        if self.shared is not None:
            s["ai"] = (self.shared._own().get("ai") or {}) if self.rules()["ai"] else {}
        return s

    def admin(self):
        """May change the AI providers and ComfyUI (local install, or the admin)."""
        return self.shared is None

    def _check_url(self, url):
        if self.rules is not None and url:
            self.rules()["check_url"](url)

    # Where each photo source's address and key come from. Immich keeps its original
    # top-level keys so settings files from before 1.6 still work.
    SOURCES = {
        "immich": {"label": "Immich", "url_env": "IMMICH_URL", "key_env": "IMMICH_API_KEY"},
        "photoprism": {"label": "PhotoPrism", "url_env": "PHOTOPRISM_URL",
                       "key_env": "PHOTOPRISM_APP_PASSWORD"},
        # A folder has a path instead of an address, and no key. "phrase" is how pages
        # name it in a sentence ("photos from your photo folder").
        "folder": {"label": "Folder of photos", "phrase": "your photo folder", "url_env": "PHOTO_FOLDER",
                   "key_env": None, "default_url": "/photos"},
        # LibrePhotos has no API keys: a user name and password.
        "librephotos": {"label": "LibrePhotos", "url_env": "LIBREPHOTOS_URL", "key_env": "LIBREPHOTOS_PASSWORD",
                        "user_env": "LIBREPHOTOS_USER"},
        # Photos uploaded in the browser, kept in Paper Folk's own folder (/config/uploads).
        "uploads": {"label": "Upload to Paper Folk", "phrase": "your uploaded photos", "url_env": "UPLOADS_DIR",
                    "key_env": None},
    }
    # Sources that can take birthdays back (Settings -> Also save birthdays in ...).
    WRITE_BACK = ("immich", "librephotos")

    def source_kind(self, saved=None):
        s = self._saved() if saved is None else saved
        kind = (self.env.get("PHOTO_SOURCE") or s.get("source") or "immich").strip().lower()
        if self.rules is not None:
            allowed = self.rules()["sources"]
            return kind if kind in allowed else allowed[0]
        return kind if kind in self.SOURCES else "immich"

    def _conn(self, s, kind):
        if kind == "immich":
            return {"url": s.get("immich_url", ""), "key": s.get("api_key", ""),
                    "insecure": bool(s.get("insecure", False))}
        c = (s.get("sources") or {}).get(kind) or {}
        return {"url": c.get("url", ""), "key": c.get("key", ""), "insecure": bool(c.get("insecure", False)),
                "user": c.get("user", "")}

    def effective(self):
        """The chosen photo source's connection. The keys keep their Immich names
        (immich_url, api_key) whatever the source, as the rest of the app uses them."""
        s = self._saved()
        kind = self.source_kind(s)
        meta, c = self.SOURCES[kind], self._conn(s, kind)
        url_env = self.env.get(meta["url_env"])
        key_env = self.env.get(meta["key_env"]) if meta["key_env"] else None
        user_env = self.env.get(meta["user_env"]) if meta.get("user_env") else None
        return {
            "source": kind,
            "source_label": meta["label"],
            "source_phrase": meta.get("phrase", meta["label"]),
            "needs_key": bool(meta["key_env"]),
            "source_from_env": bool(self.env.get("PHOTO_SOURCE")),
            "url_env": meta["url_env"],
            "key_env": meta["key_env"],
            "immich_url": url_env or c["url"] or meta.get("default_url", "") or
                          (os.path.join(self.paths.config, "uploads") if kind == "uploads" else ""),
            "upload_quota_mb": self.upload_quota_mb(s),
            "api_key": key_env or c["key"],
            "insecure": c["insecure"],
            "needs_user": bool(meta.get("user_env")),
            "user_env": meta.get("user_env"),
            "user": user_env or c.get("user", ""),
            "user_from_env": bool(user_env),
            # Optional write-back of birthdays (stage G), off by default.
            "can_write_birthdays": kind in self.WRITE_BACK,
            "write_birthdays": kind in self.WRITE_BACK and bool(s.get("write_birthdays")),
            "url_from_env": bool(url_env),
            "key_from_env": bool(key_env),
        }

    def upload_quota_mb(self, saved=None):
        """Photo storage for uploads, in MB (UPLOAD_QUOTA_MB wins; 0 means no limit)."""
        from ..sources.uploads import DEFAULT_QUOTA_MB
        s = self._saved() if saved is None else saved
        for v in (self.env.get("UPLOAD_QUOTA_MB"), s.get("upload_quota_mb")):
            try:
                if v not in (None, ""):
                    return max(0, int(v))
            except (TypeError, ValueError):
                pass
        return DEFAULT_QUOTA_MB

    def public(self):
        """Settings safe to show in the UI / return from the API (key masked)."""
        e = self.effective()
        key = e.pop("api_key")
        # An Immich API key shows its last 4 characters, to tell keys apart; a
        # PhotoPrism app password is a password, so only dots.
        e["api_key_masked"] = mask_key(key) if e["source"] == "immich" else ("••••••••" if key else "")
        e["has_key"] = bool(key)
        allowed = self.rules()["sources"] if self.rules is not None else list(self.SOURCES)
        e["sources"] = {k: v["label"] for k, v in self.SOURCES.items() if k in allowed}
        e["admin"] = self.admin()
        e["own_ai_keys"] = self.own_keys_allowed()
        return e

    # -- AI image providers ---------------------------------------------- #
    def ai_config(self, name):
        """Effective config for one AI provider (env var key wins over the saved one)."""
        if self.ai_from is not None:
            return self.ai_from().settings.ai_config(name)
        from ..ai.providers import CATALOGUE
        meta = CATALOGUE[name]
        if self.shared is not None:
            # A person on a public server: their own key first (cloud providers only), then the
            # admin's set-up if the admin shares it. "own" says whose bill it is.
            rules = self.rules()
            mine = self.own_ai(name)
            if mine.get("api_key") and mine.get("enabled", True) and rules.get("own_keys") \
                    and meta["where"] == "cloud":
                return {"enabled": True, "api_key": mine["api_key"], "model": mine.get("model", ""),
                        "base_url": "", "key_from_env": False, "url_from_env": False, "own": True}
            if rules["ai"]:
                return {**self.shared.ai_config(name), "own": False}
            return {"enabled": False, "api_key": "", "model": "", "base_url": "",
                    "key_from_env": False, "url_from_env": False, "own": False}
        saved = (self._saved().get("ai") or {}).get(name, {})
        env_key = self.env.get(meta["key_env"]) if meta["key_env"] else None
        env_url = (self.env.get(meta["url_env"]) or "").strip() if meta.get("url_env") else ""
        return {"enabled": bool(saved.get("enabled", False) or env_key or env_url),
                "api_key": env_key or saved.get("api_key", ""),
                "model": saved.get("model", ""), "base_url": env_url or saved.get("base_url", ""),
                "key_from_env": bool(env_key), "url_from_env": bool(env_url)}

    def ai_public(self):
        if self.ai_from is not None:
            return self.ai_from().settings.ai_public()
        from ..ai.providers import CATALOGUE
        out = {}
        for name, meta in CATALOGUE.items():
            c = self.ai_config(name)
            ready = c["enabled"] and (bool(c["api_key"]) or meta["where"] == "local") and \
                (meta["where"] != "local" or bool(c["base_url"]))
            out[name] = {"enabled": c["enabled"], "has_key": bool(c["api_key"]),
                         "api_key_masked": mask_key(c["api_key"]), "key_from_env": c["key_from_env"],
                         "model": c["model"], "base_url": c["base_url"],
                         "url_from_env": c["url_from_env"], "ready": ready}
            if not self.admin():         # the admin's keys and server addresses aren't for everyone
                mine = self.own_ai(name)
                out[name].update(api_key_masked="", base_url="", has_key=False, own=bool(c.get("own")),
                                 has_own_key=bool(mine.get("api_key")),
                                 own_key_masked=mask_key(mine.get("api_key", "")),
                                 own_enabled=bool(mine.get("api_key")) and mine.get("enabled", True),
                                 shared=bool(self.rules()["ai"] and self.shared.ai_public()[name]["ready"]))
        return out

    def own_ai(self, name):
        """A person's own key for a cloud provider, on a public server: {} if none."""
        if self.ai_from is not None:
            return self.ai_from().settings.own_ai(name)
        if self.shared is None:
            return {}
        return ((self._own().get("ai") or {}).get(name)) or {}

    def own_keys_allowed(self):
        if self.ai_from is not None:
            return self.ai_from().settings.own_keys_allowed()
        return self.shared is not None and bool(self.rules().get("own_keys"))

    def save_own_ai(self, name, api_key=None, model=None, enabled=None, remove=False):
        """A person saves (or removes) their own API key for a cloud provider."""
        from ..ai.providers import CATALOGUE
        if name not in CATALOGUE:
            raise ValueError(f"Unknown AI provider: {name}")
        if not self.own_keys_allowed():
            raise PermissionError("The admin hasn't switched on your own AI keys here")
        meta = CATALOGUE[name]
        if meta["where"] != "cloud":
            raise PermissionError(f"{meta['label']} runs on a server of its own: only the admin can set it up")
        with self.lock:
            s = self._own()
            ai = s.setdefault("ai", {})
            if remove:
                ai.pop(name, None)
            else:
                p = ai.setdefault(name, {})
                if api_key and "•" not in api_key:
                    key = api_key.strip()
                    if len(key) < 8 or len(key) > 400 or any(ch.isspace() for ch in key):
                        raise ValueError("That doesn't look like an API key. Copy it again from the provider.")
                    p["api_key"] = key
                if model is not None:
                    m = model.strip()
                    if m and m not in meta["models"]:
                        raise ValueError(f"Choose one of {meta['label']}'s models")
                    p["model"] = m
                if enabled is not None:
                    p["enabled"] = bool(enabled)
                if not p.get("api_key"):
                    raise ValueError("Paste your API key first")
            write_json(self.paths.settings, s, mode=0o600)
        return self.ai_public()[name]

    def save_ai(self, name, enabled=None, api_key=None, model=None, base_url=None):
        from ..ai.providers import CATALOGUE
        if not self.admin():
            raise PermissionError("Only the admin can set up AI providers")
        if name not in CATALOGUE:
            raise ValueError(f"Unknown AI provider: {name}")
        with self.lock:
            s = self._saved()
            ai = s.setdefault("ai", {})
            p = ai.setdefault(name, {})
            if enabled is not None:
                p["enabled"] = bool(enabled)
            if api_key and "•" not in api_key:
                p["api_key"] = api_key.strip()
            if model is not None:
                p["model"] = model.strip()
            if base_url is not None:
                b = base_url.strip()
                if b and not b.startswith(("http://", "https://")):
                    raise ValueError("The base URL must start with http:// or https://")
                p["base_url"] = b
            write_json(self.paths.settings, s, mode=0o600)
        return self.ai_public()[name]

    # -- where birthdays come from (contacts server, birthday calendar) ------ #
    def birthday_sources(self):
        """Saved settings, secrets included: for fetching only, never for the UI."""
        b = self._saved().get("birthday_sources") or {}
        c, i = b.get("carddav") or {}, b.get("ics") or {}
        return {"carddav": {"url": c.get("url", ""), "user": c.get("user", ""),
                            "password": c.get("password", ""), "insecure": bool(c.get("insecure"))},
                "ics": {"url": i.get("url", "")}}

    def birthday_sources_public(self):
        b = self.birthday_sources()
        c, i = b["carddav"], b["ics"]
        host = urllib.parse.urlsplit(i["url"]).netloc if i["url"] else ""
        return {"carddav": {"url": c["url"], "user": c["user"], "has_password": bool(c["password"]),
                            "password_masked": "••••••••" if c["password"] else "", "insecure": c["insecure"],
                            "ready": bool(c["url"])},
                # A calendar's secret address is a password: show only its server.
                "ics": {"has_url": bool(i["url"]), "url_masked": f"https://{host}/••••" if host else "",
                        "ready": bool(i["url"])}}

    def save_birthday_sources(self, carddav=None, ics=None):
        """carddav: {"url", "user", "password", "insecure"}; ics: {"url"}. A blank or masked
        password or calendar address keeps the saved one; clear=True removes the source."""
        def url_ok(u):
            u = (u or "").strip()
            if u and not u.startswith(("http://", "https://", "webcal://")):
                raise ValueError("The address must start with https:// (or http://)")
            self._check_url(u)
            return u
        with self.lock:
            s = self._own()     # not the admin's AI set-up, which isn't theirs to save
            b = s.setdefault("birthday_sources", {})
            if carddav is not None:
                c = {} if carddav.get("clear") else b.setdefault("carddav", {})
                if not carddav.get("clear"):
                    if "url" in carddav:
                        c["url"] = url_ok(carddav["url"])
                    if "user" in carddav:
                        c["user"] = (carddav["user"] or "").strip()
                    pw = carddav.get("password") or ""
                    if pw and "•" not in pw:
                        c["password"] = pw
                    if "insecure" in carddav:
                        c["insecure"] = bool(carddav["insecure"])
                b["carddav"] = c
            if ics is not None:
                i = {} if ics.get("clear") else b.setdefault("ics", {})
                u = ics.get("url") or ""
                if not ics.get("clear") and u and "•" not in u:
                    i["url"] = url_ok(u)
                b["ics"] = i
            write_json(self.paths.settings, s, mode=0o600)
        return self.birthday_sources_public()

    def save(self, immich_url=None, api_key=None, insecure=None, source=None, write_birthdays=None, user=None):
        """Save the connection of the chosen source (or of `source`, which becomes the
        chosen one)."""
        with self.lock:
            s = self._own()     # not the admin's AI set-up, which isn't theirs to save
            if source is not None:
                if source not in self.SOURCES:
                    raise ValueError(f"Unknown photo source: {source}")
                if self.rules is not None and source not in self.rules()["sources"]:
                    raise PermissionError(f"The admin hasn't allowed {self.SOURCES[source]['label']} here")
                s["source"] = source
            kind = self.source_kind(s)
            c = s if kind == "immich" else s.setdefault("sources", {}).setdefault(kind, {})
            names = ("immich_url", "api_key", "insecure") if kind == "immich" else ("url", "key", "insecure")
            if immich_url is not None:
                url = immich_url.strip()
                if kind == "folder" and url and not url.startswith("/"):
                    raise ValueError("The photo folder must be a full path, such as /photos")
                if kind == "uploads" and self.rules is not None and url:
                    raise PermissionError("The uploads folder is set by the admin")
                if kind not in ("folder", "uploads"):
                    self._check_url(url)
                c[names[0]] = url
            # A blank or masked key from the form means "keep the current key".
            if api_key and "•" not in api_key:
                c[names[1]] = api_key.strip()
            if insecure is not None:
                c[names[2]] = bool(insecure)
            if user is not None and kind != "immich":
                c["user"] = user.strip()
            if write_birthdays is not None:
                s["write_birthdays"] = bool(write_birthdays)
            write_json(self.paths.settings, s, mode=0o600)
        return self.public()

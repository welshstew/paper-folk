"""Immich API client (standard library only): Paper Folk's Immich source.

It only reads, except set_birthday(), used only when "Also save birthdays in Immich" is
switched on in Settings (off by default; needs the person.update permission)."""

import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .sources.base import AuthError, Source, SourceError, UnreachableError
from . import netguard

# The source errors were Immich's first; the old names still work.
ImmichError = SourceError

__all__ = ["AuthError", "Immich", "ImmichError", "UnreachableError"]


class Immich(Source):
    kind = "immich"
    label = "Immich"
    features = frozenset({"faces", "favourites", "albums", "hidden", "birthdays", "random", "save_birthdays"})

    def __init__(self, url, key, insecure=False, timeout=60):
        url = url.rstrip("/")
        if not url.endswith("/api"):
            url += "/api"
        self.base = url
        self.key = key
        self.timeout = timeout
        self.ctx = None
        if insecure:
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE

    @property
    def web_base(self):
        """The Immich web UI address (the API base without /api)."""
        return self.base[: -len("/api")]

    def person_link(self, person_id):
        return f"{self.web_base}/people/{person_id}"

    def _req(self, method, path, body=None, params=None, raw=False):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None
        headers = {"x-api-key": self.key, "Accept": "*/*" if raw else "application/json"}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with netguard.open_url(req, timeout=self.timeout, context=self.ctx) as r:
                payload = r.read()
                ctype = r.headers.get("Content-Type", "image/jpeg")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code == 401:
                raise AuthError(f"Immich rejected the API key (HTTP 401) on {method} {path}",
                                status=401) from None
            raise ImmichError(f"{method} {path} -> HTTP {e.code}: {detail}", status=e.code) from None
        except urllib.error.URLError as e:
            raise UnreachableError(f"Could not reach Immich at {self.base}: {e.reason}") from None
        except (OSError, http.client.HTTPException) as e:
            raise UnreachableError(f"{method} {path} failed: {e}") from None
        if raw:
            return payload, ctype.split(";")[0]
        return json.loads(payload or b"null")

    # -- server ------------------------------------------------------------ #
    def check(self):
        """Verify the server is reachable and the key works. Returns the user's name/email."""
        self._req("GET", "/server/ping")
        me = self._req("GET", "/users/me")
        return {"name": me.get("name"), "email": me.get("email")}

    # -- people ------------------------------------------------------------ #
    def people(self, with_hidden=False):
        """Named and unnamed people. People hidden in Immich are left out unless with_hidden."""
        out, page = [], 1
        while True:
            res = self._req("GET", "/people", params={
                "page": page, "size": 500, "withHidden": str(with_hidden).lower()})
            out += [p for p in res.get("people", []) if with_hidden or not p.get("isHidden")]
            if not res.get("hasNextPage"):
                break
            page += 1
        return out

    def face(self, person_id):
        return self._req("GET", f"/people/{person_id}/thumbnail", raw=True)

    def set_birthday(self, person_id, date):
        """Set a person's date of birth in Immich (needs the person.update permission)."""
        self._req("PUT", f"/people/{person_id}", {"birthDate": date})

    def faces(self, asset_id):
        """The faces Immich found in a photo, with boxes and people. Needs face.read."""
        return self._req("GET", "/faces", params={"id": asset_id}) or []

    # -- assets ------------------------------------------------------------ #
    def search(self, size=200, **filters):
        body = {"size": size, "page": 1, "type": "IMAGE", **filters}
        res = self._req("POST", "/search/metadata", body=body)
        return (res.get("assets") or {}).get("items", [])

    def count(self, cap=5000, **filters):
        """How many images match (stops counting at cap). Pages through /search/metadata,
        so it needs no permission beyond asset.read."""
        n, page = 0, 1
        while n < cap:
            body = {"size": 1000, "page": page, "type": "IMAGE", **filters}
            res = (self._req("POST", "/search/metadata", body=body).get("assets") or {})
            n += len(res.get("items", []))
            if not res.get("nextPage"):
                break
            page += 1
        return min(n, cap)

    def random(self, size=20, **filters):
        body = {"size": size, "type": "IMAGE", **filters}
        try:
            res = self._req("POST", "/search/random", body=body)
        except (AuthError, UnreachableError):
            raise
        except ImmichError:
            return []
        return res if isinstance(res, list) else (res.get("assets") or {}).get("items", [])

    def preview(self, asset_id):
        try:
            return self._req("GET", f"/assets/{asset_id}/thumbnail",
                             params={"size": "preview"}, raw=True)
        except (AuthError, UnreachableError):
            raise
        except ImmichError:
            return self._req("GET", f"/assets/{asset_id}/thumbnail", raw=True)

    def fullsize(self, asset_id):
        """Full-resolution JPEG (Immich's 'fullsize' rendition), falling back to the preview."""
        try:
            return self._req("GET", f"/assets/{asset_id}/thumbnail",
                             params={"size": "fullsize"}, raw=True)
        except (AuthError, UnreachableError):
            raise
        except ImmichError:
            return self.preview(asset_id)

    def thumbnail(self, asset_id):
        """Small (~250px) thumbnail, used by the web UI's photo picker."""
        return self._req("GET", f"/assets/{asset_id}/thumbnail",
                         params={"size": "thumbnail"}, raw=True)

    # -- albums ------------------------------------------------------------ #
    def albums(self):
        try:
            return self._req("GET", "/albums")
        except (AuthError, UnreachableError):
            raise
        except ImmichError:
            return []

    def album_assets(self, album_id):
        res = self._req("GET", f"/albums/{album_id}")
        assets = res.get("assets")
        if assets is None:
            # Immich v3 no longer embeds assets in the album response.
            assets = self.search(size=1000, albumIds=[album_id])
        return [a for a in assets if a.get("type", "IMAGE") == "IMAGE"]

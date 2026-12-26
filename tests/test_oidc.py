"""Sign in with Google or OpenID Connect, against a fake provider."""

import base64
import json
import time
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from immichcal.web import oidc as O
from test_accounts import PW, admin_client, public  # noqa: F401  (fixture)

ISSUER = "https://auth.example.com/app"


def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


class FakeProvider:
    """Answers discovery and the token endpoint; .claims sets what the next ID token says."""

    def __init__(self, issuer):
        self.issuer, self.claims, self.codes, self.calls = issuer, {}, {}, []

    def __call__(self, url, data=None, headers=None, timeout=15):
        self.calls.append((url, data, headers))
        if url.endswith("/.well-known/openid-configuration"):
            return {"issuer": self.issuer, "authorization_endpoint": self.issuer + "/authorize",
                    "token_endpoint": self.issuer + "/token"}
        assert url == self.issuer + "/token" and data["grant_type"] == "authorization_code"
        assert data["code_verifier"] and headers["Authorization"].startswith("Basic ")
        nonce = self.codes.pop(data["code"])
        claims = {"iss": self.issuer, "aud": "client-1", "sub": "sub-1", "exp": time.time() + 300,
                  "iat": time.time(), "nonce": nonce, **self.claims}
        return {"id_token": f"{b64({'alg': 'RS256'})}.{b64(claims)}.sig", "access_token": "x"}


@pytest.fixture
def provider(public, monkeypatch):  # noqa: F811
    app, svc, tmp = public
    fake = FakeProvider(ISSUER)
    monkeypatch.setattr(O, "http_json", fake)
    admin = admin_client(app)
    r = admin.put("/api/admin/signin/oidc", json={"issuer": ISSUER, "client_id": "client-1",
                                                  "client_secret": "secret-123456789", "name": "Authentik"})
    assert r.status_code == 200 and r.json()["ready"], r.text
    return app, admin, fake


def sign_in(app, fake, client=None, query="", code="code-1"):
    """Follow the flow as a browser would: start, the provider, back to the callback."""
    c = client or TestClient(app)
    r = c.get(f"/api/auth/oidc/oidc/start?{query}", follow_redirects=False)
    assert r.status_code == 303, r.text
    loc = urllib.parse.urlsplit(r.headers["location"])
    q = dict(urllib.parse.parse_qsl(loc.query))
    if not loc.path.endswith("/authorize"):
        return c, r
    assert q["redirect_uri"] == "http://testserver/api/auth/oidc/oidc/callback"
    assert q["code_challenge_method"] == "S256" and "openid" in q["scope"]
    fake.codes[code] = q["nonce"]
    r = c.get(f"/api/auth/oidc/oidc/callback?state={q['state']}&code={code}", follow_redirects=False)
    return c, r


def error_text(c, r):
    assert r.status_code == 303 and r.headers["location"].startswith("/login?error=")
    return c.get(r.headers["location"]).text


def test_buttons_and_admin_settings(provider):
    app, admin, fake = provider
    page = TestClient(app).get("/login").text
    assert "Continue with Authentik" in page and "Continue with Google" not in page
    v = {p["name"]: p for p in admin.get("/api/admin/signin").json()["providers"]}
    assert v["oidc"]["secret_masked"].endswith("6789") and "secret-123456789" not in json.dumps(v)
    assert v["google"]["redirect_uri"] == "http://testserver/api/auth/oidc/google/callback"
    assert admin.post("/api/admin/signin/oidc/check").json()["ok"]
    # A blank secret keeps the saved one.
    admin.put("/api/admin/signin/oidc", json={"client_secret": "", "enabled": True})
    assert admin.get("/api/admin/signin").json()["providers"][1]["has_secret"]


def test_only_invited_people(provider):
    app, admin, fake = provider
    fake.claims = {"email": "stranger@example.com", "email_verified": True}
    c, r = sign_in(app, fake)
    assert "no Paper Folk account for stranger@example.com" in error_text(c, r)
    assert c.get("/api/settings").status_code == 401


def test_invited_email_signs_in_and_links(provider):
    app, admin, fake = provider
    admin.post("/api/admin/users", json={"name": "Ben Brown", "email": "ben@example.com"})
    fake.claims = {"email": "Ben@Example.com", "email_verified": True, "sub": "ben-sub"}
    c, r = sign_in(app, fake, query="next=%2Fphotos")
    assert r.status_code == 303 and r.headers["location"] == "/photos"
    assert c.get("/api/settings").status_code == 200
    ben = next(u for u in admin.get("/api/admin/users").json()["users"] if u["email"] == "ben@example.com")
    assert ben["links"] == ["oidc"] and not ben["invited"]
    assert "Also signs in with" in c.get("/settings").text and "Set a password" in c.get("/settings").text
    # Next time the link is enough, whatever the email says now.
    fake.claims = {"email": "ben.new@example.com", "email_verified": False, "sub": "ben-sub"}
    c2, r = sign_in(app, fake, code="code-2")
    assert r.status_code == 303 and c2.get("/api/settings").status_code == 200
    # He can't unlink his only way in, until he sets a password.
    assert c2.delete("/api/account/links/oidc").status_code == 400
    assert c2.put("/api/account/password", json={"new": PW}).status_code == 200
    assert c2.delete("/api/account/links/oidc").status_code == 200


def test_unverified_email_needs_the_invite_link(provider):
    app, admin, fake = provider
    url = admin.post("/api/admin/users", json={"name": "Cara", "email": "cara@example.com"}).json()["invite_url"]
    token = url.rsplit("/", 1)[1]
    assert "Continue with Authentik" in TestClient(app).get(f"/invite/{token}").text
    fake.claims = {"email": "cara@example.com", "email_verified": False, "sub": "cara-sub"}
    c, r = sign_in(app, fake)
    assert "no Paper Folk account" in error_text(c, r)
    c, r = sign_in(app, fake, query=f"invite={token}", code="code-2")
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert c.get("/api/settings").status_code == 200
    assert "expired" in TestClient(app).get(f"/invite/{token}").text     # used up


def test_tokens_that_dont_fit_are_refused(provider):
    app, admin, fake = provider
    admin.post("/api/admin/users", json={"name": "Dan", "email": "dan@example.com"})
    base = {"email": "dan@example.com", "email_verified": True}
    for bad, why in [({"aud": "another-app"}, "another app"), ({"iss": "https://evil.example"}, "another provider"),
                     ({"exp": time.time() - 3600}, "expired"), ({"nonce": "replayed"}, "for this sign-in")]:
        fake.claims = {**base, **bad}
        c, r = sign_in(app, fake, code=f"c-{why}")
        assert why in error_text(c, r)
    # A callback without the browser that started it (login CSRF), or used twice.
    c = TestClient(app)
    r = c.get("/api/auth/oidc/oidc/start", follow_redirects=False)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["location"]).query))
    fake.codes["c-x"] = q["nonce"]
    other = TestClient(app)
    r = other.get(f"/api/auth/oidc/oidc/callback?state={q['state']}&code=c-x", follow_redirects=False)
    assert "another browser" in error_text(other, r)
    r = c.get(f"/api/auth/oidc/oidc/callback?state={q['state']}&code=c-x", follow_redirects=False)
    assert "another browser" in error_text(c, r)     # the state was used up
    # Cancelled at the provider.
    r = c.get("/api/auth/oidc/oidc/callback?error=access_denied&state=x", follow_redirects=False)
    assert "cancelled" in error_text(c, r)


def test_switched_off_people_and_trusted_emails(provider):
    app, admin, fake = provider
    uid = admin.post("/api/admin/users", json={"name": "Eve", "email": "eve@example.com"}).json()["user"]["id"]
    admin.put(f"/api/admin/users/{uid}", json={"disabled": True})
    fake.claims = {"email": "eve@example.com", "email_verified": True}
    c, r = sign_in(app, fake)
    assert "switched off" in error_text(c, r)
    admin.put(f"/api/admin/users/{uid}", json={"disabled": False})
    fake.claims = {"email": "eve@example.com"}          # no email_verified at all
    c, r = sign_in(app, fake, code="c2")
    assert "no Paper Folk account" in error_text(c, r)
    admin.put("/api/admin/signin/oidc", json={"trust_email": True})
    c, r = sign_in(app, fake, code="c3")
    assert r.status_code == 303 and c.get("/api/settings").status_code == 200


def test_only_the_first_admin_sets_it_up(provider):
    app, admin, fake = provider
    from test_accounts import invite
    b, bid, _ = invite(admin, app, name="Fay Admin", email="fay@example.com", role="admin")
    assert b.get("/api/admin/users").status_code == 200
    assert b.get("/api/admin/signin").status_code == 403
    assert "Sign in with Google and others" not in b.get("/admin").text
    assert "Sign in with Google and others" in admin.get("/admin").text


def test_google_from_env(public, monkeypatch):  # noqa: F811
    app, svc, tmp = public
    fake = FakeProvider("https://accounts.google.com")
    monkeypatch.setattr(O, "http_json", fake)
    app.state.oidc.env = {"GOOGLE_CLIENT_ID": "client-1", "GOOGLE_CLIENT_SECRET": "s3cret-abcdefgh",
                          "PUBLIC_URL": "https://folk.example.com/"}
    admin_client(app)
    assert "Continue with Google" in TestClient(app).get("/login").text
    r = TestClient(app).get("/api/auth/oidc/google/start", follow_redirects=False)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["location"]).query))
    assert q["redirect_uri"] == "https://folk.example.com/api/auth/oidc/google/callback"
    assert q["prompt"] == "select_account"

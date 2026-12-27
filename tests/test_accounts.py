"""Public mode (PAPER_FOLK_MODE=public): sign-in, invites, per-person data and the admin's limits."""

import os

import pytest
from fastapi.testclient import TestClient

from immichcal.web.app import create_app
from immichcal.web.auth import AuthStore, check_password, check_public_url, hash_password
from immichcal.web.config import Paths
from immichcal.web.service import Service

from test_uploads import jpeg, noise, post_photo

PW = "correct horse battery"


@pytest.fixture
def public(tmp_path):
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")),
                  environ={"PAPER_FOLK_MODE": "public"}, timeout=5)
    app = create_app(svc)
    return app, svc, tmp_path


def admin_client(app):
    c = TestClient(app)
    token = app.state.setup_token
    assert c.get(f"/setup?token={token}").status_code == 200
    r = c.post("/api/auth/setup", json={"token": token, "name": "Ada Admin", "email": "ada@example.com",
                                        "password": PW})
    assert r.status_code == 200, r.text
    return c


def invite(admin, app, name="Ben Brown", email="ben@example.com", **kw):
    r = admin.post("/api/admin/users", json={"name": name, "email": email, **kw})
    assert r.status_code == 201, r.text
    url = r.json()["invite_url"]
    c = TestClient(app)
    token = url.rsplit("/", 1)[1]
    assert name.split()[0] in c.get(f"/invite/{token}").text
    assert c.post("/api/auth/invite", json={"token": token, "password": PW}).status_code == 200
    return c, r.json()["user"]["id"], token


def test_passwords_and_addresses():
    h = hash_password(PW)
    assert check_password(PW, h) and not check_password(PW + "!", h) and not check_password(PW, "junk")
    for bad in ("http://127.0.0.1:2283", "http://localhost", "http://192.168.1.20:2342", "http://tower.local",
                "http://[::1]/", "http://169.254.169.254/latest", "webcal://10.0.0.1/cal.ics"):
        with pytest.raises(PermissionError):
            check_public_url(bad)
    check_public_url("http://192.168.1.20:2342", allowed_hosts=["192.168.1.20"])
    check_public_url("https://8.8.8.8/x")     # an address on the internet
    check_public_url("")


def test_local_mode_has_no_sign_in(tmp_path):
    svc = Service(Paths(str(tmp_path / "c"), str(tmp_path / "o")), environ={}, timeout=5)
    c = TestClient(create_app(svc))
    assert c.get("/settings").status_code == 200 and "Sign out" not in c.get("/settings").text
    assert c.get("/login").status_code == 404 and c.get("/api/admin/users").status_code == 404
    assert not os.path.exists(tmp_path / "c" / "auth")


def test_signed_out_and_first_admin(public):
    app, svc, tmp = public
    c = TestClient(app)
    r = c.get("/calendar/2027", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=%2Fcalendar%2F2027"
    assert c.get("/api/settings").json()["code"] == "signed_out"
    assert c.get("/img/face/abcdefgh12").status_code == 401
    assert "no admin account yet" in c.get("/login").text
    assert c.get("/setup?token=wrong", follow_redirects=False).status_code == 303
    assert c.post("/api/auth/setup", json={"token": "wrong", "name": "X", "email": "x@example.com",
                                           "password": PW}).status_code == 403
    assert c.get("/healthz").status_code == 200 and c.get("/static/app.css").status_code == 200
    a = admin_client(app)
    assert "Ada Admin" in a.get("/settings").text and "People and limits" in a.get("/settings").text
    assert a.get("/admin").status_code == 200
    # The set-up link works once.
    assert TestClient(app).post("/api/auth/setup", json={"token": app.state.setup_token or "x", "name": "Eve",
                                                         "email": "eve@example.com", "password": PW}).status_code == 403
    # The first admin keeps the install's own data, as in local mode.
    a.post("/api/settings", json={"source": "uploads"})
    assert svc.settings.source_kind() == "uploads"
    # Signing in and out.
    a.post("/api/auth/logout")
    assert a.get("/api/settings").status_code == 401
    r = a.post("/api/auth/login", json={"email": "ADA@example.com", "password": PW})
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
    assert a.get("/login?next=//evil.example", follow_redirects=False).headers["location"] == "/"


def test_wrong_passwords_pause_sign_in(public):
    app, _svc, _tmp = public
    admin_client(app)
    c = TestClient(app)
    for _ in range(8):
        assert c.post("/api/auth/login", json={"email": "ada@example.com", "password": "nope nope nope"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})
    assert r.status_code == 401 and "Too many tries" in r.json()["error"]


def test_each_person_has_their_own_data(public):
    app, svc, tmp = public
    a = admin_client(app)
    a.post("/api/settings", json={"source": "uploads"})
    assert post_photo(a, jpeg(1)).status_code == 201
    b, bid, token = invite(a, app, quota_mb=1)
    # Ben starts with uploads, empty, with the storage the admin gave him.
    v = b.get("/api/uploads").json()
    assert v["photos"] == [] and v["quota"] == 1024 * 1024 and "of 1 MB" in v["storage"]
    assert post_photo(b, noise(2)).status_code == 201
    r = post_photo(b, noise(3))
    assert r.status_code == 413 and r.json()["code"] == "storage_full"
    assert len(a.get("/api/uploads").json()["photos"]) == 1
    assert os.path.isdir(tmp / "config" / "users" / bid / "uploads" / "photos")
    # Their pictures and calendars aren't the admin's.
    pid = b.post("/api/uploads/people", json={"name": "Cara Brown"}).json()["id"]
    assert b.get(f"/img/face/{pid}").status_code == 200
    assert a.get(f"/img/face/{pid}").status_code != 200
    rows = {u["email"]: u for u in a.get("/api/admin/users").json()["users"]}
    assert rows["ben@example.com"]["used"] > 0 and rows["ada@example.com"]["root"]
    # The invite link worked once.
    assert "expired" in TestClient(app).get(f"/invite/{token}").text
    # The admin raises his storage: it applies at once.
    a.put(f"/api/admin/users/{bid}", json={"quota_mb": 2048})
    assert post_photo(b, noise(3)).status_code == 201


def test_what_people_may_use(public, monkeypatch):
    app, svc, tmp = public
    a = admin_client(app)
    b, bid, _ = invite(a, app)
    s = b.get("/api/settings").json()
    assert s["source"] == "uploads" and "folder" not in s["sources"] and not s["admin"]
    # Admin-only pages and the AI set-up.
    assert b.get("/api/admin/users").status_code == 403
    assert b.get("/admin", follow_redirects=False).status_code == 303
    assert b.put("/api/ai/providers/openai", json={"enabled": True, "api_key": "sk-x"}).status_code == 403
    assert b.get("/api/comfyui/workflows").status_code == 403
    assert "AI image providers" not in b.get("/settings").text
    # A folder reads the server's disk; local addresses reach the server's network.
    assert b.post("/api/settings", json={"source": "folder"}).status_code == 403
    assert b.post("/api/settings", json={"source": "immich"}).status_code == 200
    r = b.post("/api/settings", json={"immich_url": "http://127.0.0.1:2283", "api_key": "k"})
    assert r.status_code == 403 and "server's own network" in r.json()["error"]
    a.put("/api/admin/policy", json={"allowed_hosts": ["127.0.0.1"], "sources_for_users": ["uploads"]})
    assert b.post("/api/settings", json={"source": "immich"}).status_code == 403
    assert b.get("/api/settings").json()["source"] == "uploads"
    # The admin's AI set-up is shared (when switched on), without its key.
    a.put("/api/admin/policy", json={"ai_for_users": True, "own_ai_keys": False})
    a.put("/api/ai/providers/openai", json={"enabled": True, "api_key": "sk-secret-123456"})
    p = b.get("/api/settings").json()
    ai = b.get("/api/ai/providers")
    assert ai.status_code == 403
    page = b.get("/settings").text
    assert "sk-secret" not in page and "The admin has set up AI pictures" in page
    a.put("/api/admin/policy", json={"ai_for_users": False})
    assert "aren't switched on here" in b.get("/settings").text
    assert p["source"] == "uploads"


def test_switch_off_and_delete(public):
    app, _svc, tmp = public
    a = admin_client(app)
    b, bid, _ = invite(a, app)
    assert post_photo(b, jpeg(4)).status_code == 201
    a.put(f"/api/admin/users/{bid}", json={"disabled": True})
    assert b.get("/api/uploads").status_code == 401
    assert b.post("/api/auth/login", json={"email": "ben@example.com", "password": PW}).status_code == 401
    a.put(f"/api/admin/users/{bid}", json={"disabled": False})
    # A forgotten password: a new link sets a new one and ends the old sessions.
    b2 = TestClient(app)
    assert b2.post("/api/auth/login", json={"email": "ben@example.com", "password": PW}).status_code == 200
    url = a.post(f"/api/admin/users/{bid}/invite").json()["invite_url"]
    assert "New password" in TestClient(app).get(url.replace("http://testserver", "")).text
    assert TestClient(app).post("/api/auth/invite", json={"token": url.rsplit("/", 1)[1],
                                                          "password": PW + " 2"}).status_code == 200
    assert b2.get("/api/uploads").status_code == 401
    # The admin can't lock themself out; deleting removes everything of Ben's.
    me = next(u for u in a.get("/api/admin/users").json()["users"] if u["root"])["id"]
    assert a.put(f"/api/admin/users/{me}", json={"disabled": True}).status_code == 400
    assert a.delete(f"/api/admin/users/{bid}").status_code == 200
    assert not os.path.exists(tmp / "config" / "users" / bid)
    assert a.get("/api/admin/users").json()["users"][0]["email"] == "ada@example.com"


def test_changes_only_from_paper_folk(public):
    app, _svc, _tmp = public
    a = admin_client(app)
    r = a.post("/api/admin/users", json={"name": "Mal", "email": "mal@example.com"},
               headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = a.post("/api/admin/users", json={"name": "Ok", "email": "ok@example.com"},
               headers={"Origin": "http://testserver"})
    assert r.status_code == 201


def test_password_change(public):
    app, _svc, tmp = public
    a = admin_client(app)
    assert a.put("/api/account/password", json={"old": "wrong one!!", "new": PW + "x"}).status_code == 403
    assert a.put("/api/account/password", json={"old": PW, "new": "short"}).status_code == 400
    assert a.put("/api/account/password", json={"old": PW, "new": PW + "x"}).status_code == 200
    users = AuthStore(str(tmp / "config")).users()
    assert all(PW not in str(u) for u in users.values())
    assert oct(os.stat(tmp / "config" / "auth" / "users.json").st_mode & 0o777) == "0o600"


def test_support_link(public, tmp_path):
    app, _svc, _tmp = public
    a = admin_client(app)
    assert "Buy me a coffee" not in a.get("/settings").text
    assert a.put("/api/admin/policy", json={"support_url": "javascript:alert(1)"}).status_code == 400
    assert a.put("/api/admin/policy", json={"support_url": "http://buymeacoffee.com/x"}).status_code == 400
    assert a.put("/api/admin/policy", json={"support_url": "https://buymeacoffee.com/paperfolk"}).status_code == 200
    b, _bid, _ = invite(a, app)
    page = b.get("/settings").text
    assert page.count("https://buymeacoffee.com/paperfolk") == 2 and "Help keep this running" in page
    assert "Help keep this running" not in a.get("/settings").text          # not asked of the admin
    assert "buy me a coffee" in TestClient(app).get("/login").text
    a.put("/api/admin/policy", json={"support_url": ""})
    assert "buymeacoffee" not in b.get("/settings").text
    # Local mode never shows it, even with SUPPORT_URL set.
    svc = Service(Paths(str(tmp_path / "c2"), str(tmp_path / "o2")),
                  environ={"SUPPORT_URL": "https://buymeacoffee.com/x"}, timeout=5)
    assert "buymeacoffee" not in TestClient(create_app(svc)).get("/settings").text

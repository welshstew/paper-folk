"""Public mode: the monthly AI allowance, and people's own data (download, delete)."""

import datetime as dt
import io
import json
import os
import tempfile
import zipfile

import pytest
from fastapi.testclient import TestClient

from immichcal.ai.providers import AIError
from immichcal.web import ai as AI
from immichcal.web.ai_usage import AIMeter, AllowanceUsed, Metered
from test_accounts import PW, admin_client, invite, public  # noqa: F401  (fixture)
from test_uploads import jpeg, post_photo


class FakeProvider:
    model = "fake-1"

    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    def edit(self, image, prompt, refs=()):
        self.calls += 1
        if self.fail:
            raise AIError("no")
        return b"picture"

    def test(self):
        return "ok"


def test_meter_counts_pictures_not_failures(tmp_path):
    m = AIMeter(str(tmp_path))
    p = Metered(FakeProvider(), m, limit=2)
    assert p.model == "fake-1" and p.test() == "ok" and m.used() == 0
    p.edit(b"x", "a")
    p.edit(b"x", "b")
    with pytest.raises(AllowanceUsed) as e:
        p.edit(b"x", "c")
    assert e.value.status == 429 and "all 2 of your AI pictures" in str(e.value)
    bad = Metered(FakeProvider(fail=True), AIMeter(str(tmp_path / "b")), limit=2)
    with pytest.raises(AIError):
        bad.edit(b"x", "a")
    assert AIMeter(str(tmp_path / "b")).used() == 0
    # A new month starts again.
    assert m.used(dt.date(2099, 1, 5)) == 0
    m.check(2, dt.date(2099, 1, 5))
    with pytest.raises(AllowanceUsed) as e:
        m.check(2)
    assert "more on 1 " in str(e.value)
    Metered(FakeProvider(), m, limit=0).edit(b"x", "no limit")     # 0: no limit


def test_allowance_per_person(public, monkeypatch):  # noqa: F811
    app, svc, tmp = public
    monkeypatch.setattr(AI, "make", lambda name, cfg: FakeProvider())
    a = admin_client(app)
    a.put("/api/ai/providers/openai", json={"enabled": True, "api_key": "sk-secret-123456"})
    a.put("/api/admin/policy", json={"ai_monthly_limit": 3, "ai_for_users": True})
    b, bid, _ = invite(a, app)
    ben = app.state.services.for_user(bid, app.state.auth.user(bid))
    assert ben.ai_limit == 3
    p = ben.ai_provider("openai")
    for _ in range(3):
        p.edit(b"x", "watercolour")
    with pytest.raises(AllowanceUsed):
        ben.ai_provider("openai")          # fails before a job starts
    assert "3 of your 3 AI pictures used" in b.get("/settings").text
    row = next(u for u in a.get("/api/admin/users").json()["users"] if u["id"] == bid)
    assert row["ai_used"] == 3 and row["ai_allowance"] == 3 and row["ai_limit"] is None
    # The admin gives him more; then back to everyone's.
    a.put(f"/api/admin/users/{bid}", json={"ai_limit": 10})
    ben = app.state.services.for_user(bid, app.state.auth.user(bid))
    ben.ai_provider("openai").edit(b"x", "more")
    assert ben.ai_meter.used() == 4
    a.put(f"/api/admin/users/{bid}", json={"ai_limit": -1})
    assert app.state.services.for_user(bid, app.state.auth.user(bid)).ai_limit == 3
    # The first admin has no limit, and isn't metered at all.
    root = app.state.services.root
    assert not isinstance(root.ai_provider("openai"), Metered) and root.ai_usage() is None


def test_download_your_data(public):  # noqa: F811
    app, svc, tmp = public
    a = admin_client(app)
    a.put("/api/ai/providers/openai", json={"enabled": True, "api_key": "sk-secret-123456"})
    b, bid, _ = invite(a, app)
    b.post("/api/settings", json={"source": "immich"})
    b.post("/api/settings", json={"immich_url": "https://photos.example.com", "api_key": "ben-key-abcdef"})
    b.post("/api/settings", json={"source": "uploads"})
    assert post_photo(b, jpeg(7), "Beach.jpg").status_code == 201
    b.post("/api/uploads/people", json={"name": "Cara Brown", "birthday": "1990-05-01"})
    r = b.get("/api/account/data")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "README.txt" in names and "config/uploads/library.json" in names
    assert any(n.startswith("config/uploads/photos/") for n in names)
    assert not any(n.startswith(("config/cache", "config/auth", "config/users")) for n in names)
    raw = b"".join(z.read(n) for n in names)
    assert b"ben-key-abcdef" not in raw and b"sk-secret" not in raw and b"Cara Brown" in raw
    assert json.loads(z.read("config/settings.json"))["source"] == "uploads"
    # The first admin's has the install's data, but nobody else's and no accounts.
    za = zipfile.ZipFile(io.BytesIO(a.get("/api/account/data").content))
    assert not any(n.startswith(("config/users", "config/auth", "exports/users")) for n in za.namelist())
    assert b"sk-secret" not in b"".join(za.read(n) for n in za.namelist())
    assert not [f for f in os.listdir(tempfile.gettempdir()) if f.startswith("paperfolk-") and f.endswith(".zip")]
    assert TestClient(app).get("/api/account/data").status_code == 401


def test_delete_your_account(public):  # noqa: F811
    app, svc, tmp = public
    a = admin_client(app)
    b, bid, _ = invite(a, app)
    assert post_photo(b, jpeg(8)).status_code == 201
    assert "Delete my account" in b.get("/settings").text and "Delete my account" not in a.get("/settings").text
    assert b.request("DELETE", "/api/account", json={"email": "someone@example.com"}).status_code == 400
    assert a.request("DELETE", "/api/account", json={"email": "ada@example.com"}).status_code == 400
    r = b.request("DELETE", "/api/account", json={"email": "Ben@example.com"})
    assert r.status_code == 200
    assert b.get("/api/settings").status_code == 401
    assert not os.path.exists(tmp / "config" / "users" / bid)
    assert [u["email"] for u in a.get("/api/admin/users").json()["users"]] == ["ada@example.com"]
    assert TestClient(app).post("/api/auth/login", json={"email": "ben@example.com", "password": PW}).status_code == 401

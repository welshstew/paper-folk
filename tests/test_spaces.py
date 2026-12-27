"""Shared spaces (public mode): making calendars and cards together, with roles."""

import contextvars

import pytest

from immichcal.web import ai as AI
from immichcal.web.ai_usage import Metered
from immichcal.web.jobs import JobManager
from immichcal.web.spaces import SPACE_COOKIE, refusal
from test_accounts import admin_client, invite, public  # noqa: F401  (fixture)
from test_my_data import FakeProvider
from test_uploads import jpeg, noise, post_photo


@pytest.fixture
def group(public, monkeypatch):  # noqa: F811
    """Ada (first admin), Ben and Cara, and a space Ben owns."""
    app, svc, tmp = public
    made = []

    def fake_make(name, cfg):
        made.append((name, cfg.get("api_key")))
        return FakeProvider()
    monkeypatch.setattr(AI, "make", fake_make)
    a = admin_client(app)
    b, bid, _ = invite(a, app)
    c, cid, _ = invite(a, app, name="Cara Cole", email="cara@example.com")
    r = b.post("/api/spaces", json={"name": "  Brown   family "})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["name"] == "Brown family" and r.json()["role"] == "owner"
    return {"app": app, "tmp": tmp, "a": a, "b": b, "c": c, "bid": bid, "cid": cid, "sid": sid, "made": made}


def use(client, sid):
    r = client.post("/api/spaces/switch", json={"id": sid})
    assert r.status_code == 200, r.text


def test_a_space_is_its_own_workspace(group):
    b, sid, tmp = group["b"], group["sid"], group["tmp"]
    assert b.cookies.get(SPACE_COOKIE) == sid                 # making a space chooses it
    home = b.get("/").text
    assert "You're in <b>Brown family</b> as the owner" in home and 'href="/photos"' in home
    assert b.post("/api/perpetual", json={"name": "Family birthdays"}).status_code == 201
    assert post_photo(b, jpeg(1)).status_code in (200, 201)
    assert (tmp / "config" / "spaces" / sid / "uploads").is_dir()
    assert [p["name"] for p in b.get("/api/perpetual").json()] == ["Family birthdays"]
    use(b, None)                                               # back to My things: none of that
    assert b.get("/api/perpetual").json() == [] and "You're in" not in b.get("/").text
    use(b, sid)
    assert len(b.get("/api/perpetual").json()) == 1


def test_members_and_roles(group):
    b, c, sid, cid = group["b"], group["c"], group["sid"], group["cid"]
    # Cara isn't in it: she can't open it, and a stale cookie just shows her own things.
    assert c.post("/api/spaces/switch", json={"id": sid}).status_code == 404
    c.cookies.set(SPACE_COOKIE, sid)
    assert "You're in" not in c.get("/").text
    assert b.post(f"/api/spaces/{sid}/members", json={"email": "nobody@example.com"}).status_code == 400
    r = b.post(f"/api/spaces/{sid}/members", json={"email": " CARA@example.com", "role": "reviewer"})
    assert r.status_code == 201 and {m["name"]: m["role"] for m in r.json()["members"]} == \
        {"Ben Brown": "owner", "Cara Cole": "reviewer"}
    assert b.post(f"/api/spaces/{sid}/members", json={"email": "cara@example.com"}).status_code == 400
    b.post("/api/perpetual", json={"name": "Family birthdays"})
    # A reviewer looks and exports, but changes nothing.
    use(c, sid)
    assert "as a reviewer" in c.get("/").text and len(c.get("/api/perpetual").json()) == 1
    r = c.post("/api/perpetual", json={"name": "Mine"})
    assert r.status_code == 403 and "Reviewers can look" in r.json()["error"]
    pid = c.get("/api/perpetual").json()[0]["id"]
    assert c.post(f"/api/perpetual/{pid}/export", json={}).status_code != 403
    # Her own pages still work, and stay her own.
    assert c.get("/api/settings").status_code == 200
    assert c.put("/api/account/password", json={"old": "correct horse battery", "new": "another long password"}
                 ).status_code == 200
    assert c.get(f"/api/spaces/{sid}").json()["members"][0]["email"] == ""     # only the owner sees emails
    assert c.put(f"/api/spaces/{sid}", json={"name": "Hers"}).status_code == 403
    # An editor changes things, but only the owner finalises or deletes.
    b.put(f"/api/spaces/{sid}/members/{cid}", json={"role": "editor"})
    assert c.post("/api/perpetual", json={"name": "Second"}).status_code == 201
    assert c.post("/api/calendars/2027/finalize", json={"finalized": True}).status_code == 403
    assert c.delete(f"/api/perpetual/{pid}").status_code == 403
    assert b.delete(f"/api/perpetual/{pid}").status_code == 200
    assert b.post("/api/calendars/2027/finalize", json={"finalized": True}).status_code != 403


def test_handing_over_leaving_and_deleting(group):
    b, c, sid, bid, cid, tmp = group["b"], group["c"], group["sid"], group["bid"], group["cid"], group["tmp"]
    b.post(f"/api/spaces/{sid}/members", json={"email": "cara@example.com"})
    assert b.delete(f"/api/spaces/{sid}/members/{bid}").status_code == 400     # the owner can't just leave
    assert b.put(f"/api/spaces/{sid}/members/{cid}", json={"role": "owner"}).status_code == 200
    roles = {m["name"]: m["role"] for m in c.get(f"/api/spaces/{sid}").json()["members"]}
    assert roles == {"Ben Brown": "editor", "Cara Cole": "owner"}
    # Ben adds a photo, then leaves: it stays.
    use(b, sid)
    assert post_photo(b, jpeg(2)).status_code in (200, 201)
    assert b.delete(f"/api/spaces/{sid}/members/{bid}").status_code == 200
    assert b.cookies.get(SPACE_COOKIE) is None
    use(c, sid)
    assert len(c.get("/api/uploads").json()["photos"]) == 1
    assert b.post("/api/spaces/switch", json={"id": sid}).status_code == 404
    # Deleting needs the name.
    assert c.request("DELETE", f"/api/spaces/{sid}", json={"name": "wrong"}).status_code == 400
    assert c.request("DELETE", f"/api/spaces/{sid}", json={"name": "brown FAMILY"}).status_code == 200
    assert not (tmp / "config" / "spaces" / sid).exists() and c.get("/api/spaces").json()["spaces"] == []


def test_deleting_an_account_takes_its_photos_and_hands_over(group):
    b, c, a, sid, bid = group["b"], group["c"], group["a"], group["sid"], group["bid"]
    b.post(f"/api/spaces/{sid}/members", json={"email": "cara@example.com"})
    use(c, sid)
    assert post_photo(c, jpeg(3)).status_code in (200, 201)
    assert post_photo(b, jpeg(4)).status_code in (200, 201)
    space = group["app"].state.services.for_space(sid, group["app"].state.services.spaces.get(sid))
    lib = space._uploads().library()
    assert sorted(p.get("added_by") for p in lib["photos"].values()) == sorted([bid, group["cid"]])
    assert b.request("DELETE", "/api/account", json={"email": "ben@example.com"}).status_code == 200
    sp = c.get(f"/api/spaces/{sid}").json()
    assert [(m["name"], m["role"]) for m in sp["members"]] == [("Cara Cole", "owner")]   # Cara owns it now
    assert len(c.get("/api/uploads").json()["photos"]) == 1                                # Ben's photo went
    # A space with nobody else in it goes with its owner.
    sid2 = c.post("/api/spaces", json={"name": "Just me"}).json()["id"]
    a.delete(f"/api/admin/users/{group['cid']}")
    assert a.get("/api/admin/spaces").json()["spaces"] == []
    assert not (group["tmp"] / "config" / "spaces" / sid2).exists()


def test_storage_limit_is_the_space_s_own(group):
    a, b, sid = group["a"], group["b"], group["sid"]
    assert a.put("/api/admin/policy", json={"space_quota_mb": 7168}).json()["space_quota_mb"] == 7168
    assert b.get(f"/api/spaces/{sid}").json()["quota_mb"] == 7168
    r = a.put(f"/api/admin/spaces/{sid}", json={"quota_mb": 1})
    row = r.json()["spaces"][0]
    assert row["owner"] == "Ben Brown" and row["quota_mb"] == 1 and row["custom_quota"]
    use(b, sid)
    r = post_photo(b, noise(7, px=1400))
    assert r.status_code == 413 and "1 MB" in r.json()["error"]
    a.put(f"/api/admin/spaces/{sid}", json={"quota_mb": -1})                 # back to the default
    assert b.get(f"/api/spaces/{sid}").json()["quota_mb"] == 7168
    assert "Spaces" in a.get("/admin").text
    assert b.get("/api/admin/spaces").status_code == 403


def test_ai_in_a_space_goes_on_the_acting_person_s_bill(group):
    app, b, c, sid, made = group["app"], group["b"], group["c"], group["sid"], group["made"]
    b.post(f"/api/spaces/{sid}/members", json={"email": "cara@example.com"})
    b.put("/api/account/ai/gemini", json={"api_key": "AIza-ben-own-key-1234"})
    services = app.state.services
    space = services.for_space(sid, services.spaces.get(sid))
    from immichcal.web.spaces import _person
    ben = services.for_user(group["bid"], app.state.auth.user(group["bid"]))
    cara = services.for_user(group["cid"], app.state.auth.user(group["cid"]))
    tok = _person.set(ben)
    try:
        assert space.ready_providers() == ["gemini"]
        p = space.ai_provider("gemini")
        assert not isinstance(p, Metered) and made[-1] == ("gemini", "AIza-ben-own-key-1234")
    finally:
        _person.reset(tok)
    # Cara has no key, and the admin shares nothing: nothing is ready for her, in the same space.
    tok = _person.set(cara)
    try:
        assert space.ready_providers() == []
        with pytest.raises(ValueError):
            space.ai_provider("gemini")
    finally:
        _person.reset(tok)
    # With the admin's shared, it's metered on Cara's own allowance, not the space's.
    group["a"].put("/api/ai/providers/gemini", json={"enabled": True, "api_key": "AIza-admin-key-9999"})
    group["a"].put("/api/admin/policy", json={"ai_for_users": True, "ai_monthly_limit": 5})
    tok = _person.set(services.for_user(group["cid"], app.state.auth.user(group["cid"])))
    try:
        p = space.ai_provider("gemini")
        assert isinstance(p, Metered)
        p.edit(b"x", "watercolour")
        assert cara.ai_meter.used() == 1 and ben.ai_meter.used() == 0
    finally:
        _person.reset(tok)
    # Outside a request nobody is acting, so a space can't make pictures.
    with pytest.raises(ValueError, match="Sign in"):
        space.ai_provider("gemini")


def test_jobs_keep_the_request_s_context():
    var = contextvars.ContextVar("who", default=None)
    var.set("ben")
    jobs = JobManager()
    job, _ = jobs.submit("t", 2027, lambda j: var.get())
    jobs.pool.shutdown(wait=True)
    assert job.result == "ben"


def test_switcher_and_pages(group):
    b, c, a, sid = group["b"], group["c"], group["a"], group["sid"]
    page = b.get("/spaces").text
    assert "Make a space" in page and "Pages.spaces()" in page
    head = b.get("/settings").text
    assert 'id="space-pick"' in head and "Brown family" in head and "Settings are your own" in head
    assert "Brown family" not in c.get("/").text                  # not hers
    assert c.get("/api/spaces").json() == {"spaces": [], "current": None}
    assert a.get("/api/spaces").json()["spaces"] == []            # the admin isn't in it either


def test_refusal_rules():
    assert refusal("reviewer", "GET", "/api/decks") is None
    assert refusal("reviewer", "POST", "/api/decks")
    assert refusal("reviewer", "POST", "/api/calendars/2027/vistaprint") is None
    assert refusal("editor", "POST", "/api/calendars/2027/finalize")
    assert refusal("editor", "DELETE", "/api/decks/abc") and refusal("editor", "DELETE", "/api/decks/abc/cards/x") is None
    assert refusal("owner", "POST", "/api/calendars/2027/finalize") is None


def test_local_mode_has_no_spaces(tmp_path):
    from fastapi.testclient import TestClient
    from immichcal.web.app import create_app
    from immichcal.web.config import Paths
    from immichcal.web.service import Service
    c = TestClient(create_app(Service(Paths(str(tmp_path / "c"), str(tmp_path / "o")), environ={}, timeout=5)))
    assert 'id="space-pick"' not in c.get("/settings").text
    assert c.get("/api/spaces").status_code == 404 and c.get("/spaces").status_code == 404

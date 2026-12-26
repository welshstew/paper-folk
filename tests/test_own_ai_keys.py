"""Public mode: people bring their own cloud AI keys (the default), with instructions."""

import pytest

from immichcal.web import ai as AI
from immichcal.web.ai_usage import Metered
from test_accounts import admin_client, invite, public  # noqa: F401  (fixture)
from test_my_data import FakeProvider


@pytest.fixture
def people(public, monkeypatch):  # noqa: F811
    app, svc, tmp = public
    made = []

    def fake_make(name, cfg):
        made.append((name, cfg.get("api_key")))
        return FakeProvider()
    monkeypatch.setattr(AI, "make", fake_make)
    a = admin_client(app)
    b, bid, _ = invite(a, app)
    return app, a, b, bid, made


def ben(app, bid):
    return app.state.services.for_user(bid, app.state.auth.user(bid))


def test_own_keys_by_default_with_instructions(people):
    app, a, b, bid, made = people
    pol = a.get("/api/admin/policy").json()
    assert pol["own_ai_keys"] and not pol["ai_for_users"]
    page = b.get("/settings").text
    for label in ("Google Gemini", "OpenAI", "Black Forest Labs", "xAI"):
        assert label in page
    for link in ("https://aistudio.google.com/apikey", "https://platform.openai.com/api-keys",
                 "https://dashboard.bfl.ai/", "https://console.x.ai/"):
        assert link in page
    assert "spending cap" in page and "Verify Organization" in page
    assert "ComfyUI" not in page and "Local server" not in page
    assert "Not set up yet" in page and not ben(app, bid).ready_providers()


def test_saving_using_and_removing_a_key(people):
    app, a, b, bid, made = people
    r = b.put("/api/account/ai/gemini", json={"api_key": "AIza-ben-own-key-1234", "model": "gemini-3-pro-image"})
    assert r.status_code == 200 and r.json()["own_enabled"] and r.json()["own_key_masked"].endswith("1234")
    assert b.post("/api/account/ai/gemini/test").json()["ok"]
    page = b.get("/settings").text
    assert "AIza-ben-own-key-1234" not in page and "Using your key" in page
    s = ben(app, bid)
    assert s.ready_providers() == ["gemini"]
    p = s.ai_provider("gemini")
    assert not isinstance(p, Metered) and made[-1] == ("gemini", "AIza-ben-own-key-1234")
    # His own key doesn't count towards the allowance, even when it's used up.
    a.put("/api/admin/policy", json={"ai_monthly_limit": 1})
    s = ben(app, bid)
    for _ in range(3):
        s.ai_provider("gemini").edit(b"x", "watercolour")
    assert s.ai_meter.used() == 0
    # The admin's key is never his.
    assert "AIza" not in str(app.state.services.root.settings.ai_public())
    # Bad input.
    assert b.put("/api/account/ai/gemini", json={"model": "dall-e-1"}).status_code == 400
    assert b.put("/api/account/ai/openai", json={"api_key": "short"}).status_code == 400
    assert b.put("/api/account/ai/openai", json={"model": ""}).status_code == 400       # no key yet
    assert b.put("/api/account/ai/comfyui", json={"api_key": "x" * 20}).status_code == 403
    assert b.put("/api/account/ai/local", json={"api_key": "x" * 20}).status_code == 403
    # Switch it off, then remove it.
    b.put("/api/account/ai/gemini", json={"enabled": False})
    assert ben(app, bid).ready_providers() == []
    assert b.delete("/api/account/ai/gemini").status_code == 200
    assert not ben(app, bid).settings.own_ai("gemini")


def test_own_key_first_then_the_admins(people):
    app, a, b, bid, made = people
    a.put("/api/ai/providers/openai", json={"enabled": True, "api_key": "sk-admin-key-999999"})
    a.put("/api/admin/policy", json={"ai_for_users": True})
    assert isinstance(ben(app, bid).ai_provider("openai"), Metered)        # the admin's: metered
    assert "shared by the admin" in b.get("/settings").text
    b.put("/api/account/ai/openai", json={"api_key": "sk-ben-own-key-888888"})
    p = ben(app, bid).ai_provider("openai")
    assert not isinstance(p, Metered) and made[-1] == ("openai", "sk-ben-own-key-888888")
    b.put("/api/account/ai/openai", json={"enabled": False})              # his off: the admin's again
    assert isinstance(ben(app, bid).ai_provider("openai"), Metered)


def test_admin_can_switch_own_keys_off(people):
    app, a, b, bid, made = people
    b.put("/api/account/ai/flux", json={"api_key": "bfl-ben-key-77777"})
    a.put("/api/admin/policy", json={"own_ai_keys": False})
    assert ben(app, bid).ready_providers() == []
    assert b.put("/api/account/ai/flux", json={"api_key": "bfl-ben-key-66666"}).status_code == 403
    assert "switched on here" in b.get("/settings").text
    # The first admin has no "own keys": theirs are the install's.
    assert a.put("/api/account/ai/gemini", json={"api_key": "AIza-admin-123456"}).status_code == 403


def test_keys_stay_out_of_the_download(people):
    import io
    import zipfile
    app, a, b, bid, made = people
    b.put("/api/account/ai/grok", json={"api_key": "xai-ben-secret-55555"})
    z = zipfile.ZipFile(io.BytesIO(b.get("/api/account/data").content))
    assert b"xai-ben-secret" not in b"".join(z.read(n) for n in z.namelist())

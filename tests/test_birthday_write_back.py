"""Optional write-back of birthdays to Immich (more sources, stage G): off by default,
Immich only, dates with a year only, and a missing person.update permission is reported
without losing the Paper Folk save."""

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich

from immichcal.sources import NotSupported, Source
from immichcal.sources.overlay import WithBirthdays
from immichcal.web.app import create_app
from immichcal.web.config import Paths, SettingsStore
from immichcal.web.service import Service

KEY = "secret-key-ABCD1234"


def _app(tmp_path, **world):
    im = MockImmich(key=KEY, **world).__enter__()
    svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
    client = TestClient(create_app(svc))
    assert client.post("/api/settings", json={"immich_url": im.url, "api_key": KEY}).status_code == 200
    return im, client


@pytest.fixture
def app(tmp_path):
    im, client = _app(tmp_path)
    yield im, client
    im.__exit__()


def _ids(client):
    return {p["name"]: p["id"] for p in client.get("/api/birthdays").json()["people"]}


def _puts(im):
    return [r for r in im.world.requests if r.startswith("PUT /api/people/")]


def test_off_by_default_immich_is_not_changed(app):
    im, client = app
    assert client.get("/api/settings").json()["write_birthdays"] is False
    ids = _ids(client)
    r = client.put("/api/birthdays", json={"items": [{"person": ids["Frank Nodob"], "date": "1970-06-01"}]})
    assert r.json() == {"saved": 1, "immich": None}
    assert _puts(im) == []
    assert "read-only access to your library" in client.get("/birthdays").text


def test_switched_on_dates_with_a_year_go_to_immich(app):
    im, client = app
    form = client.get("/settings").text
    assert 'name="write_birthdays"' in form and "person.update" in form
    assert client.post("/api/settings", json={"write_birthdays": True}).json()["write_birthdays"] is True
    page = client.get("/birthdays").text
    assert "also sets it in Immich" in page and "saves birthdays to it" in page

    ids = _ids(client)
    r = client.put("/api/birthdays", json={"items": [
        {"person": ids["Frank Nodob"], "date": "1970-06-01"},   # a year: to Immich too
        {"person": ids["Alice Smith"], "date": "--03-14"},      # no year: Paper Folk only
        {"person": ids["Bob Smith"], "date": None}]})           # removed here, not in Immich
    assert r.json() == {"saved": 3, "immich": {"written": 1, "no_year": 1, "error": None,
                                                    "label": "Immich"}}
    assert _puts(im) == [f"PUT /api/people/{ids['Frank Nodob']}"]
    assert im.world.person_by_id[ids["Frank Nodob"]]["birthDate"] == "1970-06-01"
    assert im.world.person_by_id[ids["Bob Smith"]]["birthDate"] == "1987-03-22"   # unchanged

    # Switched off again: back to read-only.
    client.post("/api/settings", json={"write_birthdays": False})
    client.put("/api/birthdays", json={"items": [{"person": ids["Frank Nodob"], "date": "1971-06-01"}]})
    assert len(_puts(im)) == 1


def test_missing_permission_is_reported_and_paper_folk_keeps_the_date(tmp_path):
    im, client = _app(tmp_path, person_update=False)
    try:
        client.post("/api/settings", json={"write_birthdays": True})
        ids = _ids(client)
        r = client.put("/api/birthdays", json={"items": [
            {"person": ids["Frank Nodob"], "date": "1970-06-01"},
            {"person": ids["Dan Brown"], "date": "1990-08-06"}]}).json()
        assert r["saved"] == 2 and r["immich"]["written"] == 0
        assert "person.update" in r["immich"]["error"]
        assert len(_puts(im)) == 1   # stops at the first refusal
        people = {p["name"]: p for p in client.get("/api/birthdays").json()["people"]}
        assert people["Frank Nodob"]["date"] == "1970-06-01" and people["Frank Nodob"]["from"] == "manual"
    finally:
        im.__exit__()


def test_only_immich_can_be_written(tmp_path):
    store = SettingsStore(Paths(str(tmp_path), str(tmp_path / "o")), environ={})
    store.save(write_birthdays=True)
    assert store.effective()["write_birthdays"] is True
    for kind in ("photoprism", "folder"):
        store.save(source=kind)
        assert store.effective()["write_birthdays"] is False
    store.save(source="immich")
    assert store.effective()["write_birthdays"] is True   # remembered


def test_contract():
    with pytest.raises(NotSupported):
        Source().set_birthday("p1", "2000-01-01")

    class Fake(Source):
        features = frozenset({"save_birthdays"})
        calls = []

        def set_birthday(self, person_id, date):
            self.calls.append((person_id, date))
    f = Fake()
    WithBirthdays(f, {}).set_birthday("p1", "2000-01-01")
    assert f.calls == [("p1", "2000-01-01")]


# --------------------------------------------- "Copy these birthdays to Immich" (one-off)
def test_copy_lists_only_what_immich_lacks(app):
    im, client = app
    ids = _ids(client)
    assert "Copy these birthdays" not in client.get("/birthdays").text   # nothing to copy yet
    client.put("/api/birthdays", json={"items": [
        {"person": ids["Frank Nodob"], "date": "1960-06-01"},     # Immich has none
        {"person": ids["Alice Smith"], "date": "1985-03-15"},     # Immich has 1985-03-14
        {"person": ids["Bob Smith"], "date": "1987-03-22"},       # the same as Immich's
        {"person": ids["Carol Jones"], "date": "--02-29"}]})      # no year
    v = client.get("/api/birthdays").json()
    assert v["can_copy"] and not v["write_back"]
    assert {p["name"]: (p["date"], p["was"]) for p in v["to_copy"]} == {
        "Frank Nodob": ("1960-06-01", None), "Alice Smith": ("1985-03-15", "1985-03-14")}
    assert [p["name"] for p in v["copy_no_year"]] == ["Carol Jones"]
    page = client.get("/birthdays").text
    assert "Copy these birthdays to Immich" in page and "Copy 2 birthdays to Immich" in page
    assert "can&#39;t be copied" in page or "can't be copied" in page
    assert "person.update" in page
    assert _puts(im) == []    # listing changes nothing


def test_copy_writes_with_the_switch_off(app):
    im, client = app
    ids = _ids(client)
    client.put("/api/birthdays", json={"items": [
        {"person": ids["Frank Nodob"], "date": "1960-06-01"},
        {"person": ids["Carol Jones"], "date": "--02-29"}]})
    r = client.post("/api/birthdays/copy").json()
    assert r == {"written": 1, "no_year": 1, "error": None, "label": "Immich"}
    frank = next(p for p in im.world.people if p["name"] == "Frank Nodob")
    assert frank["birthDate"] == "1960-06-01" and len(_puts(im)) == 1
    v = client.get("/api/birthdays").json()
    assert v["to_copy"] == []                       # Immich has it now
    assert "Copy these birthdays" not in client.get("/birthdays").text   # only the no-year one is left
    assert next(p for p in v["people"] if p["name"] == "Frank Nodob")["date"] == "1960-06-01"
    assert client.post("/api/birthdays/copy").json()["written"] == 0   # copying again does nothing


def test_copy_reports_a_missing_permission(tmp_path):
    im, client = _app(tmp_path, person_update=False)
    try:
        ids = _ids(client)
        client.put("/api/birthdays", json={"items": [{"person": ids["Frank Nodob"], "date": "1960-06-01"}]})
        r = client.post("/api/birthdays/copy").json()
        assert r["written"] == 0 and "person.update" in r["error"]
        assert client.get("/api/birthdays").json()["to_copy"]   # still there to try again
    finally:
        im.__exit__()


def test_no_copy_for_sources_without_birthdays(tmp_path):
    from mock_photoprism import APP_PASSWORD, MockPhotoPrism
    with MockPhotoPrism() as pp:
        svc = Service(Paths(str(tmp_path / "c"), str(tmp_path / "o")), environ={}, timeout=5)
        client = TestClient(create_app(svc))
        client.post("/api/settings", json={"source": "photoprism"})
        client.post("/api/settings", json={"immich_url": pp.url, "api_key": APP_PASSWORD})
        ids = _ids(client)
        client.put("/api/birthdays", json={"items": [{"person": ids["Frank Nodob"], "date": "1960-06-01"}]})
        assert client.get("/api/birthdays").json()["can_copy"] is False
        assert "Copy these birthdays" not in client.get("/birthdays").text
        r = client.post("/api/birthdays/copy")
        assert r.status_code == 400 and "can't store birthdays" in r.text

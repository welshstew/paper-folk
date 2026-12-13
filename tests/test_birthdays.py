"""Birthdays kept in Paper Folk (more sources, stage B): reading contacts files, matching
them to people, and using the dates (with or without a year) across the app."""

import datetime as dt
import os

import pytest
from fastapi.testclient import TestClient
from mock_immich import MockImmich, uid

from immichcal.birthdays import match, norm, read_contacts, read_date
from immichcal.dates import birthday_in, birthday_str, birthday_text, has_year, parse_birth, parse_birthday
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service

KEY = "secret-key-ABCD1234"
YEAR = 2027
ALICE, BOB, FRANK = uid("person:Alice Smith"), uid("person:Bob Smith"), uid("person:Frank Nodob")

# Fictional contacts in the formats phones and services export.
IPHONE = ("BEGIN:VCARD\r\nVERSION:3.0\r\nN:Smith;Alice;;;\r\nFN:Alice Smith\r\nTEL;type=CELL:+44 7700 900000\r\n"
          "BDAY;X-APPLE-OMIT-YEAR=1604:1604-03-14\r\nEND:VCARD\r\n"
          "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Smith;Robert;;;\r\nFN:Robert Smith\r\nNICKNAME:Bob\r\n"
          "item1.BDAY;value=date:1987-03-22\r\nEND:VCARD\r\n")
ANDROID = ("BEGIN:VCARD\nVERSION:2.1\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Jones;Car=C3=B6l;;;\n"
           "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Car=C3=B6l Jo=\nnes\nBDAY:20000229\nEND:VCARD\n"
           "BEGIN:VCARD\nVERSION:4.0\nFN:Nodob\\, Frank\nNOTE:Folded\n  note\nBDAY:--0601\nEND:VCARD\n"
           "BEGIN:VCARD\nFN:No Birthday\nEND:VCARD\n")
GOOGLE_CSV = ("First Name,Middle Name,Last Name,Birthday,E-mail 1 - Value\n"
              "Eve,,Brown,2015-12-25,eve@example.com\nFrank,,Nodob,--06-01,\nZed,,Nobody,,\n")


# --------------------------------------------------------------------------- dates
def test_birthdays_without_a_year():
    d = parse_birthday("--02-29")
    assert d and not has_year(d) and birthday_str(d) == "--02-29" and birthday_text(d) == "29 February"
    assert birthday_in(2027, d) == dt.date(2027, 2, 28) and birthday_in(2028, d) == dt.date(2028, 2, 29)
    # Anything that needs a year treats it as unknown.
    assert parse_birth("--02-29") is None and parse_birth(birthday_str(d)) is None
    assert parse_birth("0004-02-29") is None
    full = parse_birthday("1985-03-14")
    assert has_year(full) and birthday_str(full) == "1985-03-14" and birthday_text(full) == "14 March 1985"
    assert parse_birthday("--13-01") is None and parse_birthday("nope") is None


@pytest.mark.parametrize("value, omit, want", [
    ("1985-03-14", None, "1985-03-14"), ("19850314", None, "1985-03-14"),
    ("1985-03-14T00:00:00Z", None, "1985-03-14"), ("--03-14", None, "--03-14"), ("--0314", None, "--03-14"),
    ("1604-03-14", 1604, "--03-14"), ("1604-03-14", None, "--03-14"), ("2000-02-29", None, "2000-02-29"),
    ("2001-02-29", None, None), ("3000-01-01", None, None), ("14/03/1985", None, None), ("", None, None),
])
def test_read_date(value, omit, want):
    assert read_date(value, omit) == want


# --------------------------------------------------------------------------- files
def test_read_vcards():
    got = read_contacts(IPHONE, "contacts.vcf") + read_contacts(ANDROID, "x.vcf")
    assert got == [
        {"name": "Alice Smith", "nicknames": [], "date": "--03-14"},
        {"name": "Robert Smith", "nicknames": ["Bob"], "date": "1987-03-22"},
        {"name": "Caröl Jones", "nicknames": [], "date": "2000-02-29"},
        {"name": "Nodob, Frank", "nicknames": [], "date": "--06-01"},
    ]
    # Only names and birthdays come out: no phone numbers, notes or e-mail addresses.
    assert all(set(c) == {"name", "nicknames", "date"} for c in got)


def test_read_csv():
    assert read_contacts(GOOGLE_CSV, "google.csv") == [
        {"name": "Eve Brown", "nicknames": [], "date": "2015-12-25"},
        {"name": "Frank Nodob", "nicknames": [], "date": "--06-01"}]
    assert read_contacts("Name;Birthday\nDan Brown;1990-08-05\n", "s.csv") == [
        {"name": "Dan Brown", "nicknames": [], "date": "1990-08-05"}]
    with pytest.raises(ValueError):
        read_contacts("Name,Phone\nDan,1\n", "s.csv")
    with pytest.raises(ValueError):
        read_contacts("just some words", "notes.txt")
    with pytest.raises(ValueError):
        read_contacts("BEGIN:VCARD\n" + "x" * (5 * 1024 * 1024 + 1), "big.vcf")


def test_match():
    assert norm("  Zoë  O'Brien ") == "zoe obrien" and norm("Smith, Alice") == "alice smith"
    contacts = read_contacts(IPHONE, "a.vcf") + read_contacts(ANDROID, "b.vcf") + [
        {"name": "Dan Brown", "nicknames": [], "date": "1990-08-05"},
        {"name": "Dan Brown", "nicknames": [], "date": "1991-08-05"},
        {"name": "Eve Rose Brown", "nicknames": [], "date": "2015-12-25"}]
    people = [{"id": "a", "name": "Alice Smith", "birthDate": "1985-03-14"},
              {"id": "b", "name": "Bob Smith", "birthDate": None},
              {"id": "c", "name": "Carol Jones", "birthDate": None},
              {"id": "d", "name": "Dan Brown", "birthDate": None},
              {"id": "e", "name": "Eve Brown", "birthDate": None},
              {"id": "f", "name": "Frank Nodob", "birthDate": "1960-06-01"},
              {"id": "h", "name": "Hidden Henry", "birthDate": None},
              {"id": "u", "name": "", "birthDate": None}]
    rows = {r["id"]: r for r in match(people, contacts)}
    assert "u" not in rows
    # Alice: same day and month, no year: adds nothing, so it is not offered.
    assert rows["a"]["match"] == "sure" and rows["a"]["same"] and not rows["a"]["tick"]
    assert rows["b"]["match"] == "likely" and rows["b"]["contact"] == "Robert Smith" and not rows["b"]["tick"]
    assert rows["c"]["match"] == "sure" and rows["c"]["tick"] and rows["c"]["date"] == "2000-02-29"
    # Two contacts called Dan Brown with different dates: someone has to choose.
    assert rows["d"]["match"] == "likely" and rows["d"]["others"] and not rows["d"]["tick"]
    assert rows["e"]["match"] == "likely" and rows["e"]["contact"] == "Eve Rose Brown"
    assert rows["f"]["match"] == "sure" and rows["f"]["same"]
    assert rows["h"]["match"] is None and rows["h"]["date"] is None


# --------------------------------------------------------------------------- web
@pytest.fixture
def app(tmp_path):
    with MockImmich(key=KEY) as m:
        svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
        client = TestClient(create_app(svc))
        assert client.post("/api/settings", json={"immich_url": m.url, "api_key": KEY}).status_code == 200
        yield client, svc, tmp_path


def run_job(client, svc, path):
    r = client.post(path, json={})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    return client.get(f"/api/jobs/{job.id}").json()


def person(client, pid):
    return next(p for p in client.get("/api/birthdays").json()["people"] if p["id"] == pid)


def test_set_birthdays_by_hand(app):
    client, svc, tmp = app
    frank = person(client, FRANK)
    assert frank["date"] is None and frank["from"] is None and frank["link"].endswith(f"/people/{FRANK}")
    assert person(client, ALICE)["from"] == "immich" and person(client, ALICE)["date"] == "1985-03-14"
    assert "Frank Nodob" in client.get("/people").text  # in the "no date of birth" panel

    r = client.put("/api/birthdays", json={"items": [{"person": FRANK, "date": "1961-06-01"},
                                                     {"person": ALICE, "date": "1985-03-15"}]})
    assert r.status_code == 200, r.text
    assert person(client, FRANK)["date"] == "1961-06-01" and person(client, FRANK)["from"] == "manual"
    alice = person(client, ALICE)
    assert alice["date"] == "1985-03-15" and alice["source_date"] == "1985-03-14"
    page = client.get("/birthdays").text
    assert "Frank Nodob" in page and "Set here" in page and "Use Immich" in page

    # Back to the Immich date.
    assert client.put("/api/birthdays", json={"items": [{"person": ALICE, "date": None}]}).status_code == 200
    assert person(client, ALICE)["date"] == "1985-03-14" and person(client, ALICE)["from"] == "immich"

    for bad in ("1985-13-01", "next tuesday", (dt.date.today() + dt.timedelta(days=2)).isoformat()):
        assert client.put("/api/birthdays", json={"items": [{"person": FRANK, "date": bad}]}).status_code == 400
    assert client.put("/api/birthdays", json={"items": [{"person": "../x", "date": "2000-01-01"}]}).status_code in (400, 404)


def test_birthdays_go_on_the_calendars(app):
    client, svc, tmp = app
    # Frank has no date in Immich; give him one without a year, and Bob a different date.
    client.put("/api/birthdays", json={"items": [{"person": FRANK, "date": "--06-01"},
                                                 {"person": BOB, "date": "1987-04-22"}]})
    assert run_job(client, svc, f"/api/calendars/{YEAR}/generate")["status"] == "done"
    june = client.get(f"/api/calendars/{YEAR}/months/6").json()
    assert "Frank Nodob" in [b["name"] for b in june["birthdays"]]
    march = client.get(f"/api/calendars/{YEAR}/months/3").json()
    april = client.get(f"/api/calendars/{YEAR}/months/4").json()
    assert "Bob Smith" not in [b["name"] for b in march["birthdays"]]
    assert "Bob Smith" in [b["name"] for b in april["birthdays"]]
    # No age for a birthday without a year.
    page = client.get(f"/calendars/{YEAR}/page/6?bare=1").text
    assert "Frank" in page and "turns" not in page.split("Frank")[1][:200]

    # Perpetual calendar: on the 1st of June, with no year.
    pid = client.post("/api/perpetual", json={"name": "Wall"}).json()["id"]
    choices = client.get(f"/api/perpetual/{pid}/people").json()["people"]
    assert next(p for p in choices if p["id"] == FRANK)["born"] == "--06-01"
    assert run_job(client, svc, f"/api/perpetual/{pid}/generate")["status"] == "done"
    v = client.get(f"/api/perpetual/{pid}").json()
    june_p = next(m for m in v["months"] if m["month"] == 6)
    assert {"id": FRANK, "name": "Frank Nodob", "day": 1, "year": None} in june_p["birthdays"]

    # Pages that need a year still treat Frank as having no date of birth.
    assert FRANK not in {p["id"] for p in svc.years_people()}
    assert next(p for p in svc.bday_people() if p["id"] == FRANK)["born"] is None
    up = client.get("/api/birthdays/upcoming?days=366").json()
    frank_up = next(u for u in up if u["id"] == FRANK)
    assert frank_up["age"] is None


def test_import_contacts(app):
    client, svc, tmp = app
    r = client.post("/api/birthdays/read", json={"filename": "contacts.vcf", "text": IPHONE + ANDROID})
    assert r.status_code == 200, r.text
    v = r.json()
    rows = {x["name"]: x for x in v["rows"]}
    assert v["contacts"] == 4 and v["file"] == "contacts.vcf"
    assert rows["Alice Smith"]["same"] and rows["Bob Smith"]["match"] == "likely"
    assert rows["Carol Jones"]["match"] == "sure" and rows["Carol Jones"]["current"] == "2000-02-29"
    assert rows["Frank Nodob"]["tick"] and rows["Frank Nodob"]["date_shown"] == "1 June"
    assert [c["name"] for c in v["choices"]] == sorted((c["name"] for c in v["choices"]), key=str.casefold)
    # Reading saves nothing, and the file is not kept anywhere.
    assert person(client, FRANK)["date"] is None
    for root, _dirs, files in os.walk(tmp):
        for f in files:
            assert "7700 900000" not in open(os.path.join(root, f), "rb").read().decode("utf-8", "replace")

    client.put("/api/birthdays", json={"items": [{"person": FRANK, "date": "--06-01", "from": "contacts.vcf"}]})
    assert person(client, FRANK)["from"] == "contacts.vcf"
    assert client.post("/api/birthdays/read", json={"filename": "x.txt", "text": "hello"}).status_code == 400

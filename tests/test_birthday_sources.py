"""Birthdays from a contacts server (CardDAV) or a birthday calendar (stage C)."""

import json
import os

import pytest
from fake_carddav import PASSWORD, USER, FakeDav
from fastapi.testclient import TestClient
from mock_immich import MockImmich, uid

from immichcal.birthdays import read_contacts
from immichcal.carddav import FetchError, _check_url, address_books, carddav_contacts, ics_contacts
from immichcal.web.app import create_app
from immichcal.web.config import Paths
from immichcal.web.service import Service

KEY = "secret-key-ABCD1234"
FRANK, CAROL = uid("person:Frank Nodob"), uid("person:Carol Jones")

ICS_KINDS = """BEGIN:VCALENDAR\r
BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:19850314\r\nSUMMARY:\U0001F382 Alice Smith (1985)\r\nRRULE:FREQ=YEARLY\r
X-NEXTCLOUD-BC-FIELD-TYPE:BDAY\r\nX-NEXTCLOUD-BC-UNKNOWN-YEAR:0\r\nX-NEXTCLOUD-BC-YEAR:1985\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20100704\r\nSUMMARY:\U0001F48D Wedding\r\nRRULE:FREQ=YEARLY\r
X-NEXTCLOUD-BC-FIELD-TYPE:ANNIVERSARY\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20190322\r\nSUMMARY:Bob Smith's birthday\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nDTSTART:20200229T000000Z\r\nSUMMARY:Birthday: Carol Jones\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20210805\r\nSUMMARY:Dan Brown Geburtstag\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20210805\r\nSUMMARY:Dentist\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20210805\r\nSUMMARY:Eve's birthday party\r\nEND:VEVENT\r
END:VCALENDAR\r
"""


def test_read_birthday_calendars():
    assert read_contacts(ICS_KINDS, "birthdays.ics") == [
        {"name": "Alice Smith", "nicknames": [], "date": "1985-03-14"},   # Nextcloud gives the year
        {"name": "Bob Smith", "nicknames": [], "date": "--03-22"},        # 2019 is not his birth year
        {"name": "Carol Jones", "nicknames": [], "date": "--02-29"},
        {"name": "Dan Brown", "nicknames": [], "date": "--08-05"},
    ]  # no anniversary, no yearly dentist, no one-off party


@pytest.fixture(scope="module")
def dav():
    with FakeDav() as d:
        yield d


def test_finds_address_books(dav):
    books = address_books(dav.url, USER, PASSWORD)          # from the server's root
    assert sorted(books) == [f"{dav.url}/dav/addressbooks/ann/family/", f"{dav.url}/dav/addressbooks/ann/work/"]
    book = f"{dav.url}/dav/addressbooks/ann/family/"
    assert address_books(book, USER, PASSWORD) == [book]    # an address book's own address
    got = carddav_contacts(dav.url, USER, PASSWORD)
    assert sorted((c["name"], c["date"]) for c in got) == [
        ("Frank Nodob", "1961-06-01"), ("Pat Neighbour", "1970-09-09"), ("Robert Smith", "--03-22")]
    assert all(set(c) == {"name", "nicknames", "date"} for c in got)  # no phone or e-mail


def test_server_errors_are_clear(dav):
    with pytest.raises(FetchError, match="user name or password"):
        carddav_contacts(dav.url, USER, "wrong")
    with pytest.raises(FetchError, match="https://"):
        carddav_contacts("ftp://example.com", USER, PASSWORD)
    with pytest.raises(FetchError, match="Could not reach"):
        carddav_contacts("http://127.0.0.1:9/dav/", USER, PASSWORD)
    with pytest.raises(FetchError, match="isn't a calendar"):
        ics_contacts(f"{dav.url}/not-a-calendar")
    assert [c["name"] for c in ics_contacts(dav.url + "/birthdays.ics")] == ["Frank Nodob", "Carol Jones"]
    assert _check_url("webcal://cal.example.com/b.ics") == "https://cal.example.com/b.ics"


@pytest.fixture
def app(tmp_path, dav):
    with MockImmich(key=KEY) as m:
        svc = Service(Paths(str(tmp_path / "config"), str(tmp_path / "output")), environ={}, timeout=5)
        client = TestClient(create_app(svc))
        assert client.post("/api/settings", json={"immich_url": m.url, "api_key": KEY}).status_code == 200
        yield client, svc, tmp_path


def test_check_a_contacts_server(app, dav):
    client, svc, tmp = app
    assert client.post("/api/birthdays/check", json={"source": "carddav"}).status_code == 400  # not set up
    r = client.put("/api/birthday-sources", json={"carddav": {"url": dav.url, "user": USER, "password": PASSWORD}})
    assert r.status_code == 200, r.text
    pub = r.json()["carddav"]
    assert pub["ready"] and pub["has_password"] and pub["password_masked"] == "••••••••"
    assert PASSWORD[-4:] not in json.dumps(r.json())
    assert PASSWORD not in client.get("/birthdays").text and PASSWORD not in client.get("/api/birthday-sources").text
    # A masked password from the form keeps the saved one.
    client.put("/api/birthday-sources", json={"carddav": {"url": dav.url, "user": USER, "password": pub["password_masked"]}})
    assert svc.settings.birthday_sources()["carddav"]["password"] == PASSWORD

    v = client.post("/api/birthdays/check", json={"source": "carddav"}).json()
    rows = {x["name"]: x for x in v["rows"]}
    assert v["file"].startswith("the contacts server 127.0.0.1") and v["contacts"] == 3
    assert rows["Frank Nodob"]["match"] == "sure" and rows["Frank Nodob"]["tick"]
    assert rows["Bob Smith"]["match"] == "likely"
    # Nothing saved yet, and no phone number or e-mail written anywhere.
    assert client.get("/api/birthdays").json()["people"]
    for root, _d, files in os.walk(tmp):
        for f in files:
            text = open(os.path.join(root, f), "rb").read().decode("utf-8", "replace")
            assert "7700 900123" not in text and "pat@example.com" not in text

    client.put("/api/birthday-sources", json={"carddav": {"clear": True}})
    assert not client.get("/api/birthday-sources").json()["carddav"]["ready"]


def test_check_a_birthday_calendar(app, dav):
    client, svc, _tmp = app
    secret = f"{dav.url}/birthdays.ics"
    assert client.put("/api/birthday-sources", json={"ics": {"url": "file:///etc/passwd"}}).status_code == 400
    pub = client.put("/api/birthday-sources", json={"ics": {"url": secret}}).json()["ics"]
    assert pub["ready"] and "birthdays.ics" not in json.dumps(pub)  # the secret address is not shown
    v = client.post("/api/birthdays/check", json={"source": "ics"}).json()
    rows = {x["name"]: x for x in v["rows"]}
    assert rows["Frank Nodob"]["date"] == "--06-01" and rows["Frank Nodob"]["tick"]
    assert rows["Carol Jones"]["same"]  # 29 Feb 2000 is already in Immich
    assert client.post("/api/birthdays/check", json={"source": "nope"}).status_code == 400

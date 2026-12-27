"""Spaces stage 4: what's new, edit conflicts and live pages."""

from immichcal.web.activity import covers, describe
from test_accounts import admin_client, invite, public  # noqa: F401  (fixtures)
from test_spaces import group, use  # noqa: F401  (fixture)
from test_spaces_review import YEAR, cal  # noqa: F401  (fixture)


def seq_of(client):
    import re
    return int(re.search(r'data-seq="(\d+)"', client.get("/").text).group(1))


def test_targets_and_descriptions():
    assert covers("cal:2027", "cal:2027:3") and covers("cal:2027:3", "cal:2027:3")
    assert not covers("cal:2027:3", "cal:2027:4") and not covers("cal:2027:1", "cal:2027:12")
    assert describe("GET", "/api/calendars/2027/months/3/cycle", None) is None
    assert describe("POST", "/api/calendars/2027/export", None) is None           # exports change nothing
    assert describe("POST", "/api/decks/0123456789ab/export", None) is None
    kind, target, text, url = describe("POST", "/api/calendars/2027/months/3/cycle", None)
    assert (kind, target, text, url) == ("edit", "cal:2027:3", "changed March 2027", "/calendar/2027/month/3")
    assert describe("PUT", "/api/decks/0123456789ab/cards/AS", None)[1:3] == ("deck:0123456789ab:AS", "changed a card in a deck")
    assert describe("POST", "/api/uploads/photos", None)[:3] == ("photos", "photos", "added photos")


def test_whats_new_and_badges(cal):
    b, c, d, sid = cal["b"], cal["c"], cal["d"], cal["sid"]
    url = f"/api/spaces/{sid}/activity"
    b.post(f"{url}/seen")
    start = seq_of(d)
    r = d.post(f"/api/calendars/{YEAR}/months/3/reshuffle")
    assert r.status_code == 200 and r.headers["X-PF-Seq"].isdigit()
    d.post(f"/api/calendars/{YEAR}/months/3/reshuffle")            # a run of edits is one entry
    c.post(f"/api/spaces/{sid}/review/comments", json={"target": f"cal:{YEAR}:3", "text": "Nice"})
    got = b.get(url).json()
    assert got["unread"] == 2
    texts = [(e["name"], e["text"], e["new"]) for e in got["events"][:2]]
    assert texts == [("Cara Cole", "commented on March 2027", True), ("Dee Dunn", "changed March 2027", True)]
    assert got["events"][1]["url"] == f"/calendar/{YEAR}/month/3"
    assert 'id="whats-new-n">2<' in b.get("/").text
    # Elsewhere, the switcher shows there's something new.
    use(b, None)
    home = b.get("/").text
    assert "new-dot" in home and "2 new" in home
    use(b, sid)
    # Live pages ask for what others did since their seq; your own changes aren't news.
    assert [e["text"] for e in d.get(f"{url}?since={start}").json()["events"]] == ["commented on March 2027"]
    b.post(f"{url}/seen")
    assert b.get(url).json()["unread"] == 0 and 'id="whats-new-n" hidden' in b.get("/").text
    assert cal["a"].get(url).status_code == 404                     # Ada isn't in the space
    # A deleted account's activity goes too.
    cal["a"].delete(f"/api/admin/users/{cal['cid']}")
    assert all(e["text"] != "commented on March 2027" for e in b.get(url).json()["events"])


def test_editing_what_someone_else_just_changed(cal):
    b, d = cal["b"], cal["d"]
    ben_saw = seq_of(b)
    assert d.post(f"/api/calendars/{YEAR}/months/3/reshuffle").status_code == 200
    # Ben's page is out of date for March: his change is refused, with who and what.
    r = b.post(f"/api/calendars/{YEAR}/months/3/reshuffle", headers={"X-PF-Seen": str(ben_saw)})
    assert r.status_code == 409 and r.json()["code"] == "changed"
    assert r.json()["error"].startswith("Dee Dunn changed March 2027 a moment ago. Reload")
    # Other months are fine, and so is March once he's reloaded.
    assert b.post(f"/api/calendars/{YEAR}/months/4/reshuffle", headers={"X-PF-Seen": str(ben_saw)}).status_code == 200
    assert b.post(f"/api/calendars/{YEAR}/months/3/reshuffle", headers={"X-PF-Seen": str(seq_of(b))}).status_code == 200
    # His own changes never count against him; comments don't either.
    dee_saw = seq_of(d)
    cal["c"].post(f"/api/spaces/{cal['sid']}/review/comments", json={"target": f"cal:{YEAR}:5", "text": "Hm"})
    assert d.post(f"/api/calendars/{YEAR}/months/5/reshuffle", headers={"X-PF-Seen": str(dee_saw)}).status_code == 200
    assert d.post(f"/api/calendars/{YEAR}/months/5/reshuffle", headers={"X-PF-Seen": str(dee_saw)}).status_code == 200
    # Changing the whole calendar touches every month.
    b.put(f"/api/calendars/{YEAR}/options", json={})
    r = d.post(f"/api/calendars/{YEAR}/months/5/reshuffle", headers={"X-PF-Seen": str(dee_saw)})
    assert r.status_code == 409, r.text
    # Without the header (an older page, a script) nothing is checked.
    assert d.post(f"/api/calendars/{YEAR}/months/5/reshuffle").status_code == 200

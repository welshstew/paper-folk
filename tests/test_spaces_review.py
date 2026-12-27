"""Spaces stage 3: reviewing together. Comments, votes on photos and each member's sign-off."""

import pytest

from test_accounts import admin_client, invite, public  # noqa: F401  (fixtures)
from test_spaces import group, use, wait  # noqa: F401  (fixture)
from test_uploads import jpeg, post_photo

YEAR = 2027


@pytest.fixture
def cal(group):
    """Ben's space with a calendar made from uploads; Cara reviews and Dee edits."""
    a, b, c, sid = group["a"], group["b"], group["c"], group["sid"]
    d, did, _ = invite(a, group["app"], name="Dee Dunn", email="dee@example.com")
    assert b.post(f"/api/spaces/{sid}/members", json={"email": "cara@example.com", "role": "reviewer"}).status_code == 201
    assert b.post(f"/api/spaces/{sid}/members", json={"email": "dee@example.com", "role": "editor"}).status_code == 201
    use(c, sid)
    use(d, sid)
    people = {}
    for name, born in [("Alice Smith", "1985-03-14"), ("Dan Brown", "1990-08-05")]:
        people[name] = b.post("/api/uploads/people", json={"name": name, "birthday": born}).json()["id"]
    for i in range(8):
        pid = post_photo(b, jpeg(200 + i, taken=f"20{10 + i}:0{1 + i % 9}:10 12:00:00")).json()["id"]
        who = people["Alice Smith"] if i % 2 else people["Dan Brown"]
        b.put(f"/api/uploads/photos/{pid}", json={"faces": [{"box": [0.3, 0.2, 0.6, 0.6], "person": who}]})
    r = b.post(f"/api/calendars/{YEAR}/generate", json={})
    assert r.status_code == 202, r.text
    assert wait(b, r.json())["status"] == "done"
    return {**group, "d": d, "did": did}


def test_comments_and_hearts(cal):
    b, c, d, sid = cal["b"], cal["c"], cal["d"], cal["sid"]
    url, t = f"/api/spaces/{sid}/review", f"cal:{YEAR}:3"
    # Cara, a reviewer, comments: that's what reviewers are for.
    r = c.post(f"{url}/comments", json={"target": t, "text": "  Love the beach one!  "})
    assert r.status_code == 201, r.text
    mine = r.json()["comments"][0]
    assert mine["text"] == "Love the beach one!" and mine["mine"] and mine["can_delete"] and mine["name"] == "Cara Cole"
    seen = b.get(f"{url}?target={t}").json()["comments"][0]
    assert not seen["mine"] and seen["can_delete"]            # the owner may delete any comment
    seen = d.get(f"{url}?target={t}").json()["comments"][0]
    assert not seen["can_delete"]
    assert d.delete(f"{url}/comments/{mine['id']}?target={t}").status_code == 403
    assert c.post(f"{url}/comments", json={"target": t, "text": "   "}).status_code == 400
    assert c.post(f"{url}/comments", json={"target": "cal:2027:13", "text": "hi"}).status_code == 404
    assert c.post(f"{url}/comments", json={"target": "../x", "text": "hi"}).status_code == 404
    # Hearts on a photo of the month.
    photo = b.get(f"/api/calendars/{YEAR}/months/3").json()["photos"][0]["id"]
    c.post(f"{url}/votes", json={"target": t, "item": photo})
    v = d.post(f"{url}/votes", json={"target": t, "item": photo}).json()["votes"][photo]
    assert v["count"] == 2 and v["mine"] and v["names"] == ["Cara Cole", "Dee Dunn"]
    v = d.post(f"{url}/votes", json={"target": t, "item": photo, "on": False}).json()["votes"][photo]
    assert v["count"] == 1 and not v["mine"]
    # Cards have comments and hearts too.
    card = "deck:0123456789ab:AS"
    assert c.post(f"{url}/comments", json={"target": card, "text": "Grandma here?"}).status_code == 201
    assert c.post(f"{url}/votes", json={"target": card, "item": "photo-1"}).json()["votes"]["photo-1"]["count"] == 1
    # Ada isn't in the space.
    assert cal["a"].get(f"{url}?target={t}").status_code == 404
    # She deletes her own; the page has the boxes.
    assert c.delete(f"{url}/comments/{mine['id']}?target={t}").json()["comments"] == []
    page = c.get(f"/calendar/{YEAR}/month/3").text
    assert 'class="review-box"' in page and 'data-space-role="reviewer"' in page and "I'm happy with March" in page


def test_sign_off_and_the_owner_approves(cal):
    b, c, d, sid = cal["b"], cal["c"], cal["d"], cal["sid"]
    url, t = f"/api/spaces/{sid}/review", f"cal:{YEAR}:3"
    # Approving straight away is the owner's sign-off now: others are refused.
    assert c.post(f"/api/calendars/{YEAR}/months/3/approve", json={"approved": True}).status_code == 403
    assert d.post(f"/api/calendars/{YEAR}/months/3/approve", json={"approved": True}).status_code == 403
    s = c.post(f"{url}/signoff", json={"target": t}).json()["signoff"]
    assert s["count"] == 1 and s["of"] == 3 and s["mine"] and s["happy"] == ["Cara Cole"]
    assert s["waiting"] == ["Ben Brown", "Dee Dunn"]
    assert not b.get(f"/api/calendars/{YEAR}/months/3").json()["approved"]   # not the owner: advice only
    r = b.post(f"{url}/signoff", json={"target": t}).json()
    assert r["state"]["approved"] == [3] and r["signoff"]["happy"] == ["Ben Brown", "Cara Cole"]
    assert b.get(f"/api/calendars/{YEAR}/months/3").json()["approved"]
    summary = b.get(f"{url}/calendar/{YEAR}").json()
    assert summary["months"]["3"]["count"] == 2 and summary["waiting"]["Dee Dunn"][0] == "Jan"
    assert "Mar" not in summary["waiting"]["Cara Cole"]
    # Dee changes March: it needs approving again, and earlier sign-offs don't count.
    r = d.post(f"/api/calendars/{YEAR}/months/3/reshuffle")
    assert r.status_code == 200, r.text
    s = d.get(f"{url}?target={t}").json()["signoff"]
    assert s["count"] == 0 and s["earlier"] == ["Ben Brown", "Cara Cole"]
    assert not b.get(f"/api/calendars/{YEAR}/months/3").json()["approved"]
    # Cards aren't signed off; finalising is still the owner's.
    assert c.post(f"{url}/signoff", json={"target": "deck:0123456789ab:AS"}).status_code == 404
    assert d.post(f"/api/calendars/{YEAR}/finalize", json={"finalized": True}).status_code == 403
    owner_page = b.get(f"/calendar/{YEAR}/month/3").text
    assert 'id="waiting"' in owner_page and "Your sign-off approves the month" in owner_page
    assert 'id="waiting"' not in d.get(f"/calendar/{YEAR}/month/3").text


def test_a_deleted_account_takes_its_comments(cal):
    b, c, sid = cal["b"], cal["c"], cal["sid"]
    url, t = f"/api/spaces/{sid}/review", f"cal:{YEAR}:3"
    c.post(f"{url}/comments", json={"target": t, "text": "Mine"})
    b.post(f"{url}/comments", json={"target": t, "text": "Ben's"})
    c.post(f"{url}/votes", json={"target": t, "item": "p1"})
    c.post(f"{url}/signoff", json={"target": t})
    cal["a"].delete(f"/api/admin/users/{cal['cid']}")
    r = b.get(f"{url}?target={t}").json()
    assert [x["text"] for x in r["comments"]] == ["Ben's"] and r["votes"] == {}
    assert r["signoff"]["of"] == 3 - 1 and r["signoff"]["count"] == 0

"""Birthday cards and Upcoming birthdays."""

import datetime as dt

import pytest
from mock_immich import uid
from pypdf import PdfReader
from test_web import make_client, mock, paths  # noqa: F401  (fixtures)

from immichcal.pdf import find_browser
from immichcal.render_bday import LAYOUTS, card_sheets, default_message, front_html, render_card
from immichcal.web.bday import next_birthday

ALICE, CAROL, FRANK = uid("person:Alice Smith"), uid("person:Carol Jones"), uid("person:Frank Nodob")
PANELS = {"front": "<b>F</b>", "back": "<b>B</b>", "inside_left": "<b>L</b>", "inside_right": "<b>R</b>"}


def sides(page):
    """[(data-side, left, top, flipped)] of the panels on one page."""
    import re
    return [(m[1], float(m[2]), float(m[3]), "flip" in m[0])
            for m in re.finditer(r"class='panel[^']*' data-side='([a-z-]+)' style='left:([-\d.]+)mm;top:([-\d.]+)mm", page)]


def test_layouts():
    # A5 folded: outside is back | front, inside is inside-left | inside-right.
    out, ins = card_sheets("a5", PANELS)
    assert [s[0] for s in sides(out)] == ["back", "front"] and [s[0] for s in sides(ins)] == ["inside-left", "inside-right"]
    assert "class='mark'" in render_card("5x7", PANELS)  # room for crop marks on Letter
    # Quarter-fold: one page; the inside is upside down above the outside.
    (page,) = card_sheets("a6q", PANELS)
    s = sides(page)
    assert [x[0] for x in s] == ["inside-right", "inside-left", "back", "front"]
    assert [x[3] for x in s] == [True, True, False, False]
    # A6: two cards a sheet when asked.
    out, ins = card_sheets("a6", PANELS, copies=2)
    assert len(sides(out)) == 4 and len(sides(ins)) == 4
    doc = render_card("a5", PANELS)
    assert "size: 297.0mm 210.0mm" in doc and doc.count("class='sheet'") == 2
    assert all(lay.pw * 2 <= lay.sheet_w for lay in LAYOUTS.values())


def test_offsets_move_the_inside_only():
    out, ins = card_sheets("a5", PANELS)
    out2, ins2 = card_sheets("a5", PANELS, offset=(1.5, -1.0))
    assert sides(out) == sides(out2)
    assert sides(ins2)[0][1] == pytest.approx(sides(ins)[0][1] + 1.5)
    assert sides(ins2)[0][2] == pytest.approx(sides(ins)[0][2] - 1.0)


def test_front_designs_and_message():
    assert default_message("Sam Smith", 40) == "Happy 40th birthday, Sam!"
    assert default_message("Sam", None) == "Happy birthday, Sam!"
    assert "bignum'>40<" in front_html("age", "Sam", 40, ["/a", "/b"])
    assert "Happy birthday" in front_html("age", "Sam", None, ["/a"])
    tn = front_html("then-now", "Sam <x>", 7, ["/a", "/b"], ["1990", "2024"])
    assert "1990" in tn and "2024" in tn and "Happy 7th birthday, Sam" in tn
    strip = front_html("strip", "Sam", 40, ["/a"] * 6, [f"Age {i}" for i in range(6)])
    assert strip.count("<figure>") == 6 and "Age 5" in strip
    assert "Happy birthday" in front_html("photo", None, None, [None])


def test_next_birthday():
    born = dt.date(2000, 2, 29)
    assert next_birthday(born, dt.date(2025, 3, 1)) == dt.date(2026, 2, 28)
    assert next_birthday(born, dt.date(2028, 2, 29)) == dt.date(2028, 2, 29)


@pytest.fixture
def app(paths, mock):  # noqa: F811
    return make_client(paths, mock)


def run(c, svc, path, body=None):
    r = c.post(path, json=body or {})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    return c.get(f"/api/jobs/{job.id}").json()


def make(c, svc, person=CAROL, **options):
    r = c.post("/api/bday", json={"person": person})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    if options:
        assert c.put(f"/api/bday/{pid}", json=options).status_code == 200
    assert run(c, svc, f"/api/bday/{pid}/generate")["status"] == "done"
    return pid


def test_upcoming(app):
    c, svc = app
    today = dt.date(2027, 3, 1)
    up = svc.upcoming_birthdays(60, today=today)
    names = [u["name"] for u in up]
    assert names == ["Alice Smith", "Bob Smith"]  # 14th and 22nd March; Carol's 29 Feb was yesterday
    assert up[0]["age"] == 42 and up[0]["when"] == "14 Mar"
    assert c.get("/api/birthdays/upcoming?days=366").status_code == 200


def test_make_and_edit(app):
    c, svc = app
    pid = make(c, svc)
    v = c.get(f"/api/bday/{pid}").json()
    born = dt.date(2000, 2, 29)
    turns = next_birthday(born, dt.date.today()).year - 2000
    assert v["person_name"] == "Carol Jones" and v["age"] == turns
    assert v["message"] == f"Happy {turns}th birthday, Carol!"
    assert len(v["slots"]) == 4 and all(s["asset"] for s in v["slots"])
    assert len({s["asset"] for s in v["slots"]}) == 4
    front = c.get(v["panels"]["front"]).text
    assert f"bignum'>{turns}<" in front
    assert "Happy" in c.get(v["panels"]["inside_right"]).text

    # Then and now: earliest and latest photos, labelled with the year.
    v = c.put(f"/api/bday/{pid}", json={"design": "then-now"}).json()
    assert [s["label"] for s in v["slots"]] == ["2010", "2024"]
    # Through the years strip: ages spread across the years.
    v = c.put(f"/api/bday/{pid}", json={"design": "strip"}).json()
    labels = [s["label"] for s in v["slots"]]
    assert len(labels) == 6 and labels[0] == "Age 9" and labels[-1] == "Age 24"
    # Choose a photo for a slot, with a label; frame it.
    cands = c.get(f"/api/bday/{pid}/slots/2/candidates").json()["candidates"]
    assert cands[0]["age"] == 9
    v = c.put(f"/api/bday/{pid}/slots/2", json={"asset": cands[0]["id"], "label": "Wee Carol"}).json()
    assert v["slots"][2]["chosen"] and v["slots"][2]["label"] == "Wee Carol"
    v = c.put(f"/api/bday/{pid}/slots/2", json={"crop": {"x": 10, "y": 10, "zoom": 1.5}}).json()
    assert v["slots"][2]["crop"]["zoom"] == 1.5
    # New photos keep the one chosen by hand.
    assert run(c, svc, f"/api/bday/{pid}/generate", {"fresh": True})["status"] == "done"
    assert c.get(f"/api/bday/{pid}").json()["slots"][2]["label"] == "Wee Carol"

    # Message, inside photo, credit, own age.
    v = c.put(f"/api/bday/{pid}", json={"message": "Love from\nus all", "inside_photo": True, "credit": True,
                                       "age": 30, "size": "a6q"}).json()
    assert v["age"] == 30 and v["inside"]["asset"] and v["message"] == "Love from\nus all"
    assert "Love from<br>us all" in c.get(v["panels"]["inside_right"]).text
    assert "Made with Paper Folk" in c.get(v["panels"]["back"]).text
    sheets = c.get(f"/bday/{pid}/print").text
    assert sheets.count("class='sheet'") == 1
    for bad in ({"size": "a3"}, {"design": "pop"}, {"colour": "pink"}, {"age": 0}):
        assert c.put(f"/api/bday/{pid}", json=bad).status_code == 400, bad

    home = c.get("/").text
    assert "Birthday card" in home and "Carol Jones&#39;s birthday card" in home
    assert "Pages.bday(" in c.get(f"/bday/{pid}").text
    assert c.delete(f"/api/bday/{pid}").status_code == 200


def test_no_date_of_birth(app):
    c, svc = app
    pid = make(c, svc, FRANK, design="strip")
    v = c.get(f"/api/bday/{pid}").json()
    assert v["age"] is None and v["message"] == "Happy birthday, Frank!"
    assert all(s["label"] == "" for s in v["slots"])


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_pdfs(app):
    c, svc = app
    pid = make(c, svc, ALICE)
    for size, pages, mm in (("a5", 2, (297, 210)), ("a6q", 1, (210, 297)), ("5x7", 2, (279, 216))):
        assert c.put(f"/api/bday/{pid}", json={"size": size}).status_code == 200
        job = run(c, svc, f"/api/bday/{pid}/export", {"offset_x": 1})
        assert job["status"] == "done", job
        pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
        box = pdf.pages[0].mediabox
        assert len(pdf.pages) == pages
        assert (round(float(box.width) / 72 * 25.4), round(float(box.height) / 72 * 25.4)) == mm
    labels = [e["label"] for e in c.get(f"/api/bday/{pid}").json()["exports"]]
    # Made within a second or so of each other, so check the set, not the order.
    assert sorted(lab.split(" ")[0] for lab in labels) == ["5", "A5", "A6"]


def test_no_age_before_birth(app):
    c, svc = app
    eve = uid("person:Eve Brown")  # born 2015; the mock has photos of her from 2010
    pid = make(c, svc, person=eve, design="strip")
    ages = [x["age"] for x in c.get(f"/api/bday/{pid}/slots/0/candidates").json()["candidates"]]
    assert ages[0] is None and all(a is None or a >= 0 for a in ages) and 0 in ages

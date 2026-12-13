"""Perpetual birthday calendar: projects, people, photos, pages, poster and PDFs."""

import datetime as dt

import pytest
from pypdf import PdfReader
from test_web import KEY, make_client, mock, paths  # noqa: F401  (fixtures)

from immichcal.pdf import find_browser
from immichcal.render_perpetual import DAYS, by_month, caption, render_double, render_pages, render_poster


def person(pid, name, born):
    return {"id": pid, "name": name, "born": dt.date.fromisoformat(born)}


PEOPLE = {p["id"]: p for p in (
    person("a", "Alice Smith", "1985-03-14"), person("b", "Bob <Smith>", "1987-03-22"),
    person("c", "Carol Jones", "2000-02-29"), person("t1", "Tom Twin", "2015-07-04"),
    person("t2", "Tia Twin", "2015-07-04"))}


def test_days_never_change():
    assert DAYS[1] == 29 and sum(DAYS) == 366


def test_pages_have_no_weekdays_and_keep_29_february():
    faces = {k: f"/f/{k}" for k in PEOPLE}
    doc = render_pages("Smith Birthdays", PEOPLE, faces, {3: ["/p/1", "/p/2"]})
    assert doc.count("class='page") == 13  # cover + 12
    feb = doc.split("<h1>February</h1>")[1].split("</section>")[0]
    assert "<span class='n'>29</span>" in feb and "<span class='n'>30</span>" not in feb
    assert "class='dow'" not in doc and "Mon" not in doc
    mar = doc.split("<h1>March</h1>")[1].split("</section>")[0]
    assert "Alice Smith</b> (1985) on the 14th" in mar and "Bob &lt;Smith&gt;" in mar
    assert "<span class='yr'>1985</span>" in mar
    jul = doc.split("<h1>July</h1>")[1].split("</section>")[0]
    assert "Tia &amp; Tom" in jul or "Tia & Tom" in jul  # twins share a day
    no_years = render_pages("S", PEOPLE, faces, {}, show_years=False, cover=False)
    assert "(1985)" not in no_years and no_years.count("class='page") == 12


def test_caption_and_grouping():
    months = by_month(PEOPLE)
    assert [p["name"] for p in months[3]] == ["Alice Smith", "Bob <Smith>"]
    assert caption(months[3], False).startswith("Birthdays: <b>Alice Smith</b> on the 14th and")
    assert caption([], True) == ""


def test_double_pages_for_print_services():
    faces = {k: f"/f/{k}" for k in PEOPLE}
    doc = render_double("Birthdays", PEOPLE, faces, {3: ["/p/1.jpg"]}, fmt="a3-double", bleed=3)
    # Front cover, then photo + days for each month, then the back cover: 26 pages.
    kinds = [x.split("'")[0] for x in doc.split("<section class='page ")[1:]]
    assert kinds == ["cover"] + ["photo", "days"] * 12 + ["back"]
    assert "size: 426mm 303mm" in doc  # A3 landscape plus 3 mm bleed each side
    feb = doc.split("<section class='page days' data-m='2'")[1].split("<section")[0]  # February's days
    assert ">29</span>" in feb and ">30</span>" not in feb and "Mon" not in doc
    assert "Bob &lt;Smith&gt;" in doc and "/p/1.jpg" in doc


def test_poster_has_twelve_columns_and_31_rows():
    faces = {k: f"/f/{k}" for k in PEOPLE}
    doc = render_poster("Smith Birthdays", PEOPLE, faces)
    assert doc.count("class='mcol'") == 12 and "size: 420mm 297mm" in doc
    assert doc.count("pday none") == 2 + 4  # Feb 30-31, and the 31st of four 30-day months
    assert "Tom &amp; Tia" in doc or "Tia &amp; Tom" in doc


@pytest.fixture
def app(paths, mock):  # noqa: F811
    c, svc = make_client(paths, mock)
    return c, svc


def run(c, svc, path, body=None):
    r = c.post(path, json=body or {})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    return c.get(f"/api/jobs/{job.id}").json()


def make(c, svc):
    r = c.post("/api/perpetual", json={"name": "Smith Birthdays"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    job = run(c, svc, f"/api/perpetual/{pid}/generate")
    assert job["status"] == "done", job
    return pid


def test_make_edit_and_view(app):
    c, svc = app
    pid = make(c, svc)
    v = c.get(f"/api/perpetual/{pid}").json()
    assert v["people"] == 5  # named people with a date of birth; Frank has none, Henry is hidden
    mar = v["months"][2]
    assert [b["name"] for b in mar["birthdays"]] == ["Alice Smith", "Bob Smith"]
    ids = [ph["id"] for m in v["months"] for ph in m["photos"]]
    assert len(ids) == len(set(ids)) and all(len(m["photos"]) >= 4 for m in v["months"])
    assert len(v["pages"]) == 13 and v["pages"][0]["label"] == "Cover"
    page = c.get(f"/perpetual/{pid}/page/3").text
    assert "<h1>March</h1>" in page and "Alice" in page and "/img/preview/" in page
    assert c.get(f"/perpetual/{pid}/page/13").status_code == 404
    assert "class='mcol'" in c.get(f"/perpetual/{pid}/poster").text

    # Leave someone off, and only a group.
    alice = mar["birthdays"][0]["id"]
    v = c.put(f"/api/perpetual/{pid}", json={"excluded": [alice], "show_years": False}).json()
    assert v["excluded"] == [alice] and not v["options"]["show_years"]
    assert run(c, svc, f"/api/perpetual/{pid}/generate")["status"] == "done"
    v = c.get(f"/api/perpetual/{pid}").json()
    assert [b["name"] for b in v["months"][2]["birthdays"]] == ["Bob Smith"]
    assert c.put(f"/api/perpetual/{pid}", json={"group": "nope"}).status_code == 400
    choices = c.get(f"/api/perpetual/{pid}/people").json()
    assert {p["name"]: p["on"] for p in choices["people"]}["Alice Smith"] is False
    assert choices["missing"] == 1

    # Pin a photo, new photos for the month: the pin stays, the rest change.
    m = v["months"][2]
    keep, others = m["photos"][0]["id"], {ph["id"] for ph in m["photos"][1:]}
    c.put(f"/api/perpetual/{pid}/months/3/pin", json={"asset": keep})
    v = c.post(f"/api/perpetual/{pid}/months/3/shuffle").json()
    now = [ph["id"] for ph in v["months"][2]["photos"]]
    assert now[0] == keep and v["months"][2]["photos"][0]["pinned"]
    assert not (set(now[1:]) & others)
    assert c.post(f"/api/perpetual/{pid}/months/13/shuffle").status_code == 400

    # Pages
    assert "What would you like to print?" in c.get("/").text
    assert "Smith Birthdays" in c.get("/").text
    html = c.get(f"/perpetual/{pid}").text
    assert "Pages.perpetual(" in html and "A3 poster PDF" in html and "YouLovePrint" in html
    assert "class='page days'" in c.get(f"/perpetual/{pid}/double").text
    assert c.get(f"/perpetual/{pid}/double?fmt=b5").status_code == 400
    assert c.get("/perpetual/000000000000", follow_redirects=False).status_code == 303
    assert c.delete(f"/api/perpetual/{pid}").status_code == 200
    assert c.get(f"/api/perpetual/{pid}").status_code == 404


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_pdfs(app):
    c, svc = app
    pid = make(c, svc)
    job = run(c, svc, f"/api/perpetual/{pid}/export", {"layout": "a4"})
    assert job["status"] == "done", job
    name = job["result"]["files"][0]
    pdf = PdfReader(svc.export_path(name))
    assert len(pdf.pages) == 13
    box = pdf.pages[0].mediabox
    assert round(float(box.width) / 72 * 25.4) == 210
    job = run(c, svc, f"/api/perpetual/{pid}/export", {"layout": "poster"})
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    assert len(pdf.pages) == 1
    box = pdf.pages[0].mediabox
    assert round(float(box.width) / 72 * 25.4) == 420 and round(float(box.height) / 72 * 25.4) == 297
    assert sorted(e["kind"] for e in c.get(f"/api/perpetual/{pid}").json()["exports"]) == ["a4", "poster"]
    # Print services: 26 A4 landscape pages with 3 mm bleed.
    job = run(c, svc, f"/api/perpetual/{pid}/export", {"layout": "doxzoo-a4-double"})
    assert job["status"] == "done", job
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    box = pdf.pages[0].mediabox
    assert len(pdf.pages) == 26
    assert (round(float(box.width) / 72 * 25.4), round(float(box.height) / 72 * 25.4)) == (303, 216)
    assert "Doxzoo A4" in c.get(f"/perpetual/{pid}").text
    assert c.post(f"/api/perpetual/{pid}/export", json={"layout": "vistaprint-a4-double"}).status_code == 400
    assert c.get(f"/exports/{name}").status_code == 200

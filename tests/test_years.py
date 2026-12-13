"""Through the years: a photo for each year of someone's life."""

import datetime as dt

import pytest
from pypdf import PdfReader
from test_web import make_client, mock, paths  # noqa: F401  (fixtures)

from immichcal.pdf import find_browser
from immichcal.render_years import PAPERS, label_text, page_box, render_years
from immichcal.web.years import age_on, year_window
from mock_immich import uid

CAROL = uid("person:Carol Jones")


def test_grid_fits_the_years():
    for n in (1, 18, 40, 81):
        for paper, (_label, short, long_) in PAPERS.items():
            w, h, margin, header, footer, gap, cols, rows, tile = page_box(paper, short, long_, n)
            assert cols * rows >= n and cols * rows - n < max(cols, rows)
            assert cols * tile + (cols - 1) * gap <= w - 2 * margin + 1e-6
            assert rows * tile + (rows - 1) * gap <= h - 2 * margin - header - footer + 1e-6


def test_labels_and_windows():
    assert [label_text(7, 1992, k) for k in ("age", "year", "both")] == ["7", "1992", "7 · 1992"]
    born = dt.date(2000, 2, 29)
    assert year_window(born, 0) == ("2000-02-29T00:00:00.000Z", "2001-02-28T00:00:00.000Z")
    assert age_on(born, dt.date(2001, 2, 28)) == 0 and age_on(born, dt.date(2001, 3, 1)) == 1


def test_render():
    tiles = [{"age": 0, "year": 1990, "photo": "/p.jpg"}, {"age": 1, "year": 1991, "photo": None}]
    doc = render_years("Sam <3", "Born 1 May 1990", "1990 – 1992", tiles, "a4", "#1f2a33", "both", bleed=3)
    assert "Sam &lt;3" in doc and ("size: 216mm 303mm" in doc or "size: 303mm 216mm" in doc) and "0 · 1990" in doc
    assert "tile none" in doc and "#f5f1ea" in doc  # light text on a dark paper
    with pytest.raises(ValueError):
        render_years("x", "", "", tiles, "b5")


@pytest.fixture
def app(paths, mock):  # noqa: F811
    return make_client(paths, mock)


def run(c, svc, path, body=None):
    r = c.post(path, json=body or {})
    assert r.status_code == 202, r.text
    job = svc.jobs.wait(r.json()["id"], timeout=600)
    return c.get(f"/api/jobs/{job.id}").json()


def make(c, svc, **options):
    r = c.post("/api/years", json={"name": "Carol through the years", "person": CAROL})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    if options:
        assert c.put(f"/api/years/{pid}", json=options).status_code == 200
    job = run(c, svc, f"/api/years/{pid}/generate")
    assert job["status"] == "done", job
    return pid, job


def test_make_and_edit(app):
    c, svc = app
    pid, job = make(c, svc)
    age = age_on(dt.date(2000, 2, 29), dt.date.today())
    assert job["result"]["years"] == age + 1
    v = c.get(f"/api/years/{pid}").json()
    found = [t["age"] for t in v["tiles"] if t["asset"]]
    assert found == [9, 11, 14, 16, 18, 20, 22, 24]  # the mock has a photo every two years
    assert v["person_name"] == "Carol Jones" and v["born"] == "2000-02-29"
    poster = c.get(f"/years/{pid}/poster").text
    assert "<h1>Carol Jones</h1>" in poster and "Born 29 February 2000" in poster
    assert "9 · 2009" in poster and poster.count("class='tile none'") == age + 1 - 8

    # Only ages 9 to 24, label by age, leave out years without a photo.
    v = c.put(f"/api/years/{pid}", json={"from_age": 9, "to_age": 24, "labels": "age", "missing": "skip",
                                         "title": "Carol at 9 to 24", "colour": "#f7f1e6"}).json()
    assert len(v["tiles"]) == 16
    poster = c.get(f"/years/{pid}/poster").text
    assert "Carol at 9 to 24" in poster and "tile none" not in poster and poster.count("class='tile'") == 8
    assert "2009 – 2025" in poster
    for bad in ({"labels": "decade"}, {"paper": "b5"}, {"colour": "red"}, {"from_age": 30, "to_age": 20},
                {"to_age": 200}):
        assert c.put(f"/api/years/{pid}", json=bad).status_code == 400, bad

    # Candidates are that year's photos only; choose, frame, pin, clear.
    cands = c.get(f"/api/years/{pid}/ages/14/candidates").json()["candidates"]
    assert len(cands) == 1 and cands[0]["current"]
    assert c.get(f"/api/years/{pid}/ages/10/candidates").json()["candidates"] == []
    assert c.post(f"/api/years/{pid}/ages/14/cycle").status_code == 400  # no other photo that year
    v = c.put(f"/api/years/{pid}/ages/14", json={"crop": {"x": 30, "y": 20, "zoom": 2}}).json()
    t = next(t for t in v["tiles"] if t["age"] == 14)
    assert t["pinned"] and t["crop"]["zoom"] == 2
    assert "scale(2" in c.get(f"/years/{pid}/poster").text
    v = c.put(f"/api/years/{pid}/ages/16", json={"asset": None}).json()
    assert not next(t for t in v["tiles"] if t["age"] == 16)["asset"]
    assert c.put(f"/api/years/{pid}/ages/50", json={"pinned": True}).status_code == 404
    # Updating fills the cleared year again and keeps the framed one.
    assert run(c, svc, f"/api/years/{pid}/generate")["status"] == "done"
    v = c.get(f"/api/years/{pid}").json()
    assert next(t for t in v["tiles"] if t["age"] == 16)["asset"]
    assert next(t for t in v["tiles"] if t["age"] == 14)["crop"]["zoom"] == 2

    # Pages
    html = c.get("/").text
    assert "Through the years" in html and "Carol through the years" in html
    assert "Pages.years(" in c.get(f"/years/{pid}").text
    # A new person starts again.
    v = c.put(f"/api/years/{pid}", json={"person": uid("person:Alice Smith")}).json()
    assert v["generated_at"] is None and not v["tiles"]
    assert c.delete(f"/api/years/{pid}").status_code == 200
    assert c.get(f"/api/years/{pid}").status_code == 404


def test_needs_a_date_of_birth(app):
    c, svc = app
    pid = c.post("/api/years", json={"name": "Frank", "person": uid("person:Frank Nodob")}).json()["id"]
    job = run(c, svc, f"/api/years/{pid}/generate")
    assert job["status"] == "error" and "date of birth" in job["error"]
    empty = c.post("/api/years", json={"name": "Nobody"}).json()["id"]
    assert c.post(f"/api/years/{empty}/generate").status_code == 400


@pytest.mark.skipif(not find_browser(), reason="needs Chrome/Chromium")
def test_pdfs(app):
    c, svc = app
    pid, _ = make(c, svc, from_age=9, to_age=24)
    job = run(c, svc, f"/api/years/{pid}/export", {"layout": "home", "paper": "a4"})
    assert job["status"] == "done", job
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    box = pdf.pages[0].mediabox
    assert len(pdf.pages) == 1 and sorted(round(float(x) / 72 * 25.4) for x in (box.width, box.height)) == [210, 297]
    job = run(c, svc, f"/api/years/{pid}/export", {"layout": "poster", "paper": "a2"})
    assert job["status"] == "done", job
    pdf = PdfReader(svc.export_path(job["result"]["files"][0]))
    box = pdf.pages[0].mediabox
    assert sorted(round(float(x) / 72 * 25.4) for x in (box.width, box.height)) == [426, 600]  # 3 mm bleed
    assert c.post(f"/api/years/{pid}/export", json={"layout": "home", "paper": "a1"}).status_code == 400
    labels = [e["label"] for e in c.get(f"/api/years/{pid}").json()["exports"]]
    assert sorted(labels) == ["Home print, A4", "Poster printer, A2"]


def _lands(p, pos, span, zoom):
    """Where photo point p (0–1) lands in the cell, for crop_style's object-position + zoom."""
    return pos + (p - pos) * span * zoom


def test_face_crop_puts_the_face_in_the_middle():
    from immichcal.faces import FACE_SHARE, FACE_TOP, face_box, face_crop
    # A 4:3 photo with a small face off to the left, in a square tile.
    box, ratio = (0.21, 0.23, 0.39, 0.47), 4 / 3
    c = face_crop(box, ratio)
    assert c["auto"] and 1 < c["zoom"] <= 2.5
    x, y, z = c["x"] / 100, c["y"] / 100, c["zoom"]
    assert abs(_lands(0.30, x, ratio, z) - 0.5) < 0.01
    assert abs(_lands(0.35, y, 1, z) - FACE_TOP) < 0.01
    assert abs((0.47 - 0.23) * z - FACE_SHARE) < 0.01
    # A face at the very edge can't be centred: the photo still fills the tile (0–100%).
    c = face_crop((0.0, 0.0, 0.1, 0.1), 1.5)
    assert c["x"] == 0 and c["y"] == 0
    # A big face isn't zoomed out (zoom never goes under 1).
    assert face_crop((0.1, 0.1, 0.9, 0.9), 1)["zoom"] == 1
    # Only the person asked for.
    faces = [{"person": {"id": "a"}, "imageWidth": 100, "imageHeight": 50,
              "boundingBoxX1": 10, "boundingBoxY1": 5, "boundingBoxX2": 30, "boundingBoxY2": 25}]
    assert face_box(faces, "a") == ((0.1, 0.1, 0.3, 0.5), 2.0)
    assert face_box(faces, "b") is None and face_box([], "a") is None


def test_frames_faces(app, mock):  # noqa: F811
    c, svc = app
    pid, _job = make(c, svc, from_age=9, to_age=24)
    v = c.get(f"/api/years/{pid}").json()
    assert v["face_access"] is True
    framed = [t for t in v["tiles"] if t["asset"]]
    assert framed and all(t["crop"] and t["crop"]["auto"] and t["crop"]["zoom"] > 1 for t in framed)
    assert "scale(" in c.get(f"/years/{pid}/poster").text
    assert "Frame the faces again" in c.get(f"/years/{pid}").text
    # A photo moved by hand keeps its crop when the faces are framed again.
    c.put(f"/api/years/{pid}/ages/14", json={"crop": {"x": 10, "y": 10, "zoom": 1}})
    job = run(c, svc, f"/api/years/{pid}/faces")
    assert job["status"] == "done" and job["result"] == {"framed": len(framed) - 1, "photos": len(framed) - 1}
    t = next(t for t in c.get(f"/api/years/{pid}").json()["tiles"] if t["age"] == 14)
    assert t["crop"] == {"x": 10, "y": 10, "zoom": 1}

    # Without face.read: the poster is still made, just not framed, and the page says why.
    mock.world.face_read = False
    pid2, _job = make(c, svc, from_age=9, to_age=24)
    v = c.get(f"/api/years/{pid2}").json()
    assert v["face_access"] is False and not any(t["crop"] for t in v["tiles"])
    assert "face.read" in c.get(f"/years/{pid2}").text
    job = run(c, svc, f"/api/years/{pid2}/faces")
    assert job["status"] == "error" and "face.read" in job["error"]

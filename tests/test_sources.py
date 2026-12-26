"""The photo source contract (immichcal/sources): Immich meets it, the defaults work,
and the app only asks a source for what the contract promises."""

import ast
import os

import pytest
from conftest import ROOT
from mock_immich import MockImmich

from immichcal.client import Immich, ImmichError
from immichcal.sources import (SEARCH_FILTERS, AuthError, NotSupported, Source, SourceError,
                               make_source)

KEY = "secret-key-ABCD1234"


@pytest.fixture(scope="module")
def src():
    with MockImmich(key=KEY) as m:
        yield make_source("immich", m.url, KEY, timeout=5)


def test_immich_is_a_source(src):
    assert isinstance(src, Source) and src.kind == "immich" and src.label == "Immich"
    assert {"faces", "favourites", "albums", "hidden", "birthdays"} <= src.features
    assert ImmichError is SourceError and issubclass(AuthError, ImmichError)
    with pytest.raises(ValueError):
        make_source("nope", "http://x", "k")


def test_people_and_photos_have_the_contract_fields(src):
    src.check()
    people = src.people()
    assert people and all({"id", "name", "birthDate"} <= set(p) for p in people)
    assert not any(p.get("isHidden") for p in people)
    assert any(p.get("isHidden") for p in src.people(with_hidden=True))
    alice = next(p for p in people if p["name"] == "Alice Smith")
    assert src.person_link(alice["id"]).endswith(f"/people/{alice['id']}")

    photos = src.search(size=50, personIds=[alice["id"]], withPeople=True)
    assert photos and all({"id", "isFavorite", "localDateTime", "people"} <= set(a) for a in photos)
    assert all(alice["id"] in {p["id"] for p in a["people"]} for a in photos)
    favs = src.search(size=50, personIds=[alice["id"]], isFavorite=True)
    assert favs and all(a["isFavorite"] for a in favs) and len(favs) < len(photos)
    assert src.count(personIds=[alice["id"]]) == len(photos)

    data, mime = src.preview(photos[0]["id"])
    assert data[:2] == b"\xff\xd8" and mime == "image/jpeg"
    assert src.face(alice["id"])[0][:2] == b"\xff\xd8"
    assert isinstance(src.faces(photos[0]["id"]), list)
    albums = src.albums()
    assert albums and {"id", "albumName"} <= set(albums[0])
    assert src.album_assets(albums[0]["id"])


def test_wrong_key_is_an_auth_error():
    with MockImmich(key=KEY) as m:
        with pytest.raises(AuthError):
            Immich(m.url, "wrong", timeout=5).check()


class Tiny(Source):
    """The least a source has to do: people, search, face and preview."""
    kind, label = "tiny", "Tiny"
    PHOTOS = [{"id": f"a{i}", "isFavorite": i % 2 == 0, "localDateTime": f"2020-01-0{i + 1}T00:00:00",
               "fileCreatedAt": None, "people": []} for i in range(5)]

    def check(self):
        return {"name": "me", "email": None}

    def people(self, with_hidden=False):
        return [{"id": "p1", "name": "Ann", "birthDate": None, "isHidden": False}]

    def search(self, size=200, **filters):
        assert set(filters) <= SEARCH_FILTERS
        items = [a for a in self.PHOTOS if not filters.get("isFavorite") or a["isFavorite"]]
        return items[:size]

    def face(self, person_id):
        return b"face", "image/jpeg"

    def preview(self, asset_id):
        return asset_id.encode(), "image/jpeg"


def test_defaults_for_a_small_source():
    t = Tiny()
    assert t.count() == 5 and t.count(isFavorite=True) == 3 and t.count(cap=2) == 2
    assert sorted(a["id"] for a in t.random(size=10)) == [f"a{i}" for i in range(5)]
    assert t.fullsize("a1") == t.thumbnail("a1") == t.preview("a1")
    assert t.albums() == [] and t.person_link("p1") is None and t.web_base == ""
    with pytest.raises(NotSupported):
        t.faces("a1")


def _calls(method_names):
    """Every keyword argument passed to api.<method>(...) outside the sources themselves."""
    pkg = os.path.join(ROOT, "immichcal")
    for dirpath, _, files in os.walk(pkg):
        for f in files:
            path = os.path.join(dirpath, f)
            if not f.endswith(".py") or f == "client.py" or os.sep + "sources" + os.sep in path:
                continue
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in method_names
                        and isinstance(node.func.value, (ast.Name, ast.Attribute))
                        and (getattr(node.func.value, "id", None) or getattr(node.func.value, "attr", "")) == "api"):
                    yield os.path.relpath(path, ROOT), node.lineno, node.func.attr, node.keywords


def test_app_only_uses_contract_filters():
    seen = 0
    for path, line, name, keywords in _calls({"search", "count", "random"}):
        seen += 1
        for kw in keywords:
            if kw.arg is None:
                continue  # **filters passed through
            assert kw.arg in SEARCH_FILTERS | {"size", "cap"}, f"{path}:{line} {name}({kw.arg}=...)"
    assert seen > 20


def test_app_only_calls_contract_methods():
    allowed = {n for n in dir(Source) if not n.startswith("_")}
    pkg = os.path.join(ROOT, "immichcal")
    for dirpath, _, files in os.walk(pkg):
        for f in files:
            path = os.path.join(dirpath, f)
            if not f.endswith(".py") or f == "client.py" or os.sep + "sources" + os.sep in path:
                continue
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
                v = getattr(node, "value", None)
                via_name = isinstance(v, ast.Name) and v.id == "api"
                via_call = (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                            and v.func.attr in ("api", "_api_or_none"))
                if isinstance(node, ast.Attribute) and (via_name or via_call) and not node.attr.startswith("_"):
                    # The Photos page adds people and photos, which only the uploads source can do:
                    # web/uploads.py checks api.kind first, then uses the uploads source itself.
                    assert node.attr in allowed or (f == "cli.py" and node.attr == "base") or \
                        (path.endswith(os.path.join("web", "uploads.py")) and node.attr == "inner"), \
                        f"{os.path.relpath(path, ROOT)}:{node.lineno} api.{node.attr}"

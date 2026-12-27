"""Fixes from the code review before 1.7.0: each test is one finding."""

import http.server
import io
import json
import threading
import urllib.request
import zipfile

import pytest

from immichcal import netguard
from immichcal.web.accounts import safe_next
from test_accounts import admin_client, invite, public  # noqa: F401  (fixture)
from test_spaces import group, use  # noqa: F401  (fixture)
from test_uploads import jpeg, post_photo


class _Handler(http.server.BaseHTTPRequestHandler):
    redirect_to = None

    def do_GET(self):
        if self.redirect_to:
            self.send_response(302)
            self.send_header("Location", self.redirect_to)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"inside")

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    made = []

    def start(redirect_to=None):
        handler = type("H", (_Handler,), {"redirect_to": redirect_to})
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        made.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}/"
    yield start
    for s in made:
        s.shutdown()


def test_connections_stay_off_the_servers_network(server):
    inside = server()
    assert netguard.open_url(urllib.request.Request(inside), timeout=5).read() == b"inside"   # not restricted
    tok = netguard.restrict([])
    try:
        with pytest.raises(netguard.Blocked):
            netguard.open_url(urllib.request.Request(inside), timeout=5)
    finally:
        netguard.unrestrict(tok)
    # An allowed host is fine, but not where it redirects to.
    bouncer = server(redirect_to=inside.replace("127.0.0.1", "localhost"))
    tok = netguard.restrict(["127.0.0.1"])
    try:
        assert netguard.open_url(urllib.request.Request(inside), timeout=5).read() == b"inside"
        with pytest.raises(netguard.Blocked):
            netguard.open_url(urllib.request.Request(bouncer), timeout=5)
    finally:
        netguard.unrestrict(tok)


def test_testing_settings_checks_the_address(group, server):
    b, tmp = group["b"], group["tmp"]
    group["a"].put("/api/admin/policy", json={"sources_for_users": ["uploads", "immich"]})
    use(b, None)
    assert b.post("/api/settings", json={"source": "immich", "immich_url": "https://photos.example.invalid",
                                         "api_key": "x"}).status_code == 200
    r = b.post("/api/settings/test", json={"immich_url": server(), "api_key": "x"})
    assert r.status_code in (400, 403) and "server's own network" in r.text, r.text
    # Uploads: the folder is never the person's to choose.
    b.post("/api/settings", json={"source": "uploads"})
    r = b.post("/api/settings/test", json={"immich_url": str(tmp / "elsewhere")})
    assert r.status_code == 200 and not (tmp / "elsewhere").exists(), r.text


def test_sign_in_never_sends_you_off_site():
    for bad in ["//evil.example", "/\\evil.example", "/\t/evil.example", "/\n/evil.example",
                "https://evil.example", "evil.example", "/x\\y"]:
        assert safe_next(bad) == "/", bad
    assert safe_next("/calendar/2027?x=1") == "/calendar/2027?x=1"


def test_other_admins_cant_take_over_the_first_admin(public):  # noqa: F811
    app, _svc, _tmp = public
    a = admin_client(app)
    root_id = a.get("/api/admin/users").json()["users"][0]["id"]
    b, bid, _ = invite(a, app, role="admin")
    assert b.post(f"/api/admin/users/{root_id}/invite").status_code == 403
    assert b.put(f"/api/admin/users/{root_id}", json={"role": "user"}).status_code == 403
    assert b.delete(f"/api/admin/users/{root_id}").status_code == 403
    assert a.post(f"/api/admin/users/{bid}/invite").status_code == 200       # the first admin still can


def test_comments_at_the_same_moment_all_stay(group):
    from immichcal.web.review import ReviewStore
    store_dir = group["tmp"] / "x"
    store_dir.mkdir()

    def post(i):
        ReviewStore(str(store_dir)).add_comment("cal:2027:3", f"u{i}", f"comment {i}")
    threads = [threading.Thread(target=post, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ReviewStore(str(store_dir)).load()["comments"]["cal:2027:3"]) == 20


def test_first_admins_download_leaves_out_spaces_and_secret_addresses(group):
    a, b = group["a"], group["b"]
    assert post_photo(b, jpeg(31)).status_code == 201          # a photo in Ben's space
    a.put("/api/birthday-sources", json={"ics": {"url": "https://calendar.example/private/abc123/basic.ics"}})
    z = zipfile.ZipFile(io.BytesIO(a.get("/api/account/data").content))
    assert not [n for n in z.namelist() if "spaces" in n.split("/")]
    settings = json.loads(z.read("config/settings.json"))
    assert "abc123" not in json.dumps(settings)


def test_only_the_owner_removes_people_and_groups(group):
    b, c, sid = group["b"], group["c"], group["sid"]
    b.post(f"/api/spaces/{sid}/members", json={"email": "cara@example.com", "role": "editor"})
    use(c, sid)
    pid = b.post("/api/uploads/people", json={"name": "Grandma Rose", "birthday": "1940-02-02"}).json()["id"]
    assert c.delete(f"/api/uploads/people/{pid}").status_code == 403
    gid = b.post("/api/groups", json={"name": "Grandparents"}).json()["id"]
    assert c.delete(f"/api/groups/{gid}").status_code == 403
    assert b.delete(f"/api/uploads/people/{pid}").status_code == 200
    assert b.delete(f"/api/groups/{gid}").status_code == 200


def test_a_deleted_photo_isnt_served_from_the_cache(group):
    b = group["b"]
    pid = post_photo(b, jpeg(32)).json()["id"]
    assert b.get(f"/img/thumb/{pid}").status_code == 200 and b.get(f"/img/preview/{pid}").status_code == 200
    assert b.delete(f"/api/uploads/photos/{pid}").status_code == 200
    assert b.get(f"/img/thumb/{pid}").status_code != 200
    assert b.get(f"/img/preview/{pid}").status_code != 200

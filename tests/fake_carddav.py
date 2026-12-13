"""A small CardDAV server and calendar feed for tests: basic auth, well-known redirect,
principal -> address book home -> two address books, REPORT addressbook-query, and a
Nextcloud-style contact birthdays calendar. Fictional people only."""

import base64
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD = "ann", "app-pass-123"

FAMILY = [
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Frank Nodob\r\nN:Nodob;Frank;;;\r\nTEL:+44 7700 900123\r\n"
    "BDAY:1961-06-01\r\nEND:VCARD\r\n",
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Robert Smith\r\nNICKNAME:Bob\r\nBDAY:--03-22\r\nEND:VCARD\r\n",
]
WORK = ["BEGIN:VCARD\r\nVERSION:4.0\r\nFN:Pat Neighbour\r\nEMAIL:pat@example.com\r\nBDAY:19700909\r\nEND:VCARD\r\n"]

ICS = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
       "BEGIN:VEVENT\r\nUID:1\r\nDTSTART;VALUE=DATE:19700601\r\nSUMMARY:\U0001F382 Frank Nodob\r\n"
       "RRULE:FREQ=YEARLY\r\nX-NEXTCLOUD-BC-FIELD-TYPE:BDAY\r\nX-NEXTCLOUD-BC-UNKNOWN-YEAR:1\r\nEND:VEVENT\r\n"
       "BEGIN:VEVENT\r\nUID:2\r\nDTSTART;VALUE=DATE:20000229\r\nSUMMARY:\U0001F382 Carol Jones (2000)\r\n"
       "RRULE:FREQ=YEARLY\r\nX-NEXTCLOUD-BC-FIELD-TYPE:BDAY\r\nX-NEXTCLOUD-BC-YEAR:2000\r\nEND:VEVENT\r\n"
       "END:VCALENDAR\r\n")


def _ms(*responses):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<d:multistatus xmlns:d="DAV:" '
            'xmlns:card="urn:ietf:params:xml:ns:carddav">' + "".join(responses) + "</d:multistatus>")


def _resp(href, props):
    return (f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{props}</d:prop>"
            "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>")


BOOK = "<d:resourcetype><d:collection/><card:addressbook/></d:resourcetype>"
COLL = "<d:resourcetype><d:collection/></d:resourcetype>"
BOOKS = {"/dav/addressbooks/ann/family/": FAMILY, "/dav/addressbooks/ann/work/": WORK}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body="", ctype="application/xml; charset=utf-8", headers=None):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _authed(self):
        want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if self.headers.get("Authorization") != want:
            self._send(401, "no", "text/plain", {"WWW-Authenticate": 'Basic realm="dav"'})
            return False
        return True

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n).decode() if n else ""

    def do_GET(self):  # noqa: N802
        if self.path == "/birthdays.ics":
            self._send(200, ICS, "text/calendar")
        elif self.path == "/not-a-calendar":
            self._send(200, "<html>hello</html>", "text/html")
        else:
            self._send(404, "nope", "text/plain")

    def do_PROPFIND(self):  # noqa: N802
        body = self._body()
        if self.path == "/.well-known/carddav":
            return self._send(301, "", headers={"Location": "/dav/"})
        if not self._authed():
            return
        p = self.path
        if "current-user-principal" in body and p in ("/dav/", "/"):
            return self._send(207, _ms(_resp(p, "<d:current-user-principal><d:href>/dav/principals/ann/</d:href>"
                                                "</d:current-user-principal>")))
        if "addressbook-home-set" in body and p == "/dav/principals/ann/":
            return self._send(207, _ms(_resp(p, "<card:addressbook-home-set><d:href>/dav/addressbooks/ann/</d:href>"
                                                "</card:addressbook-home-set>")))
        if "resourcetype" in body:
            if p in BOOKS:
                return self._send(207, _ms(_resp(p, BOOK)))
            if p == "/dav/addressbooks/ann/" and self.headers.get("Depth") == "1":
                return self._send(207, _ms(_resp(p, COLL), *(_resp(b, BOOK) for b in BOOKS)))
            if p.startswith("/dav/"):
                return self._send(207, _ms(_resp(p, COLL)))
        self._send(404, "", "text/plain")

    def do_REPORT(self):  # noqa: N802
        self._body()
        if not self._authed():
            return
        cards = BOOKS.get(self.path)
        if cards is None:
            return self._send(404, "", "text/plain")
        esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
        self._send(207, _ms(*(_resp(f"{self.path}{i}.vcf", f"<card:address-data>{esc(c)}</card:address-data>")
                              for i, c in enumerate(cards))))


class FakeDav:
    def __init__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

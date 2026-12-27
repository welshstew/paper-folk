"""Read birthdays from a contacts server (CardDAV) or a calendar address (.ics), read-only.

CardDAV servers: Nextcloud, iCloud (with an app-specific password), Fastmail, Radicale,
Baïkal, Synology and others. Give either the address book's URL or the server's: from
the server Paper Folk finds the user's address books (RFC 6764 / RFC 6352 discovery).
Only names and birthdays are kept from what the server sends (see birthdays.py).
"""

import base64
import http.client
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .birthdays import MAX_BYTES, read_ics, read_vcard
from . import netguard

DAV, CARD = "DAV:", "urn:ietf:params:xml:ns:carddav"
MAX_FETCH = 20 * 1024 * 1024
MAX_BOOKS = 20

PROPFIND_PRINCIPAL = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:current-user-principal/></d:prop></d:propfind>"""
PROPFIND_HOME = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:card="urn:ietf:params:xml:ns:carddav">
<d:prop><card:addressbook-home-set/></d:prop></d:propfind>"""
PROPFIND_BOOKS = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:displayname/></d:prop></d:propfind>"""
# Ask only for the fields Paper Folk uses, where the server supports it (RFC 6352 10.4.2).
REPORT_CARDS = """<?xml version="1.0" encoding="utf-8"?>
<card:addressbook-query xmlns:d="DAV:" xmlns:card="urn:ietf:params:xml:ns:carddav">
<d:prop><card:address-data>
<card:prop name="FN"/><card:prop name="N"/><card:prop name="NICKNAME"/><card:prop name="BDAY"/>
</card:address-data></d:prop></card:addressbook-query>"""


class FetchError(ValueError):
    """The server could not be read. A ValueError, so the API answers 400 with the message."""


def _check_url(url):
    p = urllib.parse.urlsplit((url or "").strip())
    if p.scheme == "webcal":
        p = p._replace(scheme="https")
    if p.scheme not in ("http", "https") or not p.netloc:
        raise FetchError("The address must start with https:// (or http://)")
    return urllib.parse.urlunsplit(p)


def request(method, url, user=None, password=None, body=None, depth=None, insecure=False, timeout=30):
    """(status, final url, bytes). Follows redirects (urllib does, for GET; done by hand for
    PROPFIND/REPORT since well-known URLs redirect)."""
    url = _check_url(url)
    ctx = None
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    for _ in range(5):
        headers = {"User-Agent": "PaperFolk", "Accept": "*/*"}
        if user or password:
            token = base64.b64encode(f"{user or ''}:{password or ''}".encode()).decode()
            headers["Authorization"] = f"Basic {token}"
        if body is not None:
            headers["Content-Type"] = "application/xml; charset=utf-8"
        if depth is not None:
            headers["Depth"] = str(depth)
        req = urllib.request.Request(url, data=body.encode() if body else None, headers=headers, method=method)
        try:
            with netguard.open_url(req, timeout=timeout, context=ctx, redirects=False) as r:
                data = r.read(MAX_FETCH + 1)
                if len(data) > MAX_FETCH:
                    raise FetchError("The server sent too much (20 MB at most)")
                return r.status, url, data
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = _check_url(urllib.parse.urljoin(url, e.headers["Location"]))
                try:
                    netguard.check_host(urllib.parse.urlsplit(url).hostname)
                except netguard.Blocked as blocked:
                    raise FetchError(str(blocked.reason)) from None
                if e.code == 303:
                    method, body = "GET", None
                continue
            if e.code == 401:
                raise FetchError("The server refused the user name or password (HTTP 401)") from None
            return e.code, url, e.read(4096)
        except urllib.error.URLError as e:
            raise FetchError(f"Could not reach {urllib.parse.urlsplit(url).netloc}: {e.reason}") from None
        except (OSError, http.client.HTTPException) as e:
            raise FetchError(f"Could not read {urllib.parse.urlsplit(url).netloc}: {e}") from None
    raise FetchError("Too many redirects")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def _xml(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise FetchError("That address didn't answer like a contacts server (CardDAV)") from None


def _responses(root):
    for resp in root.iter(f"{{{DAV}}}response"):
        href = (resp.findtext(f"{{{DAV}}}href") or "").strip()
        props = {}
        for ps in resp.iter(f"{{{DAV}}}propstat"):
            if "200" not in (ps.findtext(f"{{{DAV}}}status") or ""):
                continue
            for prop in ps.iter(f"{{{DAV}}}prop"):
                for child in prop:
                    props[child.tag] = child
        yield href, props


def _href_in(prop):
    return (prop.findtext(f"{{{DAV}}}href") or "").strip() if prop is not None else ""


def _cards(book, user, password, insecure):
    """Every vCard in one address book: (text, ...) via REPORT addressbook-query."""
    status, _url, data = request("REPORT", book, user, password, REPORT_CARDS, depth=1, insecure=insecure)
    if status != 207:
        return None
    out = []
    for _href, props in _responses(_xml(data)):
        ad = props.get(f"{{{CARD}}}address-data")
        if ad is not None and (ad.text or "").strip():
            out.append(ad.text)
    return out


def address_books(url, user, password, insecure=False):
    """The address books at url: url itself if it is one, else those found from it."""
    status, url, data = request("PROPFIND", url, user, password, PROPFIND_BOOKS, depth=0, insecure=insecure)
    if status == 207:
        for _href, props in _responses(_xml(data)):
            rt = props.get(f"{{{DAV}}}resourcetype")
            if rt is not None and rt.find(f"{{{CARD}}}addressbook") is not None:
                return [url]
    # Find the user's principal, then their address book home, then the books in it.
    start = url
    status, start, data = request("PROPFIND", start, user, password, PROPFIND_PRINCIPAL, depth=0, insecure=insecure)
    if status != 207:
        wk = urllib.parse.urljoin(url, "/.well-known/carddav")
        status, start, data = request("PROPFIND", wk, user, password, PROPFIND_PRINCIPAL, depth=0, insecure=insecure)
    if status != 207:
        raise FetchError(f"That address isn't a contacts server (CardDAV): HTTP {status}")
    principal = next((_href_in(p.get(f"{{{DAV}}}current-user-principal")) for _h, p in _responses(_xml(data))
                      if p.get(f"{{{DAV}}}current-user-principal") is not None), "")
    principal = urllib.parse.urljoin(start, principal) if principal else start
    status, principal, data = request("PROPFIND", principal, user, password, PROPFIND_HOME, depth=0, insecure=insecure)
    home = next((_href_in(p.get(f"{{{CARD}}}addressbook-home-set")) for _h, p in _responses(_xml(data))
                 if p.get(f"{{{CARD}}}addressbook-home-set") is not None), "") if status == 207 else ""
    if not home:
        raise FetchError("No address books found for that user on the server")
    home = urllib.parse.urljoin(principal, home)
    status, home, data = request("PROPFIND", home, user, password, PROPFIND_BOOKS, depth=1, insecure=insecure)
    books = []
    if status == 207:
        for href, props in _responses(_xml(data)):
            rt = props.get(f"{{{DAV}}}resourcetype")
            if rt is not None and rt.find(f"{{{CARD}}}addressbook") is not None:
                books.append(urllib.parse.urljoin(home, href))
    if not books:
        raise FetchError("No address books found for that user on the server")
    return books[:MAX_BOOKS]


def carddav_contacts(url, user, password, insecure=False):
    """Contacts with a birthday from every address book at url (names and birthdays only)."""
    out, size = [], 0
    for book in address_books(url, user, password, insecure):
        cards = _cards(book, user, password, insecure)
        if cards is None:
            raise FetchError("The contacts server would not list its contacts (REPORT)")
        for text in cards:
            size += len(text)
            if size > MAX_FETCH:
                raise FetchError("Too many contacts to read (20 MB at most)")
            out += read_vcard(text)
    return out


def ics_contacts(url, user=None, password=None, insecure=False):
    """Birthdays from a calendar address (.ics), such as a secret iCal link."""
    status, _url, data = request("GET", url, user, password, insecure=insecure)
    if status != 200:
        raise FetchError(f"Could not read that calendar: HTTP {status}")
    if len(data) > MAX_BYTES:
        raise FetchError("That calendar is too big (5 MB at most)")
    text = data.decode("utf-8", "replace")
    if "BEGIN:VCALENDAR" not in text[:20000].upper():
        raise FetchError("That address isn't a calendar (.ics)")
    return read_ics(text)

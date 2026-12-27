"""Keeping people's connections off the server's own network (public mode).

On a public Paper Folk, people type in addresses: their Immich, PhotoPrism or LibrePhotos,
a contacts server, a birthday calendar. Those must not reach the server's own network
(its other containers, the cloud's metadata service). Checking the address when it's saved
isn't enough: a server can redirect elsewhere, and a name can resolve to another address
later. So every connection made for a person goes through open_url(), which

    resolves the host, refuses private, loopback, link-local and reserved addresses,
    then connects to the very address it checked (so DNS can't change in between),
    and checks every redirect the same way.

restrict(allowed_hosts) switches this on for the current request (and the jobs it starts,
which copy its context). Hosts the admin allowed on People and limits are let through.
Outside a restricted context (a home install, the first admin) nothing changes.
"""

from __future__ import annotations

import contextvars
import http.client
import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request

_allowed = contextvars.ContextVar("paperfolk_net_allowed", default=None)   # None: not restricted


class Blocked(urllib.error.URLError):
    """An address on the server's own network."""


def restrict(allowed_hosts=()):
    """Restrict connections from here on in this context. Returns a token for unrestrict()."""
    return _allowed.set({h.strip().lower() for h in allowed_hosts if h and h.strip()})


def unrestrict(token):
    _allowed.reset(token)


def restricted():
    return _allowed.get() is not None


def _private(ip):
    ip = ipaddress.ip_address(ip.split("%")[0])
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified


def _why(host):
    return (f"Paper Folk can't connect to {host or 'that address'}: it's on the server's own network. "
            "Use an address on the internet, or ask the admin to allow it.")


def check_host(host):
    """Refuse a host name that's on the server's own network (by name), if restricted."""
    allowed = _allowed.get()
    host = (host or "").strip("[]").lower()
    if allowed is None or host in allowed:
        return
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".lan", ".home.arpa", ".localhost")):
        raise Blocked(_why(host))


def _address(host, port):
    """The address to connect to: checked, if restricted."""
    allowed = _allowed.get()
    if allowed is None or host.lower() in allowed:
        return host
    check_host(host)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise urllib.error.URLError(e) from None
    for *_rest, addr in infos:
        if _private(addr[0]):
            raise Blocked(_why(host))
    return infos[0][4][0]


class _HTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.create_connection((_address(self.host, self.port), self.port), self.timeout,
                                             self.source_address)


class _HTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        sock = socket.create_connection((_address(self.host, self.port), self.port), self.timeout,
                                        self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=self._context)


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_host(urllib.parse.urlsplit(newurl).hostname)   # the address itself is checked on connect
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def opener(context=None, redirects=True):
    """An opener for one person's connections; unrestricted ones are plain urllib."""
    https = _HTTPSHandler(context=context) if restricted() else urllib.request.HTTPSHandler(context=context)
    handlers = [https]
    if restricted():
        handlers += [_HTTPHandler, _Redirects if redirects else _NoRedirect]
    elif not redirects:
        handlers.append(_NoRedirect)
    return urllib.request.build_opener(*handlers)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def open_url(req, timeout=None, context=None, redirects=True):
    """urllib.request.urlopen, made safe for people's own addresses when restricted."""
    try:
        return opener(context, redirects).open(req, timeout=timeout)
    except urllib.error.URLError as e:
        if isinstance(e.reason, Blocked):    # urllib wraps what connect() raised: say it plainly
            raise e.reason from None
        raise

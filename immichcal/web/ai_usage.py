"""A monthly allowance of AI pictures, for people on a public Paper Folk (see auth.py).

The admin's providers may cost money for every picture, so each invited person may make
a set number a month (People and limits). The first admin, and a local install, have no
limit. Each picture a provider makes counts: an edit, a sharpen, a fill, a sticker, a card
back. Failed calls don't count. Counts live in the person's own /config/.../ai_usage.json.
"""

from __future__ import annotations

import datetime as dt
import os
import threading

from ..ai.providers import AIError
from ..dates import MONTHS
from .config import read_json, write_json

METERED = ("edit", "run")       # the calls that make a picture; test() and object_info() don't
DEFAULT_LIMIT = 50


class AllowanceUsed(AIError):
    def __init__(self, msg):
        super().__init__(msg, refused=True, status=429)


def month_key(today=None):
    return (today or dt.date.today()).strftime("%Y-%m")


class AIMeter:
    def __init__(self, config_dir):
        self.path = os.path.join(config_dir, "ai_usage.json")
        self.lock = threading.Lock()

    def used(self, today=None):
        return int(read_json(self.path, {}).get(month_key(today), 0))

    def add(self, n=1, today=None):
        with self.lock:
            d = read_json(self.path, {})
            k = month_key(today)
            d[k] = int(d.get(k, 0)) + n
            write_json(self.path, dict(sorted(d.items())[-24:]))     # two years is plenty

    def check(self, limit, today=None):
        if not limit:
            return
        if self.used(today) >= limit:
            today = today or dt.date.today()
            nxt = (today.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
            raise AllowanceUsed(f"You've used all {limit} of your AI pictures for {MONTHS[today.month - 1]}. "
                                f"You get {limit} more on 1 {MONTHS[nxt.month - 1]}.")


class Metered:
    """Wraps a provider: each picture made is checked against the allowance and counted."""

    def __init__(self, inner, meter, limit):
        self._inner, self._meter, self._limit = inner, meter, limit

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if name not in METERED or not callable(attr):
            return attr

        def call(*a, **kw):
            self._meter.check(self._limit)
            out = attr(*a, **kw)
            self._meter.add()
            return out
        return call


def usage_text(used, limit, today=None):
    month = MONTHS[(today or dt.date.today()).month - 1]
    if not limit:
        return f"{used} AI picture{'s' if used != 1 else ''} made in {month}."
    return f"{used} of your {limit} AI pictures used in {month}."

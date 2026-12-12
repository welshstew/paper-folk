"""Projects: one JSON file per printable in /config/projects/<kind>/<id>.json.

Card decks keep their own folder (/config/decks) from before; new printables
(the perpetual birthday calendar first) live here.
"""

from __future__ import annotations

import os
import re
import threading
import uuid

from .config import read_json, write_json

ID_RE = re.compile(r"^[0-9a-f]{12}$")
KIND_RE = re.compile(r"^[a-z]+$")


class ProjectStore:
    def __init__(self, paths, kind):
        if not KIND_RE.match(kind):
            raise ValueError("bad project kind")
        self.kind = kind
        self.folder = os.path.join(paths.projects, kind)
        self.lock = threading.RLock()

    def _path(self, pid):
        if not ID_RE.match(pid or ""):
            raise KeyError("No such project")
        return os.path.join(self.folder, f"{pid}.json")

    def new_id(self):
        return uuid.uuid4().hex[:12]

    def load(self, pid):
        d = read_json(self._path(pid), None)
        if d is None:
            raise KeyError("No such project")
        return d

    def save(self, d):
        with self.lock:
            os.makedirs(self.folder, exist_ok=True)
            write_json(self._path(d["id"]), d)

    def delete(self, pid):
        path = self._path(pid)
        if not os.path.exists(path):
            raise KeyError("No such project")
        os.remove(path)

    def all(self):
        try:
            names = os.listdir(self.folder)
        except FileNotFoundError:
            return []
        out = []
        for n in names:
            if n.endswith(".json") and ID_RE.match(n[:-5]):
                d = read_json(os.path.join(self.folder, n), None)
                if d:
                    out.append(d)
        return sorted(out, key=lambda d: d.get("created", ""), reverse=True)

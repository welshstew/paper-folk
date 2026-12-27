"""The Photos page: people and photos uploaded to Paper Folk (sources/uploads.py).

People are added here by name, with a birthday kept in Paper Folk's own list (the same
one the Birthdays page uses). Photos are uploaded one request each, and each face in a
photo is named by tapping it.
"""

from __future__ import annotations

def _svc():
    from . import service      # service.py imports this module
    return service


KEEP = object()   # "leave it as it is" for optional arguments that may be None


class UploadsMixin:
    def _uploads(self):
        api = self.api()
        if api.kind != "uploads":
            raise _svc().NotConfigured("Choose Settings → Photo source → Upload to Paper Folk to upload photos.")
        return api.inner

    def uploads_view(self):
        up = self._uploads()
        lib = up.library()
        bdays = self.birthdays.load()
        counts = {}
        for ph in lib["photos"].values():
            for who in {f["person"] for f in ph["faces"] if f["person"]}:
                counts[who] = counts.get(who, 0) + 1
        people = [{"id": k, "name": p["name"], "hidden": bool(p.get("hidden")),
                   "birthday": (bdays.get(k) or {}).get("date"), "photos": counts.get(k, 0),
                   "face_url": f"/img/face/{k}?v={p.get('rev', 0)}"}
                  for k, p in lib["people"].items()]
        people.sort(key=lambda p: p["name"].casefold())
        photos = []
        for k, ph in lib["photos"].items():
            photos.append({"id": k, "thumb_url": f"/img/thumb/{k}", "preview_url": f"/img/preview/{k}",
                           "w": ph["w"], "h": ph["h"], "taken": ph.get("taken"), "added": ph.get("added"),
                           "favourite": bool(ph.get("favourite")), "name": ph.get("name") or "",
                           "faces": ph["faces"],
                           "unnamed": not ph["faces"] or any(not f["person"] for f in ph["faces"])})
        photos.sort(key=lambda p: (p["taken"] or p["added"] or "", p["id"]), reverse=True)
        used = sum(ph.get("bytes", 0) for ph in lib["photos"].values())
        return {"people": people, "photos": photos, "used": used, "quota": up.quota,
                "storage": _svc().storage_text(used, up.quota), "used_text": _svc().size_text(used),
                "quota_text": _svc().size_text(up.quota) if up.quota else None}

    def add_upload_person(self, name, birthday=None):
        up = self._uploads()
        pid = up.add_person(name)
        if birthday:
            try:
                self.birthdays.set_many([{"person": pid, "date": birthday, "from": "manual"}])
            except ValueError:
                up.remove_person(pid)       # a bad date: don't leave half a person behind
                raise
        return {"id": pid}

    def update_upload_person(self, pid, name=None, birthday=KEEP, hidden=None):
        _svc().check_id(pid, "person")
        up = self._uploads()
        if birthday is not KEEP:
            self.birthdays.set_many([{"person": pid, "date": birthday or None, "from": "manual"}])
        up.update_person(pid, name=name, hidden=hidden)
        return {"ok": True}

    def delete_upload_person(self, pid):
        _svc().check_id(pid, "person")
        self._uploads().remove_person(pid)
        self.birthdays.set_many([{"person": pid, "date": None}])
        return {"ok": True}

    def add_upload(self, data, filename=""):
        up = self._uploads()
        by = None
        if getattr(self, "space_id", None):      # a shared space remembers who added each photo
            from .accounts import current_user
            by = (current_user() or {}).get("id")
        pid, entry, new = up.add_photo(data, filename, added_by=by)
        return {"id": pid, "new": new, "taken": entry.get("taken"), "w": entry["w"], "h": entry["h"],
                "thumb_url": f"/img/thumb/{pid}", "preview_url": f"/img/preview/{pid}"}

    def update_upload(self, asset_id, faces=None, favourite=None, taken=None):
        _svc().check_id(asset_id, "photo")
        ph = self._uploads().update_photo(asset_id, faces=faces, favourite=favourite, taken=taken)
        return {"id": asset_id, "faces": ph["faces"], "favourite": ph["favourite"], "taken": ph.get("taken")}

    def remove_uploads_by(self, uid):
        """A shared space: remove the photos someone added (their account was deleted)."""
        return self._uploads().remove_photos_by(uid)

    def delete_upload(self, asset_id):
        _svc().check_id(asset_id, "photo")
        self._uploads().remove_photo(asset_id)
        return {"ok": True}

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
MAX_SEND = 200    # photos sent to a space in one go


def _space_role():
    from .spaces import current_space
    s = current_space()
    return s["role"] if s else None


def _me():
    from .accounts import current_user
    return (current_user() or {}).get("id")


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
        in_space = bool(getattr(self, "space_id", None))
        names = self.member_names() if in_space else {}
        me, role = (_me(), _space_role()) if in_space else (None, None)
        for k, ph in lib["photos"].items():
            by = ph.get("added_by")
            photos.append({"id": k, "thumb_url": f"/img/thumb/{k}", "preview_url": f"/img/preview/{k}",
                           "w": ph["w"], "h": ph["h"], "taken": ph.get("taken"), "added": ph.get("added"),
                           "favourite": bool(ph.get("favourite")), "name": ph.get("name") or "",
                           "faces": ph["faces"],
                           "unnamed": not ph["faces"] or any(not f["person"] for f in ph["faces"]),
                           "added_by": by, "added_by_name": names.get(by, "Someone who's left") if by else None,
                           "mine": bool(by and by == me),
                           "can_delete": not in_space or role == "owner" or bool(by and by == me)})
        photos.sort(key=lambda p: (p["taken"] or p["added"] or "", p["id"]), reverse=True)
        used = sum(ph.get("bytes", 0) for ph in lib["photos"].values())
        return {"people": people, "photos": photos, "used": used, "quota": up.quota,
                "space": in_space, "can_edit": not in_space or role in ("owner", "editor"),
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

    # -- shared spaces: photos sent from someone's own library ---------------- #
    def send_to_space(self, person, ids, names=True, birthdays=True, by=None):
        """Copy photos from a person's own library (their Service, `person`) into this space's
        uploads, as a job. With names, the faces their library knows come too, matched to the
        space's people by name (new names are added); with birthdays, those people's birthdays
        too, where the space has none. Returns (job, started)."""
        ids = list(dict.fromkeys(ids or []))
        if not ids:
            raise ValueError("Choose some photos first")
        if len(ids) > MAX_SEND:
            raise ValueError(f"Send at most {MAX_SEND} photos at a time")
        for i in ids:
            _svc().check_id(i, "photo")
        up = self._uploads()
        src = person.api()          # fail fast, before the job, if their photos aren't connected

        def run(job):
            from ..sources.uploads import QuotaError
            n = len(ids)
            theirs = {}
            if names or birthdays:
                try:
                    theirs = {p["id"]: p for p in src.people() if p.get("name")}
                except Exception:  # noqa: BLE001 - photos still come, without names
                    theirs = {}
            ours = {p["name"].casefold(): k for k, p in up.library()["people"].items()}
            named = {}           # their person id -> our person id
            added, same, failed = 0, 0, []
            for i, aid in enumerate(ids):
                job.update(f"Copying photo {i + 1} of {n}", done=i, total=n)
                try:
                    try:
                        data, _mime = src.fullsize(aid)
                        pid, entry, new = up.add_photo(data, f"{aid}.jpg", added_by=by)
                    except QuotaError:
                        raise
                    except ValueError:      # too big, or a format uploads can't read: the screen size
                        data, _mime = src.preview(aid)
                        pid, entry, new = up.add_photo(data, f"{aid}.jpg", added_by=by)
                except QuotaError as e:
                    failed.append(str(e))
                    break
                except Exception as e:  # noqa: BLE001 - one photo shouldn't stop the rest
                    from .jobs import friendly_error
                    failed.append(friendly_error(e))
                    continue
                if not new:
                    same += 1
                    continue
                added += 1
                if not (names and "faces" in src.features):
                    continue
                try:
                    faces = []
                    for f in src.faces(aid):
                        w, h = f.get("imageWidth") or 0, f.get("imageHeight") or 0
                        who = (f.get("person") or {}).get("id")
                        if not (w and h) or who not in theirs:
                            continue
                        if who not in named:
                            key = theirs[who]["name"].casefold()
                            if key not in ours:
                                ours[key] = up.add_person(theirs[who]["name"])
                            named[who] = ours[key]
                        faces.append({"box": [f["boundingBoxX1"] / w, f["boundingBoxY1"] / h,
                                              f["boundingBoxX2"] / w, f["boundingBoxY2"] / h],
                                      "person": named[who]})
                    if faces:
                        up.update_photo(pid, faces=faces[:40])
                except Exception:  # noqa: BLE001 - the photo is in; the names can be added by hand
                    pass
            if birthdays and named:
                have = self.birthdays.load()
                todo = [{"person": ours_id, "date": theirs[t]["birthDate"], "from": "manual"}
                        for t, ours_id in named.items()
                        if theirs[t].get("birthDate") and not (have.get(ours_id) or {}).get("date")]
                if todo:
                    try:
                        self.birthdays.set_many(todo)
                    except ValueError:
                        pass
            job.update("Done", done=n, total=n)
            return {"added": added, "same": same, "failed": failed, "people": len(named)}

        return self.jobs.submit("send", "send-photos", run)

    def remove_uploads_by(self, uid):
        """A shared space: remove the photos someone added (their account was deleted)."""
        ids = self._uploads().remove_photos_by(uid)
        for pid in ids:
            self.cache.forget(pid)
        return len(ids)

    def delete_upload(self, asset_id):
        _svc().check_id(asset_id, "photo")
        if getattr(self, "space_id", None) and _space_role() != "owner":
            ph = self._uploads().library()["photos"].get(asset_id) or {}
            if ph.get("added_by") != _me():
                raise PermissionError("You can delete the photos you added. The space's owner can delete any.")
        self._uploads().remove_photo(asset_id)
        self.cache.forget(asset_id)   # or its thumbs and previews would still be served
        return {"ok": True}

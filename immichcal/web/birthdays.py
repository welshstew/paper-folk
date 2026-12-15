"""Birthdays kept in Paper Folk: set by hand, or imported from contacts (stage B of
design/more-sources.md). The dates live in /config/birthdays.json (state.BirthdayStore)
and sources.overlay.WithBirthdays lays them over the photo source's people."""

import urllib.parse

from ..birthdays import match, read_contacts
from ..sources import SourceError
from ..dates import birthday_text, has_year, parse_birth, parse_birthday
from .jobs import friendly_error


def _shown(value):
    d = parse_birthday(value)
    if not d:
        return None
    return d.isoformat() if has_year(d) else birthday_text(d)


class BirthdaysMixin:
    def birthdays_view(self):
        """Every named person (hidden ones too), their date and where it came from."""
        api = self.api()
        out = []
        for p in api.people(with_hidden=True):
            name = (p.get("name") or "").strip()
            if not name:
                continue
            src_date = p.get("sourceBirthDate") if p.get("birthDateFrom") else p.get("birthDate")
            out.append({"id": p["id"], "name": name, "hidden": bool(p.get("isHidden")),
                        "date": p.get("birthDate") if parse_birthday(p.get("birthDate")) else None,
                        "shown": _shown(p.get("birthDate")),
                        "from": p.get("birthDateFrom") or (api.kind if parse_birth(src_date) else None),
                        "source_date": src_date if parse_birth(src_date) else None,
                        "face_url": f"/img/face/{p['id']}?v={p.get('updatedAt') or ''}",
                        "link": api.person_link(p["id"])})
        out.sort(key=lambda x: x["name"].casefold())
        can_copy = "save_birthdays" in api.features
        copy, no_year = self._to_copy(out, api.kind) if can_copy else ([], [])
        return {"people": out, "source": api.label,
                "write_back": self.settings.effective()["write_birthdays"] and can_copy,
                "can_copy": can_copy, "to_copy": copy, "copy_no_year": no_year}

    @staticmethod
    def _to_copy(people, kind):
        """The birthdays kept in Paper Folk that the photo source doesn't have yet: those
        with a year, which the source can store, and those without, which it can't."""
        copy, no_year = [], []
        for p in people:
            if p["from"] in (None, kind) or not p["date"]:
                continue   # no date, or the date is the source's own
            d = parse_birthday(p["date"])
            if not d:
                continue
            if not has_year(d):
                no_year.append({"id": p["id"], "name": p["name"]})
            elif d.isoformat() != (p["source_date"] or "")[:10]:
                copy.append({"id": p["id"], "name": p["name"], "date": d.isoformat(), "was": p["source_date"]})
        return copy, no_year

    def copy_birthdays(self):
        """"Copy these birthdays to <source>": set every Paper Folk birthday with a year that
        the source doesn't have yet. Asked for by a click (with a confirmation in the page),
        so it works whether or not "Also save birthdays" is on. Paper Folk keeps its own
        dates either way."""
        api = self.api()
        if "save_birthdays" not in api.features:
            raise ValueError(f"{api.label} can't store birthdays")
        view = self.birthdays_view()
        out = self._write(api, [{"person": p["id"], "date": p["date"]} for p in view["to_copy"]])
        out["no_year"] = len(view["copy_no_year"])
        return out

    def set_birthdays(self, items):
        """items: [{"person", "date" ("YYYY-MM-DD", "--MM-DD" or None to remove), "from"}]."""
        from .service import check_id
        clean = []
        for it in items:
            clean.append({"person": check_id(str(it.get("person") or ""), "person"),
                          "date": it.get("date") or None, "from": it.get("from") or "manual"})
        self.birthdays.set_many(clean)
        return {"saved": len(clean), "immich": self._write_back(clean)}

    def _write_back(self, items):
        """With "Also save birthdays in <source>" on, also set each date that has a year in
        the source (stage G). A date without a year, or a removed one, stays in Paper Folk
        only. The Paper Folk save already happened, so a failure here is only reported."""
        if not self.settings.effective()["write_birthdays"]:
            return None
        api = self.api()
        if "save_birthdays" not in api.features:
            return None
        return self._write(api, items)

    @staticmethod
    def _write(api, items):
        """Set each date that has a year in the source; count the ones without. Stops at
        the first refusal and says why."""
        out = {"written": 0, "no_year": 0, "error": None, "label": api.label}
        for it in items:
            d = parse_birthday(it["date"]) if it["date"] else None
            if not d:
                continue
            if not has_year(d):
                out["no_year"] += 1
                continue
            try:
                api.set_birthday(it["person"], d.isoformat())
            except SourceError as e:
                if e.status == 403 and api.kind == "immich":
                    out["error"] = (f"{api.label} refused: the API key needs the person.update permission "
                                    "to save birthdays. They are saved in Paper Folk.")
                elif e.status in (403, 404):
                    out["error"] = (f"{api.label} refused to change that person (only people the account "
                                    "owns can be changed). The birthdays are saved in Paper Folk.")
                else:
                    out["error"] = f"Could not save the birthday in {api.label}: {friendly_error(e)}"
                break
            out["written"] += 1
        return out

    def read_birthdays_file(self, text, filename=""):
        """Read a contacts file and match it to people. Nothing is saved: the browser shows
        the rows, and Save sends back only the ticked dates. Only names and birthdays leave
        this function; the file itself is never stored."""
        return self._birthday_review(read_contacts(text or "", filename or ""), (filename or "contacts")[:80])

    def check_birthday_source(self, source):
        """Read the contacts server or birthday calendar in Settings, then the same review
        as for a file. Nothing is saved until the user ticks and saves."""
        from ..carddav import carddav_contacts, ics_contacts
        cfg = self.settings.birthday_sources()
        if source == "carddav":
            c = cfg["carddav"]
            if not c["url"]:
                raise ValueError("Set up a contacts server first")
            contacts = carddav_contacts(c["url"], c["user"], c["password"], c["insecure"])
            label = f"the contacts server {urllib.parse.urlsplit(c['url']).netloc}"
        elif source == "ics":
            if not cfg["ics"]["url"]:
                raise ValueError("Set up a birthday calendar first")
            contacts = ics_contacts(cfg["ics"]["url"])
            label = f"the calendar on {urllib.parse.urlsplit(cfg['ics']['url']).netloc}"
        else:
            raise ValueError("Unknown birthday source")
        return self._birthday_review(contacts, label)

    def _birthday_review(self, contacts, label):
        api = self.api()
        people = [p for p in api.people(with_hidden=True) if (p.get("name") or "").strip()]
        rows = match(people, contacts)
        for r in rows:
            r["current_shown"] = _shown(r["current"])
            r["date_shown"] = _shown(r["date"])
            r["face_url"] = f"/img/face/{r['id']}"
        rows.sort(key=lambda r: ({"sure": 0, "likely": 1}.get(r["match"], 2), r["name"].casefold()))
        return {"rows": rows, "file": label, "contacts": len(contacts),
                "choices": sorted(({"name": c["name"], "date": c["date"], "shown": _shown(c["date"])}
                                   for c in contacts), key=lambda c: c["name"].casefold())}

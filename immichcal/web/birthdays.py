"""Birthdays kept in Paper Folk: set by hand, or imported from contacts (stage B of
design/more-sources.md). The dates live in /config/birthdays.json (state.BirthdayStore)
and sources.overlay.WithBirthdays lays them over the photo source's people."""

from ..birthdays import match, read_contacts
from ..dates import birthday_text, has_year, parse_birth, parse_birthday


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
        return {"people": out, "source": api.label}

    def set_birthdays(self, items):
        """items: [{"person", "date" ("YYYY-MM-DD", "--MM-DD" or None to remove), "from"}]."""
        from .service import check_id
        clean = []
        for it in items:
            clean.append({"person": check_id(str(it.get("person") or ""), "person"),
                          "date": it.get("date") or None, "from": it.get("from") or "manual"})
        self.birthdays.set_many(clean)
        return {"saved": len(clean)}

    def read_birthdays_file(self, text, filename=""):
        """Read a contacts file and match it to people. Nothing is saved: the browser shows
        the rows, and Save sends back only the ticked dates. Only names and birthdays leave
        this function; the file itself is never stored."""
        contacts = read_contacts(text or "", filename or "")
        api = self.api()
        people = [p for p in api.people(with_hidden=True) if (p.get("name") or "").strip()]
        rows = match(people, contacts)
        for r in rows:
            r["current_shown"] = _shown(r["current"])
            r["date_shown"] = _shown(r["date"])
            r["face_url"] = f"/img/face/{r['id']}"
        rows.sort(key=lambda r: ({"sure": 0, "likely": 1}.get(r["match"], 2), r["name"].casefold()))
        return {"rows": rows, "file": (filename or "contacts")[:80], "contacts": len(contacts),
                "choices": sorted(({"name": c["name"], "date": c["date"], "shown": _shown(c["date"])}
                                   for c in contacts), key=lambda c: c["name"].casefold())}

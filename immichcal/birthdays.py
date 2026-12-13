"""Birthdays from other places: read contacts files and match them to people.

Only names and birthdays are read; every other contact field is skipped and never kept.
See design/more-sources.md, section 4.

    contacts = read_contacts(text, filename)   # [{"name", "nicknames", "date"}]
    rows = match(people, contacts)             # one row per named person
"""

import csv
import datetime as dt
import io
import quopri
import re
import unicodedata

from .dates import NO_YEAR, birthday_str, parse_birthday

MAX_BYTES = 5 * 1024 * 1024


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #
def read_date(value, omit_year=None):
    """A birthday from a contacts file as "YYYY-MM-DD" or "--MM-DD", or None.

    Understands 1985-03-14, 19850314, --03-14, --0314, a date-time (1985-03-14T00:00:00Z)
    and iPhone's stand-in year for "no year" (X-APPLE-OMIT-YEAR=1604)."""
    v = (value or "").strip()
    if not v:
        return None
    if v.startswith("--"):
        d = parse_birthday(v[:7] if v[4:5] == "-" else v[:6])
        return birthday_str(d) if d else None
    v = v.split("T")[0]
    m = re.fullmatch(r"(\d{4})-?(\d{2})-?(\d{2})", v)
    if not m:
        return None
    y, mo, da = (int(x) for x in m.groups())
    no_year = (omit_year is not None and y == omit_year) or y in (1604, 0, NO_YEAR)
    try:
        d = dt.date(NO_YEAR if no_year else y, mo, da)
    except ValueError:
        return None
    if not no_year and not (1850 <= y <= dt.date.today().year):
        return None
    return birthday_str(d)


# --------------------------------------------------------------------------- #
# vCard (.vcf): iPhone, Android, Google, Outlook, CardDAV servers
# --------------------------------------------------------------------------- #
def _unfold(text):
    """Join folded lines (RFC 6350: a line starting with a space or tab continues the last;
    vCard 2.1 quoted-printable: a line ending in '=' continues on the next)."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].split(":", 1)[0].upper():
            lines[-1] = lines[-1][:-1] + raw
        else:
            lines.append(raw)
    return lines


def _split_prop(line):
    """'item1.BDAY;VALUE=date:1985-03-14' -> ("BDAY", {"VALUE": "date"}, "1985-03-14")."""
    if ":" not in line:
        return None, {}, ""
    head, value = line.split(":", 1)
    parts = head.split(";")
    name = parts[0].split(".")[-1].upper()
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.upper()] = v if _ else ""
        if not _:
            params.setdefault("TYPE", k)
    if params.get("ENCODING", "").upper() == "QUOTED-PRINTABLE" or "QUOTED-PRINTABLE" in params:
        charset = params.get("CHARSET", "utf-8") or "utf-8"
        try:
            value = quopri.decodestring(value.encode("latin-1", "replace")).decode(charset, "replace")
        except LookupError:
            value = quopri.decodestring(value.encode("latin-1", "replace")).decode("utf-8", "replace")
    return name, params, value


def _unescape(v):
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def _split_escaped(v, sep):
    return [_unescape(x) for x in re.split(r"(?<!\\)" + re.escape(sep), v)]


def read_vcard(text):
    out, cur = [], None
    for line in _unfold(text):
        name, params, value = _split_prop(line)
        if name == "BEGIN" and value.strip().upper() == "VCARD":
            cur = {"fn": "", "n": "", "nicknames": [], "bday": None}
        elif name == "END" and value.strip().upper() == "VCARD" and cur is not None:
            full = cur["fn"] or cur["n"]
            if full and cur["bday"]:
                out.append({"name": full, "nicknames": cur["nicknames"], "date": cur["bday"]})
            cur = None
        elif cur is None:
            continue
        elif name == "FN":
            cur["fn"] = _unescape(value).strip()
        elif name == "N":
            fam, given, extra, *_ = _split_escaped(value, ";") + ["", "", ""]
            cur["n"] = " ".join(x.strip() for x in (given, extra, fam) if x.strip())
        elif name == "NICKNAME":
            cur["nicknames"] += [x.strip() for x in _split_escaped(value, ",") if x.strip()]
        elif name == "BDAY" and not cur["bday"]:
            omit = params.get("X-APPLE-OMIT-YEAR")
            cur["bday"] = read_date(_unescape(value), int(omit) if (omit or "").isdigit() else None)
    return out


# --------------------------------------------------------------------------- #
# CSV: Google Contacts, Outlook, or any sheet with name and birthday columns
# --------------------------------------------------------------------------- #
def read_csv(text):
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return []
    head = [h.strip().lower() for h in rows[0]]

    def col(*names):
        return next((i for i, h in enumerate(head) if h in names), None)

    name_i = col("name", "full name", "display name", "person")
    first_i, middle_i, last_i = col("first name", "given name"), col("middle name"), col("last name", "family name", "surname")
    nick_i = col("nickname")
    bday_i = col("birthday", "birth date", "date of birth", "dob", "birthdate")
    if bday_i is None or (name_i is None and first_i is None and last_i is None):
        raise ValueError("The CSV needs a Name (or First Name and Last Name) column and a Birthday column")
    out = []
    for r in rows[1:]:
        def cell(i):
            return r[i].strip() if i is not None and i < len(r) else ""
        name = cell(name_i) or " ".join(x for x in (cell(first_i), cell(middle_i), cell(last_i)) if x)
        date = read_date(cell(bday_i))
        if name and date:
            out.append({"name": name, "nicknames": [cell(nick_i)] if cell(nick_i) else [], "date": date})
    return out


def read_contacts(text, filename=""):
    """Contacts with a birthday from a .vcf or .csv file's text."""
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise ValueError("That file is too big (5 MB at most)")
    if "BEGIN:VCARD" in text[:20000].upper() or filename.lower().endswith(".vcf"):
        return read_vcard(text)
    if filename.lower().endswith(".csv") or "," in text[:2000] or ";" in text[:2000]:
        return read_csv(text)
    raise ValueError("That isn't a contacts file: use a .vcf (vCard) or .csv file")


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #
def norm(name):
    """'  Zoë  O'Brien-Smith ' -> 'zoe obriensmith' (case, accents, punctuation ignored)."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = re.sub(r"[^\w\s,]", "", s)
    if "," in s:  # "Smith, Alice" -> "alice smith"
        last, _, first = s.partition(",")
        s = f"{first} {last}"
    return " ".join(s.replace(",", " ").split())


def _likely(person, contact):
    p = norm(person).split()
    names = [norm(contact["name"]).split()]
    if not p or not names[0]:
        return False
    if sorted(p) == sorted(names[0]):
        return True  # same names, another order
    c = names[0]
    if len(p) >= 2 and len(c) >= 2 and p[0] == c[0] and p[-1] == c[-1]:
        return True  # middle names differ
    for nick in contact.get("nicknames", []):
        n = norm(nick).split()
        if n and len(p) >= 2 and len(c) >= 2 and p[0] == n[0] and p[-1] == c[-1]:
            return True  # "Bob Smith" is "Robert Smith" (nickname Bob)
        if n and n == p:
            return True
    return False


def match(people, contacts):
    """One row per named person: {"id", "name", "current", "match", "contact", "date",
    "others"}. match is "sure" (same full name), "likely" or None.

    people: [{"id", "name", "birthDate"}]; contacts: from read_contacts."""
    by_norm = {}
    for c in contacts:
        by_norm.setdefault(norm(c["name"]), []).append(c)
    rows = []
    for p in people:
        name = (p.get("name") or "").strip()
        if not name:
            continue
        sure = by_norm.get(norm(name), [])
        likely = [c for c in contacts if c not in sure and _likely(name, c)]
        found = sure or likely
        dates = sorted({c["date"] for c in found})
        kind = None
        if sure:
            kind = "sure" if len({c["date"] for c in sure}) == 1 else "likely"
        elif likely:
            kind = "likely"
        best = found[0] if found else None
        current = p.get("birthDate")
        same = bool(best) and _same_day(best["date"], current)
        rows.append({"id": p["id"], "name": name, "current": current,
                     "match": kind, "contact": best["name"] if best else None,
                     "date": best["date"] if best else None, "same": same,
                     # ticked to start with: sure matches for people with no date yet
                     "tick": kind == "sure" and not current,
                     "others": [d for d in dates if best and d != best["date"]]})
    return rows


def _same_day(new, current):
    """True if new adds nothing: the same date, or the same day and month without a year."""
    a, b = parse_birthday(new), parse_birthday(current)
    if not a or not b:
        return False
    if a == b:
        return True
    return a.year == NO_YEAR and (a.month, a.day) == (b.month, b.day)

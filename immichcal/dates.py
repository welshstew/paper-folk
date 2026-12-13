"""Date and text helpers."""

import calendar
import datetime as dt

MONTHS = list(calendar.month_name)[1:]


# A birthday with no year ("--03-14", from phone contacts) is held as a date in this
# leap year, so 29 February works. Only day-and-month pages use it (parse_birthday);
# everything that needs a year (ages) uses parse_birth, which treats it as unknown.
NO_YEAR = 4


def parse_birth(value):
    """A full date of birth, or None (missing, unreadable or without a year)."""
    if not value:
        return None
    try:
        d = dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
    return None if d.year == NO_YEAR else d


def parse_birthday(value):
    """A birthday for day-and-month pages: a full date, or a NO_YEAR date for "--MM-DD"
    (also "--MMDD"). None if missing or unreadable."""
    if not value:
        return None
    v = str(value).strip()
    if v.startswith("--"):
        md = v[2:].replace("-", "")
        if len(md) != 4 or not md.isdigit():
            return None
        try:
            return dt.date(NO_YEAR, int(md[:2]), int(md[2:]))
        except ValueError:
            return None
    try:
        return dt.date.fromisoformat(v[:10])
    except ValueError:
        return None


def has_year(born):
    return born is not None and born.year != NO_YEAR


def birthday_str(born):
    """The stored form: "YYYY-MM-DD", or "--MM-DD" without a year."""
    return born.isoformat() if has_year(born) else f"--{born.month:02d}-{born.day:02d}"


def birthday_text(born):
    """For people: "14 March 1985", or "14 March" without a year."""
    text = f"{born.day} {MONTHS[born.month - 1]}"
    return f"{text} {born.year}" if has_year(born) else text


def birthday_in(year, born):
    """Birthday date in a given year (29 Feb -> 28 Feb in non-leap years)."""
    if born.month == 2 and born.day == 29 and not calendar.isleap(year):
        return dt.date(year, 2, 28)
    return dt.date(year, born.month, born.day)


def ordinal(n):
    suf = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def join_and(items):
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]

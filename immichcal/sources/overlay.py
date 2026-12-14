"""Paper Folk's own birthdays laid over a source's people."""

from .base import Source


class WithBirthdays(Source):
    """Wraps a source: people() gets the birthdays kept in Paper Folk.

    A person with a Paper Folk birthday gets "birthDate" set to it ("YYYY-MM-DD", or
    "--MM-DD" without a year), "birthDateFrom" (where it came from) and "sourceBirthDate"
    (the source's own date, or None). Everything else goes straight to the source."""

    def __init__(self, inner, birthdays):
        self.inner = inner
        self.birthdays = birthdays   # {person_id: {"date", "from", "set"}}

    def __getattr__(self, name):
        return getattr(self.inner, name)

    kind = property(lambda self: self.inner.kind)
    label = property(lambda self: self.inner.label)
    features = property(lambda self: self.inner.features | {"birthdays"})
    web_base = property(lambda self: self.inner.web_base)

    def people(self, with_hidden=False):
        out = []
        for p in self.inner.people(with_hidden=with_hidden):
            own = self.birthdays.get(p.get("id"))
            if own:
                p = {**p, "birthDate": own["date"], "birthDateFrom": own.get("from") or "manual",
                     "sourceBirthDate": p.get("birthDate")}
            out.append(p)
        return out


def _delegate(name):
    def call(self, *a, **kw):
        return getattr(self.inner, name)(*a, **kw)
    call.__name__ = name
    return call


for _name in ("check", "person_link", "face", "faces", "search", "count", "random", "preview",
              "fullsize", "thumbnail", "albums", "album_assets", "set_birthday"):
    setattr(WithBirthdays, _name, _delegate(_name))

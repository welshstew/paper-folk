"""What Paper Folk needs from a photo source (Immich today; PhotoPrism, a folder and
LibrePhotos later, see design/more-sources.md).

A source returns plain dicts in Immich's shape, limited to the fields below, so the rest
of the app does not change when a source is added. A new source translates its own data
into this shape.

Person:  {"id", "name" ("" if unnamed), "birthDate" ("YYYY-MM-DD" or None),
          "isHidden" (bool)}
Photo:   {"id", "isFavorite" (bool), "localDateTime" (ISO date-time the photo was taken),
          "fileCreatedAt" (ISO, fallback), "people": [Person, ...] (only with withPeople)}
Album:   {"id", "albumName", "assetCount"}
Face:    {"boundingBoxX1", "boundingBoxY1", "boundingBoxX2", "boundingBoxY2",
          "imageWidth", "imageHeight", "person": {"id", "name"} or None}
Image:   (bytes, mime type)

Search filters a source must understand (keyword arguments of search/count/random):
"""

SEARCH_FILTERS = frozenset({
    "personIds",    # list of person ids: photos with all of them
    "isFavorite",   # bool
    "takenBefore",  # ISO date-time
    "takenAfter",   # ISO date-time
    "albumIds",     # list of album ids
    "order",        # "asc" or "desc" by date taken
    "withPeople",   # bool: include "people" in each photo
})

# Optional abilities. Pages hide what a source cannot do.
FEATURES = frozenset({"faces", "favourites", "albums", "hidden", "birthdays", "random",
                      "save_birthdays"})  # save_birthdays: set_birthday() works


class SourceError(RuntimeError):
    """Any failed request to a photo source."""

    def __init__(self, msg, status=None, source=None):
        super().__init__(msg)
        self.status = status
        if source:
            self.source = source  # "PhotoPrism"; Immich's errors leave it unset


class AuthError(SourceError):
    """The source rejected the credentials (HTTP 401 or the same)."""


class UnreachableError(SourceError):
    """The source could not be reached at all (DNS, refused, timeout, TLS)."""


class NotSupported(SourceError):
    """This source cannot do that (for example, no face boxes)."""


class Source:
    kind = "base"          # "immich", "photoprism", "folder", ...
    label = "Photo source"  # shown to people: "Immich"
    features: frozenset = frozenset()

    # -- connection -------------------------------------------------------- #
    @property
    def web_base(self):
        """The source's own web address, or "" if it has none."""
        return ""

    def check(self):
        """Raise if the source cannot be used. Returns {"name", "email"} of the user."""
        raise NotImplementedError

    def person_link(self, person_id):
        """A link to the person in the source's own app, or None."""
        return None

    # -- people ------------------------------------------------------------ #
    def people(self, with_hidden=False):
        """Every person (named and unnamed). Hidden people only with with_hidden."""
        raise NotImplementedError

    def face(self, person_id):
        """The person's face thumbnail: (bytes, mime)."""
        raise NotImplementedError

    def set_birthday(self, person_id, date):
        """Write a birthday ("YYYY-MM-DD") to the source. Only with "save_birthdays": the
        optional write-back in Settings (off by default). Paper Folk otherwise only reads."""
        raise NotSupported(f"{self.label} has no birthdays to set")

    def faces(self, asset_id):
        """The faces in a photo (see Face above). Raises NotSupported without "faces"."""
        raise NotSupported(f"{self.label} has no face boxes")

    # -- photos ------------------------------------------------------------ #
    def search(self, size=200, **filters):
        """Up to size photos matching the filters (SEARCH_FILTERS)."""
        raise NotImplementedError

    def count(self, cap=5000, **filters):
        """How many photos match, stopping at cap."""
        return min(len(self.search(size=cap, **filters)), cap)

    def random(self, size=20, **filters):
        """Up to size photos matching the filters, in random order."""
        import random
        items = self.search(size=max(size * 5, 200), **filters)
        random.shuffle(items)
        return items[:size]

    def preview(self, asset_id):
        """A screen-size image (about 1440 px): (bytes, mime)."""
        raise NotImplementedError

    def fullsize(self, asset_id):
        """The largest image the source has, for print: (bytes, mime)."""
        return self.preview(asset_id)

    def thumbnail(self, asset_id):
        """A small image (about 250 px) for pickers: (bytes, mime)."""
        return self.preview(asset_id)

    # -- albums ------------------------------------------------------------ #
    def albums(self):
        """Every album (see Album above), or [] without "albums"."""
        return []

    def album_assets(self, album_id):
        """The photos in an album."""
        return self.search(size=1000, albumIds=[album_id])

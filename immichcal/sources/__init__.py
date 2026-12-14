"""Photo sources: where Paper Folk reads people and photos from."""

from .base import (FEATURES, SEARCH_FILTERS, AuthError, NotSupported, Source, SourceError,
                   UnreachableError)

KINDS = ("immich", "photoprism")


def make_source(kind, url, key, insecure=False, timeout=60):
    """The source for the settings."""
    kind = kind or "immich"
    if kind == "immich":
        from ..client import Immich
        return Immich(url, key, insecure=insecure, timeout=timeout)
    if kind == "photoprism":
        from .photoprism import PhotoPrism
        return PhotoPrism(url, key, insecure=insecure, timeout=timeout)
    raise ValueError(f"Unknown photo source: {kind}")


__all__ = ["FEATURES", "KINDS", "SEARCH_FILTERS", "AuthError", "NotSupported", "Source",
           "SourceError", "UnreachableError", "make_source"]

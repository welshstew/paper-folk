"""Photo sources: where Paper Folk reads people and photos from."""

from .base import (FEATURES, SEARCH_FILTERS, AuthError, NotSupported, Source, SourceError,
                   UnreachableError)

KINDS = ("immich", "photoprism", "folder")


def make_source(kind, url, key, insecure=False, timeout=60, data_dir=None):
    """The source for the settings. url is the folder's path for "folder"; data_dir is
    where a source keeps its own files (the folder's index)."""
    kind = kind or "immich"
    if kind == "immich":
        from ..client import Immich
        return Immich(url, key, insecure=insecure, timeout=timeout)
    if kind == "photoprism":
        from .photoprism import PhotoPrism
        return PhotoPrism(url, key, insecure=insecure, timeout=timeout)
    if kind == "folder":
        from .folder import Folder
        if not data_dir:
            raise ValueError("The folder source needs a data_dir for its index")
        return Folder(url, data_dir, timeout=timeout)
    raise ValueError(f"Unknown photo source: {kind}")


__all__ = ["FEATURES", "KINDS", "SEARCH_FILTERS", "AuthError", "NotSupported", "Source",
           "SourceError", "UnreachableError", "make_source"]

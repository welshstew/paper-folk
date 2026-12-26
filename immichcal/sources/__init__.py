"""Photo sources: where Paper Folk reads people and photos from."""

from .base import (FEATURES, SEARCH_FILTERS, AuthError, NotSupported, Source, SourceError,
                   UnreachableError)

KINDS = ("immich", "photoprism", "folder", "librephotos", "uploads")


def make_source(kind, url, key, insecure=False, timeout=60, data_dir=None, user=None, quota_mb=None):
    """The source for the settings. url is the folder's path for "folder"; data_dir is
    where a source keeps its own files (the folder's index); user is LibrePhotos' user name.
    For "uploads", url is the uploads folder and quota_mb its storage limit."""
    kind = kind or "immich"
    if kind == "immich":
        from ..client import Immich
        return Immich(url, key, insecure=insecure, timeout=timeout)
    if kind == "photoprism":
        from .photoprism import PhotoPrism
        return PhotoPrism(url, key, insecure=insecure, timeout=timeout)
    if kind == "librephotos":
        from .librephotos import LibrePhotos
        return LibrePhotos(url, user, key, insecure=insecure, timeout=timeout)
    if kind == "folder":
        from .folder import Folder
        if not data_dir:
            raise ValueError("The folder source needs a data_dir for its index")
        return Folder(url, data_dir, timeout=timeout)
    if kind == "uploads":
        from .uploads import DEFAULT_QUOTA_MB, Uploads
        return Uploads(url, DEFAULT_QUOTA_MB if quota_mb is None else quota_mb)
    raise ValueError(f"Unknown photo source: {kind}")


__all__ = ["FEATURES", "KINDS", "SEARCH_FILTERS", "AuthError", "NotSupported", "Source",
           "SourceError", "UnreachableError", "make_source"]

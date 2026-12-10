"""What kind each file of a collection is.

What a file says of itself, its size, times, position, codec or footprint,
is read by the read ``collection.probe`` (``sandbox/reads/media.py``), in a
process of its own while isolation is on (``index_collection.described``).
"""

from __future__ import annotations

from utk_curio.sandbox.util.collections import AUDIO_EXTENSIONS, VIDEO_EXTENSIONS


def file_kind(resource_kind: str, relpath: str) -> str:
    """What one file of a collection is: ``image``, ``video``, ``frame``,
    ``audio``, ``raster``, or ``file`` for every file of a ``files``
    resource, whatever its extension says. The extensions' families are the
    ones every file a node derives is of (``collections.FAMILIES``)."""
    if resource_kind == "files":
        return "file"
    ext = relpath.rsplit(".", 1)[-1].lower() if "." in relpath else ""
    if resource_kind == "rasters":
        return "raster"
    if resource_kind == "frames":
        return "frame"
    if resource_kind == "audio":
        return "audio"
    if resource_kind == "videos" or ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    return "image"

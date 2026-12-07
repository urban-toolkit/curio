"""A dataset's extent: the WGS84 box its features or pixels cover.

What the Discovery Catalog's area field offers as "the extent of a dataset":
pick a geo dataset already in your Data Catalog, and its box becomes the area.
It is read from what the file already says about itself wherever it can be
(``sandbox/reads/extent.py``), by the read ``dataset.extent``
(``backend/app/reads.py``): in a process of the sandbox's own when isolation
is on. A dataset with no geometry has no extent, which is an answer, not an
error.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def dataset_extent(path: Path, fmt: str) -> list[float] | None:
    """``[west, south, east, north]`` in WGS84, or None when it has no extent."""
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.reads.extent import FORMATS, wgs84_box

    path = Path(path)
    if not path.is_file() or fmt not in FORMATS:
        return None
    try:
        box = reads.read("dataset.extent", [path], {"format": fmt})
    except Exception:  # noqa: BLE001 - an unreadable extent is "no extent", logged
        logger.warning("could not read the extent of %s", path.name, exc_info=True)
        return None
    return None if box is None else wgs84_box(box)

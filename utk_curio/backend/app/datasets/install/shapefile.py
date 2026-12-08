"""Shapefile -> GeoParquet, for every path that brings a shapefile into the
Data Catalog: a zip imported from the user's computer (``datasets/application/
mutations.py``), a zip the Discovery Catalog downloaded
(``discovery/application/archives.py``), and a shapefile staged from a storage
source (``discovery/application/storage_acquire.py``).

The ``.shp`` must have its ``.dbf`` and ``.shx`` beside it with the same name;
a ``.prj`` and ``.cpg`` are read when they are there.

The shapefile is read and converted by the read ``import.shapefile``
(``sandbox/reads/imports.py``, through ``backend/app/reads.py``): by the
sandbox, in a process of its own, when isolation is on, from a copy of it and
its siblings in the read inbox.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from utk_curio.backend.app import reads


def shapefile_to_parquet(shp: Path, dest: Path, *, account=reads.FOR_THE_REQUEST) -> int:
    """Convert a shapefile with its siblings to GeoParquet in EPSG:4326 at
    *dest*, and return how many features it holds, the read made for
    *account*, by default the request's (``reads.read``). A shapefile that
    cannot be read raises the read's refusal (``reads.ReadRefused``) in the
    reader's own words."""
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside

    folder, (copy,) = reads.in_the_inbox([[shp, *files_read_beside(shp)]])
    try:
        answer = reads.read("import.shapefile", [copy], into=dest, account=account)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return int(answer["features"])

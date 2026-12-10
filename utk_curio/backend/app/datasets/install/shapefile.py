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


class ShapefileError(Exception):
    """A shapefile that could not be read or converted, in the reader's own
    words, which each caller words for its page."""


def shapefile_to_parquet(shp: Path, dest: Path, *, account) -> int:
    """Convert a shapefile with its siblings to GeoParquet in EPSG:4326 at
    *dest*, and return how many features it holds, the read made for
    *account* (``reads.read``), which its caller names: a file a Discovery
    job adds serves no request. A shapefile that
    cannot be read, or whose read could not be made, raises
    :class:`ShapefileError` in the reader's own words: the ``except`` of its
    read here raises so each refusal but a 503, one of 500 or above among
    them, which a zipped shapefile's import in the Data Catalog answers 400
    in words that hold them (``archives.convert_shapefile``); a read refused
    503, one that cannot be made now, its read inbox folder or copies among
    them (``reads.in_the_inbox``), and a shapefile that runs out of memory
    as it is read or imported (``imports.shapefile_parquet``), is raised as
    it is, since it says nothing of the shapefile. A read the sandbox could
    not be asked for, or whose answer broke off or timed out on its way
    (``sandbox_client.SandboxTransportError``), raises that error with its
    status, in its words, which say nothing was imported when trying again
    can help (``reads.not_imported``). The read inbox folder goes once the
    read is done; one that cannot be removed stays, and the log names it
    (``reads.removal_logged``)."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside

    folder = None
    try:
        folder, (copy,) = reads.in_the_inbox([[shp, *files_read_beside(shp)]])
        answer = reads.read("import.shapefile", [copy], into=dest, account=account)
    except SandboxTransportError as broken:
        raise reads.not_imported(broken) from broken
    except (ReadRefused, ReadFailed) as exc:
        if isinstance(exc, ReadRefused) and exc.status == 503:
            raise
        raise ShapefileError(str(exc)) from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    return int(answer["features"])

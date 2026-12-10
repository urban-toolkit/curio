"""GeoPackage -> GeoParquet ingestion for the dataset importer.

A ``.gpkg`` is a SQLite container holding any number of layers, so it arrives in
the same shape as an OSM ``.pbf``: GDAL exposes each layer separately and each
carries its own geometry type. The importer therefore takes the same route as
``osm_pbf`` - one standalone GeoParquet dataset per layer, tied together by a
shared ``group_id`` - which keeps every reader, loader, preview and export path
working unchanged, because what lands on disk is the parquet they already know.

The alternative, storing the ``.gpkg`` verbatim as a new first-class format,
would need a ``gpkg`` branch in every one of those readers, and the generated
loader snippet has no way to name a layer, so there is nothing sensible it could
emit for a file holding three of them.

Two things genuinely differ from the OSM path:

* **CRS.** Every OSM layer is WGS84, so ``osm_pbf`` can declare a missing CRS
  and be right. A GeoPackage layer carries whatever it was authored in, so one
  that is not 4326 must be *reprojected*. Relabelling it instead would move the
  data to a different place on Earth, and nothing downstream could tell.
* **Non-spatial layers.** A GeoPackage may hold attribute-only tables. They are
  kept, as plain parquet, because silently dropping part of what the user
  imported is worse than carrying a table with no geometry.

Geospatial libraries are imported lazily and failures degrade to a user-facing
``GpkgError``, mirroring ``osm_pbf`` - the framework declares only non-geo deps.

The layers are read and converted by the read ``import.gpkg``
(``sandbox/reads/imports.py``, through ``backend/app/reads.py``): by the
sandbox, in a process of its own, when isolation is on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from utk_curio.backend.app import reads

#: Layer names come from inside the uploaded file, so they are attacker-supplied
#: and reach a filename. ``secure_filename`` has already run on the upload's own
#: name by this point, but never on these.
_UNSAFE_IN_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class GpkgLayer:
    """One GeoPackage layer serialized to parquet, ready to import."""

    name: str
    parquet_bytes: bytes
    feature_count: int
    #: False for an attribute-only table, so the caller can describe it honestly.
    has_geometry: bool


class GpkgError(Exception):
    """Raised when a GeoPackage cannot be read or converted to a dataset."""


def safe_layer_name(name: str) -> str:
    """A layer name reduced to something safe to put in a filename."""
    cleaned = _UNSAFE_IN_NAME.sub("_", name).strip("._-")
    return cleaned or "layer"


def _import_geo():
    """Lazily import the geo stack, raising a user-facing GpkgError if the
    server lacks the geospatial extras or the GDAL GPKG driver."""
    try:
        import geopandas as gpd  # noqa: WPS433 (lazy by design)
        import pandas as pd
        import pyogrio
    except Exception as exc:  # noqa: BLE001 - any import failure = extras absent
        raise GpkgError(
            "Importing GeoPackage files requires the geospatial extras "
            "(geopandas / pyogrio), which aren't available on this server."
        ) from exc

    try:
        drivers = pyogrio.list_drivers()
    except Exception:  # noqa: BLE001 - be permissive; only fail on a definite "no"
        drivers = {}
    if drivers and not drivers.get("GPKG"):
        raise GpkgError(
            "The GDAL GPKG driver isn't available on this server, so "
            "GeoPackage files can't be imported."
        )
    return gpd, pd, pyogrio


def convert_gpkg_layers(gpkg_bytes: bytes, *, account) -> tuple[list[GpkgLayer], list[str]]:
    """Convert GeoPackage bytes to one parquet per layer, with the names of
    the layers its read left out, which could not be read.

    Spatial layers become GeoParquet in EPSG:4326; attribute-only tables become
    plain parquet (``imports.gpkg_layers``). The read is made for *account*
    (``reads.read``), which its caller names: an import a Discovery job adds
    serves no request. Raises :class:`GpkgError` when
    the geo stack is unavailable, the file is not a readable GeoPackage, it
    holds nothing importable, or its read could not be made, in the words
    that say so: the ``except`` of its read here raises so each refusal but
    a 503, one of 500 or above among them, which the Data Catalog's import
    answers 400 in those words. A read refused 503, one that cannot be made
    now, its read inbox folder or the upload written there among them
    (``reads.converted_layers``), or a layer that meets an open that cannot
    be made now or runs out of memory (``imports.gpkg_layers``), is raised
    as it is. A read the sandbox could not be asked for, or whose answer
    broke off or timed out on its way
    (``sandbox_client.SandboxTransportError``), raises that error with its
    status, in its words, which say nothing was imported when trying again
    can help (``reads.not_imported``).
    """
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    _import_geo()
    try:
        converted, left_out = reads.converted_layers("import.gpkg", gpkg_bytes, "input.gpkg", account=account)
    except SandboxTransportError as broken:
        raise reads.not_imported(broken) from broken
    except (ReadRefused, ReadFailed, ValueError) as exc:
        if isinstance(exc, ReadRefused) and exc.status == 503:
            raise
        raise GpkgError(str(exc)) from exc
    return [
        GpkgLayer(name=name, parquet_bytes=data, feature_count=features, has_geometry=geometry)
        for name, data, features, geometry in converted
    ], left_out

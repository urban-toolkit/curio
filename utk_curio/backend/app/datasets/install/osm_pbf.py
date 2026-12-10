"""OSM PBF → GeoParquet ingestion for the dataset importer.

An OSM ``.pbf`` extract is inherently multi-layer: GDAL's OSM driver exposes
``points``, ``lines``, ``multilinestrings``, ``multipolygons`` and
``other_relations``. Each has a homogeneous geometry type, so we register one
standalone catalog dataset **per non-empty layer** - every layer becomes its own
GeoParquet (EPSG:4326), the same on-disk format computed/imported geo datasets
already use, so the existing loader, preview and export paths work unchanged.

Geospatial libraries are imported lazily and errors degrade gracefully
(``OsmPbfError``), mirroring the backend's existing optional-geo handling - the
framework itself declares only non-geo deps.

The layers are read and converted by the read ``import.osm_pbf``
(``sandbox/reads/imports.py``, through ``backend/app/reads.py``): by the
sandbox, in a process of its own, when isolation is on.
"""

from __future__ import annotations

from dataclasses import dataclass

from utk_curio.backend.app import reads


@dataclass(frozen=True)
class OsmLayer:
    """One non-empty OSM layer serialized to GeoParquet, ready to import."""

    name: str
    geoparquet_bytes: bytes
    feature_count: int


class OsmPbfError(Exception):
    """Raised when an OSM PBF cannot be read or converted to a dataset."""


def _import_geo():
    """Lazily import the geo stack, raising a user-facing OsmPbfError if the
    server lacks the geospatial extras or the GDAL OSM driver."""
    try:
        import geopandas as gpd  # noqa: WPS433 (lazy by design)
        import pandas as pd
        import pyogrio
    except Exception as exc:  # noqa: BLE001 - any import failure = extras absent
        raise OsmPbfError(
            "Importing OSM PBF files requires the geospatial extras "
            "(geopandas / pyogrio), which aren't available on this server."
        ) from exc

    try:
        drivers = pyogrio.list_drivers()
    except Exception:  # noqa: BLE001 - be permissive; only fail on a definite "no"
        drivers = {}
    if drivers and not drivers.get("OSM"):
        raise OsmPbfError(
            "The GDAL OSM driver isn't available on this server, so OSM PBF "
            "files can't be imported."
        )
    return gpd, pd, pyogrio


def convert_osm_pbf_layers(pbf_bytes: bytes, *, account) -> tuple[list[OsmLayer], list[str]]:
    """Convert OSM PBF bytes to one GeoParquet per non-empty layer.

    Returns a list of :class:`OsmLayer` (points / lines / multipolygons / …),
    each a homogeneous-geometry GeoParquet in EPSG:4326, and the names of
    the layers its read left out, which could not be read. The read is made
    for *account* (``reads.read``), which its caller names: an import a
    Discovery job adds serves no request.

    Raises :class:`OsmPbfError` when the geo stack/OSM driver is unavailable,
    the file is not a readable OSM PBF, the extract has no features in any
    layer (``imports.osm_pbf_layers``), or its read could not be made, in the
    words that say so: the ``except`` of its read here raises so each
    refusal but a 503, one of 500 or above among them, which the Data
    Catalog's import answers 400 in those words. A read refused 503, one
    that cannot be made now, its read inbox folder or the upload written
    there among them (``reads.converted_layers``), or a layer that meets an
    open that cannot be made now or runs out of memory
    (``imports.osm_pbf_layers``), is raised as it is. A read the sandbox
    could not be asked for, or whose answer broke off or timed out on its
    way (``sandbox_client.SandboxTransportError``), raises that error with
    its status, in its words, which say nothing was imported when trying
    again can help (``reads.not_imported``).
    """
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    _import_geo()
    try:
        converted, left_out = reads.converted_layers(
            "import.osm_pbf", pbf_bytes, "input.osm.pbf", account=account,
        )
    except SandboxTransportError as broken:
        raise reads.not_imported(broken) from broken
    except (ReadRefused, ReadFailed, ValueError) as exc:
        if isinstance(exc, ReadRefused) and exc.status == 503:
            raise
        raise OsmPbfError(str(exc)) from exc
    return [
        OsmLayer(name=name, geoparquet_bytes=data, feature_count=features)
        for name, data, features, _geometry in converted
    ], left_out

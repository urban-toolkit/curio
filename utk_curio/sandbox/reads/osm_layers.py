"""An OpenStreetMap layer as a Discovery add keeps it (``discovery.osm_layer``).

autk-db's ``loadOsm``, run in Node by the backend's
``discovery/providers/autark_osm.py``, writes one GeoJSON file per Autark
layer, one feature per OpenStreetMap way or relation, in autk-db's workspace
CRS (EPSG:3395). The read parses that file, moves each position to WGS84, as
GeoJSON requires, unless the service answered in longitude and latitude,
keeps each feature's geometry and properties as Autark built them, writes
its numeric tags as numbers (``osm_values.with_numbers``), and writes the
collection as JSON again.
"""

from __future__ import annotations

import json
from typing import Any

from utk_curio.common import json_text

#: Decimal places kept for a longitude or latitude: about a centimetre.
COORDINATE_PLACES = 7


def to_wgs84(collection: dict[str, Any]) -> dict[str, Any]:
    """*collection* with every position moved from autk-db's CRS to WGS84.

    Only positions change: each feature keeps its geometry type (a park cut at
    the area's edge may be a GeometryCollection) and its properties exactly.
    autk-db's own keys on the collection (``bbox`` in its CRS, ``__autk_layer``)
    are dropped, as they describe the workspace rather than the data, and so is
    each feature's ``id`` (``way/301``), which its ``osm_type`` and ``osm_id``
    already give.
    """
    from utk_curio.sandbox.reads import geo_open

    transform = geo_open.autark_workspace_to_wgs84()

    def move(coords):
        if not coords:
            return coords
        if isinstance(coords[0], (int, float)):
            lon, lat = transform(coords[0], coords[1])
            return [round(lon, COORDINATE_PLACES), round(lat, COORDINATE_PLACES), *coords[2:]]
        if isinstance(coords[0][0], (int, float)):
            lons, lats = transform([c[0] for c in coords], [c[1] for c in coords])
            return [
                [round(lon, COORDINATE_PLACES), round(lat, COORDINATE_PLACES), *c[2:]]
                for lon, lat, c in zip(lons, lats, coords)
            ]
        return [move(part) for part in coords]

    def geometry(geom):
        if not geom:
            return geom
        if geom.get("type") == "GeometryCollection":
            return {"type": "GeometryCollection", "geometries": [geometry(g) for g in geom.get("geometries") or []]}
        return {"type": geom["type"], "coordinates": move(geom.get("coordinates"))}

    features = []
    for feature in collection.get("features") or []:
        moved = {k: v for k, v in feature.items() if k not in ("bbox", "id")}
        moved["geometry"] = geometry(feature.get("geometry"))
        features.append(moved)
    return {"type": "FeatureCollection", "features": features}


def layer_geojson(path, *, in_wgs84: bool) -> bytes:
    """The GeoJSON a Discovery add keeps of the layer file at *path*, as
    UTF-8: its positions moved to WGS84 (:func:`to_wgs84`) unless
    *in_wgs84*, its numeric tags written as numbers
    (``osm_values.with_numbers``), written with no spaces and its text as
    it is. A sandbox whose isolation is on parses it in a read's own
    process only (``geo_open.require``)."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.reads.osm_values import with_numbers

    geo_open.require("json")
    with open(path, encoding="utf-8") as handle:
        collection = json_text.loads(handle.read())
    if not in_wgs84:
        collection = to_wgs84(collection)
    collection = with_numbers(collection)
    return json.dumps(collection, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

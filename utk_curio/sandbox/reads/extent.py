"""A dataset's extent: the WGS84 box its features or pixels cover, read from
what its file already says about itself wherever it can be
(``backend/app/datasets/application/extent.py`` asks for it):

- GeoParquet keeps a ``bbox`` in its ``geo`` metadata, so a Parquet dataset
  (an OSM layer, a combined table, a collection's index) is read without
  touching its rows;
- a GeoJSON, shapefile or GeoPackage is asked through GDAL, which knows its
  extent;
- a GeoTIFF's bounds come from its georeferencing.

A box in another CRS is transformed to WGS84. A dataset with no geometry has
no extent, which is an answer, not an error.
"""

from __future__ import annotations

import math
from pathlib import Path

from utk_curio.common import json_text

VECTOR_FORMATS = ("geojson", "shp", "gpkg")
PARQUET_FORMATS = ("parquet", "collection")
#: The formats a dataset has an extent in.
FORMATS = PARQUET_FORMATS + VECTOR_FORMATS + ("geotiff",)


def dataset_extent(path, fmt: str) -> list[float] | None:
    """``[west, south, east, north]`` in WGS84 of the dataset file at *path*,
    of the format *fmt*, or None when it has no extent."""
    path = Path(path)
    if fmt in PARQUET_FORMATS:
        found = _parquet_extent(path)
    elif fmt in VECTOR_FORMATS:
        found = _vector_extent(path)
    elif fmt == "geotiff":
        found = _raster_extent(path)
    else:
        return None
    if found is None:
        return None
    box, crs = found
    return _to_wgs84(box, crs)


def _parquet_extent(path: Path):
    import pyarrow.parquet as pq

    from utk_curio.sandbox.reads import geo_open

    metadata = pq.read_metadata(path).metadata or {}
    raw = metadata.get(b"geo")
    if not raw:
        return None
    geo = json_text.loads(raw)
    primary = geo.get("primary_column") or "geometry"
    column = (geo.get("columns") or {}).get(primary) or {}
    # GeoParquet: no ``crs`` means OGC:CRS84, longitude and latitude.
    crs = column.get("crs")
    bbox = column.get("bbox")
    if not bbox:
        frame = geo_open.geoframe(path, columns=[primary])
        if frame.empty:
            return None
        bbox = list(frame.total_bounds)
        crs = frame.crs.to_json_dict() if frame.crs is not None else crs
    if len(bbox) == 6:  # with z: minx, miny, minz, maxx, maxy, maxz
        bbox = [bbox[0], bbox[1], bbox[3], bbox[4]]
    return [float(v) for v in bbox[:4]], crs


def _vector_extent(path: Path):
    from utk_curio.sandbox.reads import geo_open

    info = geo_open.vector_info(path, force_total_bounds=True)
    bounds = info.get("total_bounds")
    if bounds is None or any(math.isnan(float(v)) for v in bounds):  # NaN: no features
        return None
    return [float(v) for v in bounds], info.get("crs")


def _raster_extent(path: Path):
    from utk_curio.sandbox.reads import geo_open

    with geo_open.raster(path) as src:
        if src.crs is None:
            return None
        b = src.bounds
        return [b.left, b.bottom, b.right, b.top], src.crs.to_wkt()


def _to_wgs84(box: list[float], crs) -> list[float] | None:
    from utk_curio.sandbox.reads import geo_open

    west, south, east, north = box
    if crs is not None:
        west, south, east, north = geo_open.crs_to_wgs84_box(crs, box)
    return wgs84_box([west, south, east, north])


def wgs84_box(box) -> list[float] | None:
    """*box*, ``[west, south, east, north]``, rounded to 6 places when it
    lies within longitude and latitude, else None."""
    if not isinstance(box, list) or len(box) != 4:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box):
        return None
    west, south, east, north = box
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        return None
    return [round(west, 6), round(south, 6), round(east, 6), round(north, 6)]

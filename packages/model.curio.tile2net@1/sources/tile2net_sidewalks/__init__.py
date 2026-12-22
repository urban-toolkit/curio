"""Prepare a sidewalk baseline from aerial imagery with Tile2Net, and screen it."""

from __future__ import annotations

import json
from hashlib import sha256
from importlib.metadata import version

from .city_discovery import screen_tiles
from .segmentation import segment
from .topology import MIN_EDGE_LENGTH_M, TOPOLOGY_COMMIT, build_geometry

__all__ = ["run_tile2net", "run_city_tile2net", "screen_tiles"]


def run_tile2net(orthophoto, model, output_file, *, max_windows=None):
    """Return Tile2Net masks, confidence, sidewalk and crossing polygons, pedestrian lines and run provenance from an RGB GeoTIFF or the map tiles ``curio_load_tiles`` gives.

    A window of map tiles is one tile of zoom 17. The tiles may lie apart:
    only the windows that hold a picture are read and counted, and
    ``coverage`` has a row for each tile.

    *max_windows* is the most 1,024-pixel windows of 4 by 4 zoom-19 tiles one
    run reads, 48 when None. Each network line has a ``segment_id``, each
    sidewalk polygon a ``sidewalk_id`` and each crossing polygon a
    ``crossing_id``, made from its shape, so a rerun on the same photo, with
    the same torch build and device, gives every feature the id it had and a
    Map Editor's edits find it again.
    """
    if max_windows is not None and (isinstance(max_windows, bool) or not isinstance(max_windows, int) or max_windows < 1):
        raise ValueError("max_windows is a whole number of windows, 1 or more.")
    return _assemble(segment(orthophoto, model, output_file, max_windows=max_windows))


def run_city_tile2net(orthophoto, model, output_file, *, checkpoints=None):
    """Run Tile2Net over a city's photo, an RGB GeoTIFF or the map tiles ``curio_load_tiles`` gives, in batches of 48 windows, up to 16 of them, or restore the baseline prepared for that photo.

    A baseline prepared ahead for this photo and these weights, a folder named
    by the photo's digest under ``prepared/`` beside the weights' folder, with
    the receipt of its files, is read in place of a run. *checkpoints*, a
    folder, keeps each window's classes, checked by digest, so a run that
    stops starts again where it left off.
    """
    from pathlib import Path
    from .city_cache import restore

    path = Path(getattr(model, "path", model))
    if checkpoints is None:
        prepared = path.parent / "prepared"
        if prepared.is_dir():
            return restore(prepared, orthophoto, path, output_file)
    else:
        checkpoints = Path(checkpoints)
        checkpoints.mkdir(parents=True, exist_ok=True)
    return _assemble(segment(orthophoto, model, output_file, city=True, checkpoints=checkpoints))


def _shape_ids(frame, prefix):
    """An id for each row from its shape, rounded to 1e-7 degrees (about a
    centimetre), and its ``f_type``: the same line or polygon has the same id
    in every run. A shape that repeats takes ``-2``, ``-3`` and on."""
    import numpy as np
    import shapely

    ids, seen = [], {}
    for shape, kind in zip(frame.geometry.to_crs(4326), frame["f_type"]):
        rounded = shapely.transform(shape, lambda xy: np.round(xy, 7))
        key = prefix + sha256(shapely.to_wkb(rounded) + str(kind).encode()).hexdigest()[:12]
        seen[key] = seen.get(key, 0) + 1
        ids.append(key if seen[key] == 1 else f"{key}-{seen[key]}")
    return ids


def _with_ids(geometry):
    """The layers a person may fix in a Map Editor, each feature with an id of
    its own: the network one line a row, each with its ``segment_id``, and
    each polygon with its ``sidewalk_id`` or ``crossing_id``."""
    import pandas as pd
    from pyproj import Geod

    network = geometry["pedestrian_network"]
    if (network.geom_type != "LineString").any():
        geod = Geod(ellps="WGS84")
        network = network.explode(index_parts=False, ignore_index=True)
        network["length_m"] = pd.Series(
            (geod.geometry_length(line) for line in network.geometry), index=network.index, dtype=float,
        )
        network = network.loc[network["length_m"] >= MIN_EDGE_LENGTH_M].reset_index(drop=True)
    network = network.copy()
    network.insert(0, "segment_id", _shape_ids(network, "seg-"))
    sidewalks = geometry["sidewalk_polygons"].copy()
    sidewalks.insert(0, "sidewalk_id", _shape_ids(sidewalks, "sw-"))
    crossings = geometry["crossing_polygons"].copy()
    crossings.insert(0, "crossing_id", _shape_ids(crossings, "cw-"))
    return {"sidewalk_polygons": sidewalks, "crossing_polygons": crossings, "pedestrian_network": network}


def _assemble(result):
    import pandas as pd
    import rasterio
    import shapely

    from .segmentation import recipe_digest

    with rasterio.open(result.classes_path) as classes:
        geometry = _with_ids(build_geometry(
            classes, classes.transform, classes.crs, skipped_contexts=result.skipped_contexts,
        ))

    # Match Autark's default workspace grid before loading the display layer.
    # The original network keeps its coordinates for analysis and export.
    display_network = geometry["pedestrian_network"].drop(columns="length_m").to_crs("EPSG:3395")
    display_network = display_network.set_geometry(display_network.geometry.set_precision(0.01))
    display_network = display_network.explode(index_parts=False, ignore_index=True)
    drawable = display_network.geometry.is_valid & (display_network.geometry.length >= 0.01)

    recipe = dict(result.provenance)
    recipe["segmentation_id"] = recipe.pop("run_id")
    recipe["runtime"] = {
        name: version(name)
        for name in ("torch", "rasterio", "geopandas", "numpy", "pandas", "shapely", "scipy", "centerline", "pyproj")
    }
    recipe["runtime"]["geos"] = shapely.geos_version_string
    recipe["runtime"]["gdal"] = rasterio.__gdal_version__
    recipe["topology"] = {
        "tile2net_commit": TOPOLOGY_COMMIT,
        "recipe": "Tile.map_features, Grid.save_ntw_polygons, PedNet.convert_whole_poly2line",
        "min_edge_length_m": MIN_EDGE_LENGTH_M,
    }
    recipe_json = json.dumps(recipe, sort_keys=True, allow_nan=False)
    provenance = pd.DataFrame([{
        "run_id": recipe_digest(recipe),
        "recipe": recipe_json,
    }])

    return {
        "coverage": result.tiles,
        **geometry,
        "pedestrian_network_map": display_network.loc[drawable].reset_index(drop=True),
        "classes": rasterio.open(result.classes_path),
        "confidence": rasterio.open(result.confidence_path),
        "provenance": provenance,
    }

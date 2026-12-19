"""Prepare a sidewalk baseline from aerial imagery with Tile2Net."""

from __future__ import annotations

import json
from hashlib import sha256
from importlib.metadata import version

from .segmentation import segment
from .topology import MIN_EDGE_LENGTH_M, TOPOLOGY_COMMIT, build_geometry

__all__ = ["run_tile2net", "run_city_tile2net"]


def run_tile2net(orthophoto, model, output_file):
    """Return Tile2Net masks, confidence, sidewalk and crossing polygons, pedestrian lines and run provenance from an RGB GeoTIFF."""
    return _assemble(segment(orthophoto, model, output_file))


def run_city_tile2net(orthophoto, model, output_file, *, checkpoints=None):
    """Process a city in batches, or restore its verified local baseline from the installed model package.

    Only the local preparation script sets a private directory for resumable checkpoints.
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


def _assemble(result):
    import pandas as pd
    import rasterio
    import shapely

    with rasterio.open(result.classes_path) as classes:
        geometry = build_geometry(
            classes, classes.transform, classes.crs, skipped_contexts=result.skipped_contexts,
        )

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
        for name in ("onnxruntime", "rasterio", "geopandas", "numpy", "pandas", "shapely", "scipy", "centerline", "pyproj")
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
        "run_id": sha256(recipe_json.encode()).hexdigest(),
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

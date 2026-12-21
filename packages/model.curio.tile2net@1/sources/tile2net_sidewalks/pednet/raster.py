"""Array-only Tile.map_features and Grid.save_ntw_polygons. See SOURCE.json."""

from math import atan, degrees, pi, sinh

import geopandas as gpd
import pandas as pd
import shapely
from rasterio.features import shapes
from rasterio.transform import from_bounds
from shapely.affinity import affine_transform
from shapely.geometry import shape

from .geodata import buffer_union_erode
from .geometry import fill_holes, replace_convexhull

__all__ = []


def map_features(classes, x, y, zoom, tile_step):
    """Vectorize a stitched class mask with Tile2Net's geographic tile affine."""
    top, left = _num2deg(x, y, zoom)
    bottom, right = _num2deg(x + tile_step, y + tile_step, zoom)
    transform = from_bounds(left, bottom, right, top, classes.shape[1], classes.shape[0])
    affine = [transform.a, transform.b, transform.d, transform.e, transform.xoff, transform.yoff]
    layers = []
    # Tile.map_features reads a colorized prediction's blue, red and green
    # channels, which represent train IDs 0, 2 and 1, respectively.
    for class_id, name, max_hole_area in ((0, "sidewalk", 25), (2, "crosswalk", 15), (1, "road", 30)):
        mapped = _mask2poly(classes == class_id, affine, name, max_hole_area)
        if not mapped.empty:
            layers.append(mapped)
    if not layers:
        return empty_polygons()
    return pd.concat(layers, ignore_index=True)


def save_ntw_polygons(polygons):
    """Apply Grid.save_ntw_polygons' regional cleanup and return its in-memory layer."""
    if polygons.empty:
        return empty_polygons()
    polygons = polygons.reset_index(drop=True).to_crs(3857)
    polygons.geometry = polygons.simplify(0.6)
    unioned = _buff_dfs(polygons)
    if unioned.empty:
        return empty_polygons()
    unioned.geometry = unioned.geometry.simplify(0.9)
    unioned = unioned[unioned.geometry.notna()].copy()
    unioned.geometry = unioned.apply(fill_holes, args=(25,), axis=1)
    simplified = replace_convexhull(unioned)
    return simplified.loc[simplified.geometry.notna(), ["geometry", "f_type"]].to_crs(4326)


def empty_polygons():
    return gpd.GeoDataFrame({"f_type": pd.Series(dtype="str")}, geometry=[], crs=4326)


def _num2deg(xtile, ytile, zoom):
    n = 2.0 ** zoom
    lon = xtile / n * 360.0 - 180.0
    lat = degrees(atan(sinh(pi * (1 - 2 * ytile / n))))
    return lat, lon


def _mask2poly(mask, affine, name, max_hole_area):
    # Tile.mask_to_poly_geojson uses identity here, so the area threshold is
    # 20 square pixels, and simplification is 0.8 pixels before georeferencing.
    geometry = []
    for polygon, _ in shapes(mask.astype("uint8") * 255, mask=mask):
        polygon = shape(polygon).buffer(0.0)
        if polygon.area >= 20:
            valid = shape(shapely.make_valid(polygon)).buffer(0.0)
            geometry.append(affine_transform(valid.simplify(0.8), affine))
    if not geometry:
        return empty_polygons()
    region = gpd.GeoDataFrame(geometry=geometry, crs=4326)
    region["f_type"] = name
    region = region[region.geometry.notna() & region.geometry.is_valid].to_crs(3857)
    region = region.explode().reset_index(drop=True)
    if region.empty:
        return empty_polygons()
    region.geometry = region.apply(fill_holes, args=(max_hole_area,), axis=1)
    return replace_convexhull(region).to_crs(4326)


def _buff_dfs(polygons):
    """Tile2Net's class-specific dissolve and erosion, in its original order."""
    polygons.geometry = polygons.simplify(0.2)
    results = []
    for name, buffer, erosion in (("crosswalk", 0.3, -0.25), ("sidewalk", 0.3, -0.3), ("road", 0.4, -0.4)):
        features = polygons[polygons.f_type == name].copy()
        if not features.empty:
            cleaned = buffer_union_erode(features, buffer, erosion, 0.2, 0.3, 0.3)
            cleaned["f_type"] = name
            results.append(cleaned)
    if not results:
        return empty_polygons().to_crs(3857)
    return pd.concat(results)

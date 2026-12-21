"""Build the native Tile2Net polygon layers and pedestrian lines."""

from math import isclose

from .segmentation import CONTEXT_PIXELS, GRID_CRS, PIXEL_SPAN, STITCH_STEP, TILE_SPAN, WORLD_HALF_WIDTH, ZOOM

#: No function, so a node's header lists none of this module's: only
#: TOPOLOGY_COMMIT, which the run's recipe and city_cache read.
__all__ = ["TOPOLOGY_COMMIT"]

TOPOLOGY_COMMIT = "beeda45ce2b9697e46c63b510dc5306d0ad0f662"
MIN_EDGE_LENGTH_M = 1e-6


def build_geometry(classes, transform, crs, *, skipped_contexts=()):
    """Run Tile2Net topology on the staged class raster, with WGS84 outputs.

    The north-up EPSG:3857 raster has one model mask per stitched z19 context,
    including the final grid padding. Values outside the imagery are nodata.
    The optional skipped contexts are zero-based top-left pixel offsets (x, y).
    """
    import pandas as pd
    from pyproj import Geod
    from rasterio.crs import CRS
    from rasterio.windows import Window

    from .pednet.network import PedNet
    from .pednet.raster import empty_polygons, map_features, save_ntw_polygons

    if len(classes.shape) != 2 or any(size <= 0 or size % CONTEXT_PIXELS for size in classes.shape):
        raise ValueError("Tile2Net geometry requires a nonempty class raster of whole stitched contexts.")
    if crs is None or CRS.from_user_input(crs) != CRS.from_string(GRID_CRS):
        raise ValueError("Tile2Net geometry requires the EPSG:3857 inference grid.")
    if transform.b or transform.d or not (isclose(transform.a, PIXEL_SPAN) and isclose(transform.e, -PIXEL_SPAN)):
        raise ValueError("Tile2Net geometry requires the north-up z19 inference grid.")

    x = (transform.c + WORLD_HALF_WIDTH) / TILE_SPAN
    y = (WORLD_HALF_WIDTH - transform.f) / TILE_SPAN
    x0, y0 = round(x), round(y)
    if not (isclose(x, x0, rel_tol=0, abs_tol=1e-7) and isclose(y, y0, rel_tol=0, abs_tol=1e-7)):
        raise ValueError("Tile2Net geometry requires a tile-aligned inference grid.")

    layers = []
    skipped = frozenset(skipped_contexts)
    height, width = classes.shape
    # Tile2Net Grid tiles are stored in column-major order.
    for col, pixel_x in enumerate(range(0, width, CONTEXT_PIXELS)):
        for row, pixel_y in enumerate(range(0, height, CONTEXT_PIXELS)):
            if (pixel_x, pixel_y) in skipped:
                continue
            if hasattr(classes, "read"):
                context = classes.read(1, window=Window(pixel_x, pixel_y, CONTEXT_PIXELS, CONTEXT_PIXELS))
            else:
                context = classes[pixel_y:pixel_y + CONTEXT_PIXELS, pixel_x:pixel_x + CONTEXT_PIXELS]
            polygons = map_features(context, x0 + col * STITCH_STEP, y0 + row * STITCH_STEP, ZOOM, STITCH_STEP)
            if not polygons.empty:
                layers.append(polygons)

    accumulated = pd.concat(layers, ignore_index=True) if layers else empty_polygons()
    polygons = save_ntw_polygons(accumulated)
    lines = PedNet(polygons).convert_whole_poly2line()
    geod = Geod(ellps="WGS84")
    lines["length_m"] = pd.Series(
        (geod.geometry_length(line) for line in lines.geometry), index=lines.index, dtype=float,
    )
    # Round trips through geographic coordinates can leave coincident endpoints
    # a few floating point units apart. Omit those zero-length network edges.
    lines = lines.loc[lines["length_m"] >= MIN_EDGE_LENGTH_M].reset_index(drop=True)
    return {
        "sidewalk_polygons": polygons[polygons.f_type == "sidewalk"].reset_index(drop=True),
        "crossing_polygons": polygons[polygons.f_type == "crosswalk"].reset_index(drop=True),
        "pedestrian_network": lines,
    }

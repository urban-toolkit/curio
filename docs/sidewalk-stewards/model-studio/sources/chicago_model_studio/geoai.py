"""GeoAI building inference and the common z19 raster window for both models."""

from math import ceil, floor, isfinite, pi
from pathlib import Path
import re

import geopandas as gpd
import numpy as np

from rasterio.enums import ColorInterp, Resampling
from rasterio.features import shapes
from rasterio.transform import array_bounds, from_origin
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window
from shapely import make_valid
from shapely.geometry import shape

__all__ = ["predict_buildings"]

MODEL_LABEL = "GeoAI building footprints"
BUILDING_LAYER = "building_footprint_proposals"
CHIP_PIXELS = 512
ZOOM = 19
GRID_CRS = "EPSG:3857"
WORLD_HALF_WIDTH = 6378137 * pi
TILE_SPAN = 2 * WORLD_HALF_WIDTH / (2**ZOOM)
PILOT_TILES = {}


def _read_chip(raster, transform):
    if getattr(raster, "crs", None) is None or raster.transform.is_degenerate:
        raise ValueError("Connect the georeferenced aerial GeoTIFF.")
    colors = raster.colorinterp
    rgb = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
    if all(channel in colors for channel in rgb):
        bands = tuple(colors.index(channel) + 1 for channel in rgb)
    elif raster.count == 3 and all(
        c in (ColorInterp.gray, ColorInterp.undefined) for c in colors
    ):
        bands = (1, 2, 3)
    else:
        raise ValueError(
            "Connect imagery with identifiable red, green, and blue bands."
        )
    if any(raster.dtypes[index - 1] != "uint8" for index in bands):
        raise ValueError("The proposal models need 8-bit RGB imagery.")

    bounds = transform_bounds(
        GRID_CRS, raster.crs, *array_bounds(CHIP_PIXELS, CHIP_PIXELS, transform)
    )
    west, south, east, north = bounds
    inverse = ~raster.transform
    columns, rows = zip(
        *(inverse * (x, y) for x in (west, east) for y in (south, north))
    )
    left = max(0, floor(min(columns)) - 2)
    top = max(0, floor(min(rows)) - 2)
    right = min(raster.width, ceil(max(columns)) + 2)
    bottom = min(raster.height, ceil(max(rows)) + 2)
    if right <= left or bottom <= top:
        raise ValueError("The connected image does not cover the chosen pilot window.")
    if (right - left) * (bottom - top) > 4_194_304:
        raise ValueError("The source window is too large. Use the aerial GeoTIFF.")
    window = Window(left, top, right - left, bottom - top)
    source_rgb = raster.read(bands, window=window, masked=True)
    valid = (raster.dataset_mask(window=window) > 0) & ~np.ma.getmaskarray(
        source_rgb
    ).any(axis=0)
    alpha = (valid.astype(np.uint8) * 255)[None]
    pixels = np.zeros((4, CHIP_PIXELS, CHIP_PIXELS), dtype=np.uint8)
    reproject(
        np.concatenate((source_rgb.data, alpha)),
        pixels,
        src_transform=raster.window_transform(window),
        src_crs=raster.crs,
        src_alpha=4,
        dst_transform=transform,
        dst_crs=GRID_CRS,
        dst_alpha=4,
        resampling=Resampling.bilinear,
    )
    if not pixels[3].any():
        raise ValueError("The selected window has no valid aerial pixels.")
    return pixels[:3][None].astype(np.float32) / 255, pixels[3] > 0


def _polygon_parts(geometry):
    if geometry.geom_type == "Polygon" and not geometry.is_empty:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from _polygon_parts(part)


def _pilot_grid(pilot_window):
    if isinstance(pilot_window, str) and pilot_window in PILOT_TILES:
        x, y = PILOT_TILES[pilot_window]
    elif isinstance(pilot_window, str) and re.fullmatch(
        r"[0-9]{1,6}_[0-9]{1,6}", pilot_window
    ):
        x, y = (int(value) for value in pilot_window.split("_"))
        if max(x, y) >= 2**ZOOM:
            raise ValueError("Choose a valid tile on Autark.")
    else:
        raise ValueError("Choose a tile on Autark.")
    return from_origin(
        -WORLD_HALF_WIDTH + (x - 0.5) * TILE_SPAN,
        WORLD_HALF_WIDTH - (y - 0.5) * TILE_SPAN,
        TILE_SPAN / 256,
        TILE_SPAN / 256,
    )


def _open_model(model, options):
    import onnxruntime as ort

    path = getattr(model, "path", None)
    if path is None:
        # Curio 0.17.70 exposes the local model folder and manifest entry.
        path = Path(model.folder) / model.manifest["entry"]
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def predict_buildings(raster, model, *, model_name, pilot_window, minimum_score):
    """Return georeferenced building proposals for one z19 tile and its context."""
    if model_name != MODEL_LABEL:
        raise ValueError("Select GeoAI building footprints.")
    if not isfinite(minimum_score) or not 0.05 <= minimum_score <= 1:
        raise ValueError("Choose a model score between 0.05 and 1.")
    transform = _pilot_grid(pilot_window)
    image, valid = _read_chip(raster, transform)
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    # The verified export reports internal Loop shape warnings as instances accumulate.
    options.log_severity_level = 3
    session = _open_model(model, options)
    boxes, labels, scores, masks = session.run(None, {"image": image})
    count = len(scores)
    if (
        boxes.shape != (count, 4)
        or labels.shape != (count,)
        or masks.shape != (count, 1, CHIP_PIXELS, CHIP_PIXELS)
    ):
        raise ValueError(
            "The installed model did not return the GeoAI building instance contract."
        )

    proposals = []
    for instance, (label, score, mask) in enumerate(
        zip(labels, scores, masks), start=1
    ):
        if label != 1 or not np.isfinite(score) or score < minimum_score:
            continue
        footprint = (mask[0] >= 0.5) & valid
        if footprint.sum() < 12:
            continue
        polygons = (
            polygon
            for outline, _ in shapes(
                footprint.astype(np.uint8), mask=footprint, transform=transform
            )
            for polygon in _polygon_parts(make_valid(shape(outline)))
        )
        polygon = max(polygons, key=lambda part: part.area, default=None)
        if polygon is not None:
            proposals.append(
                {
                    "proposal_id": f"{pilot_window}-geoai-{instance}",
                    "model": "GeoAI pretrained USA RGB Mask R-CNN",
                    "pilot_window": pilot_window,
                    "score": float(score),
                    "review_status": "unreviewed",
                    "geometry": polygon,
                }
            )

    columns = [
        "proposal_id",
        "model",
        "pilot_window",
        "score",
        "review_status",
        "geometry",
    ]
    result = gpd.GeoDataFrame(
        proposals, columns=columns, geometry="geometry", crs=GRID_CRS
    )
    print(f"{pilot_window} · {len(result)} unreviewed building footprint proposals")
    return result.to_crs("EPSG:4326")

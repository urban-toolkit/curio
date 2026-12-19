"""Run the pinned Tile2Net segmentation export on georeferenced RGB imagery."""

from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
from itertools import batched, product
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
from pyproj import Geod, Transformer
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.errors import RasterioError
from rasterio.transform import from_origin
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, bounds as window_bounds
from shapely.geometry import box

__all__ = []

TILE2NET_COMMIT = "c737a4e8c8b907ee3c80739673c67140ce95483d"
MODEL_SHA256 = "b7e5763174bc3b96b252d62ec460bae5914d2db23e892dc48e705e294f2c809a"
MODEL_BYTES = 289081352
CLASSES = ("sidewalk", "road", "crosswalk", "background")
CLASS_NODATA = 255
CONFIDENCE_NODATA = 0
ZOOM = 19
TILE_PIXELS = 256
STITCH_STEP = 4
CONTEXT_PIXELS = TILE_PIXELS * STITCH_STEP
GRID_CRS = "EPSG:3857"
WORLD_HALF_WIDTH = math.pi * 6378137.0
TILE_SPAN = 2 * WORLD_HALF_WIDTH / 2**ZOOM
PIXEL_SPAN = TILE_SPAN / TILE_PIXELS
MAX_CONTEXTS = 48
MAX_CITY_BATCHES = 16
MAX_SOURCE_WINDOW_PIXELS = 16_000_000
MAX_BLACK_FRACTION = 0.25


@dataclass(frozen=True)
class _Segmentation:
    classes_path: str
    confidence_path: str
    tiles: gpd.GeoDataFrame
    provenance: dict
    skipped_contexts: tuple[tuple[int, int], ...]


def _verified_model(model_path):
    path = Path(model_path)
    if not path.is_file() or path.stat().st_size != MODEL_BYTES:
        raise ValueError("Install the pinned Tile2Net ONNX model before running this node.")
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("The installed Tile2Net ONNX model does not match the pinned checksum.")
    return path


def _cpu_session(model_path):
    import onnxruntime as ort

    path = _verified_model(model_path)
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    expected_input = [("rgb", [1, 3, CONTEXT_PIXELS, CONTEXT_PIXELS], "tensor(float)")]
    expected_output = [("logits", [1, len(CLASSES), CONTEXT_PIXELS, CONTEXT_PIXELS], "tensor(float)")]
    if ([(item.name, item.shape, item.type) for item in session.get_inputs()] != expected_input
            or [(item.name, item.shape, item.type) for item in session.get_outputs()] != expected_output):
        raise ValueError("The installed Tile2Net ONNX model has an unexpected input or output shape.")
    return session


def _rgb_bands(src):
    if getattr(src, "crs", None) is None:
        raise ValueError("Load a georeferenced RGB GeoTIFF with a defined CRS.")
    if (src.transform.is_identity or not np.isfinite(tuple(src.transform)[:6]).all()
            or src.transform.is_degenerate):
        raise ValueError("The orthophoto needs a valid georeferencing transform.")
    colors = tuple(src.colorinterp)
    rgb = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
    if all(channel in colors for channel in rgb):
        bands = tuple(colors.index(channel) + 1 for channel in rgb)
    elif src.count == 3 and all(channel in (ColorInterp.gray, ColorInterp.undefined) for channel in colors):
        bands = (1, 2, 3)
    else:
        raise ValueError("Load an RGB GeoTIFF with identifiable red, green and blue bands.")
    if any(src.dtypes[index - 1] != "uint8" for index in bands):
        raise ValueError("Load an 8-bit RGB GeoTIFF for the pinned Tile2Net model.")
    return bands


def _tile_plan(src, *, city=False):
    try:
        west, south, east, north = transform_bounds(src.crs, GRID_CRS, *src.bounds, densify_pts=21)
    except RasterioError as error:
        raise ValueError("The orthophoto CRS could not be projected to the Tile2Net grid.") from error
    if (not np.isfinite((west, south, east, north)).all()
            or west >= east or south >= north
            or min(west, south) < -WORLD_HALF_WIDTH - PIXEL_SPAN
            or max(east, north) > WORLD_HALF_WIDTH + PIXEL_SPAN):
        raise ValueError("The mapped area must lie within one continuous Web Mercator extent.")

    def snap(value):
        nearest = round(value)
        return nearest if abs(value - nearest) < 1e-9 else value

    x0 = max(0, math.floor(snap((west + WORLD_HALF_WIDTH) / TILE_SPAN)))
    y0 = max(0, math.floor(snap((WORLD_HALF_WIDTH - north) / TILE_SPAN)))
    x1 = min(2**ZOOM, math.ceil(snap((east + WORLD_HALF_WIDTH) / TILE_SPAN)))
    y1 = min(2**ZOOM, math.ceil(snap((WORLD_HALF_WIDTH - south) / TILE_SPAN)))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("The selected area contains no Tile2Net tiles.")
    contexts = math.ceil((x1 - x0) / STITCH_STEP) * math.ceil((y1 - y0) / STITCH_STEP)
    if city and contexts > MAX_CITY_BATCHES * MAX_CONTEXTS:
        raise ValueError(f"The city workflow supports up to {MAX_CITY_BATCHES} batches of {MAX_CONTEXTS} windows.")
    if not city and contexts > MAX_CONTEXTS:
        raise ValueError(f"The selected area needs {contexts:,} Tile2Net inference windows. "
                         f"Load an orthophoto covering up to {MAX_CONTEXTS} windows for this run.")
    return x0, y0, x1, y1


def _source_window(src, target_bounds):
    west, south, east, north = transform_bounds(GRID_CRS, src.crs, *target_bounds, densify_pts=21)
    if not np.isfinite((west, south, east, north)).all():
        raise ValueError("A Tile2Net window could not be projected to the orthophoto CRS.")
    inverse = ~src.transform
    pixels = [inverse * (x, y) for x in (west, east) for y in (south, north)]
    columns, rows = zip(*pixels)
    # Retain neighboring samples for bilinear resampling at window boundaries.
    left = max(0, math.floor(min(columns)) - 2)
    top = max(0, math.floor(min(rows)) - 2)
    right = min(src.width, math.ceil(max(columns)) + 2)
    bottom = min(src.height, math.ceil(max(rows)) + 2)
    if right <= left or bottom <= top:
        return None
    if (right - left) * (bottom - top) > MAX_SOURCE_WINDOW_PIXELS:
        raise ValueError("The orthophoto window is too large to resample for a single tile. "
                         "Supply a smaller or appropriately resampled orthophoto.")
    return Window(left, top, right - left, bottom - top)


def _read_tile(src, bands, transform):
    target = Window(0, 0, TILE_PIXELS, TILE_PIXELS)
    source = _source_window(src, window_bounds(target, transform))
    pixels = np.zeros((4, TILE_PIXELS, TILE_PIXELS), dtype=np.uint8)
    if source is not None:
        rgb = src.read(bands, window=source)
        alpha = src.dataset_mask(window=source)
        reproject(
            np.concatenate((rgb, alpha[None])),
            pixels,
            src_transform=src.window_transform(source),
            src_crs=src.crs,
            src_alpha=4,
            dst_transform=transform,
            dst_crs=GRID_CRS,
            dst_alpha=4,
            resampling=Resampling.bilinear,
        )
    return pixels[:3], pixels[3] > 0


def _predict(session, rgb, valid):
    inputs = rgb[None].astype(np.float32) / 255
    logits, = session.run(["logits"], {"rgb": inputs})
    scores = logits[0]
    if not np.isfinite(scores).all():
        raise ValueError("Tile2Net returned non-finite segmentation scores.")
    maximum = scores.max(axis=0)
    classes = scores.argmax(axis=0).astype(np.uint8)
    confidence = (255 / np.exp(scores - maximum).sum(axis=0)).astype(np.uint8)
    classes[~valid] = CLASS_NODATA
    confidence[~valid] = CONFIDENCE_NODATA
    return classes, confidence


def _read_context(src, bands, transform, columns, rows):
    """Stitch a native 4 × 4 chip with black padding on the east and south."""
    rgb = np.zeros((3, CONTEXT_PIXELS, CONTEXT_PIXELS), dtype=np.uint8)
    valid = np.zeros((CONTEXT_PIXELS, CONTEXT_PIXELS), dtype=bool)
    for column in range(columns):
        for row in range(rows):
            left, top = column * TILE_PIXELS, row * TILE_PIXELS
            tile_transform = rasterio.Affine.translation(left, top)
            tile_rgb, tile_valid = _read_tile(src, bands, transform * tile_transform)
            tile_rgb[:, ~tile_valid] = 0
            rgb[:, top:top + TILE_PIXELS, left:left + TILE_PIXELS] = tile_rgb
            valid[top:top + TILE_PIXELS, left:left + TILE_PIXELS] = tile_valid
    return rgb, valid


def _source_ground_resolution(src):
    x, y = src.width / 2, src.height / 2
    to_wgs84 = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
    lon, lat = to_wgs84.transform(*(src.transform * (x, y)))
    geod = Geod(ellps="WGS84")
    sizes = [geod.inv(lon, lat, *to_wgs84.transform(*(src.transform * point)))[2]
             for point in ((x + 1, y), (x, y + 1))]
    return [float(size) for size in sizes] if np.isfinite(sizes).all() else None


def _source_provenance(src, bands):
    tags = src.tags()
    metadata = {
        "crs": src.crs.to_string(),
        "transform": list(tuple(src.transform)[:6]),
        "width": src.width,
        "height": src.height,
        "bounds": list(src.bounds),
        "rgb_bands": list(bands),
        "resolution_m_at_center": _source_ground_resolution(src),
        "acquisition_date": tags.get("ACQUISITION_DATE") or tags.get("DATE_ACQUIRED"),
        "source": tags.get("SOURCE") or tags.get("IMAGERY_SOURCE"),
    }
    digest = sha256(json.dumps(metadata, sort_keys=True).encode())
    for row in range(0, src.height, 512):
        for col in range(0, src.width, 512):
            window = Window(col, row, min(512, src.width - col), min(512, src.height - row))
            digest.update(src.read(bands, window=window).tobytes())
            digest.update(src.dataset_mask(window=window).tobytes())
    metadata["sha256"] = digest.hexdigest()
    metadata["hash_recipe"] = "RGB values, dataset mask and source metadata in 512-pixel row-major windows"
    return metadata


def segment(orthophoto, model_path, output_file, *, city=False, checkpoints=None):
    """Write stitched Tile2Net class and confidence rasters and return their tile index.

    Accepts an open 8-bit RGB GeoTIFF from Curio's Data Loading node and the
    pinned ONNX model supplied by Curio's Model Catalog or as a local file.
    Requests output paths through the provided Curio output-file function.
    """
    bands = _rgb_bands(orthophoto)
    x0, y0, x1, y1 = _tile_plan(orthophoto, city=city)
    padded_x1 = x0 + math.ceil((x1 - x0) / STITCH_STEP) * STITCH_STEP
    padded_y1 = y0 + math.ceil((y1 - y0) / STITCH_STEP) * STITCH_STEP
    transform = from_origin(
        x0 * TILE_SPAN - WORLD_HALF_WIDTH, WORLD_HALF_WIDTH - y0 * TILE_SPAN,
        PIXEL_SPAN, PIXEL_SPAN,
    )
    profile = {
        "driver": "GTiff", "count": 1, "dtype": "uint8", "crs": GRID_CRS,
        "transform": transform, "width": (padded_x1 - x0) * TILE_PIXELS,
        "height": (padded_y1 - y0) * TILE_PIXELS,
        "tiled": True, "blockxsize": TILE_PIXELS, "blockysize": TILE_PIXELS, "compress": "deflate",
    }
    classes_path = str(output_file("tile2net-classes.tif"))
    confidence_path = str(output_file("tile2net-confidence.tif"))
    records = []
    skipped_contexts = []
    session = None

    with (rasterio.open(classes_path, "w", **profile, nodata=CLASS_NODATA) as class_raster,
          rasterio.open(confidence_path, "w", **profile, nodata=CONFIDENCE_NODATA) as confidence_raster):
        class_raster.update_tags(class_names=json.dumps(dict(enumerate(CLASSES))))
        confidence_raster.update_tags(confidence="floor(255 * maximum class softmax probability)", scale="1/255")
        contexts = product(range(x0, x1, STITCH_STEP), range(y0, y1, STITCH_STEP))
        for batch_number, batch in enumerate(batched(contexts, MAX_CONTEXTS), start=1):
            if city:
                print(f"Tile2Net batch {batch_number} ({len(batch)} windows)", flush=True)
            for x, y in batch:
                left, top = (x - x0) * TILE_PIXELS, (y - y0) * TILE_PIXELS
                window = Window(left, top, CONTEXT_PIXELS, CONTEXT_PIXELS)
                columns, rows = min(STITCH_STEP, x1 - x), min(STITCH_STEP, y1 - y)
                rgb, valid = _read_context(orthophoto, bands, class_raster.window_transform(window), columns, rows)
                # The upstream dumper measures black after its float32 RGB round trip.
                black = (rgb[0] <= 1) & (rgb[1] == 0) & (rgb[2] == 0)
                vectorized = black.mean() <= MAX_BLACK_FRACTION
                if not vectorized:
                    skipped_contexts.append((left, top))

                if valid.any():
                    if session is None:
                        session = _cpu_session(getattr(model_path, "path", model_path))
                    if checkpoints is None:
                        classes, confidence = _predict(session, rgb, valid)
                    else:
                        classes, confidence = _checkpoint(
                            checkpoints / f"{left}-{top}.npz", session, rgb, valid
                        )
                else:
                    classes = np.full(valid.shape, CLASS_NODATA, dtype=np.uint8)
                    confidence = np.full(valid.shape, CONFIDENCE_NODATA, dtype=np.uint8)

                class_raster.write(classes, 1, window=window)
                confidence_raster.write(confidence, 1, window=window)
                for column in range(columns):
                    for row in range(rows):
                        local_left, local_top = column * TILE_PIXELS, row * TILE_PIXELS
                        tile_window = Window(left + local_left, top + local_top, TILE_PIXELS, TILE_PIXELS)
                        pixels = np.s_[local_top:local_top + TILE_PIXELS, local_left:local_left + TILE_PIXELS]
                        tile_x, tile_y = x + column, y + row
                        if city and not valid[pixels].any():
                            continue
                        records.append({
                            "tile_id": f"{ZOOM}/{tile_x}/{tile_y}", "tile_x": tile_x, "tile_y": tile_y,
                            "zoom": ZOOM, "coverage_fraction": float(valid[pixels].mean()),
                            "sidewalk_pixels": int(np.count_nonzero(classes[pixels] == 0)),
                            "vectorized_context": vectorized,
                            "geometry": box(*class_raster.window_bounds(tile_window)),
                        })

    if session is None:
        raise ValueError("The selected orthophoto contains no usable RGB coverage on the Tile2Net grid.")

    imagery = _source_provenance(orthophoto, bands)
    resolution = imagery["resolution_m_at_center"]
    warnings = []
    if resolution and max(resolution) > 0.35:
        warnings.append("Source imagery is coarser than 0.35 m/pixel near the center. Inspect narrow sidewalks.")
    if not imagery["acquisition_date"]:
        warnings.append("The orthophoto did not specify an acquisition date.")
    for message in warnings:
        print(f"Tile2Net imagery note: {message}")
    provenance = {
        "imagery": imagery,
        "inference": {
            "tile2net_commit": TILE2NET_COMMIT, "onnx_sha256": MODEL_SHA256,
            "provider": "CPUExecutionProvider", "input": "RGB / 255, float32 NCHW",
            "classes": list(CLASSES), "class_nodata": CLASS_NODATA,
            "confidence": "floor(255 * maximum class softmax probability)", "confidence_nodata": CONFIDENCE_NODATA,
            "resampling": "bilinear with source coverage alpha",
            "stitching": "4 × 4 adjacent RGB tiles per inference, anchored at the northwest input tile",
            "stitch_step": STITCH_STEP, "context_pixels": CONTEXT_PIXELS,
            "edge_padding": "black RGB before inference, nodata after inference",
            "max_black_fraction_for_vectors": MAX_BLACK_FRACTION,
            "skipped_vector_contexts": len(skipped_contexts),
        },
        "grid": {"crs": GRID_CRS, "zoom": ZOOM, "tile_pixels": TILE_PIXELS,
                 "tile_bounds": [x0, y0, x1, y1], "padded_tile_bounds": [x0, y0, padded_x1, padded_y1],
                 "resolution_projected_m": PIXEL_SPAN},
        "warnings": warnings,
    }
    provenance["run_id"] = sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()
    return _Segmentation(
        classes_path, confidence_path, gpd.GeoDataFrame(records, crs=GRID_CRS), provenance,
        tuple(skipped_contexts),
    )


def _checkpoint(path, session, rgb, valid):
    """Reuse a completed local window only for identical model, input and output bytes."""
    key = sha256(MODEL_SHA256.encode())
    key.update(rgb.tobytes())
    key.update(valid.tobytes())

    def digest(labels, scores):
        h = key.copy()
        h.update(labels.tobytes())
        h.update(scores.tobytes())
        return h.hexdigest()

    if path.is_file():
        with np.load(path, allow_pickle=False) as data:
            labels, scores = data["classes"], data["confidence"]
            if (all(arr.shape == valid.shape and arr.dtype == np.uint8 for arr in (labels, scores))
                    and data["checksum"].item() == digest(labels, scores)):
                return labels, scores
    labels, scores = _predict(session, rgb, valid)
    staging = path.with_suffix(".tmp.npz")
    np.savez(staging, classes=labels, confidence=scores, checksum=digest(labels, scores))
    staging.replace(path)
    return labels, scores

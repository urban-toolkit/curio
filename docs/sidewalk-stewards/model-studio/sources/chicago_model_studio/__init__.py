"""Generate editable GeoAI and Sidewalk Stewards proposals for a selected zoom-19 tile."""

from hashlib import sha256

import geopandas as gpd
import numpy as np
from rasterio.features import shapes
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely import make_valid, minimum_clearance
from shapely.geometry import MultiPolygon, shape

from .geoai import (
    BUILDING_LAYER,
    CHIP_PIXELS,
    GRID_CRS,
    MODEL_LABEL,
    _open_model,
    _pilot_grid,
    _polygon_parts,
    _read_chip,
    predict_buildings as _predict_buildings,
)

__all__ = [
    "editable_layers",
    "prediction_rows",
    "predict_stewards",
    "predict_buildings",
    "predict_proposals",
]

STEWARDS_LABEL = "Sidewalk Stewards"
BOTH_MODELS = "Both models"
SIDEWALK_LAYER = "sidewalk_stewards_proposals"
BASELINE_EDIT_LAYERS = (
    ("sidewalk_polygons", "editable_sidewalk_polygons"),
    ("crossing_polygons", "editable_crosswalk_polygons"),
    ("pedestrian_network_map", "editable_pedestrian_network"),
)


def predict_buildings(raster, model, *, model_name, pilot_window, minimum_score):
    """Return a named, georeferenced frame of unreviewed proposals for one pilot window."""
    frame = _predict_buildings(
        raster,
        model,
        model_name=model_name,
        pilot_window=pilot_window,
        minimum_score=minimum_score,
    )
    return {BUILDING_LAYER: frame}


def _read_baseline(baseline, transform):
    classes = baseline.get("classes") if isinstance(baseline, dict) else None
    confidence = baseline.get("confidence") if isinstance(baseline, dict) else None
    if not all(hasattr(raster, "read") for raster in (classes, confidence)):
        raise ValueError(
            "Connect the Tile2Net output containing class and confidence rasters."
        )
    if (
        classes.crs != GRID_CRS
        or confidence.crs != classes.crs
        or confidence.transform != classes.transform
        or confidence.shape != classes.shape
        or classes.dtypes != ("uint8",)
        or confidence.dtypes != ("uint8",)
        or classes.nodata != 255
        or confidence.nodata != 0
        or not classes.transform.is_rectilinear
        or not np.allclose(classes.res, (transform.a, -transform.e), rtol=0, atol=1e-8)
    ):
        raise ValueError("Tile2Net classes and confidence must share the zoom-19 grid.")
    col, row = ~classes.transform * (transform.c, transform.f)
    if not np.allclose((col, row), (round(col), round(row)), rtol=0, atol=1e-6):
        raise ValueError("The Tile2Net baseline does not align to the selected window.")
    window = Window(round(col), round(row), CHIP_PIXELS, CHIP_PIXELS)
    labels = classes.read(1, window=window, boundless=True, fill_value=255)
    scores = confidence.read(1, window=window, boundless=True, fill_value=0)
    if not np.isin(labels, (0, 1, 2, 3, 255)).all():
        raise ValueError(
            "The Tile2Net class raster does not use the expected sidewalk class encoding."
        )
    return labels, scores


def _predict_sidewalks(raster, baseline, model, pilot_window):
    transform = _pilot_grid(pilot_window)
    rgb, covered = _read_chip(raster, transform)
    labels, scores = _read_baseline(baseline, transform)
    valid = covered & (labels != 255)
    # Infer on a 512-pixel chip, then keep the central 256-pixel review tile.
    center = slice(128, 384)
    if not valid[center, center].any():
        raise ValueError(
            "The selected tile has no matching Tile2Net and imagery coverage."
        )
    rgb = np.where(valid[None, None], rgb, 0)
    mask = valid & (labels == 0)
    confidence = np.where(valid, scores, 0).astype(np.float32) / 255
    tiles = np.concatenate((rgb, mask[None, None], confidence[None, None]), axis=1)
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = _open_model(model, options)
    output = np.asarray(session.run(["mask"], {"tiles": tiles})[0])
    if (
        output.shape != (1, 1, CHIP_PIXELS, CHIP_PIXELS)
        or not np.isfinite(output).all()
    ):
        raise ValueError(
            "Sidewalk Stewards did not return a valid repair mask on the input grid."
        )
    predicted = (output[0, 0] > 0.5) & valid
    # Only propose sidewalk additions. Keep the baseline as a separate map layer.
    additions = (predicted & ~mask)[center, center]
    core_transform = transform * Affine.translation(center.start, center.start)
    proposals = []
    for number, (outline, _) in enumerate(
        shapes(additions.astype(np.uint8), mask=additions, transform=core_transform),
        start=1,
    ):
        geometry = make_valid(shape(outline))
        for part, polygon in enumerate(_polygon_parts(geometry), start=1):
            proposals.append(
                {
                    "proposal_id": f"{pilot_window}-stewards-{number}-{part}",
                    "model": "Sidewalk Stewards — Dorchester checkpoint",
                    "pilot_window": pilot_window,
                    "review_status": "unreviewed",
                    "geometry": polygon,
                }
            )
    columns = ["proposal_id", "model", "pilot_window", "review_status", "geometry"]
    frame = gpd.GeoDataFrame(
        proposals, columns=columns, geometry="geometry", crs=GRID_CRS
    )
    print(f"{pilot_window} · {len(frame)} unreviewed Sidewalk Stewards additions")
    return frame.to_crs("EPSG:4326")


def _editable_layer(name, frame):
    geojson = frame.to_geo_dict(drop_id=True)
    geojson["crs"] = {
        "type": "name",
        "properties": {"name": "urn:ogc:def:crs:EPSG::4326"},
    }
    return {"name": name, "geojson": geojson}


def _display_polygons(frame):
    """Repair only the editable copies that fail on the map's centimetre grid."""
    if frame.empty:
        return frame
    projected = frame.geometry.to_crs("EPSG:3395")
    rounded = projected.set_precision(0.01, mode="pointwise")
    # A nearly touching ring can cross itself when GeoJSON coordinates are
    # rounded in transit, even if rounding directly in metres happened to work.
    repair = (
        ~frame.geometry.is_valid
        | ~projected.is_valid
        | ~rounded.is_valid
        | (minimum_clearance(projected.array) < 0.04)
    )
    if not repair.any():
        return frame

    def polygonal(geometry):
        parts = list(_polygon_parts(geometry))
        return parts[0] if len(parts) == 1 else MultiPolygon(parts)

    repaired = projected[repair].make_valid().set_precision(0.01)
    fixed = gpd.GeoSeries(
        [polygonal(geometry) for geometry in repaired],
        index=repaired.index,
        crs=projected.crs,
    )
    result = frame.copy()
    result.loc[repair, result.geometry.name] = fixed.to_crs(frame.crs)
    collapsed = result.geometry.is_empty
    if collapsed.any():
        print(f"Map display omits {collapsed.sum()} polygon(s) with no remaining area on the centimetre grid.")
    return result.loc[~collapsed]


def _baseline_edit_layers(baseline):
    if not isinstance(baseline, dict):
        raise ValueError("Connect the Tile2Net output to Model Studio.")
    layers = []
    for source, name in BASELINE_EDIT_LAYERS:
        frame = baseline.get(source)
        if not isinstance(frame, gpd.GeoDataFrame) or frame.crs is None:
            raise ValueError(
                f"The Tile2Net output is missing the georeferenced {source} layer."
            )
        # Identify a feature by its original shape. Reordering a saved layer cannot move an edit to another feature.
        ids = [
            f"{source}-{sha256(geometry.wkb).hexdigest()[:24]}"
            for geometry in frame.geometry.normalize()
        ]
        if len(set(ids)) != len(ids):
            raise ValueError(
                f"The saved {source} layer has duplicate feature geometry and needs unique IDs."
            )
        editable = frame.assign(feature_id=ids).to_crs("EPSG:4326")
        if source in ("sidewalk_polygons", "crossing_polygons"):
            editable = _display_polygons(editable)
        layers.append(_editable_layer(name, editable))
    return layers


def predict_proposals(
    raster, baseline, geoai, stewards, *, model_name, pilot_window, minimum_score
):
    """Return city baseline copies and the selected pilot's editable model proposal layers."""
    if model_name not in (BOTH_MODELS, MODEL_LABEL, STEWARDS_LABEL):
        raise ValueError("Choose GeoAI, Sidewalk Stewards, or both models.")
    buildings = gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    sidewalks = gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    if model_name in (BOTH_MODELS, MODEL_LABEL):
        buildings = predict_buildings(
            raster,
            geoai,
            model_name=MODEL_LABEL,
            pilot_window=pilot_window,
            minimum_score=minimum_score,
        )[BUILDING_LAYER]
    if model_name in (BOTH_MODELS, STEWARDS_LABEL):
        sidewalks = _predict_sidewalks(raster, baseline, stewards, pilot_window)
    return [
        *_baseline_edit_layers(baseline),
        _editable_layer(BUILDING_LAYER, buildings),
        _editable_layer(SIDEWALK_LAYER, sidewalks),
    ]


def editable_layers(raster, baseline):
    """Copy three baseline layers and expose two distinct proposal layers to Map Editor."""
    if getattr(raster, "crs", None) is None:
        raise ValueError("Connect georeferenced aerial imagery to input 0.")
    result = _baseline_edit_layers(baseline)
    for name in (BUILDING_LAYER, SIDEWALK_LAYER):
        frame = baseline.get(name)
        if frame is None:
            frame = gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
        elif not isinstance(frame, gpd.GeoDataFrame) or frame.crs is None:
            raise ValueError(f"{name} must be a georeferenced proposal frame.")
        elif len(frame) and (
            "proposal_id" not in frame
            or frame.proposal_id.isna().any()
            or frame.proposal_id.duplicated().any()
        ):
            raise ValueError(f"{name} requires unique proposal_id values.")
        result.append(_editable_layer(name, frame.to_crs("EPSG:4326")))
    return result


def predict_stewards(raster, baseline, model, *, tile):
    """Propose sidewalk additions for one z19 tile and keep the five-layer edit contract."""
    layers = editable_layers(raster, baseline)
    additions = _predict_sidewalks(raster, baseline, model, tile)
    layers[-1] = _editable_layer(SIDEWALK_LAYER, additions)
    return layers


def _png_url(image):
    import base64
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(
        "ascii"
    )


def _gallery_frame(layer):
    if isinstance(layer, gpd.GeoDataFrame):
        metadata = getattr(layer, "metadata", None) or {}
        name = (
            layer.attrs.get("layerName")
            or metadata.get("name")
            or metadata.get("layerName")
        )
        return name, layer
    if not isinstance(layer, dict):
        raise ValueError("Prediction previews needs the five Model Studio layers.")
    name = layer.get("name") or layer.get("layerName")
    if name not in (BUILDING_LAYER, SIDEWALK_LAYER):
        return name, None
    collection = layer.get("geojson") or layer.get("data")
    if (
        not isinstance(collection, dict)
        or collection.get("type") != "FeatureCollection"
    ):
        raise ValueError(f"Expected a FeatureCollection for {name}.")
    features = collection["features"]
    return name, gpd.GeoDataFrame.from_features(
        features, crs="EPSG:4326"
    ) if features else None


def prediction_rows(layers, raster):
    """Render local 128-pixel aerial and transparent proposal crops for Simple View."""
    import pandas as pd
    from PIL import Image
    from rasterio.features import rasterize

    columns = [
        "proposal",
        "kind",
        "tile",
        "model",
        "id",
        "image_url",
        "overlay_url",
        "interacted",
    ]
    rows = []
    size = 0
    last_tile = None
    if not isinstance(layers, (list, tuple)):
        raise ValueError(
            "Connect Model Studio layers to input 0, then the source raster to input 1."
        )
    for layer in layers:
        name, frame = _gallery_frame(layer)
        if name not in (BUILDING_LAYER, SIDEWALK_LAYER) or frame is None or frame.empty:
            continue
        if not {"proposal_id", "pilot_window", "model"}.issubset(frame.columns):
            raise ValueError(f"Missing proposal_id, pilot_window or model in {name}.")
        projected = frame.to_crs(GRID_CRS)
        for feature in projected.itertuples(index=False):
            tile = str(feature.pilot_window)
            if tile != last_tile:
                transform = _pilot_grid(tile)
                rgb, valid = _read_chip(raster, transform)
                image = Image.fromarray(
                    np.rint(rgb[0].transpose(1, 2, 0) * 255).astype(np.uint8)
                )
                last_tile = tile
            shape = feature.geometry
            if shape is None or shape.is_empty:
                raise ValueError("A proposal has no geometry.")
            ink = rasterize(
                [(shape, 175)],
                out_shape=valid.shape,
                transform=transform,
                all_touched=True,
                dtype="uint8",
            )
            yy, xx = np.where((ink > 0) & valid)
            if not xx.size:
                raise ValueError("The proposal is outside its source imagery.")
            lo = np.maximum([xx.min() - 12, yy.min() - 12], 0)
            hi = np.minimum([xx.max() + 13, yy.max() + 13], CHIP_PIXELS)
            x0, y0 = lo
            x1, y1 = hi
            # Round outward to a square and keep its centre on the proposed feature.
            side = int(max(x1 - x0, y1 - y0))
            x, y = np.clip((lo + hi - side) // 2, 0, CHIP_PIXELS - side)
            box = (x, y, x + side, y + side)
            aerial = image.crop(box).resize((128, 128), Image.Resampling.LANCZOS)
            overlay = Image.new(
                "RGBA",
                valid.shape,
                (18, 164, 153, 0) if name == SIDEWALK_LAYER else (44, 121, 251, 0),
            )
            overlay.putalpha(Image.fromarray(ink))
            background = _png_url(aerial)
            foreground = _png_url(
                overlay.crop(box).resize(aerial.size, Image.Resampling.NEAREST)
            )
            size += len(background) + len(foreground)
            if size > 8_000_000:
                raise ValueError(
                    "Preview exceeds the gallery budget. Use a smaller selection."
                )
            kind = (
                "Sidewalk polygon" if name == SIDEWALK_LAYER else "Building footprint"
            )
            rows.append(
                [
                    f"{kind} {len(rows) + 1}",
                    kind,
                    tile,
                    feature.model,
                    feature.proposal_id,
                    background,
                    foreground,
                    "0",
                ]
            )
    return pd.DataFrame(rows, columns=columns)

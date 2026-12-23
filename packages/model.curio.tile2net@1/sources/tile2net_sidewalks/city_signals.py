"""Local image descriptors and one check per z19 tile that its sidewalk mask and lines agree."""

import math
from pathlib import Path
import random

import geopandas as gpd
import numpy as np
from rasterio.windows import Window
from scipy.ndimage import distance_transform_edt, label
import shapely

#: No function, so a node's header lists none of this module's: only
#: DESCRIPTORS, which city_discovery reads.
__all__ = ["DESCRIPTORS"]

TILE = 256
SIGNAL = "Over 20% of the focal sidewalk mask lies more than 2 m from a sidewalk line"
# These descriptors are measured separately from the network signal. The short
# names label chart axes only. Longer labels explain what a match actually means.
DESCRIPTORS = {
    "Green": "Green pixels beside the mapped strip",
    "Dark": "Dark pixels on the mapped strip",
    "Light": "Bright pixels beside the mapped strip",
    "Mixed": "Light and dark patches on the mapped strip",
    "Gray": "Neutral midtones beside the mapped strip",
    "Road": "Road mask occupies at least one quarter of the focal disk",
    "Bend": "Two arms of the mapped strip meet at an angle below 135°",
    "Fork": "Three or more arms of the mapped strip",
    "Edge": "Road mask within 1 m of the strip",
    "Cross": "Crosswalk mask near the mapped strip",
}


def verify(image, classes, confidence, recipe, tiles=None):
    """Reject unrelated orthophotos, incompatible grids and shifted overlays.

    *image* is the orthophoto Extract Sidewalks read, *tiles* the map tiles it
    is made of or None, *classes* and *confidence* the rasters it wrote, and
    *recipe* its provenance's recipe.
    """
    # Share the extraction's exact source fingerprint.
    from .segmentation import _rgb_bands, _source_provenance

    def is_another():
        return _source_provenance(image, _rgb_bands(image), tiles)["sha256"] != recipe["imagery"]["sha256"]

    if tiles is not None and is_another():
        raise ValueError(
            "These are not the tiles this extraction read. Name the same tiles in this node's "
            "curio_load_tiles as in Extract Sidewalks. If they are the same, run Extract Sidewalks again."
        )
    grid = recipe["grid"]
    x, y, right, bottom = grid["tile_bounds"]
    step = math.pi * 6378137 / 2**26
    expected = (step, 0, (x - 2**18) * TILE * step, 0, -step, (2**18 - y) * TILE * step)
    if (
        grid["zoom"] != 19
        or grid["tile_pixels"] != TILE
        or classes.shape != confidence.shape
        or classes.nodata != 255
        or confidence.nodata != 0
        or classes.width < (right - x) * TILE
        or classes.height < (bottom - y) * TILE
        or any(
            r.crs != "EPSG:3857"
            or not np.allclose(r.transform[:6], expected, rtol=0, atol=1e-6)
            for r in (classes, confidence)
        )
        or recipe["inference"]["classes"]
        != ["sidewalk", "road", "crosswalk", "background"]
        or tiles is None and is_another()
    ):
        raise ValueError(
            "Check the aerial, class and confidence rasters against this extraction."
        )
    return recipe


def arms(strip, scale):
    """Count substantial, separate lobes crossing the outer metre of a mask disk."""
    r = strip.shape[0] // 2
    yy, xx = np.ogrid[-r : r + 1, -r : r + 1]
    ring = strip & ((xx**2 + yy**2) * scale**2 >= 16)
    segments, count = label(ring, structure=np.ones((3, 3)))
    vectors = []
    for i in range(1, count + 1):
        y, x = np.nonzero(segments == i)
        if len(x) * scale**2 >= 0.5:
            vectors.append(math.atan2(y.mean() - r, x.mean() - r))
    if len(vectors) >= 3:
        return ["Fork"]
    if len(vectors) == 2 and math.cos(vectors[0] - vectors[1]) > math.cos(
        math.radians(135)
    ):
        return ["Bend"]
    return []


def descriptors(rgb, codes, strip, nearby, scale):
    """Name observable colors and mapped neighbors within the focal disk."""
    red, green, blue = rgb.astype(np.int16)
    intensity = (red + green + blue) // 3
    neutral = (rgb.max(axis=0) - rgb.min(axis=0)) < 25
    beside = nearby & ~strip
    on = intensity[strip]
    terms = arms(strip, scale)
    if beside.any():
        colors = (green > red + 10) & (green > blue + 10)
        if colors[beside].mean() >= 0.15:
            terms.append("Green")
        if (intensity[beside] >= 200).mean() >= 0.2:
            terms.append("Light")
        if (neutral & (intensity > 90) & (intensity < 180))[beside].mean() >= 0.4:
            terms.append("Gray")
    if (on < 80).mean() >= 0.2:
        terms.append("Dark")
    if (on < 90).mean() >= 0.1 and (on > 175).mean() >= 0.1:
        terms.append("Mixed")
    road = (codes == 1) & nearby
    if road.any() and distance_transform_edt(~road)[strip].min() * scale <= 1:
        terms.append("Edge")
    if (codes[nearby] == 1).mean() >= 0.25:
        terms.append("Road")
    if (codes[nearby] == 2).mean() >= 0.03:
        terms.append("Cross")
    return terms


def focal(codes, seed, tile, scale):
    """Nearest mapped pixel to a seeded point with room for local measurements."""
    margin = math.ceil(8 / scale)
    rng = random.Random(f"{seed}:{tile}")
    cx, cy = rng.randrange(TILE), rng.randrange(TILE)
    yy, xx = np.nonzero(codes[margin:-margin, margin:-margin] == 0)
    if not len(xx):
        return None
    xx, yy = xx + margin, yy + margin
    idx = np.argmin((xx - cx) ** 2 + (yy - cy) ** 2)
    return int(xx[idx]), int(yy[idx])


def inventory(classes, confidence, coverage, bounds, seed):
    """Measure the frame before reading network geometry, labels or case reports."""
    left, top, right, bottom = bounds
    rows = {}
    for rec in coverage.sort_values(["tile_y", "tile_x"]).itertuples():
        x, y = rec.tile_x, rec.tile_y
        if (
            not (left <= x < right and top <= y < bottom)
            or rec.tile_id != f"19/{x}/{y}"
            or (x, y) in rows
        ):
            raise ValueError("Check duplicate or out-of-grid Tile2Net coverage.")
        if not rec.coverage_fraction:
            continue
        i, j = x - left, y - top
        window = Window(i * TILE, j * TILE, TILE, TILE)
        codes = classes.read(1, window=window)
        scores = confidence.read(1, window=window)
        valid = (codes <= 3) & (scores > 0)
        sidewalk = int(np.count_nonzero(codes == 0))
        if (
            rec.sidewalk_pixels != sidewalk
            or abs(rec.coverage_fraction - valid.mean()) > 1e-6
        ):
            raise ValueError(
                "Tile counts do not match the supplied class and confidence rasters."
            )
        # Local ground approximation for Web Mercator, accurate to within
        # about 1% here. Distances are used only to nominate review leads.
        scale = classes.transform.a / math.cosh(
            (classes.bounds.top - (j + 0.5) * TILE * classes.transform.a) / 6378137
        )
        key = f"{x}_{y}"
        point = focal(codes, seed, key, scale)
        reason = None
        if not valid.all():
            reason = "incomplete raster"
        elif not rec.vectorized_context:
            reason = "vectorization skipped"
        elif not point:
            reason = "no interior sidewalk mask"
        rows[x, y] = dict(
            id=f"T{len(rows) + 1:04}",
            tileId=key,
            block=key,
            uncertainPixels=int(np.count_nonzero(scores < 200)) if valid.all() else -1,
            sidewalkPixels=sidewalk if valid.all() else -1,
            sector=f"{4 * i // (right - left)}-{3 * j // (bottom - top)}",
            point=point,
            scale=scale,
            reason=reason,
        )
    return rows


def signal_index(path):
    """Keep the street crossing links out of sidewalk-line support.

    *path* is the network's lines, or a GeoParquet file of them.
    """
    network = (gpd.read_parquet(path) if isinstance(path, (str, Path)) else path).to_crs(3857)
    return shapely.STRtree(
        network.geometry[network.f_type.isin(("sidewalk", "sidewalk_connection"))]
    )


def observe(row, image, classes, bands, lines, origin):
    """Compare pixels on one connected strip with the nearest saved sidewalk lines."""
    if row["reason"]:
        return dict(row, signals=None, relations=[])
    scale = row["scale"]
    x, y = map(int, row["tileId"].split("_"))
    px, py = row["point"]
    r = math.ceil(5 / scale)
    window = Window(
        (x - origin[0]) * TILE + px - r,
        (y - origin[1]) * TILE + py - r,
        2 * r + 1,
        2 * r + 1,
    )
    codes = classes.read(1, window=window)
    yy, xx = np.ogrid[-r : r + 1, -r : r + 1]
    nearby = (xx**2 + yy**2) * scale**2 <= 25
    components, _ = label((codes == 0) & nearby)
    strip = components == components[r, r]
    if not components[r, r] or strip.sum() * scale**2 < 4:
        return dict(row, signals=None, relations=[], reason="focal mask below 4 m²")
    rgb = image.read(bands, window=window)
    terms = descriptors(rgb, codes, strip, nearby, scale)
    # Each row has a single focal component. A wide sidewalk or a plaza
    # can trigger this proxy even when the centerline is correctly placed.
    ty, tx = np.nonzero(strip)
    t = classes.window_transform(window)
    centers = shapely.points(t.c + t.a * (tx + 0.5), t.f + t.e * (ty + 0.5))
    index, _ = lines.query(centers, predicate="dwithin", distance=2 * t.a / scale)
    unsupported = len(centers) - len(np.unique(index))
    return dict(
        row,
        relations=terms,
        signals=[SIGNAL] if 5 * unsupported > len(centers) else [],
        unsupportedPixels=unsupported,
        stripPixels=len(centers),
        quality="low contrast" if rgb.mean(axis=0).std() < 18 else "normal",
    )

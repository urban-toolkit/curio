"""Deterministic invented streets for testing the editor and viewer."""

from PIL import Image, ImageDraw

__all__ = ["aerial", "baseline"]


def scene():
    """One shared scene makes adjoining context identical between neighboring windows."""
    base = Image.new("RGB", (768, 768), "#b5caa6")
    city = ImageDraw.Draw(base)
    segments = []
    for cx in [256, 512]:
        city.rectangle([cx - 68, 0, cx + 68, 767], fill="#707a80")
        for cy in range(0, 768, 26):
            city.line((cx, cy, cx, cy + 12), fill="#f7ebc6", width=3)
        for dx in (-82, 82):
            x = cx + dx
            city.rectangle((x - 10, 0, x + 10, 767), fill="#ebe4d5")
            for y in range(18, 768, 116):
                start = x + (16 if dx > 0 else -58)
                city.rectangle(
                    (start, y, start + 42, y + 56), fill="#978777", outline="#634f48"
                )
            if dx < 0:
                city.rectangle((x - 34, 238, x + 13, 274), fill="#d1c8bd")
                segments.extend([(x, 0, 238), (x, 275, 767)])
            else:
                segments.append((x, 0, 767))
    layers = {}
    for kind in ("aerial", "mask", "network", "combined"):
        image = base.copy()
        paint = ImageDraw.Draw(image, "RGBA")
        for x, y1, y2 in segments:
            if kind in ("mask", "combined"):
                paint.line((x, y1, x, y2), fill=(0, 164, 157, 156), width=20)
            if kind in ("network", "combined"):
                paint.line((x, y1, x, y2), fill=(253, 145, 46, 255), width=5)
        layers[kind] = image
    return layers


def _grid():
    from math import pi
    from rasterio.transform import from_origin

    pixel = 2 * pi * 6378137 / (2**19 * 256)
    return from_origin(-128 * pixel, 384 * pixel, pixel, pixel)


def aerial(output_file):
    """Write one georeferenced drawing to a scratch raster for the synthetic walkthrough."""
    import numpy as np
    import rasterio

    path = output_file("example-streets.tif")
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=768,
        height=768,
        count=3,
        crs="EPSG:3857",
        transform=_grid(),
        dtype="uint8",
    ) as dst:
        dst.write(np.asarray(scene()["aerial"]).transpose(2, 0, 1))
    return rasterio.open(path)


def baseline(raster):
    """Return example vector features and proposals. This fixture runs no model."""
    import geopandas as gpd
    import pandas as pd
    import numpy as np
    from shapely.geometry import box, LineString

    if (
        raster.crs.to_epsg() != 3857
        or raster.transform != _grid()
        or raster.shape != (768, 768)
    ):
        raise ValueError("Use the example streets raster.")
    if not np.array_equal(
        raster.read().transpose(1, 2, 0), np.asarray(scene()["aerial"])
    ):
        raise ValueError("The fixture is only for the invented streets.")

    def rectangle(x1, y1, x2, y2):
        return box(*(_grid() * (x1, y2)), *(_grid() * (x2, y1)))

    def layer(geoms, **properties):
        return gpd.GeoDataFrame(properties, geometry=geoms, crs=raster.crs)

    def proposal(x, kind):
        return layer(
            [rectangle(x - 10, 238, x + 10, 275)],
            proposal_id=[kind + "-01"],
            pilot_window=["262144_262143"],
            model=["Synthetic " + kind],
        )

    segments = [
        (x, start, end) for x in (174, 430) for start, end in ((0, 238), (275, 768))
    ]
    segments += [(x, 0, 768) for x in (338, 594)]
    tiles = [(i, j) for j in range(2) for i in range(2)]
    return {
        "coverage": layer(
            [
                rectangle(128 + 256 * i, 128 + 256 * j, 384 + 256 * i, 384 + 256 * j)
                for i, j in tiles
            ],
            tile_id=[f"19/{262144 + i}/{262143 + j}" for i, j in tiles],
        ),
        "sidewalk_polygons": layer(
            [rectangle(x - 10, a, x + 10, b) for x, a, b in segments]
        ),
        "crossing_polygons": layer([rectangle(184, 326, 328, 344)]),
        "pedestrian_network_map": layer(
            [LineString([_grid() * (x, a), _grid() * (x, b)]) for x, a, b in segments]
        ),
        "building_footprint_proposals": proposal(145, "building"),
        "sidewalk_stewards_proposals": proposal(174, "repair"),
        "provenance": pd.DataFrame([{"run_id": "0123456789abcdef" * 4}]),
    }

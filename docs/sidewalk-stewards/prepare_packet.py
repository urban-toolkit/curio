"""Materialize a private, run-bound evidence directory from one local Tile2Net run."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

import numpy as np
from PIL import Image, ImageDraw
import rasterio
from rasterio.windows import Window
from rasterio.warp import transform_bounds
from shapely.geometry import box

from workflow import ROOT

sys.path.insert(0, str(ROOT.parent / "bring-your-own-model/tile2net/sources"))
from curio_tile2net_reference import run_tile2net


def save(path, data):
    with path.open("x") as out:
        json.dump(data, out, ensure_ascii=False, indent=2, allow_nan=False)


def cases_from(plan):
    if set(plan) != {"packet", "cases"} or not re.fullmatch(
        "[a-zA-Z0-9][a-zA-Z0-9_-]{0,69}", plan["packet"]
    ):
        raise ValueError("Use a new packet name and an array of cases.")
    cases = plan["cases"]
    ids, tiles = set(), set()
    for row in cases:
        if set(row) != {"id", "tileId", "anchorPixel"} or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_-]{0,39}", row["id"]
        ):
            raise ValueError("Supply a stable case ID, tile ID and locked anchor only.")
        if not re.fullmatch(r"[0-9]{1,6}_[0-9]{1,6}", row["tileId"]) or not all(
            0 < int(p) < 2**19 - 1 for p in row["tileId"].split("_")
        ):
            raise ValueError("Use interior z19 x_y tile IDs.")
        if len(row["anchorPixel"]) != 2 or not all(
            type(p) == int and 128 <= p < 384 for p in row["anchorPixel"]
        ):
            raise ValueError(
                "Lock a point in the central 256 pixels of the 512-pixel crop."
            )
        ids.add(row["id"].casefold())
        tiles.add(row["tileId"])
    if not cases or len(ids) != len(cases) or len(tiles) != len(cases):
        raise ValueError("Use distinct case IDs and one focal opportunity per tile.")
    return cases


def draw_case(out, item, aerial, classes, lines, origin, bands):
    x, y = map(int, item["tileId"].split("_"))
    window = Window((x - origin[0]) * 256 - 128, (y - origin[1]) * 256 - 128, 512, 512)
    if (
        window.col_off < 0
        or window.row_off < 0
        or window.col_off + 512 > aerial.width
        or window.row_off + 512 > aerial.height
    ):
        raise ValueError(f"{item['id']} needs complete adjoining imagery.")
    rgb = aerial.read(bands, window=window)
    if not np.all(aerial.dataset_mask(window=window)):
        raise ValueError(f"{item['id']} has missing aerial pixels.")
    image = Image.fromarray(rgb.transpose(1, 2, 0))
    codes = classes.read(1, window=window)
    if np.any(codes == 255):
        raise ValueError(f"{item['id']} has incomplete segmentation coverage.")
    mask = Image.new("RGBA", image.size, (0, 170, 164, 0))
    mask.putalpha(Image.fromarray(((codes == 0) * 115).astype("uint8")))
    transform = aerial.window_transform(window)
    bounds = aerial.window_bounds(window)
    region = box(*bounds)
    selected = lines.sindex.query(region, predicate="intersects")
    network = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(network)
    for idx in selected:
        geom = lines.geometry.iloc[idx].intersection(region)
        for part in getattr(geom, "geoms", [geom]):
            if part.geom_type == "LineString":
                draw.line(
                    [~transform * (px, py) for px, py, *_ in part.coords],
                    fill="#ff983d",
                    width=3,
                )
    hashes = {}
    for kind in ("aerial", "mask", "network", "combined"):
        view = image.convert("RGBA")
        if kind in ("mask", "combined"):
            view.alpha_composite(mask)
        if kind in ("network", "combined"):
            view.alpha_composite(network)
        target = out / (item["id"] + "-" + kind + ".jpg")
        view.convert("RGB").save(target, quality=95)
        hashes[kind] = sha256(target.read_bytes()).hexdigest()
    return dict(
        tileId=item["tileId"],
        anchorPixel=item["anchorPixel"],
        cropBoundsLonLat=transform_bounds(aerial.crs, "EPSG:4326", *bounds),
        networkFeaturesInCrop=len(selected),
        sha256=hashes,
    )


def prepare(image, model, plan, out):
    """Run the pinned extraction locally on the same grid and store the original overlays."""
    cases = cases_from(plan)
    out.mkdir(parents=True, exist_ok=False)
    with ExitStack() as stack:
        aerial = stack.enter_context(rasterio.open(image))
        step = 2 * math.pi * 6378137 / 2**27
        t = aerial.transform
        if (
            aerial.crs != rasterio.CRS.from_epsg(3857)
            or aerial.width % 256
            or aerial.height % 256
            or not np.allclose(
                [t.a, t.b, t.d, t.e], [step, 0, 0, -step], rtol=0, atol=1e-8
            )
            or any(
                abs(q - round(q)) > 1e-7
                for q in (t.c / (step * 256), t.f / (step * 256))
            )
        ):
            raise ValueError(
                "This crop adapter needs an RGB GeoTIFF aligned to the z19 XYZ grid."
            )
        result = run_tile2net(aerial, model, lambda filename: out / filename)
        classes = stack.enter_context(result["classes"])
        confidence = stack.enter_context(result["confidence"])
        row = result["provenance"].iloc[0]
        recipe = json.loads(row.recipe)
        baseline = {"run_id": row.run_id, "recipe": recipe}
        save(out / "baseline.json", baseline)
        grid = recipe["grid"]["tile_bounds"]
        lines = result["pedestrian_network_map"].to_crs(aerial.crs)
        archived = {}
        measurements = []
        for case in cases:
            archived[case["id"]] = draw_case(
                out,
                case,
                aerial,
                classes,
                lines,
                grid[:2],
                recipe["imagery"]["rgb_bands"],
            )
            x, y = map(int, case["tileId"].split("_"))
            window = Window((x - grid[0]) * 256, (y - grid[1]) * 256, 256, 256)
            pixels = confidence.read(1, window=window, masked=True).compressed()
            if pixels.size != 65536:
                raise ValueError("Confidence must cover the whole focal tile.")
            measurements.append(
                {
                    "caseId": case["id"],
                    "tileId": case["tileId"],
                    "contextId": f"19/{x}/{y}",
                    "confidenceValidPixels": 65536,
                    "uncertainPixels": int(np.count_nonzero(pixels < 200)),
                    "sidewalkPixels": int(
                        np.count_nonzero(classes.read(1, window=window) == 0)
                    ),
                }
            )
        save(
            out / "baseline-metrics.json",
            {
                "packet": plan["packet"],
                "baselineRunId": row.run_id,
                "method": {"confidenceMaximumByteExclusive": 200, "baselineOnly": True},
                "cases": measurements,
            },
        )
        save(
            out / "candidate-provenance.json",
            {"packet": plan["packet"], "baselineRunId": row.run_id, "cases": archived},
        )
        save(
            out / "review-config.json",
            {
                "mapNodeId": "inspect-network",
                "pcpNodeId": "west-loop-typology-pcp",
                "mapLayer": "coverage",
                "selectionField": "tile_id",
                "expectedRunId": row.run_id,
                "packet": {
                    "packet": plan["packet"],
                    "cases": [{"id": c["id"], "tileId": c["tileId"]} for c in cases],
                },
            },
        )
        save(
            out / "pcp.json",
            {
                "plot": {
                    "dataRef": "west_loop_typology_metrics",
                    "mark": "parallel-coordinates",
                    "axis": ["Sidewalk pixels", "Uncertain pixels"],
                    "title": "Tile2Net counts · Candidate membership (0/1)",
                    "width": 800,
                    "events": ["brushY"],
                    "selectFields": ["case_id"],
                    "margins": {"left": 96, "right": 96, "top": 75, "bottom": 36},
                }
            },
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("image", "model", "plan", "output"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    prepare(args.image, args.model, json.loads(args.plan.read_text()), args.output)

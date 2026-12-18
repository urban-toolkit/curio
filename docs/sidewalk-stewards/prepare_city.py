"""Prepare the private extraction and small review packet behind a full-area workflow."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.windows import Window

from cities import CITIES, GRIDS, tile_bounds
from prepare_packet import ROOT, cases_from, save, write_evidence
from curio_tile2net_reference import run_city_tile2net
from curio_tile2net_reference.city_cache import TABLES, verify, write_receipt
from curio_tile2net_reference.segmentation import (
    GRID_CRS,
    PIXEL_SPAN,
    TILE_SPAN,
    WORLD_HALF_WIDTH,
    _rgb_bands,
)


def validate_source(city, aerial):
    """Check exact bounds and whole, mask-covered z19 cells before starting inference."""
    _rgb_bands(aerial)
    x, y, _, _ = tile_bounds(city)
    width, height, expected = GRIDS[city]
    transform = rasterio.transform.from_origin(
        x * TILE_SPAN - WORLD_HALF_WIDTH,
        WORLD_HALF_WIDTH - y * TILE_SPAN,
        PIXEL_SPAN,
        PIXEL_SPAN,
    )
    if (
        aerial.crs != GRID_CRS
        or aerial.shape != (height * 256, width * 256)
        or not aerial.transform.almost_equals(transform, precision=1e-6)
    ):
        raise ValueError("Select the matching city and aligned z19 orthophoto.")
    tiles = set()
    for j in range(height):
        row = aerial.dataset_mask(window=Window(0, j * 256, aerial.width, 256))
        counts = np.count_nonzero(row.reshape(256, width, 256), axis=(0, 2))
        if np.any((counts > 0) & (counts < 256**2)):
            raise ValueError(
                "These workflows require complete tiles or fully masked gaps."
            )
        tiles.update(f"{x + i}_{y + j}" for i in np.flatnonzero(counts))
    if len(tiles) != expected or CITIES[city][-1] not in tiles:
        raise ValueError(
            f"Expected {expected} covered tiles including the initial tile."
        )
    return tiles


def extract(city, image, model, work):
    """Resume verified windows, then vectorize the entire stitched mask once."""
    dest = work / "extraction"
    if dest.exists():
        raise FileExistsError(
            f"{dest} already exists. Reuse it for review or choose a new folder."
        )
    work.mkdir(mode=0o700, exist_ok=True, parents=True)
    with rasterio.open(image) as aerial, TemporaryDirectory(dir=work) as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        tiles = validate_source(city, aerial)
        result = run_city_tile2net(
            aerial, model, stage.joinpath, checkpoints=work / "contexts"
        )
        with result["classes"], result["confidence"]:
            table = result["coverage"]
            if len(table) != len(tiles) or coverage_ids(table) != tiles:
                raise ValueError("The coverage table does not match the orthophoto.")
            row = result["provenance"].iloc[0]
            recipe = json.loads(row.recipe)
            if recipe["grid"]["tile_bounds"] != tile_bounds(city):
                raise ValueError("Check the extracted grid.")
            for name in TABLES:
                result[name].to_parquet(stage / f"{name}.parquet", index=False)
            save(stage / "baseline.json", {"run_id": row.run_id, "recipe": recipe})
        write_receipt(stage)
        stage.rename(dest)
    print(city, "tiles", len(tiles), "network lines", len(result["pedestrian_network"]))


def coverage_ids(table):
    return {f"{x}_{y}" for x, y in zip(table.tile_x, table.tile_y)}


def review(city, image, work, exclude):
    """Freeze a local discovery screen and render evidence only for the held-out sample."""
    extraction = work / "extraction"
    dest = work / "packet"
    if dest.exists():
        raise FileExistsError(f"{dest} already exists. Preserve the completed sample.")
    baseline = verify(extraction)
    if baseline["recipe"]["grid"]["tile_bounds"] != tile_bounds(city):
        raise ValueError("Choose the same city as the prepared extraction.")
    with TemporaryDirectory(dir=work) as temp, ExitStack() as stack:
        packet = Path(temp) / "packet"
        command = [
            sys.executable,
            ROOT / "discovery/city_discovery.py",
            image,
            extraction,
            packet,
        ]
        if exclude is not None:
            command.extend(["--exclude", exclude])
        subprocess.run(command, check=True)
        plan = json.loads((packet / "plan.json").read_text())
        cases = cases_from(plan)
        projection = json.loads((packet / "tile-classification.json").read_text())
        tile_ids = [row["tileId"] for row in projection["tiles"]]
        expected = gpd.read_parquet(extraction / "coverage.parquet")
        if (
            projection["runId"] != baseline["run_id"]
            or projection["packet"] != plan["packet"]
            or len(tile_ids) != GRIDS[city][2]
            or set(tile_ids) != coverage_ids(expected)
        ):
            raise ValueError(
                "The projection must cover the complete set of imagery tiles."
            )
        aerial = stack.enter_context(rasterio.open(image))
        classes, confidence = [
            stack.enter_context(rasterio.open(extraction / f"tile2net-{key}.tif"))
            for key in ("classes", "confidence")
        ]
        network = gpd.read_parquet(extraction / "pedestrian_network_map.parquet")
        write_evidence(
            packet, plan, cases, aerial, classes, confidence, network, baseline
        )
        packet.rename(dest)
    print(city, "classified rows", len(tile_ids), "spot checks", len(cases))


def bind(city, work, project, workspace):
    """Generate the private Model Studio binding with just the covered tiles."""
    folder = work / "extraction"
    baseline = verify(folder)
    tiles = coverage_ids(gpd.read_parquet(folder / "coverage.parquet"))
    if (
        baseline["recipe"]["grid"]["tile_bounds"] != tile_bounds(city)
        or len(tiles) != GRIDS[city][2]
    ):
        raise ValueError("The local binding must use the workflow's full grid.")
    save(
        work / "binding.json",
        {
            "flowId": project,
            "workspace": workspace,
            "sourceId": city,
            "datasetVersion": baseline["run_id"],
            "imageryPath": f"sidewalk-imagery/{city}",
            "tiles": {},
            "coveredTiles": sorted(tiles),
            "trainingTiles": [],
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("city", choices=CITIES)
    parser.add_argument(
        "work", type=Path, help="Private area folder outside this checkout"
    )
    sub = parser.add_subparsers(required=True)
    run = sub.add_parser("extract")
    run.add_argument("image", type=Path)
    run.add_argument("model", type=Path)
    run.set_defaults(action=extract)
    screen = sub.add_parser("review")
    screen.add_argument("image", type=Path)
    screen.add_argument(
        "--exclude", type=Path, help="Private JSON list of reserved x_y tile IDs"
    )
    screen.set_defaults(action=review)
    binding = sub.add_parser("bind")
    binding.add_argument("project")
    binding.add_argument("workspace")
    binding.set_defaults(action=bind)
    opts = vars(parser.parse_args())
    if opts["work"].resolve().is_relative_to(ROOT.parents[1]):
        parser.error("Use a private output folder outside this checkout.")
    opts.pop("action")(**opts)

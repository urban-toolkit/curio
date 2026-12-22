"""Optional private Tile2Net baselines, keyed by the orthophoto's pixel and mask digest."""

from hashlib import file_digest
import json
from pathlib import Path
from shutil import copyfile

from .segmentation import MODEL_SHA256, _rgb_bands, _source_provenance, _tile_plan, _verified_model, recipe_digest
from .tiles import opened
from .topology import TOPOLOGY_COMMIT

__all__ = []

TABLES = ("coverage", "sidewalk_polygons", "crossing_polygons", "pedestrian_network", "pedestrian_network_map")
RASTERS = ("classes", "confidence")
OUTPUTS = tuple(f"{name}.parquet" for name in TABLES) + tuple(f"tile2net-{name}.tif" for name in RASTERS)


def _hashes(folder):
    hashes = {}
    for filename in OUTPUTS:
        with (folder / filename).open("rb") as stream:
            hashes[filename] = file_digest(stream, "sha256").hexdigest()
    return hashes


def _check_baseline(baseline):
    recipe = baseline["recipe"]
    if (recipe_digest(recipe) != baseline["run_id"]
            or recipe["inference"]["weights_sha256"] != MODEL_SHA256
            or recipe["topology"]["tile2net_commit"] != TOPOLOGY_COMMIT):
        raise ValueError("The prepared baseline does not match the recorded Tile2Net recipe.")


def write_receipt(folder):
    """Bind the eight outputs and their recipe before any private packaging."""
    baseline = json.loads((folder / "baseline.json").read_text())
    _check_baseline(baseline)
    receipt = {"run": baseline["run_id"], "sha256": _hashes(folder)}
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")


def verify(folder):
    baseline = json.loads((folder / "baseline.json").read_text())
    _check_baseline(baseline)
    receipt = json.loads((folder / "receipt.json").read_text())
    if receipt != {"run": baseline["run_id"], "sha256": _hashes(folder)}:
        raise ValueError("The prepared Tile2Net output files have changed.")
    return baseline


def restore(directory, image, model_path, output_file):
    """Restore only the baseline produced for this exact RGB image, mask and grid."""
    import geopandas as gpd
    import pandas as pd
    import rasterio

    with opened(image) as (photo, tiles):
        _verified_model(model_path)
        bounds = _tile_plan(photo, city=True, tiles=tiles)
        source = _source_provenance(photo, _rgb_bands(photo), tiles)
    folder = Path(directory) / source["sha256"]
    if not folder.is_dir():
        if tiles is not None:
            raise ValueError("No prepared baseline for these tiles. Name the tiles it was prepared from.")
        raise ValueError("No prepared baseline for this image. Choose the GeoTIFF it was prepared from.")
    baseline = verify(folder)
    recipe = baseline["recipe"]
    if tiles is not None:
        # An account names its photo of the same tiles in its own way.
        recipe = {**recipe, "imagery": {**recipe["imagery"], "source": source["source"]}}
    if source != recipe["imagery"] or list(bounds) != recipe["grid"]["tile_bounds"]:
        raise ValueError("Use the same source imagery and grid as the prepared baseline.")
    layers = {key: gpd.read_parquet(folder / f"{key}.parquet") for key in TABLES}
    layers["provenance"] = pd.DataFrame([{
        "run_id": baseline["run_id"], "recipe": json.dumps(recipe, sort_keys=True, allow_nan=False),
    }])
    paths = {}
    for key in RASTERS:
        filename = f"tile2net-{key}.tif"
        paths[key] = copyfile(folder / filename, output_file(filename))
    print("Restored the verified local Tile2Net baseline", baseline["run_id"])
    return {**layers, **{k: rasterio.open(p) for k, p in paths.items()}}

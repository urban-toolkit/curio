"""Write local XYZ tiles for one city workflow from the packet's own GeoTIFF."""

import argparse
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
import rasterio
from rasterio.windows import Window

from cities import CITIES, GRIDS, tile_bounds
from prepare_packet import ROOT
from curio_tile2net_reference.segmentation import _rgb_bands, _source_provenance


def write_tiles(city, image, packet, page):
    """Match the packet and prevent imagery being written into the source checkout."""
    destination = (page / "sidewalk-imagery" / city).resolve()
    if destination.is_relative_to(ROOT.parents[1]):
        raise ValueError("Keep private imagery outside the Curio checkout.")
    baseline = json.loads((packet / "baseline.json").read_text())
    provenance = json.loads((packet / "candidate-provenance.json").read_text())
    bounds = tile_bounds(city)
    recipe = baseline["recipe"]
    if (
        baseline["run_id"] != provenance["baselineRunId"]
        or recipe["grid"]["tile_bounds"] != bounds
        or recipe["grid"]["zoom"] != 19
    ):
        raise ValueError("Use the matching city, review packet and Tile2Net baseline.")

    x, y, right, bottom = bounds
    with rasterio.open(image) as src:
        bands = _rgb_bands(src)
        step = 2 * math.pi * 6378137 / 2**27
        grid = rasterio.transform.from_origin(
            (x - 2**18) * 256 * step, (2**18 - y) * 256 * step, step, step
        )
        if (
            src.crs != rasterio.CRS.from_epsg(3857)
            or not src.transform.almost_equals(grid)
            or src.width != (right - x) * 256
            or src.height != (bottom - y) * 256
            or _source_provenance(src, bands)["sha256"] != recipe["imagery"]["sha256"]
        ):
            raise ValueError("Use the original aligned RGB GeoTIFF for this packet.")
        if destination.exists():
            raise FileExistsError(destination)
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as scratch:
            stage = Path(scratch) / city
            _pyramid(src, bands, bounds, GRIDS[city][2], stage)
            stage.rename(destination)
    return destination


def _pyramid(src, bands, bounds, expected, destination):
    """Stream covered tiles and coarsen their masks without filling imagery gaps."""

    def tile(z, i, j):
        return destination / str(z) / str(i) / f"{j}.png"

    def save(z, i, j, picture):
        path = tile(z, i, j)
        path.parent.mkdir(exist_ok=True, parents=True)
        picture.save(path, compress_level=1)

    x, y, right, bottom = bounds
    levels = set()
    for j in range(y, bottom):
        for i in range(x, right):
            window = Window((i - x) * 256, (j - y) * 256, 256, 256)
            mask = src.dataset_mask(window=window)
            if not mask.any():
                continue
            picture = Image.fromarray(src.read(bands, window=window).transpose(1, 2, 0))
            picture.putalpha(Image.fromarray(mask))
            save(19, i, j, picture)
            levels.add((i, j))
    if len(levels) != expected:
        raise ValueError(
            f"Expected {expected} tiles with imagery, found {len(levels)}."
        )

    for z in range(18, 11, -1):
        parents = {(i // 2, j // 2) for i, j in levels}
        for i, j in sorted(parents):
            picture = Image.new("RGBA", (512, 512))
            for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
                child = (2 * i + dx, 2 * j + dy)
                if child in levels:
                    with Image.open(tile(z + 1, *child)) as part:
                        picture.paste(part, (dx * 256, dy * 256))
            save(z, i, j, picture.resize((256, 256), Image.Resampling.BOX))
        levels = parents


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("city", choices=CITIES)
    for field in ("image", "packet", "page"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    print(write_tiles(args.city, args.image, args.packet, args.page))

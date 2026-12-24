"""Records what Tile2Net's model says of an area of a photo, or records it again
once the package runs another model:

1. In a Curio with the model's weights, make a dataflow of four nodes, one below
   the other: a Data Loading of the photo; Extract Sidewalks, its tiles named by
   their windows (``curio_load_tiles(input_0, tiles=["17/33632/48718", ...],
   zoom=19, most=...)``); a Python Computation with the code in
   ``recording_node.txt``; and a Data Export. Run it, and press **Download**.
2. See that a run of the tests has tiles to read in every window
   (``PhotoService.of_a_run``): its 16 of zoom 19 come with Curio, or its tile
   of zoom 17 is recorded. ``scripts/record_discovery_fixtures.py`` keeps both.
3. Run this with the area's name, the photo's source in ``discovery/`` and the
   file, which writes the area's zip here::

       python -m utk_curio.backend.tests._support.tile2net_answers.record \\
           south-loop source.cookcounty.aerial-imagery-2025@1 windows.csv
"""

from __future__ import annotations

import base64
import io
import sys
import zipfile
from pathlib import Path

import pandas as pd
from PIL import Image

from utk_curio.backend.tests._support.tile2net_answers import HERE
from utk_curio.backend.tests.test_frontend.utils.photos import PhotoService
from utk_curio.common.tile_grid import tiles_of_ids


def small(photo: PhotoService, window: str) -> bytes:
    """The picture of *window* that a run of the tests reads of *photo*, 16
    tiles of zoom 19, in 16 by 16 pixels, as a PNG."""
    whole = Image.new("RGB", (1024, 1024))
    for tile in tiles_of_ids([window], 19).listed(16):
        picture, _ext = photo.of_a_run(tile)
        whole.paste(Image.open(io.BytesIO(picture)).convert("RGB"), (tile.x % 4 * 256, tile.y % 4 * 256))
    held = io.BytesIO()
    whole.resize((16, 16), Image.BOX).save(held, "PNG", optimize=True)
    return held.getvalue()


def pack(path: Path, source: str, answers: str | Path) -> None:
    """Writes an area's zip at *path* from the CSV *answers*, a row a window, with
    the picture of each window from the photo of *source* (:func:`small`)."""
    photo = PhotoService(source)
    with zipfile.ZipFile(path, "w") as kept:
        kept.comment = source.encode("utf-8")
        for row in pd.read_csv(answers).itertuples():
            parts = {
                "photo": small(photo, row.window), "classes": base64.b64decode(row.classes),
                "confidence": base64.b64decode(row.confidence),
            }
            for part, png in parts.items():
                kept.writestr(zipfile.ZipInfo(f"{row.window}/{part}.png"), png)


if __name__ == "__main__":
    area, photos_source, windows = sys.argv[1:]
    pack(HERE / f"{area}.zip", photos_source, windows)

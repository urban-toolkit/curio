"""Records what Tile2Net's model says of an area of a photo, or records it again
once the package runs another model:

1. In a Curio with the model's weights, make a dataflow of four nodes, one below
   the other: a Data Loading of the photo; Extract Sidewalks, its tiles named by
   their windows (``curio_load_tiles(input_0, tiles=["17/33632/48718", ...],
   zoom=19, most=...)``); a Python Computation with the code in
   ``recording_node.txt``; and a Data Export. Run it, and press **Download**.
2. See that the photo's tiles of zoom 17 are recorded for every window, in the
   sets ``scripts/record_discovery_fixtures.py`` reads.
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
from utk_curio.common.tile_grid import tile_of_id


def small(picture: bytes) -> bytes:
    """*picture*, a tile's, in 16 by 16 pixels, as a PNG."""
    held = io.BytesIO()
    Image.open(io.BytesIO(picture)).convert("RGB").resize((16, 16), Image.BOX).save(held, "PNG", optimize=True)
    return held.getvalue()


def pack(path: Path, source: str, answers: str | Path) -> None:
    """Writes an area's zip at *path* from the CSV *answers*, a row a window, with
    the picture of each window from the tiles recorded of the photo of *source*."""
    photo = PhotoService(source)
    with zipfile.ZipFile(path, "w") as kept:
        kept.comment = source.encode("utf-8")
        for row in pd.read_csv(answers).itertuples():
            picture, _kind = photo.picture(tile_of_id(row.window))
            parts = {
                "photo": small(picture), "classes": base64.b64decode(row.classes),
                "confidence": base64.b64decode(row.confidence),
            }
            for part, png in parts.items():
                kept.writestr(zipfile.ZipInfo(f"{row.window}/{part}.png"), png)


if __name__ == "__main__":
    area, photos_source, windows = sys.argv[1:]
    pack(HERE / f"{area}.zip", photos_source, windows)

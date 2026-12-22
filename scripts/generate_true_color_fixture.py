"""Generate the true color GeoTIFFs an Autark map draws in its e2e test.

    python scripts/generate_true_color_fixture.py

Both have the form of the GeoTIFFs a request source of orthophotos hands on:
three bands of bytes read as red, green and blue (PHOTOMETRIC=RGB), LZW
compression, no nodata value and no alpha band, in UTM zone 16N (EPSG:32616).
Their pixels are synthetic, 10 m each, 52 across and 36 down, over the Chicago
Loop:

- ``autark_true_color_utm16n.tif``, an image of four colors, one to each
  quarter (``TRUE_COLOR_QUARTERS``), which a map draws in true color through
  ``rgbBands``;
- ``autark_class_colors_utm16n.tif``, an image of three class colors
  (``CLASS_QUARTERS``), which a map decodes into the classes its
  ``colorMapDomain`` names by their ``colorMapCategoryColors``.

A size of 52 by 36 under ``maxRasterCells`` 800 is resampled to 33 by 23 cells,
1.58 and 1.57 pixels a cell, so geotiff.js's bilinear resampling blends the
cells that straddle the middle of each axis, and nearest keeps every cell one
of the image's colors (test_frontend/test_autark_true_color_e2e.py).
"""
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

WIDTH, HEIGHT = 52, 36
#: The north-west corner, in metres of UTM zone 16N, and the size of a pixel.
WEST, NORTH, PIXEL = 447000.0, 4637000.0, 10.0
CRS = "EPSG:32616"
#: Each quarter's color, north-west, north-east, south-west, south-east.
TRUE_COLOR_QUARTERS = ((200, 40, 40), (40, 160, 70), (40, 70, 200), (230, 160, 30))
#: Each quarter's class color: water, park, road, park.
CLASS_QUARTERS = ((31, 120, 180), (51, 160, 44), (227, 26, 28), (51, 160, 44))

DATA = Path(__file__).resolve().parents[1] / "utk_curio" / "backend" / "tests" / "test_frontend" / "data"


def quarters(colors) -> np.ndarray:
    """The three bands of an image whose quarters are *colors*, north row first."""
    bands = np.zeros((3, HEIGHT, WIDTH), dtype=np.uint8)
    for index, color in enumerate(colors):
        rows = slice(0, HEIGHT // 2) if index < 2 else slice(HEIGHT // 2, HEIGHT)
        columns = slice(0, WIDTH // 2) if index % 2 == 0 else slice(WIDTH // 2, WIDTH)
        for band, value in enumerate(color):
            bands[band, rows, columns] = value
    return bands


def write(name: str, bands: np.ndarray) -> None:
    path = DATA / name
    with rasterio.open(
        path, "w", driver="GTiff", width=WIDTH, height=HEIGHT, count=3, dtype="uint8", crs=CRS,
        transform=from_origin(WEST, NORTH, PIXEL, PIXEL), compress="lzw", photometric="RGB",
    ) as image:
        image.write(bands)
    print(f"wrote {path}")


write("autark_true_color_utm16n.tif", quarters(TRUE_COLOR_QUARTERS))
write("autark_class_colors_utm16n.tif", quarters(CLASS_QUARTERS))

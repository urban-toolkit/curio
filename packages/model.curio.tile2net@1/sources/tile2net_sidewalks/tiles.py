"""The map tiles a node's code names, read as one photo on Tile2Net's own grid.

``curio_load_tiles`` gives a table of one row per tile, with the file this run
reads its picture from. :func:`opened` joins those pictures into one GDAL
virtual raster, which is read as an open GeoTIFF of the same pixels is. It is a
text that names the pictures, and no file. The pictures are there only while
the node runs, so the raster is closed before a function returns, and nothing a
function returns names it.

The raster is made of whole windows of 4 by 4 tiles and starts on a tile of
zoom 17, so each window is one such tile. The tiles may lie apart: a window
counts when it holds a tile with a picture, and only those windows are run,
held to a run's limit and read for the photo's digest.
"""

from contextlib import contextmanager
import math
import os
from typing import NamedTuple
import warnings
from xml.sax.saxutils import escape

import pandas as pd
import rasterio
from rasterio.enums import ColorInterp
from rasterio.errors import NotGeoreferencedWarning, RasterioError

from . import segmentation as seg

__all__ = []

#: What is read of a table's row: its tile's place on the grid, then the file of its picture.
PLACE = ["tile_x", "tile_y", "zoom"]
FILE = "path"
#: The bands of a picture Tile2Net reads. An alpha band may follow them.
RGB = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
#: The raster's bands, each with the band of a picture it is made of. The mask of
#: a picture's first band is its alpha band, or 255 all over where it has none.
BANDS = (("Red", "1"), ("Green", "2"), ("Blue", "3"), ("Alpha", "mask,1"))


class Picture(NamedTuple):
    """The file of a tile's picture, its size, and that of the blocks it is read in, all in pixels."""

    path: str
    width: int
    height: int
    block_width: int
    block_height: int


@contextmanager
def opened(photo):
    """The open raster *photo* is read as, and its :class:`Tiles`.

    A table is read as map tiles, and their raster is closed when the block
    ends, whether it raises or not. Anything else is given as it is, with None:
    an open GeoTIFF, which stays open.
    """
    if not isinstance(photo, pd.DataFrame):
        yield photo, None
        return
    # Without this, GDAL lists the folder of each file it opens, to find what
    # goes with it, and all of a run's pictures lie in one folder.
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        tiles = Tiles(photo)
        with rasterio.open(tiles.raster_text()) as raster:
            yield raster, tiles


def window_of(tile):
    """The northwest tile of the window *tile* is in, each as its column and row."""
    return tuple(number - number % seg.STITCH_STEP for number in tile)


class Tiles:
    """The tiles of a table, on Tile2Net's grid.

    - ``pictures``: each tile, by its column and row, with its
      :class:`Picture`, or None where there is no photo. They come window by
      window, in the order a GeoTIFF's tiles do.
    - ``bounds``: the first and the last column and row of the box they lie in,
      in whole windows, as ``_tile_plan`` gives them for a GeoTIFF.
    - ``windows``: the northwest tile of each window that counts, in order.
    - ``photo``: the id of the dataset they are of.
    """

    def __init__(self, table):
        files = _files(table)
        if not files:
            raise ValueError(seg.NO_COVERAGE)
        with warnings.catch_warnings():
            # A tile's numbers say where it lies, and its picture need not.
            warnings.simplefilter("ignore", NotGeoreferencedWarning)
            self.pictures = {
                tile: _picture(files[tile], tile) if files[tile] else None
                for tile in sorted(files, key=lambda tile: (window_of(tile), tile))
            }
        columns, rows = zip(*map(window_of, self.pictures))
        self.bounds = min(columns), min(rows), max(columns) + seg.STITCH_STEP, max(rows) + seg.STITCH_STEP
        self.windows = tuple(dict.fromkeys(window_of(tile) for tile, picture in self.pictures.items() if picture))
        names = {name for name in table.get("dataset_id", ()) if isinstance(name, str)}
        self.photo = ", ".join(sorted(names)) or None

    def plan(self, most=None):
        """``bounds``, of tiles a run may read: at most *most* windows, or any
        number when it is None, in a box no larger than its rasters may be."""
        x0, y0, x1, y1 = self.bounds
        box = (x1 - x0) * (y1 - y0) // seg.STITCH_STEP**2
        largest = seg.MAX_CITY_BATCHES * seg.MAX_CONTEXTS
        if box > largest:
            # The farther from the equator, the less ground a tile covers.
            north = seg.WORLD_HALF_WIDTH - (y0 + y1) / 2 * seg.TILE_SPAN
            side = seg.STITCH_STEP * seg.TILE_SPAN / math.cosh(math.pi * north / seg.WORLD_HALF_WIDTH) / 1000
            raise ValueError(
                f"The selected tiles lie in a box of {box:,} Tile2Net windows, and this node reads a box of at most "
                f"{largest:,}, about {largest * side**2:,.0f} km². Select tiles closer together."
            )
        if not self.windows:
            raise ValueError(seg.NO_COVERAGE)
        if most is not None and len(self.windows) > most:
            raise ValueError(
                f"The selected tiles fall in {len(self.windows):,} Tile2Net windows of 4 by 4 tiles, and this run "
                f"reads at most {most:,}. Select tiles closer together, or raise Maximum windows per run."
            )
        return self.bounds

    def part_windows_note(self, part):
        """What a run says when *part* of the windows that count draw nothing, for want of pictures."""
        which = "the one window draws"
        if len(self.windows) > 1:
            which = f"{part:,} of the {len(self.windows):,} windows {'draws' if part == 1 else 'draw'}"
        return (f"Tile2Net note: {which} no polygon and no line, because more than a quarter of "
                f"{'it' if part == 1 else 'each'} has no picture. A window is one tile of zoom 17: name at least 12 of "
                "its 16 tiles.")

    def raster_text(self):
        """The virtual raster of the pictures: red, green, blue, and an alpha
        band that is 0 wherever there is no photo."""
        x0, y0, x1, y1 = self.bounds
        a, b, c, d, e, f = tuple(seg.grid_transform(x0, y0))[:6]
        shown = [(picture, (x - x0) * seg.TILE_PIXELS, (y - y0) * seg.TILE_PIXELS)
                 for (x, y), picture in self.pictures.items() if picture]
        bands = "".join(
            f'<VRTRasterBand dataType="Byte" band="{number}"><ColorInterp>{color}</ColorInterp>'
            f'{"".join(_source(picture, band, left, top) for picture, left, top in shown)}</VRTRasterBand>'
            for number, (color, band) in enumerate(BANDS, start=1)
        )
        return (f'<VRTDataset rasterXSize="{(x1 - x0) * seg.TILE_PIXELS}" rasterYSize="{(y1 - y0) * seg.TILE_PIXELS}">'
                f"<SRS>{seg.GRID_CRS}</SRS>"
                f'<GeoTransform>{", ".join(map(repr, (c, a, b, f, d, e)))}</GeoTransform>{bands}</VRTDataset>')


def _files(table):
    """The file of each tile's picture, or None where the table names none, by the tile's column and row."""
    if not {*PLACE, FILE} <= set(table.columns) or table[PLACE].isna().any(axis=None):
        raise ValueError("Tile2Net reads an RGB GeoTIFF, or the tiles curio_load_tiles gives, and this table is "
                         "neither. Pass the input through curio_load_tiles first, as this node's code does when it "
                         "is new.")
    other = [zoom for zoom in table["zoom"] if zoom != seg.ZOOM]
    if other:
        raise ValueError(f"Tile2Net reads tiles of zoom {seg.ZOOM}, and these are of zoom {other[0]}. "
                         f"Write zoom={seg.ZOOM} in curio_load_tiles.")
    files = {}
    for x, y, path in zip(table["tile_x"], table["tile_y"], table[FILE]):
        tile = int(x), int(y)
        files[tile] = files.get(tile) or (path if isinstance(path, str) else None)
    return files


def _picture(path, tile):
    """The picture of *tile* in the file at *path*, or None when no photo is on it.

    A service may answer for a tile that is off its photo with a picture all the
    same: one that is transparent all over, or of one color. So a picture is a
    photo when two of its pixels that can be seen differ.
    """
    try:
        with rasterio.open(path) as picture:
            if tuple(picture.colorinterp) in (RGB, (*RGB, ColorInterp.alpha)) and set(picture.dtypes) == {"uint8"}:
                rgb, seen = picture.read((1, 2, 3)), picture.dataset_mask() > 0
                first = rgb.reshape(3, -1)[:, seen.argmax()]
                if not (seen & (rgb != first[:, None, None])).any():
                    return None
                block_height, block_width = picture.block_shapes[0]
                return Picture(path, picture.width, picture.height, block_width, block_height)
    except RasterioError:
        if not os.path.isfile(path):
            raise ValueError("The pictures of these tiles are gone: they are there only while the node that named them "
                             "runs. Give this node the photo itself, and name the tiles in its own curio_load_tiles."
                             ) from None
    raise ValueError(f"Tile {seg.ZOOM}/{tile[0]}/{tile[1]} is no 8-bit picture with red, green and blue, which "
                     "Tile2Net reads.")


def _source(picture, band, left, top):
    """A picture's *band* in the virtual raster, from *left* and *top* on. One
    that is not 256 pixels wide is read as one that is, by its averages."""
    side = seg.TILE_PIXELS
    tag = "<SimpleSource>" if picture.width == picture.height == side else '<SimpleSource resampling="average">'
    return (f'{tag}<SourceFilename relativeToVRT="0">{escape(picture.path)}</SourceFilename>'
            f"<SourceBand>{band}</SourceBand>"
            f'<SourceProperties RasterXSize="{picture.width}" RasterYSize="{picture.height}" DataType="Byte" '
            f'BlockXSize="{picture.block_width}" BlockYSize="{picture.block_height}"/>'
            f'<SrcRect xOff="0" yOff="0" xSize="{picture.width}" ySize="{picture.height}"/>'
            f'<DstRect xOff="{left}" yOff="{top}" xSize="{side}" ySize="{side}"/></SimpleSource>')

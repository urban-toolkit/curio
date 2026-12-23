"""Map tiles as they are drawn: their places on the grid web maps share
(``common/map_tiles.py``), what they are drawn from
(``util/map_tile_source.py``), and the reads that open it, make its levels and
draw a block of tiles (``reads/map_tiles.py``).

- A raster's cells are drawn where they lie, in the colors of its bands, and
  what has no data, or lies outside it, is see-through.
- A source over 2048 cells on a side is drawn at a low zoom from smaller copies
  of it, its raster's own or ones made for it, and nothing of it is written to.
- What cannot be drawn is refused in words that read after "input_0 cannot be
  drawn: ". Cells that cannot be read are never drawn as cells with no data.
- A description of a source is taken as data, and names files of this machine's
  disk alone.

The reads run in this process, as with isolation off, on small rasters the
tests write. ``test_map_tile_collections.py`` draws a collection's files, and
``test_map_tile_routes.py`` makes the same reads through the sandbox's routes,
and in children of their own. What this change adds is imported by each test, so
a checkout without it fails each on its own.
"""
from __future__ import annotations

import io
import json
import math
import os
import tempfile
from pathlib import Path

import numpy as np
import pytest

#: The zoom whose pixels are as long as the cells of the tests' rasters, and
#: the tile there whose north-west corner is theirs, the first of its block.
ZOOM, CORNER = 14, (4200, 6088)

NAN = float("nan")


@pytest.fixture(autouse=True)
def reads_in_this_process(monkeypatch):
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)


def _placed(at=(0, 0), cell=1.0):
    """The transform of cells *cell* pixels of zoom :data:`ZOOM` long, the
    first at the pixel *at* (column, row) of the tile :data:`CORNER`."""
    from rasterio.transform import from_origin

    from utk_curio.common import map_tiles

    side = map_tiles.pixel_side(ZOOM)
    west, _south, _east, north = map_tiles.tile_box(ZOOM, *CORNER)
    return from_origin(west + at[0] * side, north - at[1] * side, cell * side, cell * side)


def _write(path, cells, *, crs="EPSG:3857", transform=None, colors=None, mask=None, levels=(), tags=None, **profile):
    """*path*, a new GeoTIFF of *cells* (bands, rows, columns), placed by
    :func:`_placed` without a *transform*: its bands' *colors*, its *mask*, its
    *tags*, and its own smaller copies, *levels* times smaller, as named."""
    import rasterio
    from rasterio.enums import ColorInterp, Resampling

    count, height, width = cells.shape
    profile = {"tiled": True, "crs": crs, "transform": transform or _placed(), **profile}
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        with rasterio.open(
            path, "w", driver="GTiff", width=width, height=height, count=count, dtype=cells.dtype, **profile,
        ) as out:
            out.write(cells)
            if colors:
                out.colorinterp = [ColorInterp[color] for color in colors]
            if mask is not None:
                out.write_mask(mask)
            if tags:
                out.update_tags(**tags)
        if levels:
            with rasterio.open(path, "r+") as again:
                again.build_overviews(list(levels), Resampling.average)
    return Path(path)


def _flat(*values, dtype="uint8", side=256):
    """Bands of *side* by *side* cells, each of one of *values*."""
    return np.stack([np.full((side, side), value, dtype) for value in values])


def _as(form, path, **options):
    """The GeoTIFF at *path*, or, for the *form* ``jp2``, the same cells as a
    JPEG 2000 file beside it, in tiles of 256 cells on a side, written with
    GDAL's creation *options* too."""
    if form == "tif":
        return path
    import rasterio.shutil

    made = path.with_suffix(".jp2")
    lossless = {"QUALITY": 100, "REVERSIBLE": "YES"}
    rasterio.shutil.copy(
        str(path), str(made), driver="JP2OpenJPEG", BLOCKXSIZE=256, BLOCKYSIZE=256, **lossless, **options,
    )
    return made


def _naming(path, other, item="OVERVIEW_FILE"):
    """The raster at *path*, whose tags now name the file *other* as the one its
    smaller copies are in: the *item* of the domain ``OVERVIEWS``, which GDAL
    looks for whatever its letters' case. Write it no more after this: GDAL
    removes the file a raster's tags name with the raster."""
    import rasterio

    with rasterio.open(path, "r+") as again:
        again.update_tags(ns="OVERVIEWS", **{item: str(other)})
    return path


@pytest.fixture
def gdals_own_threads(monkeypatch):
    """Have GDAL decode the tiles of a JPEG 2000 file in threads of its own on
    any machine, as it does on one of several CPUs. It tells rasterio of no error
    it meets there."""
    monkeypatch.setenv("GDAL_NUM_THREADS", "4")


@pytest.fixture
def gdal_remembers(tmp_path, monkeypatch):
    """Have GDAL remember, for each VRT of this process, a file it could not
    open: it then tells a VRT that reads the file later that it does not open,
    with no error. Else it does so once a VRT that reads a VRT was read, or while
    any is open, for a VRT that lies in memory where the first did."""
    import rasterio
    import rasterio.shutil

    monkeypatch.setenv("VRT_SHARED_SOURCE", "NO")
    held = tmp_path / "held.vrt"
    rasterio.shutil.copy(str(_write(tmp_path / "held.tif", _flat(7))), str(held), driver="VRT")
    with rasterio.open(held) as dataset:
        dataset.read()
        yield


def _read(kind, values, options, work):
    """The answer of the read *kind* in a new folder of *work*, as the server
    has it, and the path of each file it made, by its name."""
    from utk_curio.sandbox.reads.kinds import KINDS

    folder = tempfile.mkdtemp(dir=work)
    answer, files = KINDS[kind](values, options, folder)
    return json.loads(json.dumps(answer)), {name: os.path.join(folder, name) for name, _type in files}


def _opened(path, work):
    """What the raster at *path*, opened as a read opens one, is to a map, as
    the first read answers."""
    from utk_curio.sandbox.reads import geo_open

    with geo_open.raster(path) as dataset:
        return _read("map_tiles.open", [dataset], {"part": None, "name": "it"}, work)[0]


class Drawn:
    """The map tiles of *source*, a description a read answered, drawn by the
    reads the server makes, from *raster* when it is one."""

    def __init__(self, source, work, raster=None):
        from utk_curio.sandbox.util import map_tile_source

        self.source, self.work = map_tile_source.checked(source), work
        self.files = {} if raster is None else {"raster": str(raster)}
        #: Each tile the last block held something for.
        self.drawn = None

    @classmethod
    def of(cls, path, work):
        """Those of the raster at *path*, with the levels it needs made."""
        return cls(_opened(path, work)["source"], work, path).ready()

    def ready(self):
        """This, with its levels made when it needs some."""
        from utk_curio.sandbox.util import map_tile_source

        if map_tile_source.needs_levels(self.source["width"], self.source["height"], self.source["own"]):
            made, files = _read("map_tiles.overviews", self._values(), {}, self.work)
            self.source.update(built=made["built"], range=made["range"])
            self.files["overviews"] = files["overviews.tif"]
        return self

    def _values(self):
        described = os.path.join(tempfile.mkdtemp(dir=self.work), "source.json")
        with open(described, "w", encoding="utf-8") as handle:
            json.dump(self.source, handle)
        return [described, *self.files.values()]

    def block(self, z, x, y, columns=1, rows=1):
        """The pixels of the *columns* by *rows* tiles from *z*/*x*/*y* on,
        drawn by one read: red, green, blue and alpha."""
        from PIL import Image

        places = {name: place for place, name in enumerate(self.files, start=1)}
        asked = {"z": z, "x": x, "y": y, "columns": columns, "rows": rows, **places}
        answer, files = _read("map_tiles.block", self._values(), asked, self.work)
        self.drawn = answer["drawn"]
        assert sorted(files) == sorted(f"{column}-{row}.webp" for column, row in self.drawn)
        pixels = np.zeros((rows * 256, columns * 256, 4), "uint8")
        for column, row in self.drawn:
            left, top = (column - x) * 256, (row - y) * 256
            with Image.open(files[f"{column}-{row}.webp"]) as picture:
                assert (picture.format, picture.size) == ("WEBP", (256, 256))
                pixels[top:top + 256, left:left + 256] = np.asarray(picture.convert("RGBA"))
        return pixels

    def pixels(self, z, width, height):
        """The *width* by *height* pixels of zoom *z* from the corner the
        tests' rasters start at."""
        left, top = (int(place * 256 * 2.0 ** (z - ZOOM)) for place in CORNER)
        columns, rows = ((start % 256 + length - 1) // 256 + 1 for start, length in ((left, width), (top, height)))
        pixels = self.block(z, left // 256, top // 256, columns, rows)
        return pixels[top % 256:, left % 256:][:height, :width]


def _apart(pixels, color):
    """The largest difference of a color of *pixels* from *color*."""
    colors = pixels.reshape(-1, 4)[:, :3].astype(int)
    assert len(colors), "no pixel to compare"
    return int(np.abs(colors - np.array(color)).max())


def _refusal(read):
    """The status, the code and the words *read* is refused in, which read
    after "input_0 cannot be drawn: "."""
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util.rasters import RasterRefused

    with pytest.raises((RasterRefused, ReadRefused)) as refused:
        read()
    words = str(refused.value)
    assert not words[0].isupper() and not words.endswith("."), words
    return refused.value.status, refused.value.code, words


# -- the grid ------------------------------------------------------------------

def test_a_tile_lies_where_web_maps_have_it():
    """The box of the tile 10/486/332 and its north-west corner, as the
    mercantile library gives them, and the whole square at zoom 0."""
    from utk_curio.common import map_tiles

    box = (-1017529.7205322663, 7005300.768279833, -978393.962050256, 7044436.526761846)
    assert map_tiles.tile_box(10, 486, 332) == pytest.approx(box, abs=1e-6)
    assert map_tiles.web_position(-9.140625, 53.33087298301705) == pytest.approx((box[0], box[3]), abs=1e-6)
    half = map_tiles.HALF_SIDE
    assert map_tiles.tile_box(0, 0, 0) == (-half, -half, half, half)


@pytest.mark.parametrize("tile, block", [
    ((0, 0, 0), (0, 0, 1, 1)), ((1, 1, 0), (0, 0, 2, 2)), ((2, 3, 1), (0, 0, 4, 4)),
    ((10, 484, 332), (484, 332, 4, 4)), ((10, 487, 335), (484, 332, 4, 4)), ((10, 488, 331), (488, 328, 4, 4)),
])
def test_a_tile_is_read_in_the_block_it_lies_in(tile, block):
    """Four tiles on a side, from a multiple of four each way, or every tile
    of zooms 0 and 1. A block's box is its tiles'."""
    from utk_curio.common import map_tiles

    assert map_tiles.block_of(*tile) == block
    z, (x, y, columns, rows) = tile[0], block
    boxes = [map_tiles.tile_box(z, x + column, y + row) for column in range(columns) for row in range(rows)]
    assert map_tiles.tile_box(*tile) in boxes
    wests, souths, easts, norths = zip(*boxes)
    assert map_tiles.tile_box(z, *block) == pytest.approx((min(wests), min(souths), max(easts), max(norths)))


@pytest.mark.parametrize("tile, there", [
    ((0, 0, 0), True), ((3, 7, 7), True), ((24, 2 ** 24 - 1, 0), True),
    ((25, 0, 0), False), ((-1, 0, 0), False), ((3, 8, 0), False), ((3, 0, 8), False), ((3, -1, 0), False),
    ((3, 0, -1), False), ((3, True, 0), False), ((3, 1.0, 0), False), (("3", 0, 0), False), ((None, 0, 0), False),
])
def test_the_grid_has_the_tiles_of_zooms_0_to_24(tile, there):
    from utk_curio.common import map_tiles

    assert map_tiles.on_the_grid(*tile) is there


def test_a_tile_meets_what_it_shows_some_of():
    """What lies within one tile is in no other of its zoom."""
    from utk_curio.common import map_tiles

    west, south, east, north = map_tiles.tile_box(10, 486, 332)
    bounds = west + 1, south + 1, east - 1, north - 1
    met = [(x, y) for x in range(485, 488) for y in range(331, 334) if map_tiles.meets(bounds, 10, x, y)]
    assert met == [(486, 332)]
    assert map_tiles.meets(bounds, 0, 0, 0) and map_tiles.meets(bounds, 12, 486 * 4 + 3, 332 * 4 + 3)
    assert not map_tiles.meets(bounds, 12, 487 * 4, 332 * 4)


@pytest.mark.parametrize("cell, zoom", [
    (156543.034, 1), (9.5546, 15), (9.5546 * 1.3, 15), (9.5546 / 1.3, 15), (0.403, 20), (1e-6, 24), (1e9, 0),
])
def test_the_deepest_zoom_is_one_past_the_one_whose_pixels_are_a_cell(cell, zoom):
    """0.403 meters is a 0.3 meter cell of an orthophoto of Chicago there."""
    from utk_curio.common import map_tiles

    assert map_tiles.deepest_zoom(cell) == zoom


@pytest.mark.parametrize("box, degrees", [
    ((-88, 41, -87, 42), [-88, 41, -87, 42]),
    # Web maps end at 85 degrees, and a box past the antimeridian is taken around the world.
    ((-180, -90, 180, 90), [-180, -85.0511287798066, 180, 85.0511287798066]),
    ((170, 10, -170, 20), [-180, 10, 180, 20]),
])
def test_a_source_has_its_place_within_the_square_web_maps_draw(box, degrees):
    from utk_curio.common import map_tiles
    from utk_curio.sandbox.util import map_tile_source

    found, bounds = map_tile_source.web_place(box)

    assert found == pytest.approx(degrees)
    corners = [*map_tiles.web_position(*degrees[:2]), *map_tiles.web_position(*degrees[2:])]
    assert bounds == pytest.approx(corners)
    assert max(map(abs, bounds)) <= map_tiles.HALF_SIDE


@pytest.mark.parametrize("box, words", [
    ((10, 86, 20, 89), "it lies outside the part of the world a web map draws"),
    ((200, 10, 210, 20), "it lies outside the part of the world a web map draws"),
    ((math.inf, 0, math.inf, 1), "its coordinate system gives it no place on a web map"),
], ids=["north", "east", "nowhere"])
def test_a_source_with_no_place_there_is_refused(box, words):
    from utk_curio.sandbox.util import map_tile_source

    assert _refusal(lambda: map_tile_source.web_place(box)) == (422, "not-placed", words)


# -- a tile's picture ----------------------------------------------------------

def test_pillow_reads_and_writes_the_tiles_format():
    """WebP with an alpha band, which it keeps as it was. The tile with
    nothing in it is one, all see-through."""
    from PIL import Image, features

    from utk_curio.common import map_tiles
    from utk_curio.sandbox.reads.map_tiles import QUALITY

    assert features.check("webp"), "Pillow has no WebP here"
    pixels = np.dstack([*_flat(200, 150, 100), np.arange(65536).reshape(256, 256) % 256]).astype("uint8")
    held = io.BytesIO()
    Image.fromarray(pixels, "RGBA").save(held, "WEBP", quality=QUALITY)
    with Image.open(held) as picture:
        assert Image.MIME[picture.format] == map_tiles.TILE_TYPE
        assert (np.asarray(picture)[..., 3] == pixels[..., 3]).all()
    with Image.open(io.BytesIO(map_tiles.EMPTY_TILE)) as empty:
        assert (empty.format, empty.size) == ("WEBP", (map_tiles.TILE_SIZE, map_tiles.TILE_SIZE))
        assert not np.asarray(empty.convert("RGBA"))[..., 3].any()


# -- where cells are drawn -----------------------------------------------------

def test_a_block_shows_the_cells_under_it_and_nothing_outside_them(tmp_path):
    """A raster of four colors, its corner in the middle of a tile: each pixel
    of its block is the cell it covers, and a tile with nothing in it is no
    file."""
    cells = np.zeros((3, 256, 256), "uint8")
    colors = {(0, 0): (220, 30, 30), (0, 1): (30, 200, 30), (1, 0): (30, 30, 210), (1, 1): (240, 240, 240)}
    for (down, across), color in colors.items():
        cells[:, down * 128:(down + 1) * 128, across * 128:(across + 1) * 128] = np.reshape(color, (3, 1, 1))
    shown = Drawn.of(_write(tmp_path / "four.tif", cells, transform=_placed((128, 128))), tmp_path)

    pixels = shown.block(ZOOM, *CORNER, 4, 4)

    there = np.zeros((1024, 1024), "uint8")
    there[128:384, 128:384] = 255
    assert (pixels[..., 3] == there).all()
    for (down, across), color in colors.items():
        # Where two colors meet, a WebP blurs them.
        middle = pixels[136 + down * 128:248 + down * 128, 136 + across * 128:248 + across * 128]
        assert _apart(middle, color) <= 6
    x, y = CORNER
    assert sorted(shown.drawn) == [[x, y], [x, y + 1], [x + 1, y], [x + 1, y + 1]]


@pytest.mark.parametrize("crs, transform", [
    ("EPSG:26916", (10, 0, 445000, 0, -10, 4640000)),
    ("EPSG:4326", (1e-4, 0, -87.7, 0, -1e-4, 41.95)),
    # In feet, in a system with no code, turned by 30 degrees, and with its first row the southernmost.
    ("EPSG:3435", (30, 0, 1150000, 0, -30, 1900000)),
    ("+proj=laea +lat_0=41.9 +lon_0=-87.6 +datum=WGS84 +units=m", (10, 0, -2000, 0, -10, 2000)),
    ("EPSG:26916", (8.660254, 5, 445000, 5, -8.660254, 4640000)),
    ("EPSG:26916", (10, 0, 445000, 0, 10, 4636000)),
], ids=["utm", "degrees", "feet", "no-code", "turned", "south-up"])
def test_a_raster_is_drawn_where_its_coordinate_system_puts_it(tmp_path, crs, transform):
    """A bright mark on a dark raster, at its deepest zoom: bright two cells
    within each of its corners, dark three cells out of each of its sides."""
    import pyproj
    from affine import Affine

    from utk_curio.common import map_tiles

    cells = _flat(40, 40, 40, side=400)
    cells[:, 180:220, 120:160] = 230
    placed = Affine(*transform)
    shown = Drawn.of(_write(tmp_path / "mark.tif", cells, crs=crs, transform=placed), tmp_path)
    zoom = map_tiles.deepest_zoom(shown.source["cell"])
    to_web = pyproj.Transformer.from_crs(crs, "EPSG:3857", always_xy=True)

    def brightness(column, row):
        x, y = to_web.transform(*(placed * (column + 0.5, row + 0.5)))
        side = map_tiles.pixel_side(zoom)
        left, top = (x + map_tiles.HALF_SIDE) / side, (map_tiles.HALF_SIDE - y) / side
        pixel = shown.block(zoom, int(left // 256), int(top // 256))[int(top % 256), int(left % 256)]
        assert pixel[3] == 255
        return int(pixel[0])

    assert min(brightness(*at) for at in ((122, 182), (157, 182), (122, 217), (157, 217))) > 200
    assert max(brightness(*at) for at in ((116, 200), (163, 200), (140, 176), (140, 223))) < 70


def test_a_raster_of_the_whole_world_is_drawn_up_to_the_grids_edges(tmp_path):
    from affine import Affine

    cells = np.full((3, 180, 360), 90, "uint8")
    path = _write(tmp_path / "world.tif", cells, crs="EPSG:4326", transform=Affine(1, 0, -180, 0, -1, 90))
    pixels = Drawn.of(path, tmp_path).block(0, 0, 0)

    assert (pixels[..., 3] == 255).all() and _apart(pixels, (90, 90, 90)) <= 2


# -- in which colors -----------------------------------------------------------

@pytest.mark.parametrize("values, named, bands, drawn", [
    ((210, 120, 40), ["red", "green", "blue"], [1, 2, 3], (210, 120, 40)),
    ((40, 120, 210), ["blue", "green", "red"], [3, 2, 1], (210, 120, 40)),
    ((77, 210, 120, 40), ["undefined", "red", "green", "blue"], [2, 3, 4], (210, 120, 40)),
    ((120,), ["gray"], [1], (120, 120, 120)),
    # Of bands that name no color, the first is gray, or three are red, green and blue.
    ((120, 77), ["gray", "undefined"], [1], (120, 120, 120)),
    ((210, 120, 40, 77, 77), ["gray"] + ["undefined"] * 4, [1, 2, 3], (210, 120, 40)),
], ids=["rgb", "bgr", "after-another", "gray", "two", "five"])
def test_the_bands_drawn_are_the_ones_whose_colors_a_raster_names(tmp_path, values, named, bands, drawn):
    import rasterio

    path = _write(tmp_path / "bands.tif", _flat(*values), colors=named, photometric="MINISBLACK")
    with rasterio.open(path) as dataset:
        assert [color.name for color in dataset.colorinterp] == named
    shown = Drawn.of(path, tmp_path)
    pixels = shown.pixels(ZOOM, 256, 256)

    assert shown.source["bands"] == bands
    assert (pixels[..., 3] == 255).all() and _apart(pixels, drawn) <= 3


@pytest.mark.parametrize("values, drawn", [
    ((120,), (120, 120, 120)), ((210, 120, 40), (210, 120, 40)),
], ids=["gray", "rgb"])
def test_an_alpha_band_is_seen_through_and_is_no_color(tmp_path, values, drawn):
    """Its cells are as see-through as they say, one that is half so too."""
    alpha = np.repeat(np.array([0, 128, 255], "uint8"), 64)[None, None, :].repeat(192, axis=1)
    cells = np.concatenate([_flat(*values, side=192), alpha])
    path = _write(tmp_path / "alpha.tif", cells, alpha="YES", photometric="RGB" if len(values) == 3 else "MINISBLACK")
    pixels = Drawn.of(path, tmp_path).pixels(ZOOM, 192, 192)

    assert [int(pixels[96, column, 3]) for column in (32, 96, 160)] == [0, 128, 255]
    assert _apart(pixels[4:188, 72:188], drawn) <= 6


#: Three values of a band, by the type of its cells, and how they are drawn:
#: as they are when each of them lies from 0 to 255, else from the lowest,
#: black, to the highest, white.
STRETCHED = [
    ("uint8", (10, 100, 200), (10, 100, 200)), ("uint16", (0, 100, 255), (0, 100, 255)),
    ("float64", (0.0, 10.2, 255.0), (0, 10, 255)), ("float32", (7.0, 7.0, 7.0), (7, 7, 7)),
    ("uint16", (1000, 2000, 3000), (0, 128, 255)), ("int16", (-50, 0, 50), (0, 128, 255)),
    ("int8", (-100, 0, 100), (0, 128, 255)), ("float16", (0.0, 500.0, 1000.0), (0, 128, 255)),
    ("float32", (0.0, 100.0, 300.0), (0, 85, 255)), ("int32", (-9, 0, 291), (0, 8, 255)),
    ("uint32", (0, 2 ** 31, 2 ** 32 - 1), (0, 128, 255)), ("int64", (0, 10 ** 12, 2 * 10 ** 12), (0, 128, 255)),
    ("uint64", (0, 10 ** 12, 2 * 10 ** 12), (0, 128, 255)), ("float64", (-1.0, 0.0, 1.0), (0, 128, 255)),
]


@pytest.mark.parametrize("dtype, values, drawn", STRETCHED, ids=[f"{dtype}-{held[2]}" for dtype, held, _ in STRETCHED])
def test_values_past_0_to_255_run_from_black_to_white(tmp_path, dtype, values, drawn):
    from utk_curio.sandbox.util import map_tile_source

    assert {name for name, *_ in STRETCHED} == set(map_tile_source.CELLS), "a type of cells no test draws"
    cells = np.repeat(np.array(values, dtype), 64)[None, None, :].repeat(192, axis=1)
    pixels = Drawn.of(_write(tmp_path / "stripes.tif", cells), tmp_path).pixels(ZOOM, 192, 192)

    for place, value in enumerate(drawn):
        assert _apart(pixels[:, 8 + 64 * place:56 + 64 * place], (value,) * 3) <= 2


def test_two_blocks_give_one_value_one_color(tmp_path):
    """The colors run between the values of the whole raster, and not of a
    block: the lowest lies in the first of two, the highest in the other."""
    cells = np.full((1, 64, 1280), 2000, "uint16")
    cells[:, :, :128], cells[:, :, -128:] = 1000, 3000
    shown = Drawn.of(_write(tmp_path / "wide.tif", cells, transform=_placed((384, 0))), tmp_path)
    (x, y), row = CORNER, 32

    left, right = shown.block(ZOOM, x, y, 4, 1)[row], shown.block(ZOOM, x + 4, y, 4, 1)[row]

    assert [int(left[column, 0]) for column in (448, 1000)] == [0, 128]
    assert [int(right[column, 0]) for column in (24, 576)] == [128, 255]


def test_three_bands_alike_are_drawn_as_one_of_them_alone(tmp_path):
    """The cells of a block are resampled together, however many bands they
    have. GDAL would read a block of three in parts, each resampled by itself."""
    cells = np.random.default_rng(1).integers(1000, 9000, (1, 700, 700), "uint16")
    one, three = (
        Drawn.of(_write(tmp_path / f"{bands}.tif", cells.repeat(bands, axis=0), transform=_placed(cell=0.7)), tmp_path)
        for bands in (1, 3)
    )
    assert (one.source["bands"], three.source["bands"]) == ([1], [1, 2, 3])

    pixels = [shown.block(ZOOM, *CORNER, 4, 4)[:490, :490].astype(int) for shown in (one, three)]

    assert (pixels[0][..., 3] == 255).all()
    assert np.abs(pixels[0] - pixels[1]).max() <= 8


def test_the_colors_of_a_large_raster_run_between_the_values_of_its_coarsest_level(tmp_path, monkeypatch):
    """One of its cells alone is far brighter, and the level's cell it is in
    is a little: a raster read whole has it as its highest value."""
    from utk_curio.sandbox.util import map_tile_source

    cells = _flat(1000, dtype="uint16")
    cells[0, 100, 100] = 65000
    path = _write(tmp_path / "spark.tif", cells)

    assert Drawn.of(path, tmp_path).source["range"] == [1000, 65000]
    monkeypatch.setattr(map_tile_source, "SMALL_SIDE", 128)
    monkeypatch.setattr(map_tile_source, "COARSEST_SIDE", 32)
    assert Drawn.of(path, tmp_path).source["range"] == [1000, 2000]


# -- what has no data ----------------------------------------------------------

@pytest.fixture(params=["cells", "own", "built"])
def levels(request, monkeypatch):
    """What a tile of a low zoom of a raster of 256 cells on a side is read
    from: its cells, its own smaller copies, or those made for it. How many
    times smaller its own are."""
    from utk_curio.sandbox.util import map_tile_source

    if request.param != "cells":
        monkeypatch.setattr(map_tile_source, "SMALL_SIDE", 128)
        monkeypatch.setattr(map_tile_source, "COARSEST_SIDE", 32)
    return request.param, (2, 4) if request.param == "own" else ()


def _read_from(source):
    from utk_curio.sandbox.util import map_tile_source

    return map_tile_source.levels(source)[-1][0]


@pytest.mark.parametrize("dtype, way, held", [
    ("uint8", "nodata", 0), ("uint8", "nodata", 255), ("uint8", "mask", 1), ("uint8", "alpha", 1),
    ("uint16", "nodata", 0), ("uint16", "mask", 1), ("uint16", "alpha", 1),
    ("int16", "nodata", -9999), ("int32", "nodata", -2147483648),
    ("float32", "nodata", -9999.0), ("float32", "nodata", NAN), ("float32", "nan", NAN),
])
def test_cells_with_no_data_are_see_through_and_darken_nothing_beside_them(tmp_path, levels, dtype, way, held):
    """A hole in a raster of one gray, at the zoom of its cells and at one
    eight times coarser: see-through, with that gray around it."""
    read_from, own = levels
    cells, hole = _flat(200, 200, 200, dtype=dtype), np.zeros((256, 256), bool)
    if dtype != "uint8":
        cells[:], cells[:, :32], cells[:, 32:64] = 2000, 1000, 3000
    hole[73:138, 101:166] = True
    cells[:, hole] = held
    more = {"nodata": held} if way == "nodata" else {}
    if way == "mask":
        more["mask"] = np.where(hole, 0, 255).astype("uint8")
    elif way == "alpha":
        cells = np.concatenate([cells, np.where(hole, 0, np.iinfo(dtype).max).astype(dtype)[None]])
        more.update(alpha="YES", photometric="RGB")
    shown = Drawn.of(_write(tmp_path / "hole.tif", cells, levels=own, **more), tmp_path)
    assert _read_from(shown.source) == read_from

    for step in (0, 3):
        side = 256 >> step
        pixels = shown.pixels(ZOOM - step, side, side)
        # Two pixels off the hole's edges, and off the darkest and the brightest rows.
        inside = pixels[(73 >> step) + 2:(138 >> step) - 1, (101 >> step) + 2:(166 >> step) - 1]
        around = np.ones((side, side), bool)
        around[(73 >> step) - 1:(138 >> step) + 2, (101 >> step) - 1:(166 >> step) + 2] = False
        assert inside.size and not inside[..., 3].any()
        assert (pixels[around][:, 3] == 255).all()
        below = pixels[(64 >> step) + 2:]
        assert _apart(below[below[..., 3] > 0], (200 if dtype == "uint8" else 128,) * 3) <= 3


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_a_cell_with_no_data_in_one_band_alone_is_drawn(tmp_path, levels, dtype):
    """As a deep blue has no red in a photo whose empty cells hold 0."""
    read_from, own = levels
    scale = 1 if dtype == "uint8" else 10
    cells = _flat(200 * scale, 150 * scale, 100 * scale, dtype=dtype)
    cells[0, 64:160, 64:160] = 0
    shown = Drawn.of(_write(tmp_path / "blue.tif", cells, nodata=0, levels=own), tmp_path)
    assert _read_from(shown.source) == read_from

    for step in (0, 3):
        side = 256 >> step
        pixels = shown.pixels(ZOOM - step, side, side)
        part = pixels[(64 >> step) + 3:(160 >> step) - 3, (64 >> step) + 3:(160 >> step) - 3]
        assert (pixels[..., 3] == 255).all()
        assert _apart(part, (0, 150, 100) if dtype == "uint8" else (0, 128, 0)) <= 8


# -- its levels ----------------------------------------------------------------

@pytest.mark.parametrize("size, own, needed", [
    ((2048, 2048), [], False), ((2049, 10), [], True), ((10, 2049), [], True),
    ((8000, 6000), [(4000, 3000), (2000, 1500)], False), ((8000, 6000), [(2000, 1500)], False),
    # Its own end too soon, or leave out too much.
    ((8000, 6000), [(4000, 3000)], True), ((20000, 6000), [(2000, 600)], True),
])
def test_levels_are_made_past_2048_cells_on_a_side_without_enough_of_its_own(size, own, needed):
    from utk_curio.sandbox.util import map_tile_source

    levels = [[place, *level] for place, level in enumerate(own)]
    assert map_tile_source.needs_levels(*size, levels) is needed


def test_the_levels_made_are_halves_down_to_256_cells_and_nothing_is_written_beside_the_raster(tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    path = _write(folder / "large.tif", np.full((3, 700, 2100), 120, "uint8"))
    before = path.read_bytes(), path.stat().st_mtime_ns

    shown = Drawn.of(path, tmp_path)
    shown.pixels(ZOOM - 2, 256, 175)

    sizes = np.array([[2100, 700], *shown.source["built"]])
    assert len(sizes) == 5 and max(sizes[-1]) <= 256 < max(sizes[-2])
    assert (np.abs(sizes[1:] - sizes[:-1] / 2) <= 1).all(), sizes
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert os.listdir(folder) == ["large.tif"]


def test_a_tile_of_a_low_zoom_is_read_from_a_smaller_copy_and_not_from_the_cells(tmp_path, levels):
    """The cells are green and each smaller copy of them red, so a tile shows
    which it was read from."""
    import rasterio

    read_from, own = levels
    red, green = (220, 30, 30), (30, 200, 30)
    path = _write(tmp_path / "red.tif", _flat(*red), levels=own)
    of_red = Drawn.of(path, tmp_path)
    with rasterio.open(path, "r+") as again:
        again.write(_flat(*green))
    shown = Drawn.of(path, tmp_path)
    if read_from == "built":
        shown.files["overviews"] = of_red.files["overviews"]
    assert _read_from(shown.source) == read_from

    for step in (-1, 0, 1, 2, 3):
        color = red if step > 0 and read_from != "cells" else green
        assert _apart(shown.pixels(ZOOM - step, 32, 32)[4:28, 4:28], color) <= 3, step


def test_a_level_is_never_coarser_than_the_tile_read_from_it():
    from utk_curio.sandbox.util import map_tile_source

    source = {"width": 8000, "height": 6000, "own": [], "built": [[4000, 3000], [2000, 1500], [1000, 750]]}
    read = {coarser: map_tile_source.level_for(source, coarser) for coarser in (0.5, 1, 1.9, 2, 3.9, 4, 7.9, 8, 100)}
    assert read == {0.5: 0, 1: 0, 1.9: 0, 2: 1, 3.9: 1, 4: 2, 7.9: 2, 8: 3, 100: 3}


# -- what is refused -----------------------------------------------------------

@pytest.mark.parametrize("width, dtype, bands, held", [
    (50_000, "uint8", 3, None), (50_001, "uint8", 3, "6.0 GB (50,001 by 40,000, 3 bands of uint8)"),
    (25_000, "uint16", 3, None), (25_001, "uint16", 3, "6.0 GB (25,001 by 40,000, 3 bands of uint16)"),
    (150_000, "uint8", 1, None), (300_000, "uint8", 1, "12.0 GB (300,000 by 40,000, 1 band of uint8)"),
], ids=["8-bit", "8-bit-more", "16-bit", "16-bit-more", "one-band", "one-band-more"])
def test_a_source_may_take_6_gb_of_cells(width, dtype, bands, held):
    """Two billion cells of 8-bit red, green and blue, or half as many of
    16-bit. The words say what to do."""
    from utk_curio.sandbox.util import map_tile_source

    def refuse(**more):
        return map_tile_source.refuse_too_large(width, 40_000, bands, dtype, **more)

    if held is None:
        refuse()
        return
    said = f"its cells take {held}, more than the 6 GB a map reads; "
    assert _refusal(refuse) == (422, "too-large", said + "crop the raster in the node that makes it, before the map")
    assert _refusal(lambda: refuse(collection=True)) == (
        422, "too-large", said + "filter the collection in a node before the map")


def test_a_raster_past_the_cap_is_refused_as_it_is_opened(tmp_path, monkeypatch):
    """By the three of its four bands that are drawn."""
    from utk_curio.sandbox.util import map_tile_source

    path = _write(tmp_path / "four.tif", _flat(1, 2, 3, 4, dtype="uint16", side=100), photometric="MINISBLACK")
    monkeypatch.setattr(map_tile_source, "MOST_BYTES", 100 * 100 * 3 * 2)
    assert _opened(path, tmp_path)["source"]["bands"] == [1, 2, 3]
    monkeypatch.setattr(map_tile_source, "MOST_BYTES", 100 * 100 * 3 * 2 - 1)
    status, code, words = _refusal(lambda: _opened(path, tmp_path))
    assert (status, code) == (422, "too-large")
    assert words.endswith("; crop the raster in the node that makes it, before the map")


def test_a_raster_with_no_place_or_no_color_is_refused(tmp_path):
    from affine import Affine

    unplaced = _write(tmp_path / "unplaced.tif", _flat(1, side=8), crs=None, transform=Affine.identity())
    assert _refusal(lambda: _opened(unplaced, tmp_path)) == (422, "not-placed", (
        "it has no georeferencing, so it has no place on a map"))
    complex_cells = _write(tmp_path / "complex.tif", _flat(1, dtype="complex64", side=8))
    assert _refusal(lambda: _opened(complex_cells, tmp_path)) == (422, "not-a-raster", (
        "its cells are complex64 numbers, which have no color"))


def test_an_output_that_is_no_raster_is_refused(tmp_path):
    import pandas as pd
    import rasterio

    path = _write(tmp_path / "a.tif", _flat(1, side=8))

    def opened(value, part=None):
        return lambda: _read("map_tiles.open", [value], {"part": part, "name": "it"}, tmp_path)

    for value in ({"a": 1}, [1, 2], "text", 7, pd.DataFrame({"a": [1]})):
        assert _refusal(opened(value)) == (422, "not-a-raster", (
            "it is neither a raster nor the rows of a raster collection"))
    # A collection of photos, and a filter that kept no row of a raster collection.
    images = pd.DataFrame([{"dataset_id": "scenes", "file_id": "0" * 16, "kind": "image"}])
    for rows in (images, images.assign(kind="raster").iloc[:0]):
        assert _refusal(opened(rows)) == (422, "not-a-raster", "it has no raster file")
    with rasterio.open(path) as first, rasterio.open(path) as second:
        assert opened((first, second), 1)()[0]["source"]["width"] == 8
        assert _refusal(opened((first, second), 5)) == (404, "not-found", "it has no part 5")


@pytest.mark.parametrize("tagged", [False, True], ids=["plain", "tagged"])
def test_a_raster_that_reads_another_file_is_drawn_from_it_and_refused_without_it(tmp_path, tagged):
    """As a VRT a node returned does, one whose tags name a file for its smaller
    copies too."""
    import rasterio.shutil

    path = _write(tmp_path / "cells.tif", _flat(210, 120, 40))
    vrt = tmp_path / "over.vrt"
    rasterio.shutil.copy(str(path), str(vrt), driver="VRT")
    if tagged:
        _naming(vrt, _write(tmp_path / "smaller.tif", _flat(30, 30, 210, side=128)))
    assert _apart(Drawn.of(vrt, tmp_path).pixels(ZOOM, 256, 256), (210, 120, 40)) <= 3

    path.unlink()

    assert _refusal(lambda: _opened(vrt, tmp_path)) == (422, "unreadable", (
        "it reads cells.tif, which cannot be opened for this account"))


def test_cells_that_cannot_be_read_are_refused_in_words_and_gdals_go_to_the_log(tmp_path, capfd):
    path = _write(tmp_path / "cut.tif", _flat(210, 120, 40))
    shown = Drawn.of(path, tmp_path)
    os.truncate(path, 3000)

    assert _refusal(lambda: shown.pixels(ZOOM, 256, 256)) == (422, "unreadable", (
        "some of the cells of its file cannot be read; the file may be damaged or cut short"))
    assert "[read] cells of map tiles that could not be read" in capfd.readouterr().err


def test_a_tile_that_does_not_decode_is_refused_each_time_it_is_asked_for(tmp_path, gdals_own_threads, gdal_remembers):
    """GDAL has it as whatever was in memory from then on, and gives that to
    whoever reads the file while it keeps it open."""
    cells = np.random.default_rng(1).integers(0, 255, (1, 256, 512), "uint8")
    path = _as("jp2", _write(tmp_path / "cut.tif", cells))
    os.truncate(path, path.stat().st_size * 3 // 4)
    shown = Drawn.of(path, tmp_path)

    for _time in range(3):
        assert _refusal(lambda: shown.pixels(ZOOM, 512, 256)) == (422, "unreadable", (
            "some of the cells of its file cannot be read; the file may be damaged or cut short"))


@pytest.mark.parametrize("small_side", [2048, 512], ids=["its-colors", "its-levels"])
@pytest.mark.parametrize("form", ["tif", "jp2"])
def test_a_raster_cut_short_is_refused_as_its_colors_or_its_levels_are_read(
    tmp_path, monkeypatch, gdals_own_threads, form, small_side,
):
    """Its first half reads."""
    from utk_curio.sandbox.util import map_tile_source

    monkeypatch.setattr(map_tile_source, "SMALL_SIDE", small_side)
    cells = np.random.default_rng(1).integers(1000, 9000, (1, 1200, 1200), "uint16")
    path = _as(form, _write(tmp_path / "cut.tif", cells, compress="deflate"))
    os.truncate(path, path.stat().st_size // 2)

    assert _refusal(lambda: Drawn.of(path, tmp_path)) == (422, "unreadable", (
        "some of the cells of its file cannot be read; the file may be damaged or cut short"))


def test_the_range_of_a_file_gdal_could_not_open_before_is_read_once_it_opens(tmp_path, gdal_remembers):
    """The file is one a VRT reads, so GDAL opens it for that VRT, which the
    read's own names."""
    import rasterio.shutil

    cells = _flat(1000, dtype="float32")
    cells[:, :, 128:] = 3000
    path, vrt = _write(tmp_path / "cells.tif", cells), tmp_path / "over.vrt"
    rasterio.shutil.copy(str(path), str(vrt), driver="VRT")
    whole = path.read_bytes()
    path.write_bytes(bytes(len(whole)))
    assert _refusal(lambda: _opened(vrt, tmp_path)) == (422, "unreadable", (
        "some of the cells of its file cannot be read; the file may be damaged or cut short"))

    path.write_bytes(whole)

    assert _opened(vrt, tmp_path)["source"]["range"] == [1000, 3000]


@pytest.mark.parametrize("tags, credit", [
    ({}, None), ({"TIFFTAG_COPYRIGHT": "  A city,\n 2024 "}, "A city, 2024"), ({"attribution": "b" * 400}, "b" * 300),
    ({"CREDIT": "second", "COPYRIGHT": "first"}, "first"), ({"COPYRIGHT": "  "}, None),
], ids=["none", "one-line", "cut", "first", "blank"])
def test_a_rasters_credit_is_what_its_own_tags_say(tmp_path, tags, credit):
    assert _opened(_write(tmp_path / "credit.tif", _flat(1, side=8), tags=tags), tmp_path)["credit"] == credit


# -- a description, taken as data ----------------------------------------------

#: A description of one file at a corner of a larger grid.
DESCRIBED = {
    "width": 300, "height": 200, "transform": [10.0, 0.0, 445000.0, 0.0, -10.0, 4640000.0], "crs": "EPSG:26916",
    "cells": "Byte", "bands": [1, 2, 3], "nodata": 0, "bounds": [0.0, 0.0, 1.0, 1.0], "degrees": [0.0, 0.0, 1.0, 1.0],
    "cell": 13.4, "own": [], "built": [[150, 100]], "range": [0, 255],
    "files": [{"path": "/scenes/a & <b>.tif", "x": 0, "y": 0, "width": 300, "height": 200, "size": 10, "mtimeNs": 5}],
}


def _file(**change):
    return [{**DESCRIBED["files"][0], **change}]


def test_a_description_is_kept_as_what_it_must_be():
    """With nothing more, and its text escaped where a VRT names it."""
    from utk_curio.sandbox.util import map_tile_source

    source = map_tile_source.checked({**DESCRIBED, "command": "x", "files": _file(open="y")})

    assert "command" not in source and "open" not in source["files"][0]
    assert source["files"][0]["path"] == "/scenes/a & <b>.tif"
    vrt = map_tile_source.vrt(source)
    assert "/scenes/a &amp; &lt;b&gt;.tif" in vrt and "<b>" not in vrt
    raster = map_tile_source.checked({**DESCRIBED, "files": None, "nodata": None, "range": None, "built": None})
    assert (raster["files"], raster["nodata"], raster["range"], raster["built"]) == (None, None, None, [])


@pytest.mark.parametrize("change", [
    {"width": 0}, {"width": 1.5}, {"width": True}, {"width": "300"}, {"height": 2 ** 31}, {"height": None},
    {"transform": [1, 2]}, {"transform": [0.0] * 6}, {"transform": [NAN, 0, 0, 0, 1, 0]}, {"transform": "10"},
    {"crs": None}, {"crs": "/vsicurl/http://example.org/a.prj"}, {"crs": "+proj=longlat"}, {"crs": "EPSG:4326</SRS>"},
    {"crs": "PROJCS[\x00]"}, {"cells": "CFloat32"}, {"cells": None}, {"cells": 'Byte" band="9'},
    {"bands": []}, {"bands": [1, 2]}, {"bands": [0]}, {"bands": ["mask,1"]}, {"bands": [1, 2, 3, 4]}, {"bands": 3},
    {"nodata": "0</NoDataValue>"}, {"nodata": math.inf}, {"nodata": True},
    {"bounds": [1.0, 0.0, 0.0, 1.0]}, {"bounds": None}, {"degrees": [0.0, 0.0, 1.0]}, {"cell": 0}, {"cell": -1.0},
    {"files": {"path": "/a.tif"}}, {"files": ["/a.tif"]}, {"files": _file(path="a.tif")},
    {"files": _file(path="/vsizip/a.zip")}, {"files": _file(path=None)}, {"files": _file(x=-1)},
    {"files": _file(x=300)}, {"files": _file(y=1.0)}, {"files": _file(width=0)}, {"files": _file(size=-1)},
    {"files": _file(size=None)}, {"files": _file(mtimeNs="5")},
    {"own": [[0, 301, 1]]}, {"own": [[0, 1]]}, {"own": [["0", 1, 1]]}, {"own": [[0, 1, 1]] * 33}, {"own": "0"},
    {"built": [[0, 1]]}, {"built": [[1]]}, {"built": [[1, 1]] * 33},
    {"range": [2, 1]}, {"range": [0, NAN]}, {"range": 255},
], ids=lambda change: next(iter(change)))
def test_a_description_that_is_not_what_it_must_be_is_taken_from_no_read(change):
    from utk_curio.sandbox.util import map_tile_source

    map_tile_source.checked(DESCRIBED)
    with pytest.raises(map_tile_source.NotASource):
        map_tile_source.checked({**DESCRIBED, **change})


@pytest.mark.parametrize("not_one", [None, [], "source", 7, {}])
def test_an_answer_that_describes_nothing_is_no_source(not_one):
    from utk_curio.sandbox.util import map_tile_source

    with pytest.raises(map_tile_source.NotASource):
        map_tile_source.checked(not_one)


@pytest.mark.parametrize("path, plain", [
    ("/scenes/a.tif", True), ("/scenes/a & <b> \"c\".tif", True), ("C:\\scenes\\a.tif", True),
    ("C:/scenes/a.tif", True),
    ("", False), ("a.tif", False), ("../a.tif", False), ("/vsicurl/http://example.org/a.tif", False),
    ("/vsizip/a.zip", False), ("/vsimem/a.tif", False), ("GTIFF_DIR:1:/a.tif", False),
    ("http://example.org/a.tif", False), ("/a\nb.tif", False), ("/a\x00.tif", False), ("/" + chr(0xD800), False),
    ("/" + "a" * 5000, False), (None, False), (7, False),
], ids=range(18))
def test_a_vrt_names_files_of_this_machines_disk_alone(path, plain):
    from utk_curio.sandbox.util import map_tile_source

    if plain:
        assert map_tile_source.plain_path(path) == path
    else:
        with pytest.raises(map_tile_source.NotASource):
            map_tile_source.plain_path(path)

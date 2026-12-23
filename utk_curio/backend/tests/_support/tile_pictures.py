"""Map tiles as a node's run holds them, for the tests of what reads their
pictures: the files in one folder, the table ``curio_load_tiles`` gives of them,
and a GeoTIFF of the same pixels to hold them against.

The pictures are drawn here, or are those recorded from the services of the
photos Curio ships (``test_discovery/fixtures/<service>/tiles.zip``). Nothing
here opens a socket."""

from __future__ import annotations

import warnings
import zipfile
from itertools import product
from pathlib import Path

import numpy as np

from utk_curio.backend.tests._support.tiny_tile2net import write_imagery
from utk_curio.common import tile_files
from utk_curio.common.tile_grid import Tile, tile_of_file

RECORDED = Path(__file__).resolve().parents[1] / "test_discovery" / "fixtures"
#: The zoom of every tile here, and how many pixels wide one is.
ZOOM, SIDE = 19, 256
#: The dataset a photo is in: the name one account has for it.
PHOTO = "imported.photo"


def block(x: int, y: int, width: int = 4, height: int = 4) -> list[tuple[int, int]]:
    """The tiles of a box whose northwest tile is *x*, *y*, each as its column
    and its row: column by column, each from the north."""
    return list(product(range(x, x + width), range(y, y + height)))


def ground(tile: tuple[int, int]) -> np.ndarray:
    """A picture of *tile* that no other has: dim ground, and across it from
    west to east a red path, a sidewalk to the stand-in network."""
    rough = np.random.default_rng(tile).integers(20, 110, (16, 16, 3), dtype=np.uint8)
    picture = rough.repeat(SIDE // 16, axis=0).repeat(SIDE // 16, axis=1)
    picture[120:136, :, 0] = 255
    return picture


def file_of(folder: Path, tile: tuple[int, int], ext: str = "png") -> Path:
    """Where *folder* holds the picture of *tile*."""
    return folder / tile_files.file_name(Tile(ZOOM, *tile), ext)


def keep(folder: Path, pictures: dict, ext: str = "png") -> Path:
    """Writes each of *pictures*, by its tile, as a file of *folder*, by the
    name a run links it under: the folder."""
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    for tile, picture in pictures.items():
        Image.fromarray(picture).save(file_of(folder, tile, ext))
    return folder


def _recorded(kept: zipfile.ZipFile) -> dict[str, tuple[int, int]]:
    """The files of the zip *kept* that are tiles of zoom 19, each with its tile."""
    named = {name: tile_of_file(name.partition(".")[0]) for name in kept.namelist()}
    return {name: (tile.x, tile.y) for name, tile in named.items() if tile.z == ZOOM}


def services() -> list[str]:
    """The services tiles of zoom 19 are recorded from, by their folders' names."""
    found = []
    for path in sorted(RECORDED.glob("*/tiles.zip")):
        with zipfile.ZipFile(path) as kept:
            found += [path.parent.name] if _recorded(kept) else []
    return found


def recorded(service: str, folder: Path, tiles: list[tuple[int, int]] | None = None) -> Path:
    """Puts the tiles of zoom 19 recorded from *service*, or those of *tiles*
    alone, in *folder*, as they were answered: the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(RECORDED / service / "tiles.zip") as kept:
        for name, tile in _recorded(kept).items():
            if tiles is None or tile in tiles:
                (folder / name).write_bytes(kept.read(name))
    return folder


def tiles_in(folder: Path, *, without: list[tuple[int, int]] | tuple = (), photo: str = PHOTO):
    """What ``curio_load_tiles`` gives of the tiles of *photo* whose pictures
    are in *folder*, and of those of *without*, which the service has no
    picture of."""
    from utk_curio.sandbox.util.collections import tile_rows

    listed = [(tile_of_file(path.stem).tile_id, path.suffix[1:]) for path in folder.iterdir()]
    return tile_rows(photo, [*listed, *((f"{ZOOM}/{x}/{y}", None) for x, y in without)], str(folder))


def geotiff_of(folder: Path, path: Path, transform, corner: tuple[int, int], width: int, height: int) -> Path:
    """Writes at *path* a GeoTIFF of the pixels GDAL reads of the pictures in
    *folder*: *width* by *height* tiles whose northwest one is *corner*, laid
    by *transform*, and masked where there is no picture."""
    import rasterio
    from rasterio.errors import NotGeoreferencedWarning

    rgb = np.zeros((3, height * SIDE, width * SIDE), dtype=np.uint8)
    valid = np.zeros(rgb.shape[1:], dtype=np.uint8)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        for file in folder.iterdir():
            tile = tile_of_file(file.stem)
            left, top = (tile.x - corner[0]) * SIDE, (tile.y - corner[1]) * SIDE
            with rasterio.open(file) as picture:
                rgb[:, top:top + SIDE, left:left + SIDE] = picture.read((1, 2, 3))
                valid[top:top + SIDE, left:left + SIDE] = picture.dataset_mask()
    return write_imagery(path, transform, rgb, valid)

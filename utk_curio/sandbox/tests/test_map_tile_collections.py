"""The files of a raster collection drawn as map tiles, side by side
(``reads/map_tiles.py``, ``util/map_tile_source.py``).

- They lie where their collection's index puts them. Of a table, only the
  collections and the files its rows name are read: a path or a no-data value
  planted in one opens nothing.
- Of two files that overlap the later is seen, but where it has no data, and a
  gap between files is see-through.
- Each is drawn from its own file alone, whatever its tags name or lies beside
  it.
- Files that are not on this machine, that differ, or that have no place beside
  the others are refused in words that say which. One whose cells cannot be read
  is never left out as if it had no data.

The reads run in this process, as with isolation off, on small rasters the
tests write. What this change adds is imported by each test, so a checkout
without it fails each on its own.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import numpy as np
import pytest

from .test_map_tiles import (  # noqa: F401 - gdals_own_threads is a fixture
    CORNER,
    ZOOM,
    Drawn,
    _apart,
    _as,
    _flat,
    _naming,
    _placed,
    _read,
    _read_from,
    _refusal,
    _write,
    gdals_own_threads,
)


@pytest.fixture(autouse=True)
def reads_in_this_process(monkeypatch):
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)


def _collection(folder, files, name="scenes"):
    """The rows of a collection of *files*, rasters in *folder*, its index,
    written as the Data Catalog writes one, and where a run has its files."""
    import pandas as pd

    from utk_curio.sandbox.reads import collection_index, media

    frame = pd.DataFrame([{
        "file_id": f"{place:016x}", "relpath": path.name, "ext": path.suffix[1:], "kind": "raster",
        **media.probe("raster", str(path)),
    } for place, path in enumerate(files, start=1)])
    frame["transform"] = [json.dumps(value) if isinstance(value, list) else None for value in frame["transform"]]
    index = Path(folder) / f"{name}.parquet"
    collection_index.write_index(frame, [column for column in frame.columns if column != "geometry"], index)
    return frame.assign(dataset_id=name), index, {"kind": "rasters", "root": str(folder)}


def _opened_files(table, held, work):
    """The files the rows of *table* name, side by side, as the server has
    them described: the table read for their ids, then the index of each
    collection *held* names, with where its files are."""
    named, _ = _read("map_tiles.open", [table], {"part": None, "name": "it"}, work)
    asked = os.path.join(tempfile.mkdtemp(dir=work), "files.json")
    with open(asked, "w", encoding="utf-8") as handle:
        json.dump(named["files"], handle)
    return _read(
        "map_tiles.files", [asked, *(str(held[name][0]) for name in named["collections"])],
        {"collections": [{"id": name, "entry": held[name][1]} for name in named["collections"]]}, work,
    )[0]["source"]


def _scenes_in(folder):
    """Three files of a collection, in the new *folder*: a red one, a green one
    that lies on its last 32 columns and has no data in its first 16, and,
    past a gap of 76, a blue one."""
    folder.mkdir(parents=True)
    red, green, blue = (_flat(*color, side=128) for color in ((220, 30, 30), (30, 200, 30), (30, 30, 210)))
    green[:, :, :16] = 0
    return [
        _write(folder / name, cells, transform=_placed((at, 0)), nodata=0)
        for name, at, cells in (("red.tif", 0, red), ("green.tif", 96, green), ("blue.tif", 300, blue[:, :, :64]))
    ]


#: Each color of those files, from its first column to its last.
SEEN = [((0, 112), (220, 30, 30)), ((112, 224), (30, 200, 30)), ((300, 364), (30, 30, 210))]


@pytest.fixture
def scenes(tmp_path):
    """:func:`_scenes_in`'s files, and their folder."""
    return tmp_path / "scenes", _scenes_in(tmp_path / "scenes")


@pytest.mark.parametrize("read_from", ["cells", "built"])
def test_a_collections_files_are_drawn_side_by_side(tmp_path, monkeypatch, scenes, read_from):
    """The later file over the one before it, but where it has no data, and
    nothing in the gap between two."""
    from utk_curio.sandbox.util import map_tile_source

    if read_from == "built":
        monkeypatch.setattr(map_tile_source, "SMALL_SIDE", 128)
        monkeypatch.setattr(map_tile_source, "COARSEST_SIDE", 64)
    folder, files = scenes
    table, index, entry = _collection(folder, files)
    shown = Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path).ready()
    assert (shown.source["width"], shown.source["height"]) == (364, 128)
    assert _read_from(shown.source) == read_from

    for step in (0, 2):
        pixels = shown.pixels(ZOOM - step, 364 >> step, 128 >> step)
        for (first, last), color in SEEN:
            part = pixels[:, (first >> step) + 4:(last >> step) - 4]
            # A WebP blurs a color where it ends.
            assert (part[..., 3] == 255).all() and _apart(part[4:-4], color) <= 6
        assert not pixels[:, (224 >> step) + 1:(300 >> step) - 1, 3].any()


def _over(raster, side, bands, head=""):
    """The text of a VRT of *bands* bands, *side* cells on a side, over the
    8-bit raster at *raster*, whose first element is *head*."""
    return f'<VRTDataset rasterXSize="{side}" rasterYSize="{side}">{head}' + "".join(
        f'<VRTRasterBand dataType="Byte" band="{band}"><SimpleSource><SourceFilename>{raster}</SourceFilename>'
        f"<SourceBand>{band}</SourceBand></SimpleSource></VRTRasterBand>" for band in range(1, bands + 1)
    ) + "</VRTDataset>"


@pytest.mark.parametrize("read_from", ["cells", "built"])
@pytest.mark.parametrize("form, dtype", [("tif", "uint8"), ("tif", "uint16"), ("jp2", "uint8")])
def test_a_collections_file_is_drawn_from_its_own_file_alone(tmp_path, monkeypatch, read_from, form, dtype):
    """In its own colors and solid, though the first one's tags name another file
    for its smaller copies, and a mask, smaller copies, or tags that name them lie
    beside each of the rest. Read by GDAL as it is, each is the other file's in
    part."""
    import rasterio

    from utk_curio.sandbox.util import map_tile_source

    if read_from == "built":
        monkeypatch.setattr(map_tile_source, "SMALL_SIDE", 128)
        monkeypatch.setattr(map_tile_source, "COARSEST_SIDE", 64)
    folder = tmp_path / "scenes"
    folder.mkdir()
    other, half = (_write(tmp_path / f"{side}.tif", _flat(0, 90, 160, side=side)) for side in (128, 64))
    copies = f'<Metadata domain="OVERVIEWS"><MDI key="OVERVIEW_FILE">{half}</MDI></Metadata>'
    beside = {
        ".msk": _over(other, 128, 1, '<Metadata><MDI key="INTERNAL_MASK_FLAGS_1">2</MDI></Metadata>'),
        ".ovr": _over(half, 64, 3), ".aux.xml": f"<PAMDataset>{copies}</PAMDataset>",
    }
    colors, scale = [(220, 30, 30), (250, 200, 20), (30, 200, 30), (20, 30, 210)], 1 if dtype == "uint8" else 10
    files = [
        _write(folder / f"{place}.tif", _flat(*(value * scale for value in color), dtype=dtype, side=128),
               transform=_placed((128 * place, 0)))
        for place, color in enumerate(colors)
    ]
    _naming(files[0], half)
    files = [_as(form, file, WRITE_METADATA="YES") for file in files]
    for file, (suffix, text) in zip(files[1:], beside.items()):
        file.with_name(file.name + suffix).write_text(text, encoding="utf-8")
    for file, masked in zip(files, (False, True, False, False)):
        with rasterio.open(file) as as_it_is:
            assert (len(as_it_is.overviews(1)), as_it_is.mask_flag_enums[0][0].name) == (
                (0, "per_dataset") if masked else (1, "all_valid"))
    table, index, entry = _collection(folder, files)

    shown = Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path).ready()

    assert _read_from(shown.source) == read_from
    for step in (-1, 0, 1, 2):
        side = int(128 * 2.0 ** -step)
        pixels = shown.pixels(ZOOM - step, 4 * side, side)
        assert (pixels[..., 3] == 255).all(), step
        for place, color in enumerate(colors):
            # Values past 255 run from the lowest of them all, 200, to the highest, 2500.
            drawn = color if dtype == "uint8" else [(value - 20) * 255 / 230 for value in color]
            assert _apart(pixels[4:side - 4, place * side + 4:(place + 1) * side - 4], drawn) <= 6, (step, place)


def test_a_cell_of_a_collection_with_no_data_in_one_band_alone_is_drawn(tmp_path):
    cells = _flat(200, 150, 100)
    cells[0, 64:160, 64:160], cells[:, 200:, 200:] = 0, 0
    table, index, entry = _collection(tmp_path, [_write(tmp_path / "blue.tif", cells, nodata=0)])
    pixels = Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path).pixels(ZOOM, 256, 256)

    assert (pixels[:200, :, 3] == 255).all() and _apart(pixels[72:152, 72:152], (0, 150, 100)) <= 8
    assert not pixels[200:, 200:, 3].any()


def test_files_of_two_collections_are_drawn_side_by_side(tmp_path):
    """Each found by its own collection's index, though their ids are alike."""
    import pandas as pd

    held, tables = {}, []
    for at, (name, color) in enumerate({"spring": (220, 30, 30), "autumn": (30, 200, 30)}.items()):
        folder = tmp_path / name
        folder.mkdir()
        file = _write(folder / "scene.tif", _flat(*color, side=128), transform=_placed((at * 128, 0)))
        table, index, entry = _collection(folder, [file], name)
        held[name] = index, entry
        tables.append(table)
    pixels = Drawn(_opened_files(pd.concat(tables), held, tmp_path), tmp_path).pixels(ZOOM, 256, 128)

    assert (pixels[..., 3] == 255).all()
    assert _apart(pixels[8:120, 8:120], (220, 30, 30)) <= 6 and _apart(pixels[8:120, 136:248], (30, 200, 30)) <= 6


def test_only_the_ids_of_a_tables_rows_are_read(tmp_path, scenes):
    """What else its rows say of a file opens nothing and moves nothing: each
    column a collection's row has is planted here, the path of a yellow raster
    among them. A row that names no file of a collection is passed over."""
    import pandas as pd

    folder, files = scenes
    table, index, entry = _collection(folder, files)
    held = {"scenes": (index, entry)}
    yellow = _write(tmp_path / "yellow.tif", _flat(240, 230, 20, side=128))
    planted = table.assign(
        path=str(yellow), relpath="../yellow.tif", nodata=30.0, transform=json.dumps(list(_placed((900, 900)))[:6]),
        width=5, height=5, bands=1, dtype="float64", crs="EPSG:26916", res=77.0, root=str(tmp_path), ext="vrt",
    )
    others = pd.DataFrame([
        {"dataset_id": "scenes", "file_id": "../yellow", "kind": "raster"},
        {"dataset_id": "../scenes", "file_id": "0" * 16, "kind": "raster"},
        {"dataset_id": None, "file_id": "0" * 16, "kind": "raster"},
        {"dataset_id": "scenes", "file_id": 7.5, "kind": "raster"},
        {"dataset_id": "another", "file_id": "0" * 16, "kind": "image"},
    ])

    source = _opened_files(pd.concat([planted, others, planted]), held, tmp_path)

    assert source == _opened_files(table, held, tmp_path)
    assert [file["path"] for file in source["files"]] == [str(path) for path in files]


def test_a_file_that_is_not_here_is_refused_with_how_many(tmp_path, scenes):
    folder, files = scenes
    table, index, entry = _collection(folder, files)
    held = {"scenes": (index, entry)}

    def refused(rows=table):
        return _refusal(lambda: _opened_files(rows, held, tmp_path))

    files[1].unlink()
    assert refused() == (422, "files-missing", (
        "1 of its 3 files is not on this machine yet: green.tif; cache the collection's files first"))
    assert refused(table.iloc[1:2]) == (422, "files-missing", (
        "green.tif is not on this machine yet; cache the collection's files first"))
    # The files that are here are drawn, once the table names them alone.
    assert len(_opened_files(table.iloc[[0, 2]], held, tmp_path)["files"]) == 2
    files[2].unlink()
    assert refused() == (422, "files-missing", (
        "2 of its 3 files are not on this machine yet, green.tif among them; cache the collection's files first"))


def test_a_photo_kept_as_map_tiles_is_refused_as_what_it_is(tmp_path, scenes):
    """Its one row says it is a raster and names no file, so no file of it can
    be cached: by itself, and beside the files of another collection."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import box

    from utk_curio.sandbox.reads import collection_index
    from utk_curio.sandbox.util.collections import TILES_EXT

    folder, files = scenes
    table, index, entry = _collection(folder, files)
    tile = {"file_id": f"{7:016x}", "kind": "raster"}
    photo = gpd.GeoDataFrame(
        [{**tile, "relpath": "aerial", "name": "Aerial photo", "ext": TILES_EXT, "zoom": 19, "bytes": 0}],
        geometry=[box(-88, 41, -87, 42)], crs="EPSG:4326",
    )
    row = tmp_path / "photo.parquet"
    collection_index.write_index(photo, [column for column in photo.columns if column != "geometry"], row)
    held = {"scenes": (index, entry), "photo": (row, {"kind": "rasters"})}
    named = pd.DataFrame([{**tile, "dataset_id": "photo"}])

    for rows in (named, pd.concat([table[list(named.columns)], named])):
        assert _refusal(lambda rows=rows: _opened_files(rows, held, tmp_path)) == (422, "not-a-raster", (
            "it is a photo that comes as map tiles, which a map does not draw; "
            "a node's code reads them with curio_load_tiles"))


@pytest.mark.parametrize("other, words", [
    ({"crs": "EPSG:26916"}, "crs: EPSG:3857, EPSG:26916"), ({"cell": 2.0}, "res: 9.554629, 19.109257"),
    ({"bands": 1}, "bands: 3, 1"), ({"dtype": "uint16"}, "dtype: uint8, uint16"), ({"nodata": 9}, "nodata: 0.0, 9.0"),
], ids=["crs", "res", "bands", "dtype", "nodata"])
def test_files_that_differ_are_refused_with_how(tmp_path, other, words):
    files = []
    for place, told in enumerate(({}, other)):
        of = {"crs": "EPSG:3857", "cell": 1.0, "bands": 3, "dtype": "uint8", "nodata": 0, **told}
        cells = _flat(*(90,) * of["bands"], dtype=of["dtype"], side=64)
        placed = _placed((64 * place, 0), of["cell"])
        files.append(_write(tmp_path / f"{place}.tif", cells, crs=of["crs"], transform=placed, nodata=of["nodata"]))
    table, index, entry = _collection(tmp_path, files)

    refused = _refusal(lambda: _opened_files(table, {"scenes": (index, entry)}, tmp_path))

    assert refused == (422, "files-differ", f"its files differ in {words}")


def test_files_whose_cells_differ_by_less_than_the_index_says_are_refused_when_it_shows(tmp_path):
    """An index gives a cell's size to six decimals. Two files whose cells
    differ past them are drawn side by side while none is half a cell off by
    its far edge."""
    from affine import Affine

    def opened(cell):
        files = []
        for place, side in enumerate((1e-5, cell)):
            placed = Affine(side, 0, -87.7, 0, -side, 41.9)
            files.append(_write(tmp_path / f"{place}.tif", _flat(9, 9, 9, side=100), crs="EPSG:4326", transform=placed))
        table, index, entry = _collection(tmp_path, files)
        assert set(table["res"]) == {1e-5}
        return _opened_files(table, {"scenes": (index, entry)}, tmp_path)

    assert len(opened(1.001e-5)["files"]) == 2
    assert _refusal(lambda: opened(1.02e-5)) == (422, "files-differ", (
        "its files differ in cell size: 1e-05 by 1e-05, 1.02e-05 by 1.02e-05"))


def test_a_file_its_index_no_longer_describes_is_refused(tmp_path, scenes):
    folder, files = scenes
    table, index, entry = _collection(folder, files)
    _write(files[0], _flat(1, 1, 1, side=64))

    assert _refusal(lambda: _opened_files(table, {"scenes": (index, entry)}, tmp_path)) == (422, "files-differ", (
        "red.tif is not as its collection's index says; add the collection again"))


@pytest.mark.parametrize("damage, code, words", [
    ({"transform": None, "probe_error": "not georeferenced"}, "not-placed", (
        "red.tif cannot be placed on a map: not georeferenced")),
    ({"transform": None}, "not-placed", "red.tif cannot be placed on a map: no georeferencing"),
    ({"transform": "[1, 2]"}, "not-placed", "red.tif cannot be placed on a map: no georeferencing"),
    ({"transform": "[1, 0.5, 0, 0.5, -1, 0]"}, "rotated", (
        "a file of it is rotated, and only north-up files are drawn side by side")),
], ids=["probed", "none", "short", "rotated"])
def test_a_file_with_no_place_beside_the_others_is_refused(tmp_path, scenes, damage, code, words):
    import pandas as pd

    folder, files = scenes
    table, index, entry = _collection(folder, files)
    rows = pd.read_parquet(index).drop(columns="geometry")
    rows["probe_error"] = None
    for column, value in damage.items():
        rows[column] = pd.Series([value, *rows[column].iloc[1:]], dtype=object)
    rows.to_parquet(index)

    assert _refusal(lambda: _opened_files(table, {"scenes": (index, entry)}, tmp_path)) == (422, code, words)


@pytest.mark.parametrize("read_from", ["cells", "built"])
def test_a_file_that_is_no_geotiff_opens_nothing_it_names(tmp_path, monkeypatch, scenes, read_from):
    """GDAL reads a VRT by the files it names, whatever its own name says. The
    first file is told by the opening, and any other by it or by the build."""
    from utk_curio.sandbox.util import map_tile_source

    if read_from == "built":
        monkeypatch.setattr(map_tile_source, "SMALL_SIDE", 128)
    folder, files = scenes
    table, index, entry = _collection(folder, files)
    yellow = _write(tmp_path / "yellow.tif", _flat(240, 230, 20, side=128))
    for file in (files[1], files[0]):
        file.write_text(
            f'<VRTDataset rasterXSize="128" rasterYSize="128"><VRTRasterBand dataType="Byte" band="1"><SimpleSource>'
            f"<SourceFilename>{yellow}</SourceFilename></SimpleSource></VRTRasterBand></VRTDataset>",
            encoding="utf-8",
        )
        refused = _refusal(lambda: Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path).ready())
        assert refused == (422, "unreadable", (
            f"{file.name} cannot be read: its contents are not a GeoTIFF or JPEG 2000 raster Curio reads"))


@pytest.mark.parametrize("limit, has, what", [
    ("MOST_FILES", "it has 3 files", "collection"), ("MOST_COLLECTIONS", "its files are of 3 collections", "table"),
], ids=["files", "collections"])
def test_more_files_or_collections_than_are_drawn_side_by_side_are_refused(tmp_path, monkeypatch, limit, has, what):
    import pandas as pd

    from utk_curio.sandbox.util import map_tile_source

    monkeypatch.setattr(map_tile_source, limit, 2)
    table = pd.DataFrame([{"dataset_id": f"scenes{place}", "file_id": f"{place:016x}"} for place in range(3)])

    def read():
        return _read("map_tiles.open", [table], {"part": None, "name": "it"}, tmp_path)

    assert _refusal(read) == (422, "too-large", (
        f"{has}, more than the 2 that are drawn side by side; filter the {what} in a node before the map"))
    table = table.iloc[:2]
    assert read()[0]["collections"] == ["scenes0", "scenes1"]


def test_files_past_the_cap_are_refused_by_the_whole_of_the_grid_they_lie_on(tmp_path, monkeypatch, scenes):
    """The gap between two of them counted."""
    from utk_curio.sandbox.util import map_tile_source

    folder, files = scenes
    table, index, entry = _collection(folder, files)
    monkeypatch.setattr(map_tile_source, "MOST_BYTES", 364 * 128 * 3)
    assert _opened_files(table, {"scenes": (index, entry)}, tmp_path)["width"] == 364
    monkeypatch.setattr(map_tile_source, "MOST_BYTES", 364 * 128 * 3 - 1)
    status, code, words = _refusal(lambda: _opened_files(table, {"scenes": (index, entry)}, tmp_path))
    assert (status, code) == (422, "too-large")
    assert words.endswith("; filter the collection in a node before the map")


def test_cells_that_cannot_be_read_are_refused_by_the_name_of_their_file(tmp_path, scenes):
    folder, files = scenes
    table, index, entry = _collection(folder, files)
    os.truncate(files[1], 3000)
    shown = Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path)

    assert _refusal(lambda: shown.pixels(ZOOM, 256, 128)) == (422, "unreadable", (
        "some of the cells of green.tif cannot be read; the file may be damaged or cut short"))


def test_a_file_cut_short_beside_one_that_reads_is_refused_and_not_left_out(tmp_path, gdals_own_threads):
    noise = np.random.default_rng(1).integers(1, 255, (1, 512, 512), "uint8")
    files = [
        _as("jp2", _write(tmp_path / f"{name}.tif", noise, transform=_placed((at, 0))))
        for name, at in (("whole", 0), ("cut", 512))
    ]
    table, index, entry = _collection(tmp_path, files)
    os.truncate(files[1], files[1].stat().st_size // 2)
    shown = Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path)

    assert _refusal(lambda: shown.pixels(ZOOM, 1024, 512)) == (422, "unreadable", (
        "some of the cells of one of its files cannot be read; the file may be damaged or cut short"))
    # What lies in another block than its cells is drawn.
    assert (shown.pixels(ZOOM + 1, 256, 256)[..., 3] == 255).all()


@pytest.mark.parametrize("what", ["changed", "gone"])
def test_a_collections_file_that_is_another_now_is_not_drawn(tmp_path, scenes, what):
    """The tiles over its place answer that it went, and those over the
    others' are drawn."""
    folder, files = scenes
    table, index, entry = _collection(folder, files)
    shown = Drawn(_opened_files(table, {"scenes": (index, entry)}, tmp_path), tmp_path)
    if what == "changed":
        os.utime(files[2], ns=(0, 0))
    else:
        files[2].unlink()

    words = "blue.tif has changed since the map opened it" if what == "changed" else "blue.tif is not there any more"
    assert _refusal(lambda: shown.block(ZOOM, CORNER[0] + 1, CORNER[1])) == (404, "gone", words)
    assert _apart(shown.pixels(ZOOM, 64, 64), (220, 30, 30)) <= 3

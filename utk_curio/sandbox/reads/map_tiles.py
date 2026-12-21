"""The reads map tiles are made with (``util/map_tile_store.py``), each a kind
of ``reads.read``, run in a process of its own while isolation is on:

- ``map_tiles.open`` (:func:`open_output`) opens a node's output: a raster,
  which it describes, or a table of raster files, of which it gives the
  collections and the files its rows name and nothing else;
- ``map_tiles.files`` (:func:`open_files`) describes those files side by side,
  from their collections' own indexes;
- ``map_tiles.overviews`` (:func:`build_overviews`) makes the levels a large
  source has none of;
- ``map_tiles.block`` (:func:`read_block`) draws a block of tiles.

A description is ``util/map_tile_source.py``'s. Every raster is opened through
``geo_open.py``, by its path or through a VRT the read writes in its own folder
from the description the server checked.
"""
from __future__ import annotations

import json
import math
import os

from utk_curio.common import map_tiles
from utk_curio.sandbox.reads import ReadRefused, geo_open, written_now
from utk_curio.sandbox.util import map_tile_source as sources
from utk_curio.sandbox.util.rasters import RasterRefused

#: The file ``map_tiles.overviews`` writes: a source's levels, GDAL's
#: overviews of its VRT, as a TIFF of their own.
OVERVIEWS_FILE = "overviews.tif"

#: A tile's WebP quality.
QUALITY = 90

#: How GDAL writes a source's levels (``geo_open.add_levels``), and the
#: DEFLATE predictor of each type its cells are in.
OVERVIEW_OPTIONS = {
    "COMPRESS_OVERVIEW": "DEFLATE", "BIGTIFF_OVERVIEW": "IF_SAFER", "GDAL_TIFF_OVR_BLOCKSIZE": "256",
    "GDAL_NUM_THREADS": "2",
}
_PREDICTORS = {"Byte": "2", "Float32": "3", "Float64": "3"}

#: The tags a raster may name its credit in, the first that says something.
_CREDIT_TAGS = ("TIFFTAG_COPYRIGHT", "COPYRIGHT", "ATTRIBUTION", "CREDIT")
_MOST_CREDIT_CHARS = 300

#: What a table that names no raster file is refused with, as an output that
#: is no raster is.
_NOT_A_RASTER = "it is neither a raster nor the rows of a raster collection"


# -- opening ------------------------------------------------------------------

def open_output(values, options, folder):
    """What the output *values* holds is to a map, its part ``part`` when
    *options* names one: a raster, answered with its description
    (``source``), the zoom its tiles end at, its credit and the ``file`` it was
    opened from, by the name this read has it under; or the rows of raster
    collections, answered with the ``collections`` they name and each row's
    file, as its collection's place among them and its id. Of a table, only its
    ``dataset_id``, ``file_id`` and ``kind`` columns are read."""
    from utk_curio.sandbox.util import rasters

    value, part = values[0], options.get("part")
    chosen = value if part is None else rasters.part_at(value, part)
    if hasattr(chosen, "columns") and hasattr(chosen, "iloc"):
        return _files_named(chosen), []
    try:
        dataset = rasters.raster_part(value, part, options.get("name"))
    except RasterRefused as refused:
        raise RasterRefused(
            refused.status, refused.code, _NOT_A_RASTER if refused.status == 422 else f"it has no part {part}",
        ) from None
    with dataset:
        return {"file": dataset.name, **_described(dataset, folder)}, []


def _files_named(frame) -> dict:
    """The collections and the files the rows of *frame* name, each once, in
    the rows' order: a row of another kind than ``raster``, or that names no
    file of a collection, is passed over."""
    from utk_curio.sandbox.util import collections

    if not {"dataset_id", "file_id"} <= set(frame.columns):
        raise RasterRefused(422, "not-a-raster", _NOT_A_RASTER)
    if "kind" in frame.columns:
        frame = frame[frame["kind"] == "raster"]
    places, files = {}, {}
    for dataset_id, file_id in zip(frame["dataset_id"].tolist(), frame["file_id"].tolist()):
        if not isinstance(dataset_id, str) or not isinstance(file_id, str):
            continue
        if collections._ID_RE.match(dataset_id) and collections._FILE_ID_RE.match(file_id):
            files[(places.setdefault(dataset_id, len(places)), file_id)] = None
    if not files:
        raise RasterRefused(422, "not-a-raster", _NOT_A_RASTER)
    if len(places) > sources.MOST_COLLECTIONS:
        raise RasterRefused(422, "too-large", (
            f"its files are of {len(places)} collections, more than the {sources.MOST_COLLECTIONS} that are "
            "drawn side by side; filter it in a node before the map"
        ))
    if len(files) > sources.MOST_FILES:
        raise RasterRefused(422, "too-large", (
            f"it has {len(files):,} files, more than the {sources.MOST_FILES:,} that are drawn side by side; "
            "filter the collection in a node before the map"
        ))
    return {"collections": list(places), "files": [list(file) for file in files]}


def open_files(values, options, folder):
    """The description of raster files side by side: the first of *values*
    is the JSON of each file as its collection's place in *options*'
    ``collections`` and its id, and the rest are those collections' indexes, in
    that order, each with its ``entry`` of where its files are, as a run gets it
    (``collections.make_collection_helpers``). Everything but the ids comes from
    the indexes and the files. A file that is not on this machine is refused
    with how many are not. Answers what :func:`open_output` does of a raster,
    each file with its size and time as they are now, and, in ``indexed``, as
    its index has them."""
    import pandas as pd

    from utk_curio.sandbox.util.collections import collection_rows

    with open(values[0], encoding="utf-8") as handle:
        asked = json.load(handle)
    frames = []
    for place, (collection, index_path) in enumerate(zip(options["collections"], values[1:])):
        named = {file_id: order for order, (of, file_id) in enumerate(asked) if of == place}
        index = _index_of(index_path)
        index = index[index["file_id"].isin(list(named))].drop_duplicates("file_id")
        if len(index) < len(named):
            gone = len(named) - len(index)
            raise RasterRefused(422, "not-available", (
                f"{gone:,} of its files {'is' if gone == 1 else 'are'} not in the collection '{collection['id']}' "
                "now; run the node that loads the collection again"
            ))
        rows = collection_rows(index.copy(), collection["id"], collection["entry"])
        rows["order"] = rows["file_id"].map(named)
        frames.append(rows)
    rows = pd.concat(frames, ignore_index=True).sort_values("order", kind="stable")
    rows = rows[rows["kind"] == "raster"].reset_index(drop=True)
    stats = _stats_of(rows)
    rows["path"] = pd.Series([path if stat else None for path, stat in zip(rows["path"], stats)], dtype=object)
    grid = sources.side_by_side(rows)
    files = [{**file, "size": stat.st_size, "mtimeNs": stat.st_mtime_ns} for file, stat in zip(grid["files"], stats)]
    crs, bands, dtype = _of_the_first_file(files[0]["path"], rows.iloc[0], grid)
    sources.refuse_too_large(grid["width"], grid["height"], len(bands), dtype, collection=True)
    source = {
        "width": grid["width"], "height": grid["height"], "transform": grid["transform"], "crs": crs,
        "cells": sources.CELLS[dtype], "bands": bands, "nodata": grid["nodata"], "files": files,
        "own": [], "built": [], "range": None,
    }
    answer = _placed(source, folder)
    if not sources.needs_levels(source["width"], source["height"], []):
        _only_rasters(source["files"])
        source["range"] = _range_of(source, 0, folder)
    indexed = [[_as_text(row.get("bytes")), _as_text(row.get("mtime"))] for row in rows.to_dict("records")]
    return {**answer, "credit": None, "indexed": indexed}, []


def _index_of(path):
    """A collection's index, as ``curio_load_collection`` reads it."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import geoparquet_frame

    frame = geoparquet_frame(path)
    return pd.read_parquet(path) if frame is None else frame


def _stats_of(rows) -> list:
    """The size and time of the file of each of *rows*, None for one that is
    not there. A file the account this read is made for cannot open refuses the
    read, and so does one that cannot be looked at now, 503."""
    found = []
    for path, relpath in zip(rows["path"], rows["relpath"]):
        if not isinstance(path, str):
            found.append(None)
            continue
        try:
            found.append(os.stat(path))
        except (FileNotFoundError, NotADirectoryError):
            found.append(None)
            continue
        except PermissionError:
            raise _not_opened(relpath) from None
        except OSError as exc:
            raise _not_now(relpath, exc) from exc
        if not os.access(path, os.R_OK):
            raise _not_opened(relpath)
    return found


def _not_opened(relpath) -> RasterRefused:
    return RasterRefused(422, "unreadable", f"{relpath} cannot be opened for this account")


def _not_now(relpath, exc) -> ReadRefused:
    return ReadRefused(503, "unavailable", f"{relpath} cannot be read now: {exc.strerror or exc}")


def _of_the_first_file(path, row, grid) -> tuple:
    """``(coordinate system, bands drawn, their number type)`` of the first
    file of a collection, which the others share, as its index says
    (``map_tile_source.side_by_side``)."""
    from utk_curio.sandbox.reads import media

    _only_rasters([{"path": path}])
    with media.open_raster(path) as dataset:
        bands, dtype = _drawn_bands(dataset)
        if (dataset.width, dataset.height, dataset.count) != (grid["files"][0]["width"], grid["files"][0]["height"],
                                                              grid["bands"]) or str(dataset.dtypes[0]) != grid["dtype"]:
            raise RasterRefused(422, "files-differ", (
                f"{row['relpath']} is not as its collection's index says; add the collection again"
            ))
        return _crs_of(dataset), bands, dtype


def _only_rasters(files) -> None:
    """Refuse *files* when the first bytes of one are not a GeoTIFF's or a
    JPEG 2000's (``media.reader_for``): GDAL reads some other formats by
    opening files that they name."""
    from utk_curio.sandbox.reads import media

    for file in files:
        try:
            media.reader_for("raster", file["path"])
        except media.NotItsFormat as exc:
            raise RasterRefused(422, "unreadable", f"{os.path.basename(file['path'])} cannot be read: {exc}") from None


def _described(dataset, folder) -> dict:
    """The description of the raster *dataset*, one source, with the zoom its
    tiles end at and its credit."""
    bands, dtype = _drawn_bands(dataset)
    if dataset.crs is None or dataset.transform.is_identity:
        raise RasterRefused(422, "not-placed", "it has no georeferencing, so it has no place on a map")
    sources.refuse_too_large(dataset.width, dataset.height, len(bands), dtype)
    try:
        sources.plain_path(dataset.name)
    except sources.NotASource:
        raise RasterRefused(422, "unreadable", "it is not a file on this machine's disk") from None
    _sources_open(dataset)
    own = _own_levels(dataset, bands)
    built = sources.needs_levels(dataset.width, dataset.height, own)
    source = {
        "width": dataset.width, "height": dataset.height, "transform": list(dataset.transform)[:6],
        "crs": _crs_of(dataset), "cells": sources.CELLS[dtype], "bands": bands, "nodata": None, "files": None,
        "own": [] if built else own, "built": [], "range": None,
    }
    answer = _placed(source, folder)
    if not built:
        source["range"] = _range_of(source, _coarsest_read(source), folder, raster=dataset.name)
    return {**answer, "credit": _credit_of(dataset)}


def _placed(source, folder) -> dict:
    """*source*, a description but for its place, given its place on the web
    map: ``degrees``, ``bounds`` and the side of its ``cell`` there. Answers it
    with the zoom its tiles end at."""
    path = os.path.join(folder, "grid.vrt")
    _write(path, sources.vrt({**source, "files": []}))
    with geo_open.raster(path) as grid:
        box = geo_open.raster_box_in_wgs84(grid)
    source["degrees"], source["bounds"] = sources.web_place(box)
    source["cell"] = sources.web_cell(source["bounds"], source["width"], source["height"])
    return {"source": source, "maxZoom": map_tiles.deepest_zoom(source["cell"])}


def _crs_of(dataset) -> str:
    from utk_curio.sandbox.util import rasters

    return rasters.epsg_name(dataset.crs) or dataset.crs.to_wkt()


def _drawn_bands(dataset) -> tuple:
    """``(bands, number type)`` of what is drawn of *dataset*: its red, green
    and blue bands, by the colors it names; else its first band, as gray, when
    it has one or two beside its alpha band; else its first three. The number
    type is the widest of theirs."""
    colors = [color.name for color in dataset.colorinterp]
    if {"red", "green", "blue"} <= set(colors):
        bands = [colors.index(color) + 1 for color in ("red", "green", "blue")]
    else:
        plain = [band for band, color in enumerate(colors, start=1) if color != "alpha"] or [1]
        bands = plain[:3] if len(plain) >= 3 else plain[:1]
    types = [str(dataset.dtypes[band - 1]) for band in bands]
    for dtype in types:
        if dtype not in sources.CELLS:
            raise RasterRefused(422, "not-a-raster", f"its cells are {dtype} numbers, which have no color")
    return bands, max(types, key=lambda dtype: (sources.CELL_BYTES[dtype], sources.CELLS[dtype], dtype))


def _own_levels(dataset, bands) -> list:
    """The levels *dataset* has of its own, each as its number among them and
    its size: none when its bands do not all have the same."""
    counts = {len(dataset.overviews(band)) for band in bands}
    if len(counts) != 1:
        return []
    levels = []
    for number in range(min(counts.pop(), sources.MOST_LEVELS)):
        with geo_open.raster(dataset.name, overview_level=number) as level:
            before = levels[-1][1:] if levels else (dataset.width, dataset.height)
            if level.width <= before[0] and level.height <= before[1] and (level.width, level.height) != tuple(before):
                levels.append([number, level.width, level.height])
    return levels


def _sources_open(dataset) -> None:
    """Refuse *dataset*, a raster that reads other files (a VRT), when one of
    them is not a file this read can open."""
    if dataset.driver != "VRT":
        return
    for name in dataset.files[1:]:
        if not os.access(name, os.R_OK):
            raise RasterRefused(422, "unreadable", (
                f"it reads {os.path.basename(name)}, which cannot be opened for this account"
            ))


def _credit_of(dataset):
    """The credit *dataset*'s own tags give it, on one line, or None."""
    tags = {str(name).upper(): value for name, value in dataset.tags().items()}
    for name in _CREDIT_TAGS:
        said = " ".join(str(tags.get(name) or "").split())
        if said:
            return said[:_MOST_CREDIT_CHARS]
    return None


def _as_text(value):
    """*value*, a cell of a collection's index, as text, None for none."""
    import pandas as pd

    if value is None or pd.isna(value):
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


# -- colors ---------------------------------------------------------------------

def _coarsest_read(source) -> int:
    """The level a source's range is read from when it is not read whole: the
    coarsest one that is more than half of ``COARSEST_SIDE`` cells on a side,
    since one of a few cells has no range left. A source of
    ``map_tile_source.SMALL_SIDE`` cells on a side or fewer is read whole."""
    if max(source["width"], source["height"]) <= sources.SMALL_SIDE:
        return 0
    chosen = 0
    for place, (_kind, _number, width, height) in enumerate(sources.levels(source)):
        if max(width, height) > sources.COARSEST_SIDE // 2:
            chosen = place
    return chosen


def _range_of(source, level, folder, **files) -> list:
    """The values *source*'s colors run between: 0 to 255, as they are, when
    every value of the bands drawn at *level* lies there, or none has data;
    else the lowest of them to the highest."""
    if source["cells"] == "Byte":
        return [0.0, 255.0]
    import numpy as np

    path = os.path.join(folder, "range.vrt")
    _write(path, sources.vrt(source, level, **files))
    low, high = math.inf, -math.inf
    with geo_open.raster(path) as dataset:
        for _place, window in dataset.block_windows(1):
            cells = dataset.read(window=window)
            cells = cells[np.isfinite(cells)]
            if cells.size:
                low, high = min(low, float(cells.min())), max(high, float(cells.max()))
    if low > high or (low >= 0 and high <= 255):
        return [0.0, 255.0]
    return [low, high]


def _as_pixels(cells, source):
    """*cells*, a block as its VRT is read, as red, green, blue and alpha of
    8 bits each."""
    import numpy as np

    colors = len(source["bands"])
    if source["cells"] == "Byte":
        drawn, alpha = cells[:colors], cells[colors]
    else:
        low, high = source["range"]
        alpha = np.where(np.isfinite(cells).any(axis=0), 255, 0).astype("uint8")
        span = high - low
        with np.errstate(invalid="ignore", over="ignore"):
            drawn = (cells - low) * (255.0 / span) if span > 0 else np.zeros_like(cells)
        drawn = np.rint(np.clip(np.nan_to_num(drawn, nan=0.0, posinf=255.0, neginf=0.0), 0, 255)).astype("uint8")
    if colors == 1:
        drawn = np.repeat(drawn, 3, axis=0)
    return np.dstack([*drawn, alpha])


# -- the levels made for a large source --------------------------------------------

def build_overviews(values, options, folder):
    """The levels of the source the first of *values* describes, whose raster
    is the second, when it is one: written as :data:`OVERVIEWS_FILE`, and
    answered with their sizes (``built``) and the values the source's colors
    run between (``range``), read from the coarsest. No source file is
    written to."""
    source = _source_in(values[0])
    raster = values[1] if len(values) > 1 else None
    if source["files"] is not None:
        _unchanged(source["files"])
        _only_rasters(source["files"])
    path = os.path.join(folder, "source.vrt")
    with written_now("What this read writes"):
        _write(path, sources.vrt(source, raster=raster))
        made = geo_open.add_levels(
            path, sources.steps_down(source["width"], source["height"]),
            PREDICTOR_OVERVIEW=_PREDICTORS[source["cells"]], **OVERVIEW_OPTIONS,
        )
        kept = os.path.join(folder, OVERVIEWS_FILE)
        os.replace(made, kept)
    source["own"], source["built"] = [], _levels_in(kept)
    source["range"] = _range_of(source, len(source["built"]), folder, overviews=kept)
    return {"built": source["built"], "range": source["range"]}, [(OVERVIEWS_FILE, "image/tiff")]


def _levels_in(path) -> list:
    """The size of each level the TIFF at *path* holds: its own, then those
    it lists as smaller copies of it."""
    with geo_open.raster(path) as first:
        sizes, more = [[first.width, first.height]], len(first.overviews(1))
    for number in range(more):
        with geo_open.raster(path, overview_level=number) as level:
            sizes.append([level.width, level.height])
    return sizes


# -- a block of tiles ----------------------------------------------------------------

def read_block(values, options, folder):
    """The tiles of the block *options* names (``z``, and ``x``, ``y``,
    ``columns`` and ``rows``, ``map_tiles.block_of``), each drawn as a WebP of
    red, green, blue and alpha, from the source the first of *values*
    describes. The others are its raster (*options*' ``raster``, its place in
    *values*) and the levels made for it (``overviews``). The block is one warp
    of the coarsest level at least as fine as its tiles. Answers each tile's
    ``[x, y]`` that has something in it (``drawn``), which is its file's name:
    a tile that is all see-through is not written."""
    from PIL import Image

    source = _source_in(values[0])
    z, x, y, columns, rows = (int(options[key]) for key in ("z", "x", "y", "columns", "rows"))
    files = {key: values[options[key]] for key in ("raster", "overviews") if options.get(key) is not None}
    pixels = _block_pixels(source, z, x, y, columns, rows, folder, files)
    drawn, made, side = [], [], map_tiles.TILE_SIZE
    if pixels is not None:
        for row in range(rows):
            for column in range(columns):
                tile = pixels[row * side:(row + 1) * side, column * side:(column + 1) * side]
                if not tile[..., 3].any():
                    continue
                name = f"{x + column}-{y + row}.webp"
                with written_now("A tile"):
                    Image.fromarray(tile.copy(), "RGBA").save(os.path.join(folder, name), "WEBP", quality=QUALITY)
                drawn.append([x + column, y + row])
                made.append((name, map_tiles.TILE_TYPE))
    return {"drawn": drawn}, made


def _block_pixels(source, z, x, y, columns, rows, folder, files):
    """The pixels of a block of tiles of *source*, or None when it shows
    nothing of it."""
    box = map_tiles.tile_box(z, x, y, columns, rows)
    west, south, east, north = source["bounds"]
    seen = max(box[0], west), max(box[1], south), min(box[2], east), min(box[3], north)
    if not (seen[0] < seen[2] and seen[1] < seen[3]):
        return None
    coarser = _cells_a_pixel(source, seen, map_tiles.pixel_side(z))
    level = sources.level_for(source, coarser)
    window = None
    if level == 0 and source["files"] is not None:
        window = _window_of(source, seen, math.ceil(coarser))
        near = [file for file in source["files"] if sources.meets_window(file, window)]
        if not near:
            return None
        _unchanged(near)
    path = os.path.join(folder, "block.vrt")
    _write(path, sources.vrt(source, level, window=window, **files))
    # Without a no-data value of its own, a floating-point band's NaN cells
    # would spread to the pixels around them.
    nodata = None if source["cells"] == "Byte" else math.nan
    side = map_tiles.TILE_SIZE
    with geo_open.raster(path) as dataset:
        with geo_open.on_the_web_map(
            dataset, box, columns * side, rows * side, src_nodata=nodata, nodata=nodata, UNIFIED_SRC_NODATA="NO",
        ) as warped:
            return _as_pixels(warped.read(), source)


def _cells_a_pixel(source, seen, pixel) -> float:
    """How many of *source*'s cells long a tile's *pixel* is, in the middle of
    *seen*, the part of the block it is drawn in: a coordinate system's cells
    are not one size on the web map everywhere."""
    from affine import Affine

    x, y = (seen[0] + seen[2]) / 2, (seen[1] + seen[3]) / 2
    xs, ys = geo_open.from_the_web_map(source["crs"], [x, x + pixel, x], [y, y, y + pixel])
    if all(math.isfinite(value) for value in (*xs, *ys)):
        (a, b), (c, d), (e, f) = (~Affine(*source["transform"]) * point for point in zip(xs, ys))
        area = abs((c - a) * (f - b) - (e - a) * (d - b))
        if math.isfinite(area) and area > 0:
            return math.sqrt(area)
    return pixel / source["cell"]


def _window_of(source, seen, coarser) -> tuple:
    """The cells of *source* that *seen*, a box in EPSG:3857, lies on, with
    those around it a warp *coarser* times coarser reads, as ``(x, y, width,
    height)``: every cell when its coordinate system has no place for the
    box."""
    a, _b, c, _d, e, f = source["transform"]
    west, south, east, north = geo_open.box_from_the_web_map(source["crs"], seen)
    if not all(math.isfinite(value) for value in (west, south, east, north)) or west > east:
        return 0, 0, source["width"], source["height"]
    around = 8 + 2 * coarser
    left, top = math.floor((west - c) / a) - around, math.floor((north - f) / e) - around
    right, bottom = math.ceil((east - c) / a) + around, math.ceil((south - f) / e) + around
    return left, top, right - left, bottom - top


def _unchanged(files) -> None:
    """Refuse a read of *files* when one is gone, or is not the file its
    source was opened from (404 ``gone``: the source goes with it), or cannot
    be looked at now (503)."""
    for file in files:
        name = os.path.basename(file["path"])
        try:
            found = os.stat(file["path"])
        except (FileNotFoundError, NotADirectoryError):
            raise ReadRefused(404, "gone", f"{name} is not there any more") from None
        except OSError as exc:
            raise _not_now(name, exc) from exc
        if (found.st_size, found.st_mtime_ns) != (file["size"], file["mtimeNs"]):
            raise ReadRefused(404, "gone", f"{name} has changed since the map opened it")


def _source_in(path) -> dict:
    """The description at *path*, as the server checked and kept it."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _write(path, text) -> None:
    with written_now("What this read writes"), open(path, "w", encoding="utf-8") as handle:
        handle.write(text)

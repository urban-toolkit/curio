"""What map tiles are drawn from: a source's description, and the GDAL VRT a
read writes from it.

A source is one raster, or the files of raster collections side by side on one
grid. Its description is plain JSON: the grid of its cells, the bands drawn,
the files that lie on that grid, each at its place, and its levels, the
smaller copies of it a tile of a low zoom is read from. The sandbox server
checks each description a read answers (:func:`checked`), keeps it in the
source's folder (``util/map_tile_store.py``) and hands it to the reads of
``reads/map_tiles.py``. Each of them writes the VRT of what it reads in its own
folder (:func:`vrt`), from numbers checked here and text escaped here: no VRT
a read made is kept or opened again.

Cells of 8 bits keep their values, beside an alpha band that has a cell drawn
when any band drawn has data there. Cells of every other type are read as
floating-point numbers, NaN where their band has no data
(:data:`CELLS`), so no average of a level mixes in a value that stands for no
data. ``test_map_tiles.py`` draws each type, with each way a raster says where
it has none.
"""
from __future__ import annotations

import json
import math
import re
from xml.sax.saxutils import escape

from utk_curio.common import map_tiles
from utk_curio.sandbox.util.rasters import RasterRefused

#: The format of a source's description and of the record kept beside it. A
#: folder's name is made with it, and a record of another reads as none
#: (``map_tile_store.py``), so a source kept in another is opened anew.
FORMAT = 2

#: The number type a source's VRT gives its bands, by the type its files hold
#: them in: a type that is not here has no color.
CELLS = {
    "uint8": "Byte",
    "int8": "Float32", "uint16": "Float32", "int16": "Float32", "float16": "Float32", "float32": "Float32",
    "uint32": "Float64", "int32": "Float64", "uint64": "Float64", "int64": "Float64", "float64": "Float64",
}

#: The bytes one cell of each of those types takes.
CELL_BYTES = {
    "uint8": 1, "int8": 1, "uint16": 2, "int16": 2, "float16": 2, "float32": 4, "uint32": 4, "int32": 4,
    "uint64": 8, "int64": 8, "float64": 8,
}

#: The most bytes the cells of the bands drawn may take, uncompressed: two
#: billion cells of 8-bit red, green and blue.
MOST_BYTES = 6_000_000_000

#: The most files of a collection one source is made of.
MOST_FILES = 10_000

#: The most collections one source's files are of.
MOST_COLLECTIONS = 32

#: What a refusal of a source larger than a map reads says to do: of a raster,
#: and of a collection's files.
CROP = "crop the raster in the node that makes it, before the map"
FILTER = "filter the collection in a node before the map"

#: What rows that name no raster file are refused with, as a filter that kept
#: none of a collection's leaves.
NO_FILE = "it has no raster file"

#: A source is read as it is up to this many cells on a side; one larger is
#: read at its levels, whose coarsest is no larger.
SMALL_SIDE = 2048

#: A source's levels are made down to this many cells on a side, or fewer.
COARSEST_SIDE = 256

#: How many times coarser than the level before it a raster's own may be. One
#: that leaves out more is read at levels made for it.
WIDEST_STEP = 4.5

#: The most levels a source has.
MOST_LEVELS = 32

#: The colors of a source's bands, as a VRT names them, by their count.
_COLORS = {1: ("Gray",), 3: ("Red", "Green", "Blue")}

#: What a VRT writes before the path of a collection's file, so that GDAL reads
#: the file as a part of one, from its first byte on. It looks for nothing that
#: lies beside such a part: no mask, no smaller copies and no tags. Its option to
#: look for nothing (``GDAL_DISABLE_READDIR_ON_OPEN``) does not do: GDAL 3.9 looks
#: beside a JPEG 2000 file all the same, and the threads in which GDAL 3.12 reads
#: files side by side have no option that the thread of a request sets.
_ALONE = "/vsisubfile/0,"

#: A coordinate system as a description names it: an EPSG code, or WKT.
_CRS = re.compile(r"\A(?:EPSG:[0-9]{1,9}|[A-Z][A-Z_]{2,24}\s*\[.*\])\s*\Z", re.DOTALL)
_MOST_CRS_CHARS = 100_000

#: The largest side of a raster GDAL opens.
_LARGEST_SIDE = 2 ** 31 - 1


class NotASource(ValueError):
    """A description the sandbox does not take from a read, and why."""


# -- what a read answers, checked --------------------------------------------

def checked(source) -> dict:
    """*source*, a description as a read answered it, taken as data: every
    value of the type and within the bounds it must have, in a dict of this
    server's own making. Raises :class:`NotASource` for anything else."""
    if not isinstance(source, dict):
        raise NotASource("a description that is no object")
    width, height = (_whole(source.get(key), key, 1, _LARGEST_SIDE) for key in ("width", "height"))
    transform = _numbers(source.get("transform"), "transform", 6)
    a, b, _c, d, e, _f = transform
    if a * e - b * d == 0:
        raise NotASource("a transform that gives a cell no size")
    crs = source.get("crs")
    if not isinstance(crs, str) or len(crs) > _MOST_CRS_CHARS or not _CRS.match(crs) or not _is_plain(crs, "\n\t\r"):
        raise NotASource("a coordinate system that is neither an EPSG code nor WKT")
    if source.get("cells") not in set(CELLS.values()):
        raise NotASource("cells of no type map tiles are read in")
    bands = _listed(source.get("bands"), "bands", 3)
    if len(bands) not in _COLORS:
        raise NotASource(f"{len(bands)} bands to draw")
    nodata = source.get("nodata")
    bounds, degrees = _box(source.get("bounds"), "bounds"), _box(source.get("degrees"), "degrees")
    cell = _number(source.get("cell"), "cell")
    if cell <= 0:
        raise NotASource("cells of no size")
    files = source.get("files")
    return {
        "format": FORMAT,
        "width": width, "height": height, "transform": transform, "crs": crs,
        "cells": source["cells"],
        "bands": [_whole(band, "bands", 1, 65535) for band in bands],
        "nodata": None if nodata is None else _number(nodata, "nodata"),
        "bounds": bounds, "degrees": degrees, "cell": cell,
        "files": None if files is None else [
            _checked_file(file, width, height) for file in _listed(files, "files", MOST_FILES)
        ],
        "own": _checked_own(source.get("own"), width, height),
        "built": checked_sizes(source.get("built") or []),
        "range": None if source.get("range") is None else checked_range(source["range"]),
    }


def checked_sizes(sizes) -> list:
    """*sizes*, the ``[width, height]`` of each level a read made, finest
    first."""
    return [
        [_whole(side, "a level's side", 1, _LARGEST_SIDE) for side in _pair(size, "a level")]
        for size in _listed(sizes, "levels", MOST_LEVELS)
    ]


def checked_range(found) -> list:
    """*found*, the lowest and the highest value a source's colors run
    between."""
    low, high = (_number(value, "range") for value in _pair(found, "range"))
    if low > high:
        raise NotASource("a range whose low is over its high")
    return [low, high]


def _checked_own(own, width, height) -> list:
    """*own*, each of a raster's own levels that is read, as ``[its number
    among them, width, height]``, finest first."""
    levels = []
    for level in _listed(own or [], "own", MOST_LEVELS):
        if not isinstance(level, list) or len(level) != 3:
            raise NotASource("a level that is not three numbers")
        number, across, down = (_whole(value, "a level", 0, _LARGEST_SIDE) for value in level)
        if not 0 < across <= width or not 0 < down <= height:
            raise NotASource("a level larger than its raster")
        levels.append([number, across, down])
    return levels


def _checked_file(file, width, height) -> dict:
    """*file*, one of the files of a source, at its place on a grid of
    *width* by *height* cells."""
    if not isinstance(file, dict):
        raise NotASource("a file that is no object")
    across, down = (_whole(file.get(key), key, 1, _LARGEST_SIDE) for key in ("width", "height"))
    return {
        "path": plain_path(file.get("path")),
        "x": _whole(file.get("x"), "x", 0, width - 1), "y": _whole(file.get("y"), "y", 0, height - 1),
        "width": across, "height": down,
        "size": _whole(file.get("size"), "size", 0, 2 ** 63),
        "mtimeNs": _whole(file.get("mtimeNs"), "mtimeNs", -2 ** 63, 2 ** 63),
    }


def plain_path(path) -> str:
    """*path*, an absolute path of a file on disk, as a VRT can name it.
    Raises :class:`NotASource` for any other: a name GDAL reads otherwise
    than as a file's (``/vsicurl/``, ``GTIFF_DIR:``), or one that holds a
    character XML does not."""
    if not isinstance(path, str) or not path or len(path) > 4096:
        raise NotASource("a file with no path")
    drive = re.match(r"[A-Za-z]:[\\/]", path)
    if not (path.startswith("/") or drive) or path.startswith("/vsi") or not _is_plain(path):
        raise NotASource("a file whose path is not one of a file on disk")
    return path


def _is_plain(text, allowed="") -> bool:
    """Whether *text* holds only characters XML does, no control character
    but those *allowed*."""
    return all(
        character in allowed or (ord(character) >= 32 and not 0xD800 <= ord(character) <= 0xDFFF
                                 and ord(character) not in (0xFFFE, 0xFFFF))
        for character in text
    )


def _whole(value, what, least, most) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not least <= value <= most:
        raise NotASource(f"{what} that is no whole number from {least} to {most}")
    return value


def _number(value, what) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise NotASource(f"{what} that is no finite number")
    return float(value)


def _numbers(values, what, count) -> list:
    if not isinstance(values, list) or len(values) != count:
        raise NotASource(f"{what} that is not {count} numbers")
    return [_number(value, what) for value in values]


def _pair(value, what):
    if not isinstance(value, list) or len(value) != 2:
        raise NotASource(f"{what} that is not two numbers")
    return value


def _listed(values, what, most) -> list:
    if not isinstance(values, list) or len(values) > most:
        raise NotASource(f"{what} that are no list of at most {most}")
    return values


def _box(value, what) -> list:
    west, south, east, north = _numbers(value, what, 4)
    if not (west < east and south < north):
        raise NotASource(f"{what} that hold no area")
    return [west, south, east, north]


# -- its levels ---------------------------------------------------------------

def levels(source) -> list:
    """The levels *source* is read at, finest first, as ``(kind, number,
    width, height)``: its own cells (``cells``), then either its raster's own
    smaller copies (``own``, by their number among them), or those made for it
    (``built``, by their place in ``overviews.tif``)."""
    found = [("cells", None, source["width"], source["height"])]
    if source["own"]:
        return found + [("own", number, width, height) for number, width, height in source["own"]]
    return found + [("built", place, width, height) for place, (width, height) in enumerate(source["built"])]


def level_for(source, coarser: float) -> int:
    """The place in :func:`levels` of the coarsest level at least as fine as
    a tile whose pixels are *coarser* times as long as the source's cells."""
    chosen = 0
    for place, (_kind, _number, width, height) in enumerate(levels(source)):
        step = max(source["width"] / width, source["height"] / height)
        if step <= coarser * 1.001:
            chosen = place
    return chosen


def levels_down(width: int, height: int) -> int:
    """How many levels are made for a source of *width* by *height* cells: each
    has half as many cells on a side as the one before, until its longer side is
    :data:`COARSEST_SIDE` cells or fewer."""
    count, longer = 0, max(width, height)
    while longer > COARSEST_SIDE:
        count, longer = count + 1, math.ceil(longer / 2)
    return count


def needs_levels(width: int, height: int, own) -> bool:
    """Whether levels are made for a source of *width* by *height* cells,
    whose raster has the levels *own* (``[number, width, height]``): not for
    one of :data:`SMALL_SIDE` cells on a side or fewer, nor for one whose own
    lead down to such a level with no step wider than
    :data:`WIDEST_STEP`."""
    before = max(width, height)
    if before <= SMALL_SIDE:
        return False
    for _number, across, down in own:
        if before <= SMALL_SIDE:
            break
        if before / max(across, down) > WIDEST_STEP:
            return True
        before = max(across, down)
    return before > SMALL_SIDE


# -- the VRT a read writes ----------------------------------------------------

def vrt(source, level: int = 0, *, raster=None, overviews=None, window=None) -> str:
    """The GDAL VRT of *source*, checked (:func:`checked`), at the place
    *level* of its :func:`levels`: its bands to draw as gray, or as red,
    green and blue, and for cells of 8 bits an alpha band after them.

    *raster* is where the read finds the source's one raster, *overviews*
    where it finds the levels made for it. Of a source of several files at its
    own cells, only the files that meet *window*, ``(x, y, width, height)`` in
    cells, are named, all of them without one. Each file at its own cells is
    opened with no smaller copies, so those cells are read whatever its tags
    name, and one of several files with nothing that lies beside it
    (:data:`_ALONE`)."""
    kind, number, width, height = levels(source)[level]
    parts = [_grid_of(source, width, height)]
    if kind == "built":
        pieces, drawn = [_whole_file(overviews, width, height)], _of_overviews
        opened = _opened_at(number - 1) if number else ""
    elif source["files"] is None:
        pieces, drawn = [_whole_file(raster, width, height)], _of_a_raster
        opened = _opened_at(number if kind == "own" else "NONE")
    else:
        pieces, drawn, opened = _files_in(source["files"], window), _of_files, _opened_at("NONE")
    for place, color in enumerate(_drawn_colors(source), start=1):
        parts.append(f'<VRTRasterBand dataType="{source["cells"]}" band="{place}"><ColorInterp>{color}</ColorInterp>')
        parts.append(drawn(source, place, color, pieces, opened))
        parts.append("</VRTRasterBand>")
    parts.append("</VRTDataset>")
    return "\n".join(parts)


def half_vrt(source, path) -> str:
    """The GDAL VRT of *source* with half as many cells on each side, each the
    mean of those with data under it: the first level made for it, read from
    its own VRT (:func:`vrt`), at *path*."""
    width, height = (math.ceil(source[side] / 2) for side in ("width", "height"))
    size = f'xOff="0" yOff="0" xSize="{source["width"]}" ySize="{source["height"]}"'
    empty = "" if source["cells"] == "Byte" else "<NoDataValue>nan</NoDataValue>"
    parts = [_grid_of(source, width, height)]
    for place, color in enumerate(_drawn_colors(source), start=1):
        # The mean a SimpleSource takes counts the cells the alpha band has
        # see-through, as black.
        parts.append(
            f'<VRTRasterBand dataType="{source["cells"]}" band="{place}"><ColorInterp>{color}</ColorInterp>{empty}'
            f'<ComplexSource resampling="average"><SourceFilename relativeToVRT="0">{escape(plain_path(path))}'
            f'</SourceFilename><SourceBand>{place}</SourceBand><SrcRect {size}/>'
            f'<DstRect xOff="0" yOff="0" xSize="{width}" ySize="{height}"/></ComplexSource></VRTRasterBand>'
        )
    parts.append("</VRTDataset>")
    return "\n".join(parts)


def _grid_of(source, width, height) -> str:
    """The start of a VRT of *width* by *height* cells that covers *source*."""
    across, down = source["width"] / width, source["height"] / height
    a, b, c, d, e, f = source["transform"]
    transform = ", ".join(repr(float(value)) for value in (c, a * across, b * down, f, d * across, e * down))
    return (
        f'<VRTDataset rasterXSize="{width}" rasterYSize="{height}"><SRS>{escape(source["crs"])}</SRS>'
        f"<GeoTransform>{transform}</GeoTransform>"
    )


def _drawn_colors(source) -> tuple:
    """The color of each band of *source*'s VRT: gray, or red, green and blue,
    and for cells of 8 bits an alpha band after them."""
    return _COLORS[len(source["bands"])] + (("Alpha",) if source["cells"] == "Byte" else ())


def _of_overviews(source, place, color, pieces, opened) -> str:
    """The band *place* of the levels made for *source*, which hold its
    bands, *color* one of them, as its VRT gave them."""
    empty = "" if source["cells"] == "Byte" else "<NoDataValue>nan</NoDataValue>"
    return empty + "".join(_piece("SimpleSource", piece, place, opened) for piece in pieces)


def _of_a_raster(source, place, color, pieces, opened) -> str:
    """The band *place* of a source of one raster: 8-bit cells as the file
    holds them, any others NaN where the file's band has no data."""
    if color == "Alpha":
        return _alpha(source["bands"], pieces, opened)
    band = source["bands"][place - 1]
    if source["cells"] == "Byte":
        return "".join(_piece("SimpleSource", piece, band, opened) for piece in pieces)
    return "<NoDataValue>nan</NoDataValue>" + "".join(_with_data(piece, band, opened) for piece in pieces)


def _of_files(source, place, color, pieces, opened) -> str:
    """The band *place* of a source of several files: where one has no data,
    the file under it shows, and where none has, an 8-bit band holds the
    value the files say stands for none."""
    if color == "Alpha":
        # A mask or an alpha band is one for all of a file's bands. A value
        # that stands for no data is looked for in each.
        return _alpha(source["bands"] if source["nodata"] is not None else source["bands"][:1], pieces, opened)
    empty = "nan" if source["cells"] != "Byte" else None if source["nodata"] is None else repr(source["nodata"])
    band = source["bands"][place - 1]
    return ("" if empty is None else f"<NoDataValue>{empty}</NoDataValue>") + "".join(
        _with_data(piece, band, opened) for piece in pieces
    )


def _with_data(piece, band, opened) -> str:
    """The cells of *piece*'s band *band* that have data (its own mask
    band)."""
    return _piece("ComplexSource", piece, band, opened, before="<UseMaskBand>true</UseMaskBand>")


def _alpha(bands, pieces, opened) -> str:
    """The alpha band of *pieces*: each of *bands*' mask over the others, so a
    cell is see-through only where none of them has data."""
    return "".join(
        _piece("ComplexSource", piece, f"mask,{band}", opened, after="<NODATA>0</NODATA>")
        for piece in pieces for band in bands
    )


def _piece(kind, piece, band, opened, before="", after="") -> str:
    path, x, y, width, height = piece
    size = f'xSize="{width}" ySize="{height}"'
    return (
        f'<{kind}>{before}<SourceFilename relativeToVRT="0">{path}</SourceFilename>{opened}'
        f'<SourceBand>{band}</SourceBand><SrcRect xOff="0" yOff="0" {size}/>'
        f'<DstRect xOff="{x}" yOff="{y}" {size}/>{after}</{kind}>'
    )


def _opened_at(number) -> str:
    """What has GDAL open a file at its level *number* alone or, for ``NONE``,
    at its own cells with no smaller copies: neither its own nor any that its
    tags, or a file beside it, name."""
    return f'<OpenOptions><OOI key="OVERVIEW_LEVEL">{number}</OOI></OpenOptions>'


def _whole_file(path, width, height) -> tuple:
    return escape(plain_path(path)), 0, 0, width, height


def meets_window(file, window) -> bool:
    """Whether *file*, one of a source's, lies on a cell of *window*, ``(x,
    y, width, height)`` on the source's grid."""
    x, y, width, height = window
    return (
        file["x"] < x + width and file["x"] + file["width"] > x
        and file["y"] < y + height and file["y"] + file["height"] > y
    )


def _files_in(files, window) -> list:
    """Each of *files* that meets *window*, or each without one, as the
    pieces of a VRT, named to be read from its own file alone."""
    return [
        (_ALONE + escape(file["path"]), file["x"], file["y"], file["width"], file["height"])
        for file in files if window is None or meets_window(file, window)
    ]


# -- a collection's files, side by side ---------------------------------------

def side_by_side(rows) -> dict:
    """The grid the raster files of *rows* lie on side by side, rows of a
    collection's index as ``curio_load_collection`` gives them
    (``collections.collection_rows``): its ``width``, ``height`` and
    ``transform``, what every file shares (``dtype``, ``bands``, ``nodata``),
    and the ``files``, each with its ``path`` and its place.

    Every file must be on this machine, georeferenced and north-up, and share
    its coordinate system, cell size, band count, number type and no-data
    value. Otherwise they are refused with the first that is not so, in words
    that read after the input's name and "cannot be drawn"."""
    rows = rows[rows["kind"] == "raster"]
    if rows.empty:
        raise RasterRefused(422, "not-a-raster", NO_FILE)
    if len(rows) > MOST_FILES:
        raise RasterRefused(422, "too-large", (
            f"it has {len(rows):,} files, more than the {MOST_FILES:,} that are drawn side by side; {FILTER}"
        ))
    _all_here(rows)
    unplaced = rows[rows["transform"].isna()] if "transform" in rows.columns else rows
    if not unplaced.empty:
        first = unplaced.iloc[0]
        reason = first.get("probe_error") if isinstance(first.get("probe_error"), str) else "no georeferencing"
        raise RasterRefused(422, "not-placed", f"{first['relpath']} cannot be placed on a map: {reason}")
    for column in ("crs", "res", "bands", "dtype", "nodata"):
        if column in rows.columns:
            _all_alike(column, rows[column].dropna().astype(str).unique())
    places = [_placed(row) for row in rows.to_dict("records")]
    transforms = [place["transform"] for place in places]
    x_res, y_res = transforms[0][0], transforms[0][4]
    if any(abs(t[1]) > 1e-12 or abs(t[3]) > 1e-12 or t[0] <= 0 or t[4] >= 0 for t in transforms):
        raise RasterRefused(422, "rotated", "a file of it is rotated, and only north-up files are drawn side by side")
    for place, (a, _b, _c, _d, e, _f) in zip(places, transforms):
        # Half a cell or more off by the file's far edge.
        if abs(a - x_res) * place["width"] * 2 >= x_res or abs(e - y_res) * place["height"] * 2 >= -y_res:
            _all_alike("cell size", [f"{x_res:.10g} by {-y_res:.10g}", f"{a:.10g} by {-e:.10g}"])
    west = min(t[2] for t in transforms)
    north = max(t[5] for t in transforms)
    east = max(t[2] + place["width"] * t[0] for t, place in zip(transforms, places))
    south = min(t[5] + place["height"] * t[4] for t, place in zip(transforms, places))
    files = [{
        "path": place["path"], "width": place["width"], "height": place["height"],
        "x": int(round((t[2] - west) / x_res)), "y": int(round((north - t[5]) / -y_res)),
    } for t, place in zip(transforms, places)]
    declared = rows["nodata"].dropna() if "nodata" in rows.columns else []
    nodata = float(declared.iloc[0]) if len(declared) else None
    return {
        "width": max(int(math.ceil((east - west) / x_res - 1e-6)), max(f["x"] + f["width"] for f in files)),
        "height": max(int(math.ceil((north - south) / -y_res - 1e-6)), max(f["y"] + f["height"] for f in files)),
        "transform": [x_res, 0.0, west, 0.0, y_res, north],
        "dtype": str(rows["dtype"].iloc[0]), "bands": int(rows["bands"].iloc[0]),
        "nodata": nodata if nodata is not None and math.isfinite(nodata) else None,
        "files": files,
    }


def _all_here(rows) -> None:
    """Refuse *rows* when the files of some are not on this machine, with how
    many (``path``: None for one that is not)."""
    missing = rows[rows["path"].isna()]
    if missing.empty:
        return
    first = missing.iloc[0]["relpath"]
    if len(rows) == 1:
        found = f"{first} is not on this machine yet"
    elif len(missing) == 1:
        found = f"1 of its {len(rows):,} files is not on this machine yet: {first}"
    else:
        found = f"{len(missing):,} of its {len(rows):,} files are not on this machine yet, {first} among them"
    raise RasterRefused(422, "files-missing", f"{found}; cache the collection's files first")


def _all_alike(column, values) -> None:
    """Refuse a collection's files that hold several *values* of *column*."""
    if len(values) > 1:
        raise RasterRefused(422, "files-differ", f"its files differ in {column}: {', '.join(map(str, values[:4]))}")


def _placed(row) -> dict:
    """The place of the file of the index's *row*."""
    try:
        transform = [float(value) for value in json.loads(row["transform"])[:6]]
        width, height = int(row["width"]), int(row["height"])
        if len(transform) != 6 or not all(map(math.isfinite, transform)) or width < 1 or height < 1:
            raise ValueError("no grid")
    except (TypeError, ValueError):
        raise RasterRefused(
            422, "not-placed", f"{row['relpath']} cannot be placed on a map: no georeferencing",
        ) from None
    return {"transform": transform, "width": width, "height": height, "path": row["path"]}


def refuse_too_large(width, height, bands, dtype, *, collection=False) -> None:
    """Refuse a source of *width* by *height* cells whose *bands* drawn, of
    *dtype*, take more than :data:`MOST_BYTES`."""
    held = width * height * bands * CELL_BYTES[dtype]
    if held > MOST_BYTES:
        raise RasterRefused(422, "too-large", (
            f"its cells take {held / 1e9:,.1f} GB ({width:,} by {height:,}, "
            f"{bands} band{'' if bands == 1 else 's'} of {dtype}), more than the "
            f"{MOST_BYTES / 1e9:g} GB a map reads; {FILTER if collection else CROP}"
        ))


def web_cell(bounds, width: int, height: int) -> float:
    """The side of a source's cell in EPSG:3857, whose *width* by *height*
    cells lie in *bounds* there."""
    return math.hypot(bounds[2] - bounds[0], bounds[3] - bounds[1]) / math.hypot(width, height)


def web_place(box) -> tuple:
    """``(degrees, bounds)`` of *box*, a source's ``(west, south, east,
    north)`` in longitude and latitude: that box within the square web maps
    draw, in degrees and in EPSG:3857. A box whose west is past its east
    crosses the antimeridian, and is taken around the whole world. Refuses one
    that is not finite, or that lies outside the square."""
    west, south, east, north = box
    if not all(math.isfinite(value) for value in box):
        raise RasterRefused(422, "not-placed", "its coordinate system gives it no place on a web map")
    if west > east:
        west, east = -180.0, 180.0
    west, east = max(west, -180.0), min(east, 180.0)
    south, north = max(south, -map_tiles.EDGE_LATITUDE), min(north, map_tiles.EDGE_LATITUDE)
    if not (west < east and south < north):
        raise RasterRefused(422, "not-placed", "it lies outside the part of the world a web map draws")
    return [west, south, east, north], list(map_tiles.web_box(west, south, east, north))

"""A geo table as one PMTiles file of vector map tiles, which other map tools
and web pages draw piece by piece: what ``curio_export`` writes for a file name
that ends in ``.pmtiles`` (``exports.write``).

GDAL cuts the tiles. What it loses without an error is kept, said, or stops the
write:

- a tile past 500 KB or 200,000 rows it writes coarser (:data:`NO_LIMITS`);
- an area that crosses itself it leaves out wherever a tile's edge cuts it, so
  such an area is mended first (:func:`_on_the_web_map`);
- a row that shrinks to a point it leaves out: the node says how many the
  deepest zoom lacks (:func:`_too_small`);
- a write that failed can leave a part of the file, and one that met a full
  disk at its end can say nothing. So GDAL writes in a folder of this write's
  own, and the file is read back before it takes its name.

The layer in the file is called as the file is, and each piece of a row has the
row's number, from 0, as its id. The same table under the same name gives the
same bytes, but for a row that is a collection of shapes of several kinds,
which GDAL's threads write in any order.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import struct
import tempfile
import warnings

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyogrio
import shapely

from utk_curio.sandbox.reads import geo_open
from utk_curio.sandbox.util import codec

#: The deepest zoom, whose tiles a map draws larger past it.
DEEPEST = 15
#: The side of the web map (EPSG:3857), and a step of the grid a corner lies on
#: at the deepest zoom, in its units. A corner moves by half a step's diagonal
#: at most: 0.16 m on the ground at 41 degrees north, 0.21 at the equator.
WORLD = 2 * math.pi * 6378137
STEP = WORLD / 2 ** DEEPEST / 4096
#: No tile reaches these. GDAL warns of a tile past its own limits, and says
#: nothing of one past a limit it was given.
NO_LIMITS = {"MAX_SIZE": 2 ** 31 - 1, "MAX_FEATURES": 2 ** 31 - 1}
#: What GDAL calls a row's id and its shape as it reads a table, and the id as
#: it reads the file back. A column of the table called so gets ``_1`` after it.
ROW, SHAPE, ROW_READ = "OGC_FID", "wkb_geometry", "mvt_id"


def write(frame, path: str) -> None:
    """Write the geo table *frame* to *path* as vector map tiles, whole or not
    at all, from the zoom where it lies on a tile or two to the deepest."""
    name = os.path.basename(path)
    shapes = _on_the_web_map(frame, name)
    west, south, east, north = shapely.total_bounds(shapes)
    first = min(DEEPEST, max(0, math.floor(math.log2(WORLD / max(east - west, north - south, STEP)))))
    with tempfile.TemporaryDirectory(prefix=".tiles-", dir=os.path.dirname(os.path.abspath(path))) as work:
        made = os.path.join(work, name)
        _by_gdal(_table(frame, shapes), made, first)
        lacking = np.setdiff1d(np.arange(len(shapes)), _rows_of(made))
        bare = shapely.is_missing(shapes[lacking]) | shapely.is_empty(shapes[lacking])
        if not _too_small(shapes[lacking[~bare]]):
            raise _not_whole(name, "rows are missing that it has room for. The disk may be full.")
        os.replace(made, path)
    for left_out, why in ((~bare, "too small to draw at its deepest zoom"), (bare, "with no shape")):
        if left_out.any():
            print(f"{name} leaves out {int(left_out.sum()):,} of {len(shapes):,} rows, {why}.")


def _not_whole(name: str, why: str) -> OSError:
    return OSError(f"{name} could not be written whole, so there is no file: {why}")


def _on_the_web_map(frame, name: str):
    """The shapes of *frame* in EPSG:3857, each area that crosses itself mended.
    A layer the web map has no place for is refused, saying what to do."""
    if frame.crs is None:
        raise ValueError(
            f"{name} needs to know where the layer lies, and it has no coordinate system. In the node above, give it "
            'the one its numbers are in: layer.set_crs("EPSG:4326") for longitude and latitude.'
        )
    shapes = np.array(geo_open.in_crs(frame.geometry, "EPSG:3857"), dtype=object)
    there = ~(shapely.is_missing(shapes) | shapely.is_empty(shapes))
    if not there.any():
        raise ValueError(
            f"{name} would be empty: no row of the layer has a shape. Look at the node above, or name the file "
            f"{os.path.splitext(name)[0]}.geojson to save the layer as it is."
        )
    off = ~(np.abs(shapely.bounds(shapes[there])) <= WORLD / 2 + 1).all(axis=1)
    if off.any():
        raise ValueError(
            f"{name} has no place for {int(off.sum()):,} of {len(shapes):,} rows: they lie off the web map, which ends "
            f"85 degrees north and south. Check the layer's coordinate system ({frame.crs.name}), or cut it there."
        )
    crossed = (shapely.get_dimensions(shapes) == 2) & ~shapely.is_valid(shapes)
    shapes[crossed] = shapely.make_valid(shapes[crossed], method="structure", keep_collapsed=False)
    return shapes


def _table(frame, shapes):
    """The table GDAL reads: *shapes*, the number of each row, and the columns
    of *frame*, with its index as the page shows it (``codec.index_as_columns``)."""
    columns = codec.index_as_columns(pd.DataFrame(frame.drop(columns=frame.geometry.name)))
    # Marked as a shape is, or pyogrio makes an empty column of it in the file.
    row = pa.field(ROW, pa.int64(), metadata={"ARROW:extension:name": "ogc.wkb"})
    own = pa.schema([(SHAPE, pa.large_binary()), row])
    table = pa.table([shapely.to_wkb(shapes), np.arange(len(shapes))], schema=own)
    for place, name in enumerate(codec._stored_column_names([ROW, SHAPE, ROW_READ, *columns.columns])[3:]):
        table = table.append_column(name, _column(columns.iloc[:, place]))
    return table


def _column(values):
    """The column *values* as a tile holds it: numbers, truths and text as they
    are, a time as ISO writes it, a list or a dict as JSON, any other value as
    its text. A missing value is left out, and so is an infinite number: with
    one, the file's description of itself is no JSON a browser reads."""
    plain = values.astype(object)
    try:
        column = pa.array(plain if str(values.dtype) == "category" else values, from_pandas=True)
        if pa.types.is_floating(column.type):
            return pc.if_else(pc.is_finite(column), column, None)
        if pa.types.is_integer(column.type):
            return column.cast(pa.int64())
        if pa.types.is_boolean(column.type) or pa.types.is_string(column.type) or pa.types.is_large_string(column.type):
            return column
    except (pa.ArrowException, OverflowError, TypeError, ValueError):
        pass  # Values of several kinds, or a whole number past 64 bits: as text.
    return pa.array([None if codec._is_missing_value(value) else _text(value) for value in plain], pa.string())


def _text(value) -> str:
    value = codec._make_serializable(value)
    if isinstance(value, (bool, dict, list)):
        return json.dumps(codec._json_safe_value(value), ensure_ascii=False, default=str)
    return str(value)


def _by_gdal(table, path: str, first: int) -> None:
    """Have GDAL write *table* to *path*, from the zoom *first* to the deepest.
    A warning of GDAL's is an error."""
    name = os.path.basename(path)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            pyogrio.write_arrow(table, path, driver="PMTiles", geometry_name=SHAPE, geometry_type="Unknown",
                                crs="EPSG:3857", MINZOOM=first, MAXZOOM=DEEPEST, **NO_LIMITS)
        except RuntimeError as failed:
            # Cut, and from None: GDAL's words can hold all of a statement that failed.
            raise _not_whole(name, f"{str(failed)[:200]} The disk may be full.") from None
    said = [str(each.message) for each in caught if issubclass(each.category, RuntimeWarning)]
    if said:
        raise _not_whole(name, " ".join(said))


def _rows_of(path: str):
    """The number of each row the deepest zoom of the file at *path* has a piece
    of. The file has to be as long as it says it is: GDAL reads one cut short as
    one with fewer rows. It is read uncut, since a piece that lies on a tile's
    edge is in no tile once each is cut there."""
    with contextlib.suppress(KeyError, OSError, RuntimeError, struct.error):
        with open(path, "rb") as file:
            tiles_at, tiles_long = struct.unpack_from("<QQ", file.read(127), 56)
        if tiles_at + tiles_long == os.path.getsize(path):
            options = {"columns": [ROW_READ], "ignore_geometry": True, "use_arrow": True, "CLIP": "NO"}
            return geo_open.vector(path, engine="pyogrio", **options)[ROW_READ]
    raise _not_whole(os.path.basename(path), "what GDAL wrote does not read back. The disk may be full.")


def _too_small(shapes) -> bool:
    """Whether the deepest zoom has no room for any of *shapes*: each line of
    one lies within two steps of the grid, and each area is nowhere wider."""
    parts = shapely.get_parts(shapes)
    kinds = shapely.get_dimensions(parts)
    west, south, east, north = shapely.bounds(parts).T
    longer = np.maximum(east - west, north - south) > 2 * STEP
    return bool(np.where(kinds == 2, shapely.is_empty(shapely.buffer(parts, -STEP)), (kinds != 0) & ~longer).all())

"""Rasters between Python nodes and Autark nodes.

A Python node's raster is a rasterio dataset, stored by its file's path. An
Autark node loads a raster from GeoTIFF bytes (autk-db's ``loadGeoTiff``), so
``GET /raster`` serves an artifact's raster as a GeoTIFF, written afresh by GDAL
so that whatever the source is (a GeoTIFF, the VRT Mosaic Rasters writes, a
JPEG 2000 tile) the browser reads one format, with its nodata in the file. The
``X-Curio-Raster`` header describes it: size, bands, CRS, transform, nodata.
A raster larger than the caller can load is refused with its size before any
of it is written.

The other way, an Autark node hands a raster on as autk-db's ``getRaster``
collection, in an envelope (``utils/raster/rasterWire.ts`` in the frontend):
each band base64 of little-endian float32 with rows from south to north, and
the grid the cells lie on. A Python node receives it as a rasterio dataset
rebuilt here on a GeoTIFF file of its own, so Python code keeps Curio's raster
contract: a raster is a ``rasterio.io.DatasetReader``. Both sides run the cases
in ``rasterWire.cases.json``.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

#: The response header the raster route describes the raster in, as JSON.
RASTER_META_HEADER = "X-Curio-Raster"

#: The key a band's values are written under in an envelope.
WIRE_BAND_KEY = "float32le"

#: Long WKT is cut to this many characters in the header.
_WKT_CHARS = 256


class RasterRefused(Exception):
    """A raster the route will not serve, with the status and what it read."""

    def __init__(self, status: int, code: str, message: str, meta: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.meta = meta


def is_dataset(value) -> bool:
    """Whether *value* is an open rasterio dataset, without importing rasterio.
    While another thread imports it, its module is there before what it holds
    is, and no value is one yet."""
    opened = getattr(sys.modules.get("rasterio"), "io", None)
    return opened is not None and isinstance(value, opened.DatasetReader)


def epsg_name(crs) -> str | None:
    """``EPSG:<code>`` for a CRS that has one, else None."""
    if crs is None:
        return None
    code = crs.to_epsg()
    return f"EPSG:{code}" if code else None


def raster_meta(dataset) -> dict:
    """What the browser needs to know of a raster to load and place it, which
    the raster route's ``X-Curio-Raster`` header gives."""
    crs = dataset.crs
    name = epsg_name(crs)
    t = dataset.transform
    nodata = dataset.nodata
    # NaN or an infinity is no number JSON can carry; autk-db reads every
    # non-finite cell as nodata anyway.
    if nodata is not None and not math.isfinite(float(nodata)):
        nodata = None
    return {
        "width": int(dataset.width),
        "height": int(dataset.height),
        "count": int(dataset.count),
        "crs": name,
        "crsWkt": crs.to_wkt()[:_WKT_CHARS] if crs is not None and name is None else None,
        "transform": [t.a, t.b, t.c, t.d, t.e, t.f],
        "nodata": None if nodata is None else float(nodata),
        "dtype": dataset.dtypes[0] if dataset.count else None,
    }


def described(dataset) -> dict:
    """What ``/get`` says of a raster beside its file's path, which a chip's
    preview shows (``readInputPreview``): what the raster route's header says
    of it (:func:`raster_meta`), with each band's label, its description,
    else None."""
    return {**raster_meta(dataset), "bands": [label or None for label in dataset.descriptions]}


def close_datasets(value) -> None:
    """Close the rasterio dataset *value* is, and each one it holds in lists,
    tuples and dicts, at any depth; anything else is left as it is."""
    pending, walked = [value], set()
    while pending:
        item = pending.pop()
        if isinstance(item, (dict, list, tuple)):
            if id(item) not in walked:
                walked.add(id(item))
                pending.extend(item.values() if isinstance(item, dict) else item)
        elif is_dataset(item):
            item.close()


#: A key a page reads as a whole number, an array index: 0 to 2**32 - 2,
#: written with no sign and no leading zero.
_INDEX_KEY = re.compile(r"^(0|[1-9][0-9]*)$")


def page_order(keys) -> list:
    """*keys*, a dict's, in the order a page reads them (JavaScript's
    ``Object.entries``): the keys that are whole numbers first, by their
    value, then the others as the dict holds them."""
    keys = list(keys)
    numbers = [key for key in keys if _INDEX_KEY.match(str(key)) and int(str(key)) < 2 ** 32 - 1]
    return sorted(numbers, key=lambda key: int(str(key))) + [key for key in keys if key not in numbers]


def _parts(value):
    """The parts ``part`` counts in *value*: a tuple's or a list's items, or a
    dict's values in the order a page reads its keys (:func:`page_order`),
    which is the order the canvas reads a dict of frames in, a tuple of them
    named by key (``keyedFramesAsOutputs``), and so counts its parts in. None
    for anything else."""
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, dict):
        return [value[key] for key in page_order(value)]
    return None


def part_at(value, part):
    """The part *part* counts to in *value* (:func:`_parts`), else None. A
    Python node's raster an input holds inline is read at its ``part`` so,
    in the sandbox (:func:`raster_artifact`, through
    ``stored_inputs.raster_from_output``) and as an isolated run stages it
    (``staging._staged_raster_part``)."""
    parts = _parts(value)
    return parts[part] if parts is not None and 0 <= part < len(parts) else None


def raster_artifact(art_id, *, session_id=None, part=None, saved_paths=None):
    """The rasterio dataset an artifact holds, by the one reader rule.

    ``part`` picks one item of a Python tuple, or one value of a dict, counted
    as the canvas counts them (:func:`raster_part`). The store first, then a
    saved output's own file (*saved_paths*, ``parsers.load_artifact``), as
    ``/get`` reads. A Python node's raster an input holds inline is read by it
    too (``stored_inputs.raster_from_output``).
    """
    from utk_curio.sandbox.util.parsers import load_artifact

    value = load_artifact(art_id, session_id=session_id, saved_paths=saved_paths)
    return raster_part(value, part, art_id)


def raster_part(value, part, name):
    """The rasterio dataset *value*, the value of the artifact *name*, is, or
    holds at ``part``: one item of a Python tuple, or one value of a dict,
    counted as the canvas counts them (:func:`_parts`). Each other raster
    *value* holds is closed, and so is each one when it is refused."""
    if part is not None:
        parts = _parts(value)
        if parts is None or not 0 <= part < len(parts):
            close_datasets(value)
            raise RasterRefused(404, "not-found", f"artifact {name} has no part {part}")
        chosen = parts[part]
        close_datasets([item for index, item in enumerate(parts) if index != part])
        value = chosen
    if not is_dataset(value):
        close_datasets(value)
        raise RasterRefused(422, "not-a-raster", f"artifact {name} is not a raster")
    return value


def checked_meta(dataset, *, max_cells=None, max_side=None) -> dict:
    """What the raster route's header says of *dataset* (:func:`raster_meta`),
    or :class:`RasterRefused` with it when the raster is larger than the
    caller can load: more cells than *max_cells*, or a side longer than
    *max_side*."""
    meta = raster_meta(dataset)
    width, height = meta["width"], meta["height"]
    if (max_cells and width * height > max_cells) or (max_side and max(width, height) > max_side):
        raise RasterRefused(413, "too-large", f"the raster is {width} by {height} cells", meta)
    return meta


def write_geotiff(dataset, target) -> None:
    """Write the raster to the file *target* as a GeoTIFF, by GDAL, with its
    nodata in the file, checked whole as the write ends: a write that
    fails, or that GDAL left cut short, raises and leaves no file
    (``geo_open.copy_raster``)."""
    from utk_curio.sandbox.reads import geo_open

    geo_open.copy_raster(dataset, target, driver="GTiff", COMPRESS="DEFLATE")


# ---------------------------------------------------------------------------
# Autark's raster collection, for a Python node
# ---------------------------------------------------------------------------

def is_raster_envelope(value) -> bool:
    """Whether *value* is an Autark raster envelope: ``{dataType: 'raster', data}``
    whose data is a collection with its grid."""
    if not isinstance(value, dict) or value.get("dataType") != "raster":
        return False
    data = value.get("data")
    return isinstance(data, dict) and data.get("type") == "FeatureCollection" and "grid" in data


def envelope_arrays(envelope):
    """``(grid, band ids, values)`` of an envelope: values as a float32 array of
    shape (bands, height, width), rows from north to south as rasterio reads."""
    import numpy as np

    data = envelope["data"]
    grid = data["grid"]
    width, height = int(grid["width"]), int(grid["height"])
    properties = data["features"][0]["properties"]
    if int(properties.get("rasterResX", -1)) != width or int(properties.get("rasterResY", -1)) != height:
        raise ValueError("the raster's size does not match its grid")
    ids = [str(band["id"]) for band in properties.get("bands") or []]
    if not ids:
        raise ValueError("the raster has no bands")
    planes = []
    for band in ids:
        wire = properties.get(band)
        if not isinstance(wire, dict) or not isinstance(wire.get(WIRE_BAND_KEY), str):
            raise ValueError(f"band {band} holds no values")
        values = np.frombuffer(base64.b64decode(wire[WIRE_BAND_KEY]), dtype="<f4")
        if values.size != width * height:
            raise ValueError(f"band {band} does not hold one value per cell")
        # autk-db keeps row 0 at the south edge; a GeoTIFF starts at the north.
        planes.append(values.reshape(height, width)[::-1])
    return grid, ids, np.stack(planes).astype("float32")


def envelope_transform(grid):
    """The affine transform of an envelope's grid."""
    from affine import Affine

    return Affine(float(grid["resX"]), 0.0, float(grid["originX"]),
                  0.0, float(grid["resY"]), float(grid["originY"]))


def band_labels(envelope, ids):
    """The label of each band *ids* names, as the envelope's raster lists its
    bands (a heatmap's ``<aggregateFn>_<table>``), else the band's id."""
    listed = envelope["data"]["features"][0]["properties"].get("bands") or []
    labels = {str(band.get("id")): band.get("label") for band in listed if isinstance(band, dict)}
    return [str(labels.get(band) or band) for band in ids]


def raster_from_envelope(envelope, directory):
    """The rasterio dataset an Autark raster envelope describes, opened from a
    GeoTIFF written into *directory* (named after its content, so the same
    raster is written once), each band described by its label, in the
    coordinate system of the EPSG code its grid names (``EPSG:32616``,
    ``geo_open.authority_crs``), else none. One a ``shade`` pass measured
    says within how many degrees it took the sun's directions as one, in its
    ``sun_tolerance`` tag, so that a node which compares two can refuse two
    that differ. The file takes its name only once it is written whole: a
    write that fails, or that GDAL left cut short, raises and leaves no file
    (``geo_open.new_geotiff``)."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.input_layers import authority_code

    grid, ids, values = envelope_arrays(envelope)
    named = authority_code(grid.get("crs"))
    epsg = int(named[1]) if named and named[0].upper() == "EPSG" and named[1].isdigit() else None
    labels = band_labels(envelope, ids)
    properties = envelope["data"]["features"][0]["properties"]
    tags = {"sun_tolerance": str(properties["sun_tolerance"])} if "sun_tolerance" in properties else None
    digest = hashlib.sha256(
        json.dumps({key: grid[key] for key in sorted(grid)}, sort_keys=True).encode("utf-8")
        + "\0".join(ids).encode("utf-8")
        + "\0".join(labels).encode("utf-8")
        + (json.dumps(tags).encode("utf-8") if tags else b"")
        + values.tobytes()
    ).hexdigest()[:24]
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"autark-raster-{digest}.tif"
    if not path.exists():
        partial = folder / f".autark-raster-{digest}.{os.getpid()}.tif"
        geo_open.new_geotiff(
            partial, values, descriptions=labels, tags=tags,
            width=int(grid["width"]), height=int(grid["height"]), count=len(ids),
            dtype="float32", crs=None if epsg is None else geo_open.authority_crs(f"EPSG:{epsg}"),
            transform=envelope_transform(grid), nodata=float("nan"),
        )
        os.replace(partial, path)
    else:
        # In use again: the store's sweep removes a file under ``artifacts/``
        # only once nothing has used it for days (``parsers.forget_made_before``).
        with contextlib.suppress(OSError):
            os.utime(path)
    return geo_open.raster(path)


def rasters_for_python(value, directory, several=False):
    """A Python node's input with each Autark raster envelope in it, at the top
    or one of its parts, made a rasterio dataset; anything else as it came.
    With *several*, *value* is the list of a node's inputs, each read so: an
    Autark node's layers are one of them, a list of their own. So is each of
    the inputs gathered on one circle (``stored_inputs.Gathered``), which stay
    told apart until ``input_names.split_inputs`` gives the node its own.
    The dataset keeps the name, the layer type and the workspace its envelope
    gives it in its ``metadata``, as a table an Autark node hands on does
    (``stored_inputs.keep_layer_identity``), so a layer chip finds it by its
    name (``input_layers.curio_layer``).

    *directory* is where the rebuilt files go, or a function that returns it,
    called only when there is one to write.
    """
    from utk_curio.sandbox.util.stored_inputs import Gathered, keep_layer_identity

    if isinstance(value, Gathered):
        return type(value)(rasters_for_python(item, directory) for item in value)
    if several and isinstance(value, (list, tuple)):
        read = [rasters_for_python(item, directory) for item in value]
        if all(now is came for now, came in zip(read, value)):
            return value
        return tuple(read) if isinstance(value, tuple) else read

    def folder():
        return directory() if callable(directory) else directory

    def opened(envelope, target):
        return keep_layer_identity(raster_from_envelope(envelope, target), envelope)

    if is_raster_envelope(value):
        return opened(value, folder())
    if isinstance(value, (list, tuple)) and any(is_raster_envelope(item) for item in value):
        target = folder()
        items = [opened(item, target) if is_raster_envelope(item) else item for item in value]
        return tuple(items) if isinstance(value, tuple) else items
    return value


def python_raster_dir() -> Path:
    """Where an in-process run writes the rasters it rebuilds: beside the
    artifacts, so a node that returns one hands on a file that stays."""
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    folder = _shared_data_dir() / "artifacts"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# ---------------------------------------------------------------------------
# A window of a raster
# ---------------------------------------------------------------------------

def window_of(dataset, bounds, name: str):
    """The window of *dataset* that ``bounds = (west, south, east, north)``, in
    the raster's CRS, covers: the whole cells whose centres lie inside the
    bounds, on the raster's own grid. Refused, in a sentence, when the bounds
    are not a box, when they reach past the raster, or when they hold no cell's
    centre."""
    from rasterio.windows import Window

    try:
        west, south, east, north = (float(value) for value in bounds)
    except (TypeError, ValueError):
        raise ValueError(
            f"bounds are four numbers, (west, south, east, north), in {name}'s CRS, not {bounds!r}."
        ) from None
    if not all(math.isfinite(v) for v in (west, south, east, north)) or west >= east or south >= north:
        raise ValueError(
            f"bounds {(west, south, east, north)} are not (west, south, east, north) with west "
            "less than east and south less than north."
        )
    t = dataset.transform
    if t.b != 0 or t.d != 0:
        raise ValueError(f"{name} is rotated, so bounds cannot pick a window of it; warp it to a north-up grid first.")
    cols = sorted(((west - t.c) / t.a, (east - t.c) / t.a))
    rows = sorted(((north - t.f) / t.e, (south - t.f) / t.e))
    first_col, last_col = math.ceil(cols[0] - 0.5), math.floor(cols[1] - 0.5)
    first_row, last_row = math.ceil(rows[0] - 0.5), math.floor(rows[1] - 0.5)
    covers = dataset.bounds
    crs = epsg_name(dataset.crs) or "its CRS"
    if first_col < 0 or first_row < 0 or last_col >= dataset.width or last_row >= dataset.height:
        raise ValueError(
            f"bounds {(west, south, east, north)} reach past {name}, which covers west {covers.left}, "
            f"south {covers.bottom}, east {covers.right} and north {covers.top} in {crs}. "
            "Pick bounds inside it."
        )
    if last_col < first_col or last_row < first_row:
        raise ValueError(f"bounds {(west, south, east, north)} hold no cell centre of {name}; widen them.")
    return Window(first_col, first_row, last_col - first_col + 1, last_row - first_row + 1)


def read_window(dataset, bounds, output_file, *, name: str = "the raster"):
    """The cells of *dataset* inside *bounds* (:func:`window_of`), every band
    at the raster's own number type, nodata and cell size, as a rasterio
    dataset of their own: a GeoTIFF *output_file(name)* places, named after its
    content, which takes that name only once it is written whole: a write
    that fails, or that GDAL left cut short, raises and leaves no file
    (``geo_open.new_geotiff``)."""
    from utk_curio.sandbox.reads import geo_open

    window = window_of(dataset, bounds, name)
    values = dataset.read(window=window)
    transform = dataset.window_transform(window)
    profile = {
        "width": int(window.width),
        "height": int(window.height),
        "count": int(dataset.count),
        "dtype": dataset.dtypes[0],
        "crs": dataset.crs,
        "transform": transform,
        "nodata": dataset.nodata,
        "compress": "deflate",
    }
    digest = hashlib.sha256(
        json.dumps([list(transform)[:6], str(dataset.crs), repr(dataset.nodata), values.dtype.str,
                    list(values.shape)]).encode("utf-8")
        + values.tobytes()
    ).hexdigest()[:24]
    path = output_file(f"window-{digest}.tif")
    if not os.path.exists(path):
        partial = f"{path}.{os.getpid()}.partial"
        geo_open.new_geotiff(
            partial, values, descriptions=[description or None for description in dataset.descriptions],
            tags=dataset.tags(), **profile,
        )
        os.replace(partial, path)
    return geo_open.raster(path)

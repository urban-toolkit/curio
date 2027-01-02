"""The helpers node code uses to reach what the account's catalogs hold.

``curio_load_data("<id>")``
    A Data Catalog dataset, read the way its format is read: a table, a
    GeoDataFrame, a raster, a JSON document, the parts of a multi-output result
    in the tuple, list or dict its node returned (each table its part's label
    in ``metadata["partLabel"]``),
    a collection's index, an onnxruntime session for an ONNX model, or an
    xarray Dataset for a NetCDF file. A layer group (an OSM extract or a
    GeoPackage of several layers) is a dict of its layers by name, each read
    as its own id is. For a GeoTIFF,
    ``curio_load_data("<id>", bounds=(west, south, east, north))`` reads only
    the cells inside the bounds, in the raster's CRS, at its own cell size.
    For a dataset of several files (a ``bundle``),
    ``curio_load_data("<id>", part="<file>")`` reads the one its
    ``bundle.json`` lists under that file name or label, and ``bounds`` then
    windows it if it is a GeoTIFF.
``curio_data_path("<id>")``
    The dataset's file, for a reader of your own (``pd.read_csv(..., sep=";")``,
    ``netCDF4.Dataset(...)``). A folder or a file outside Curio, named by its
    whole path instead, is given back as it is: the backend looked at it before
    the run (``execution/named_paths.py``).
``curio_load_collection("<id>")``
    A collection's index, one row per file with a readable ``path``.
``curio_load_tiles(photo, bounds=(west, south, east, north))``
    Tiles of a photo kept as map tiles, one row per tile with a readable
    ``path``: those of a box in degrees, or those ``tiles=[...]`` names by
    their ids. The backend reads the call in the code and sends its tiles with
    the run.
``curio_load_runs(setup)``
    The folder with what a server has of the runs of a setup, an input of the
    node (``util/loaded_runs.py``). The backend reads this call in the code too.
``curio_load_model("<id>")``
    A Model Catalog model: its ``id``, ``folder``, ``manifest`` and ``path``,
    the ``.onnx`` file or checkpoint folder its manifest's entry names. Node
    code, or its package's module, opens it itself: an ONNX model in an
    onnxruntime session
    (``ort.InferenceSession(model.path, providers=["CPUExecutionProvider"])``),
    a segmentation model with the Segmentation package's ``segment_images``.

The backend resolves each id a node's code names, for the account running it,
and sends the paths, the formats, the collections, the models and the map tiles
with the code. The in-process worker and the isolated child install the same helpers
through :func:`install_catalog_helpers`; only how a path resolves differs
(absolute in process, staged copies under isolation).

The names these replaced (``curio_dataset_path``, ``curio_collection``,
``curio_model``) are not aliases: calling one raises an error that names its
replacement, so a saved dataflow says what to change. So do the raster math
helpers every Python node used to have (``curio_raster_calculate``,
``curio_raster_statistics``): raster math is the Rasterization package's, in the
Raster Calculator's code (``scout_rasters.raster_algebra``). So does a loaded
model's ``run`` (:data:`RUN_REMOVED`): node code runs a model's graph in an
onnxruntime session of its own. So does ``curio_segment``
(:data:`SEGMENT_REMOVED`): a segmentation model's node calls the Segmentation
package's ``segment_images``, from its module ``semantic_segmentation``.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
from typing import Any, Callable

#: The format of a layer group's entry among a run's formats: the group's
#: layers, in its order, each as ``[name, dataset id]`` under ``layers``.
#: The group has no file; each layer has its own path and format.
LAYER_GROUP_FORMAT = "layer-group"

#: The most datasets a run reads by the ids its code names, as the backend's
#: scan finds them (``code_refs.MAX_DATASET_IDS``), with the paths it names...
MAX_NAMED_DATASETS = 32
#: ...and the most layers of the layer groups among them it reads besides.
MAX_GROUP_LAYERS = 256

#: The extensions a dataset whose format did not travel with it is read by.
_FORMAT_BY_SUFFIX = {
    ".csv": "csv",
    ".geojson": "geojson",
    ".shp": "shp",
    ".parquet": "parquet",
    ".json": "json",
    ".zlib": "json",
    ".tif": "geotiff",
    ".tiff": "geotiff",
    ".onnx": "onnx",
    ".nc": "netcdf",
}


def _format_of(path: str, declared: str | None) -> str | None:
    if declared:
        return declared
    name = os.path.basename(path)
    if name == "bundle.json":
        return "bundle"
    return _FORMAT_BY_SUFFIX.get(os.path.splitext(name)[1].lower())


def _read_parquet(path: str):
    import pandas as pd

    from utk_curio.sandbox.util.parsers import geoparquet_frame

    frame = geoparquet_frame(path)
    if frame is None:
        # A table with no geometry column.
        from utk_curio.sandbox.util.codec import rows_numbered_from_0

        # A table with no columns holds its row numbers as its one column.
        frame = rows_numbered_from_0(pd.read_parquet(path))
    # Object columns (dict/list cells) are JSON-encoded on save; the columns
    # are named in a <file>.decode.json sidecar, beside the frame's own
    # metadata (its name and Autark layer type), which parquet cannot hold.
    sidecar = path + ".decode.json"
    if os.path.exists(sidecar):
        with open(sidecar, encoding="utf-8") as handle:
            meta = json.load(handle)
        encoded = meta.get("encoded_object_columns", [])
        if encoded:
            # Each by the name of its column in the file, an index level of
            # such objects among them, as every reader of a stored table
            # decodes them: a label need not be text, and two labels can
            # share one.
            from utk_curio.sandbox.util.codec import _restore_frame_from_parquet, active_geometry_name

            frame = _restore_frame_from_parquet(
                frame, encoded, geometry_col=active_geometry_name(frame), source=path,
            )
        if isinstance(meta.get("frame_metadata"), dict):
            from utk_curio.sandbox.util.codec import restore_geo_table_metadata

            # In ``__dict__``: an attribute set on a table names a column.
            restore_geo_table_metadata(frame, meta["frame_metadata"])
    return frame


def _with_layer_type(frame, layer_type: str):
    """*frame* drawn as the Autark layer *layer_type*, keeping the rest of the
    metadata it was saved with."""
    saved = frame.__dict__.get("metadata")
    frame.metadata = {**(saved if isinstance(saved, dict) else {}), "layerType": layer_type}
    return frame


def _read_json(path: str):
    """The JSON value the file at *path* holds, compressed with zlib or
    plain, as node code reads it (``curio_load_data``): decompressed whole,
    wherever node code runs, as before. A read in a server reads it with
    :func:`_read_json_up_to`."""
    import zlib

    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        raw = zlib.decompress(raw)
    except zlib.error:
        pass  # plain .json: the bytes are already the document
    return json.loads(raw.decode("utf-8"))


#: The first byte of the zlib stream a list or dict output is kept as: JSON
#: never starts with it.
_ZLIB_FIRST_BYTE = b"\x78"


def _read_json_up_to(path: str, limit: int):
    """The JSON value the file at *path* holds, as a read in a server reads
    it: zlib's stream, told by its first byte, decompressed up to *limit*
    bytes (``json_zlib.decompressed``, which raises ``JsonTooLarge`` for
    one that holds more and ``zlib.error`` for one cut short), and plain
    JSON as it is."""
    from utk_curio.common import json_zlib

    with open(path, "rb") as handle:
        compressed = handle.read(1) == _ZLIB_FIRST_BYTE
    if compressed:
        return json.loads(json_zlib.decompressed(path, limit).decode("utf-8"))
    with open(path, "rb") as handle:
        return json.loads(handle.read().decode("utf-8"))


def read_bundle_part(file_path: str, part: dict):
    """One part of a bundle, the value it holds in the bundle."""
    fmt, kind = _format_of(file_path, part.get("format")), part.get("kind")
    if fmt in ("parquet", "csv", "geojson", "shp", "geotiff", "netcdf", "onnx"):
        return read_dataset(file_path, fmt)
    with open(file_path, encoding="utf-8") as part_file:
        loaded = json.load(part_file)
    if kind in ("int", "float", "bool", "str", "null") and isinstance(loaded, dict) and "value" in loaded:
        return loaded["value"]
    return loaded


def bundle_container(spec: dict, parts: list[dict]) -> Callable[[list], Any]:
    """What puts a bundle's values back together: its parts, *parts* in index
    order, go into the container its ``bundle.json`` (*spec*) records as
    ``container``: a ``tuple``, a ``list``, or a ``dict`` keyed by each
    part's ``key``. A ``bundle.json`` that records none is a tuple. Any other
    container, or a dict part with no key or one another part has, is refused
    before a part is read."""
    container = spec.get("container") or "tuple"
    if container == "tuple":
        return tuple
    if container == "list":
        return list
    keys = [part.get("key") for part in parts]
    if container == "dict" and all(isinstance(key, str) for key in keys) and len(set(keys)) == len(keys):
        return lambda values: dict(zip(keys, values))
    raise ValueError(
        f"bundle.json records the container {container!r}"
        + (f" and the keys {keys}" if container == "dict" else "")
        + ": a bundle is a tuple, a list, or a dict that gives each part a key of its own."
    )


def with_part_label(value, part: dict):
    """*value*, a part of a bundle, with the label ``bundle.json`` gives
    *part* in its ``metadata`` (``codec.PART_LABEL``) when it is a table or a
    GeoDataFrame, beside what the metadata holds: its layer's name and type
    stay as they are. A zip of the parts names each file after its label
    (``bundle_zip``); a raster or a value has nowhere to carry one. A label
    that is the frame's own layer name adds nothing: a zip names the part
    after that name all the same (``bundle_zip.part_label``)."""
    from utk_curio.sandbox.util.codec import PART_LABEL, detect_kind

    label = part.get("label")
    if not isinstance(label, str) or not label or detect_kind(value) not in ("dataframe", "geodataframe"):
        return value
    held = value.__dict__.get("metadata")
    held = held if isinstance(held, dict) else {}
    if held.get("name") != label:
        value.__dict__["metadata"] = {**held, PART_LABEL: label}
    return value


def _read_bundle(path: str):
    """A multi-output result: ``data/bundle.json`` and ``data/parts/*``, in
    the container the producing node returned (:func:`bundle_container`), so
    the node's output is the same value the producing node emitted, each
    frame with its part's label (:func:`with_part_label`)."""
    base = os.path.dirname(os.path.dirname(path))
    with open(path, encoding="utf-8") as handle:
        spec = json.load(handle)
    parts = sorted(spec.get("parts", []), key=lambda p: p.get("index", 0))
    rebuild = bundle_container(spec, parts)
    items = []
    for part in parts:
        file_path = os.path.join(base, part["file"]) if part.get("file") else None
        items.append(with_part_label(read_bundle_part(file_path, part), part))
    return rebuild(items)


def bundle_part_file(base: Path, name) -> Path | None:
    """The real path of the file a bundle part names (its ``file``, *name*),
    resolved against the dataset's folder *base*, itself resolved: only a
    regular file inside that folder, not a link, else None. Staging and
    ``curio_load_data(..., part=...)`` find a bundle's parts through it
    (:func:`listed_bundle_parts`), and the Data Catalog's preview reads them
    through it."""
    if not isinstance(name, str) or not name:
        return None
    file = base / name
    if file.is_symlink() or not file.is_file():
        return None
    resolved = file.resolve()
    if base not in resolved.parents:
        return None
    return resolved


class BundleJsonTooLarge(ValueError):
    """A ``bundle.json`` of more than ``protocol.MAX_MANIFEST_BYTES``
    (:func:`read_bundle_json`)."""


def read_bundle_json(path) -> Any:
    """What the file named ``bundle.json`` at *path* holds, parsed as UTF-8
    JSON. Such a file is a bundle's, which Curio writes, or any JSON file a
    person named so. One of more than ``protocol.MAX_MANIFEST_BYTES`` (16
    MiB), the most Curio writes of a bundle's, raises
    :class:`BundleJsonTooLarge`, a ``ValueError``, unparsed: its size is
    read before any of it, and the read stops a byte past that cap. A file
    that cannot be read raises ``OSError``, and one that holds no UTF-8
    JSON ``ValueError``, one nested deeper than Python's parser goes among
    them, in words."""
    from utk_curio.common.json_zlib import limit_in_words
    from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES

    too_large = f"bundle.json takes more than {limit_in_words(MAX_MANIFEST_BYTES)}, more than Curio reads"
    with open(path, "rb") as handle:
        if os.fstat(handle.fileno()).st_size > MAX_MANIFEST_BYTES:
            raise BundleJsonTooLarge(too_large)
        raw = handle.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise BundleJsonTooLarge(too_large)
    try:
        return json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("bundle.json is nested too deep to read") from exc


def listed_bundle_parts(path) -> list[tuple[dict, Path]]:
    """The parts the ``bundle.json`` at *path* lists, each with its file,
    resolved against the dataset's folder (two levels up). Only a regular
    file inside that folder, not a link, is listed (:func:`bundle_part_file`).
    A file past 16 MiB lists none, unparsed (:func:`read_bundle_json`).
    Staging stages these, and ``curio_load_data(..., part=...)`` reads one of
    them."""
    bundle = Path(path)
    base = bundle.parent.parent.resolve()
    try:
        spec = read_bundle_json(bundle)
    except (OSError, ValueError):
        return []
    parts = spec.get("parts") if isinstance(spec, dict) else None
    found = []
    for part in parts if isinstance(parts, list) else []:
        name = part.get("file") if isinstance(part, dict) else None
        resolved = bundle_part_file(base, name)
        if resolved is not None:
            found.append((part, resolved))
    return found


def bundle_part(path: str, part: str, dataset_id: str) -> tuple[str, dict]:
    """``(file, entry)`` of the part of the bundle at *path* that *part* names:
    by its file's name (``2020_2040_NbS.tif``) or by its label. A name the
    bundle does not list, a path among them, is refused with the files it has."""
    listed = listed_bundle_parts(path)
    wanted = str(part)
    for entry, file in listed:
        if wanted == os.path.basename(entry["file"]) or wanted == entry.get("label"):
            return str(file), entry
    names = ", ".join(os.path.basename(entry["file"]) for entry, _file in listed) or "none"
    raise ValueError(f"{dataset_id} has no file {wanted!r}; its files are {names}.")


def files_read_beside(path) -> list[Path]:
    """The files read beside the file at *path*: those named after it
    (``labels.parquet.decode.json``, a raster's ``.aux.xml``) or after its
    stem (a shapefile's ``.shx``, ``.dbf`` and ``.prj``). Only regular files,
    not links. Staging stages them with the file, and an install keeps them
    with its output's files."""
    path = Path(path)
    return [
        other for other in sorted(path.parent.glob(glob.escape(path.stem) + ".*"))
        if other.name != path.name and other.is_file() and not other.is_symlink()
    ]


def _library_threads():
    """The thread count ``OMP_NUM_THREADS`` names (its first, when it lists one
    per level), which torch and OpenBLAS read for themselves and onnxruntime
    does not; None when it names none."""
    first = os.environ.get("OMP_NUM_THREADS", "").split(",")[0].strip()
    return int(first) if first.isdigit() and int(first) > 0 else None


def _read_onnx(path: str):
    """An ONNX model as an onnxruntime session on the CPU, as the shipped
    model packages' modules open theirs: on as many threads as
    ``OMP_NUM_THREADS`` names, else on one per core."""
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise RuntimeError(
            "This dataset is an ONNX model, which runs on onnxruntime, and this Curio "
            "does not have it: add a model that runs on ONNX, such as DDRNet23-Slim, "
            "with Add in the Model Catalog, which installs it."
        ) from exc
    options = ort.SessionOptions()
    # A session that names no count starts a thread per core it sees, the
    # whole machine's where others share its CPUs.
    threads = _library_threads()
    if threads:
        options.intra_op_num_threads = threads
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def read_dataset(path: str, fmt: str | None, *, layer_type: str | None = None, json_limit: int | None = None):
    """The value a dataset at *path* holds, read the way *fmt* is read.

    *layer_type* is the Autark layer a Discovery download is (``buildings``,
    say); it is set as the frame's ``metadata`` so an Autark node draws the
    frame as that layer. *json_limit* is the most a read in a server
    decompresses of a JSON dataset (:func:`_read_json_up_to`); node code
    passes none and reads it whole (:func:`_read_json`).
    """
    fmt = _format_of(path, fmt)
    if fmt == "csv":
        import pandas as pd

        return pd.read_csv(path)
    if fmt in ("geojson", "shp"):
        from utk_curio.sandbox.reads import geo_open

        frame = geo_open.vector(path)
        if layer_type:
            frame.metadata = {"layerType": layer_type}
        return frame
    if fmt == "parquet":
        frame = _read_parquet(path)
        if layer_type:
            frame = _with_layer_type(frame, layer_type)
        return frame
    if fmt == "json":
        return _read_json(path) if json_limit is None else _read_json_up_to(path, json_limit)
    if fmt == "geotiff":
        from utk_curio.sandbox.reads import geo_open

        return geo_open.raster(path)
    if fmt == "onnx":
        return _read_onnx(path)
    if fmt == "netcdf":
        from utk_curio.sandbox.reads import geo_open

        # netCDF4 reads every NetCDF format: classic, 64-bit offset, 64-bit
        # data and NetCDF-4.
        return geo_open.netcdf(path, engine="netcdf4")
    if fmt == "bundle":
        return _read_bundle(path)
    raise RuntimeError(
        f"curio_load_data cannot read a dataset stored as {fmt or 'an unknown format'} - "
        "read its file yourself: curio_data_path(\"<id>\") gives the path."
    )


#: What a call of a loaded model's ``run`` raises: node code opens the model
#: in its own onnxruntime session (:class:`CurioModel`).
RUN_REMOVED = (
    "model.run was removed: open the model in its node's code with onnxruntime (import onnxruntime as ort), "
    'session = ort.InferenceSession(model.path, providers=["CPUExecutionProvider"]), '
    "then session.run(None, {input name: array})."
)

#: What node code calling ``curio_segment`` gets: a segmentation model's node
#: calls the Segmentation package's function.
SEGMENT_REMOVED = (
    "curio_segment was removed: a segmentation model's node calls the Segmentation package's function instead, "
    "from semantic_segmentation import segment_images, "
    "then return segment_images(input_0, model, curio_derived_file, classes=classes)."
)


class CurioModel:
    """A Model Catalog model, loaded: the files node code opens.

    ``folder`` is where its files are and ``manifest`` what its manifest says;
    both are read when the model is loaded, so a folder that is not a model
    fails there. ``path`` is where its weights are, the ``.onnx`` file or the
    checkpoint folder its manifest's entry names: under ``folder``, or under
    *weights*, the folder the backend names for weights a ``fetch`` names,
    kept under ``--model-weights-dir``, read where they are. A model whose
    weights are not here stops at loading, saying how to fetch them
    (``models.NOT_FETCHED``). Node code, or its package's module, runs an
    ONNX model in a session it opens on ``path``,
    ``ort.InferenceSession(model.path, providers=["CPUExecutionProvider"])``,
    then ``session.run(None, {input name: array})``; ``run`` only refuses,
    naming those calls (:data:`RUN_REMOVED`), so a saved dataflow that calls
    it says what to write. A segmentation model's classes are its manifest's
    ``labels``; the Segmentation package's ``segment_images`` runs it.
    """

    def __init__(self, model_id: str, folder: str, weights: str | None = None):
        from utk_curio.sandbox.util.models import NOT_FETCHED, missing_fetched_files, model_spec

        self.id = model_id
        self.folder = folder
        path = os.path.join(folder, "manifest.json")
        try:
            with open(path, encoding="utf-8") as handle:
                self.manifest = model_spec(json.load(handle))
        except (OSError, ValueError, RecursionError) as exc:
            raise RuntimeError(f"Model '{model_id}' has no readable manifest: {exc}") from exc
        self._weights = weights or folder
        if missing_fetched_files(self._weights, self.manifest):
            raise RuntimeError(NOT_FETCHED.format(model_id=model_id))
        self.path = os.path.join(self._weights, str(self.manifest.get("entry") or ""))

    def run(self, *_args, **_kwargs):
        """Refuses, naming what node code writes instead (:data:`RUN_REMOVED`)."""
        raise RuntimeError(RUN_REMOVED)

    def __repr__(self) -> str:
        return f"<CurioModel {self.id}>"


def _renamed(old: str, replacement: str, *, message: str | None = None) -> Callable[..., Any]:
    """What node code calling the retired name *old* gets: a function that
    raises, saying ``<old> was renamed: use <replacement>.``, or *message*
    for a name nothing renamed, whose work moved elsewhere."""
    said = message or f"{old} was renamed: use {replacement}."

    def gone(*_args, **_kwargs):
        raise RuntimeError(said)

    gone.__name__ = old
    return gone


def layer_group_entry(layers) -> dict:
    """The entry among a run's formats of a layer group whose layers are
    *layers*, ``(name, dataset id)`` pairs in the group's order."""
    return {"format": LAYER_GROUP_FORMAT, "layers": [[str(name), str(dataset_id)] for name, dataset_id in layers]}


def layers_of_group(entry) -> list[tuple[str, str]] | None:
    """The ``(name, dataset id)`` pairs of a layer group's *entry*, in its
    order, at most :data:`MAX_GROUP_LAYERS`; None when *entry* is no layer
    group's. A pair of any other shape is left out."""
    if not isinstance(entry, dict) or entry.get("format") != LAYER_GROUP_FORMAT:
        return None
    listed = entry.get("layers")
    layers = []
    for layer in listed if isinstance(listed, list) else []:
        if len(layers) == MAX_GROUP_LAYERS:
            break
        if isinstance(layer, (list, tuple)) and len(layer) == 2 and all(isinstance(p, str) and p for p in layer):
            layers.append((layer[0], layer[1]))
    return layers


def dataset_refs(paths, formats) -> tuple[dict, dict]:
    """``(paths, formats)`` of a run's request as the sandbox takes them.

    The paths of the first :data:`MAX_NAMED_DATASETS` ids the code names, and
    of the layers of the layer groups among them, at most
    :data:`MAX_GROUP_LAYERS` in all; how each of those is read (its
    ``format`` and ``layerType``, as text); and each group's entry, which has
    no path of its own. A value of any other shape is dropped, never fatal.
    """
    paths = {str(key): str(value) for key, value in paths.items() if value} if isinstance(paths, dict) else {}
    formats = {str(key): value for key, value in formats.items()} if isinstance(formats, dict) else {}
    groups: dict[str, list] = {}
    for key, entry in formats.items():
        layers = layers_of_group(entry)
        if layers is not None and len(groups) < MAX_NAMED_DATASETS:
            groups[key] = layers
    layer_ids = list(dict.fromkeys(dataset_id for layers in groups.values() for _name, dataset_id in layers))
    layer_ids = layer_ids[:MAX_GROUP_LAYERS]
    named = [key for key in paths if key not in layer_ids][:MAX_NAMED_DATASETS]
    kept = {key: paths[key] for key in [*named, *layer_ids] if key in paths}
    read_as = {
        key: {k: str(v) for k, v in formats[key].items() if k in ("format", "layerType") and v}
        for key in kept if isinstance(formats.get(key), dict)
    }
    read_as.update((key, layer_group_entry(layers)) for key, layers in groups.items())
    return kept, read_as


def names_a_path(name) -> bool:
    """Whether *name*, given to ``curio_data_path``, is a folder's or a file's
    path: a dataset's id holds no slash."""
    return "/" in str(name) or "\\" in str(name)


def install_catalog_helpers(
    namespace: dict,
    *,
    data_path: Callable[[str], str],
    formats: dict | None,
    collections: dict | None,
    media_dir: str | None,
    models: dict | None,
    model_base: str | None = None,
    output_dir: str | None = None,
    output_names: list | None = None,
    model_weights: dict | None = None,
    tiles: dict | None = None,
    tiles_base: str | None = None,
    accounts: list | None = None,
    server_runs: dict | None = None,
) -> None:
    """Put the catalog helpers into one execution's *namespace*.

    *data_path* resolves a dataset id to its file (absolute in process, a
    staged copy under isolation). *formats* is ``{id: {"format", "layerType"}}``
    as the backend resolved it, and a layer group's id has an entry naming its
    layers (:func:`layer_group_entry`), each of which has a file and a format
    of its own. *models* is ``{id: folder}``, relative to *model_base* when
    staged. *model_weights* is ``{id: folder}`` for weights an operator
    fetched under ``--model-weights-dir``: absolute, read where they are, and
    never staged. *output_dir* is the folder the run's files go to, and
    *output_names* a list that gets each name given there
    (``collections.make_collection_helpers``). *tiles* are the map tiles linked
    for the run (``staging.stage_source_tiles``), in folders below
    *tiles_base*. *accounts* are those whose files the run opens: a file a
    dataset names in another is opened in theirs (``own_files.owned``).
    *server_runs* are the folders of the runs servers have
    (``staging.stage_server_runs``).
    """
    from utk_curio.sandbox.util.collections import make_collection_helpers
    from utk_curio.sandbox.util.loaded_runs import make_load_runs
    from utk_curio.sandbox.util.models import make_model_folder
    from utk_curio.sandbox.util.own_files import owned

    known_formats = {str(k): dict(v) for k, v in (formats or {}).items() if isinstance(v, dict)}
    collection_helpers = make_collection_helpers(
        data_path, collections, media_dir, output_dir=output_dir, output_names=output_names,
        tiles=tiles, tiles_base=tiles_base,
    )
    curio_load_collection = collection_helpers["curio_load_collection"]
    model_folder = make_model_folder(models, base=model_base)
    weights_of = {str(k): str(v) for k, v in (model_weights or {}).items() if v}

    known_collections = {str(k) for k in (collections or {})}

    def raster_output_file(name):
        """Where a window of a raster ``curio_load_data`` reads is written:
        the node's output folder, else, in process with no media folder,
        beside the artifacts."""
        if output_dir or media_dir:
            return collection_helpers["curio_output_file"](name)
        from utk_curio.sandbox.util.rasters import python_raster_dir

        return str(python_raster_dir() / name)

    def read_one(dataset_id, bounds, part):
        info = known_formats.get(dataset_id, {})
        # The backend resolves only the ids that are collections into
        # *collections*, on every path (Play, a node run, Solve's validation),
        # so that alone says a collection even where no format travelled.
        if info.get("format") == "collection" or dataset_id in known_collections:
            if bounds is not None:
                raise ValueError(f"bounds read a window of a raster, and {dataset_id} is a collection.")
            if part is not None:
                raise ValueError(f"part names one file of a dataset of several, and {dataset_id} is a collection.")
            return curio_load_collection(dataset_id)
        path = data_path(dataset_id)
        if part is not None:
            fmt = _format_of(path, info.get("format"))
            if fmt != "bundle":
                raise ValueError(
                    f"part names one file of a dataset of several, and {dataset_id} is one "
                    f'{fmt or "file"}: load it without part, curio_load_data("{dataset_id}").'
                )
            path, entry = bundle_part(path, part, dataset_id)
            dataset_id = f"{dataset_id} ({part})"
            if bounds is None:
                return owned(read_bundle_part(path, entry), accounts)
            info = {"format": _format_of(path, entry.get("format"))}
        if bounds is None:
            return owned(read_dataset(path, info.get("format"), layer_type=info.get("layerType")), accounts)
        fmt = _format_of(path, info.get("format"))
        if fmt != "geotiff":
            raise ValueError(
                f"bounds read a window of a raster, and {dataset_id} is {fmt or 'not a raster'}: "
                f'load it without bounds, curio_load_data("{dataset_id}").'
            )
        from utk_curio.sandbox.reads import geo_open
        from utk_curio.sandbox.util.rasters import read_window

        with geo_open.raster(path) as whole:
            return read_window(whole, bounds, raster_output_file, name=dataset_id)

    def curio_load_data(dataset_id, bounds=None, part=None):
        dataset_id = str(dataset_id)
        layers = layers_of_group(known_formats.get(dataset_id))
        if layers is None:
            return read_one(dataset_id, bounds, part)
        if bounds is not None:
            raise ValueError(
                f"bounds read a window of a raster, and {dataset_id} is a layer group: "
                f'load it without bounds, curio_load_data("{dataset_id}").'
            )
        if part is not None:
            raise ValueError(
                f"part names one file of a dataset of several, and {dataset_id} is a layer group: "
                f'load it without part, curio_load_data("{dataset_id}"), which gives its layers by name.'
            )
        # Each layer as its own id reads, under the name the group's loader
        # gives it (layer_group.named_layers in the backend).
        return {name: read_one(layer_id, None, None) for name, layer_id in layers}

    def curio_load_model(model_id):
        model_id = str(model_id)
        return CurioModel(model_id, model_folder(model_id), weights_of.get(model_id))

    namespace["curio_data_path"] = data_path
    namespace["curio_load_data"] = curio_load_data
    namespace.update(collection_helpers)
    namespace["curio_load_model"] = curio_load_model
    namespace["curio_load_runs"] = make_load_runs(server_runs)
    namespace["curio_segment"] = _renamed("curio_segment", "segment_images", message=SEGMENT_REMOVED)
    namespace["curio_dataset_path"] = _renamed(
        "curio_dataset_path",
        'curio_load_data("<id>") for the data, or curio_data_path("<id>") for its file',
    )
    namespace["curio_collection"] = _renamed("curio_collection", 'curio_load_collection("<id>")')
    namespace["curio_model"] = _renamed("curio_model", 'curio_load_model("<id>")')
    for old, new in (("curio_raster_calculate", "raster_calculate"), ("curio_raster_statistics", "raster_statistics")):
        namespace[old] = _renamed(
            old, f"a Raster Calculator node (Rasterization), whose code has from scout_rasters.raster_algebra import {new}",
        )

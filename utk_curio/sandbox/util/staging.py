"""Moving artifacts between the store and an isolated child's scratch directory.

The parent owns the artifact store and the child must never touch it, so every
byte crossing the boundary passes through here. Two directions:

``stage_input``
    Store -> scratch. Turns an artifact id into files in the child's scratch
    directory plus an input spec naming them (see ``isolation/protocol.py``).

``persist_output``
    Scratch -> store. Takes a *validated* child output descriptor and keeps it
    in the store, through the one place that keeps an artifact there
    (``parsers.ArtifactKeep``).

The important property is that neither direction re-encodes a DataFrame.
Frames are already persisted as parquet files under ``.curio/data/artifacts/``
with the relative path in the row's ``value_str`` (see
``parsers._stored_artifact_rel_path``), or in the folder of an account's result
(``util/results.py``), so staging an input is a hardlink and
persisting an output is a rename. The parent therefore never parses bytes a
child produced, which matters: parsing hostile parquet in the privileged
process would hand back much of what the isolation just removed.

Session scoping stays here in the parent, where a compromised child cannot
reach it: ``stage_input`` refuses an artifact belonging to another session, the
same rule ``load_from_duckdb`` enforces (``parsers.stored_row``).
"""

import contextlib
import errno
import json
import os
import re
import shutil
from pathlib import Path

from utk_curio.common import server_runs, tile_files, tile_grid
from utk_curio.sandbox.isolation import exec_folders
from utk_curio.sandbox.util import codec, output_files, parsers
from utk_curio.sandbox.util.collections import tile_refs
from utk_curio.sandbox.util.parsers import (
    _held_json,
    _make_id,
    _resolve_stored_artifact_path,
    stored_row,
)


class StagingError(RuntimeError):
    """An artifact could not be staged for, or persisted from, a child."""


def _link_or_copy(source: Path, destination: Path, *, for_a_read: bool = False) -> None:
    """Put *source* at *destination*, preferring a hardlink.

    A hardlink is effectively free and avoids duplicating a multi-gigabyte
    raster or parquet for every node run. It is safe despite sharing an inode
    with the stored artifact: the child's uid has no write permission on the
    file, so it can read the contents and nothing more. A file an earlier
    child wrote is no exception, since :func:`persist_output` takes it from
    that child. Falls back to a copy across filesystems, or where the
    platform refuses to link: for a read (*for_a_read*), one that tells a
    failure of *source* from one of the copy (:func:`_copied_for_a_read`).
    """
    try:
        os.link(source, destination)
        return
    except (OSError, AttributeError, NotImplementedError):
        if for_a_read:
            _copied_for_a_read(source, destination)
        else:
            shutil.copy2(source, destination)


def _copied_for_a_read(source: Path, destination: Path) -> None:
    """A copy of *source*, a file a read names by its path, written at
    *destination* in the read's folder, with its mode and times, as
    ``shutil.copy2`` writes one. An error of *source*, opened or read, is
    raised as it is (:func:`stage_dataset_paths` tells it). The copy is this
    server's own: an ``OSError`` of its open, its writes, its close or its
    mode refuses the read as one that cannot be made now, 503
    ``runner-unavailable`` (``reads.ReadRefused``)."""
    from utk_curio.sandbox.reads import ReadRefused

    def not_made(exc):
        return ReadRefused(
            503, "runner-unavailable", f"Could not make a copy of {source.name} for this read: {exc.strerror or exc}",
        )

    with open(source, "rb") as read_from:
        try:
            copy = open(destination, "wb")
        except OSError as exc:
            raise not_made(exc) from exc
        try:
            while chunk := read_from.read(1 << 20):
                try:
                    copy.write(chunk)
                except OSError as exc:
                    raise not_made(exc) from exc
        finally:
            try:
                copy.close()
            except OSError as exc:
                raise not_made(exc) from exc
    try:
        shutil.copystat(source, destination)
    except OSError as exc:
        raise not_made(exc) from exc


#: Saved outputs whose file a child reads as it reads the store's own.
_SAVED_FRAME_KINDS = ("dataframe", "geodataframe")
_SAVED_JSON_KINDS = ("dict", "list")
_SAVED_SCALAR_KINDS = ("int", "float", "bool", "str", "null")
_RASTER_SUFFIXES = (".tif", ".tiff", ".vrt")


def stage_saved_output(saved, scratch_dir, *, name, slot="in", read_as=None, names=None):
    """Stage the saved output *name* of the run's dataflow from the file its
    owner's store holds (*saved*, ``{"path", "dataType"}``, as
    ``parsers.shape_saved_paths`` gives it), as its store row would be
    staged, with nothing re-encoded and no row added: a frame, a raster, a
    JSON value or a scalar is linked, and a bundle staged part by part from
    its dataset's folder. A dict or list kept compressed, as
    ``<id>.json.zlib``, is staged as the JSON it holds, as its store row
    would be: read up to the limit every read of one in this process reads
    (``parsers._held_json``). A JSON value is read as *read_as* says
    (:func:`stage_input`), and each raster staged is named in *names* as
    :func:`stage_input` names it.

    The parent parses no table here: a frame's kind is the data type the
    manifest records, and its decode metadata the ``.decode.json`` beside it,
    which holds what a row's ``value_json`` holds but the name of a geo
    table's coordinate system. What the manifest records as a list or dict is
    what its file holds (``parsers.saved_output_kind``), as in the server's
    process: the rows a JavaScript node returned are saved as their table.
    Raises ``KeyError`` for a file that is not there, or that this cannot
    stage, so the caller falls back as it does for a missing artifact, and
    ``reads.ReadRefused`` for compressed JSON that holds more than the limit
    or cannot be decompressed, in words.
    """
    scratch_dir = Path(scratch_dir)
    path = Path(saved["path"])
    if not path.is_file():
        raise KeyError(f"No artifact with id {name}")
    if path.name == "bundle.json":
        return _stage_saved_bundle(path, scratch_dir, name=name, slot=slot, names=names)
    kind = str(saved.get("dataType") or "").strip().lower()
    if kind in _SAVED_JSON_KINDS:
        kind = parsers.saved_output_kind(path)
    return _stage_saved_file(path, kind, scratch_dir, name=name, slot=slot, read_as=read_as, names=names)


def _stage_saved_file(path, kind, scratch_dir, *, name, slot, in_bundle=False, read_as=None, names=None):
    """The input spec of one saved file of kind *kind*: the file itself, or a
    bundle's part (*in_bundle*), whose scalar is kept as ``{"value": ...}``.
    A saved dict or list kept compressed is the JSON it holds, up to the
    limit (``parsers._held_json``). A JSON value is read as *read_as* says
    (:func:`stage_input`); a raster is named in *names* by the file it was
    staged from."""
    if kind in _SAVED_FRAME_KINDS and path.suffix == ".parquet":
        target = scratch_dir / f"{slot}.parquet"
        _link_or_copy(path, target)
        sidecar = path.with_name(path.name + codec.PARQUET_DECODE_SIDECAR_SUFFIX)
        meta_json = sidecar.read_text(encoding="utf-8") if sidecar.is_file() else None
        frame_metadata, encoded_object_columns = codec._parse_parquet_meta(meta_json)
        return _frame_spec(kind, target.name, frame_metadata, encoded_object_columns)
    if kind == "raster" or path.suffix.lower() in _RASTER_SUFFIXES:
        target = scratch_dir / f"{slot}{path.suffix or '.tif'}"
        _link_or_copy(path, target)
        _name_staged(names, target.name, str(path))
        return {"kind": "raster", "file": target.name}
    if kind in _SAVED_JSON_KINDS and (path.suffix == ".json" or not in_bundle):
        # A saved list or dict, whatever its file's name, as a run in the
        # server's process reads it in place (parsers.load_saved_output):
        # one kept compressed, as the store keeps one, is staged as the JSON
        # it holds, as its row's is, and any other is linked. A bundle's
        # part is linked. None of it is parsed here: the run's own process
        # parses it.
        name = f"{slot}.json"
        if not in_bundle and _kept_compressed(path):
            (scratch_dir / name).write_bytes(_held_json(path))
        else:
            _link_or_copy(path, scratch_dir / name)
        return _json_spec(name, read_as)
    if kind in _SAVED_SCALAR_KINDS and path.suffix == ".json":
        # A saved scalar, a bundle's part keeping it as {"value": ...}: the
        # JSON its file holds, linked, which the run's own process parses
        # (child.rebuild_input). None of it is parsed here.
        target = scratch_dir / f"{slot}.json"
        _link_or_copy(path, target)
        return {"kind": "saved-scalar", "file": target.name, "as": kind, "part": bool(in_bundle), "name": name}
    raise KeyError(f"No artifact with id {name}")


def _kept_compressed(path) -> bool:
    """Whether the saved output's file *path* keeps its JSON compressed, as
    ``parsers.load_saved_output`` tells it: by its name (``.json.zlib``) or
    its first byte."""
    if path.name.endswith(".json.zlib"):
        return True
    with open(path, "rb") as handle:
        return handle.read(1) == b"\x78"


def _name_staged(names, staged, stored):
    """Note in *names*, when given, that the raster staged as *staged* is the
    one a read in the server names *stored*: the path its store row or its
    saved file gives (``envelopes.with_stored_names``)."""
    if names is not None:
        names[staged] = stored


def _frame_spec(kind, file_name, frame_metadata, encoded_object_columns):
    """The input spec of a staged frame: a geo table with the whole
    ``metadata`` it was stored with, a plain table with its bundle part's
    label alone (``codec.kept_table_metadata``)."""
    spec = {
        "kind": kind,
        "file": file_name,
        "encoded_object_columns": encoded_object_columns or [],
    }
    kept = frame_metadata if kind == "geodataframe" else codec.part_label_only(frame_metadata)
    if kept:
        spec["frame_metadata"] = kept
    return spec


def _stage_saved_bundle(bundle, scratch_dir, *, name, slot, names=None):
    """A saved bundle's input spec: each part its ``bundle.json`` lists, from
    its dataset's folder (``catalog_helpers.listed_bundle_parts``), in the
    container it records, each raster named in *names*. A part that is not
    there, or that holds the install's placeholder for a value it could not
    find, makes the whole output missing, as ``parsers.load_saved_output``
    reads it."""
    from utk_curio.sandbox.util.catalog_helpers import bundle_container, listed_bundle_parts

    try:
        spec = json.loads(bundle.read_text(encoding="utf-8"))
        named = spec["parts"]
        listed = listed_bundle_parts(bundle)
        if not isinstance(named, list) or not named or len(listed) != len(named):
            raise KeyError(f"No artifact with id {name}")
        listed.sort(key=lambda item: item[0].get("index", 0))
        bundle_container(spec, [part for part, _file in listed])
    except (OSError, TypeError, ValueError, RecursionError):
        raise KeyError(f"No artifact with id {name}")
    items = [
        _stage_saved_file(
            file, str(part.get("kind") or "").strip().lower(), scratch_dir,
            name=name, slot=f"{slot}_{index}", in_bundle=True, names=names,
        )
        for index, (part, file) in enumerate(listed)
    ]
    container = spec.get("container") or "tuple"
    if container == "dict":
        return {"kind": "mapping", "items": {part["key"]: item for (part, _f), item in zip(listed, items)}}
    return {"kind": "sequence", "container": container, "items": items}


#: How a staged input's stored value is read (``stored_inputs.read_stored``):
#: as a node's one input, whose wrapper's outputs are staged beside it, or as
#: one of a node's several inputs (or an output a wrapper names), whose
#: wrapper is read only when it holds its values itself. A part of a stored
#: tuple, list or dict is read as it is stored (``read_as=None``).
READ_AS_INPUT = "input"
READ_AS_CIRCLE = "circle"


def _json_spec(name, read_as):
    """The input spec of the JSON file *name*: read as an input reads a stored
    value (``stored_inputs.read_stored``) unless it is a part of one."""
    spec = {"kind": "json", "file": name}
    if read_as is not None:
        spec["stored"] = True
    return spec


def stage_input(art_id, scratch_dir, *, session_id=None, slot="in", saved_paths=None, read_as=READ_AS_INPUT,
                names=None):
    """Stage the artifact *art_id* into *scratch_dir* and return its input spec.

    *slot* prefixes the staged filenames so a node's several inputs do
    not collide. Recurses for container kinds, extending the prefix as it goes.
    An artifact this session cannot read that the runs of the run's dataflow
    kept (*saved_paths*) is staged under the kept session that made it, its
    parts too; else a saved output is staged from its own file
    (:func:`stage_saved_output`).

    *read_as* says how the child reads a stored list or dict, by the rule the
    in-process path follows (``stored_inputs.read_stored``): as a node's one
    input (:data:`READ_AS_INPUT`, the default), whose wrapper's outputs are
    staged too, under this session and with *saved_paths*, as in process; as
    one of several (:data:`READ_AS_CIRCLE`); or, None, as it is stored.

    *names*, when given, gets the name of each raster staged by the file it
    was staged as: the path its store row or its saved file gives, which a
    read in the server names it by (``sandbox/reads``).
    """
    scratch_dir = Path(scratch_dir)
    spec, value = _stage_artifact(
        art_id, scratch_dir, session_id=session_id, slot=slot, saved_paths=saved_paths, read_as=read_as,
        names=names,
    )
    if read_as == READ_AS_INPUT and spec.get("stored"):
        _stage_named_outputs(spec, value, scratch_dir, slot=slot, session_id=session_id, saved_paths=saved_paths,
                             names=names)
    return spec


def _stage_named_outputs(spec, held, scratch_dir, *, slot, session_id, saved_paths, names=None):
    """The outputs a node's one input names, when its stored value is a
    wrapper that names them (``stored_inputs.names_outputs``), each staged
    beside it as one of several inputs, in ``spec["refs"]`` by its place in
    the wrapper (None for an element it holds itself). *held* is the staged
    JSON, read from its file when None, and told as :func:`_wrapper_refs`
    tells it: a large wrapper is parsed only in a read of its own, and one
    that holds a Python node's raster by its name fails the input here
    (``stored_inputs.STORED_RASTER_BY_NAME``), as the run's own process
    fails one parsed here. Each raster staged is named in *names*
    (:func:`stage_input`)."""
    from utk_curio.sandbox.util.stored_inputs import STORED_RASTER_BY_NAME

    staged = scratch_dir / spec["file"]
    named = _wrapper_refs(held, staged)
    if named is None:
        return
    if named["rasters"] and staged.stat().st_size > WRAPPER_PARSED_HERE:
        raise KeyError(STORED_RASTER_BY_NAME)
    if not named["refs"]:
        return
    spec["refs"] = [
        None if name is None else stage_input(
            name, scratch_dir, session_id=session_id, slot=f"{slot}_{index}",
            saved_paths=saved_paths, read_as=READ_AS_CIRCLE, names=names,
        )
        for index, name in enumerate(named["refs"])
    ]


def _stage_artifact(art_id, scratch_dir, *, session_id, slot, saved_paths, read_as, names=None):
    """``(spec, held)``: the input spec of *art_id* (:func:`stage_input`),
    and the JSON of the list or dict it staged when it held it here, else
    None. A list or dict the store keeps, in its file or inline in its row,
    is staged as the JSON it holds, none of it parsed here: the run's own
    process parses it."""
    try:
        kind, v_int, v_float, v_str, v_json, blob = stored_row(art_id, session_id)
    except Exception as store_error:
        # The rule parsers.load_artifact applies in-process (#407): an output
        # this session cannot read is read under the kept session the backend
        # names; one with no row there either, a saved output, from its own
        # file, staged as it is, with no store row added.
        saved = (saved_paths or {}).get(art_id) or {}
        with contextlib.suppress(KeyError, OSError, ValueError):
            if _has_a_row(art_id, saved.get("session")):
                return _stage_artifact(art_id, scratch_dir, session_id=saved["session"], slot=slot,
                                       saved_paths=None, read_as=read_as, names=names)
            if saved.get("path"):
                return stage_saved_output(
                    saved, scratch_dir, name=art_id, slot=slot, read_as=read_as, names=names,
                ), None
        raise store_error

    if kind in ("list", "dict"):
        # Kept in its file, or inline in its row as rows kept one before.
        name = f"{slot}.json"
        held = _held_json(_resolve_stored_artifact_path(v_str)) if v_str else v_json.encode("utf-8")
        (scratch_dir / name).write_bytes(held)
        return _json_spec(name, read_as), held
    return _stage_row(art_id, scratch_dir, kind, v_int, v_float, v_str, v_json, blob,
                      session_id=session_id, slot=slot, names=names), None


def _has_a_row(art_id, session_id) -> bool:
    """Whether a read of *art_id* under *session_id*, None for none, finds a
    row. It is asked before anything is staged of it: what one place staged is
    never staged over from another."""
    if not session_id:
        return False
    try:
        stored_row(art_id, session_id)
    except Exception:  # noqa: BLE001 - any failure of the store's read, as parsers.load_artifact takes it
        return False
    return True


def _write_json(path, value, *, ensure_ascii=False):
    """Write *value* at *path* as valid JSON (``codec._json_safe_value``),
    every character that is not ASCII escaped when *ensure_ascii*.

    A value nested deeper than that walk goes, about 1,000 levels, is written
    as it came by Python's compact writer, which goes about 10,000 levels, as
    deep as the request's own parse: the child reads it back whole
    (``child.rebuild_input``) and hands it to the node's code, as the
    in-process path hands on the value the request holds."""
    try:
        text = json.dumps(codec._json_safe_value(value), ensure_ascii=ensure_ascii, allow_nan=False)
    except ValueError as refused:
        if str(refused) != codec.NESTED_TOO_DEEP_TO_WRITE:
            raise
        text = json.dumps(value, ensure_ascii=ensure_ascii)
    path.write_text(text, encoding="utf-8")


def _stage_row(art_id, scratch_dir, kind, v_int, v_float, v_str, v_json, blob, *, session_id, slot, names=None):
    """The input spec of a store row that is not a list or dict, each raster
    it stages named in *names* (:func:`stage_input`)."""
    if kind == "null":
        return {"kind": "null"}
    if kind == "bool":
        return {"kind": "bool", "value": bool(v_int)}
    if kind == "int":
        return {"kind": "int", "value": v_int}
    if kind == "float":
        return {"kind": "float", "value": v_float}
    if kind == "str":
        return {"kind": "str", "value": v_str}

    if kind in ("dataframe", "geodataframe"):
        name = f"{slot}.parquet"
        target = scratch_dir / name
        if v_str:
            _link_or_copy(_resolve_stored_artifact_path(v_str), target)
        elif blob is not None:
            # Legacy rows kept the parquet inline as a BLOB.
            target.write_bytes(blob)
        else:
            raise StagingError(f"artifact {art_id} has no parquet payload")
        frame_metadata, encoded_object_columns = codec._parse_parquet_meta(v_json)
        return _frame_spec(kind, name, frame_metadata, encoded_object_columns)

    if kind == "raster":
        source = Path(v_str)
        if not source.is_absolute():
            # Stored relative to the launch directory, which is the sandbox's
            # cwd; the child has a different cwd, so resolve it here.
            source = Path(os.environ.get("CURIO_LAUNCH_CWD", os.getcwd())) / source
        if not source.exists():
            raise StagingError(f"raster artifact {art_id} is missing at {source}")
        name = f"{slot}{source.suffix or '.tif'}"
        _link_or_copy(source, scratch_dir / name)
        # Opened in the server, the row's raster is named as the row names it.
        _name_staged(names, name, v_str)
        return {"kind": "raster", "file": name}

    if kind in ("outputs", "list_of_ids"):
        child_ids = json.loads(v_json)
        return {
            "kind": "sequence",
            "container": "tuple" if kind == "outputs" else "list",
            "items": [
                stage_input(cid, scratch_dir, session_id=session_id,
                            slot=f"{slot}_{index}", read_as=None, names=names)
                for index, cid in enumerate(child_ids)
            ],
        }

    if kind == "dict_of_ids":
        child_id_map = json.loads(v_json)
        return {
            "kind": "mapping",
            "items": {
                key: stage_input(cid, scratch_dir, session_id=session_id,
                                 slot=f"{slot}_{index}", read_as=None, names=names)
                for index, (key, cid) in enumerate(child_id_map.items())
            },
        }

    raise StagingError(f"cannot stage artifact of unknown kind {kind!r}")


def stage_outputs_list(refs, scratch_dir, *, session_id=None, saved_paths=None, names=None):
    """Stage the elements of an ``outputs`` input, each raster staged named in
    *names* (:func:`stage_input`).

    ``/exec`` receives ``dataType == 'outputs'`` with a list (a node's several
    inputs, or a Data Pool's several layers), and a persisted wrapper holds
    one (:func:`read_outputs_wrapper`). Each element is read as in process
    (``worker._resolve_outputs_elem``): one that names another output, a
    ``{'path': id}`` dict or a bare id (``stored_inputs.is_ref``), as one of
    several inputs (:data:`READ_AS_CIRCLE`); one the input holds itself, such
    as the envelope of a layer a Data Pool hands on, as its value
    (:func:`_stage_inline`), a Python node's raster in a request's list read
    from the output it was read from. A persisted wrapper's element that holds
    one fails the input first (``stored_inputs.refuse_rasters_by_name``, in
    ``runner._build_input_spec``). The child rebuilds them as a list, the one
    the in-process path hands a node's code. The inputs a request's list
    gathers on one circle (``stored_inputs.Gathered``) are staged by the same
    rule, each under its place, as a list of their own there, which says when
    the node goes by a Data Pool's tabs of them (``stored_inputs.PoolInputs``).
    """
    from utk_curio.sandbox.util.stored_inputs import Gathered, is_ref, ref_name

    scratch_dir = Path(scratch_dir)

    def staged(elements, place, container):
        return {"kind": "sequence", "container": container, "items": [
            item(element, f"{place}_{index}") for index, element in enumerate(elements)
        ]}

    def item(element, slot):
        if isinstance(element, Gathered):
            return staged(element, slot, element.container)
        if is_ref(element):
            return stage_input(ref_name(element), scratch_dir, session_id=session_id, slot=slot,
                               saved_paths=saved_paths, read_as=READ_AS_CIRCLE, names=names)
        return _stage_inline(element, scratch_dir, slot=slot, session_id=session_id,
                             saved_paths=saved_paths, names=names)

    return staged(refs, "in", "list")


#: Why an isolated run refuses a Python node's raster an input holds inline
#: that names no stored output it was read from (:func:`_staged_raster_part`).
INLINE_RASTER_UNNAMED = "a raster this input holds names no stored output it was read from"


def _stage_inline(value, scratch_dir, *, slot, session_id=None, saved_paths=None, names=None):
    """The input spec of *value*, an element an ``outputs`` input holds
    itself rather than naming a stored output: written as JSON, for the child
    to read as the in-process path reads it (``stored_inputs.read_element``).
    Each Python node's raster it holds (``stored_inputs.python_rasters``) is
    read from the output it was read from (:func:`_staged_raster_part`),
    written in a copy of its envelope (:func:`_with_envelopes`), and named
    in *names*; the request's value is left as it came."""
    from utk_curio.sandbox.util.stored_inputs import python_rasters

    staged = {
        id(envelope): {**envelope, "data": _staged_raster_part(
            envelope, scratch_dir, slot=f"{slot}_{index}", session_id=session_id, saved_paths=saved_paths,
            names=names,
        )}
        for index, envelope in enumerate(python_rasters(value))
    }
    name = f"{slot}.json"
    # The value came in the request, whose JSON can hold a lone surrogate,
    # which UTF-8 cannot: escaped, every character reads back as it came.
    _write_json(scratch_dir / name, _with_envelopes(value, staged), ensure_ascii=True)
    return {"kind": "inline", "file": name}


def _with_envelopes(value, staged):
    """*value*, an inline element, with each envelope that *staged* holds by
    its ``id`` in place of it: only the ``outputs`` and ``list`` envelopes on
    the way to one, which ``stored_inputs.python_rasters`` walks, are copied."""
    if not staged or not isinstance(value, dict):
        return value
    if id(value) in staged:
        return staged[id(value)]
    data = value.get("data")
    if value.get("dataType") in ("outputs", "list") and isinstance(data, list):
        elements = [_with_envelopes(element, staged) for element in data]
        if any(new is not old for new, old in zip(elements, data)):
            return {**value, "data": elements}
    return value


def raster_source(envelope):
    """``(artifact, part, where)`` for *envelope*, a Python node's raster an
    input holds inline: the output it was read from, its part there, and how
    the words of a refusal name them. Raises ``KeyError`` for an envelope that
    names no output, and for a part that is not a whole number."""
    artifact, part = envelope.get("artifact"), envelope.get("part")
    if not isinstance(artifact, str) or not artifact.strip():
        raise KeyError(INLINE_RASTER_UNNAMED)
    where = f"artifact {artifact}" if part is None else f"part {part} of artifact {artifact}"
    if part is not None and (isinstance(part, bool) or not isinstance(part, int)):
        raise KeyError(f"{where} is not a raster")
    return artifact, part, where


def _staged_raster_part(envelope, scratch_dir, *, slot, session_id, saved_paths, names=None):
    """The name of the file in *scratch_dir* that *envelope*, a Python node's
    raster an input holds inline, is read from: the raster the output it was
    read from holds (``artifact``), or holds at ``part``, counted as the
    canvas counts a tuple's items and a dict's values (``rasters.part_at``).
    That output is staged as a node's input is (:func:`_stage_artifact`):
    under the run's session, or the session or saved file the backend names
    for it (*saved_paths*), each raster named in *names*. Raises ``KeyError``
    for an envelope that names no output (:func:`raster_source`), and for an
    output that is not there for the session or holds no raster there."""
    from utk_curio.sandbox.util.rasters import part_at

    artifact, part, where = raster_source(envelope)
    spec, _value = _stage_artifact(
        artifact, scratch_dir, session_id=session_id, slot=slot, saved_paths=saved_paths, read_as=None,
        names=names,
    )
    if part is not None:
        items = spec.get("items") if spec.get("kind") in ("sequence", "mapping") else None
        spec = part_at(items, part) or {}
    if spec.get("kind") != "raster":
        raise KeyError(f"{where} is not a raster")
    return spec["file"]


def read_outputs_wrapper(art_id, *, session_id=None):
    """Return the inner ref list when *art_id* holds a persisted input bundle.

    A bundle that was persisted is stored as the whole
    ``{'dataType': 'outputs', 'data': [refs]}`` envelope, and a node downstream
    of it receives one ref to that envelope rather than the list. The parent
    resolves it here -- reading the store is exactly what the child cannot do --
    and hands the child the same per-slot list the live shape produces.

    Returns None when the artifact is anything else, or a wrapper of more
    than :data:`WRAPPER_PARSED_HERE` of JSON, so the caller can fall back
    to staging it as an ordinary input, whose wrapper a read of its own
    tells (:func:`_wrapper_refs`). Its JSON is read up to the limit, and
    refused in words when it holds more or cannot be decompressed
    (``parsers._held_json``), and parsed only when it can be a wrapper
    (:func:`_wrapper_in`).
    """
    held = _stored_json(art_id, session_id)
    wrapper = None if held is None else _wrapper_in(held)
    return None if wrapper is None else wrapper["data"]


def _stored_json(art_id, session_id):
    """The JSON of the list or dict the store keeps as *art_id*, read up to
    the limit (``parsers._held_json``), or None for any other kind. Raises
    ``KeyError`` when *session_id* may read no row of it."""
    kind, _v_int, _v_float, v_str, v_json, _blob = stored_row(art_id, session_id)
    if kind not in ("list", "dict"):
        return None
    try:
        return _held_json(_resolve_stored_artifact_path(v_str)) if v_str else v_json.encode("utf-8")
    except OSError:
        return None


#: The most of a stored wrapper's JSON the sandbox server parses itself, as
#: it parses a read's manifest: a larger one is parsed only in a read of its
#: own (:func:`_wrapper_refs`).
WRAPPER_PARSED_HERE = 1 << 20

#: How many bytes of a larger wrapper's file :func:`_wrapper_refs` reads
#: at a time, looking for what :func:`_may_name_outputs` looks for.
_LOOK_BYTES = 1 << 20


#: JSON's white space, which may come before the brace that opens a dict.
_WHITE_SPACE = re.compile(rb"[ \t\n\r]*")


def _may_name_outputs(chunks):
    """Whether the JSON read as *chunks*, its bytes in order, can be an
    ``outputs`` wrapper (``stored_inputs.is_outputs_wrapper``), told with
    none of it parsed: a dict whose JSON spells ``outputs``, as it is or
    with a ``\\u`` sequence."""
    started = False
    tail = b""
    for chunk in chunks:
        if not started:
            first = _WHITE_SPACE.match(chunk).end()
            if first == len(chunk):
                continue
            if chunk[first:first + 1] != b"{":
                return False
            started = True
        joint = tail + chunk[:6]
        if b"outputs" in chunk or b"\\u" in chunk or b"outputs" in joint or b"\\u" in joint:
            return True
        tail = chunk[-6:]
    return False


def _wrapper_in(held):
    """The ``outputs`` wrapper the JSON *held* is
    (``stored_inputs.is_outputs_wrapper``), or None. It is parsed only when
    it can be one (:func:`_may_name_outputs`) and holds at most
    :data:`WRAPPER_PARSED_HERE`. Any other JSON is left unparsed here."""
    from utk_curio.sandbox.util.stored_inputs import is_outputs_wrapper

    if len(held) > WRAPPER_PARSED_HERE or not _may_name_outputs([held]):
        return None
    try:
        value = json.loads(held.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return value if is_outputs_wrapper(value) else None


def _may_be_a_raster(held):
    """Whether the JSON *held* can be one Python node's raster with no
    wrapper around it (``stored_inputs.raster_place``), told with none of it
    parsed: it spells ``raster`` and holds at most
    :data:`WRAPPER_PARSED_HERE`."""
    return len(held) <= WRAPPER_PARSED_HERE and b'"raster"' in held


def _wrapper_refs(held=None, path=None):
    """What a node's one input whose stored JSON is *held*, or the file
    *path* when None, reads beside it (``stored_inputs.wrapper_refs``):
    None for JSON that is no ``outputs`` wrapper, else the output each
    element names, whether one it holds itself holds a Python node's
    raster, and where each that is one was read from, as of one such raster
    alone. JSON that cannot be either is left unparsed
    (:func:`_may_name_outputs`, :func:`_may_be_a_raster`). A wrapper of up to
    :data:`WRAPPER_PARSED_HERE` is parsed here; a larger one only in a read
    of its own (``reads/kinds.py``, ``json.wrapper``), made as this server
    makes its reads (``reads.own_isolation``), whose answer alone reaches
    this process. Raises ``reads.ReadRefused`` when that read is refused or
    cannot be made, in words."""
    from utk_curio.sandbox.util.stored_inputs import wrapper_refs

    if held is None and os.path.getsize(path) <= WRAPPER_PARSED_HERE:
        held = Path(path).read_bytes()
    if held is None:
        with open(path, "rb") as handle:
            if not _may_name_outputs(iter(lambda: handle.read(_LOOK_BYTES), b"")):
                return None
    elif not _may_name_outputs([held]) and not _may_be_a_raster(held):
        return None
    elif len(held) <= WRAPPER_PARSED_HERE:
        try:
            value = json.loads(held.decode("utf-8"))
        except (ValueError, RecursionError):
            return None
        return _checked_refs(wrapper_refs(value))
    return _checked_refs(_wrapper_refs_read(held, path))


def _wrapper_refs_read(held, path):
    """What the read ``json.wrapper`` answers for the JSON at *path*, or
    for *held* when no file holds it, which the read writes into its own
    folder (``reads.bytes_file``) and removes with it."""
    from utk_curio.sandbox import reads

    try:
        source = reads.file(path) if path is not None else reads.bytes_file(held)
        result = reads.read("json.wrapper", [source], {}, isolation=reads.own_isolation())
        try:
            return result.json
        finally:
            result.close()
    except reads.ReadFailed as failed:
        raise reads.ReadRefused(500, "read-failed", str(failed)) from None


def _checked_refs(told):
    """*told*, what ``stored_inputs.wrapper_refs`` told of a wrapper, once
    it holds what that tells: None, or ``{"refs", "rasters", "places"}``
    whose every ref names an output by its id or is None, and whose every
    place names one by its id with a part of it (:func:`_is_a_place`).
    Anything else, such as a ref that names an output by no id, is refused
    (``reads.ReadRefused``)."""
    from utk_curio.sandbox.reads import ReadRefused

    if told is None:
        return None
    if (isinstance(told, dict) and isinstance(told.get("refs"), list) and isinstance(told.get("rasters"), bool)
            and all(name is None or isinstance(name, str) for name in told["refs"])
            and isinstance(told.get("places"), list) and all(_is_a_place(place) for place in told["places"])):
        return told
    raise ReadRefused(500, "read-failed", "The outputs this input's wrapper names could not be told.")


def _is_a_place(told):
    """Whether *told* is ``[output, part]``, as ``stored_inputs.raster_place``
    gives them: an output's id, and None or a whole number from 0."""
    if not isinstance(told, list) or len(told) != 2 or not isinstance(told[0], str) or not told[0].strip():
        return False
    part = told[1]
    return part is None or (isinstance(part, int) and not isinstance(part, bool) and part >= 0)


def outputs_it_names(art_id, saved_path=None, *, session_id=None):
    """The outputs a persisted ``outputs`` wrapper stored as *art_id* names,
    for the backend, ``{"wraps", "rasters"}``. ``wraps`` lists those a run
    whose input it is reads too (``worker._expand_outputs_wrapper``,
    ``isolation/runner._build_input_spec``), which the backend asks for before
    a run. ``rasters`` lists each Python node's raster it holds, or is, by the
    output it was read from and its part there
    (``stored_inputs.raster_place``), which the backend asks for a dashboard's
    map. Both are empty for any other artifact, or none. Read under
    *session_id*, or under none; with no row that may be read so, from the
    saved output's own file the backend names (*saved_path*), which a run
    reads in its place (``parsers.load_artifact``). Told as a run's staging
    tells them (:func:`_wrapper_refs`). One whose JSON is refused
    (``parsers._held_json``), or that a read could not tell, is one it cannot
    describe, None for both: the run that reads it is refused in the same
    words."""
    from utk_curio.sandbox.reads import ReadRefused

    try:
        try:
            held = _stored_json(art_id, session_id)
        except KeyError:
            named = _saved_wrapper_refs(art_id, saved_path) if saved_path else None
        else:
            named = None if held is None else _wrapper_refs(held)
    except ReadRefused:
        return {"wraps": None, "rasters": None}
    named = named or {"refs": [], "places": []}
    names = []
    for name in named["refs"]:
        if name and name not in names:
            names.append(name)
    return {"wraps": names, "rasters": named["places"]}


def _saved_wrapper_refs(art_id, saved_path):
    """:func:`_wrapper_refs` of the saved output file *saved_path*, or None.
    Only a file a run reads as a node's JSON can hold a wrapper
    (``parsers.saved_output_kind``), read as a run reads it
    (``parsers.load_saved_output``), compressed or not: a frame, a raster or
    a bundle holds none. One whose JSON is refused, or holds more than the
    limit, raises ``reads.ReadRefused``."""
    from utk_curio.sandbox.util.parsers import saved_output_kind

    try:
        path = Path(saved_path).resolve()
    except (OSError, TypeError, ValueError):
        return None
    if path.name == "bundle.json" or not path.is_file() or saved_output_kind(path) != "list":
        return None
    try:
        if _kept_compressed(path):
            return _wrapper_refs(_held_json(path))
        if path.stat().st_size > parsers.MAX_JSON_BYTES:
            raise parsers.json_past_the_limit()
        return _wrapper_refs(path=path)
    except OSError:
        return None


def _stage_with_companions(source: Path, folder: Path, *, for_a_read: bool = False, alone: bool = False) -> None:
    """Link *source* into *folder* with the files read beside it
    (``catalog_helpers.files_read_beside``: a parquet's ``.decode.json``, a
    shapefile's ``.shx``, ``.dbf`` and ``.prj``), or *alone*, without them. A
    file already staged is left as it is. For a read (*for_a_read*), *folder*
    is this server's own: one it cannot make (an ``OSError``) refuses the read
    as one that cannot be made now, 503 ``runner-unavailable``, as the read's
    own folder is (``reads._read_in_a_child``)."""
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside

    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        if not for_a_read:
            raise
        from utk_curio.sandbox.reads import ReadRefused

        raise ReadRefused(
            503, "runner-unavailable", f"Could not make a folder for this read: {exc.strerror or exc}",
        ) from exc
    for path in [source, *([] if alone else files_read_beside(source))]:
        if not (folder / path.name).exists():
            _link_or_copy(path, folder / path.name, for_a_read=for_a_read)


def _bundle_parts(bundle: Path):
    """The part files a ``bundle.json`` names, with their paths relative to the
    folder the reader resolves them against, the dataset's (two levels up).
    A part outside that folder, or not a regular file, is left out
    (``catalog_helpers.listed_bundle_parts``, the list a part read picks from)."""
    from utk_curio.sandbox.util.catalog_helpers import listed_bundle_parts

    base = bundle.parent.parent.resolve()
    return [(resolved, resolved.relative_to(base)) for _part, resolved in listed_bundle_parts(bundle)]


def stage_dataset_paths(dataset_paths, scratch_dir, *, for_a_read=False, alone=()):
    """Stage the files behind ``curio_data_path`` calls, or the files a read
    names by their paths (*for_a_read*, ``reads._staged``).

    The child cannot reach the dataset stores by path -- ``datasets/`` and
    ``.curio/users`` are 0700 root-owned once isolation is on
    (``hardening.SENSITIVE_PATHS``) -- so each file is linked in and the mapping
    the child receives points at the staged copy. Note the link shares the
    source's inode and therefore its mode: what makes this a boundary is the
    unreachable *path*, not a tighter file. A missing file is dropped rather
    than raised: the injected
    ``curio_data_path`` already raises a clear per-id error, and resolution
    is documented as fail-open (see docs/ARCHITECTURE.md).

    Each dataset gets a folder, ``ds_<i>/``, holding its file and the files
    read beside it (``_stage_with_companions``), its file alone for one of
    *alone*, and never the rest of the folder the file sits in, which can be a
    workspace folder or the artifact store. A
    ``bundle.json`` is staged as ``ds_<i>/data/bundle.json`` with each part it
    names at the same path relative to ``ds_<i>/`` that it has relative to the
    dataset's folder, which is where ``curio_load_data`` looks for them.

    For a read, a file it names that cannot be opened now
    (``reads.CANNOT_OPEN_NOW``: out of open files or memory, or a bucket's
    mount gone) refuses the read as one that cannot be made now, 503
    ``runner-unavailable`` (``reads.not_opened_now``), and so does a
    folder or a copy of the read's own that cannot be made or written, an
    ``OSError`` (:func:`_stage_with_companions`, :func:`_copied_for_a_read`);
    any other file that cannot be staged is dropped, as a node run's is.
    """
    scratch_dir = Path(scratch_dir)
    staged = {}
    for index, (dataset_id, source) in enumerate(dataset_paths.items()):
        try:
            source_path = Path(source)
            if not source_path.exists():
                continue
            folder = Path(f"ds_{index}")
            if source_path.name == "bundle.json":
                for part, relative in _bundle_parts(source_path):
                    _stage_with_companions(part, scratch_dir / folder / relative.parent, for_a_read=for_a_read)
                folder = folder / source_path.parent.name
            _stage_with_companions(
                source_path, scratch_dir / folder, for_a_read=for_a_read, alone=dataset_id in alone,
            )
            staged[dataset_id] = (folder / source_path.name).as_posix()
        except OSError as exc:
            if for_a_read:
                from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, not_opened_now

                if exc.errno in CANNOT_OPEN_NOW:
                    # This server's own open as it stages the file: an ENOMEM
                    # here is its passing state, not the file's, so it stays a
                    # plain 503, not marked as out of memory
                    # (``reads.refusal_of``), which a count would keep as a
                    # lasting "no count" (``file_meta.counted``).
                    raise not_opened_now(Path(source).name, exc) from exc
            continue
    return staged


def stage_model_dirs(model_dirs, scratch_dir):
    """Stage the folders behind ``curio_load_model`` calls, as datasets are staged.

    A model is a folder, and its files name each other: an ``.onnx`` graph
    reads its external weights by relative name, a Transformers checkpoint is
    read by ``from_pretrained`` as a folder. So the tree is linked in whole,
    each file at its own relative path under ``model_<i>/``. Only regular
    files inside the folder are linked; a link pointing out of it is skipped.
    A folder that cannot be staged is dropped, and the injected
    ``curio_load_model`` names it.
    """
    scratch_dir = Path(scratch_dir)
    staged = {}
    for index, (model_id, source) in enumerate(model_dirs.items()):
        try:
            root = Path(source).resolve()
            if not root.is_dir():
                continue
            name = f"model_{index}"
            _link_tree(root, scratch_dir / name)
            staged[model_id] = name
        except OSError:
            continue
    return staged


def _link_tree(root: Path, target: Path) -> None:
    """Link every regular file inside the folder *root* into *target*, each at
    its own relative path. A link pointing out of *root* is skipped."""
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if root not in path.resolve().parents:
            continue
        destination = target / path.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        _link_or_copy(path, destination)


#: Where a run's package modules are staged, inside the run's own folder.
PACKAGE_MODULES_DIR = "package_modules"


def stage_package_modules(package_modules, run_dir):
    """Stage the modules a node's package ships, as models are staged (#468).

    *package_modules* is ``{"root": <the package's sources folder>, "names":
    [...]}``, or a list of such sources for a node whose package depends on
    other packages that ship modules. Each named module, the file
    ``<name>.py`` or the folder ``<name>/``, is linked into
    ``<run_dir>/package_modules/`` at its own relative path, and nothing else
    in the sources folder is. A name two sources ship is staged from the first.
    Returns ``{"root": "package_modules", "names": [...]}``, relative to
    *run_dir*, with the names that were staged, or None when none was. A
    module that cannot be staged is left out, and the node's import of it
    fails naming it.
    """
    if not package_modules:
        return None
    sources = package_modules if isinstance(package_modules, list) else [package_modules]
    target = Path(run_dir) / PACKAGE_MODULES_DIR
    staged = []
    for source in sources:
        try:
            root = Path(source["root"]).resolve()
        except (KeyError, TypeError, OSError):
            continue
        if not root.is_dir():
            continue
        for name in source.get("names") or []:
            if name in staged:
                continue
            try:
                module_file = root / f"{name}.py"
                folder = root / name
                linked = False
                if module_file.is_file() and not module_file.is_symlink():
                    target.mkdir(parents=True, exist_ok=True)
                    _link_or_copy(module_file, target / module_file.name)
                    linked = True
                if folder.is_dir() and not folder.is_symlink():
                    _link_tree(folder.resolve(), target / name)
                    linked = True
                if linked:
                    staged.append(name)
            except OSError:
                continue
    return {"root": PACKAGE_MODULES_DIR, "names": staged} if staged else None


#: The file a run's rules of a document are staged as, inside the run's own folder.
DOCUMENT_RULES_FILE = "document_rules.json"


def stage_document_rules(rules, run_dir):
    """Write *rules*, the rules of the document a node's code gives to a
    function of its package (``util/documents.py``), into *run_dir*, and return
    the file's name there; None for a run that has none. The run's request names
    the file, since a request is read a byte at a time."""
    if rules is None:
        return None
    (Path(run_dir) / DOCUMENT_RULES_FILE).write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    return DOCUMENT_RULES_FILE


#: Where a run's map tiles are linked, inside the run's own folder.
TILES_DIR = "tiles"

#: What a run says when a tile it reads is no longer where the backend found it.
TILE_GONE = "A map tile this node reads is no longer on Curio's server. Run this node again to download it again."


#: Where what servers computed for a run is, inside the run's own folder, and what
#: a run says when a file of it is no longer where the backend found it.
SERVER_RUNS_DIR = "server_runs"
RUNS_GONE = "A file of the runs this node reads is no longer on Curio's server. Run this node again to get it again."


class NotStaged(StagingError):
    """What a run reads, its map tiles or the files of a server's runs, could not
    be linked for it. Its words are the node's output, and name no path."""


def not_staged(error, what="the map tiles it reads"):
    """The :class:`NotStaged` of an ``OSError`` that is no missing file, with the
    system's own words, such as ``No space left on device``."""
    said = os.strerror(error.errno) if error.errno else type(error).__name__
    return NotStaged(f"Curio could not give this node {what} ({said}). Run this node again.")


def stage_source_tiles(tiles, run_dir):
    """Link the map tiles a run reads into ``<run_dir>/tiles/``, each photo's in
    a folder of its own.

    *tiles* is what the run's request holds (``collections.tile_refs``, asked
    again before anything is linked). It names a photo by a digest and a tile by
    its id, never by a path: a run's links come from where the backend keeps
    those tiles (``common/tile_files.py``) and from nowhere else. Each is the
    store's own file, or a copy where the two folders cannot share one. The
    folders made here are this process's own, which the run's account reads and
    does not write.

    Returns, by each photo's dataset, its ``folder`` relative to *run_dir*, None
    when none of its tiles has a picture, and its ``calls`` as they came. Raises
    :class:`NotStaged` when a tile is not there (:data:`TILE_GONE`) or cannot be
    linked.
    """
    staged = {}
    for index, (dataset_id, photo) in enumerate(tile_refs(tiles).items()):
        files = {}
        for listed in photo["calls"].values():
            for tile_id, ext in listed:
                if ext is not None:
                    tile = tile_grid.tile_of_id(tile_id)
                    name = tile_files.file_name(tile, ext)
                    files.setdefault((photo["store"], tile_files.shard(tile)), {})[name] = name
        folder = f"{TILES_DIR}/{index}" if files else None
        if folder:
            try:
                _link_files(tile_files.store_root(), files, run_dir, folder)
            except _GONE:
                raise NotStaged(TILE_GONE) from None
            except OSError as error:
                raise not_staged(error) from None
        staged[dataset_id] = {"folder": folder, "calls": photo["calls"]}
    return staged


def stage_server_runs(asked, run_dir):
    """Give a run what servers have of the setups it asked about, each in a folder
    of its own, ``<run_dir>/server_runs/<n>/``: what the server answered, in
    ``answer.json``, the setup's document, in ``document.json``, and the files of
    each run, in a folder named by its id, each by its name.

    *asked* is what the run's request holds (``common/server_runs.handed``, which
    checked it). It names a file by its digest, never by a path: a run's links
    come from where the backend keeps those files and from nowhere else, as its
    map tiles do (:func:`stage_source_tiles`).

    Returns the folder of each setup by the setup's digest. Raises
    :class:`NotStaged`.
    """
    staged = {}
    for index, (digest, held) in enumerate(asked.items()):
        folder, files = f"{SERVER_RUNS_DIR}/{index}", {}
        for run, names in held["files"].items():
            for name, sha256 in names.items():
                inside, _, last = f"{folder}/{run}/{name}".rpartition("/")
                files.setdefault(inside, {}).setdefault(("files", sha256[:2]), {})[last] = sha256
        try:
            with exec_folders.open_base(run_dir) as run:
                run.modes = (0o755, exec_folders.FIXED_MODE)
                with run.reach(folder.split("/"), create=True) as place:
                    for name in ("answer", "document"):
                        with os.fdopen(place.create(f"{name}.json"), "w", encoding="utf-8") as file:
                            json.dump(held[name], file)
            for inside, named in files.items():
                _link_files(server_runs.root(), named, run_dir, inside)
        except _GONE:
            raise NotStaged(RUNS_GONE) from None
        except OSError as error:
            raise not_staged(error, "the files of its runs") from None
        staged[digest] = os.path.join(str(run_dir), folder)
    return staged


#: What says that a file is not in a store: it is not there, or what is there is
#: no file, or in no folder, of the store's own.
_GONE = (FileNotFoundError, exec_folders.LinkRefused, exec_folders.NotARegularFile)


def _link_files(root, files, run_dir, into):
    """Link *files* of the store *root* into *into*, below *run_dir*. By the
    folder of the store each is in, its names one below the other, they give the
    name of each in the store by the name it gets. A file with nothing in it is
    none, as in the backend's own look at its store."""
    with contextlib.ExitStack() as opened:
        run = opened.enter_context(exec_folders.open_base(run_dir))
        # A copy has the store's mode too, whatever the creation mask.
        run.modes = (0o755, exec_folders.FIXED_MODE)
        target = opened.enter_context(run.reach(into.split("/"), create=True))
        kept = opened.enter_context(exec_folders.open_base(root))
        for folder, names in files.items():
            with kept.reach(folder) as source:
                for new_name, name in names.items():
                    status = source.stat_entry(name)
                    if status is None or not status.st_size:
                        raise FileNotFoundError(errno.ENOENT, "no such file", name)
                    target.link_in(source, name, new_name)


def persist_output(descriptor, *, node_id=None, session_id=None, exec_uid=None, art_id=None):
    """Write a validated child output descriptor into the artifact store.

    *descriptor* must already have been through
    ``protocol.parse_child_result`` (which is what attaches the checked
    absolute ``path`` to each file-backed entry). Returns the new artifact id:
    *art_id* when the run chose it (``util/output_files.py``).

    File-backed payloads are **moved**, not parsed. The parent never reads a
    parquet a child wrote; it only relocates the bytes and records where they
    went. With an execution account (*exec_uid*), each moved file is then
    taken from the child (:func:`_take_from_child`). A file the child names
    that is not there, or is not a regular file, fails the persist before
    any file is opened or moved. A list or dict arrives as the JSON the
    child wrote, which is kept compressed as it came, none of it parsed
    here: one that holds more JSON than the limit every read of one in this
    process reads (``parsers.MAX_JSON_BYTES``) is refused in words that name
    it (``reads.ReadRefused``), and no row names it.

    The output is kept through the one place that keeps an artifact in the
    store (``parsers.ArtifactKeep``): every file it moves in or writes, and
    every row, each with a kept table's reader tag, or, when any part
    fails, nothing of it. One the store could not keep now, out of
    room, past a quota, for an input or output error or past the largest
    file the process may write, raises ``codec.TableNotWritten``.
    """
    with parsers.ArtifactKeep(session_id) as keep:
        return _persist(keep, descriptor, {}, node_id=node_id, exec_uid=exec_uid, art_id=art_id)


#: A file a child wrote, once the store holds it: the sandbox's own, readable
#: by every child it is staged for and writable by none.
STORED_FILE_MODE = 0o644


def _take_from_child(path, *, copy_shared=False):
    """Make *path*, a file a child wrote that the store now holds, the
    sandbox's own, at :data:`STORED_FILE_MODE`.

    A move keeps the file's owner, the system account the child ran as.
    Staged for a later run, as a hardlink sharing its inode, it would let that
    account's node code change an output that other runs and readers take as it
    was made. Only the sandbox running as root can take it, and only then does
    a child run as another account. A file that cannot be taken, that is not
    a regular file (``output_files.open_regular_file``), or that has another
    name than *path* and is not yet one the store keeps
    (``exec_folders.fixed_copy``, as a raster a node hands on as it was
    staged is), fails the persist rather than stay writable, and its name
    *path* is removed: no row names it yet. With *copy_shared*, for a raster
    a node hands on as it was staged, such a file is stored as a copy of its
    own instead, where ``fs.protected_hardlinks`` is 1
    (``exec_folders.protected_hardlinks``): a new file, the sandbox's own at
    :data:`STORED_FILE_MODE`, which *path* then names, the file it was staged
    from left as it was (:func:`_copy_in_place`).
    """
    if os.geteuid() != 0:
        return
    try:
        with output_files.open_regular_file(path) as handle:
            status = os.fstat(handle.fileno())
            if status.st_nlink != 1:
                if exec_folders.fixed_copy(status):
                    return  # one the store keeps already, as it was staged: kept as it is
                if copy_shared and exec_folders.protected_hardlinks() == 1:
                    _copy_in_place(handle, path)
                    return
                raise OSError(errno.EPERM, "a file of several names")
            os.fchown(handle.fileno(), os.geteuid(), os.getegid())
            os.fchmod(handle.fileno(), STORED_FILE_MODE)
    except OSError as exc:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            Path(path).unlink(missing_ok=True)
        raise StagingError(f"could not take {Path(path).name} from the child: {exc}") from exc


def _copy_in_place(handle, path) -> None:
    """What the open file *handle* holds, written from its start to a new
    file of the sandbox's own beside *path*, made without following a link,
    at :data:`STORED_FILE_MODE`, then moved over *path*: *path* names the
    copy, and the file *handle* reads keeps its other names as it was. One
    that cannot finish leaves no copy and raises what stopped it."""
    import tempfile

    folder, name = os.path.split(os.fspath(path))
    fd, partial = tempfile.mkstemp(dir=folder, prefix=f".{name}.", suffix=".copy")
    done = False
    try:
        with os.fdopen(fd, "wb") as out:
            os.fchmod(out.fileno(), STORED_FILE_MODE)
            handle.seek(0)
            shutil.copyfileobj(handle, out)
        os.replace(partial, path)
        done = True
    finally:
        if not done:
            Path(partial).unlink(missing_ok=True)


def _persist(keep, descriptor, rasters, *, node_id, exec_uid=None, art_id=None):
    """Keep *descriptor*'s output as *art_id*, or a new id, in *keep*
    (``parsers.ArtifactKeep``), each part of a bundle as an artifact of its
    own: its id. *rasters* holds the file each raster moved so far is kept
    in, by the path the child named it at: one the output names again gets a
    second name of that file, as a raster handed on as it was staged does."""
    kind = descriptor["kind"]
    art_id = art_id or _make_id()

    if kind == "outputs":
        child_ids = [_persist(keep, item, rasters, node_id=node_id, exec_uid=exec_uid) for item in descriptor["items"]]
        keep.row(art_id, "outputs", node_id=node_id, value_json=json.dumps(child_ids))
        return art_id

    if kind in ("list", "dict") and "items" in descriptor:
        # A list or dict holding frames or rasters: each item an artifact of
        # its own, as save_to_duckdb stores one in process.
        items = descriptor["items"]
        if kind == "list":
            stored = [_persist(keep, item, rasters, node_id=node_id, exec_uid=exec_uid) for item in items]
        else:
            stored = {
                key: _persist(keep, item, rasters, node_id=node_id, exec_uid=exec_uid) for key, item in items.items()
            }
        keep.row(art_id, f"{kind}_of_ids", node_id=node_id, value_json=json.dumps(stored))
        return art_id

    if kind == "null":
        keep.row(art_id, "null", node_id=node_id)
        return art_id
    if kind == "bool":
        keep.row(art_id, "bool", node_id=node_id, value_int=int(descriptor["value"]))
        return art_id
    if kind == "int":
        keep.row(art_id, "int", node_id=node_id, value_int=descriptor["value"])
        return art_id
    if kind == "float":
        keep.row(art_id, "float", node_id=node_id, value_float=descriptor["value"])
        return art_id
    if kind == "str":
        keep.row(art_id, "str", node_id=node_id, value_str=descriptor["value"])
        return art_id

    source = descriptor.get("path")
    kept = rasters.get(source) if kind == "raster" else None
    source = kept or source
    if not source or not os.path.lexists(source):
        raise StagingError(f"child named an output file that is not there: {source!r}")
    not_regular = f"child named an output that is not a regular file: {source!r}"
    if output_files.regular_file(source) is None:
        raise StagingError(not_regular)

    if kind in ("list", "dict"):
        # These arrive as the JSON the child wrote as the store's own writer
        # writes it, its NaN scrubbed (child.py), and are kept compressed as
        # they came, none of it parsed here: a read parses it in a process
        # of its own. The file holds at most the JSON every read of one in
        # this process reads (parsers.MAX_JSON_BYTES): one that holds more
        # is refused in words that name the limit before any of it is kept.
        try:
            handle = output_files.open_regular_file(source)
        except OSError as exc:
            raise StagingError(not_regular) from exc
        with handle:
            limit = parsers.MAX_JSON_BYTES
            if os.fstat(handle.fileno()).st_size > limit:
                raise parsers.output_past_the_limit(limit)
            rel_path = keep.json_file(art_id, handle)
        keep.row(art_id, kind, node_id=node_id, value_str=rel_path)
        return art_id

    if kind in ("dataframe", "geodataframe"):
        rel_path, target = keep.file(art_id)
        shutil.move(source, target)
        if exec_uid is not None:
            _take_from_child(target)
        meta = descriptor.get("meta") or {}
        value_json = codec._serialize_parquet_meta(
            meta.get("frame_metadata"), meta.get("encoded_object_columns"), codec.short_crs_name(meta.get("crs")),
        )
        keep.row(art_id, kind, node_id=node_id, value_str=rel_path, value_json=value_json)
        return art_id

    if kind == "raster":
        suffix = Path(source).suffix or ".tif"
        _rel_path, target = keep.file(art_id, suffix)
        if kept:
            _link_or_copy(kept, target)
        else:
            shutil.move(source, target)
            if exec_uid is not None:
                _take_from_child(target, copy_shared=True)
            rasters[source] = target
        # Rasters are stored by path rather than by payload, and load_from_duckdb
        # reopens that path with rasterio. Store it absolute: the in-process path
        # stores whatever the user opened (often relative to the launch dir),
        # which only resolves because the sandbox happens to share that cwd. A
        # child does not, so resolve it once here instead.
        keep.row(art_id, "raster", node_id=node_id, value_str=str(target))
        return art_id

    raise StagingError(f"cannot persist output of kind {kind!r}")

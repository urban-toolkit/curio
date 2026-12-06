"""A Python node's raster an input holds inline, as a Data Pool hands one on,
is read from the output it was read from. An input whose raster names no
output, or that reads an output whose value holds a raster by its name, fails
with one message before the node runs.

``dem.tif``, 4 cells wide, is the raster of the output an element names
(``artifact``, at ``part``). Each test records each name handed to
``rasterio.open`` while the input is read (:func:`_opened`).

Nothing this change adds is imported before a test reads its input, so a
checkout without it fails each test on its own.
"""
from __future__ import annotations

import contextlib
import json
import os
import textwrap
from pathlib import Path

import pandas as pd
import pytest

from .conftest import _pool_raster, _raster, _rebuilt_rasters, _stored_bundle, _stored_with_rasters

#: The session the runs read under, which ``_stored_bundle`` stores under too.
SESSION = "mine"
PYTHON_NODE = "curio.builtin/python-computation"
JS_NODE = "curio.builtin/js-computation"
JS_CODE = "return input_0.length;"
#: The name an element holds as its raster's ``data``.
NAME = "dem"


@contextlib.contextmanager
def _opened():
    """Each name handed to ``rasterio.open`` in the block, in order, recorded
    before it opens, beside the dataset it opened: ``[name, dataset]``, the
    dataset None for a name that did not open. Each dataset is closed when
    the block ends."""
    import rasterio

    opened = []
    real_open = rasterio.open

    def recorded(fp, *args, **kwargs):
        entry = [str(fp), None]
        opened.append(entry)
        entry[1] = real_open(fp, *args, **kwargs)
        return entry[1]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rasterio, "open", recorded)
        try:
            yield opened
        finally:
            for _name, dataset in opened:
                if dataset is not None:
                    dataset.close()


def _names(opened):
    return [name for name, _dataset in opened]


def _failed(message):
    """What a node whose input could not be read fails with, built as
    ``runner._failure`` words it."""
    return f"This node's input could not be loaded: {KeyError(message)}"


def _run(route, code, node_type, file_path, *, data_type="outputs", session_id=SESSION, saved_paths=None):
    """What *route* answers for a run of *code* whose one input circle gets
    *file_path*."""
    from utk_curio.sandbox.app import app

    body = {
        "code": code, "file_path": file_path, "nodeType": node_type, "dataType": data_type,
        "session_id": session_id, "save_dataset": False, "input_slots": [0],
    }
    if saved_paths:
        body["saved_paths"] = saved_paths
    response = app.test_client().post(route, json=body)
    try:
        assert response.status_code == 200, response.get_data(as_text=True)
        return json.loads(response.get_data(as_text=True))
    finally:
        response.close()


def _dem_output(folder, session_id=SESSION):
    """A table and ``dem.tif`` stored as one output under *session_id*: the
    output's id."""
    dem = _raster(folder, "dem.tif", 4)
    return _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), session_id, dem)


def _refused(read):
    """The ``KeyError`` *read* raises, else None."""
    try:
        read()
    except KeyError as error:
        return error
    return None


@pytest.fixture
def store(workspace):
    """The suite's ``workspace``, with the worker's namespace loaded."""
    from utk_curio.sandbox.app.worker import _worker_init

    _worker_init()
    return workspace


def _rasters_in(value):
    """Each rasterio dataset *value* holds, in dicts, lists and tuples at any
    depth, in order."""
    import rasterio

    if isinstance(value, rasterio.io.DatasetReader):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, (list, tuple)):
        return []
    return [raster for item in value for raster in _rasters_in(item)]


@pytest.fixture
def node_starts(monkeypatch):
    """Each JavaScript run that starts Node, as the rasters among the inputs
    it hands Node, ``(file, width)`` each, read as Node starts: a spy on
    ``worker.run_js_script``."""
    from utk_curio.sandbox.app import worker

    started = []
    real_run = worker.run_js_script

    def recorded(code, inputs, **kwargs):
        started.append([(raster.name, raster.width) for raster in _rasters_in(inputs)])
        return real_run(code, inputs, **kwargs)

    monkeypatch.setattr(worker, "run_js_script", recorded)
    return started


# ---------------------------------------------------------------------------
# A JavaScript node
# ---------------------------------------------------------------------------

def test_javascript_reads_a_raster_held_inline_from_the_output_it_names(store, node_starts):
    """The raster read is the one at ``part`` of the output ``artifact``
    names, and the node runs."""
    art_id = _dem_output(store)

    with _opened() as opened:
        result = _run("/execJs", JS_CODE, JS_NODE, [_pool_raster(art_id, 1, NAME)])
        names = _names(opened)

    assert names == [str(store / "dem.tif")]
    assert result["stderr"] == "", result
    assert node_starts == [[(str(store / "dem.tif"), 4)]]


def test_javascript_refuses_a_raster_held_inline_that_names_no_output(store, node_starts):
    with _opened() as opened:
        result = _run("/execJs", JS_CODE, JS_NODE, [{"dataType": "raster", "data": NAME}])
        names = _names(opened)

    assert names == []
    assert node_starts == [], "Node started"
    from utk_curio.sandbox.util.staging import INLINE_RASTER_UNNAMED

    assert result["stderr"] == _failed(INLINE_RASTER_UNNAMED)


def test_javascript_reads_a_raster_held_inline_through_the_stores_read_of_its_output(store, node_starts):
    """The output is read as a named input is (``parsers.load_artifact``):
    one stored for another run gives the store's own words."""
    art_id = _dem_output(store, session_id="another")

    with _opened() as opened:
        result = _run("/execJs", JS_CODE, JS_NODE, [_pool_raster(art_id, 1, NAME)])
        names = _names(opened)

    assert names == []
    assert node_starts == [], "Node started"
    assert result["stderr"] == _failed(f"No artifact with id {art_id}")


def test_javascript_reads_a_raster_held_inline_from_the_kept_output_the_backend_names(store, node_starts):
    """An output a kept run made is read under the session the backend names
    for it (``saved_paths``), as a named input is."""
    from utk_curio.common.kept_sessions import new_session_id

    kept = new_session_id()
    art_id = _dem_output(store, session_id=kept)

    with _opened() as opened:
        result = _run(
            "/execJs", JS_CODE, JS_NODE, [_pool_raster(art_id, 1, NAME)],
            saved_paths={art_id: {"session": kept, "dataType": "outputs"}},
        )
        names = _names(opened)

    assert names == [str(store / "dem.tif")]
    assert result["stderr"] == "", result
    assert node_starts == [[(str(store / "dem.tif"), 4)]]


def test_javascript_refuses_an_output_whose_value_holds_a_raster_by_its_name(store, node_starts):
    """A stored dict whose outputs hold a Python node's raster by its name,
    read as the node's one input."""
    art_id = _dem_output(store)
    bundle_id = _stored_bundle(_pool_raster(art_id, 1, NAME))

    with _opened() as opened:
        result = _run("/execJs", JS_CODE, JS_NODE, bundle_id, data_type="dict")
        names = _names(opened)

    assert names == []
    assert node_starts == [], "Node started"
    from utk_curio.sandbox.util.stored_inputs import STORED_RASTER_BY_NAME

    assert result["stderr"] == _failed(STORED_RASTER_BY_NAME)


@pytest.mark.parametrize("holds", ["a-lone-raster", "a-table", "fewer-parts"])
def test_javascript_refuses_a_raster_held_inline_whose_output_holds_none_at_its_part(store, node_starts, holds):
    """The output is read, each raster it holds is closed, and the input
    fails naming the part, before Node starts."""
    if holds == "a-lone-raster":
        slope = _raster(store, "slope.tif", 5)
        art_id, part, files = _stored_with_rasters(slope, SESSION, slope), 1, [str(store / "slope.tif")]
    else:
        art_id, part, files = _dem_output(store), {"a-table": 0, "fewer-parts": 2}[holds], [str(store / "dem.tif")]

    with _opened() as opened:
        result = _run("/execJs", JS_CODE, JS_NODE, [_pool_raster(art_id, part, NAME)])
        still_open = [name for name, dataset in opened if dataset is not None and not dataset.closed]
        names = _names(opened)

    assert names == files
    assert still_open == []
    assert node_starts == [], "Node started"
    assert result["stderr"] == _failed(f"part {part} of artifact {art_id} is not a raster")


@pytest.mark.parametrize("shape", ["tuple", "dict"])
def test_javascript_reads_the_raster_at_an_outputs_part_as_an_isolated_run_reads_it(store, scratch, node_starts, shape):
    """Both count ``part`` as the canvas counts an output's parts: a
    tuple's items, and a dict's values in the order a page reads its keys,
    which at the dict's part 0 is not the order it holds them in. The raster
    Node is handed is the one an isolated run stages, byte for byte."""
    from utk_curio.sandbox.util import staging

    if shape == "tuple":
        art_id, part, width = _dem_output(store), 1, 4
        files = [str(store / "dem.tif")]
    else:
        later, earlier = _raster(store, "2021.tif", 4), _raster(store, "2020.tif", 3)
        art_id = _stored_with_rasters(
            {"roads": pd.DataFrame({"a": [1]}), "2021": later, "2020": earlier}, SESSION, later, earlier,
        )
        part, width = 0, 3
        files = [str(store / "2021.tif"), str(store / "2020.tif")]
    element = _pool_raster(art_id, part, NAME)

    with _opened() as opened:
        result = _run("/execJs", JS_CODE, JS_NODE, [element])
        names = _names(opened)
    spec = staging.stage_outputs_list([element], scratch, session_id=SESSION)
    [(staged, staged_width, _metadata)] = _rebuilt_rasters(spec, scratch)

    assert result["stderr"] == "", result
    assert sorted(names) == sorted(files)
    [[(file, handed_width)]] = node_starts
    assert handed_width == staged_width == width
    assert Path(file).read_bytes() == Path(staged).read_bytes()


@pytest.mark.parametrize("code", [JS_CODE, "throw new Error('stopped');"], ids=["returns", "throws"])
def test_javascript_closes_each_raster_read_for_the_run_once_node_has_ended(store, node_starts, code):
    """The raster of an output the input names, and one an element holds
    inline in an ``outputs`` envelope, are closed once Node has ended,
    whether the code returns or throws."""
    slope = _raster(store, "slope.tif", 5)
    slope_id = _stored_with_rasters(slope, SESSION, slope)
    held = {"dataType": "outputs", "data": [_pool_raster(_dem_output(store), 1, NAME)]}

    with _opened() as opened:
        result = _run("/execJs", code, JS_NODE, [slope_id, held])
        still_open = [name for name, dataset in opened if dataset is not None and not dataset.closed]
        names = _names(opened)

    assert still_open == []
    assert names == [str(store / "slope.tif"), str(store / "dem.tif")]
    assert node_starts == [[(str(store / "slope.tif"), 5), (str(store / "dem.tif"), 4)]]
    if code == JS_CODE:
        assert result["stderr"] == "", result
    else:
        assert "stopped" in result["stderr"], result


def test_a_javascript_nodes_inline_raster_is_prepared_in_a_child(read_children):
    """With isolation on, the input of a JavaScript node that holds a Python
    node's raster inline is prepared in one child of its own, and the node
    runs on it as before."""
    from utk_curio.sandbox.app.worker import _worker_init
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    _worker_init()
    art_id = _dem_output(read_children.folder)

    result = _run("/execJs", JS_CODE, JS_NODE, [_pool_raster(art_id, 1, NAME)])

    assert result["stderr"] == "", result
    assert load_from_duckdb(result["output"]["path"]) == 1
    assert read_children.reads() == ["js.inputs"], "no child prepared the node's input"


# ---------------------------------------------------------------------------
# A Python node run in process
# ---------------------------------------------------------------------------

def test_in_process_python_reads_a_raster_held_inline_from_the_output_it_names(store, monkeypatch):
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    monkeypatch.setattr(api, "_isolation_state", False)
    art_id = _dem_output(store)
    code = textwrap.indent("return input_0[0].width\n", "    ")

    with _opened() as opened:
        result = _run("/exec", code, PYTHON_NODE, [_pool_raster(art_id, 1, NAME)])
        names = _names(opened)

    assert names == [str(store / "dem.tif")]
    assert result["stderr"] == "", result
    assert load_from_duckdb(result["output"]["path"], session_id=SESSION) == 4


# ---------------------------------------------------------------------------
# An isolated run
# ---------------------------------------------------------------------------

def test_an_isolated_run_refuses_an_output_whose_value_holds_a_raster_by_its_name(workspace, scratch):
    """The stored dict staged as the node's one input, then read as the
    child reads it (``child.rebuild_input``)."""
    from utk_curio.sandbox.isolation import child
    from utk_curio.sandbox.util import staging

    art_id = _dem_output(workspace)
    bundle_id = _stored_bundle(_pool_raster(art_id, 1, NAME))
    spec = staging.stage_input(bundle_id, scratch, session_id=SESSION)

    with _opened() as opened:
        refused = _refused(lambda: child.rebuild_input(spec, scratch))
        names = _names(opened)

    assert names == []
    from utk_curio.sandbox.util.stored_inputs import STORED_RASTER_BY_NAME

    assert refused is not None and refused.args == (STORED_RASTER_BY_NAME,), refused


def test_an_isolated_run_reads_a_raster_held_inline_from_the_file_staged_for_it(workspace, scratch):
    """The raster an inline element holds is read from the file staged for it
    in the run's scratch directory, which its envelope names
    (``staging._stage_inline``); an envelope that names no file staged there
    fails the input."""
    from utk_curio.sandbox.isolation import child

    _raster(scratch, "dem.tif", 4).close()
    for slot, data in (("in_0", NAME), ("in_1", "dem.tif")):
        (scratch / f"{slot}.json").write_text(json.dumps({"dataType": "raster", "data": data}), encoding="utf-8")

    with _opened() as opened:
        refused = _refused(lambda: child.rebuild_input({"kind": "inline", "file": "in_0.json"}, scratch))
        names = _names(opened)
    with _opened() as opened:
        width = child.rebuild_input({"kind": "inline", "file": "in_1.json"}, scratch).width
        read = _names(opened)

    assert names == []
    assert refused is not None and refused.args == (child.NOT_STAGED,), refused
    assert read == [os.path.realpath(scratch / "dem.tif")]
    assert width == 4


# ---------------------------------------------------------------------------
# The reader an input is read with
# ---------------------------------------------------------------------------

def test_parse_input_reads_a_raster_held_by_its_name_through_the_reader_it_is_given():
    """``parseInput`` hands such a raster to the reader it is given, in a
    list and in an ``outputs`` envelope too; with none, the input fails."""
    from utk_curio.sandbox.util.parsers import parseInput

    envelope = {"dataType": "raster", "data": NAME, "artifact": "an-output", "part": 1}

    with _opened() as opened:
        refused = _refused(lambda: parseInput(envelope))
        names = _names(opened)

    assert names == []
    from utk_curio.sandbox.util.stored_inputs import STORED_RASTER_BY_NAME

    assert refused is not None and refused.args == (STORED_RASTER_BY_NAME,), refused

    def reader(read):
        return ("read", read["artifact"], read["part"])

    assert parseInput(envelope, raster_from=reader) == ("read", "an-output", 1)
    assert parseInput({"dataType": "list", "data": [envelope]}, raster_from=reader) == [("read", "an-output", 1)]
    assert parseInput({"dataType": "outputs", "data": [envelope]}, raster_from=reader) == (("read", "an-output", 1),)

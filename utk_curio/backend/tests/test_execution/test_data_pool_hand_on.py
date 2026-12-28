"""What a Python node receives through a Data Pool, against what it receives
fed directly by the node upstream of the pool.

``hook/dataPoolHandOn.cases.json`` (frontend) names, for each kind of output a
node upstream of a pool makes, the input a Python node sends the backend fed
directly (``sent.direct``) and fed through a Data Pool (``sent.pool``). Its Jest
half (``src/tests/adapters/node/dataPoolRasters.test.tsx``) checks that the pool
hands on what makes ``sent.pool``. Here each pair goes through the backend's
reading of a run's input (``node_exec.parse_input_ref``) and the sandbox's run
of the node (``worker.execute_code``, in process), on an output of that kind in
the sandbox's store, and the node must receive the same rasters both ways:
their bands, size, transform, CRS and name.

Through a Data Pool of several inputs (the cases' ``several``) the node must
receive the list of them, each as it receives it fed directly, whatever else it
is wired to. A node that goes by the tables, layers or tabs its input holds is
sent the pool's tabs (``byTabs``), and must receive each of them in its place.

A dataflow saved before its outputs carried their type restores each as its
path alone (``normalizeFlowInput`` of a string), and a node it feeds sends that:
such an input is read by its reference, as one that names its type is.
"""
from __future__ import annotations

import json
import shutil
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
FRONTEND_SRC = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows" / "src"
CASES_FILE = FRONTEND_SRC / "hook" / "dataPoolHandOn.cases.json"
WIRE_FILE = FRONTEND_SRC / "utils" / "raster" / "rasterWire.cases.json"
#: The GeoTIFF the sandbox's raster tests read: 40 x 30 cells in EPSG:32616.
RASTER = Path(__file__).resolve().parents[1] / "test_frontend" / "data" / "autark_raster_utm16n.tif"

#: The features of the layers a Python node returns.
PLACES = {
    "loop": [("Loop", (-87.62, 41.88))],
    "parks": [("Grant Park", (-87.62, 41.87)), ("Maggie Daley Park", (-87.61, 41.88))],
    "river": [("Chicago River", (-87.63, 41.89))],
}

#: What the node receives on input_0: its type, and each raster in it, alone or
#: in a list or a tuple, by its file's name, size, CRS, transform and bands.
CHECK = textwrap.indent(textwrap.dedent("""\
    import math
    import os
    import rasterio

    def rasters_in(value):
        if isinstance(value, rasterio.io.DatasetReader):
            return [value]
        if isinstance(value, (list, tuple)):
            return [raster for item in value for raster in rasters_in(item)]
        return []

    def described(raster):
        return {
            "name": os.path.basename(raster.name),
            "size": [raster.width, raster.height],
            "crs": raster.crs.to_string() if raster.crs else None,
            "transform": list(raster.transform)[:6],
            "bands": [
                {
                    "description": raster.descriptions[index],
                    "values": [None if math.isnan(v) else v for v in raster.read(index + 1).ravel().tolist()],
                }
                for index in range(raster.count)
            ],
        }

    return {"input": type(input_0).__name__, "rasters": [described(raster) for raster in rasters_in(input_0)]}
"""), "    ")

#: What the node receives on each of its circles, whole: what a list or a dict
#: holds, a table's columns, but a layer's shapes and a selection's flags, and
#: a raster's file name and size.
WHOLE = textwrap.indent(textwrap.dedent("""\
    import os

    def whole(value):
        if isinstance(value, (list, tuple)):
            return [whole(item) for item in value]
        if isinstance(value, dict):
            return {key: whole(item) for key, item in value.items()}
        if hasattr(value, "to_dict"):
            return value.drop(columns=["geometry", "interacted"], errors="ignore").to_dict("list")
        return [os.path.basename(value.name), value.width, value.height] if hasattr(value, "width") else value

    return [whole(value) for value in CIRCLES]
"""), "    ")


def _cases(of: str = "cases") -> list:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))[of]


def _wire_envelope(at: int) -> dict:
    return json.loads(WIRE_FILE.read_text(encoding="utf-8"))["cases"][at]["envelope"]


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A sandbox store of the test's own, as the sandbox suites make one."""
    from utk_curio.sandbox.app.worker import _worker_init
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
    release_connection()
    init_db()
    _worker_init()
    yield tmp_path
    release_connection()


def _stored(kind: str, folder: Path) -> str:
    """The id of an output of *kind* (the cases' ``artifact``) in the store."""
    import geopandas as gpd
    import pandas as pd
    import rasterio
    from shapely.geometry import Point

    from utk_curio.sandbox.util.parsers import save_to_duckdb
    from utk_curio.sandbox.util.rasters import raster_from_envelope

    def raster(name: str):
        target = folder / name
        shutil.copyfile(RASTER, target)
        return rasterio.open(target)

    heat = {**_wire_envelope(0), "layerName": "heat"}
    parks = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-87.62, 41.88]},
            "properties": {"name": "Grant Park"},
        }],
    }
    opened = []
    if kind == "raster":
        opened = [raster("heat.tif")]
        value = opened[0]
    elif kind == "tuple":
        stations = gpd.GeoDataFrame({"name": ["Loop"]}, geometry=[Point(-87.62, 41.88)], crs="EPSG:4326")
        opened = [raster("depth.tif")]
        value = (stations, opened[0])
    elif kind == "rasters":
        opened = [raster("day.tif"), raster_from_envelope(_wire_envelope(1), folder)]
        value = list(opened)
    elif kind == "tables":
        value = [{"name": "parks", "type": "points", "geojson": parks}, heat]
    elif kind == "heatmap":
        value = [heat]
    elif kind == "envelope":
        value = heat
    elif kind == "text":
        value = "a note"
    elif kind == "north":
        value = pd.DataFrame({"station": ["Howard", "Loyola"]})
    elif kind == "south":
        value = pd.DataFrame({"station": ["Garfield", "Pullman"]})
    elif kind == "empty":
        value = pd.DataFrame({"station": []})
    elif kind == "dry":
        opened = [raster("dry-rain.tif"), raster("dry-wind.tif")]
        value = dict(zip(("rain", "wind"), opened))
    elif kind == "wet":
        opened = [raster("wet-rain.tif")]
        value = {"rain": opened[0], "stations": pd.DataFrame({"station": ["Howard", "Pullman"]})}
    elif kind in PLACES:
        names, at = zip(*PLACES[kind])
        value = gpd.GeoDataFrame({"name": names}, geometry=[Point(*each) for each in at], crs="EPSG:4326")
    else:
        raise AssertionError(f"no output of kind {kind!r}")
    try:
        return save_to_duckdb(value, node_id=f"upstream-{kind}")
    finally:
        for dataset in opened:
            dataset.close()


def _received(sent: dict, art_id: str, placeholder: str) -> dict:
    """What a Python node whose input is *sent*, naming *art_id* where the case
    names *placeholder*, receives, as the backend and the sandbox read it."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref
    from utk_curio.sandbox.app.worker import execute_code
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    sent = json.loads(json.dumps(sent).replace(json.dumps(placeholder), json.dumps(art_id)))
    ref = parse_input_ref(sent)
    result = execute_code(
        CHECK, ref["path"], "curio.builtin/python-computation", ref["dataType"],
        save_dataset=False, input_slots=[0],
    )
    assert result["stderr"] == "", result["stderr"]
    return load_from_duckdb(result["output"]["path"])


def test_an_input_that_names_no_type_is_read_by_its_reference():
    from utk_curio.backend.app.execution.node_exec import parse_input_ref

    assert parse_input_ref({"path": "art-1"}) == {"path": "art-1", "dataType": ""}
    assert parse_input_ref({"filename": "art-1"}) == {"path": "art-1", "dataType": ""}
    # One that names its type keeps it, and a bundle's outputs read as a file.
    assert parse_input_ref({"path": "art-1", "dataType": "raster"}) == {"path": "art-1", "dataType": "raster"}
    assert parse_input_ref({"filename": "art-1", "dataType": "outputs"}) == {"path": "art-1", "dataType": "file"}


def test_a_blank_file_name_names_nothing_beside_a_path_that_names_the_input():
    """The input is read by the name that is not blank, a bundle of a Data
    Pool's layers too, whatever it holds inline. One that names nothing is
    read as before."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref

    layers = [{"dataType": "geodataframe", "data": {"features": []}, "layerName": "roads"}]
    for blank in ("", "  ", None):
        assert parse_input_ref({"filename": blank, "path": "art-1", "dataType": "dataframe"}) == {
            "path": "art-1", "dataType": "dataframe",
        }, blank
        assert parse_input_ref({"filename": blank, "path": "art-1", "dataType": "outputs", "data": layers}) == {
            "path": "art-1", "dataType": "file",
        }, blank
    assert parse_input_ref({"filename": "", "dataType": "dataframe"}) == {"path": "", "dataType": "dataframe"}


def test_a_layer_named_by_its_file_on_one_circle_of_several_is_read_by_that_name():
    """A Data Pool of one layer read from one artifact names it by its
    ``filename`` (``useTableData``), and a node with several inputs gets it
    as an element of its bundle: read by that name, the output a run on the
    server hands on through the pool, not as the rows the pool holds. An
    element that names a ``path`` is read by it, and one that names nothing
    is read as it is."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref

    pool = {"dataType": "geodataframe", "data": {"features": []}, "layerName": "roads", "filename": "art-1"}
    named = {"path": "art-2", "filename": "art-3", "dataType": "dataframe"}
    inline = {"dataType": "geodataframe", "data": {"features": []}, "layerName": "parks"}

    assert parse_input_ref({"dataType": "outputs", "data": [pool, named, inline]}) == {
        "path": [{"path": "art-1", "dataType": "geodataframe"}, named, inline],
        "dataType": "outputs",
    }


def test_a_python_node_receives_through_a_data_pool_what_it_receives_without_one(store):
    for case in _cases():
        placeholder = case["handedOn"]["path"]
        art_id = _stored(case["artifact"], store)

        direct = _received(case["sent"]["direct"], art_id, placeholder)
        pooled = _received(case["sent"]["pool"], art_id, placeholder)

        assert len(direct["rasters"]) == case["rasters"], f"{case['name']}: {direct}"
        assert pooled == direct, f"{case['name']}: through the pool {pooled}, directly {direct}"


def _returned(code: str, sent: dict, input_slots) -> object:
    """What a Python node of *code* returns when its input is *sent*, as the
    backend and the sandbox read it, on the circles *input_slots*, or with
    none named."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref
    from utk_curio.sandbox.app.worker import execute_code
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    ref = parse_input_ref(sent)
    result = execute_code(
        code, ref["path"], "curio.builtin/python-computation", ref["dataType"], save_dataset=False, input_slots=input_slots,
    )
    assert result["stderr"] == "", result["stderr"]
    return load_from_duckdb(result["output"]["path"])


def _received_whole(sent: dict, slots=(0,), *, named: bool = True) -> list:
    """What a Python node whose input is *sent* receives on each of its
    circles *slots* (:data:`WHOLE`), or with none *named* as each ``input_k``."""
    circles = "[" + ", ".join(f"input_{slot}" for slot in slots) + "]"
    return _returned(WHOLE.replace("CIRCLES", circles), sent, list(slots) if named else None)


def _naming_stored(sent: dict, kinds, folder: Path) -> dict:
    """*sent*, a case's, naming an output in the store wherever it names one of
    *kinds*."""
    text = json.dumps(sent)
    for kind in kinds:
        if f'"art-{kind}"' in text:
            text = text.replace(f'"art-{kind}"', json.dumps(_stored(kind, folder)))
    return json.loads(text)


def test_a_python_node_receives_each_input_of_a_data_pool_of_several_as_it_receives_it_without_one(store):
    """The pool alone on the node's one circle, on either circle of two, and
    gathered with another input by a second pool."""
    note = {"path": _stored("text", store), "dataType": "str"}
    for case in _cases("several"):
        pool = _naming_stored(case["sent"]["pool"], case["artifacts"], store)
        each = [_received_whole(ref)[0] for ref in pool["data"]]
        assert each[0] and each[1] and each[0] != each[1], f"{case['name']}: {each}"

        def on(*circles):
            return _received_whole({"dataType": "outputs", "data": list(circles)}, slots=(0, 1))

        assert _received_whole(pool) == [each], case["name"]
        assert on(pool, note) == [each, "a note"], case["name"]
        assert on(note, pool) == ["a note", each], case["name"]
        assert on({"dataType": "outputs", "data": [pool, note]}, note) == [[each, "a note"], "a note"], case["name"]


#: The outputs the tabs of the cases' ``byTabs`` name.
NAMED_BY_TABS = ("loop", "parks", "river", "tuple", "south")


def test_a_node_that_goes_by_the_tabs_receives_each_of_them_in_its_place(store):
    """All on its one circle, as a Map Editor and a Data Export are sent them,
    and with no circle named, as an Autark node's load is, each as the
    ``input_k`` of its place."""
    for case in _cases("byTabs"):
        sent = _naming_stored(case["sent"]["tabs"], NAMED_BY_TABS, store)

        assert _received_whole(sent) == [case["receives"]], case["name"]
        assert _received_whole(sent, range(len(case["receives"])), named=False) == case["receives"], case["name"]


def test_a_map_editors_edit_lands_on_the_layer_its_map_calls_by_that_place(store):
    """Below a pool of a layer with no features and two more, the map draws the
    two, and calls the second ``input_1``."""
    [case] = [case for case in _cases("byTabs") if case["name"] == "a layer with no features and two more"]
    edit = textwrap.indent(textwrap.dedent("""\
        done = curio_edit_features(
            input_0, [{"op": "set", "column": "seen", "value": "yes", "ids": ["Maggie Daley Park"]}],
            key="name", layer="input_1",
        )
        return [
            [feature["properties"]["name"] for feature in layer["data"]["features"] if feature["properties"].get("seen")]
            for layer in done["data"]
        ]
    """), "    ")

    assert _returned(edit, _naming_stored(case["sent"]["tabs"], NAMED_BY_TABS, store), [0]) == [[], ["Maggie Daley Park"]]


def test_every_output_that_the_inputs_gathered_on_a_circle_name_is_one_of_the_runs_inputs():
    """Each of them is read by the rule of an input, in its place and at any
    depth: a layer named by its file by that name, a raster held inline from
    the output it was read from. The run's inputs are what all of them name."""
    from utk_curio.backend.app.execution.node_exec import element_names, inline_raster_names, input_names, parse_input_ref

    def gathered(*inputs):
        return {"dataType": "outputs", "data": list(inputs)}

    layer = {"dataType": "geodataframe", "data": {"features": []}, "layerName": "roads", "filename": "art-1"}
    rasters = {"path": "art-2", "dataType": "dict"}
    inline = {"dataType": "raster", "data": "dem.tif", "artifact": "art-4", "part": 0}
    table = {"path": "art-3", "dataType": "dataframe"}

    ref = parse_input_ref(gathered(gathered(gathered(layer, rasters), inline), table, rasters))

    named = {"path": "art-1", "dataType": "geodataframe"}
    assert ref == {"path": [gathered(gathered(named, rasters), inline), table, rasters], "dataType": "outputs"}
    assert input_names(ref) == ["art-1", "art-2", "art-3"]
    assert element_names(ref) == [[["art-1", "art-2"]], "art-3", "art-2"]
    assert inline_raster_names(ref) == ["art-4"]

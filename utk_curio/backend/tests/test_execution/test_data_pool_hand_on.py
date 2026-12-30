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
is wired to.

A node that goes by the tables, layers or tabs its input holds must receive the
pool's tabs (``byTabs``), each in its place, whoever runs it: the page, which
sends the pool's inputs under the type ``tabs``, or the server, whose plan of the
same dataflow (``run_engine.run_events``) runs here on the outputs in the store.
An edit by each name the page's map gives a layer (``calls``), which the Jest
half checks, must land on that layer by every route, below a Data Pool and below
a Simple View (``views``). A Python node of the same dataflow gets the inputs.
Once a connection above goes, an edit by the name the canvas gives it then
(``utils/references/followedNames.cases.json``) must land where it did before.

A dataflow saved before its outputs carried their type restores each as its
path alone (``normalizeFlowInput`` of a string), and a node it feeds sends that:
such an input is read by its reference, as one that names its type is.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import textwrap
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
FRONTEND_SRC = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows" / "src"
CASES_FILE = FRONTEND_SRC / "hook" / "dataPoolHandOn.cases.json"
WIRE_FILE = FRONTEND_SRC / "utils" / "raster" / "rasterWire.cases.json"
FOLLOWED_FILE = FRONTEND_SRC / "utils" / "references" / "followedNames.cases.json"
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

    def layer(name):
        places = PLACES.get(name, [])
        return gpd.GeoDataFrame({"name": [each for each, _at in places]}, geometry=[Point(*at) for _name, at in places], crs="EPSG:4326")

    def record(name, held):
        return {"name": name, "type": "points", "geojson": json.loads(held.to_json())}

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
    elif kind in PLACES or kind == "bare":
        value = layer(kind)
    elif kind == "pair":
        value = (layer("loop"), layer("parks"))
    elif kind == "three":
        value = (layer("bare"), layer("loop"), layer("parks"))
    elif kind == "half":
        value = (layer("bare"), layer("parks"))
    elif kind == "hollow":
        value = (layer("bare"), layer("bare"))
    elif kind == "counted":
        value = [5, layer("loop"), layer("parks")]
    elif kind == "none":
        value = []
    elif kind == "places":
        value = {"bare": layer("bare"), "center": layer("loop"), "lakefront": layer("parks")}
    elif kind == "osm":
        value = [record("roads", layer("bare")), record("parks", layer("parks"))]
    elif kind == "park":
        value = [record("parks", layer("parks"))]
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


def _ran(code: str, sent: dict, input_slots) -> dict:
    """What the sandbox answers for a Python node of *code* whose input is
    *sent*, as the backend and the sandbox read it, on the circles
    *input_slots*, or with none named."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref
    from utk_curio.sandbox.app.worker import execute_code

    ref = parse_input_ref(sent)
    return execute_code(
        code, ref["path"], "curio.builtin/python-computation", ref["dataType"], save_dataset=False, input_slots=input_slots,
    )


def _returned(code: str, sent: dict, input_slots) -> object:
    """What that node returns (:func:`_ran`)."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    result = _ran(code, sent, input_slots)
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


def _case_in_the_store(case: dict, folder: Path) -> dict:
    """*case*, each output it names one in the store, but one a raster says it was named by."""
    named = dict.fromkeys(re.findall(r'"art-([a-z]+)"', json.dumps(case)))
    return _naming_stored(case, [kind for kind in named if kind != "scan"], folder)


def _tabs(case: dict):
    """What a node that goes by the tabs receives on the circle the pool feeds."""
    return case["receives"][0] if len(case["receives"]) == 1 else case["receives"]


def _shown(case: dict):
    """What a Data Summary receives there: the only tab with rows by itself,
    else the list of those with rows."""
    with_rows = [tab for tab in case["receives"] if not isinstance(tab, dict) or any(map(len, tab.values()))]
    return with_rows[0] if len(with_rows) == 1 else with_rows


def _opened(sent: dict, how: str) -> dict:
    """*sent*, what a page sends for a Map Editor of the pool of a case, under
    the type *how*, by which any input that may hold several is opened."""
    held = sent.get("held") or sent.get("pool") or sent["tabs"]
    inputs = held["data"] if isinstance(held.get("data"), list) else [held]
    return {"dataType": how, "data": inputs}


def test_a_node_that_goes_by_the_tabs_receives_each_of_them_by_its_number(store):
    """What the page sends for it: all on its one circle, as for a Map Editor
    and a Data Export, with no circle named, as for an Autark node's load, each
    as the ``input_k`` of its number, and for a Data Summary the one it shows."""
    for case in _cases("byTabs"):
        sent = _case_in_the_store(case, store)["sent"]

        assert _received_whole(sent["tabs"]) == [_tabs(case)], case["name"]
        each = sent["tabs"] if "pool" not in sent else _opened(sent, "tabs")
        assert _received_whole(each, range(len(case["receives"])), named=False) == case["receives"], case["name"]
        if "pool" in sent:
            assert _received_whole(_opened(sent, "tab")) == [_shown(case)], case["name"]


PYTHON, JAVASCRIPT = "curio.builtin/python-computation", "curio.builtin/js-computation"
MAP_EDITOR = "curio.builtin/edit-features"
POOL, VIEW = "curio.builtin/data-pool", "curio.builtin/vis-simple"
#: The nodes that go by the tabs, but an Autark node that loads data.
BY_TABS = (MAP_EDITOR, "curio.builtin/data-export", "curio.builtin/data-summary")
#: That a run executes them, as their manifest says.
ROSTER = {
    **{node_type: {"executable": True, "engine": "python"} for node_type in (PYTHON, *BY_TABS)},
    JAVASCRIPT: {"executable": True, "engine": "javascript"},
}
#: An Autark node whose data section bins the features of its input's second table.
LOADS = {"data": [{"type": "heatmap", "joinDataRef": "input_1", "outputTableName": "density",
                   "near": {"distance": 200}, "grid": {"rows": 2, "columns": 2}}]}


def _handed_by_the_server(handed_on: dict, readers: dict, *between, reuse=None, also=None) -> dict:
    """What a run on the server hands each of *readers*, ``{node id: type}``,
    below *between*, a Data Pool or a view and what else hands its data down to
    them: one node for each output *handed_on* names feeds the first, and one of
    the output *also* the last's next circle. With *reuse*, what the canvas says
    the first holds, the run is the owner's Run this node of the readers, which
    reuses it."""
    from utk_curio.backend.app.execution import run_engine

    given = handed_on["data"] if isinstance(handed_on.get("data"), list) else [handed_on]
    made = {**{f"source-{at}": ref for at, ref in enumerate(given)}, **({"also": also} if also else {})}
    chain = [f"between-{at}" for at in range(len(between))]
    nodes = [{"id": node_id, "type": PYTHON, "content": "return 1"} for node_id in made]
    nodes += [{"id": node_id, "type": node_type, "content": ""} for node_id, node_type in zip(chain, between)]
    nodes += [{"id": node_id, "type": node_type, "content": json.dumps(LOADS) if "autk" in node_type else "return 1"}
              for node_id, node_type in readers.items()]
    wires = [(source, chain[0], f"in_{at}" if at else "in") for at, source in enumerate(made) if source != "also"]
    wires += [(above, below, "in") for above, below in zip(chain, chain[1:])]
    wires += [("also", chain[-1], "in_1")] if also else []
    wires += [(chain[-1], node_id, "in") for node_id in readers]
    edges = [{"id": f"{source}-{target}", "source": source, "target": target, "targetHandle": circle} for source, target, circle in wires]
    asked = {} if reuse is None else {"target_node_ids": list(readers), "reuse": {**made, chain[0]: reuse}}
    return _given_to(run_engine.plan_run({"dataflow": {"nodes": nodes, "edges": edges}}, templates=ROSTER, **asked), made, readers)


def _given_to(plan, made: dict, readers) -> dict:
    """What the run of *plan* hands each of *readers*, *made* the outputs of the
    nodes that make one of a case's, by their ids."""
    from utk_curio.backend.app.execution import run_engine

    handed: dict = {}

    def execute(step, _code, input_ref):
        handed[step.node_id] = input_ref
        return {"output": made.get(step.node_id) or {"path": "made", "dataType": "dict"}}

    for _event in run_engine.run_events(plan, execute):
        pass
    return {node_id: handed[node_id] for node_id in readers}


def _handed_to_an_editor(below: dict, *others: dict, reuse=None) -> dict:
    """What a run on the server hands a Map Editor below *below*, a Data Pool or
    a view of what feeds each of its circles, one of the two again or an output
    (the cases' ``below``), and *others*, one on each circle after it. With *reuse*, what the canvas says it holds, the run
    is the owner's Run this node of the editor, which reuses it."""
    from utk_curio.backend.app.execution import run_engine

    nodes, edges, made = [], [], {}

    def add(one: dict) -> str:
        node_id = f"node-{len(nodes)}"
        node_type = POOL if "pool" in one else VIEW if "view" in one else PYTHON
        nodes.append({"id": node_id, "type": node_type, "content": "return 1" if node_type == PYTHON else ""})
        if node_type == PYTHON:
            made[node_id] = one
        for at, each in enumerate(one.get("pool") or one.get("view") or []):
            edges.append({"id": f"{node_id}-{at}", "source": add(each), "target": node_id, "targetHandle": f"in_{at}" if at else "in"})
        return node_id

    edges += [{"id": f"to-editor-{at}", "source": add(each), "target": "editor", "targetHandle": f"in_{at}" if at else "in"}
              for at, each in enumerate((below, *others))]
    nodes.append({"id": "editor", "type": MAP_EDITOR, "content": "return 1"})
    asked = {} if reuse is None else {"target_node_ids": ["editor"], "reuse": {**made, "node-0": reuse}}
    plan = run_engine.plan_run({"dataflow": {"nodes": nodes, "edges": edges}}, templates=ROSTER, **asked)
    return _given_to(plan, made, ["editor"])["editor"]


def _held(case: dict) -> dict:
    """What the canvas says a pool of *case* holds."""
    return case["sent"].get("held") or case["sent"]["pool"]


def _stored_cases(folder: Path) -> list:
    """The cases of a pool whose inputs the store holds, which a run on the server reads."""
    return [_case_in_the_store(case, folder) for case in _cases("byTabs") if "pool" in case["sent"]]


def test_a_run_on_the_server_gives_each_node_below_a_data_pool_the_tabs_or_the_inputs(store):
    """Run All, and the owner's Run this node of them all, which reuses what
    the pool holds: one run hands each node its own."""
    readers = {
        **{node_type: node_type for node_type in BY_TABS}, "loads": "curio.builtin/autk-grammar",
        "python": PYTHON, "javascript": JAVASCRIPT,
    }
    for case in _stored_cases(store):
        inputs = _received_whole(case["sent"]["pool"])
        for route, reuse in (("Run All", None), ("Run this node", _held(case))):
            handed = _handed_by_the_server(case["handedOn"], readers, POOL, reuse=reuse)

            for node_type in BY_TABS:
                tabs = _shown(case) if node_type.endswith("data-summary") else _tabs(case)
                assert _received_whole(handed[node_type]) == [tabs], f"{case['name']}: {route} of {node_type}"
            loads = _received_whole(handed["loads"], range(len(case["receives"])), named=False)
            assert loads == case["receives"], f"{case['name']}: {route} of a load"
            assert _received_whole(handed["python"]) == inputs, f"{case['name']}: {route} of a Python node"
            # The same input, which each language reads the same (sandbox/tests/test_gathered_inputs.py).
            assert handed["javascript"] == handed["python"], f"{case['name']}: {route} of a JavaScript node"


#: A Map Editor's code that marks the features FEATURES of the layer LAYER, and
#: returns the names of those marked in each layer with features it hands on.
EDIT = textwrap.indent(textwrap.dedent("""\
    def marked(one):
        held = (one.get("geojson") or one.get("data")) if isinstance(one, dict) else None
        if hasattr(one, "columns"):
            rows = one.to_dict("records")
        elif isinstance(held, dict) and held.get("type") == "FeatureCollection":
            rows = [feature["properties"] for feature in held["features"]]
        else:
            inside = held if isinstance(held, list) else one.values() if isinstance(one, dict) else one
            return [each for item in inside for each in marked(item)] if isinstance(one, (dict, list, tuple)) else []
        return [[row["name"] for row in rows if row.get("seen") == "yes"]] if rows else []

    return marked(curio_edit_features(
        input_0, [{"op": "set", "column": "seen", "value": "yes", "ids": FEATURES}], key="name", layer=LAYER,
    ))
"""), "    ")


def _lands(calls: dict, sent, circles: int = 1) -> dict:
    """The features marked in each layer, by the name of *calls* an edit of that
    layer's last feature names it by, or what the run says as it fails: a run of
    a Map Editor of so many *circles*."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    lands, code = {}, EDIT
    if circles > 1:
        each = ", ".join(f"input_{circle}" for circle in range(circles))
        code = EDIT.replace("input_0, [", f"[{each}], [").replace("layer=LAYER,", "layer=LAYER, by_input=True,")
    for name, features in calls.items():
        result = _ran(code.replace("LAYER", repr(name)).replace("FEATURES", repr(features[-1:])), sent, list(range(circles)))
        failed = result["stderr"].strip()
        lands[name] = failed.splitlines()[-1] if failed else load_from_duckdb(result["output"]["path"])
    return lands


def _on_its_own_layer(calls: dict) -> dict:
    """Each edit on its one feature of the layer of its name, the layers in the order of *calls*, and on no other."""
    return {name: [features[-1:] if other == name else [] for other in calls] for name, features in calls.items()}


def _as_a_read_gets(sent, folder: Path) -> tuple:
    """The input *sent*, and its data type, as an agent's read of it gets them,
    in a process of its own."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref
    from utk_curio.sandbox.isolation.child import rebuild_input
    from utk_curio.sandbox.isolation.runner import _build_input_spec

    ref, staged = parse_input_ref(sent), tempfile.mkdtemp(dir=folder)
    return rebuild_input(_build_input_spec(ref["path"], ref["dataType"], staged, None), staged), ref["dataType"]


def _read_by_an_agent(sent, folder: Path, **editor) -> dict:
    """The features of each layer that has some, by the name an agent's read of
    the map calls it by (``map_layers.MapLayers``), its input *sent*: the map's
    own, or that of the Map Editor whose code holds the settings *editor*."""
    from utk_curio.sandbox.util.map_layers import MapLayers

    value, data_type = _as_a_read_gets(sent, folder)
    drawn = MapLayers(value, {"slots": [0], "dataType": data_type, "oneTable": [False],
                              "editor": {"settings": editor, "circles": 1} if editor else None})
    tables = {one.table: one.layer.table() for one in drawn.shown()}
    return {name: table["name"].tolist() for name, table in tables.items() if len(table)}


def test_an_agent_reads_each_layer_of_the_map_by_the_name_the_page_gives_it(store):
    """Before any edit and after one, below a pool and below a view."""
    cases = [(case, POOL) for case in _stored_cases(store)] + [(_case_in_the_store(case, store), VIEW) for case in _cases("views")]
    for case, above in cases:
        # An Autark map reads its input as a Map Editor that feeds it does.
        sent = _handed_by_the_server(case["handedOn"], {"editor": MAP_EDITOR}, above)["editor"]
        calls, read = case["calls"], {"the map": _read_by_an_agent(sent, store)}
        for name, features in calls.items():
            without = {"key": "name", "edits": [{"op": "remove", "layer": name, "ids": features}]}
            read[f"without {name}"] = _read_by_an_agent(sent, store, **without)

        assert read == {
            "the map": calls,
            **{f"without {name}": {other: held for other, held in calls.items() if other != name} for name in calls},
        }, f"{case['name']} below {above}"


def test_an_agent_reads_for_a_chart_the_rows_of_the_first_tab(store):
    """A chart that names no table draws the first tab, one with no rows too, as
    the Jest half checks: its rows are asked for as those of that tab. One that
    is no table has none."""
    from utk_curio.sandbox.reads import ReadRefused, networks

    everyone = [name for places in PLACES.values() for name, _at in places]
    for case in _stored_cases(store):
        sent = _handed_by_the_server(case["handedOn"], {"editor": MAP_EDITOR}, POOL)["editor"]
        value, data_type = _as_a_read_gets(sent, store)
        asked = {"slots": [0], "dataType": data_type, "firstTab": True,
                 "match": {"field": "name", "values": everyone, "rows": 50}}
        try:
            read = {"name": [row["cells"]["name"] for row in networks.answered(value, asked, str(store))["rows"]]}
        except ReadRefused as refused:
            read = refused.code

        first = case["receives"][0]
        # A layer an Autark node found empty has no columns either.
        assert read == ("not-a-table" if not isinstance(first, dict) else first or "no-column"), case["name"]


def test_an_edit_lands_on_the_layer_its_map_calls_by_that_name_whoever_runs_the_map_editor(store):
    """Below the pool, straight or through a view, and below a second pool,
    alone and before another input, whose table counts after them all."""
    river = {"path": _stored("river", store), "dataType": "geodataframe"}
    for case in _stored_cases(store):
        calls, routes = case["calls"], {}
        for between in ((POOL,), (POOL, VIEW), (POOL, POOL)):
            for route, reuse in (("Run All", None), ("Run this node", _held(case))):
                handed = _handed_by_the_server(case["handedOn"], {"editor": MAP_EDITOR}, *between, reuse=reuse)
                routes[f"{route} below {' and '.join(between)}"] = handed["editor"]
        routes["a play in the page"] = case["sent"]["tabs"]

        assert {route: _lands(calls, sent) for route, sent in routes.items()} == dict.fromkeys(routes, _on_its_own_layer(calls)), case["name"]

        calls = {**calls, f"input_{len(case['receives'])}": ["Chicago River"]}
        for route, reuse in (("Run All", None), ("Run this node", _held(case))):
            handed = _handed_by_the_server(case["handedOn"], {"editor": MAP_EDITOR}, POOL, POOL, reuse=reuse, also=river)["editor"]
            assert _lands(calls, handed) == _on_its_own_layer(calls), f"{case['name']}, before another input: {route}"


def test_an_edit_lands_on_its_layer_below_a_pool_of_views_of_pools_and_of_a_pool_with_no_features(store):
    """By the name the page's map gives it there, whoever runs the Map Editor."""
    for case in _cases("nested"):
        case = _case_in_the_store(case, store)
        pool = case["sent"]["pool"]
        routes = {
            "Run All": _handed_to_an_editor(case["below"]), "Run this node": _handed_to_an_editor(case["below"], reuse=pool),
            "a play in the page": {**pool, "dataType": "tabs"},
        }

        lands = {route: _lands(case["calls"], sent) for route, sent in routes.items()}
        assert lands == dict.fromkeys(routes, _on_its_own_layer(case["calls"])), case["name"]


def test_an_edit_lands_on_its_layer_where_a_view_of_several_feeds_one_of_the_map_editors_circles(store):
    """By the name its map gives it, which calls all that a circle brings by that circle: an agent's read calls it so too."""
    from utk_curio.sandbox.util.map_layers import MapLayers

    for case in _cases("circles"):
        case = _case_in_the_store(case, store)
        circles, calls = case["circles"], case["calls"]
        sent = _handed_to_an_editor(*circles)
        value, data_type = _as_a_read_gets(sent, store)
        drawn = MapLayers(value, {"slots": list(range(len(circles))), "dataType": data_type, "oneTable": ["path" in one for one in circles]})

        assert _lands(calls, sent, len(circles)) == _on_its_own_layer(calls), case["name"]
        tables = {one.table: one.layer.table() for one in drawn.shown()}
        assert {name: table["name"].tolist() for name, table in tables.items() if len(table)} == calls, case["name"]


def _without(below: dict, goes: list) -> dict:
    """*below*, a case's, once the connection that *goes* leads down to went."""
    [(kind, each)] = below.items()
    at, *further = goes
    return {kind: [*each[:at], *([_without(each[at], further)] if further else []), *each[at + 1:]]}


def _told(below: dict) -> dict:
    """What the canvas says a pool or a view of *below* holds."""
    held = [_told(one) for one in below.get("pool") or below.get("view") or []]
    return below if not held else held[0] if len(held) == 1 else {"dataType": "outputs", "data": held}


def test_an_edit_stays_on_its_table_once_a_connection_above_went(store):
    """By the name the canvas gives it then, whoever runs the Map Editor. One
    whose table went marks nothing, and the run says why."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    every = [name for places in PLACES.values() for name, _at in places]

    def marks(layer: str, sent: dict):
        result = _ran(EDIT.replace("LAYER", repr(layer)).replace("FEATURES", repr(every)), sent, [0])
        failed = result["stderr"].strip()
        return failed.splitlines()[-1] if failed else [marked for marked in load_from_duckdb(result["output"]["path"]) if marked]

    for case in json.loads(FOLLOWED_FILE.read_text(encoding="utf-8"))["cases"]:
        if not case["calls"]:
            continue
        case = _case_in_the_store(case, store)
        was, left = case["below"], _without(case["below"], case["goes"])
        held = _told(left)
        routes = {
            "Run All": _handed_to_an_editor(left), "Run this node": _handed_to_an_editor(left, reuse=held),
            "a play in the page": {**held, "dataType": "tabs"} if "pool" in left and "data" in held else held,
        }
        for name, now in {**case["names"], **case.get("edits", {})}.items():
            [features] = marks(name, _handed_to_an_editor(was))
            for route, sent in routes.items():
                then, where = marks(now or "input_?", sent), f"{case['name']}: {name}, {route}"
                if now is None:
                    assert "input_?: the edge for this input was deleted" in then, where
                elif features in case["calls"].values():
                    assert then == [features], where
                else:
                    assert f"has no layer {now}" in then, where


def test_a_run_told_the_tabs_of_a_pool_gives_those_with_no_rows_to_the_nodes_that_go_by_them(store):
    """The owner's Run this node, where the canvas tells the tabs in the place
    of the pool's inputs. Any other node gets those with rows, as it does by a
    play in the page."""
    readers = {**{node_type: node_type for node_type in BY_TABS}, "loads": "curio.builtin/autk-grammar", "python": PYTHON}
    for case in _cases("told"):
        case = _case_in_the_store(case, store)
        handed = _handed_by_the_server(case["handedOn"], readers, POOL, reuse=case["held"])

        assert _lands(case["calls"], handed[MAP_EDITOR]) == _on_its_own_layer(case["calls"]), case["name"]
        for node_type in BY_TABS:
            tabs = _shown(case) if node_type.endswith("data-summary") else _tabs(case)
            assert _received_whole(handed[node_type]) == [tabs], f"{case['name']}: {node_type}"
        assert _received_whole(handed["loads"], range(len(case["receives"])), named=False) == case["receives"], case["name"]
        assert _received_whole(handed["python"]) == [_shown(case)], case["name"]


def test_below_a_simple_view_an_edit_lands_on_the_layer_its_map_counts_by_input(store):
    for case in _cases("views"):
        case = _case_in_the_store(case, store)
        handed = _handed_by_the_server(case["handedOn"], {"editor": MAP_EDITOR}, VIEW)["editor"]

        assert handed == case["handedOn"], case["name"]
        assert _lands(case["calls"], handed) == _on_its_own_layer(case["calls"]), case["name"]


def _by_each_route(handed_on: dict, sent: dict, node_type: str = MAP_EDITOR) -> dict:
    """What a node of *node_type* below a pool of *handed_on* is handed by each
    way it runs, *sent* being what the page says of the pool (``sent``)."""
    held = sent.get("held") or sent["pool"]
    return {
        "Run All": _handed_by_the_server(handed_on, {"node": node_type}, POOL)["node"],
        "Run this node": _handed_by_the_server(handed_on, {"node": node_type}, POOL, reuse=held)["node"],
        "a play in the page": sent["tabs"],
    }


def _gathering(*names) -> dict:
    """What the page says of a pool of the outputs *names*, each a layer or a tuple of layers, a Map Editor its reader."""
    refs = [{"path": f"art-{name}", "dataType": "outputs" if name in ("pair", "three", "half") else "geodataframe"} for name in names]
    pool = {"dataType": "outputs", "data": refs}
    return {"handedOn": pool, "sent": {"pool": pool, "tabs": {**pool, "dataType": "tabs"} if "outputs" in {ref["dataType"] for ref in refs} else pool}}


@pytest.mark.parametrize("was, now, stays", [
    (("loop", "parks", "river"), ("bare", "parks", "river"), {"input_1": "parks", "input_2": "river"}),
    (("loop", "parks", "river"), ("loop", "bare", "river"), {"input_0": "loop", "input_2": "river"}),
    (("loop", "parks"), ("bare", "parks"), {"input_1": "parks"}),
    (("loop", "parks"), ("loop", "bare"), {"input_0": "loop"}),
    (("pair", "river"), ("half", "river"), {"input_1": "parks", "input_2": "river"}),
], ids=["the-first-of-three", "the-second-of-three", "the-first-of-two", "the-second-of-two", "the-first-of-a-tuple"])
def test_an_edit_stays_on_its_table_when_a_filter_empties_another(store, was, now, stays):
    """The edit is saved while every table has rows. Then a filter above the
    pool leaves one of them none, and some row comes back later."""
    for names in (was, now, was):
        case = _case_in_the_store(_gathering(*names), store)
        calls = {name: [place for place, _at in PLACES[kind]] for name, kind in stays.items()}
        for route, sent in _by_each_route(case["handedOn"], case["sent"]).items():
            marked = {name: [each for each in _lands({name: features}, sent)[name] if each] for name, features in calls.items()}

            assert marked == {name: [features[-1:]] for name, features in calls.items()}, f"{names}: {route}"


def test_an_edit_on_the_table_that_went_empty_changes_nothing_and_the_run_says_so(store):
    """So does one saved when the page gave the first table with rows its
    number. With no other table there, an edit of one that is not is refused."""
    case = _case_in_the_store(_gathering("bare", "loop", "parks"), store)
    for route, sent in _by_each_route(case["handedOn"], case["sent"]).items():
        assert _lands({"input_0": ["Loop"]}, sent) == {"input_0": [[], []]}, route
        said = _ran(EDIT.replace("LAYER", "'input_0'").replace("FEATURES", "['Loop']"), sent, [0])["stdout"]
        assert "Map Editor: layer input_0 has no rows, so its edits change nothing. The layers with rows are input_1, input_2." in said, route
        assert "has no layer input_3" in _lands({"input_3": ["Loop"]}, sent)["input_3"], route


def test_a_data_exports_part_stays_on_its_table_when_a_filter_empties_another(store):
    """By the label its menu gives the part, which counts the parts; and a part
    with no rows is told as one."""
    def wrote(sent, part) -> tuple:
        result = _ran(f"    return curio_export(input_0, 'picked', part={part!r})", sent, [0])
        assert result["stderr"] == "", result["stderr"]
        [name] = {path for path in store.rglob("picked.geojson")}
        features = json.loads(name.read_text(encoding="utf-8"))["features"]
        name.unlink()
        return [feature["properties"]["name"] for feature in features], result["stdout"]

    parks = [name for name, _at in PLACES["parks"]]
    for names in (("loop", "parks", "river"), ("bare", "parks", "river"), ("bare", "parks"), ("half", "river")):
        case = _case_in_the_store(_gathering(*names), store)
        for route, sent in _by_each_route(case["handedOn"], case["sent"], "curio.builtin/data-export").items():
            assert wrote(sent, "Geo table · part 2")[0] == parks, f"{names}: {route}"
            if "loop" not in names:
                exported, said = wrote(sent, "Geo table · part 1")
                assert exported == [] and any("'Geo table · part 1' has no rows" in line for line in said), f"{names}: {route}"


def test_a_data_export_writes_the_layers_of_a_pools_one_autark_node_as_its_tabs(store):
    """Each in a file of its own, named as its tab, in a zip, or the one its
    Part picks; a pool's only tab as itself. Fed by the Autark node with no
    pool between, it writes the one JSON it did."""
    def wrote(sent, part="") -> tuple:
        result = _ran(f"    return curio_export(input_0, 'picked', part={part!r})", sent, [0])
        assert result["stderr"] == "", result["stderr"]
        [file] = store.rglob("picked.*")
        if file.suffix == ".zip":
            with zipfile.ZipFile(file) as archive:
                held = {name: [each["properties"]["name"] for each in json.loads(archive.read(name))["features"]]
                        for name in archive.namelist() if name != "bundle.json"}
        else:
            held = json.loads(file.read_text(encoding="utf-8"))
        file.unlink()
        return file.suffix, held

    parks = [name for name, _at in PLACES["parks"]]
    for kind in ("osm", "park"):
        layers = {"path": _stored(kind, store), "dataType": "list"}
        sent = {"pool": layers, "tabs": {"dataType": "tabs", "data": [layers]}}
        for route, handed in _by_each_route(layers, sent, "curio.builtin/data-export").items():
            ending, held = wrote(handed)
            if kind == "osm":
                assert (ending, held) == (".zip", {"roads.geojson": [], "parks.geojson": parks}), route
            else:
                assert (ending, [each["properties"]["name"] for each in held["features"]]) == (".geojson", parks), route
            ending, held = wrote(handed, "parks")
            assert (ending, [each["properties"]["name"] for each in held["features"]]) == (".geojson", parks), route
        ending, held = wrote(layers)
        assert (ending, held[-1]["name"]) == (".json", "parks"), kind


#: What a node reads on its circle, in the shape it has: each list, tuple, dict
#: and record by its kind, and the features of a table by their names, those an
#: edit marked with a star.
SHAPE = textwrap.indent(textwrap.dedent("""\
    def shape(value):
        if isinstance(value, dict) and "geojson" in value:
            return ["a record", *(f["properties"]["name"] + "*" * ("seen" in f["properties"]) for f in value["geojson"]["features"])]
        if isinstance(value, dict):
            return {key: shape(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [type(value).__name__, *map(shape, value)]
        if hasattr(value, "columns"):
            seen = value["seen"].notna() if "seen" in value.columns else [False] * len(value)
            return ["a table", *(name + "*" * bool(is_seen) for name, is_seen in zip(value["name"] if len(value) else [], seen))]
        return value

    return shape(input_0)
"""), "    ")


@pytest.mark.parametrize("above, name", [
    pytest.param(above, case["name"], id=f"{kind}-of-{case['name'].replace(',', '').replace(' ', '-')}")
    for kind, above, of in (("pool", POOL, "byTabs"), ("view", VIEW, "views")) for case in _cases(of)
    if above == VIEW or "pool" in case["sent"]
])
def test_below_a_map_editor_a_python_node_reads_the_inputs_in_the_shape_they_came(store, above, name):
    """The inputs a view or a pool gathered, one of which holds several layers:
    a tuple in their list is a tuple, and a list keeps its number, as with no
    Map Editor between, with the edits made in them and the new layers after
    them all."""
    from utk_curio.sandbox.util.codec import detect_kind
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    def below(sent, edits, **more):
        named = "".join(f", {name}={value!r}" for name, value in more.items())
        made = _ran(f"    return curio_edit_features(input_0, {edits!r}, key='name'{named})", sent, [0])
        assert made["stderr"] == "", made["stderr"]
        return _returned(SHAPE, {"path": made["output"]["path"], "dataType": detect_kind(load_from_duckdb(made["output"]["path"]))}, [0])

    [case] = [_case_in_the_store(case, store) for case in _cases("byTabs" if above == POOL else "views") if case["name"] == name]
    routes = _by_each_route(case["handedOn"], case["sent"]) if above == POOL else {
        "Run All": _handed_by_the_server(case["handedOn"], {"editor": MAP_EDITOR}, VIEW)["editor"]}
    came = _returned(SHAPE, case["handedOn"], [0])
    holds_several = any(isinstance(one, dict) or one[0] in ("list", "tuple") for one in came[1:] if isinstance(one, (dict, list)))
    for route, sent in routes.items():
        assert below(sent, []) == came, f"{route}, with no edit"
        if not holds_several and came[:2] != ["list", 5]:
            continue  # several tables, or one tuple: a list of its tables, as before
        for layer, features in case["calls"].items():
            edit = {"op": "set", "column": "seen", "value": "yes", "ids": features[-1:]}
            marked = json.loads(json.dumps(came).replace(f'"{features[-1]}"', f'"{features[-1]}*"'))
            assert below(sent, [edit], layer=layer) == marked, f"{route}, an edit of {layer}"
        mine = {"name": "mine", "geometry": "Point"}
        assert below(sent, [], new_layers=[mine]) == [*came, ["a record"]], f"{route}, a new layer"


def test_a_result_made_before_nodes_went_by_the_tabs_is_used_only_where_it_was_made_of_the_same():
    """What a node reads keys the same by each route, in what a run looks up and
    in what says whether a result is up to date. Where each input is one table,
    and below a pool of one table or one tuple, a Map Editor reads what every
    node read of it before, and its result stays good. Where an input is opened
    into its tabs it does not, nor does a Data Summary, which could not read the
    list, nor an Autark node's load, but for inputs of one table each. A Python
    node's result stays good everywhere."""
    from utk_curio.backend.app.runs import kept

    def told(ref, node_type=MAP_EDITOR) -> tuple:
        call = kept.StepCall("return 1", "python", ref, (0,))
        return kept.input_identity(ref), kept.made_from(call, packages={}, node_type=node_type, datasets={})

    readers = {"editor": MAP_EDITOR, "summary": "curio.builtin/data-summary", "loads": "curio.builtin/autk-grammar", "python": PYTHON}
    for case in _cases("byTabs"):
        if "pool" not in case["sent"]:
            continue
        handed_on, sent = case["handedOn"], case["sent"]
        run_all, this_node = (_handed_by_the_server(handed_on, readers, POOL, reuse=reuse) for reuse in (None, _held(case)))
        one_table_each = handed_on["dataType"] == "outputs" and all(ref["dataType"] == "geodataframe" for ref in handed_on.get("data", [{"dataType": ""}]))
        played = {"editor": sent["tabs"], "summary": _opened(sent, "tab"), "python": handed_on,
                  "loads": sent["pool"] if one_table_each else _opened(sent, "tabs")}
        as_before = {"editor": sent["tabs"]["dataType"] != "tabs", "summary": False, "loads": one_table_each, "python": True}

        for reader, node_type in readers.items():
            keys = [told(ref, node_type) for ref in (run_all[reader], this_node[reader], played[reader])]
            assert keys[0] == keys[1] == keys[2], f"{case['name']}: {reader}"
            same = {now == before for now, before in zip(keys[0], told(handed_on, node_type))}
            assert same == {as_before[reader]}, f"{case['name']}: {reader}"


@pytest.mark.parametrize("node_type", [MAP_EDITOR, "curio.builtin/data-export", "curio.builtin/data-summary", "curio.builtin/autk-grammar", PYTHON])
def test_below_a_data_pool_of_one_table_every_node_gets_that_table_as_before(node_type):
    """The reference itself, its name and its type, by Run All and by the
    owner's Run this node, for a table, a layer, a raster and a value."""
    for data_type in ("dataframe", "geodataframe", "raster", "str", "int"):
        one = {"path": "art-loop", "dataType": data_type}
        for reuse in (None, one):
            assert _handed_by_the_server(one, {"node": node_type}, POOL, reuse=reuse)["node"] == one, data_type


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

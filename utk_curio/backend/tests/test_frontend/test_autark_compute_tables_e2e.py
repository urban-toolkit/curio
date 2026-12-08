"""Autark compute passes that write a new table, and data with compute and no view.

A GPGPU pass with an ``outputTableName`` writes its result as a new table and
leaves the table it computed over as it was; its ``layerType`` is the type the
new table is drawn and handed on as. Four city blocks near the Loop, each with
a ``value`` from 1 to 4, come from an Autark node's own data section, and each
pass doubles the value into ``twice``:

- a map whose own pass writes ``blocks_twice`` draws that table, each drawn
  block holding its doubled value and naming its input row;
- a compute step hands the new table on beside its source, as the sandbox
  stores it, the source without the doubled value and the new table as its
  ``layerType``;
- a node with data and compute and no view runs its compute: it hands on the
  doubled values, as the browser's part of a run on the server.

And a pass reads attribute matrices of a feature's own values, not of its
geometry: three squares, each with readings of two rows of three values, a
matrix of fixed ``rows`` and ``cols``, and one to three pairs of values, a
matrix of ``rows: 'auto'``. It writes each square's readings weighed by their
place, row after row, the sum of its pairs' products and how many pairs it
read.

Each check reads what the map draws or what the sandbox stores, not a frame.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_compute_tables_e2e.py -v
"""
from __future__ import annotations

import json
import time

from .utils import (
    api_json,
    assert_autark_map_drawn,
    frame_nodes,
    load_artifact_as_dict,
    node_execution_timeout_ms,
    play_node,
    require_owner_view,
    require_project_page,
    require_user_auth,
    save_dataflow,
    stub_login_and_enter_workflow,
    wait_for_node_done,
    wait_for_run_all_to_end,
    watch_run_all,
)

AUTK = "curio.builtin/autk-grammar"
DATA = "ct-data"
MAP = "ct-map"
STEP = "ct-step"
DATA_STEP = "ct-data-step"
MATRIX = "ct-matrix"
VALUES = [1, 2, 3, 4]
#: Each square's readings, two rows of three values.
READINGS = [[[1, 2, 3], [10, 20, 30]], [[2, 3, 4], [20, 30, 40]], [[3, 4, 5], [30, 40, 50]]]
#: Each square's pairs of values, one to three of them.
PAIRS = [[[1, 2]], [[1, 2], [3, 4]], [[1, 2], [3, 4], [5, 6]]]


def _square(i: int) -> dict:
    """The i-th of squares of about 80 m in a row near the Loop."""
    west, south = -87.634 + 0.0015 * i, 41.878
    ring = [[west, south], [west + 0.001, south], [west + 0.001, south + 0.001], [west, south + 0.001], [west, south]]
    return {"type": "Polygon", "coordinates": [ring]}


def _blocks() -> dict:
    """Four squares, valued 1 to 4."""
    features = [{"type": "Feature", "geometry": _square(i), "properties": {"block": i, "value": value}}
                for i, value in enumerate(VALUES)]
    return {"type": "FeatureCollection", "features": features}


def _plots() -> dict:
    """Three squares, each holding its readings and its pairs."""
    features = [{"type": "Feature", "geometry": _square(i),
                 "properties": {"plot": i, "readings": readings, "pairs": pairs}}
                for i, (readings, pairs) in enumerate(zip(READINGS, PAIRS))]
    return {"type": "FeatureCollection", "features": features}


#: The blocks, as an Autark data section loads them.
SOURCE = {"type": "geojson", "outputTableName": "blocks", "geojsonObject": _blocks()}

#: A pass over two attribute matrices of each plot's own values: its
#: readings, two rows of three, each weighed by its place, row after row; and
#: its pairs, as many rows of two as it has, each pair's product added up.
MATRIX_PASS = {
    "dataRef": "plots",
    "attributes": {"reading": "readings", "pair": "pairs"},
    "attributeMatrices": {"reading": {"rows": 2, "cols": 3}, "pair": {"rows": "auto", "cols": 2}},
    "wgslFunction": "\n".join([
        "var weighted = 0.0;",
        "for (var r = 0u; r < reading_rows; r++) {",
        "  for (var c = 0u; c < reading_cols; c++) {",
        "    weighted += reading[r * reading_cols + c] * f32(r * reading_cols + c + 1u);",
        "  }",
        "}",
        "var products = 0.0;",
        "for (var r = 0u; r < pair_rows; r++) {",
        "  products += pair[r * pair_cols] * pair[r * pair_cols + 1u];",
        "}",
        "var out: OutputArray;",
        "out[0] = weighted;",
        "out[1] = products;",
        "out[2] = f32(pair_rows);",
        "return out;",
    ]),
    "outputColumns": ["weighted", "products", "pairs_read"],
}


def _pass(**more) -> dict:
    """A pass that doubles each block's value into ``twice``."""
    return {"dataRef": "blocks", "attributes": {"v": "value"}, "wgslFunction": "return v * 2.0;",
            "outputColumnName": "twice", **more}


DOCUMENTS = {
    DATA: {"data": [SOURCE]},
    MAP: {
        "compute": [_pass(outputTableName="blocks_twice", layerType="polygons")],
        "map": {"layerRefs": [{"dataRef": "blocks_twice", "getFnv": "compute.twice", "getFnvType": "quantitative",
                               "colorMapInterpolator": "interpolateViridis", "isPick": True}]},
    },
    STEP: {"compute": [_pass(outputTableName="blocks_twice", layerType="buildings")]},
    DATA_STEP: {"data": [SOURCE], "compute": [_pass()]},
    MATRIX: {"data": [{"type": "geojson", "outputTableName": "plots", "geojsonObject": _plots()}],
             "compute": [MATRIX_PASS]},
}


#: The nodes whose output a save records: those whose Save toggle is on, which
#: is off by default (``CURIO_DEFAULT_SAVE_NODE_OUTPUT``).
SAVED = {STEP, DATA_STEP, MATRIX}


def _node(node_id: str, x: int, y: int) -> dict:
    return {
        "id": node_id, "type": AUTK, "x": x, "y": y, "content": json.dumps(DOCUMENTS[node_id], indent=2),
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        **({"saveOutputDataset": True} if node_id in SAVED else {}),
    }


def _edge(source: str, target: str) -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}in",
        "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in",
    }


FLOW = {"dataflow": {
    "name": "Autark compute tables",
    "task": "",
    "nodes": [_node(DATA, 80, 160), _node(MAP, 760, 40), _node(STEP, 760, 620), _node(DATA_STEP, 80, 760)],
    "edges": [_edge(DATA, MAP), _edge(DATA, STEP)],
}}

#: The plots' node alone.
MATRIX_FLOW = {"dataflow": {
    "name": "Autark attribute matrices",
    "task": "",
    "nodes": [_node(MATRIX, 80, 160)],
    "edges": [],
}}


def _enter(page, app_frontend, current_server, username: str, flow: dict = FLOW) -> tuple[str, str]:
    require_project_page()
    require_user_auth()
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=flow["dataflow"]["name"],
        username=username,
        project_name=flow["dataflow"]["name"],
        project_spec=flow,
    )
    require_owner_view(page)
    return session["token"], session["project"]["id"]


def _play(page, node_id: str) -> None:
    """Play *node_id*, which runs the nodes above it too, and wait for the run
    it started to end, then for the node to read Done."""
    watch_run_all(page)
    play_node(page, node_id)
    wait_for_run_all_to_end(page, timeout_ms=node_execution_timeout_ms(AUTK))
    wait_for_node_done(page, node_id, node_type=AUTK)


def _stored(page, current_server: str, token: str, project_id: str, node_id: str, *, timeout_s: float = 60) -> dict:
    """What *node_id* handed on, as the sandbox stores it: the output a save
    of the dataflow records for it, its Save toggle being on (``SAVED``)."""
    save_dataflow(page)
    deadline = time.monotonic() + timeout_s
    while True:
        project = api_json(f"{current_server}/api/projects/{project_id}", token)
        recorded = {o["node_id"]: o["filename"] for o in project.get("outputs") or []}
        if node_id in recorded:
            return load_artifact_as_dict(recorded[node_id])["data"]
        assert time.monotonic() < deadline, f"{node_id}'s output was never recorded: {sorted(recorded)}"
        time.sleep(0.5)


def _layers(handed: dict) -> dict:
    """The layers a node handed on, by name: one layer, or several."""
    layers = handed["data"] if handed["dataType"] == "outputs" else [handed]
    return {layer["layerName"]: layer for layer in layers}


def _values(layer: dict, column: str) -> list:
    return [feature["properties"].get(column) for feature in layer["data"]["features"]]


def test_a_map_draws_the_table_its_pass_writes(app_frontend, current_server, page):
    _enter(page, app_frontend, current_server, "autark_compute_tables_map")

    _play(page, MAP)
    frame_nodes(page, [MAP])
    assert_autark_map_drawn(page, MAP, timeout=60000)

    # The map draws the new table: every block, each naming its input row.
    state = page.evaluate("(id) => window.__curio_mapState(id)", MAP)
    assert state and "blocks_twice" in state, state
    drawn = state["blocks_twice"]
    assert (drawn["drawn"], drawn["rows"], drawn["pick"]) == (len(VALUES), len(VALUES), True), drawn
    # Each drawn block holds its value doubled by the pass.
    for position in range(len(VALUES)):
        feature = page.evaluate("([id, table, at]) => window.__curio_mapFeatureAt(id, table, at)",
                                [MAP, "blocks_twice", position])
        assert feature, f"no feature is drawn at {position}"
        assert feature["compute"]["twice"] == 2 * feature["value"], feature


def test_a_compute_step_hands_the_new_table_on_beside_its_source(app_frontend, current_server, page):
    token, project_id = _enter(page, app_frontend, current_server, "autark_compute_tables_step")

    _play(page, STEP)

    layers = _layers(_stored(page, current_server, token, project_id, STEP))
    assert sorted(layers) == ["blocks", "blocks_twice"], sorted(layers)
    source, written = layers["blocks"], layers["blocks_twice"]
    # The source as it was loaded, the new table as the pass's layerType.
    assert (source["layerType"], written["layerType"]) == ("polygons", "buildings")
    assert _values(source, "value") == VALUES
    assert _values(source, "twice") == [None] * len(VALUES)
    assert _values(written, "twice") == [2 * value for value in VALUES]


def test_data_with_compute_and_no_view_hands_on_computed_rows(app_frontend, current_server, page):
    token, project_id = _enter(page, app_frontend, current_server, "autark_compute_tables_data")

    _play(page, DATA_STEP)

    # A run on the server leaves the node to the page, which runs its compute.
    runs = api_json(f"{current_server}/api/projects/{project_id}/runs?limit=1", token)["runs"]
    assert runs, "playing the node started no run on the server"
    run = api_json(f"{current_server}/api/runs/{runs[0]['id']}", token, dataflow=project_id)
    step = {s["nodeId"]: s for s in run["steps"]}[DATA_STEP]
    assert step["role"] == "browser", step

    layers = _layers(_stored(page, current_server, token, project_id, DATA_STEP))
    assert sorted(layers) == ["blocks"], sorted(layers)
    assert _values(layers["blocks"], "twice") == [2 * value for value in VALUES]


def test_a_pass_reads_attribute_matrices_by_their_rows_and_cols(app_frontend, current_server, page):
    token, project_id = _enter(page, app_frontend, current_server, "autark_compute_tables_matrix", MATRIX_FLOW)

    _play(page, MATRIX)

    layers = _layers(_stored(page, current_server, token, project_id, MATRIX))
    assert sorted(layers) == ["plots"], sorted(layers)
    plots = layers["plots"]
    # Two rows of three readings, row after row: each weighed by its place, 1 to 6.
    weighted = [sum(value * place for place, value in enumerate([v for row in readings for v in row], start=1))
                for readings in READINGS]
    assert _values(plots, "weighted") == weighted, _values(plots, "weighted")
    # As many rows of two as each plot has pairs, and no more.
    assert _values(plots, "products") == [sum(a * b for a, b in pairs) for pairs in PAIRS], _values(plots, "products")
    assert _values(plots, "pairs_read") == [len(pairs) for pairs in PAIRS], _values(plots, "pairs_read")

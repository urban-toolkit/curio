"""A view below a Data Pool or a Simple View of several inputs: an agent selects
in the table the view shows, and reads the rows of a selection from that table.

The page counts the tables of such a view. A Data Pool gives each table of its
inputs a number, one with no rows too, and a map and a plot of an Autark node
call the tabs ``input_0``, ``input_1`` and so on by it. Below a Simple View they
count the inputs, and the second table of the first one is ``input_0_1``. A
chart that names none draws the first. So ``view.select``, and ``node.output.read`` with ``selected`` or
with values of the view's key field, find the table by that count and not by
the place of a stored input, whether a play of each node above made the inputs
or a Run All did. Below a Map Editor of such a pool, the rows are those its map
draws, with the edits its code holds, a run of it or none since.

alice's dataflow and the fake sandbox are ``test_view_select.py``'s, whose
answers the sandbox's own reads make (``sandbox/reads/networks.py`` and
``matches.py``). The page's count itself is held by the cases of
``hook/dataPoolHandOn.cases.json``, on the page and in the sandbox
(``test_execution/test_data_pool_hand_on.py``).
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents._map_networks import editor_code
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play
from utk_curio.backend.tests.test_agents.test_node_output_rows import _column, _positions, _read
from utk_curio.backend.tests.test_agents.test_view_select import (  # noqa: F401 - flow, sandbox and script are fixtures
    AUTARK,
    CHART,
    CODE,
    EDITOR,
    HEIGHTS,
    _ask,
    _held,
    _joins,
    _landed,
    _on_the_map,
    _refused,
    flow,
    sandbox,
    script,
)

POOL, VIEW = "curio.builtin/data-pool", "curio.builtin/vis-simple"
#: How high the edit of a Map Editor there makes the tallest building.
RAISED = 300.0
#: What the pool gathers: its first table has no rows, and keeps its number.
OF_A_POOL = ("none", "low", "towers")
#: What a pool gathers of a table with no rows and an output of two tables.
OF_A_PAIR = ("none", "pair")
#: What the view gathers: its first input holds two tables.
OF_A_VIEW = ("pair", "late")
#: Each view: what feeds it and what is between, its kind, the table it shows as
#: the page names it (None for a chart, which names none), and the tallest
#: building there. A chart draws nothing of an input of two tables, so the one
#: below a view alone is given two inputs of one table each.
SHOWN = {
    "a-map-below-a-pool": (OF_A_POOL, (POOL,), "map", "input_2", 105),
    "a-plot-below-a-pool": (OF_A_POOL, (POOL,), "plot", "input_2", 105),
    "a-chart-below-a-pool": (("low", "none", "towers"), (POOL,), "chart", None, 3),
    "a-map-below-a-pool-of-a-pair": (OF_A_PAIR, (POOL,), "map", "input_2", 105),
    "a-plot-below-a-pool-of-a-pair": (OF_A_PAIR, (POOL,), "plot", "input_1", 3),
    "a-chart-below-a-pool-of-a-pair": (("pair", "none"), (POOL,), "chart", None, 3),
    "a-map-below-a-view": (OF_A_VIEW, (VIEW,), "map", "input_0_1", 105),
    "a-plot-below-a-view": (OF_A_VIEW, (VIEW,), "plot", "input_0_1", 105),
    "a-chart-below-a-view-of-a-pool": (("low", "none"), (POOL, VIEW), "chart", None, 3),
    "a-chart-below-a-view": (("low", "towers"), (VIEW,), "chart", None, 3),
    "a-map-below-a-map-editor-of-a-pool": (OF_A_POOL, (POOL, EDITOR), "map", "input_2", 105),
    "its-first-layer": (("low", "none", "towers"), (POOL, EDITOR), "map", "input_0", 3),
    "a-map-below-a-map-editor-of-a-pair": (OF_A_PAIR, (POOL, EDITOR), "map", "input_2", 105),
    "a-map-below-a-map-editor-of-a-view": (OF_A_VIEW, (VIEW, EDITOR), "map", "input_0_1", 105),
}
each_view_by_each_route = pytest.mark.parametrize(
    "case, route", [(case, route) for case, (_fed, between, *_shows) in SHOWN.items()
                    for route in ("run-this-node", "run-all") if route == "run-all" or EDITOR not in between])


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app on a SQLite file (``_unit_fixtures.app_on_a_file``): the steps
    of a Run All use the database from threads of their own."""
    from utk_curio.backend.tests._unit_fixtures import app_on_a_file

    with app_on_a_file(tmp_path / "selected-rows.db") as application:
        yield application


def _outputs() -> dict:
    """What each node above the views returns, with its type: ten buildings a
    table, the third or the fifth the tallest, but for ``none``."""
    none, low, towers = _on_the_map([], []), _on_the_map(range(1, 11), [3]), _on_the_map(range(101, 111), [105])
    return {"none": (none, "geodataframe"), "low": (low, "geodataframe"), "towers": (towers, "geodataframe"),
            "pair": ((low, towers), "outputs"), "late": (_on_the_map(range(201, 211), [207]), "geodataframe")}


def _ran_all(client, flow) -> None:  # noqa: F811 - a fixture's name
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    jobs.REGISTRY.reset()
    started = client.post(f"/api/projects/{flow.pid}/runs", json={}, headers=_auth(flow.token))
    assert started.status_code == 202, started.get_data(as_text=True)
    run = jobs.REGISTRY.get_job(started.get_json()["id"])
    run.thread.join(timeout=60)
    assert not run.thread.is_alive(), "the run did not end within a minute"
    db.session.rollback()


def _shown(client, flow, case, route) -> tuple:  # noqa: F811
    """The view ``shown`` of *case* in alice's dataflow, its inputs made by
    *route*: the table it shows as the page names it, for a map, whose
    selection is kept under it, else None, and the tallest building there."""
    gathers, between, kind, table, tallest = SHOWN[case]
    outputs, above = _outputs(), gathers
    flow.sandbox["tables"] = {node_id: outputs[node_id] for node_id in gathers}
    for node_id in gathers:
        _joins(flow, node_id, CODE, node_id.title(), _content(node_id))
    for at, node_type in enumerate(between):
        code, above_it, above = "", above, f"between-{at}"
        if node_type == EDITOR:
            raised = {"op": "set", "ids": [tallest], "column": "height_m", "value": RAISED, "layer": table}
            code = f"# node {above}\n" + editor_code(raised, key="building_id")
            # Its last run was before the edit, and handed each input on in its place.
            flow.sandbox["tables"][above] = ([outputs[node_id][0] for node_id in gathers], "outputs")
        _joins(flow, above, node_type, f"Between {at}", code, fed_by=above_it)
    layers = [{"dataRef": name, "selectFields": ["building_id"]} for name in dict.fromkeys(("input_0", table))]
    document = {"map": {"map": {"layerRefs": layers}}, "plot": {"plot": layers[-1]}, "chart": HEIGHTS}[kind]
    _joins(flow, "shown", CHART if kind == "chart" else AUTARK, "Shown", json.dumps(document), fed_by=above)
    if route == "run-all":
        _ran_all(client, flow)
    else:
        for node_id in gathers:
            _play(client, flow.token, flow.pid, node_id)
    return (table if kind == "map" else None), tallest


@each_view_by_each_route
def test_a_selection_is_made_among_the_rows_the_view_shows(client, flow, script, case, route):  # noqa: F811
    layer, tallest = _shown(client, flow, case, route)

    params = {"nodeId": "shown", "top": {"column": "height_m", "n": 1}, **({"layer": layer} if layer else {})}
    card = _landed(_ask(client, flow, flow.token, script, params), script)

    entry = _held(flow, "shown")["*"]
    assert (card["source"], entry.get("layer"), entry["values"]) == ("last", layer, [tallest])


@pytest.mark.parametrize("gathers", [("none", "low"), ("none", "pair")], ids=["then-a-table", "then-a-pair"])
def test_a_chart_whose_first_table_has_no_rows_takes_no_selection_of_the_next_ones(client, flow, script, gathers):  # noqa: F811
    """A filter above the pool left its first table empty: the chart draws that
    one, and an agent's selection there finds no row, and never the next
    table's."""
    outputs = _outputs()
    flow.sandbox["tables"] = {node_id: outputs[node_id] for node_id in gathers}
    for node_id in gathers:
        _joins(flow, node_id, CODE, node_id.title(), _content(node_id))
    _joins(flow, "pool", POOL, "Pool", "", fed_by=gathers)
    _joins(flow, "shown", CHART, "Shown", json.dumps(HEIGHTS), fed_by="pool")
    for node_id in gathers:
        _play(client, flow.token, flow.pid, node_id)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "shown", "top": {"column": "height_m", "n": 1}}), script)

    assert "of Shown matches, so nothing changed" in said, said
    assert _held(flow, "shown") == {}


@each_view_by_each_route
def test_the_rows_of_a_selection_are_read_from_the_table_it_is_in(client, flow, script, case, route):  # noqa: F811
    """The selection stands in the view already, whoever's agent made it. A
    view of one table reads the rows of values of its key field there too."""
    from utk_curio.backend.app.collaboration import dataflow_docs, shared_selections

    layer, tallest = _shown(client, flow, case, route)
    spec = dataflow_docs.live(flow.key, flow.pid)
    node = next(one for one in spec["dataflow"]["nodes"] if one["id"] == "shown")
    entry = {"field": "building_id", "values": [tallest, tallest + 1], "agent": "View Analyst", **({"layer": layer} if layer else {})}
    node.setdefault("metadata", {})[shared_selections.KEY] = {shared_selections.NODE_VIEW: shared_selections.capped(entry)}
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))

    for params in ({"selected": True}, *([] if layer else [{"values": [tallest, tallest + 1]}])):
        status, text = _read(client, flow, flow.token, script, {"nodeId": "shown", **params})
        assert status == "ok", text
        # The first result on a view hands the chat the view's skills after its own words.
        found, _end = json.JSONDecoder().raw_decode(text)
        place = (tallest - 1) % 100
        assert (found["source"], found["count"], _column(found, "building_id"), _positions(found)) == (
            "last", 2, [tallest, tallest + 1], [place, place + 1]), params
        assert _column(found, "height_m") == [RAISED if EDITOR in SHOWN[case][1] else 250.0, 150.0], params

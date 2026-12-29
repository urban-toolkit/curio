"""A file a node of the dataflow already reads is a source an agent may read.

The source check (``source_grounding.py``) refused a local path the user had
not typed, so an agent asked to move a map's data section into a node of its
own, as the dashboards skill says to, was refused the very file the map reads
(the skill evaluation of 12-26). What a node reads is taken from what Curio
parses of it: Python code, and the addresses of a chart's or a map's document,
each a path that text writes whole. A file a note, JavaScript, a comment, a
description, a chart's rows or code that does not parse names is none of them,
and neither is one a widget holds, or whose name a widget or another text of the
code completes. An agent's own writes pass the same check, which judges no
widget's value, so no path enters that way, and a path that only looks like one
the dataflow reads is refused as before.

Such a file is no source where a run of the same Solve found none: the next
round that keeps its path is refused for its source, and the loader's Dataset
Finder is asked. Nor is it the source of a loader whose own is known, which
loads that one.

The path a node gives ``curio_data_path``, of a folder or a file outside Curio,
passes the same check, a widget's too: nobody gave the agent the path it makes
up. The folder that a node's own widget holds stays the node's when an agent
changes its code.
"""
from __future__ import annotations

import json
import textwrap
import traceback

import pytest

from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents import test_source_grounding_routes as grounding_routes
from utk_curio.backend.tests.test_agents import test_verified_rounds as verified_rounds
from utk_curio.backend.tests.test_agents.test_agent_changes import _by_id, _saved
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _project, _seed_builtin

NB = "agent.curio.node-builder@1"
CA = "curio.builtin/python-computation"
JS = "curio.builtin/js-computation"
DL = "curio.builtin/data-loading"
AUTARK = "curio.builtin/autk-grammar"
VEGA = "curio.builtin/vis-vega"
NOTE = "curio.builtin/note"

#: The file the map reads, in its document, the one the code of a node reads,
#: and the one a node's widget names for its code.
LOOP = "docs/examples/data/chicago_loop.osm.pbf"
TREES = "data/street_trees.csv"
SAPLINGS = "data/saplings.csv"
READS_THE_FILE = f'import pandas as pd\nreturn pd.read_csv("{TREES}")'
#: The map's data section.
DATA = [{"type": "osm", "pbfFileUrl": LOOP, "queryArea": {"geocodeArea": "Chicago", "areas": ["Loop"]},
         "outputTableName": "table_osm", "autoLoadLayers": {"layers": ["buildings"]}}]
MAP = {"data": DATA, "map": {"layerRefs": [{"dataRef": "table_osm_buildings"}]}}


def _node(node_id: str, node_type: str, content: str, goal: str, *widgets) -> dict:
    return {"id": node_id, "type": node_type, "content": content, "goal": goal, "x": 0, "y": 0,
            "metadata": {"widgets": list(widgets)}}


@pytest.fixture()
def loop(client, user_and_token, tmp_curio):
    """A dataflow whose map and two Python nodes each read a file."""
    user, token = user_and_token
    project = _project(client, user, token, [
        _node("map", AUTARK, json.dumps(MAP, indent=2), "draw the Loop's buildings"),
        _node("trees", CA, READS_THE_FILE, "read the street trees"),
        _node("saplings", CA, "import pandas as pd\nreturn pd.read_csv([!! file !!])", "read the saplings",
              {"name": "file", "type": "text", "default": "", "value": SAPLINGS}),
        _node("count", CA, "return input_0", "count the rows"),
        _node("roofs", DL, "", "load the rows the count reads"),
    ])
    grounding_routes._install(client, token, project, NB)
    return token, project


def _asked(client, loop, monkeypatch, replies, target=None) -> tuple[dict, list]:
    """The Node Builder's turn, which types no path, and its model's calls."""
    token, project = loop
    att = grounding_routes._attach(client, token, project, NB,
                                   target={"kind": "node", "targetId": target} if target else None)
    calls = grounding_routes._script(monkeypatch, replies)
    return grounding_routes._run(client, token, project, att, "do it"), calls


def _write_tail(content: str, node: str = "count") -> str:
    return "```curio.v1\n" + json.dumps({"toolRequest": {
        "tool": "node.content.write", "params": {"nodeId": node, "content": content}}}) + "\n```"


def test_a_maps_data_section_moves_into_a_node_of_its_own(client, loop, monkeypatch):
    content = json.dumps({"data": DATA}, indent=2)

    body, calls = _asked(client, loop, monkeypatch, [
        grounding_routes._create_tail(content, node_type=AUTARK, title="Loop buildings data"), "Added it."])

    [card] = grounding_routes._changes(body) or [calls[-1][-1]["content"]]
    assert isinstance(card, dict), card
    assert card["source"]["refs"] == [{"kind": "dataflow-path", "value": LOOP}], card["source"]
    token, project = loop
    [added] = [node for node in _saved(client, token, project)["nodes"] if node.get("title") == "Loop buildings data"]
    assert json.loads(added["content"]) == {"data": DATA}


@pytest.mark.parametrize("path", [LOOP, TREES, f"./{TREES}"], ids=["a-maps", "python-s", "dotted"])
def test_a_nodes_code_may_read_a_file_another_node_reads(client, loop, monkeypatch, path):
    code = f'with open("{path}", "rb") as file:\n    return len(file.read())'

    body, calls = _asked(client, loop, monkeypatch, [_write_tail(code), "Changed it."])

    assert [change["tool"] for change in grounding_routes._changes(body)] == ["node.content.write"], (
        calls[-1][-1]["content"])
    token, project = loop
    assert _by_id(_saved(client, token, project))["count"]["content"] == code


@pytest.mark.parametrize("path", [
    "docs/examples/data/chicago_loop.pbf", "chicago_loop.osm.pbf", f"/{LOOP}", "data/street_trees.geojson",
    "data/Street_Trees.csv",
])
def test_a_path_that_only_looks_like_one_of_them_is_refused(client, loop, monkeypatch, path):
    body, calls = _asked(client, loop, monkeypatch, [
        _write_tail(f'import pandas as pd\nreturn pd.read_csv("{path}")'), "I could not."])

    assert grounding_routes._changes(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], "node.content.write")
    assert f"{path!r} (line 2): a local file Curio cannot see" in refused, refused
    assert "no node of the dataflow reads it" in refused, refused


#: A file a node names and Curio does not see it read, and the nodes that name it so.
STOPS = "data/transit/stops.json"
#: The widget that holds it, as an agent leaves one for a person to set.
FILE = {"name": "file", "type": "text", "default": STOPS}
#: Code and a chart that read the file that widget holds.
READS_A_WIDGETS = "import pandas as pd\nreturn pd.read_json([!! file !!])"
DRAWS_A_WIDGETS = json.dumps({"$schema": "https://vega.github.io/schema/vega-lite/v6.json", "mark": "bar",
                              "data": {"url": "[!! file !!]"}, "encoding": {"x": {"field": "line", "type": "nominal"}}})
NAME_IT = {
    "a-widgets-default": _node("names", CA, READS_A_WIDGETS, "read the stops", FILE),
    "a-widgets-value": _node("names", CA, READS_A_WIDGETS, "read the stops", {**FILE, "default": "", "value": STOPS}),
    "a-widget-in-a-text": _node("names", CA, READS_A_WIDGETS.replace("[!! file !!]", '"[!! file !!]"'), "read the stops", FILE),
    "a-charts-widget": _node("names", VEGA, DRAWS_A_WIDGETS, "draw the stops", FILE),
    "a-charts-widget-as-its-url": _node("names", VEGA, DRAWS_A_WIDGETS.replace('"[!! file !!]"', "[!! file !!]"),
                                        "draw the stops", FILE),
    "a-maps-widget": _node("names", AUTARK, json.dumps({"data": [
        {"type": "json", "jsonFileUrl": "[!! file !!]", "outputTableName": "stops"}]}), "load the stops", FILE),
    "a-note": _node("names", NOTE, f'The stops were once read from "{STOPS}".', "remember the stops"),
    "javascript": _node("names", JS, f'return JSON.parse(require("fs").readFileSync("{STOPS}", "utf8"));',
                        "read the stops"),
    "a-comment-beside-a-chip": _node(
        "names", CA, f'# once pd.read_json("{STOPS}")\nreturn input_0 * [!! factor !!]', "scale the stops",
        {"name": "factor", "type": "number", "default": 2}),
    "code-that-does-not-parse": _node("names", CA, f'import pandas as pd\nreturn pd.read_json("{STOPS}"',
                                      "read the stops"),
    "a-charts-description": _node("names", VEGA, json.dumps({"description": STOPS, "mark": "bar"}), "draw the stops"),
    "a-charts-rows": _node("names", VEGA, json.dumps({
        "data": {"values": [{"line": "Red", "url": STOPS}]}, "mark": "bar"}), "draw the stops"),
    "a-charts-named-rows": _node("names", VEGA, json.dumps({
        "datasets": {"lines": [{"line": "Red", "stopsUrl": STOPS}]}, "data": {"name": "lines"}, "mark": "bar",
    }), "draw the stops"),
    "a-charts-notes": _node("names", VEGA, json.dumps({"usermeta": {"sourceUrl": STOPS}, "mark": "bar"}), "draw the stops"),
}


@pytest.mark.parametrize("named_in", list(NAME_IT))
def test_a_file_that_is_only_named_is_no_source(client, user_and_token, tmp_curio, monkeypatch, named_in):
    user, token = user_and_token
    project = _project(client, user, token, [NAME_IT[named_in], _node("count", CA, "return input_0", "count the rows")])
    grounding_routes._install(client, token, project, NB)

    body, calls = _asked(client, (token, project), monkeypatch, [
        _write_tail(f'import pandas as pd\nreturn pd.read_json("{STOPS}")'), "I could not."])

    assert grounding_routes._changes(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], "node.content.write")
    assert f"{STOPS!r} (line 2): a local file Curio cannot see" in refused, refused


@pytest.mark.parametrize("node_type, content", [(CA, READS_A_WIDGETS), (VEGA, DRAWS_A_WIDGETS)], ids=["in-code", "in-a-chart"])
def test_an_agent_makes_no_source_of_a_file_it_puts_in_a_widget(client, loop, monkeypatch, node_type, content):
    """One turn adds a node whose widget holds the file, which the check does
    not judge, then writes a loader that reads it."""
    body, calls = _asked(client, loop, monkeypatch, [
        grounding_routes._create_tail(content, node_type=node_type, title="Stops", widgets=[FILE]),
        _write_tail(f'import pandas as pd\nreturn pd.read_json("{STOPS}")', "roofs"), "I could not."])

    assert [change["tool"] for change in grounding_routes._changes(body)] == ["node.create"], calls[-1][-1]["content"]
    [refused] = grounding_routes._tool_results(calls[-1], "node.content.write")
    assert f"{STOPS!r} (line 2): a local file Curio cannot see" in refused, refused


#: Texts that a widget or another text of the code completes into a file's name.
BY_YEAR = "data/trees_[!! year !!].csv"
BY_CITY = "data/[!! city !!]/trees.json"
IN_PARTS = 'import pandas as pd\nreturn pd.read_csv("data/" + input_0 + ".csv")'
#: A node that holds each, and an agent's code that completes the same text otherwise, with its widget and what is refused.
COMPLETED = {
    "a-widget": (
        _node("holds", CA, f'import pandas as pd\ntrees = pd.read_csv("{BY_YEAR}").head([!! rows !!])\n'
                           'print(f"at most {[!! rows !!]} trees")\nreturn trees', "show the trees",
              {"name": "year", "type": "number", "default": 2020}, {"name": "rows", "type": "number", "default": 100}),
        f'import pandas as pd\nreturn pd.read_csv("{BY_YEAR}")', [{"name": "year", "type": "number", "default": 1850}], BY_YEAR),
    "a-charts-widget": (
        _node("holds", VEGA, DRAWS_A_WIDGETS.replace("[!! file !!]", BY_CITY), "draw the trees",
              {"name": "city", "type": "text", "default": "chicago"}),
        f'import pandas as pd\nreturn pd.read_json("{BY_CITY}")', [{"name": "city", "type": "text", "default": "nowhere"}], BY_CITY),
    "another-text": (
        _node("holds", CA, IN_PARTS, "read the trees"),
        'import pandas as pd\nreturn pd.read_csv("bras_ibge_data" + ".csv")', [], ".csv"),
    "a-whole-path-in-parts": (
        _node("holds", CA, READS_THE_FILE, "read the trees"),
        f'import pandas as pd\nreturn pd.read_csv("made_up/" + "{TREES}")', [], TREES),
}


@pytest.fixture()
def completed(client, user_and_token, tmp_curio):
    """Makes a dataflow of one node of :data:`COMPLETED`, by its name there, and one that reads no file."""
    user, token = user_and_token

    def make(name: str) -> tuple:
        project = _project(client, user, token, [COMPLETED[name][0], _node("count", CA, "return input_0", "count the rows")])
        grounding_routes._install(client, token, project, NB)
        return token, project

    return make


@pytest.mark.parametrize("name", list(COMPLETED))
def test_a_file_name_that_something_completes_is_no_source(client, completed, monkeypatch, name):
    """The same text names another file where another widget or text completes
    it, so what one node reads by it grounds no other's code."""
    _holds, code, widgets, literal = COMPLETED[name]

    body, calls = _asked(client, completed(name), monkeypatch, [
        grounding_routes._create_tail(code, node_type=CA, title="Trees", widgets=widgets), "I could not."])

    assert grounding_routes._changes(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], "node.create")
    assert f"{literal!r} (line 2): a local file Curio cannot see" in refused, refused


@pytest.mark.parametrize("name, path", [("a-widget", "data/trees_2020.csv"), ("a-charts-widget", "data/chicago/trees.json")])
def test_the_name_a_widgets_value_makes_of_it_is_no_source(client, completed, monkeypatch, name, path):
    body, calls = _asked(client, completed(name), monkeypatch, [
        _write_tail(f'import pandas as pd\nreturn pd.read_csv("{path}")'), "I could not."])

    assert grounding_routes._changes(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], "node.content.write")
    assert f"{path!r} (line 2): a local file Curio cannot see" in refused, refused


@pytest.mark.parametrize("node_type", [CA, f"{CA}@1", "PYTHON_COMPUTATION"])
def test_a_node_is_read_by_its_template_however_its_type_is_spelled(app, tmp_curio, node_type):
    from utk_curio.backend.app.agents.application.turns import grounding
    from utk_curio.backend.app.projects import storage

    key, project = verified_rounds.KEY, verified_rounds.PID
    _seed_builtin(key)
    storage.write_spec(key, project, {"dataflow": {"edges": [], "nodes": [
        _node("trees", node_type, READS_THE_FILE, "read the street trees")]}})

    with app.test_request_context():
        assert grounding._dataflow_paths(key, project)() == {TREES}


def test_a_content_run_is_handed_the_files_the_dataflow_reads_and_may_read_one(client, loop, monkeypatch):
    code = f'import pandas as pd\nreturn pd.read_csv("{TREES}")'

    body, calls = _asked(client, loop, monkeypatch, [
        grounding_routes._delegate_tail("node.content.generate", {"nodeId": "roofs", "intent": "load the street trees"}),
        code, "Done.",
    ])

    token, project = loop
    assert _by_id(_saved(client, token, project))["roofs"]["content"] == code, calls[-1][-1]["content"]
    frame = calls[1][-1]["content"]
    handed, _end = json.JSONDecoder().raw_decode(frame[frame.index("\n{") + 1:])
    assert handed["sourceGrounding"]["dataflowPaths"] == sorted([LOOP, TREES])
    assert handed["sourceGrounding"]["userPaths"] == []


def test_a_content_run_may_not_read_a_file_a_widget_holds(client, loop, monkeypatch):
    _body, calls = _asked(client, loop, monkeypatch, [
        grounding_routes._delegate_tail("node.content.generate", {"nodeId": "roofs", "intent": "load the saplings"}),
        f'import pandas as pd\nreturn pd.read_csv("{SAPLINGS}")', "I could not."])

    token, project = loop
    assert _by_id(_saved(client, token, project))["roofs"]["content"] == ""
    assert f"{SAPLINGS!r} (line 2): a local file Curio cannot see" in calls[-1][-1]["content"], calls[-1][-1]["content"]


@pytest.mark.parametrize("where", ["its source file sources/note_kind.py", "nodes[0].content"], ids=["its-source", "its-node"])
def test_a_template_drafted_for_a_package_reads_no_file_of_this_dataflow(client, loop, monkeypatch, where):
    """Other dataflows use the package too, so what a node of this one reads
    grounds none of its code."""
    drafts = routes_proposals.TestPackageBuilderTools()
    draft = drafts._draft_params()
    if where.startswith("its source file"):
        draft["manifest"]["templates"][0]["source"] = "sources/note_kind.py"
        draft["files"]["sources/note_kind.py"] = {"text": READS_THE_FILE}
    else:
        draft["nodes"][0]["content"] = READS_THE_FILE

    body, calls = _asked(client, loop, monkeypatch, [drafts._draft_tail(draft), "I could not."])

    assert grounding_routes._proposals(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], "package.draft.apply")
    assert f"'note-kind', {where}" in refused, refused
    assert (f"{TREES!r} (line 2): a local file Curio cannot see; the user gave no such path and no Data Catalog dataset "
            "resolves to it") in refused, refused


class _TreeCounts(grounding_routes.TestSolveSourceGrounding):
    """A plan of a Python node for each of *by*, which its Solve writes."""

    def __init__(self, *by: str):
        self.by = by

    def _plan_tail(self):
        plan = {"goal": "count the street trees", "edges": [], "nodes": [
            {"ref": by, "nodeType": CA, "title": f"Trees by {by}", "intent": f"count the street trees by {by}"}
            for by in self.by]}
        return "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"


def test_a_planned_nodes_solve_may_read_a_file_the_dataflow_reads(client, user_and_token, loop, monkeypatch):
    user, _token = user_and_token
    token, project = loop
    code = f'import pandas as pd\nreturn pd.read_csv("{TREES}").groupby("species").size()'
    monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", lambda endpoint, payload: {
        "stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}})

    plan = _TreeCounts("species")
    att, landed, _calls = plan._applied_plan(client, user, token, project, monkeypatch, lambda frame: code)
    solved = plan._solve(client, token, project, att)

    [count] = landed["appliedGraph"]["nodes"]
    assert solved["results"][count["id"]]["verdict"] == "pass", solved["results"]
    assert _by_id(_saved(client, token, project))[count["id"]]["content"] == code


def test_the_file_a_loaders_own_code_reads_does_not_ground_the_loader(tmp_curio):
    """A loader that waits for a source is not given one by the code it holds:
    only what the user gave it is (``grounding._node_own_source``)."""
    from utk_curio.backend.app.agents.application import source_grounding
    from utk_curio.backend.app.agents.application.turns import grounding

    ctx = source_grounding.GroundingContext(is_data_loading=True, code_engine="python")
    ctx.dataflow_paths = lambda: frozenset({TREES})
    loader = {"id": "roofs", "type": DL, "content": f'import pandas as pd\nreturn pd.read_csv("{TREES}")'}
    assert grounding._node_own_source(loader, ctx) is None
    ctx.user_paths = {TREES}
    assert grounding._node_own_source(loader, ctx) is not None


# -- a folder outside Curio, which a node names by its path -------------------

#: The folder a model writes its runs in, and code that lists it, from its text and from a widget.
RUNS = "/data/model/runs"
LISTS_RUNS = f'import os\nreturn os.listdir(curio_data_path("{RUNS}"))'
LISTS_A_WIDGETS = "import os\nreturn os.listdir(curio_data_path([!! folder !!]))"
FOLDER = {"name": "folder", "type": "text", "default": RUNS}


@pytest.mark.parametrize("tail, tool", [
    (_write_tail(LISTS_RUNS), "node.content.write"),
    (grounding_routes._create_tail(LISTS_A_WIDGETS, node_type=CA, title="Runs", widgets=[FOLDER]), "node.create"),
], ids=["in-its-code", "in-a-widget"])
def test_an_agent_names_no_folder_that_nobody_gave_it(client, loop, monkeypatch, tail, tool):
    body, calls = _asked(client, loop, monkeypatch, [tail, "I could not."])

    assert grounding_routes._changes(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], tool)
    assert f"{RUNS!r} (line 2): a local file Curio cannot see" in refused, refused


def test_an_agent_may_name_the_folder_the_user_typed(client, loop, monkeypatch):
    token, project = loop
    att = grounding_routes._attach(client, token, project, NB)
    calls = grounding_routes._script(monkeypatch, [_write_tail(LISTS_RUNS), "Changed it."])

    body = grounding_routes._run(client, token, project, att, f"Count the files in {RUNS}, please.")

    assert [change["tool"] for change in grounding_routes._changes(body)] == ["node.content.write"], (
        calls[-1][-1]["content"])
    assert _by_id(_saved(client, token, project))["count"]["content"] == LISTS_RUNS


@pytest.mark.parametrize("names_it, written", [
    (_node("runs", CA, LISTS_RUNS, "list the runs"), "count"),
    (_node("runs", CA, LISTS_A_WIDGETS, "list the runs", FOLDER), "runs"),
], ids=["another-nodes-code", "its-own-widget"])
def test_an_agent_may_name_a_folder_that_the_dataflow_names(
    client, user_and_token, tmp_curio, monkeypatch, names_it, written,
):
    user, token = user_and_token
    project = _project(client, user, token, [names_it, _node("count", CA, "return input_0", "count the rows")])
    grounding_routes._install(client, token, project, NB)
    code = f"{names_it['content']}[:3]"

    body, calls = _asked(client, (token, project), monkeypatch, [_write_tail(code, written), "Changed it."])

    assert [change["tool"] for change in grounding_routes._changes(body)] == ["node.content.write"], (
        calls[-1][-1]["content"])
    assert _by_id(_saved(client, token, project))[written]["content"] == code


# -- a file that is not there -------------------------------------------------

#: Code that reads a file, by what opens it, and that file, which is not there.
READERS = {
    "open": ("data/gone.csv", 'with open("data/gone.csv") as file:\n    return file.read()'),
    "pandas": ("data/gone.csv", 'import pandas as pd\nreturn pd.read_csv("data/gone.csv")'),
    "geopandas": ("data/gone.geojson", 'import geopandas as gpd\nreturn gpd.read_file("data/gone.geojson")'),
    "rasterio": ("data/gone.tif", 'import rasterio\nreturn rasterio.open("data/gone.tif").read(1)'),
    "duckdb": ("data/gone.parquet", 'import duckdb\nreturn duckdb.read_parquet("data/gone.parquet").df()'),
}


def _run_here(_endpoint, payload) -> dict:
    """The sandbox's answer to a run of the payload's code, run in this process."""
    names: dict = {}
    try:
        exec("def node():\n" + textwrap.indent(payload["code"], "    "), names)
        names["node"]()
    except Exception:  # noqa: BLE001 - what the run says of its failure
        return {"stdout": [], "stderr": traceback.format_exc(), "output": {"path": "", "dataType": "str"}}
    return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}


def _solve(app, goal: str, code: str) -> tuple[dict, list, list]:
    """A Solve's rounds on a loader whose builder writes *code* each time,
    beside a node whose code is the same: what they came to, the files each
    call of the builder was handed, and when the loader's Dataset Finder was
    asked: before its rounds (None), and after them ("post")."""
    from utk_curio.backend.app.agents.application.solve import rounds
    from utk_curio.backend.app.projects import storage

    key, project = verified_rounds.KEY, verified_rounds.PID
    loader = _node("roofs", DL, "", goal)
    spec = {"dataflow": {"nodes": [_node("reads", CA, code, "read the file"), loader], "edges": [], "name": "wf",
                         "task": "map the roofs"}}
    _seed_builtin(key)
    storage.write_spec(key, project, spec)
    handed, asked = [], []

    def builder(inputs, refused=None):
        handed.append(inputs["sourceGrounding"]["dataflowPaths"])
        return "ok", code, {"executionId": f"child-{len(handed)}"}

    def finder(node, ctx, *, stage=None, ask=True, rounds_failed=None):
        asked.append(stage)
        return {"state": "awaiting", "detail": "its Dataset Finder found 2", "wait": "pick"} if stage == "post" else {}

    with app.test_request_context():
        _events, outcome = verified_rounds._drive(rounds._verified_content_rounds(
            key, project, spec=spec, node=loader, resolution=verified_rounds._Resolution(), config=None,
            parent_execution_id="exec-1", parent_coord="agent.curio.dataflow-builder@1", attachment_id="att-1",
            exec_fn=_run_here, grounding_loop_ctx={"granted": [], "manifest": None}, delegate_runner=builder,
            resolve_source=finder,
        ))
    return outcome, handed, asked


def _kinds(outcome: dict) -> list:
    return [attempt["kind"] for attempt in outcome["attempts"]]


@pytest.mark.parametrize("library", list(READERS))
def test_a_loader_whose_file_is_not_there_goes_to_its_dataset_finder(app, tmp_curio, library):
    path, code = READERS[library]

    outcome, handed, asked = _solve(app, "load the roofs", code)

    assert _kinds(outcome) == ["execution-error", "ungrounded-source", "ungrounded-source"], outcome["roundsTrace"]
    assert "a run of this code found no file there" in outcome["attempts"][1]["detail"]
    assert handed == [[path], [], []]
    assert (outcome["verdict"], asked) == ("awaiting-source", [None, "post"])


def test_a_loader_that_puts_its_files_name_together_goes_there_too(app, tmp_curio):
    """Its own code, on the canvas already, says no whole path, so no round runs on a guess."""
    outcome, handed, asked = _solve(app, "load the roofs", 'import pandas as pd\nreturn pd.read_csv("data/gone" + ".csv")')

    assert _kinds(outcome) == ["ungrounded-source"] * 3, outcome["roundsTrace"]
    assert handed == [[], [], []]
    assert (outcome["verdict"], asked) == ("awaiting-source", [None, "post"])


def test_a_last_round_that_finds_no_file_asks_the_finder_too(app, tmp_curio, monkeypatch):
    monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "1")

    outcome, _handed, asked = _solve(app, "load the roofs", READERS["pandas"][1])

    assert _kinds(outcome) == ["execution-error"]
    assert (outcome["verdict"], asked) == ("awaiting-source", [None, "post"]), outcome["evidence"]


def test_a_solve_runs_code_on_a_file_that_is_not_there_once(client, user_and_token, loop, monkeypatch):
    """Once a run of the first node finds no file, no other node of the Solve
    and no later pass of it runs code on that path."""
    from utk_curio.backend.app.agents.application.solve import budgets

    user, _token = user_and_token
    token, project = loop
    code = f'import pandas as pd\nreturn pd.read_csv("{TREES}").groupby("species").size()'
    ran = []

    def gone(_endpoint, payload) -> dict:
        ran.append(payload["code"])
        return {"stdout": [], "stderr": f"FileNotFoundError: [Errno 2] No such file or directory: '{TREES}'",
                "output": {"path": "", "dataType": "str"}}

    monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", gone)
    # One node at a time: the second starts once the first is over.
    monkeypatch.setattr(budgets, "SOLVE_MAX_WORKERS", 1)
    plan = _TreeCounts("species", "ward")
    att, landed, _calls = plan._applied_plan(client, user, token, project, monkeypatch, lambda frame: code)

    solved = plan._solve(client, token, project, att)

    results = [solved["results"][node["id"]] for node in landed["appliedGraph"]["nodes"]]
    assert [result["status"] for result in results] == ["failed", "failed"], results
    assert len(ran) == 1, ran


def test_a_run_that_fails_otherwise_leaves_the_file_a_source(app, tmp_curio):
    file = tmp_curio / "trees.csv"
    file.write_text("height\n3\n", encoding="utf-8")

    outcome, handed, asked = _solve(
        app, "load the roofs", f'import pandas as pd\nreturn pd.read_csv("{file.as_posix()}")["width"]')

    assert _kinds(outcome)[0] == "execution-error" and "ungrounded-source" not in _kinds(outcome)
    assert all(paths == [file.as_posix()] for paths in handed) and asked == [None]


def test_a_path_the_user_typed_stays_theirs_to_load(app, tmp_curio):
    path, code = READERS["pandas"]

    outcome, _handed, asked = _solve(app, f"load the roofs of {path}", code)

    assert _kinds(outcome)[0] == "execution-error" and "ungrounded-source" not in _kinds(outcome)
    assert asked == [None]


# -- a loader whose source is known -------------------------------------------

ASKED = "data.test.street-trees"
LOADS_IT = f'trees = curio_load_data("{ASKED}")\n'


def _judged(code: str, **known):
    """What the check says of *code* for a loader of a dataflow that reads
    :data:`TREES`, and the files its builder is handed."""
    from utk_curio.backend.app.agents.application import source_grounding

    ctx = source_grounding.GroundingContext(
        is_data_loading=True, code_engine="python", dataflow_paths=lambda: frozenset({TREES}),
        catalog_ids={ASKED: source_grounding.CatalogRef(ASKED, "Street trees", "csv", "")}, **known)
    verdict = source_grounding.check_grounding(code, "python", ctx)
    return verdict, None if verdict.ok else source_grounding.failure_kind(verdict), ctx


def test_a_loader_asked_for_a_dataset_does_not_load_a_file_in_its_place():
    verdict, kind, _ctx = _judged(READS_THE_FILE, requested_dataset_ids={ASKED})
    assert (verdict.ok, kind) == (False, "ungrounded-source")
    assert f"{TREES!r} (line 2): a file the dataflow's nodes read, but the user asked for {ASKED!r}" in verdict.violations[0]

    # Beside the dataset it was asked for, the file is a source.
    assert _judged(LOADS_IT + READS_THE_FILE, requested_dataset_ids={ASKED})[0].ok


@pytest.mark.parametrize("code", [READS_THE_FILE, LOADS_IT + READS_THE_FILE], ids=["alone", "beside-its-source"])
def test_a_loader_whose_source_is_known_loads_no_other_nodes_file(code):
    from utk_curio.backend.app.agents.application.turns import grounding

    verdict, kind, ctx = _judged(code, tied=lambda catalog: catalog.dataset_id == ASKED)

    assert (verdict.ok, kind) == (False, "ungrounded-source")
    assert "a file the dataflow's nodes read, which nobody gave this loader as its source" in verdict.violations[0]
    assert grounding._source_grounding_inputs(ctx)["dataflowPaths"] == []


@pytest.mark.parametrize("known", [{"requested_dataset_ids": {ASKED}}, {"tied": lambda _catalog: False}],
                         ids=["asked-for-a-dataset", "source-known"])
def test_a_path_the_user_typed_is_theirs_to_load_there_too(known):
    assert _judged(READS_THE_FILE, user_paths={TREES}, **known)[0].ok

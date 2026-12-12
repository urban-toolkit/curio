"""Solve declares the widgets its code reads, and a plan's result names its new nodes' widgets.

The dev check of 12-10 on Crown Heights: asked for an alternative whose tower
height is a widget, Qwen copied "With the proposed building" and planned a
step, "Set the tower's height", whose intent named a Tower height (m) widget
that the plan never declared. The plan's result said nothing of widgets, and
the Builder told the user the widget was there. The row's Solve then wrote
code reading ``[!! tower_height_m !!]``; the run refused it, naming no such
widget and asking the user to add it in the Widgets tab, and the next round
hard-coded 56.4.

Now a content reply may be one JSON object, ``content`` and ``widgets``: the
code, and the widgets it reads that the node does not hold, declared as a plan
declares them. They are judged before the run as a created node's are, the
run reads them, and they land with the code in one write, which a change to
the code meanwhile refuses whole, even where the writer kept the code it read,
and so does a widget of a declared name someone gave the node meanwhile, which
stays theirs; a write to a node someone removed meanwhile is refused too, and
the agent told so. A write to the file alone, for a dataflow the doc's layout
has no place for, refuses a tied node as the doc does. A reply's empty list
declares none, and reads no template.
A chart's spec declares none: its check reads only the widgets its node holds.
The change's Undo takes both back, and is refused while someone changed the
code or one of those widgets. A round whose
code reads a widget neither held nor declared is refused before the run, and
told to declare it. Every writer of a Solve's code does so: a plan's row
(validate-node), Solve this node, into an empty node and over code, and the
plan's Solve. A plan's result names each new node's widgets, or says none
holds one.

Each test imports what main lacks inside itself, so a before-run fails test by
test.
"""
from __future__ import annotations

import copy
import json

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support.plan_answers import PLAN_RESULT
from utk_curio.backend.tests.test_agents.test_agent_changes import (
    _ask,
    _by_id,
    _person_writes,
    _plan_tail,
    _saved,
    _tail,
    _undo,
)
from utk_curio.backend.tests.test_agents.test_scenario_duplicate import (
    CROWN_HEIGHTS,
    DAYS_PLOT,
    EDITOR,
    MAP,
    MOVED,
    NB,
    PER_DAY,
    PER_STEP,
    PREPARE,
    STEPS_PLOT,
    _answered,
    _edge_id,
    _example,
    _live,
)
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _attach, _tool_results

CA = "curio.builtin/python-computation"
MAP_EDITOR = "curio.builtin/edit-features"
VEGA = "curio.builtin/vis-vega"

#: The owner's request of turn 2, and what Qwen planned for it.
REQUEST = "Add an alternative where the proposed tower's height is a widget, and compare its shade on both plots"
TITLE = "Set the tower's height"
INTENT = ("Raise or lower the proposed tower, both its parts, to the Tower height (m) widget, and hand the "
          "buildings on to the scenario's GPU steps and map.")
EXPECTS = ("The edited buildings from the scenario's tower editor; out: the same frame with the proposed "
           "parts' height set to the widget.")
GOAL = ("Give the Shorter proposal scenario a height step with a widget between its tower editor and its "
        "consumers, and add its per-day and per-step lines to the two shared plots.")

#: The widget the step's code reads, declared as a plan declares one.
TOWER_HEIGHT = {"name": "tower_height_m", "type": "number", "label": "Tower height (m)", "default": 56.4,
                "options": {"min": 10, "max": 200, "units": "m"}}

#: A widget of that name the person gives the step in its Widgets tab, their own.
THEIRS = {"name": "tower_height_m", "type": "number", "label": "Height", "default": 30, "value": 45}

#: Qwen's code of the row's first round, which reads that widget.
QWEN_CODE = '''import pandas as pd
import geopandas as gpd
from shapely.geometry import Polygon

# The existing buildings around 1550 Bedford Avenue, with their roof heights in metres.
buildings = [!! input_0 !!].copy()

# The proposed tower's roof height, in metres, as set in the Tower height (m) widget.
tower_height = [!! tower_height_m !!]

# The two parts of the proposed tower on the vacant site, as drawn by the Map Editor (EPSG:4326).
base = Polygon([
    (-73.9560346, 40.6694543), (-73.9557217, 40.6693888), (-73.9555914, 40.6697498),
    (-73.9559044, 40.6698147), (-73.9558949, 40.6698412), (-73.9555471, 40.669769),
    (-73.9557013, 40.6693418), (-73.9560489, 40.6694146), (-73.9560346, 40.6694543),
])
upper = Polygon([
    (-73.9555914, 40.6697498), (-73.9557217, 40.6693888), (-73.9560346, 40.6694543),
    (-73.9559946, 40.6695649), (-73.9559044, 40.6698147), (-73.9555914, 40.6697498),
])
PROPOSED_IDS = [900000001, 900000002]

if "building_id" in buildings.columns and buildings["building_id"].isin(PROPOSED_IDS).any():
    # The proposed tower is already in the frame: raise or lower both of its parts to the tower height.
    mask = buildings["building_id"].isin(PROPOSED_IDS)
    buildings.loc[mask, "height"] = tower_height
    combined = buildings
else:
    # The frame holds the existing buildings only: add the tower's two parts, both at the tower height.
    tower = gpd.GeoDataFrame(
        {
            "building_id": PROPOSED_IDS,
            "height": [tower_height, tower_height],
            "status": ["Proposed: 1550 Bedford Ave", "Proposed: 1550 Bedford Ave"],
        },
        geometry=[base, upper],
        crs="EPSG:4326",
    )
    # Draw the tower in the existing buildings' coordinate system before combining.
    if hasattr(buildings, "crs") and buildings.crs is not None and tower.crs != buildings.crs:
        tower = tower.to_crs(buildings.crs)
    combined = pd.concat([buildings, tower], ignore_index=True)
    if "geometry" in combined.columns:
        combined = gpd.GeoDataFrame(combined, geometry="geometry")

combined.metadata = {"name": "Buildings, proposed tower at Tower height (m)"}
return combined'''

#: The line of Qwen's code that reads the widget, as the run writes it with
#: the widget's value.
READS_IT = "tower_height = 56.4"


def _declaring(code: str, *widgets: dict) -> str:
    """A content reply that declares *widgets* beside *code*."""
    return json.dumps({"content": code, "widgets": list(widgets)})


def _qwens_plan(start: dict, read: dict, user, project, *, plots: bool = True, **tower) -> callable:
    """Qwen's second plan, as its corrected call landed on dev: the height
    step in the copy's box, between the copied tower editor and its two
    consumers, the copy's lines on both plots, and the editor's two moved
    connections removed. *plots* false draws no line on the plots, as
    Qwen's plans of the 12-11 check did. *tower*, given, is set over the
    step."""
    def the_plan(calls) -> str:
        read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
        read["flow"] = _live(user, project)
        node, edge = read["nodes"], read["edges"]
        step = {"ref": "tower", "nodeType": CA, "title": TITLE, "intent": INTENT, "expects": EXPECTS, **tower}
        lines = [{"from": node[PER_STEP], "to": STEPS_PLOT}, {"from": node[PER_DAY], "to": DAYS_PLOT}]
        return "Here is the plan.\n" + _plan_tail({
            "goal": GOAL,
            "nodes": [step],
            "edges": [
                {"from": node[EDITOR], "to": "tower"},
                {"from": "tower", "to": node[PREPARE], "toHandle": "in"},
                {"from": "tower", "to": node[MAP], "toHandle": "in_2"},
                *(lines if plots else []),
            ],
            "removeEdges": [edge[_edge_id(start, EDITOR, target, circle)] for target, circle in MOVED],
            "scenarios": [{"scenario": read["scenario"], "nodes": ["tower"]}],
        })
    return the_plan


def _after_qwens_turn(client, user, token, monkeypatch, *, plots: bool = True, **tower) -> dict:
    """Crown Heights after Qwen's turn 2: "With the proposed building"
    copied, then the plan that grows the copy with the height step, with
    the copy's lines on both plots unless *plots* is false."""
    project, att = _example(client, user, token, CROWN_HEIGHTS)
    start = _saved(client, token, project)
    read: dict = {}
    body, calls = _ask(client, token, project, att, monkeypatch, [
        _tail("scenario.duplicate", scenario="With the proposed building"),
        _qwens_plan(start, read, user, project, plots=plots, **tower),
        "Done.",
    ], message=REQUEST)
    assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
    flow = _saved(client, token, project)
    [step] = [n for n in flow["nodes"] if n["id"] not in _by_id(read["flow"])]
    results = [r for r in _tool_results(calls[-1], "dataflow.plan.write") if r.startswith(PLAN_RESULT)]
    assert len(results) == 1, _tool_results(calls[-1], "dataflow.plan.write")
    return {"project": project, "att": att, "tower": step["id"], "result": results[0], "user": user}


def _builder_writes(monkeypatch, replies: list) -> list:
    """The content builder's replies, one a round, the last one again after
    them: each request it is asked, in order."""
    asked: list = []

    def _fake_run(config, messages, **kwargs):
        from utk_curio.backend.app.agents.application.turns import titles

        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        asked.append(copy.deepcopy(messages))
        return replies[min(len(asked) - 1, len(replies) - 1)]

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
    return asked


def _sandbox(monkeypatch, fails: str | None = None) -> list:
    """The sandbox: each run's code, in order. Every run passes with a geo
    table but one whose code holds *fails*."""
    codes: list = []

    def _exec(endpoint, payload):
        codes.append(payload["code"])
        if fails is not None and fails in payload["code"]:
            return {"stdout": [], "stderr": "Traceback: NameError: name 'broken' is not defined",
                    "output": {"path": "", "dataType": "str"}}
        return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "geodataframe"}}

    monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
    return codes


def _events(response) -> list[tuple[str, dict]]:
    """A streamed Solve's events, read as test_routes_solve reads them, its
    class imported here so this module collects none of its tests."""
    from utk_curio.backend.tests.test_agents.test_routes_solve import TestStreamedSolve

    return TestStreamedSolve()._sse_events(response)


def _row_solve(client, token, ctx) -> dict:
    """The plan's row Solve of the height step (validate-node, as Build &
    validate runs a row): its last event's payload."""
    r = client.post(f"/api/agents/projects/{ctx['project']}/attachments/{ctx['att']}/validate-node",
                    json={"nodeId": ctx["tower"]}, headers=_auth(token))
    assert r.status_code == 200, r.get_json()
    events = _events(r)
    assert events[-1][0] == "done", events[-1]
    return events[-1][1]


def _node_builder(client, token, project: str, node_id: str) -> str:
    """The Node Builder attached to the node *node_id*: the one the plan
    attached to its new node."""
    cards = client.get(f"/api/agents/projects/{project}/attachments", headers=_auth(token)).get_json()["attachments"]
    found = [c["attachmentId"] for c in cards
             if c["target"]["kind"] == "node" and c["target"].get("targetId") == node_id and c["coord"] == NB]
    return found[0] if found else _attach(client, token, project, NB, target={"kind": "node", "targetId": node_id})


def _solve_this_node(client, token, ctx) -> dict:
    """Solve this node, from the height step's own Node Builder: its last
    event's payload."""
    att = _node_builder(client, token, ctx["project"], ctx["tower"])
    r = client.post(f"/api/agents/projects/{ctx['project']}/attachments/{att}/solve-node",
                    json={"nodeId": ctx["tower"]}, headers=_auth(token))
    assert r.status_code == 200, r.get_json()
    events = _events(r)
    assert events[-1][0] == "done", events[-1]
    return events[-1][1]


def _step(client, token, ctx) -> dict:
    """The height step as the dataflow holds it now."""
    return _by_id(_saved(client, token, ctx["project"]))[ctx["tower"]]


def _widgets(node: dict) -> list:
    return (node.get("metadata") or {}).get("widgets") or []


def _correction(asked: list, round_number: int) -> str:
    """What the builder was handed for round *round_number*, its request's
    last message."""
    return asked[round_number - 1][-1]["content"]


def _writes_code(ctx: dict, code: str):
    """The person's change that puts *code* in the height step, for
    :func:`_person_writes`."""
    def change(flow):
        for node in flow["nodes"]:
            if node["id"] == ctx["tower"]:
                node["content"] = code
    return change


def _gives(ctx: dict, widget: dict):
    """The person's change that gives the height step *widget*, for
    :func:`_person_writes`."""
    def change(flow):
        for node in flow["nodes"]:
            if node["id"] == ctx["tower"]:
                node.setdefault("metadata", {})["widgets"] = [dict(widget)]
    return change


def _meanwhile(monkeypatch, change) -> list:
    """*change*, made once by the person while an agent's change waits for
    anyone in its node (``changes.wait_for_people``), after the mint read the
    dataflow and before the write: each time it was made."""
    from utk_curio.backend.app.agents.application.proposals import changes as agents_changes

    wait = agents_changes.wait_for_people
    made: list = []

    def waits(*args, **kwargs):
        if not made:
            made.append(True)
            change()
        return wait(*args, **kwargs)

    monkeypatch.setattr(agents_changes, "wait_for_people", waits)
    return made


def _with_value(name: str, value):
    """The person's change that sets the height step's widget *name* to
    *value*, for :func:`_person_writes`."""
    def change(flow):
        for node in flow["nodes"]:
            for widget in (node.get("metadata") or {}).get("widgets") or []:
                if widget.get("name") == name:
                    widget["value"] = value
    return change


class TestAPlansResultNamesItsWidgets:
    def test_qwens_plan_is_told_its_new_node_holds_no_widget(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        assert _widgets(_step(client, token, ctx)) == []
        # What the model reads of the plan that landed says the step holds no
        # widget, before the verdict that ends it.
        result = ctx["result"]
        said = "None of its new nodes holds a widget."
        assert said in result, result
        assert result.index(said) < result.index("Topology:"), result

    def test_a_plan_that_declares_the_height_widget_is_told_its_step_holds_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch, widgets=[dict(TOWER_HEIGHT)])
        assert _widgets(_step(client, token, ctx)) == [TOWER_HEIGHT]
        result = ctx["result"]
        said = f"Its new nodes hold these widgets and no others: {TITLE!r}: tower_height_m (Tower height (m))."
        assert said in result, result
        assert "None of its new nodes holds a widget." not in result
        assert result.index(said) < result.index("Topology:"), result


class TestTheRowsSolveDeclaresItsWidget:
    def test_a_round_that_declares_the_widget_its_code_reads_lands_both_and_the_undo_takes_both_back(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        asked = _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch)
        done = _row_solve(client, token, ctx)

        # Qwen's first round passes as written: the run read the widget it
        # declares, at its default.
        assert (done["verdict"], done["rounds"]) == ("pass", 1), done.get("attempts")
        assert len(asked) == 1
        assert [c for c in codes if "tower_height" in c] and all(
            READS_IT in c for c in codes if "tower_height" in c), codes
        # The step holds the code, reading the widget by its chip, and the widget.
        step = _step(client, token, ctx)
        assert step["content"] == QWEN_CODE
        assert _widgets(step) == [TOWER_HEIGHT]

        # The chat's Undo takes both back: the step is empty again.
        undone = _undo(client, token, ctx["project"], done["changeAttachmentId"], done["changeId"])
        assert undone.status_code == 200, undone.get_json()
        step = _step(client, token, ctx)
        assert (step.get("content") or "", _widgets(step)) == ("", [])

    def test_a_round_that_reads_a_widget_it_does_not_declare_is_refused_before_the_run_and_told_to_declare_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        asked = _builder_writes(monkeypatch, [QWEN_CODE, _declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch)
        done = _row_solve(client, token, ctx)

        # Round 1, the code as Qwen wrote it, never ran: the run that ran is
        # round 2's, which declares the widget and is no repeat of round 1.
        assert (done["verdict"], done["rounds"]) == ("pass", 2), done.get("attempts")
        assert [a["kind"] for a in done["attempts"]] == ["widgets", "executed"], done["attempts"]
        assert len([c for c in codes if "tower_height" in c]) == 1, codes
        # Round 2 was told to declare the widget, never to ask the user.
        correction = _correction(asked, 2)
        assert "Declare each widget" in correction and "tower_height_m" in correction, correction
        assert "Widgets tab" not in correction, correction
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [TOWER_HEIGHT])

    def test_a_declaration_the_widgets_tab_would_refuse_is_refused_before_the_run_in_its_words(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.execution.code_references import check_widget_def, widget_with_default

        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        upside_down = {**TOWER_HEIGHT, "type": "slider", "options": {"min": 200, "max": 10, "units": "m"}}
        words = check_widget_def(widget_with_default(upside_down))
        assert words
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, upside_down), _declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch)
        done = _row_solve(client, token, ctx)

        assert (done["verdict"], done["rounds"]) == ("pass", 2), done.get("attempts")
        assert [a["kind"] for a in done["attempts"]] == ["widgets", "executed"], done["attempts"]
        assert words in done["attempts"][0]["detail"], done["attempts"][0]
        assert len([c for c in codes if "tower_height" in c]) == 1, codes
        assert _widgets(_step(client, token, ctx)) == [TOWER_HEIGHT]

    def test_a_declaration_of_a_widget_the_node_holds_is_refused_and_the_code_reads_the_one_it_holds(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        # The person gave the step the widget first, at 70 m.
        held = {**TOWER_HEIGHT, "value": 70}

        def give_it(flow):
            for node in flow["nodes"]:
                if node["id"] == ctx["tower"]:
                    node.setdefault("metadata", {})["widgets"] = [dict(held)]
        _person_writes(user, ctx["project"], give_it)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT), QWEN_CODE])
        codes = _sandbox(monkeypatch)
        done = _row_solve(client, token, ctx)

        # Round 1 declared a widget the step holds: refused before the run.
        # Round 2 reads the one it holds, at the person's value.
        assert (done["verdict"], done["rounds"]) == ("pass", 2), done.get("attempts")
        assert [a["kind"] for a in done["attempts"]] == ["widgets", "executed"], done["attempts"]
        assert "holds a widget of that name already" in done["attempts"][0]["detail"], done["attempts"][0]
        ran = [c for c in codes if "tower_height" in c]
        assert len(ran) == 1 and "tower_height = 70" in ran[0], ran
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [held])

        # The change added no widget: its Undo empties the code and keeps the
        # person's widget.
        undone = _undo(client, token, ctx["project"], done["changeAttachmentId"], done["changeId"])
        assert undone.status_code == 200, undone.get_json()
        step = _step(client, token, ctx)
        assert (step.get("content") or "", _widgets(step)) == ("", [held])

    def test_the_undo_is_refused_once_someone_set_the_widgets_value_and_keeps_both(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        _sandbox(monkeypatch)
        done = _row_solve(client, token, ctx)
        assert done["verdict"] == "pass", done.get("attempts")
        _person_writes(user, ctx["project"], _with_value("tower_height_m", 80))

        undone = _undo(client, token, ctx["project"], done["changeAttachmentId"], done["changeId"])
        assert undone.status_code == 409, undone.get_json()
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [{**TOWER_HEIGHT, "value": 80}])

    def test_the_undo_is_refused_once_someone_changed_the_code_and_keeps_the_widget(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        _sandbox(monkeypatch)
        done = _row_solve(client, token, ctx)
        assert done["verdict"] == "pass", done.get("attempts")
        edited = "# checked by hand\n" + QWEN_CODE

        def edit(flow):
            for node in flow["nodes"]:
                if node["id"] == ctx["tower"]:
                    node["content"] = edited
        _person_writes(user, ctx["project"], edit)

        undone = _undo(client, token, ctx["project"], done["changeAttachmentId"], done["changeId"])
        assert undone.status_code == 409, undone.get_json()
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (edited, [TOWER_HEIGHT])


class TestEveryWriterOfSolvesCodeDeclares:
    def test_solve_this_node_into_the_empty_step_lands_the_code_and_its_widget(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch)
        done = _solve_this_node(client, token, ctx)

        assert done["verdict"] == "pass", done.get("attempts")
        assert all(READS_IT in c for c in codes if "tower_height" in c), codes
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [TOWER_HEIGHT])

    def test_solve_this_node_over_failing_code_lands_the_code_and_its_widget_and_the_undo_takes_both_back(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        mine = "broken_height = broken\nreturn [!! input_0 !!]"

        def write_mine(flow):
            for node in flow["nodes"]:
                if node["id"] == ctx["tower"]:
                    node["content"] = mine
        _person_writes(user, ctx["project"], write_mine)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch, fails="broken_height")
        done = _solve_this_node(client, token, ctx)

        # Round 0 ran the person's code, which failed; round 1 declared the widget.
        assert (done["verdict"], [a["verdict"] for a in done["attempts"]]) == ("pass", ["fail", "pass"]), done
        assert all(READS_IT in c for c in codes if "tower_height" in c), codes
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [TOWER_HEIGHT])

        undone = _undo(client, token, ctx["project"], done["changeAttachmentId"], done["changeId"])
        assert undone.status_code == 200, undone.get_json()
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (mine, [])

    def test_solve_this_node_declares_the_widget_its_code_reads_and_the_undo_is_refused_once_the_code_changed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        # The step holds Qwen's code, which reads a widget the step does not hold.
        _person_writes(user, ctx["project"], _writes_code(ctx, QWEN_CODE))
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch)
        done = _solve_this_node(client, token, ctx)

        # Round 0 ran the step's code, which failed; round 1 wrote the same
        # code and declared the widget, which its run read.
        assert (done["verdict"], [a["verdict"] for a in done["attempts"]]) == ("pass", ["fail", "pass"]), done
        ran = [c for c in codes if "tower_height" in c]
        assert ran and all(READS_IT in c for c in ran), codes
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [TOWER_HEIGHT])

        # Someone edits the code. The change wrote the code the step held, so
        # its Undo leaves the code alone, and the widget it would take out was
        # declared for code the step no longer holds: refused, keeping both.
        edited = "# checked by hand\n" + QWEN_CODE
        _person_writes(user, ctx["project"], _writes_code(ctx, edited))
        undone = _undo(client, token, ctx["project"], done["changeAttachmentId"], done["changeId"])
        assert undone.status_code == 409, undone.get_json()
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (edited, [TOWER_HEIGHT])

    def test_the_plans_solve_lands_the_code_and_its_widget(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        codes = _sandbox(monkeypatch)
        solved = client.post(f"/api/agents/projects/{ctx['project']}/attachments/{ctx['att']}/solve",
                             json={"nodeIds": [ctx["tower"]]}, headers=_auth(token))
        assert solved.status_code == 200, solved.get_data(as_text=True)
        assert all(READS_IT in c for c in codes if "tower_height" in c), codes
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [TOWER_HEIGHT])


class TestTheNodeChangedWhileTheChangeWaited:
    def test_a_widget_of_the_declared_name_given_meanwhile_stays_the_persons_and_nothing_lands(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        _sandbox(monkeypatch)
        # The round passed and its mint read the empty step; the person then
        # gives the step a Tower height widget of their own, at 45 m.
        given = _meanwhile(monkeypatch, lambda: _person_writes(user, ctx["project"], _gives(ctx, THEIRS)))
        done = _row_solve(client, token, ctx)

        assert given, "the change never waited"
        # Landing the round's declaration would write the agent's widget over
        # theirs: nothing lands, and the Solve says why.
        assert done["verdict"] == "fail", done
        said = done["evidence"].get("mintError") or ""
        assert "took a widget named tower_height_m while you worked" in said, done["evidence"]
        step = _step(client, token, ctx)
        assert (step.get("content") or "", _widgets(step)) == ("", [THEIRS])

    def test_a_node_removed_meanwhile_is_refused_and_the_agent_is_told_it_was_removed(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        from utk_curio.backend.tests.test_agents import test_routes_proposals as proposal_routes

        user, token = user_and_token
        # A Node Builder on node n1 whose run writes "print(2)" into it.
        helper = proposal_routes.TestReviewProposals()
        att, calls = helper._setup(client, token, alice_project, monkeypatch)
        removed = _meanwhile(monkeypatch, lambda: _person_writes(user, alice_project, lambda flow: flow.update(nodes=[])))
        response = helper._run(client, token, alice_project, att)

        assert removed, "the change never waited"
        assert response.status_code == 200, response.get_data(as_text=True)
        body = response.get_json()
        # Nothing landed, and the agent is told the node went, not that it now
        # holds its code.
        assert not [p for p in body["content"] if p["type"] in ("change", "proposal")], body["content"]
        told = calls[1][-1]["content"]
        assert "was removed while you worked" in told and "now holds your code" not in told, told
        assert _saved(client, token, alice_project)["nodes"] == []


class TestWhatADeclarationMayHold:
    def _roster_entry(self, client, user, token, template_id: str) -> dict:
        from utk_curio.backend.app.packages import service as packages_services
        from utk_curio.backend.app.projects.services import _user_dir_key

        project, _att = _example(client, user, token, CROWN_HEIGHTS)
        [entry] = [t for t in packages_services.available_templates(_user_dir_key(user), project)
                   if t["id"] == template_id]
        return entry

    def test_a_map_editor_which_holds_no_widgets_is_refused_one(self, client, user_and_token, tmp_curio):
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.app.agents.domain import widget_grammar

        user, token = user_and_token
        entry = self._roster_entry(client, user, token, MAP_EDITOR)
        assert not entry.get("hasWidgets")
        assert widget_grammar.content_widgets(entry, [dict(TOWER_HEIGHT)], [], []) == (
            [], [agent_text.message("solve.widgets-not-held", label=entry.get("label") or entry["id"])],
        )

    def test_a_charts_spec_which_reads_only_the_widgets_its_node_holds_is_refused_one(
        self, client, user_and_token, tmp_curio,
    ):
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.app.agents.domain import widget_grammar
        from utk_curio.backend.app.execution.workflow_spec import CONTENT_KIND_GRAMMAR

        user, token = user_and_token
        entry = self._roster_entry(client, user, token, VEGA)
        # A chart's node has a Widgets tab, but its spec's check reads only the
        # widgets the node holds, never one declared beside the spec.
        assert entry.get("hasWidgets") and entry.get("contentKind") == CONTENT_KIND_GRAMMAR, entry
        assert widget_grammar.content_widgets(entry, [dict(TOWER_HEIGHT)], [], []) == (
            [], [agent_text.message("solve.widgets-in-a-spec", label=entry.get("label") or entry["id"])],
        )

    def test_a_node_that_takes_no_widgets_is_told_so_before_a_malformed_declaration_is_judged(
        self, client, user_and_token, tmp_curio,
    ):
        from utk_curio.backend.app.agents.domain import widget_grammar

        user, token = user_and_token
        editor, chart = self._roster_entries(client, user, token, MAP_EDITOR, VEGA)
        # A name with a space and a slider without its range: the Widgets tab
        # would refuse both, but neither node takes a widget at all, which is
        # what the round is told, once.
        malformed = [{"name": "tower height", "type": "slider", "label": "Tower height"}]
        _none, problems = widget_grammar.content_widgets(editor, malformed, [], [])
        assert len(problems) == 1 and "holds no widgets: it has no Widgets tab" in problems[0], problems
        _none, problems = widget_grammar.content_widgets(chart, malformed, [], [])
        assert len(problems) == 1 and "spec declares no widgets" in problems[0], problems

    def _roster_entries(self, client, user, token, *template_ids: str) -> list[dict]:
        from utk_curio.backend.app.packages import service as packages_services
        from utk_curio.backend.app.projects.services import _user_dir_key

        project, _att = _example(client, user, token, CROWN_HEIGHTS)
        rows = {t["id"]: t for t in packages_services.available_templates(_user_dir_key(user), project)}
        return [rows[template_id] for template_id in template_ids]

    def test_a_python_step_takes_a_new_widget_and_refuses_a_name_it_holds_and_one_past_the_bound(
        self, client, user_and_token, tmp_curio,
    ):
        from utk_curio.backend.app.agents.domain import widget_grammar

        user, token = user_and_token
        entry = self._roster_entry(client, user, token, CA)
        judge = widget_grammar.content_widgets
        assert judge(entry, [dict(TOWER_HEIGHT)], [], []) == ([TOWER_HEIGHT], [])
        assert judge(entry, None, [TOWER_HEIGHT], []) == ([], [])
        _taken, problems = judge(entry, [dict(TOWER_HEIGHT)], [{**TOWER_HEIGHT, "value": 70}], [])
        assert len(problems) == 1 and "holds a widget of that name already" in problems[0], problems
        held = [{"name": f"w{i}", "type": "number", "label": f"W {i}", "default": i}
                for i in range(widget_grammar.MAX_WIDGETS)]
        _taken, problems = judge(entry, [dict(TOWER_HEIGHT)], held, [])
        assert len(problems) == 1 and str(widget_grammar.MAX_WIDGETS) in problems[0], problems


class TestATiedWrite:
    def test_a_nodes_widgets_land_only_where_its_code_lands_in_the_same_write(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        key = _user_dir_key(user)

        def writes(spec, code):
            [node] = [n for n in spec["dataflow"]["nodes"] if n["id"] == ctx["tower"]]
            node["content"] = code
            node.setdefault("metadata", {})["widgets"] = [dict(TOWER_HEIGHT)]
            return dataflow_docs.write(key, ctx["project"], spec, dataflow_docs.person(key, "code"),
                                       tied=(ctx["tower"],))

        # The person writes code after the writer read the dataflow: the
        # writer's code is refused, and its widget with it.
        spec = dataflow_docs.live(key, ctx["project"])
        mine = "return [!! input_0 !!]"

        def write_mine(flow):
            for node in flow["nodes"]:
                if node["id"] == ctx["tower"]:
                    node["content"] = mine
        _person_writes(user, ctx["project"], write_mine)
        written = writes(spec, QWEN_CODE)
        assert written.refused == (ctx["tower"],)
        step = _by_id(_live(user, ctx["project"]))[ctx["tower"]]
        assert (step["content"], _widgets(step)) == (mine, [])

        # Read again, the same write lands both.
        written = writes(dataflow_docs.live(key, ctx["project"]), QWEN_CODE)
        assert written.refused == ()
        step = _by_id(_live(user, ctx["project"]))[ctx["tower"]]
        assert (step["content"], _widgets(step)) == (QWEN_CODE, [TOWER_HEIGHT])

    def test_a_write_that_keeps_the_code_it_read_is_refused_its_widgets_once_the_node_holds_other_code(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        key = _user_dir_key(user)
        # The writer reads the step holding Qwen's code; then the person
        # writes other code.
        _person_writes(user, ctx["project"], _writes_code(ctx, QWEN_CODE))
        spec = dataflow_docs.live(key, ctx["project"])
        mine = "return [!! input_0 !!]"
        _person_writes(user, ctx["project"], _writes_code(ctx, mine))

        # The writer keeps the code it read and declares the widget beside it:
        # the widget was declared for code the step no longer holds, so the
        # write is refused, as a code change is, and nothing lands.
        [node] = [n for n in spec["dataflow"]["nodes"] if n["id"] == ctx["tower"]]
        assert node["content"] == QWEN_CODE
        node.setdefault("metadata", {})["widgets"] = [dict(TOWER_HEIGHT)]
        written = dataflow_docs.write(key, ctx["project"], spec, dataflow_docs.person(key, "code"),
                                      tied=(ctx["tower"],))
        assert written.refused == (ctx["tower"],)
        step = _by_id(_live(user, ctx["project"]))[ctx["tower"]]
        assert (step["content"], _widgets(step)) == (mine, [])

    def test_a_write_that_declares_a_widget_the_node_took_since_is_refused_and_the_node_keeps_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        key = _user_dir_key(user)
        # The writer reads the empty step; then the person gives it a widget
        # of the name the writer's code declares.
        spec = dataflow_docs.live(key, ctx["project"])
        _person_writes(user, ctx["project"], _gives(ctx, THEIRS))

        # The step still holds the code the writer read, but the writer's
        # widget would be written over theirs: refused whole, code and widget.
        [node] = [n for n in spec["dataflow"]["nodes"] if n["id"] == ctx["tower"]]
        node["content"] = QWEN_CODE
        node.setdefault("metadata", {})["widgets"] = [dict(TOWER_HEIGHT)]
        written = dataflow_docs.write(key, ctx["project"], spec, dataflow_docs.person(key, "code"),
                                      tied=(ctx["tower"],))
        assert written.refused == (ctx["tower"],)
        step = _by_id(_live(user, ctx["project"]))[ctx["tower"]]
        assert (step.get("content") or "", _widgets(step)) == ("", [THEIRS])


def _two_steps() -> list[dict]:
    """A step a writer ties, ``tower``, empty, and one beside it, ``other``."""
    return [
        {"id": "tower", "type": CA, "title": TITLE, "content": "", "x": 0, "y": 0},
        {"id": "other", "type": CA, "title": "Other", "content": "return 0", "x": 400, "y": 0},
    ]


def _off_the_doc(change):
    """The person's *change*, with ``place`` on the step ``other``: a key the
    doc's layout gives a node for something else (``doc_mapping.mappable``).
    Their write goes to the file alone and drops the doc, and the next write,
    which cannot build the doc from that file, goes to the file alone too."""
    def off(flow):
        change(flow)
        for node in flow["nodes"]:
            if node["id"] == "other":
                node["place"] = "here"
    return off


class TestATiedWriteToTheFileAlone:
    """The tied write where the doc's layout has no place for the dataflow,
    so it goes to the file alone (``dataflow_docs._without_doc``), which
    makes the doc's merge against the file: a tied node is refused there as
    in the doc, and the file keeps what the person wrote."""

    #: The steps' ids, as the person's changes above name the height step.
    STEP = {"tower": "tower"}

    def _read_then(self, client, user, token, monkeypatch, change):
        """The writer reads the two steps, then the person makes *change*
        with a field off the doc's layout: the dataflow's key, the project,
        the writer's spec, and each write that went to the file alone."""
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key
        from utk_curio.backend.tests.test_agents.test_agent_changes import _to_the_file_alone
        from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _project

        project = _project(client, user, token, _two_steps())
        key = _user_dir_key(user)
        spec = dataflow_docs.live(key, project)
        alone = _to_the_file_alone(monkeypatch)
        _person_writes(user, project, _off_the_doc(change))
        return key, project, spec, alone

    def _writes_tied(self, key, project, spec):
        """The writer's tied write of Qwen's code into ``tower``, the widget
        it reads declared beside it: what the write did, and each call of its
        *on_refused*."""
        from utk_curio.backend.app.collaboration import dataflow_docs

        [node] = [n for n in spec["dataflow"]["nodes"] if n["id"] == "tower"]
        node["content"] = QWEN_CODE
        node.setdefault("metadata", {})["widgets"] = [dict(TOWER_HEIGHT)]
        told: list = []
        written = dataflow_docs.write(key, project, spec, dataflow_docs.person(key, "code"),
                                      tied=("tower",), on_refused=told.append)
        return written, told

    def test_a_step_that_took_other_code_keeps_it_and_the_widget_does_not_land(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        mine = "return [!! input_0 !!]"
        key, project, spec, alone = self._read_then(client, user, token, monkeypatch, _writes_code(self.STEP, mine))
        written, told = self._writes_tied(key, project, spec)

        # The person's write, then the writer's, went to the file alone.
        assert alone[:2] == ["edit", "code"], alone
        assert (written.refused, told) == (("tower",), [("tower",)])
        saved = _by_id(_saved(client, token, project))
        assert (saved["tower"]["content"], _widgets(saved["tower"])) == (mine, [])
        assert saved["other"].get("place") == "here", saved["other"]

    def test_a_step_that_took_a_widget_of_the_declared_name_keeps_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        key, project, spec, alone = self._read_then(client, user, token, monkeypatch, _gives(self.STEP, THEIRS))
        written, told = self._writes_tied(key, project, spec)

        assert alone[:2] == ["edit", "code"], alone
        assert (written.refused, told) == (("tower",), [("tower",)])
        saved = _by_id(_saved(client, token, project))
        assert (saved["tower"].get("content") or "", _widgets(saved["tower"])) == ("", [THEIRS])
        assert saved["other"].get("place") == "here", saved["other"]

    def test_a_step_removed_meanwhile_stays_out(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        key, project, spec, alone = self._read_then(
            client, user, token, monkeypatch,
            lambda flow: flow.update(nodes=[node for node in flow["nodes"] if node["id"] != "tower"]),
        )
        written, told = self._writes_tied(key, project, spec)

        assert alone[:2] == ["edit", "code"], alone
        assert (written.refused, told) == (("tower",), [("tower",)])
        saved = _by_id(_saved(client, token, project))
        assert set(saved) == {"other"} and saved["other"].get("place") == "here", saved

    def test_a_step_that_holds_what_the_writer_read_takes_the_code_and_its_widget(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """What the check refuses is only a change to the step: the person's
        field beside it leaves the step as the writer read it, and the write
        lands both."""
        user, token = user_and_token
        key, project, spec, alone = self._read_then(client, user, token, monkeypatch, lambda flow: None)
        written, told = self._writes_tied(key, project, spec)

        assert alone[:2] == ["edit", "code"], alone
        assert (written.refused, told) == ((), [])
        saved = _by_id(_saved(client, token, project))
        assert (saved["tower"]["content"], _widgets(saved["tower"])) == (QWEN_CODE, [TOWER_HEIGHT])


def _reads_templates(monkeypatch) -> list:
    """Each read of a template's widgets made for a reply's declaration, as
    its arguments: a Solve round's and the plan's Solve's
    (``verified_loop.template_widgets``), and the ``node.content.write``
    mint's, which the row's Solve writes through (``mint._declared_widgets``)."""
    from utk_curio.backend.app.agents.application.proposals import mint
    from utk_curio.backend.app.agents.application.solve import verified_loop

    read: list = []
    for module, name in ((verified_loop, "template_widgets"), (mint, "_declared_widgets")):
        def recorded(*args, _reads=getattr(module, name)):
            read.append(args)
            return _reads(*args)

        monkeypatch.setattr(module, name, recorded)
    return read


class TestAReplyThatDeclaresAnEmptyList:
    """``"widgets": []`` declares none, as a reply with no ``widgets`` does
    (``widget_grammar.content_widgets``): no round reads a template for it,
    nor the mint its write goes through."""

    CODE = "return [!! input_0 !!]"

    def test_the_rows_solve_reads_no_template(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(self.CODE)])
        _sandbox(monkeypatch)
        read = _reads_templates(monkeypatch)
        done = _row_solve(client, token, ctx)

        assert done["verdict"] == "pass", done
        assert read == [], read
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (self.CODE, [])

    def test_the_plans_solve_reads_no_template(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(self.CODE)])
        _sandbox(monkeypatch)
        read = _reads_templates(monkeypatch)
        solved = client.post(f"/api/agents/projects/{ctx['project']}/attachments/{ctx['att']}/solve",
                             json={"nodeIds": [ctx["tower"]]}, headers=_auth(token))

        assert solved.status_code == 200, solved.get_data(as_text=True)
        assert read == [], read
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (self.CODE, [])


class TestEachRecheckBeforeTheWrite:
    """A writer of Solve's code reads the node again before it writes, and
    leaves it as it is where it changed after the rounds judged their
    declaration: each says why."""

    def test_the_plans_solve_skips_a_step_given_a_widget_of_the_declared_name(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The plan's Solve: the person gives the step a widget after the
        rounds passed and before the persist reads the dataflow again
        (``SolveBatch.apply_contents``)."""
        from utk_curio.backend.app.agents.application.solve import batch as solve_batch

        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        _sandbox(monkeypatch)
        persist = solve_batch.SolveBatch.persist_wave
        given: list = []

        def gives_first(batch, wave_ids):
            if not given:
                given.append(True)
                _person_writes(user, ctx["project"], _gives(ctx, THEIRS))
            return persist(batch, wave_ids)

        monkeypatch.setattr(solve_batch.SolveBatch, "persist_wave", gives_first)
        solved = client.post(f"/api/agents/projects/{ctx['project']}/attachments/{ctx['att']}/solve",
                             json={"nodeIds": [ctx["tower"]]}, headers=_auth(token))

        assert given, "the Solve never persisted"
        assert solved.status_code == 200, solved.get_data(as_text=True)
        result = solved.get_json()["results"][ctx["tower"]]
        reason = solve_batch.WIDGET_TAKEN.format(name="tower_height_m")
        assert (result.get("status"), result.get("reason")) == ("skipped", reason), result
        step = _step(client, token, ctx)
        assert (step.get("content") or "", _widgets(step)) == ("", [THEIRS])

    def test_solve_this_node_leaves_the_empty_step_given_a_widget_of_the_declared_name(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Solve this node into the empty step: the person gives it a widget
        after the rounds passed and before the write reads it again
        (``node_solve._write_empty_node``)."""
        from utk_curio.backend.app.agents.application.solve import node_solve

        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        _sandbox(monkeypatch)
        write = node_solve._write_empty_node
        given: list = []

        def gives_first(*args, **kwargs):
            if not given:
                given.append(True)
                _person_writes(user, ctx["project"], _gives(ctx, THEIRS))
            return write(*args, **kwargs)

        monkeypatch.setattr(node_solve, "_write_empty_node", gives_first)
        done = _solve_this_node(client, token, ctx)

        assert given, "the Solve never wrote"
        assert (done["verdict"], done.get("written")) == ("pass", False), done
        step = _step(client, token, ctx)
        assert (step.get("content") or "", _widgets(step)) == ("", [THEIRS])
        att = _node_builder(client, token, ctx["project"], ctx["tower"])
        turns = client.get(f"/api/agents/projects/{ctx['project']}/attachments/{att}/session",
                           headers=_auth(token)).get_json()["turns"]
        said = "the node changed meanwhile, so nothing was written: it gained content or a widget the code declares"
        assert [t for t in turns if said in (t.get("text") or "")], [t.get("text") for t in turns]

    def test_the_rows_solve_over_code_changed_meanwhile_is_told_the_code_changed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The row's Solve declares the widget its code reads; the person
        writes other code into the step while the change waits: the write is
        refused, the step keeps their code with no widget, and the Solve is
        told the code changed, not that a widget was taken."""
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        _builder_writes(monkeypatch, [_declaring(QWEN_CODE, TOWER_HEIGHT)])
        _sandbox(monkeypatch)
        mine = "return [!! input_0 !!]"
        typed = _meanwhile(monkeypatch, lambda: _person_writes(user, ctx["project"], _writes_code(ctx, mine)))
        done = _row_solve(client, token, ctx)

        assert typed, "the change never waited"
        assert done["verdict"] == "fail", done
        said = done["evidence"].get("mintError") or ""
        assert "took other code while you worked" in said and "took a widget" not in said, done["evidence"]
        step = _step(client, token, ctx)
        assert (step["content"], _widgets(step)) == (mine, [])

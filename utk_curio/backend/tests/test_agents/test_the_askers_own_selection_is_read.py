"""``node.output.read`` with ``selected: true``: the rows the person who asks selected themselves.

What a person selects in a chart or a map only their tab holds, and it sends
it with their message, one line (``liveSelections`` in ``viewSelections.ts``)
for an agent that reads ``externalSelection``. The server reads that line
back (``turns/canvas_context.selections``). When no agent's selection stands
in the view, the read answers the asker's own, by the keys the line names it
by, and says whose it is. The line names at most the first 200 keys, and other
rows can hold the same ones, so rows that are not as many as they selected are
never told as their selection. An agent's selection is read as before, and
the answer says when the asker has another there.

The dataflow, the sandbox and the scripted model are ``test_view_select.py``'s:
alice's 30 buildings feed a chart that selects by ``building_id``.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play
from utk_curio.backend.tests.test_agents.test_node_output_rows import TOOL, _positions
from utk_curio.backend.tests.test_agents.test_view_select import (  # noqa: F401 - fixtures
    CODE,
    VA,
    _alices_result,
    _buildings,
    _message,
    flow,
    sandbox,
    script,
)
from utk_curio.backend.tests.test_agents.test_view_select import _ask as _select
from utk_curio.backend.tests.test_agents.test_view_select_tiles import A_TILE, COARSER, PHOTO, THE_NEXT, _add, _tiles

EVALUATOR = "agent.curio.generated-content-evaluator@1"
#: What alice selected in the chart, as her tab sends it: two buildings.
HERS = {"node": "chart", "field": "building_id", "rows": 2, "keys": [10, 11]}


def _line(*selected) -> str:
    """The lines alice's tab sends beside her message, her selections among them."""
    sent = ["Workflow: Loop"]
    if selected:
        sent.append("Selections in the user's views: " + json.dumps(list(selected), separators=(",", ":")))
    return "\n".join(sent)


def _read(client, flow, script, params, *selected) -> tuple[str, str]:
    """One turn alice asks with *selected* in her views, whose model calls
    node.output.read with *params*, then answers: the call's status and its
    answer's own words, without the skills a chat's first result on a view
    hands after them."""
    call = "```curio.v1\n" + json.dumps({"toolRequest": {"tool": TOOL, "params": params}}) + "\n```"
    script.calls.clear()
    script.replies[:] = [call, "Done."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": "What do the ones I selected hold?", "context": _line(*selected)},
                      headers=_auth(flow.token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    _config, messages = script.calls[-1]
    [said] = [m["content"] for m in messages if m.get("role") == "user"
              and (m.get("content") or "").startswith(f"[tool result] {TOOL}:")]
    head, _newline, text = said.partition("\n")
    return head.removeprefix(f"[tool result] {TOOL}: "), text.partition("\n\n")[0]


def _rows(client, flow, script, params, *selected) -> dict:
    status, text = _read(client, flow, script, params, *selected)
    assert status == "ok", text
    return json.loads(text)


def test_with_no_agents_selection_there_the_askers_own_is_read_and_said_to_be_theirs(client, flow, script):
    _alices_result(client, flow)
    found = _rows(client, flow, script, {"nodeId": "chart", "selected": True}, HERS)
    assert (found["count"], _positions(found)) == (2, [9, 10])
    assert [row["cells"]["height_m"] for row in found["rows"]] == [250.0, 250.0]
    assert found["asked"] == {"selected": {"column": "building_id", "values": 2}}
    assert found["selection"] == _message("output-rows.own-selection")


def test_an_agents_selection_is_read_as_before_and_the_askers_other_one_is_named(client, flow, script):
    _alices_result(client, flow)
    _select(client, flow, flow.token, script, {"nodeId": "chart", "values": [1, 2, 3]})

    alone = _rows(client, flow, script, {"nodeId": "chart", "selected": True})
    assert _positions(alone) == [0, 1, 2] and "selection" not in alone

    both = _rows(client, flow, script, {"nodeId": "chart", "selected": True}, HERS)
    assert {**both, "selection": None} == {**alone, "selection": None}
    assert both["selection"] == _message("output-rows.agents-and-own", count="2")


@pytest.mark.parametrize("hers, told", [
    # More rows than the line names keys of.
    ({**HERS, "rows": 40}, {"rows": "40", "values": "2", "field": "building_id", "count": "2"}),
    # One row she picked, by a value 20 other rows hold too.
    ({"node": "chart", "field": "height_m", "rows": 1, "keys": [250.0]},
     {"rows": "1", "values": "1", "field": "height_m", "count": "21"}),
    # One of her rows is no longer in the output.
    ({**HERS, "keys": [10, 99]}, {"rows": "2", "values": "2", "field": "building_id", "count": "1"}),
])
def test_rows_that_are_not_as_many_as_she_selected_are_never_told_as_her_selection(client, flow, script, hers, told):
    _alices_result(client, flow)
    found = _rows(client, flow, script, {"nodeId": "chart", "selected": True}, hers)
    assert found["count"] == int(told["count"])
    assert found["selection"] == _message("output-rows.own-selection-not-exact", **told)


def test_a_selection_her_message_names_no_value_of_is_not_read(client, flow, script):
    """A brush over a view whose rows no column names, or more tiles than a
    selection names: the line gives how many, and nothing to find them by."""
    _alices_result(client, flow)
    brushed = {"node": "chart", "field": None, "rows": 4, "keys": []}
    assert _read(client, flow, script, {"nodeId": "chart", "selected": True}, brushed) == (
        "error", _message("output-rows.own-no-values", view=repr("Building heights"), count="4"))
    _add(flow, PHOTO)
    many = {"node": "photo", "field": "tile_id", "tiles": 12000, "keys": []}
    assert _read(client, flow, script, {"nodeId": "photo", "selected": True}, many) == (
        "error", _message("output-rows.own-no-values", view=repr("Aerial photo"), count="12,000"))
    assert flow.sandbox["matches"] == []


def test_the_tiles_she_selected_on_a_map_are_named_as_an_agents_are(client, flow, script):
    _add(flow, PHOTO)
    _alices_result(client, flow)
    hers = {"node": "photo", "field": "tile_id", "tiles": 2, "keys": [A_TILE, THE_NEXT]}
    call = {"nodeId": "photo", "selected": True}
    assert _read(client, flow, script, call, hers) == ("error", _message(
        "output-rows.own-tiles", view=repr("Aerial photo"), count="2", field="tile_id", values=_tiles(A_TILE, THE_NEXT)))

    _select(client, flow, flow.token, script, {"nodeId": "photo", "values": [COARSER]})
    flow.sandbox["matches"].clear()
    status, text = _read(client, flow, script, call, hers)
    assert (status, text) == ("error", " ".join((
        _message("output-rows.tiles", view=repr("Aerial photo"), field="tile_id", values=_tiles(COARSER)),
        _message("output-rows.agents-and-own", count="2"))))
    assert flow.sandbox["matches"] == []


def test_nothing_selected_in_the_view_says_so(client, flow, script):
    _alices_result(client, flow)
    elsewhere = {**HERS, "node": "position"}
    for selected in ((), (elsewhere,), ({**HERS, "rows": 0, "keys": []},)):
        assert _read(client, flow, script, {"nodeId": "chart", "selected": True}, *selected) == (
            "error", _message("output-rows.no-selection", view=repr("Building heights"))), selected


def test_of_several_views_the_one_the_call_names_is_read(client, flow, script):
    _alices_result(client, flow)
    west, east = {**HERS, "view": "west"}, {**HERS, "view": "east", "keys": [1, 2]}
    call = {"nodeId": "chart", "selected": True}
    status, text = _read(client, flow, script, call, west, east)
    assert (status, text) == ("refused", _message(
        "output-rows.own-which-view", node=repr("Building heights"), views="'west', 'east'"))
    assert _positions(_rows(client, flow, script, {**call, "view": "east"}, west, east)) == [0, 1]
    # With one, the call need name none.
    assert _positions(_rows(client, flow, script, call, east)) == [0, 1]


def test_of_several_inputs_the_one_her_view_reads_or_the_one_named_is_read(client, flow, script):
    """Each view is fed two tables. The chart selects in its first, and its
    rows are found there; the other names its rows by no column an agent could
    select by, so the call names the input."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["nodes"].append({"id": "more", "type": CODE, "content": _content("more"), "title": "More"})
    spec["dataflow"]["edges"] += [{"id": f"more-{to}", "source": "more", "target": to, "targetHandle": "in_1"}
                                  for to in ("chart", "position")]
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))
    _alices_result(client, flow)
    more = _play(client, flow.token, flow.pid, "more")
    flow.sandbox["frames"][more] = _buildings(range(8, 14), ())

    assert _positions(_rows(client, flow, script, {"nodeId": "chart", "selected": True}, HERS)) == [9, 10]
    call = {"nodeId": "position", "selected": True}
    hers = {**HERS, "node": "position"}
    assert _read(client, flow, script, call, hers) == (
        "refused", _message("output-rows.which-part", node_id=repr("position"), count=2))
    named = _rows(client, flow, script, {**call, "part": 1}, hers)
    assert (named["part"], _positions(named)) == (1, [2, 3])


def test_an_agent_told_of_no_selection_is_told_how_to_read_the_askers(client, flow, script):
    """The Evaluator reads outputs, and its context carries no selections."""
    for step, body in (("install", {"coord": EVALUATOR}),
                       ("attachments", {"coord": EVALUATOR, "target": {"kind": "canvas"}})):
        answer = client.post(f"/api/agents/projects/{flow.pid}/{step}", json=body, headers=_auth(flow.token))
        assert answer.status_code in (200, 201), answer.get_data(as_text=True)
    flow.att = answer.get_json()["attachmentId"]
    _alices_result(client, flow)
    said = _message("output-rows.no-selection-in-context", view=repr("Building heights"))
    assert "by its values, with column" in said
    # Its context is as its reads say, whatever a tab sends.
    assert _read(client, flow, script, {"nodeId": "chart", "selected": True}, HERS) == ("error", said)


def test_the_line_is_the_one_a_tab_writes_and_what_is_no_selection_is_left_out():
    from utk_curio.backend.app.agents.application.turns import canvas_context
    from utk_curio.backend.app.agents.domain import builtin
    from utk_curio.backend.app.agents.evaluation import run_context

    # The evaluations' twin of the line, which a test of its own holds to the page's.
    assert canvas_context.SELECTIONS == run_context.SELECTIONS
    shipped = {spec.dir_name: spec for spec in builtin.list_builtin_manifests()}
    analyst, evaluator = shipped[VA], shipped[EVALUATOR]
    assert canvas_context.selections(evaluator, _line(HERS)) is None
    assert canvas_context.selections(None, _line(HERS)) is None
    assert canvas_context.selections(analyst, None) == canvas_context.selections(analyst, _line()) == []
    assert canvas_context.selections(analyst, _line(HERS)) == [
        {"node": "chart", "view": None, "field": "building_id", "values": [10, 11], "count": 2, "tiles": False}]
    for broken in ("no list", [], {"node": "chart"}, {**HERS, "node": 3}, {**HERS, "rows": "two"}, {**HERS, "keys": None}):
        assert canvas_context.selections(analyst, _line(broken)) == [], broken
    assert canvas_context.selections(analyst, "Selections in the user's views: [{") == []
    # A value no selection holds is none of its keys, and the count stays.
    [odd] = canvas_context.selections(analyst, _line({**HERS, "keys": [10, None, {"a": 1}]}))
    assert (odd["values"], odd["count"]) == ([10], 2)

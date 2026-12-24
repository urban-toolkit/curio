"""``node.output.read`` of the rows a condition names, in a View Analyst's turn.

alice's dataflow is ``test_view_select.py``'s: a Python node of building
heights feeding a chart whose point selection names its rows by
``building_id``, and bob invited to edit it. A call that names ``where``,
``top``, ``values`` or ``selected`` gives how many rows match and at most 50
of them, each with its position in the output and its cells, read from the
output the read of its summary reads: the dataflow's last result, whoever ran
it, else its saved output. ``values`` reads the column the call names, or a
view's key field; ``selected``, the agents' selection in a view. A saved key
in a cell or in a column's name comes back redacted; the rows past what a
result holds are named by their positions, and a read past the byte cap
reads nothing. A column's name and a value are never SQL. A call the model
can fix is refused with what to give, and asks the sandbox nothing. The
View Analyst's chat is on the canvas, so its first result on the chart, an
error's among them, hands it the chart's skills after the result's words.

The sandbox is ``test_view_select.py``'s fake, whose answer to a match the
sandbox's own read makes (``sandbox/reads/matches.py``) on a table each
output name stands for.
"""
from __future__ import annotations

import json

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_view_select import (  # noqa: F401 - fixtures
    BOB_TOKEN,
    CHIP,
    _a_layer,
    _a_map,
    _alices_result,
    _bobs_result,
    _held,
    _message,
    _saved,
    _two_chips,
    flow,
    sandbox,
    script,
)
from utk_curio.backend.tests.test_agents.test_view_select import _ask as _select

TOOL = "node.output.read"
#: A stand-in for a saved key of bob's: its name, its host and its value. None is a real key.
BOB_KEY = ("bobs-maps", "maps.bob.example", "not-a-real-key-bob-0077")
#: The tall buildings, by a condition.
TALL = {"nodeId": "heights", "where": {"column": "height_m", "op": ">", "value": 200}}
#: The skills the View Analyst's chat on the canvas is handed with its first
#: result on the chart, after the result's own words (``skill_runs.VIEW_TOOLS``).
ON_THE_CHART = ["widgets", "selection-chips", "vega-lite-starter", "vega-lite-maps", "vega-lite-views"]


def _read(client, flow, token, script, params) -> tuple[str, str]:
    """One turn of the View Analyst, asked by *token*'s account, whose model
    calls node.output.read with *params*, then answers: the call's status and
    what it answered."""
    call = "```curio.v1\n" + json.dumps({"toolRequest": {"tool": TOOL, "params": params}}) + "\n```"
    # The script answers by how many calls it holds: each turn starts from none.
    script.calls.clear()
    script.replies[:] = [call, "Done."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": "Which buildings are tall?"}, headers=_auth(token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    _config, messages = script.calls[-1]
    said = [m["content"] for m in messages if m.get("role") == "user"
            and (m.get("content") or "").startswith(f"[tool result] {TOOL}:")]
    assert len(said) == 1, said
    head, _line, text = said[0].partition("\n")
    return head.removeprefix(f"[tool result] {TOOL}: "), text


def _rows(client, flow, token, script, params) -> dict:
    status, text = _read(client, flow, token, script, params)
    assert status == "ok", text
    return json.loads(text)


def _then_the_charts_skills(text: str) -> str:
    """*text*, the chat's first result on the chart, without the chart's
    skills it hands after its own words, which must follow them."""
    said, _gap, handed = text.partition("\n\n")
    line = _message("skills.handed-with-a-view", node_id=repr("chart"), names=", ".join(ON_THE_CHART))
    assert handed.startswith(line), handed[:400]
    assert [handed.count(f'<skill_content name="{name}">') for name in ON_THE_CHART] == [1] * len(ON_THE_CHART)
    return said


def _positions(found: dict) -> list:
    return [row["row"] for row in found["rows"]]


def _column(found: dict, name: str) -> list:
    return [row["cells"][name] for row in found["rows"]]


def test_where_top_values_and_selected_each_give_the_count_and_the_rows_at_their_positions(client, flow, script):
    """alice's result holds 30 buildings, the 21 from the tenth on 250 m
    high. Each way of naming rows gives how many match and the rows
    themselves, each at its position in the output, from 0."""
    _alices_result(client, flow)

    where = _rows(client, flow, flow.token, script, TALL)
    assert (where["nodeId"], where["source"], where["count"]) == ("heights", "last", 21)
    assert where["asked"] == {"where": TALL["where"]}
    assert _positions(where) == list(range(9, 30)) and _column(where, "building_id") == list(range(10, 31))
    assert where["rows"][0]["cells"]["name"] == "b10" and "notShown" not in where

    top = _rows(client, flow, flow.token, script,
                {"nodeId": "heights", "top": {"column": "height_m", "n": 3, "order": "smallest"}})
    assert (top["count"], _positions(top), _column(top, "building_id")) == (3, [0, 1, 2], [1, 2, 3])

    values = _rows(client, flow, flow.token, script,
                   {"nodeId": "heights", "values": [4, 3, 99], "column": "building_id"})
    assert (values["count"], _positions(values)) == (2, [2, 3])
    assert (values["missing"], values["missingCount"]) == ([99], 1)
    assert values["asked"] == {"values": {"column": "building_id", "values": 3}}

    # On a view, values with no column are found in its key field. The
    # chat's first read of the chart hands it the chart's skills after the rows.
    status, text = _read(client, flow, flow.token, script, {"nodeId": "chart", "values": [12]})
    assert status == "ok", text
    keyed = json.loads(_then_the_charts_skills(text))
    assert (keyed["count"], _positions(keyed)) == (1, [11])

    _select(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 2}})
    selected = _rows(client, flow, flow.token, script, {"nodeId": "chart", "selected": True})
    assert (selected["count"], _positions(selected), _column(selected, "building_id")) == (2, [9, 10], [10, 11])
    assert selected["asked"] == {"selected": {"column": "building_id", "values": 2}}


def test_a_map_whose_layer_is_a_chip_reads_the_rows_the_layer_draws(client, flow, script):
    """A tab reads the layer by its input's table, alice's result, so the
    rows of the agent's selection in the map, and those of values of its key
    field, are read from it."""
    mine = _alices_result(client, flow)
    _a_map(flow, _a_layer(CHIP))
    _select(client, flow, flow.token, script, {"nodeId": "map", "values": [10, 11]})

    selected = _rows(client, flow, flow.token, script, {"nodeId": "map", "selected": True})
    assert (selected["count"], _positions(selected), _column(selected, "building_id")) == (2, [9, 10], [10, 11])
    assert (selected["source"], selected["asked"]) == ("last", {"selected": {"column": "building_id", "values": 2}})

    keyed = _rows(client, flow, flow.token, script, {"nodeId": "map", "values": [12]})
    assert (keyed["count"], _positions(keyed)) == (1, [11])
    assert {match["name"] for match in flow.sandbox["matches"]} == {mine}


def test_a_selection_in_one_of_two_chips_of_one_table_is_read_back(client, flow, script):
    """While the input is one table a tab reads both chips by the input's
    name, so the selection is kept under it. As a name a call gives, it fits
    either chip as they are written; as the one the selection was kept under,
    it is the table they both are."""
    _alices_result(client, flow)
    _a_map(flow, _two_chips())
    _select(client, flow, flow.token, script, {"nodeId": "map", "layer": "Towers", "values": [10, 11]})
    assert _held(flow, "map")["*"]["layer"] == "input_0"

    selected = _rows(client, flow, flow.token, script, {"nodeId": "map", "selected": True})

    assert (selected["count"], _positions(selected), _column(selected, "building_id")) == (2, [9, 10], [10, 11])


def test_a_top_whose_cut_falls_in_a_tie_says_how_many_rows_past_it_tie_and_where(client, flow, script):
    """alice's result holds 9 buildings 150 m high: the 3 smallest are 3
    of them, and the 6 past the cut, as high, are left out by their order
    alone. The read says so: the value, how many rows past the cut hold it,
    and their positions. A cut between two values says nothing more."""
    _alices_result(client, flow)

    top = _rows(client, flow, flow.token, script,
                {"nodeId": "heights", "top": {"column": "height_m", "n": 3, "order": "smallest"}})

    assert (top["count"], _positions(top)) == (3, [0, 1, 2])
    assert top.get("tie") == {"at": 150.0, "count": 6, "positions": [3, 4, 5, 6, 7, 8]}, top
    cut = _rows(client, flow, flow.token, script,
                {"nodeId": "heights", "top": {"column": "height_m", "n": 9, "order": "smallest"}})
    assert cut["count"] == 9 and "tie" not in cut


def test_at_most_50_rows_and_the_rest_past_what_a_result_holds_named_by_their_positions(client, flow, script):
    import pandas as pd

    from utk_curio.backend.app.agents.application import output_rows
    from utk_curio.backend.app.agents.domain import upstream_schema
    from utk_curio.sandbox.reads import matches

    name = _alices_result(client, flow)
    flow.sandbox["frames"][name] = pd.DataFrame({"building_id": list(range(120)), "height_m": [100.0] * 120})
    many = _rows(client, flow, flow.token, script,
                 {"nodeId": "heights", "where": {"column": "height_m", "op": ">=", "value": 0}})
    assert (many["count"], _positions(many)) == (120, list(range(50)))

    # Sixty-one columns of long texts: each row holds sixty of them, each cut
    # at a space, but one with no white space to cut at.
    notes = {f"note_{i}": ["a long note " * 25] * 10 for i in range(60)}
    notes["note_1"] = ["n" * 300] * 10
    flow.sandbox["frames"][name] = pd.DataFrame({"building_id": list(range(10)), **notes})
    long = _rows(client, flow, flow.token, script,
                 {"nodeId": "heights", "values": list(range(10)), "column": "building_id"})
    assert long["count"] == 10 and long["columnsElided"] == 1
    assert _positions(long) and _positions(long) + long["notShown"] == list(range(10))
    assert len(json.dumps(long["rows"], ensure_ascii=False)) <= output_rows.MAX_ROWS_CHARS
    cell = long["rows"][0]["cells"]["note_0"]
    assert cell.endswith("…") and len(cell) <= upstream_schema.MAX_VALUE_CHARS + 1
    # The sandbox's cell, 256 characters and its mark, is reported as a summary reports it.
    unbroken = matches.MAX_CELL_CHARS + len(matches.CUT)
    assert long["rows"][0]["cells"]["note_1"] == _message("kept-text.unbroken", chars=unbroken)
    assert "note_59" not in long["rows"][0]["cells"]


def test_a_saved_key_in_a_cell_and_in_a_columns_name_comes_back_redacted(client, flow, script):
    import pandas as pd

    from utk_curio.backend.app.users.connection_keys import default_store

    name, host, value = BOB_KEY
    default_store().put(str(flow.bob.id), name, host, value, "query:key")
    his = _bobs_result(client, flow)
    flow.sandbox["frames"][his] = pd.DataFrame({
        "building_id": [1, 2], "height_m": [250.0, 150.0],
        "source": [f"https://{host}/v1?key={value}", "plain"], f"by {value}": ["x", "y"],
    })

    status, text = _read(client, flow, BOB_TOKEN, script, TALL)

    assert status == "ok", text
    assert value not in text
    (row,) = json.loads(text)["rows"]
    assert f"«redacted:{name}»" in row["cells"]["source"]
    assert any(f"«redacted:{name}»" in column for column in row["cells"])


def test_a_columns_name_and_a_value_are_never_read_as_sql(client, flow, script):
    name = _alices_result(client, flow)

    status, text = _read(client, flow, flow.token, script,
                         {"nodeId": "heights", "where": {"column": 'x"; DROP', "op": "=", "value": 1}})
    assert status == "error" and repr('x"; DROP') in text, text

    literal = _rows(client, flow, flow.token, script,
                    {"nodeId": "heights", "where": {"column": "name", "op": "=", "value": "1 OR 1=1"}})
    assert (literal["count"], _positions(literal), _column(literal, "building_id")) == (1, [6], [7])
    assert len(flow.sandbox["frames"][name]) == 30


def test_each_asker_reads_the_rows_of_the_last_result_else_the_saved_outputs(client, flow, script):
    """bob, an editor, reads the saved output's rows before anyone ran the
    node; once he ran it he and alice read his, and hers once she ran it
    after. Each read is made for the account whose run made the result, and
    the owner's for a saved output, whoever asks."""
    from utk_curio.backend.app.projects import output_reads

    saved = _saved(flow)
    before = _rows(client, flow, BOB_TOKEN, script, TALL)
    his = _bobs_result(client, flow)
    of_his = [_rows(client, flow, token, script, TALL) for token in (BOB_TOKEN, flow.token)]
    hers = _alices_result(client, flow)
    of_hers = [_rows(client, flow, token, script, TALL) for token in (BOB_TOKEN, flow.token)]

    assert [(found["source"], found["count"]) for found in (before, *of_his, *of_hers)] == [
        ("saved", 21), ("last", 7), ("last", 7), ("last", 21), ("last", 21)]
    assert [match["name"] for match in flow.sandbox["matches"]] == [saved, his, his, hers, hers]
    bobs, alices = (output_reads.reader_account(person, flow.pid) for person in (flow.bob, flow.alice))
    assert [match["account"] for match in flow.sandbox["matches"]] == [alices, bobs, bobs, alices, alices]


def test_rows_past_the_byte_cap_read_nothing(client, flow, script, monkeypatch):
    from utk_curio.backend.app.agents.application import node_outputs

    _alices_result(client, flow)
    monkeypatch.setattr(node_outputs, "MAX_BYTES", 500)

    status, text = _read(client, flow, flow.token, script, TALL)

    assert (status, text) == ("error", _message("output-rows.too-large", bytes="500"))


def test_a_call_the_model_can_fix_is_refused_with_what_to_give_and_reads_nothing(client, flow, script):
    from utk_curio.backend.app.agents.application import output_rows

    _alices_result(client, flow)
    most = f"{output_rows.MOST:,}"

    def refused(params, message_id, **named):
        status, text = _read(client, flow, flow.token, script, {"nodeId": "heights", **params})
        assert (status, text) == ("refused", _message(message_id, **named)), params

    refused({"where": TALL["where"], "top": {"column": "height_m", "n": 3}}, "output-rows.one-way")
    refused({"top": {"column": "height_m"}}, "output-rows.top-invalid", most=most)
    refused({"where": {"column": "height_m", "op": "LIKE", "value": 1}}, "output-rows.where-invalid", most=most)
    refused({"values": [3]}, "output-rows.values-column")
    refused({"selected": "yes"}, "output-rows.selected-invalid")
    refused({"where": TALL["where"], "part": -1}, "output-rows.part-invalid")
    assert flow.sandbox["matches"] == []

    status, text = _read(client, flow, flow.token, script, {"nodeId": "chart", "selected": True})
    said = _then_the_charts_skills(text)
    assert (status, said) == ("error", _message("output-rows.no-selection", view=repr("Building heights")))
    assert flow.sandbox["matches"] == []

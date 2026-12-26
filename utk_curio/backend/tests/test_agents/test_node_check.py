"""``node.check`` ("Check a node's output"): the Evaluator runs checks from a
fixed list on the whole of what a node made, as the person who asked sees it.

alice owns a dataflow, a Python node of buildings feeding a chart, beside an
Autark map that loads its own parks, and invited bob to edit it. Each check
runs on the whole stored table the asker's canvas shows: the dataflow's last
result, whichever of them ran it, else its saved output. Each answers
passed or failed in words that say what it checked, with how many rows fail
it and the first five of them, holding none of the asker's saved keys. A
node only a browser runs, and one with no output, are named, and nothing is
read. A call the list does not hold, and a value its column does not compare
with, are refused, saying what to change. Every answer is kept on the turn
for its report, with whether the card everyone in the dataflow sees may
show the rows it fails.

The sandbox is a fake, as in ``test_view_select.py``, but for its answer to
checks, which the sandbox's own read makes (``sandbox/reads/checks.py``) on
a table each output name stands for.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _account
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play, _record_as_saved, _Reply

CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
AUTARK = "curio.builtin/autk-grammar"
BOB_TOKEN = "bob-token-for-node-checks"
#: A stand-in for a saved key of bob's: its name, its host and its value. None is a real key.
BOB_KEY = ("bobs-weather", "weather.bob.example", "not-a-real-key-bob-0077")
#: A map that loads its parks itself, so only the browser holds its rows.
PARKS = {"data": [{"name": "parks"}], "map": {}}
#: Where alice's buildings fail, by building: those 0 m high, the one with no
#: height, the one whose name is blank, the one whose id the one before holds,
#: and the one in a zone of none of the three.
ZERO_HIGH = (3, 17, 26)
NO_HEIGHT = 21
BLANK_NAME = 9
SAME_ID = 12
ODD_ZONE = 6
#: The checks of the list, each once or more, as the Evaluator's call gives them.
EVERY_CHECK = [
    {"check": "column", "column": "height_m"},
    {"check": "column", "column": "height"},
    {"check": "type", "column": "height_m", "type": "number"},
    {"check": "type", "column": "zone", "type": "number"},
    {"check": "notEmpty", "column": "name"},
    {"check": "unique", "column": "building_id"},
    {"check": "range", "column": "height_m", "above": 0},
    {"check": "among", "column": "zone", "values": ["R1", "R2", "C1"]},
    {"check": "rows", "min": 1, "max": 5000},
    {"check": "rows", "min": 31},
]
NAMES = "column, type, notEmpty, unique, range, among, rows"


class _Refusal(_Reply):
    ok = False

    def __init__(self, status, payload):
        super().__init__(payload)
        self.status_code = status


def _buildings(count=30, zero_high=ZERO_HIGH, *, named=None) -> "object":
    """*count* buildings, the n-th's ``building_id`` n, 150 m high but those
    of *zero_high*, 0 m, and the 21st, with no height; in the zones R1, R2
    and C1 in turn but the 6th, in X9; the 9th's name blank, the 12th's id
    11 again. *named* gives some buildings a name of their own."""
    import pandas as pd

    rows = range(1, count + 1)
    return pd.DataFrame({
        "building_id": [n - 1 if n == SAME_ID else n for n in rows],
        "height_m": [0.0 if n in zero_high else (float("nan") if n == NO_HEIGHT else 150.0) for n in rows],
        "zone": ["X9" if n == ODD_ZONE else ("R1", "R2", "C1")[n % 3] for n in rows],
        "name": [(named or {}).get(n, " " if n == BLANK_NAME else f"b{n}") for n in rows],
    })


@pytest.fixture()
def sandbox(monkeypatch, tmp_path):
    """A play answers an artifact of its own, named after its node and its
    turn. Checks are answered by the sandbox's own read on the table
    ``frames`` holds for their output name, else not found; each ask is
    noted in ``asked``, any other read in ``other``."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.reads import ReadRefused, checks

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    state = {"made": {}, "plays": 0, "frames": {}, "asked": [], "other": []}

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        state["plays"] += 1
        made = f"art-{node}-{state['plays']}"
        state["made"][body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        name = dict(kwargs.get("params") or {}).get("fileName")
        if path != "/output-match":
            state["other"].append(path)
            return _Refusal(404, {"error": "not-found", "message": "", "fileName": name})
        state["asked"].append({"name": name, "body": kwargs["json"], "account": kwargs.get("account")})
        if name not in state["frames"]:
            return _Refusal(404, {"error": "not-found", "message": "", "fileName": name})
        try:
            return _Reply(checks.checked(state["frames"][name], dict(kwargs["json"]), str(tmp_path)))
        except ReadRefused as refused:
            return _Refusal(refused.status, {"error": refused.code, "message": str(refused), "meta": refused.meta,
                                             "fileName": name})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(output_reads, "sandbox_request", read)
    return state


@pytest.fixture()
def flow(client, db, user_and_token, tmp_curio, sandbox):
    """alice's dataflow, Heights feeding a chart beside the parks map, with
    bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    alice, token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    nodes = [
        {"id": "heights", "type": CODE, "content": _content("heights"), "title": "Heights"},
        {"id": "chart", "type": CHART, "content": json.dumps({"mark": "bar"}), "title": "Building heights"},
        {"id": "parks", "type": AUTARK, "content": json.dumps(PARKS), "title": "Parks map"},
    ]
    created = client.post("/api/projects", headers={"Authorization": f"Bearer {token}"}, json={
        "name": "Heights", "outputs": [],
        "spec": {"dataflow": {"nodes": nodes, "packages": [],
                              "edges": [{"id": "heights-chart", "source": "heights", "target": "chart",
                                         "targetHandle": "in"}]}},
    })
    assert created.status_code == 201, created.get_data(as_text=True)
    pid = created.get_json()["id"]
    access.add_editor(alice, pid, "bob")
    return SimpleNamespace(pid=pid, key=str(alice.id), alice=alice, bob=bob, sandbox=sandbox,
                           tokens={"alice": token, "bob": BOB_TOKEN})


def _check(app, flow, params, who="alice", target=None) -> tuple:
    """``(status, text, loop_ctx)`` of node.check with *params* on alice's
    dataflow, asked by *who* in a request signed in as them, as a turn's job
    asks it (``askers.as_asked``). pytest-flask holds a request through each
    test, whose ``g`` the requests made in it share: the call takes off the
    user it put there."""
    from flask import g

    from utk_curio.backend.app.agents.application import node_checks

    user = getattr(flow, who)
    loop_ctx = {"asker": user, "target": target, "attachment_id": "evaluator-1"}
    with app.test_request_context(headers={"Authorization": f"Bearer {flow.tokens[who]}"}):
        g.user = user
        try:
            status, text = node_checks.run(flow.key, flow.pid, loop_ctx, params)
        finally:
            g.pop("user", None)
    return status, text, loop_ctx


def _answer(app, flow, params, who="alice") -> dict:
    status, text, _loop_ctx = _check(app, flow, params, who)
    assert status == "ok", text
    return json.loads(text)


def _message(message_id, **named) -> str:
    from utk_curio.backend.app.agents.domain import agent_text

    return agent_text.message(message_id, **named)


def _ids(result) -> list:
    """The ids of the buildings a check's failing rows show."""
    return [row["building_id"] for row in result["failingRows"]["rows"]]


def test_each_check_runs_over_the_whole_of_the_last_result(app, client, flow):
    from utk_curio.backend.app.projects import output_reads

    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()

    status, text, loop_ctx = _check(app, flow, {"nodeId": "heights", "checks": EVERY_CHECK})

    assert status == "ok", text
    record = json.loads(text)
    assert (record["nodeId"], record["source"], record["rows"]) == ("heights", "last", 30)
    found = record["checks"]
    assert found[0] == {"check": _message("node-check.said-column", column="height_m"), "passed": True}
    assert found[1] == {"check": _message("node-check.said-column", column="height"), "passed": False,
                        "why": _message("node-check.why-no-column", column="height")}
    assert found[2] == {"check": _message("node-check.said-type", column="height_m",
                                          kind=_message("node-check.kind-number")),
                        "passed": True, "holds": _message("node-check.kind-number")}
    assert found[3] == {"check": _message("node-check.said-type", column="zone",
                                          kind=_message("node-check.kind-number")),
                        "passed": False, "holds": _message("node-check.kind-text")}
    blank = found[4]
    assert (blank["check"], blank["passed"], blank["failing"]) == (
        _message("node-check.said-not-empty", column="name"), False, 1)
    # The checked column first, then the table's first columns.
    assert blank["failingRows"] == {"columns": ["name", "building_id", "height_m", "zone"],
                                    "rows": [{"name": " ", "building_id": 9, "height_m": 150.0, "zone": "R1"}]}
    twice = found[5]
    assert (twice["check"], twice["passed"], twice["failing"], _ids(twice)) == (
        _message("node-check.said-unique", column="building_id"), False, 2, [11, 11])
    low = found[6]
    # The building with no height is not below the bound: an empty value fails notEmpty alone.
    assert (low["check"], low["passed"], low["failing"], _ids(low)) == (
        _message("node-check.said-range", column="height_m", bounds=_message("node-check.bound-above", value="0")),
        False, 3, list(ZERO_HIGH))
    odd = found[7]
    assert (odd["check"], odd["passed"], odd["failing"], _ids(odd)) == (
        _message("node-check.said-among", column="zone", values='"R1", "R2", "C1"'), False, 1, [ODD_ZONE])
    assert found[8] == {"check": _message("node-check.said-rows-between", min="1", max="5,000"), "passed": True,
                        "count": 30}
    assert found[9] == {"check": _message("node-check.said-rows-at-least", min="31"), "passed": False,
                        "count": 30}
    # One read of the whole table, as alice's canvas shows it, for her account.
    assert flow.sandbox["asked"] == [{"name": mine, "body": {"checks": EVERY_CHECK},
                                      "account": output_reads.reader_account(flow.alice, flow.pid)}]
    assert flow.sandbox["other"] == []
    # Kept for the report, whose card everyone in the dataflow sees: they all
    # read this result, so the rows that fail may show there.
    assert loop_ctx["nodeChecks"] == [{**record, "title": "Heights", "rowsShown": True}]


def test_a_check_shows_at_most_five_of_its_failing_rows_in_the_tables_order(app, client, flow):
    from utk_curio.backend.app.agents.application import node_checks

    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings(40, zero_high=range(4, 40, 3))

    record = _answer(app, flow, {"nodeId": "heights", "checks": [{"check": "range", "column": "height_m",
                                                                    "min": 1}]})

    [low] = record["checks"]
    assert node_checks.ROWS_SHOWN == 5
    assert (low["passed"], low["failing"]) == (False, len(range(4, 40, 3)))
    assert _ids(low) == [4, 7, 10, 13, 16]


def test_a_saved_key_in_a_failing_row_comes_back_redacted(app, client, flow):
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = BOB_KEY
    default_store().put(storage_key_for(flow.bob), name, host, value, "query:key")
    his = _play(client, BOB_TOKEN, flow.pid, "heights")
    flow.sandbox["frames"][his] = _buildings(named={ZERO_HIGH[0]: f"https://{host}/v1?key={value}"})

    status, text, loop_ctx = _check(app, flow, {"nodeId": "heights", "checks": [
        {"check": "range", "column": "height_m", "above": 0}]}, who="bob")

    assert status == "ok", text
    assert value not in text and value not in json.dumps(loop_ctx["nodeChecks"])
    [low] = json.loads(text)["checks"]
    assert f"«redacted:{name}»" in low["failingRows"]["rows"][0]["name"]


def test_an_agent_checks_the_last_result_whoever_ran_it(app, client, flow):
    """alice's result holds three buildings 0 m high, and bob's agent checks
    it; bob's, which he runs after, holds none, and alice's agent checks that
    one. Each is read for the account whose run made it."""
    above_zero = {"nodeId": "heights", "checks": [{"check": "range", "column": "height_m", "above": 0}]}
    hers = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][hers] = _buildings()
    bobs = _answer(app, flow, above_zero, who="bob")
    his = _play(client, BOB_TOKEN, flow.pid, "heights")
    flow.sandbox["frames"][his] = _buildings(zero_high=())
    alices = _answer(app, flow, above_zero)

    assert (bobs["source"], bobs["checks"][0]["passed"], bobs["checks"][0]["failing"]) == ("last", False, 3)
    assert (alices["source"], alices["checks"][0]["passed"]) == ("last", True)
    assert [(asked["name"], asked["account"]) for asked in flow.sandbox["asked"]] == [
        (hers, str(flow.alice.id)), (his, str(flow.bob.id))]


def test_the_rows_a_check_fails_show_to_everyone_but_those_of_a_result_an_editors_key_made(
        app, client, flow, monkeypatch):
    """The report's card, which everyone in the dataflow sees, shows the rows
    a check fails as view.select picks rows for everyone: those of a result
    they all read, and of one a saved key of the owner's made, but not those
    of one a saved key of an editor's made, which he alone reads."""
    from utk_curio.backend.app.execution import node_exec

    above_zero = {"nodeId": "heights", "checks": [{"check": "range", "column": "height_m", "above": 0}]}

    def checked_by(who, plays=None) -> dict:
        if plays:
            flow.sandbox["frames"][_play(client, flow.tokens[plays], flow.pid, "heights")] = _buildings()
        return _check(app, flow, above_zero, who=who)[2]["nodeChecks"][0]

    everyones = [checked_by("alice", plays="alice"), checked_by("bob")]
    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
    keyed = [checked_by("alice", plays="alice"), checked_by("bob", plays="bob")]

    assert [kept["source"] for kept in (*everyones, *keyed)] == ["last"] * 4
    assert [kept["rowsShown"] for kept in (*everyones, *keyed)] == [True, True, True, False]
    # The model reads the rows either way: only the card everyone sees leaves them out.
    assert _ids(keyed[1]["checks"][0]) == list(ZERO_HIGH)


def test_with_no_last_result_an_agent_checks_the_saved_output(app, client, flow):
    _record_as_saved(flow.key, flow.pid, {"heights": "art-saved"})
    flow.sandbox["frames"]["art-saved"] = _buildings(zero_high=())

    record = _answer(app, flow, {"nodeId": "heights", "checks": [{"check": "range", "column": "height_m",
                                                                    "above": 0}]}, who="bob")

    assert (record["source"], record["checks"][0]["passed"]) == ("saved", True)
    assert [asked["name"] for asked in flow.sandbox["asked"]] == ["art-saved"]


def test_a_chart_is_checked_on_the_data_it_is_given(app, client, flow):
    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()

    record = _answer(app, flow, {"nodeId": "chart", "checks": [{"check": "rows", "min": 1}]})

    assert (record["nodeId"], record["source"], record["rows"]) == ("chart", "last", 30)
    assert [asked["name"] for asked in flow.sandbox["asked"]] == [mine]


def test_a_node_only_a_browser_runs_is_named_and_nothing_is_read(app, client, flow):
    status, text, loop_ctx = _check(app, flow, {"nodeId": "parks", "checks": [{"check": "rows", "min": 1}]})

    assert (status, json.loads(text)) == ("ok", {"nodeId": "parks", "status": "browser-only"})
    assert loop_ctx["nodeChecks"] == [{"nodeId": "parks", "status": "browser-only", "title": "Parks map"}]
    assert flow.sandbox["asked"] == [] and flow.sandbox["other"] == []


def test_a_node_with_no_output_yet_is_named_and_nothing_is_read(app, client, flow):
    record = _answer(app, flow, {"nodeId": "heights", "checks": [{"check": "rows", "min": 1}]}, who="bob")

    assert record == {"nodeId": "heights", "status": "no-output"}
    assert flow.sandbox["asked"] == []


def test_an_output_of_several_parts_is_checked_one_part_at_a_time(app, client, flow, monkeypatch):
    from utk_curio.backend.app.agents.application import node_outputs

    _play(client, flow.tokens["alice"], flow.pid, "heights")
    monkeypatch.setattr(node_outputs, "output_names", lambda ref: ["part-a", "part-b"] if ref else [])
    flow.sandbox["frames"].update({"part-a": _buildings(), "part-b": _buildings(12)})
    rows = {"nodeId": "heights", "checks": [{"check": "rows", "min": 1}]}

    status, text, _loop_ctx = _check(app, flow, rows)

    assert (status, str(text)) == ("refused", _message("node-check.which-part", node_id="heights", count=2, last=1))
    assert flow.sandbox["asked"] == []

    assert _answer(app, flow, {**rows, "part": 1})["rows"] == 12
    assert [asked["name"] for asked in flow.sandbox["asked"]] == ["part-b"]


@pytest.mark.parametrize("params, said", [
    ({"checks": [{"check": "rows", "min": 1}], "column": "height_m"},
     lambda: _message("node-check.unknown-params", keys="nodeId, checks, part", unknown="column")),
    ({"checks": []}, lambda: _message("node-check.checks-refused", problems=_message(
        "node-check.checks-not-list", most=10, names=NAMES))),
    ({"checks": [{"check": "rows", "min": 1}] * 11}, lambda: _message("node-check.checks-refused", problems=_message(
        "node-check.checks-not-list", most=10, names=NAMES))),
    ({"checks": [{"check": "rows", "min": 1}], "part": -1}, lambda: _message("node-check.part-not-a-number")),
    ({"checks": [{"check": "median", "column": "height_m"},
                 {"check": "unique", "column": "building_id", "values": [1]},
                 {"check": "range", "column": "height_m", "min": 0, "above": 0}]},
     lambda: _message("node-check.checks-refused", problems="; ".join([
         _message("node-check.not-a-check", index=0, names=NAMES),
         _message("node-check.unknown-fields", index=1, name="unique", fields="column", unknown="values"),
         _message("node-check.range-bounds", index=2),
     ]))),
    ({"checks": [{"check": "rows", "min": count} for count in ("a few", "2.5", "-1", "1,000", "", True, None)]},
     lambda: _message("node-check.checks-refused", problems="; ".join(
         _message("node-check.rows-bounds", index=index) for index in range(7)))),
], ids=["a-field-it-does-not-take", "no-checks", "eleven-checks", "a-part-below-0", "checks-off-the-list",
        "row-counts-that-are-no-whole-number"])
def test_a_call_the_list_does_not_hold_is_refused_saying_what_to_change_and_reads_nothing(
    app, client, flow, params, said,
):
    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()

    status, text, loop_ctx = _check(app, flow, {"nodeId": "heights", **params})

    assert (status, str(text)) == ("refused", said())
    assert flow.sandbox["asked"] == [] and "nodeChecks" not in loop_ctx


def test_a_row_count_written_as_text_is_the_number_it_spells(app, client, flow):
    """The tool's schema asks for a bound as JSON text, so a model writes
    ``"min": "1"``: the check runs with the number, and says it as one."""
    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()

    status, text, _loop_ctx = _check(app, flow, {"nodeId": "heights", "checks": [
        {"check": "rows", "min": "1", "max": "25"}, {"check": "rows", "max": "1000"}]})

    assert status == "ok", text
    assert json.loads(text)["checks"] == [
        {"check": _message("node-check.said-rows-between", min="1", max="25"), "passed": False, "count": 30},
        {"check": _message("node-check.said-rows-at-most", max="1,000"), "passed": True, "count": 30},
    ]
    [asked] = flow.sandbox["asked"]
    assert asked["body"]["checks"] == [{"check": "rows", "min": 1, "max": 25}, {"check": "rows", "max": 1000}]


def test_the_other_bounds_written_as_text_are_read_as_their_columns_values(app, client, flow):
    """A range's bounds and the values of an among check reach the sandbox as
    they were written, which reads each as a value of its column."""
    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()
    as_text = [{"check": "range", "column": "height_m", "above": "0"},
               {"check": "range", "column": "height_m", "min": "0", "below": "151"},
               {"check": "among", "column": "height_m", "values": ["0", "150"]}]
    as_numbers = [{"check": "range", "column": "height_m", "above": 0},
                  {"check": "range", "column": "height_m", "min": 0, "below": 151},
                  {"check": "among", "column": "height_m", "values": [0, 150]}]

    def outcome(checks) -> list:
        return [(found["passed"], found["failing"])
                for found in _answer(app, flow, {"nodeId": "heights", "checks": checks})["checks"]]

    assert outcome(as_text) == outcome(as_numbers) == [(False, len(ZERO_HIGH)), (True, 0), (True, 0)]


def test_a_value_its_column_does_not_compare_with_is_refused_in_the_sandboxs_words(app, client, flow, tmp_path):
    from utk_curio.sandbox.reads import ReadRefused, checks

    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()
    tall = {"check": "range", "column": "height_m", "min": "tall"}
    with pytest.raises(ReadRefused) as refused:
        checks.checked(_buildings(), {"checks": [tall]}, str(tmp_path))

    status, text, loop_ctx = _check(app, flow, {"nodeId": "heights", "checks": [tall]})

    assert refused.value.status == 400 and str(refused.value)
    assert (status, str(text)) == ("refused", _message("node-check.refused", said=str(refused.value)))
    assert "nodeChecks" not in loop_ctx


def test_the_evaluators_call_runs_through_its_tool_round_on_the_node_it_is_attached_to(app, client, flow):
    """The Evaluator's call of ``node.check`` with checks alone checks the
    node it is attached to; an agent not granted the tool is refused and
    reads nothing."""
    from flask import g

    from utk_curio.backend.app.agents.application import tool_rounds

    mine = _play(client, flow.tokens["alice"], flow.pid, "heights")
    flow.sandbox["frames"][mine] = _buildings()
    loop_ctx = {"granted": {"node.check"}, "asker": flow.alice, "attachment_id": "evaluator-1",
                "target": {"kind": "node", "targetId": "heights"}}
    request = {"tool": "node.check", "params": {"checks": [{"check": "rows", "max": 10}]}}
    calls, minted = [], []

    with app.test_request_context(headers={"Authorization": f"Bearer {flow.tokens['alice']}"}):
        g.user = flow.alice
        try:
            status, text = tool_rounds._execute_tool_request(flow.key, flow.pid, loop_ctx, request, calls, minted)
            refused, _text = tool_rounds._execute_tool_request(
                flow.key, flow.pid, {**loop_ctx, "granted": set(), "nodeChecks": []}, request, [], [])
        finally:
            g.pop("user", None)

    assert status == "ok", text
    assert json.loads(text)["checks"] == [{"check": _message("node-check.said-rows-at-most", max="10"),
                                           "passed": False, "count": 30}]
    assert [(call["tool"], call["status"]) for call in calls] == [("node.check", "ok")]
    assert minted == [] and [kept["nodeId"] for kept in loop_ctx["nodeChecks"]] == ["heights"]
    assert refused == "refused"
    assert len(flow.sandbox["asked"]) == 1
